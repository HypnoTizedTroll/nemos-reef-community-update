"""Owned Tank Gang house stays in the Nursery as "Already placed" - part of KL's local package (2026-12-12).

It runs only when the environment has NEMO_FIX_OWNEDHOUSE exactly '1'. Otherwise apply() returns False and changes
nothing. In the full update's list since 2026-12-12 (KL: a bought house should say it is already bought).

Why (diagnosis/2026-12-12_tiki-heads, RESULT.json "already_bought_label"): with the server's PACE rule each of the nine
Tank Gang houses can be owned once (maxInstancesCount 1). The game then REMOVES the house's card from the Nursery
(ShopManager::isPrototypeVisibeInShop, libsdr.so 0x63ccb0, counts placed AND stored copies), so a bought house just
vanishes. The game has its own pale "Already placed" card (ShopItem::refresh 0x87bf70: when canBuildPrototype's
MAX_INSTANCES check fails, the text STR_DIALOG_ALREADY_PLACED_TITLE, a pale tint, and the card's buy flag +0x3c8
cleared, which ShopScreen::actionPerformForShopItem 0x5bebce reads: a tap then does nothing), but that check counts
PLACED copies only, and the card is gone before it is reached.

What it does, for the nine houses only (HOUSES), with two code hooks:
  VISIBLE_AT 0x63ceb6 'cmps r0, r4' in isPrototypeVisibeInShop (r0 = the house's maxInstancesCount, r4 = copies owned,
     r5 = the prototype, whose first bytes are its id as an sdr::String: text +4, length +8, UTF-16): when the call
     comes from the Nursery's own card list (ShopScreen::tryInsertPrototypeItem / tryRemovePrototypeItem: the
     caller's return address saved at sp+0x64) and r4 >= r0 >= 1, r4 becomes r0 - 1, so the card stays.
  COUNT_AT 0x63d0c0, right after 'movs r3, #0' in canBuildPrototype's MAX_INSTANCES case (r5 = the prototype): r3
     becomes 1, so getEntitiesByPrototypeId counts stored copies too, and a house kept in the storage also reads
     "Already placed" instead of looking buyable.
Every other prototype, caller and value passes untouched. The server refuses a second copy anyway (PACE).

How it gets on: as nemo_local_questarrow.py (frame_pacing.wait_for_frame wrapper; at a frame boundary it finds the
runtime, checks the game's code bytes (CODE_RANGES, SHA-256 of nemo.apk's libsdr.so) and the fast engine's hook code,
then adds the hooks and flushes translated code). Any difference: it stays off. Any doubt or error in a hook: it
switches itself off (the hooks return at once and come off at the next frame boundary) and says why.
Counters for the session report: summary() (report key "owned_house"). Undo: start the game with
NEMO_FIX_OWNEDHOUSE=0, or menu choice 3 (the full update fills in 1 when it is not set; nothing is saved). Runs on Python 3.12 to 3.14; standard library only.
"""
import os
import struct
import sys

VERSION = "KL local package 2026-12-12 / owned house 1 (Already placed card for the nine Tank Gang houses)"
SWITCH = "NEMO_FIX_OWNEDHOUSE"
BASE = 0x01000000                 # load address of libsdr.so in the guest (reference smoke_original.py:25)
VISIBLE_AT = BASE + 0x63ceb6      # ShopManager::isPrototypeVisibeInShop: cmps r0, r4 ; bgt visible ; b hidden
COUNT_AT = BASE + 0x63d0c0        # ShopManager::canBuildPrototype, MAX_INSTANCES: after movs r3, #0 (stored flag)
CALLER_SLOT = 0x64                # isPrototypeVisibeInShop: push {r4-r7,lr} + push {r4-r7} + sub sp, #0x44 -> lr at sp+0x64
CALLERS = ((0x5bd6e4, 0x250), (0x5bd660, 0x84))   # ShopScreen::tryInsertPrototypeItem, ShopScreen::tryRemovePrototypeItem
HOUSES = frozenset(('spec_house_dory', 'spec_house_spring', 'spec_house_bloat', 'spec_house_bubble', 'spec_house_peach',
                    'spec_house_jacque', 'spec_house_gurgle', 'spec_house_deb', 'spec_house_gill'))
