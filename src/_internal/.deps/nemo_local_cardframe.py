"""Nursery card frames after a level-up - part of KL's local package for Nemo's Reef Revival (2026-12-11).

OPT-IN: it runs only when the environment has NEMO_FIX_CARDFRAME exactly '1'. Otherwise apply() leaves one note and
returns False: no hook, no wrapper, and nothing is imported beyond os and sys.

The bug (KL 2026-12-11, level 3): Nursery cards of items that unlocked during the session show no card frame (the
light-blue card with the gold border), only the plain background with the light rays; a game restart brings them back.
Cause, in the game's own code: ShopItem::refresh (libsdr.so 0x87bf70) hides the card frame panel (Panel9, field +0x428,
sprite button_big_disabled) for a locked card and shows its GET IT EARLY panel (+0x42c) instead. On every refresh it
hides the GET IT EARLY panel again, but nothing ever shows Panel9 again. The Nursery screen and its cards live for the
whole session (ShopScreen is built once), and the Revival lists items above the player's level as locked cards, so a
card built locked keeps its frame hidden after the item unlocks. A card built after a restart starts with the frame
(the layout's default) and is right.

What it changes (and nothing else): one code hook on the single exit of ShopItem::refresh (0x87c246, where r0-r3, r12
and lr are no longer used). When that card's Panel9 is hidden while its GET IT EARLY panel is hidden too (the card is
not locked this time), it sends the game through its own Component::setVisible(Panel9, true) and back to the same
exit (the way nemo_local_bundles.py places the game: lr = the exit, runtime.return_value). That is the state a card
built now would have. Locked cards and every other card are left exactly as the game leaves them.
Doubts are skipped (counted): no Panel9, or a Panel9 of another class than its GET IT EARLY panel. If Panel9 is still
hidden when the game comes back, the fix switches off for the session (no second round). Before the hook goes on, the
game's code bytes it relies on must be the ones read from the APK (CODE_RANGES).

Counters for the session report: summary(). Undo: start the game without NEMO_FIX_CARDFRAME=1.
Runs on Python 3.12 to 3.14; standard library only (os, sys, struct; when on: hashlib, unicorn).
"""
import os
import sys

VERSION = "KL local package 2026-12-11 / card frames 1"
SWITCH = "NEMO_FIX_CARDFRAME"

BASE = 0x01000000                  # load address of libsdr.so in the guest (reference smoke_original.py:25)
HOOK = BASE + 0x87c246             # ShopItem::refresh: first instruction of its only exit (movs r3, #0x83)
SET_VISIBLE = BASE + 0x98b080      # sdrx::ui::Component::setVisible(bool)
PANEL9 = 0x428                     # ShopItem field: the card frame panel (UI_SHOPSCREEN_CONTENT_PANEL9)
GET_IT_EARLY = 0x42c               # ShopItem field: UI_SHOPSCREEN_CONTENT_PANEL_GET_IT_EARLY
VISIBLE = 0x4d                     # Component: the visible byte setVisible writes

# (library address, length, SHA-256 of the bytes in nemo.apk lib/armeabi/libsdr.so); no relocation falls inside any of
# them. Made by diagnosis/2026-12-08_questarrow-build/q_ranges.py.
CODE_RANGES = (
    (0x87bf70, 0xc50, "303e06294b567dbda1d096eb87bab05e7978044bb2ff184a1086507e1a6efecb"),   # ShopItem::refresh
    (0x87cd38, 0x1194, "377f80eb8285ece3353e8222d06c729117e88c2a1a1dad2e96ba78887cb99e67"),  # ShopItem::init (fields)
    (0x98b080, 0x3c, "90f4b2a20667359c2c21f01b4bde48da5e2d08cef42c0c699d962a8a1044faea"),    # Component::setVisible
)

SEARCH_TRIES = 600
SEARCH_DEPTH = 40                  # innermost frame wrapper: every other wrapper sits above it
MAX_NOTES = 12
COUNTERS = ("refreshes", "restored", "skipped", "errors")


