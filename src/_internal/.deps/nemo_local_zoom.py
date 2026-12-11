"""Further zoom-out with the mouse wheel - part of KL's local package for Nemo's Reef Revival (2026-12-08).

OPT-IN: it runs only when the environment has NEMO_FIX_ZOOM exactly '1'. Otherwise apply() returns False and changes
nothing.

What the player gets (KL's choice "B", 2026-12-08): the mouse wheel zooms out to 0.75 x the game's own furthest
zoom-out. On the 960-wide game picture that is 0.457 screen pixels per world unit instead of 0.609, about 1.78 x the
area on screen. The zoom-in limit, the size of each wheel step and the camera moves of quests and cutscenes are the
game's own.

Where the limit lives (diagnosis/2026-12-08_zoom, re-checked in diagnosis/2026-12-08_zoom-build/worklog.txt):
    MapController::NavigatorInfo (libsdr.so 0x1bf64c) puts 0.65 and 1.25 at IsoMap+0x4/+0x8; the IsoMap constructor
    multiplies them by screen width / 1024 into IsoMap+0x164 (min) and +0x168 (max). IsoMap::init and every camera
    restore (IsoMap::setMinMaxZoom from CameraController, ScriptStartGame::finish, QuestGameBruce, startNew) copy
    those two into the wheel's clamp, MapScroller+0x24/+0x28 (and +0x2c = min x 0.65, the pinch floor). The game's
    wheel code, camera_zoom.zoom (02cc458), calls MapScroller::setZoom, which clamps to +0x24/+0x28; every mouse
    release (MapScroller::touchEnded) clamps again.

How: apply() replaces the module attribute camera_zoom.zoom (DesktopInput.zoom imports it at each wheel call) with a
wrapper, once camera_zoom.zoom and DesktopInput.zoom have the shapes of the installed 02cc458 bundle (EXPECTED, from
diagnosis/2026-12-08_zoom-build/q_shapes.py). At the first wheel call it checks the game's code in guest memory
(CODE_RANGES, SHA-256 from the APK by q_fingerprint.py) and the address of IsoMap::m_Instance. Then, before each
wheel call that zooms out (finite steps below 0), it finds the map as zoom() does and, only when
  - the scroller's min and max are exactly the map's (normal play: no quest, cutscene or camera move has set a range
    of its own; those are left alone), the map's base numbers are 0.65 / 1.25,
  - and the map's min is still the game's own (0.65 x max / 1.25),
it writes new min = 0.75 x that min to MapScroller+0x24, MapScroller+0x2c (new min x 0.65, as setMinMaxZoom would)
and IsoMap+0x164. The new min is worked out from the map's max and the two constants, which this file never writes,
so it cannot grow on itself (0.75 x 0.75); a rebuilt map gets it again at the next step out. Because the map's own
min holds it, the game's restores after quests and cutscenes keep it, and so does the clamp at each mouse release.
Then the game's own zoom() runs unchanged. Numbers it does not know: nothing is written (one note gives them in
hex). Different game code or
function: the game's zoom() goes back on the module. Any error: the same, after putting back what this file wrote in
the current map; a note says why. Known side effect: a game script that sets the view to the map's min
(ScriptStartGame::finish, IsoMap::startNew) on a map this file widened opens at the new limit.

Counters for the session report: summary(). Undo: start the game without NEMO_FIX_ZOOM=1 (the numbers live in game
memory only; nothing is saved). uninstall() puts the game's zoom() and the game's own min back.
Runs on Python 3.12 to 3.14; standard library only (hashlib, math, os, struct).
"""
import math
import os
import struct

VERSION = "KL local package 2026-12-08 / zoom 1 (out to 0.75 x the game's limit)"
SWITCH = "NEMO_FIX_ZOOM"
FACTOR = 0.75
MAX_NOTES = 20

BASE = 0x01000000                 # load address of libsdr.so in the guest (smoke_original.BASE)
MAP_INSTANCE = "_ZN6IsoMap10m_InstanceE"
MAP_INSTANCE_ADDRESS = 0xc49c9c
GAME_NAMES = {"MAP_INSTANCE": MAP_INSTANCE, "SET_ZOOM": "_ZN11MapScroller7setZoomEf",
              "GET_ZOOM": "_ZNK3sdr3til9IsoCamera13getZoomFactorEv"}