LONGEST = max(len(h) for h in HOUSES)
SEARCH_FRAMES = 600
SEARCH_DEPTH = 24
MAX_NOTES = 20

# (library address, length, SHA-256 of the bytes in nemo.apk lib/armeabi/libsdr.so); no relocation falls inside any
# of them. Made by diagnosis/2026-12-08_questarrow-build/q_ranges.py.
CODE_RANGES = (
    (0x63ccb0, 0x234, "1e6869698de9db10b89e7fe1372d7ed1f761d8f78a29764989a74c52f5f4713c"),  # isPrototypeVisibeInShop
    (0x63cee4, 0x2bc, "4726fa6c25cff593678f427a8f20eaa4619d3bd083719ae0d8efd7d057cbfc6f"),  # canBuildPrototype
    (0x87bf70, 0xc50, "303e06294b567dbda1d096eb87bab05e7978044bb2ff184a1086507e1a6efecb"),  # ShopItem::refresh
    (0x5be9c4, 0x3dc, "0c014f09b5c268eef31ebbd27c3ef660f74a70802a9d9d7983f1e030fe97abc0"),  # ShopScreen::actionPerformForShopItem
    (0x38d0a8, 0x02, "c7dfbb7d02759eacb64dbc916c1bb6f21eabaff1c1032ea5c9176abf7fd28df8"),  # ServerPrototype::getId
    (0x5bd6e4, 0x250, "ebb58e11aae85b00fa8e349be5be9385e556a1d426a58629738cca6298a8f048"),  # ShopScreen::tryInsertPrototypeItem
    (0x5bd660, 0x84, "551549552eb1ed18b864097a86ad203681f298ec42e77ab6093d4e14a2661578"),  # ShopScreen::tryRemovePrototypeItem
)
_WORD = struct.Struct("<I")
_TWO = struct.Struct("<II")


class _Doubt(Exception):
    """Memory does not look as the game's code reads it."""


class _State:
    def __init__(self):
        self.notes = None
        self.noted = 0
        self.applied = False
        self.state = "off"            # off / switched off / waiting / on / refused / gave up / failed / uninstalled
        self.why = None
        self.watching = False
        self.frames = 0
        self.frame_module = self.frame_original = self.frame_hook = None
        self.machine = None
        self.handles = []
        self.registers = None
        self.counts = {"visible_calls": 0, "kept": 0, "count_calls": 0, "stored_counted": 0, "errors": 0}


S = _State()


def _note(text):
    try:
        if S.notes is not None and S.noted < MAX_NOTES and len(S.notes) < 400:
            S.notes.append("owned house: " + str(text))
            S.noted += 1
    except Exception:
        pass


def _describe(error):
    try:
        return "%s: %s" % (type(error).__name__, str(error)[:200])
    except Exception:
        return "an error that could not be described"


# ---------------------------------------------------------------- the hooks

def house_of(machine, proto):
    """The prototype's id when it is one of the nine houses, else None. Raises _Doubt on a bad pointer or length."""
    if not proto or proto & 3:
        raise _Doubt("the prototype pointer is %#x" % proto)
    text, length = _TWO.unpack(bytes(machine.mem_read(proto + 4, 8)))
    if length > 0x1000:
        raise _Doubt("the prototype id says it is %d characters long" % length)
    if not text or length > LONGEST:
        return None
    pid = bytes(machine.mem_read(text, 2 * length)).decode("utf-16-le", "replace")
    return pid if pid in HOUSES else None


def _from_nursery(machine, sp):
    caller = (_WORD.unpack(bytes(machine.mem_read(sp + CALLER_SLOT, 4)))[0] & ~1) - BASE
    return any(start <= caller < start + length for start, length in CALLERS)


