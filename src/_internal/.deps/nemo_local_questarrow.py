"""Quest-arrow guard - part of KL's local package for Nemo's Reef Revival (2026-12-08).

OPT-IN: it runs only when the environment has NEMO_FIX_QUESTARROW exactly '1'. Otherwise apply() returns False and
changes nothing.

The bug (diagnosis/2026-12-08_quest-crash): pressing the arrow of a quest task that asks for a rare plant (side_quest_24
"Bright Green with Envy", rare_plant_thalassodendron_green, and 13 more tasks in 9 more quests) while no such plant is
growing on the reef opens the shop on the plant's tab. Rare plants have no shop data, so the tab name is "";
ShopScreen::getShopCategory looks it up in the shop's 5-tab map with no end() check and hands back the value 2
(ShopScreen+0x7c), and ShopScreen::setActiveCategory (libsdr.so 0x5be460) reads [2+0x1c]: a data fault, the game
stops. side_quest_73 asks for a tab name that is not a tab ("LIVINGPLANT_UPR") and ends the same way.

What it does: one code hook on the first instruction of ShopScreen::setActiveCategory(ShopCategory*), where r0 is the
shop screen and r1 the tab to show. The hook walks the shop's own tab map (std::map<sdr::String, ShopCategory*> at
ShopScreen+0x58: root +0x60, node count +0x6c; node left +8, right +0xc, key text [+0x14] (UTF-16), its length +0x18,
tab +0x20, as getShopCategory and map::find read them). A tab of that map passes untouched. Any other value becomes the
RAREPLANT tab (the seeds rare plants grow from); then the game's own function runs and shows that tab, and
setActiveItem's search for an item not on it finds nothing. A map that does not look as described (count, a loop, a
zero tab, no RAREPLANT, memory that cannot be read) is a doubt: that call is left alone and the guard switches off.

How it gets on: apply() wraps frame_pacing.wait_for_frame (calls what was there with the same arguments and hands back
its result). At a frame boundary it finds the game's runtime (a local called 'runtime' in the run loop), checks the
game's code (CODE_RANGES) and, when the fast engine is chosen, the engine's Python that carries a hook's register write
into the engine (EXPECTED), then adds the hook as nemo_local_shop.py does (machine.hook_add, then one flush of the
translated code). From then on the frame wrapper does nothing and the hook runs only when the game sets a shop tab.

Any difference or error: it stays off or switches itself off (the hook returns at once and is taken off at the next
frame boundary) and says why; nothing of this file can stop the game.
Counters for the session report: summary() (report key "questarrow"). Undo: start the game without
NEMO_FIX_QUESTARROW=1 (nothing is saved). uninstall() takes the hook and the frame wrapper off.
Runs on Python 3.12 to 3.14; standard library only (hashlib, os, struct, sys).
"""
import os
import struct
import sys

VERSION = "KL local package 2026-12-08 / quest arrow 1 (bad shop tab -> RAREPLANT)"
SWITCH = "NEMO_FIX_QUESTARROW"
BASE = 0x01000000                 # load address of libsdr.so in the guest (reference smoke_original.py:25)
ENTRY = BASE + 0x5be460           # ShopScreen::setActiveCategory, first instruction (push {r4-r7,lr})
MAP_ROOT, MAP_COUNT = 0x60, 0x6c  # ShopScreen+0x58 is the map: header +0x5c, root +0x60, node count +0x6c
NODE_FROM = 0x8                   # one read per node: left +8, right +0xc, key vtable, text, length, capacity, tab +0x20
RARE = "RAREPLANT".encode("utf-16-le")
MAX_TABS = 16
SEARCH_FRAMES = 600
SEARCH_DEPTH = 24                 # frames above the frame wrapper searched for 'runtime' (G and H stack up to 8 wrappers)
MAX_NOTES = 20
MAX_KINDS = 8

# (library address, length, SHA-256 of the bytes in nemo.apk lib/armeabi/libsdr.so); no relocation falls inside any
# of them, so guest memory must hold the same bytes. Made by diagnosis/2026-12-08_questarrow-build/q_ranges.py.
CODE_RANGES = (
    (0x5be460, 0xc6, "10279cd8ab3032299350aa565a4e66ec3c5e90a21add73c5e0d525f3d4e0ff4f"),  # ShopScreen::setActiveCategory
    (0x5bf434, 0x0c, "b859cbc9b7562f4591de2aa85000ba9b0a496d14163fc34c6521b367362a3e06"),  # ShopScreen::getShopCategory
    (0x5bf3f0, 0x42, "1838d791a92bc120db1c565d3edaaf38791dcf9de2eae8292011e71f3a1b2102"),  # its map::find
    (0x5bf440, 0x74, "a734db5b514b2f454f760967851997ff7c81abbb0db742f657664b7a47daa8a6"),  # ShopScreen::setActiveItem
    (0x5bd934, 0x754, "77d9c4cd922135cddf5c653956a58fa9a2ec23817b8e8e99a4b7a151d3f803e5"),  # ShopScreen::initShopCategories
    (0x7f9ed4, 0x100, "b643c3b151ec0d3e03ab96283aa9c3fa1258044e9e1eca43d74c2a1c5dbf5add"),  # quest::open_shop
)