MAP_BASE = 0x4                    # IsoMap+0x4 / +0x8: 0.65 / 1.25 (MapController::NavigatorInfo)
MAP_RANGE = 0x164                 # IsoMap+0x164 / +0x168: min / max
MAP_HOLDER = 0x14c                # IsoMap::getMapScroller: [[map+0x14c]]
MAP_CAMERA = 0x98
SCROLLER_RANGE = 0x24             # MapScroller+0x24 / +0x28: the wheel's clamp
SCROLLER_PINCH = 0x2c             # MapScroller+0x2c: pinch floor = min x 0.65
CAMERA_ZOOM = 0x8                 # IsoCamera::getZoomFactor
BASE_BITS = (0x3f266666, 0x3fa00000)
PINCH_BITS = 0x3f266666           # the 0.65 of IsoMap::setMinMaxZoom
SAME = 1e-6                       # relative: the game's min recomputed here may differ by a rounding step

# (library address, length, SHA-256 of the bytes in nemo.apk lib/armeabi/libsdr.so); no relocation falls inside any
# of them, so guest memory must hold the same bytes. Made by diagnosis/2026-12-08_zoom-build/q_fingerprint.py.
CODE_RANGES = (
    (0x1bf64c, 0x48, "1a8144cb2d1a80140ceb34840a8edbdce9f6e2cb220e9efb78d4d6fbec989a73"),  # NavigatorInfo::{ctor}
    (0x1bf694, 0x12, "7eb1d993eb6119ef3333c86ce490472caff9cb19632e8500c78516dacde8cff9"),  # MapController::{ctor}
    (0x1a675a, 0x84, "2ef453c476ab1547a94fb357ce5f1948c960b981fb960f5a04e066ee26c7b2e6"),  # IsoMap::{ctor} zoom part
    (0x1a42b8, 0x0a, "2ea119386eba2d36bdcd5a36d0d883add3b295d84009476997eafdbcd2c762d6"),  # IsoMap::getMapScroller
    (0x1bfd18, 0x0c, "783e324b83f26c448e2ac89cefb373c4cae156eef2d88115947fae02e1d43cfe"),  # MapScroller::setZoomRange
    (0x1bfd24, 0x2e, "6ade6274475a68d9427ceb5ff0ce96e16229f2159614affbca6207c6f812450b"),  # MapScroller::setZoom
    (0x1a5588, 0x3c, "8961dc346e6befb3b81848ecb825c2cc47c7aa0f93bfbcc35a552df4c12302e0"),  # IsoMap::setMinMaxZoom
    (0x1a748e, 0x34, "19eea71ba0aacb2b4d8f67f72bb715a4119727d6da32e7efad7c7bd2505b0332"),  # IsoMap::init range part
    (0x9d5a34, 0x04, "6205c2d0ac2eb5ed791c6daa7b8172e98f8aa6dbe679405d95309ffde6ff60d6"),  # IsoCamera::getZoomFactor
)

# Shapes of the game functions, read from the INSTALLED bundle's Python 3.14 code objects by
# diagnosis/2026-12-08_zoom-build/q_shapes.py: file, first line, arguments, number and digest of names, number and
# digest of plain locals, digest of the constants 3.12 and 3.14 both keep (strings, floats, ints outside 0..255).
# The reference source compiled by 3.12 gives the same. Any difference keeps this file off.
EXPECTED = {
    "camera_zoom:zoom":
        ("camera_zoom.py", 11, 2, 16, 0xa797c92c6ea1a5fe, 11, 0x39098dc8711065b9, 0x234507c1d07665b0),
    "desktop_input:DesktopInput.zoom":
        ("desktop_input.py", 64, 2, 4, 0x5b78530956a07057, 3, 0x0622c0e3cb679563, 0xcbf29ce484222325),
}
_LABELS = ("file", "first line", "number of arguments", "number of names", "names", "number of locals", "locals",
           "constants")
_WORD = struct.Struct("<I")
_PAIR = struct.Struct("<II")
_FLOAT = struct.Struct("<f")


def _value(bits):
    return _FLOAT.unpack(_WORD.pack(bits))[0]