def _on_visible(machine, address, size, data):
    """Code hook at VISIBLE_AT. Never raises."""
    if S.state != "on":
        return
    try:
        r0, r4, r5, sp = S.registers["visible"]
        S.counts["visible_calls"] += 1
        top, owned = machine.reg_read(r0), machine.reg_read(r4)
        if not 1 <= top <= owned or owned >= 0x10000:
            return
        if house_of(machine, machine.reg_read(r5)) is None or not _from_nursery(machine, machine.reg_read(sp)):
            return
        machine.reg_write(r4, top - 1)
        S.counts["kept"] += 1
        if S.counts["kept"] == 1:
            _note("an owned house keeps its Nursery card (Already placed)")
    except _Doubt as doubt:
        _fail("a prototype does not look as expected: %s" % doubt)
    except Exception as error:
        _fail("internal error in the card hook: %s" % _describe(error))


def _on_count(machine, address, size, data):
    """Code hook at COUNT_AT. Never raises."""
    if S.state != "on":
        return
    try:
        r3, r5 = S.registers["count"]
        S.counts["count_calls"] += 1
        if machine.reg_read(r3) != 0 or house_of(machine, machine.reg_read(r5)) is None:
            return
        machine.reg_write(r3, 1)
        S.counts["stored_counted"] += 1
    except _Doubt as doubt:
        _fail("a prototype does not look as expected: %s" % doubt)
    except Exception as error:
        _fail("internal error in the count hook: %s" % _describe(error))


def _fail(why):
    try:
        S.counts["errors"] += 1
        S.state, S.why = "failed", why
        S.watching = True
        _note("switched itself off; the game's own code runs from now on: " + why)
    except Exception:
        pass


# ---------------------------------------------------------------- install

def _fast_engine():
    return os.environ.get("NEMO_CPU_BACKEND", "unicorn") == "dynarmic"


def _check_code(machine):
    import hashlib
    for start, length, digest in CODE_RANGES:
        try:
            if hashlib.sha256(bytes(machine.mem_read(BASE + start, length))).hexdigest() != digest:
                return "the game's code at %#x is not the code this file was written for" % start
        except Exception as error:
            return "the game's code at %#x could not be read (%s)" % (start, _describe(error))
    return None


def _check_engine(machine):
    if not _fast_engine():
        return None
    from nemo_local_questarrow import shape_problem     # the same engine shapes, recorded once
    warm = getattr(sys.modules.get("experimental_jit"), "WarmJit", None)
    if warm is None:
        return "the fast engine is chosen but experimental_jit.WarmJit is not loaded"
    dispatch = warm.__dict__.get("dispatch_inner")
    if getattr(dispatch, "__nemo_switch__", None) == "NEMO_FIX_JIT":
        dispatch = getattr(dispatch, "__wrapped__", None)
    return (shape_problem("experimental_jit:record_hooks.<locals>.add", getattr(type(machine), "hook_add", None))
            or shape_problem("experimental_jit:WarmJit.dispatch_inner", dispatch))


def _install(runtime):
    machine = runtime.machine
    for name in ("hook_add", "hook_del", "mem_read", "reg_read", "reg_write"):
        if not callable(getattr(machine, name, None)):
            return "the game's machine has no %s" % name
    problem = _check_code(machine) or _check_engine(machine)
    if problem:
        return problem
    unicorn = sys.modules.get("unicorn")
    if unicorn is None:
        import unicorn
    from unicorn import arm_const as a
    S.registers = {"visible": (a.UC_ARM_REG_R0, a.UC_ARM_REG_R4, a.UC_ARM_REG_R5, a.UC_ARM_REG_SP),
                   "count": (a.UC_ARM_REG_R3, a.UC_ARM_REG_R5)}
    S.machine = machine
    for callback, at in ((_on_visible, VISIBLE_AT), (_on_count, COUNT_AT)):
        S.handles.append(machine.hook_add(unicorn.UC_HOOK_CODE, callback, begin=at, end=at))
    if _fast_engine() and any(h not in getattr(machine, "_jit_hook_records", {}) for h in S.handles):
        _unhook()
        return "the fast engine would not see the hooks (its hook recorder is not in place)"
    flush = getattr(machine, "ctl_flush_tb", None)
    if callable(flush):
        flush()
    return None