class _State:
    def __init__(self):
        self.notes = None
        self.noted = 0
        self.applied = False
        self.phase = "off"            # off -> wait -> on; stopped after a doubt
        self.stop_reason = None
        self.searched = 0
        self.runtime = self.machine = None
        self.handles = []
        self.unhook_pending = False
        self.regs = None
        self.pending = None           # (card, sp) sent through setVisible, until it comes back
        self.frame_module = self.frame_previous = self.frame_wrapper = None
        self.c = dict.fromkeys(COUNTERS, 0)


S = _State()


def _note(text, force=False):
    try:
        notes = S.notes
        if notes is not None and (force or S.noted < MAX_NOTES) and len(notes) < 400:
            notes.append("card frames: " + str(text))
            S.noted += 1
    except Exception:
        pass


def _describe(error):
    return "%s: %s" % (type(error).__name__, str(error)[:200])


def _word(machine, address):
    import struct
    return struct.unpack("<I", bytes(machine.mem_read(address, 4)))[0]


def _byte(machine, address):
    return bytes(machine.mem_read(address, 1))[0]


# ---------------------------------------------------------------- the hook

def _on_exit(machine, address, size, data):
    """Code hook at ShopItem::refresh's exit. Never raises; on any doubt the game's way runs."""
    try:
        if S.phase != "on":
            return
        _exit(machine)
    except Exception as error:
        S.c["errors"] += 1
        _switch_off("error at a card refresh: %s" % _describe(error))


def _exit(machine):
    from unicorn import arm_const as A
    card, sp = machine.reg_read(A.UC_ARM_REG_R4), machine.reg_read(A.UC_ARM_REG_SP)
    pending, S.pending = S.pending, None
    if pending is not None:
        if pending == (card, sp):     # back from the game's setVisible
            if _byte(machine, _word(machine, card + PANEL9) + VISIBLE) == 0:
                _switch_off("the card frame stayed hidden after the game's own setVisible")
            return
        _switch_off("came back to another card than the one sent through setVisible")
        return
    S.c["refreshes"] += 1
    panel = _word(machine, card + PANEL9)
    if panel == 0:
        S.c["skipped"] += 1
        return
    if _byte(machine, panel + VISIBLE):
        return                        # frame shown: nothing to do
    other = _word(machine, card + GET_IT_EARLY)
    if other == 0 or _byte(machine, other + VISIBLE):
        return                        # locked this time (GET IT EARLY shown): the game's look
    if _word(machine, panel) != _word(machine, other):
        S.c["skipped"] += 1
        return
    S.pending = (card, sp)
    machine.reg_write(A.UC_ARM_REG_R1, 1)
    machine.reg_write(A.UC_ARM_REG_LR, SET_VISIBLE | 1)
    S.runtime.return_value(panel)     # r0 = Panel9, pc = setVisible
    machine.reg_write(A.UC_ARM_REG_LR, HOOK | 1)
    S.c["restored"] += 1


def _switch_off(reason):
    """No card is touched for the rest of the session. The hook comes off at the next frame boundary."""
    try:
        if S.phase in ("off", "stopped"):
            return
        S.phase = "stopped"
        S.stop_reason = str(reason)[:300]
        S.unhook_pending = True
        _note("switched off for this session, the game's own way runs from now on: %s" % S.stop_reason, force=True)
    except Exception:
        pass


# ---------------------------------------------------------------- install

def _check_code(machine):
    import hashlib
    for address, length, digest in CODE_RANGES:
        if hashlib.sha256(bytes(machine.mem_read(BASE + address, length))).hexdigest() != digest:
            return "the game's code at %#x is not the code this fix was written for" % address
    return None