def _bits(value):
    """Nearest float32, as the game's own float maths rounds."""
    return _WORD.unpack(_FLOAT.pack(value))[0]


_BASE_MIN, _BASE_MAX, _PINCH = _value(BASE_BITS[0]), _value(BASE_BITS[1]), _value(PINCH_BITS)


class _State:
    def __init__(self):
        self.notes = None
        self.noted = 0
        self.applied = False
        self.state = "off"            # off / switched off / refused / on / failed / uninstalled
        self.why = None
        self.module = self.original = self.wrapper = None
        self.checked = False          # the game's code in guest memory was checked (first wheel call)
        self.runtime = None
        self.slot = BASE + MAP_INSTANCE_ADDRESS
        self.wheel_calls = self.widened = self.kept = self.custom_range = 0
        self.no_map = self.unexpected = self.errors = 0
        self.beyond = 0
        self.game_min = self.new_min = self.lowest = None


S = _State()


def _note(text):
    try:
        if S.notes is not None and S.noted < MAX_NOTES and len(S.notes) < 400:
            S.notes.append("zoom: " + str(text))
            S.noted += 1
    except Exception:
        pass


def _describe(error):
    try:
        return "%s: %s" % (type(error).__name__, error)
    except Exception:
        return "an error that could not be described"


def _digest(names):
    """FNV-1a, 64 bit, over the sorted names joined by line breaks (same as nemo_local_guestcalls.py)."""
    value = 0xcbf29ce484222325
    for byte in "\n".join(sorted(names)).encode("utf-8"):
        value = ((value ^ byte) * 0x100000001b3) & 0xffffffffffffffff
    return value


def _constants(values):
    return _digest(repr(v) for v in values if type(v) in (str, float) or (type(v) is int and not 0 <= v <= 255))


def shape_problem(key, thing):
    """None when 'thing' has the installed shape recorded for 'key', else why not."""
    expected = EXPECTED.get(key)
    if expected is None:
        return "no expected shape is recorded for %s" % key
    code = getattr(thing, "__code__", thing)
    if not hasattr(code, "co_names"):
        return "%s was not found or is not a plain Python function" % key
    found = (os.path.basename(code.co_filename.replace("\\", "/")), code.co_firstlineno, code.co_argcount,
             len(code.co_names), _digest(code.co_names), len(code.co_varnames), _digest(code.co_varnames),
             _constants(code.co_consts))
    if found == tuple(expected):
        return None
    return "%s is not the version this file was written for (differs in: %s)" % (
        key, ", ".join(label for label, here, wanted in zip(_LABELS, found, expected) if here != wanted))


# ---------------------------------------------------------------- the map's numbers

def _numbers(machine, map_pointer):
    """(game min bits, new min bits) for this map, or None when its numbers are not the ones this file knows."""
    if _PAIR.unpack(bytes(machine.mem_read(map_pointer + MAP_BASE, 8))) != BASE_BITS:
        return None
    high = _value(_WORD.unpack(bytes(machine.mem_read(map_pointer + MAP_RANGE + 4, 4)))[0])
    if not (math.isfinite(high) and 0.0 < high < 100.0):
        return None
    game = _bits(_BASE_MIN * high / _BASE_MAX)
    return game, _bits(FACTOR * _value(game))


def _locate(runtime):
    """(machine, map, scroller) the way camera_zoom.zoom finds them, or None when there is no map yet."""
    machine = runtime.machine
    word = lambda address: _WORD.unpack(bytes(machine.mem_read(address, 4)))[0]
    map_pointer = word(S.slot)
    if not map_pointer:
        return None
    holder = word(map_pointer + MAP_HOLDER)
    if not holder:
        return None
    scroller = word(holder)
    if not scroller or not word(scroller):
        return None
    return machine, map_pointer, scroller


def _check_code(runtime):
    """None when the game's code in guest memory is the code this file was written for, else why not."""
    import hashlib
    try:
        address = runtime.elf.symbol(MAP_INSTANCE)["address"]
    except Exception as error:
        return "the game has no %s symbol (%s)" % (MAP_INSTANCE, _describe(error))
    if address != MAP_INSTANCE_ADDRESS:
        return "IsoMap::m_Instance is at %#x, not %#x" % (address, MAP_INSTANCE_ADDRESS)
    machine = runtime.machine
    for start, length, digest in CODE_RANGES:
        try:
            if hashlib.sha256(bytes(machine.mem_read(BASE + start, length))).hexdigest() != digest:
                return "the game's code at %#x is not the code this file was written for" % start
        except Exception as error:
            return "the game's code at %#x could not be read (%s)" % (start, _describe(error))
    return None