# Shapes of the fast engine's Python that runs a code hook and copies its register writes into the engine, read from
# the INSTALLED bundle by diagnosis/2026-12-08_questarrow-build/q_shapes_any.py (the reference compiled by 3.12 gives
# the same): file, first line, arguments, number and digest of names, number and digest of plain locals, digest of
# the constants 3.12 and 3.14 both keep. Checked only when NEMO_CPU_BACKEND is dynarmic.
EXPECTED = {
    "experimental_jit:record_hooks.<locals>.add":
        ("experimental_jit.py", 19, 6, 5, 0x58a2b306d3dc1339, 11, 0xae187a15ea9b671f, 0x734cd28da29abdb5),
    "experimental_jit:WarmJit.dispatch_inner":
        ("experimental_jit.py", 210, 5, 47, 0xf66bb545c4a1d8d1, 23, 0x00ef2bc0dd563cb9, 0xc505cc635f3f9570),
}
_LABELS = ("file", "first line", "number of arguments", "number of names", "names", "number of locals", "locals",
           "constants")
_WORD = struct.Struct("<I")
_NODE = struct.Struct("<7I")


class _Doubt(Exception):
    """The tab map does not look as the game's code reads it."""


class _State:
    def __init__(self):
        self.notes = None
        self.noted = 0
        self.applied = False
        self.state = "off"            # off / switched off / waiting / on / refused / gave up / failed / uninstalled
        self.why = None
        self.watching = False         # the frame wrapper has work to do (find the runtime, or take the hook off)
        self.frames = 0
        self.frame_module = self.frame_original = self.frame_hook = None
        self.machine = self.handle = None
        self.registers = None
        self.calls = self.passed = self.replaced = self.errors = 0
        self.bad_values = {}
        self.callers = {}


S = _State()


def _note(text):
    try:
        if S.notes is not None and S.noted < MAX_NOTES and len(S.notes) < 400:
            S.notes.append("quest arrow: " + str(text))
            S.noted += 1
    except Exception:
        pass


def _describe(error):
    try:
        return "%s: %s" % (type(error).__name__, str(error)[:200])
    except Exception:
        return "an error that could not be described"


def _digest(names):
    """FNV-1a, 64 bit, over the sorted names joined by line breaks (same as nemo_local_zoom.py)."""
    value = 0xcbf29ce484222325
    for byte in "\n".join(sorted(names)).encode("utf-8"):
        value = ((value ^ byte) * 0x100000001b3) & 0xffffffffffffffff
    return value


def _constants(values):
    return _digest(repr(v) for v in values if type(v) in (str, float) or (type(v) is int and not 0 <= v <= 255))


def _shape(code):
    return (os.path.basename(code.co_filename.replace("\\", "/")), code.co_firstlineno, code.co_argcount,
            len(code.co_names), _digest(code.co_names), len(code.co_varnames), _digest(code.co_varnames),
            _constants(code.co_consts))


def shape_problem(key, thing):
    """None when 'thing' has the installed shape recorded for 'key', else why not."""
    expected = EXPECTED.get(key)
    if expected is None:
        return "no expected shape is recorded for %s" % key
    code = getattr(thing, "__code__", thing)
    if not hasattr(code, "co_names"):
        return "%s was not found or is not a plain Python function" % key
    found = _shape(code)
    if found == tuple(expected):
        return None
    return "%s is not the version this file was written for (differs in: %s)" % (
        key, ", ".join(label for label, here, wanted in zip(_LABELS, found, expected) if here != wanted))


def _count(table, key):
    if key in table or len(table) < MAX_KINDS:
        table[key] = table.get(key, 0) + 1


# ---------------------------------------------------------------- the hook

def _tabs(machine, this):
    """(every tab of the shop's map, the RAREPLANT tab). Raises _Doubt when the map is not as the game reads it."""
    if not this or this & 3:
        raise _Doubt("the shop pointer is %#x" % this)
    root = _WORD.unpack(bytes(machine.mem_read(this + MAP_ROOT, 4)))[0]
    count = _WORD.unpack(bytes(machine.mem_read(this + MAP_COUNT, 4)))[0]
    if not 1 <= count <= MAX_TABS:
        raise _Doubt("the tab map says it holds %d tabs" % count)
    tabs, rare, seen, todo = set(), None, set(), [root]
    while todo:
        node = todo.pop()
        if not node:
            continue
        if node in seen or node & 3 or len(seen) >= count:
            raise _Doubt("the tab tree is not a tree of %d nodes" % count)
        seen.add(node)
        left, right, _vtable, text, length, _capacity, tab = _NODE.unpack(
            bytes(machine.mem_read(node + NODE_FROM, _NODE.size)))
        if not tab:
            raise _Doubt("a tab of the map is zero")
        tabs.add(tab)
        if length * 2 == len(RARE) and bytes(machine.mem_read(text, len(RARE))) == RARE:
            rare = tab
        todo += (left, right)
    if len(seen) != count:
        raise _Doubt("the tab tree has %d nodes, the map says %d" % (len(seen), count))
    if rare is None:
        raise _Doubt("the tab map has no RAREPLANT tab")
    return tabs, rare