def _unhook():
    machine, handles = S.machine, S.handles
    S.handles = []
    for handle in handles:
        try:
            machine.hook_del(handle)
        except Exception as error:
            _note("a hook could not be taken off: %s" % _describe(error))


def _stop(state, why):
    S.state, S.why, S.watching = state, why, False
    _note("stays off; the game's own code runs unchanged: " + why)


def _find_runtime():
    frame = sys._getframe(2)
    try:
        for _ in range(SEARCH_DEPTH):
            if frame is None:
                return None
            candidate = frame.f_locals.get("runtime")
            if candidate is not None and hasattr(candidate, "machine"):
                return candidate
            frame = frame.f_back
        return None
    finally:
        frame = None


def _frame_step():
    st = S
    if st.state != "waiting":
        st.watching = False
        _unhook()
        return
    st.frames += 1
    runtime = _find_runtime()
    if runtime is None:
        if st.frames >= SEARCH_FRAMES:
            _stop("gave up", "the game's runtime was not found in %d frames" % st.frames)
        return
    try:
        problem = _install(runtime)
    except Exception as error:
        _unhook()
        problem = "installing failed: %s" % _describe(error)
    if problem:
        _stop("refused", problem)
        return
    st.state, st.watching = "on", False
    _note("on (%s)" % VERSION)


def _make_frame_hook(original):
    def wait_for_frame(*args, **kwargs):
        result = original(*args, **kwargs)
        if S.watching:
            try:
                _frame_step()
            except Exception as error:
                _fail("the end-of-frame step failed: %s" % _describe(error))
        return result
    wait_for_frame.__wrapped__ = original
    wait_for_frame._nemo_ownedhouse = True
    return wait_for_frame


# ---------------------------------------------------------------- apply / uninstall / summary

def apply(notes=None):
    """Arm the hooks if NEMO_FIX_OWNEDHOUSE is exactly '1'. True when waiting or on. Never raises."""
    try:
        if notes is not None:
            S.notes = notes
        if os.environ.get(SWITCH) != "1":
            if not S.applied:
                S.state = "switched off"
            return False
        if S.applied:
            return S.state in ("waiting", "on")
        S.applied = True
        import frame_pacing
        current = frame_pacing.wait_for_frame
        if getattr(current, "_nemo_ownedhouse", False):
            _stop("refused", "frame_pacing.wait_for_frame is already wrapped by another copy of this file")
            return False
        hook = _make_frame_hook(current)
        S.frame_module, S.frame_original, S.frame_hook = frame_pacing, current, hook
        S.state, S.watching = "waiting", True
        frame_pacing.wait_for_frame = hook
        return True
    except Exception as error:
        S.state, S.why, S.watching = "failed", "could not be started: %s" % _describe(error), False
        _note(S.why)
        return False


def uninstall():
    """Take the hooks and the frame wrapper off. Never raises."""
    try:
        if S.state in ("waiting", "on", "failed", "refused", "gave up"):
            S.state, S.why = "uninstalled", "uninstall() was called"
        S.watching = False
        _unhook()
        module, hook = S.frame_module, S.frame_hook
        if module is not None and hook is not None and module.__dict__.get("wait_for_frame") is hook:
            module.wait_for_frame = S.frame_original
    except Exception as error:
        _note("uninstall: %s" % _describe(error))


def summary():
    """The 'owned_house' entry of the session report: plain JSON values only. Never raises."""
    try:
        return dict(S.counts, version=VERSION, switch=SWITCH, state=S.state, why=S.why, frames_waited=S.frames,
                    hooks_on=len(S.handles))
    except Exception as error:
        return {"version": VERSION, "error": _describe(error)}