def _unexpected(machine, map_pointer, low, high):
    S.unexpected += 1
    if S.unexpected == 1:
        base = _PAIR.unpack(bytes(machine.mem_read(map_pointer + MAP_BASE, 8)))
        _note("left the limit alone, numbers it does not know: map +0x4 %08x %08x, +0x164 %08x %08x"
              % (base + (low, high)))
    return None


def _before(runtime):
    """Widen the current map's zoom-out limit when it still has the game's own. Returns the map or None."""
    st = S
    if not st.checked:
        problem = _check_code(runtime)
        if problem:
            _refuse(problem)
            return None
        st.checked = True
    st.runtime = runtime
    st.wheel_calls += 1
    found = _locate(runtime)
    if found is None:
        st.no_map += 1
        return None
    machine, map_pointer, scroller = found
    low, high = _PAIR.unpack(bytes(machine.mem_read(map_pointer + MAP_RANGE, 8)))
    if _PAIR.unpack(bytes(machine.mem_read(scroller + SCROLLER_RANGE, 8))) != (low, high):
        st.custom_range += 1
        return None
    numbers = _numbers(machine, map_pointer)
    if numbers is None:
        return _unexpected(machine, map_pointer, low, high)
    game, new = numbers
    st.game_min, st.new_min = _value(game), _value(new)
    if low == new:
        st.kept += 1
        return map_pointer
    if not abs(_value(low) - st.game_min) <= SAME * st.game_min:     # written so that a NaN min fails it too
        return _unexpected(machine, map_pointer, low, high)
    machine.mem_write(scroller + SCROLLER_RANGE, _WORD.pack(new))
    machine.mem_write(scroller + SCROLLER_PINCH, _FLOAT.pack(_value(new) * _PINCH))
    machine.mem_write(map_pointer + MAP_RANGE, _WORD.pack(new))
    st.widened += 1
    if st.widened == 1:
        _note("on: the wheel zooms out to %.6f instead of %.6f (%s)" % (st.new_min, st.game_min, VERSION))
    return map_pointer


def _after(runtime, map_pointer):
    """Record how far out the camera is now (for the report)."""
    machine = runtime.machine
    camera = _WORD.unpack(bytes(machine.mem_read(map_pointer + MAP_CAMERA, 4)))[0]
    if not camera:
        return
    zoom = _FLOAT.unpack(bytes(machine.mem_read(camera + CAMERA_ZOOM, 4)))[0]
    if S.lowest is None or zoom < S.lowest:
        S.lowest = zoom
    if S.game_min is not None and zoom < S.game_min * (1.0 - SAME):
        S.beyond += 1


def _put_back(runtime):
    """Give the current map the game's own min again where this file's number is still in place. Returns notes."""
    problems = []
    try:
        found = _locate(runtime) if runtime is not None else None
        if found is None:
            return problems
        machine, map_pointer, scroller = found
        numbers = _numbers(machine, map_pointer)
        if numbers is None:
            return problems
        game, new = numbers
        low, high = _PAIR.unpack(bytes(machine.mem_read(map_pointer + MAP_RANGE, 8)))
        if _PAIR.unpack(bytes(machine.mem_read(scroller + SCROLLER_RANGE, 8))) == (new, high):
            machine.mem_write(scroller + SCROLLER_RANGE, _WORD.pack(game))
            machine.mem_write(scroller + SCROLLER_PINCH, _FLOAT.pack(_value(game) * _PINCH))
        if low == new:
            machine.mem_write(map_pointer + MAP_RANGE, _WORD.pack(game))
    except Exception as error:
        problems.append(_describe(error))
    return problems


def _restore_function():
    try:
        if S.module is not None and S.module.__dict__.get("zoom") is S.wrapper:
            S.module.zoom = S.original
    except Exception as error:
        _note("could not put the game's zoom() back: %s" % _describe(error))