def _guard(machine):
    st = S
    st.calls += 1
    r0, r1, lr = st.registers
    this, tab = machine.reg_read(r0), machine.reg_read(r1)
    tabs, rare = _tabs(machine, this)
    if tab in tabs:
        st.passed += 1
        return
    machine.reg_write(r1, rare)
    st.replaced += 1
    _count(st.bad_values, "%#x" % tab)
    caller = (machine.reg_read(lr) & ~1) - BASE
    _count(st.callers, "%#x" % caller if 0 <= caller < 0x1000000 else "other")
    if st.replaced == 1:
        _note("replaced a shop tab that is not one of the shop's (%#x) with the RAREPLANT tab" % tab)


def _on_entry(machine, address, size, data):
    """Code hook on ShopScreen::setActiveCategory's first instruction. Never raises."""
    if S.state != "on":
        return
    try:
        _guard(machine)
    except _Doubt as doubt:
        _fail("the shop's tab map does not look as expected: %s" % doubt)
    except Exception as error:
        _fail("internal error in the hook: %s" % _describe(error))


def _fail(why):
    """Off for the rest of the session; the hook comes off at the next frame boundary (not inside itself)."""
    try:
        S.errors += 1
        S.state, S.why = "failed", why
        S.watching = True
        _note("switched itself off; the game's own code runs from now on: " + why)
    except Exception:
        pass


# ---------------------------------------------------------------- install

def _fast_engine():
    return os.environ.get("NEMO_CPU_BACKEND", "unicorn") == "dynarmic"


def _check_code(machine):
    """None when the game's code in guest memory is the code this file was written for, else why not."""
    import hashlib
    for start, length, digest in CODE_RANGES:
        try:
            if hashlib.sha256(bytes(machine.mem_read(BASE + start, length))).hexdigest() != digest:
                return "the game's code at %#x is not the code this file was written for" % start
        except Exception as error:
            return "the game's code at %#x could not be read (%s)" % (start, _describe(error))
    return None


def _check_engine(machine):
    """None when no fast engine is chosen, or when its hook code is the version this file was written for."""
    if not _fast_engine():
        return None
    warm = getattr(sys.modules.get("experimental_jit"), "WarmJit", None)
    if warm is None:
        return "the fast engine is chosen but experimental_jit.WarmJit is not loaded"
    dispatch = warm.__dict__.get("dispatch_inner")
    if getattr(dispatch, "__nemo_switch__", None) == "NEMO_FIX_JIT":    # the same loop; only its hook table is kept
        dispatch = getattr(dispatch, "__wrapped__", None)
    return (shape_problem("experimental_jit:record_hooks.<locals>.add", getattr(type(machine), "hook_add", None))
            or shape_problem("experimental_jit:WarmJit.dispatch_inner", dispatch))


def _install(runtime):
    """Add the hook. Returns None when on, else why it stays off. Called between frames only."""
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
    from unicorn import arm_const
    S.registers = (arm_const.UC_ARM_REG_R0, arm_const.UC_ARM_REG_R1, arm_const.UC_ARM_REG_LR)
    S.machine = machine
    S.handle = machine.hook_add(unicorn.UC_HOOK_CODE, _on_entry, begin=ENTRY, end=ENTRY)
    if _fast_engine() and S.handle not in getattr(machine, "_jit_hook_records", {}):
        _unhook()
        return "the fast engine would not see the hook (its hook recorder is not in place)"
    flush = getattr(machine, "ctl_flush_tb", None)
    if callable(flush):
        flush()   # code translated before the hook existed is translated again with it
    return None


def _unhook():
    machine, handle = S.machine, S.handle
    S.handle = None
    if machine is not None and handle is not None:
        try:
            machine.hook_del(handle)
        except Exception as error:
            _note("the hook could not be taken off: %s" % _describe(error))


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
    _note("on (%s): a shop tab that is not one of the shop's becomes the RAREPLANT tab" % VERSION)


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
    wait_for_frame._nemo_questarrow = True
    return wait_for_frame


# ---------------------------------------------------------------- apply / uninstall / summary

def apply(notes=None):
    """Arm the guard if NEMO_FIX_QUESTARROW is exactly '1'. True when waiting or on. Never raises."""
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
        if getattr(current, "_nemo_questarrow", False):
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
    """Take the hook and the frame wrapper off. Never raises."""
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
    """The 'questarrow' entry of the session report: plain JSON values only. Never raises."""
    try:
        return {"version": VERSION, "switch": SWITCH, "state": S.state, "why": S.why, "frames_waited": S.frames,
                "hook_on": S.handle is not None, "calls": S.calls, "passed": S.passed, "replaced": S.replaced,
                "errors": S.errors, "bad_values": dict(S.bad_values), "callers": dict(S.callers)}
    except Exception as error:
        return {"version": VERSION, "error": _describe(error)}