def _install(runtime):
    """Put the hook on. Between frames only. Returns None when on, else the reason it stays off."""
    machine = getattr(runtime, "machine", None)
    for name in ("hook_add", "hook_del", "mem_read", "reg_read", "reg_write"):
        if not callable(getattr(machine, name, None)):
            return "the game's machine has no %s" % name
    if not callable(getattr(runtime, "return_value", None)):
        return "the runtime has no return_value"
    problem = _check_code(machine)
    if problem:
        return problem
    unicorn = sys.modules.get("unicorn")
    if unicorn is None:
        import unicorn
    S.runtime, S.machine = runtime, machine
    S.handles = [machine.hook_add(unicorn.UC_HOOK_CODE, _on_exit, begin=HOOK, end=HOOK)]
    if os.environ.get("NEMO_CPU_BACKEND", "unicorn") == "dynarmic":
        records = getattr(machine, "_jit_hook_records", None)
        if not isinstance(records, dict) or any(handle not in records for handle in S.handles):
            _unhook()
            return "the fast engine would not see the hook (its hook recorder is not in place)"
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
            _note("the hook could not be taken off: %s" % _describe(error))


def _find_runtime():
    S.searched += 1
    frame = sys._getframe(2)
    for _ in range(SEARCH_DEPTH):
        if frame is None:
            return None
        candidate = frame.f_locals.get("runtime")
        if candidate is not None and hasattr(candidate, "machine"):
            return candidate
        frame = frame.f_back
    return None


def _frame_end():
    if S.phase == "wait":
        runtime = _find_runtime()
        if runtime is None:
            if S.searched >= SEARCH_TRIES:
                S.phase = "off"
                _note("the game's runtime was not found; stays off", force=True)
            return
        try:
            problem = _install(runtime)
        except Exception as error:
            problem = "installing failed: %s" % _describe(error)
            try:
                _unhook()
            except Exception:
                pass
        if problem:
            S.phase = "off"
            _note("stays off: %s" % problem, force=True)
        else:
            S.phase = "on"
            _note("hook on at %#x (end of ShopItem::refresh)" % HOOK, force=True)
        return
    if S.unhook_pending:
        S.unhook_pending = False
        _unhook()


def _make_frame_hook(original):
    def wait_for_frame(*args, **kwargs):
        try:
            return original(*args, **kwargs)
        finally:
            try:
                _frame_end()
            except Exception as error:
                S.c["errors"] += 1
                _switch_off("error at a frame boundary: %s" % _describe(error))
    wait_for_frame._nemo_cardframe = True
    return wait_for_frame


# ---------------------------------------------------------------- public

def summary():
    """The fix's entry for the session report (numbers only)."""
    try:
        return {"version": VERSION, "switch": SWITCH, "applied": S.applied, "phase": S.phase,
                "stopped_because": S.stop_reason, "counters": dict(S.c)}
    except Exception as error:
        return {"version": VERSION, "error": _describe(error)}


def uninstall():
    """Take the hook and the frame wrapper off (call between frames). Never raises."""
    try:
        if S.phase in ("on", "wait"):
            S.phase = "stopped"
            S.stop_reason = S.stop_reason or "uninstall()"
        if S.handles:
            _unhook()
        module, wrapper = S.frame_module, S.frame_wrapper
        if module is not None and wrapper is not None and getattr(module, "wait_for_frame", None) is wrapper:
            module.wait_for_frame = S.frame_previous
            S.frame_wrapper = None
    except Exception as error:
        _note("uninstall: %s" % _describe(error))


def apply(notes=None):
    """Switch the fix on if NEMO_FIX_CARDFRAME is exactly '1'. Returns True when it is waiting or on. Never raises."""
    try:
        if notes is not None:
            S.notes = notes
        if S.applied:
            return S.phase in ("wait", "on")
        if os.environ.get(SWITCH) != "1":
            _note("off (%s is not 1)" % SWITCH, force=True)
            return False
        import frame_pacing
        current = frame_pacing.wait_for_frame
        if getattr(current, "_nemo_cardframe", False):
            return False
        wrapper = _make_frame_hook(current)
        S.frame_module, S.frame_previous, S.frame_wrapper = frame_pacing, current, wrapper
        S.phase = "wait"
        frame_pacing.wait_for_frame = wrapper
        S.applied = True
        _note("on, %s" % VERSION, force=True)
        return True
    except Exception as error:
        S.phase = "off"
        _note("could not be switched on: %s" % _describe(error), force=True)
        return False