def _refuse(reason):
    S.state, S.why = "refused", reason
    _restore_function()
    _note("stays off; the game's own wheel zoom runs unchanged: " + reason)


def _fail(error):
    S.errors += 1
    S.state, S.why = "failed", _describe(error)
    problems = _put_back(S.runtime)
    _restore_function()
    _note("switched itself off after an error; the game's own wheel zoom runs from now on: %s%s"
          % (S.why, ("; putting back failed: " + "; ".join(problems)) if problems else ""))


# ---------------------------------------------------------------- the wrapper

def _make_zoom(original):
    def zoom(runtime, steps):
        map_pointer = None
        if S.state == "on":
            try:
                wanted = steps < 0 and math.isfinite(steps)      # only zooming out can need the wider limit
            except Exception:
                wanted = False                       # the game's zoom() says what is wrong with steps
            if wanted:
                try:
                    map_pointer = _before(runtime)
                except Exception as error:
                    S.runtime = runtime
                    _fail(error)
                    map_pointer = None
        result = original(runtime, steps)
        if map_pointer is not None and S.state == "on":
            try:
                _after(runtime, map_pointer)
            except Exception as error:
                _fail(error)
        return result

    zoom.__wrapped__ = original
    zoom._nemo_zoom = True
    return zoom


# ---------------------------------------------------------------- apply / uninstall / summary

def _examine(camera_zoom, desktop_input):
    """None when the game's wheel path is the one this file was written for, else why not."""
    current = camera_zoom.__dict__.get("zoom")
    if getattr(current, "_nemo_zoom", False):
        return "camera_zoom.zoom is already wrapped by another copy of this file"
    for name, wanted in GAME_NAMES.items():
        if camera_zoom.__dict__.get(name) != wanted:
            return "camera_zoom.%s is not %r" % (name, wanted)
    if camera_zoom.__dict__.get("BASE") != BASE:
        return "camera_zoom.BASE is not %#x" % BASE
    owner = getattr(desktop_input, "DesktopInput", None)
    return (shape_problem("camera_zoom:zoom", current)
            or shape_problem("desktop_input:DesktopInput.zoom", getattr(owner, "__dict__", {}).get("zoom")))


def apply(notes=None):
    """Wrap camera_zoom.zoom if NEMO_FIX_ZOOM is exactly '1'. True when on. Never raises."""
    try:
        if notes is not None:
            S.notes = notes
        if os.environ.get(SWITCH) != "1":
            if not S.applied:
                S.state = "switched off"
            return False
        if S.applied:
            return S.state == "on"
        S.applied = True
        import camera_zoom
        import desktop_input
        problem = _examine(camera_zoom, desktop_input)
        if problem:
            S.state, S.why = "refused", problem
            _note("stays off; the game's own wheel zoom runs unchanged: " + problem)
            return False
        S.module, S.original = camera_zoom, camera_zoom.zoom
        S.wrapper = _make_zoom(S.original)
        camera_zoom.zoom = S.wrapper
        S.state = "on"
        return True
    except Exception as error:
        S.state, S.why = "failed", "could not be started: %s" % _describe(error)
        _note(S.why)
        return False


def uninstall():
    """Put the game's zoom() back, and the game's own min in the current map. Never raises."""
    try:
        if S.state in ("on", "failed", "refused"):
            problems = _put_back(S.runtime)
            _restore_function()
            S.state, S.why = "uninstalled", "uninstall() was called" + (
                ("; putting back failed: " + "; ".join(problems)) if problems else "")
    except Exception as error:
        _note("uninstall: %s" % _describe(error))


def summary():
    """The 'zoom' entry of the session report: plain JSON values only. Never raises."""
    try:
        return {"version": VERSION, "switch": SWITCH, "factor": FACTOR, "state": S.state, "why": S.why,
                "code_checked": S.checked, "wheel_calls": S.wheel_calls, "widened": S.widened, "kept": S.kept,
                "custom_range": S.custom_range, "no_map": S.no_map, "unexpected": S.unexpected,
                "errors": S.errors, "game_min": S.game_min, "new_min": S.new_min, "lowest_zoom": S.lowest,
                "beyond_game_limit": S.beyond}
    except Exception as error:
        return {"version": VERSION, "error": _describe(error)}
