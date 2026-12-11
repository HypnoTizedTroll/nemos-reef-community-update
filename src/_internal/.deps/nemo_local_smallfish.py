"""Hide the small fish when zoomed out, as the original game did - part of KL's local package (2026-12-10).

KL 2026-12-10: "an option to be able to hide the smaller fish as in the original game when fully zoomed out as an
option in setting too."

OPT-IN: it runs only when the environment has NEMO_FIX_SMALLFISH exactly '1'. Otherwise apply() returns False and
changes nothing. Even then the fish are hidden only while the player's setting "hide_small_fish" is true.

What the original did (diagnosis/2026-12-10_smallfish-build/study.md, libsdr.so of nemo.apk):
    EntityFish::{ctor} (0x2a5384) sets the fade flag Entity+0xf0 on every fish that is not a friend, guest, rare or
    treasure fish: the 25 small "ambient" fish (Ordinary, Reef, Beaked, Firefish and their colours).
    Entity::update (0x24f5b2) calls Entity::updateLodAlpha only when IsoMap+0x150 and Entity+0xf0 are set; it moves
    Entity+0xec by 0.05 per update toward 0 while the camera zoom is below IsoMap+0x170 (the IsoMap constructor puts
    getZoomFromPercent(25) there: 0.75 on the 960-wide picture) and back toward 1 above it. EntityFish::update hides
    the fish's drawable (and shadow) when that reaches 0 and shows it again above 0; IsoMap::onDrawablePreRender uses
    it as the fish's alpha. Hidden = not drawn.
What the Revival changed: desktop/gameplay_compatibility.py writes a nop (c046) over that one store at start, so no
fish ever fades ("Small ambient fish no longer fade away when you zoom out", CHANGES.md).

How: apply() wraps frame_pacing.wait_for_frame. At the first frame boundary it finds the game's runtime (as
nemo_local_bubbles.py does), checks the game's code in guest memory (CODE_RANGES, SHA-256 from the APK; the symbol
IsoMap::m_Instance) and puts the original 2 bytes (a354) back at 0x2a5384 if they are the Revival's nop. From then on
every small fish built carries the original fade flag. At every frame boundary (3 small reads) it makes the current
map follow the setting:
    setting on                       IsoMap+0x150 = 1, IsoMap+0x170 = the map's own threshold: the original look
    setting off, never on this map   IsoMap+0x150 = 0: no fish fades (as the Revival)
    setting off after on (same map)  IsoMap+0x170 = 0.0: hidden fish fade back in and are shown (the game's show code
                                     runs only while +0x150 = 1, so it stays 1 on this map)
A new map (other pointer, or the constructor's values back in the two fields) is noticed at the next frame boundary.
The setting file is looked at no more than once per second; a missing file or key is off; a damaged file keeps the
last good value. Unknown values in a map: it is left alone (one note). Any error: it switches itself off, every fish
of the current map is shown again and the Revival's nop goes back; a note says why.

Counters for the session report: summary(). Undo: start the game without NEMO_FIX_SMALLFISH=1 (everything lives in
game memory only; nothing is saved). uninstall() puts the Revival's behaviour back.
Runs on Python 3.12 to 3.14; standard library only (hashlib, json, math, os, struct, sys, time).
"""
import math
import os
import struct
import sys
import time

VERSION = "KL local package 2026-12-10 / small fish 1 (the original zoom-out fade, as an option)"
SWITCH = "NEMO_FIX_SMALLFISH"
SETTING_KEY = "hide_small_fish"
# The settings panel's file (NEMO_FIX_SOUND, diagnosis/2026-12-10_sound-build/plan.md: written atomically) in the
# game's desktop folder (%LOCALAPPDATA%/NemosReef, or NEMO_DESKTOP_HOME).
SETTINGS_NAME = "nemo_settings.json"
POLL_SECONDS = 1.0
MAX_SETTINGS_BYTES = 65536
MAX_NOTES = 20
SEARCH_TRIES = 600
SEARCH_DEPTH = 32                  # frames above the frame wrapper searched for 'runtime' (bubbles uses 24)

BASE = 0x01000000                  # load address of libsdr.so in the guest (smoke_original.BASE)
MAP_INSTANCE = "_ZN6IsoMap10m_InstanceE"
MAP_INSTANCE_ADDRESS = 0xc49c9c
SITE = 0x2a5384                    # EntityFish::{ctor}: strb r3, [r4, r2] (Entity+0xf0 = 1 for the small fish)
ORIGINAL_STORE = bytes.fromhex("a354")
REVIVAL_NOP = bytes.fromhex("c046")      # gameplay_compatibility.FISH_VISIBILITY
MAP_LOD = 0x150                    # IsoMap+0x150: byte, fading on for the whole map (constructor: 1)
MAP_THRESHOLD = 0x170              # IsoMap+0x170: float, fade below this zoom (constructor: getZoomFromPercent(25))
ZERO_BITS = 0x00000000

# (library address, length, SHA-256 of the bytes in nemo.apk lib/armeabi/libsdr.so); no relocation falls inside any
# of them (q/q_fingerprint_smallfish.py --check), so guest memory must hold the same bytes.
CODE_RANGES = (
    (0x24f4a8, 0x0c8, "c4c2cec3a4ebf116f0a8fa48c9bb145c80d2d5b51f0f7b8e06270ed7d6874c4d"),  # Entity::updateLodAlpha
    (0x24f584, 0x074, "d775cdd40c6d6151a50628615df41055884675dde2f131fc46379465f9cc40b0"),  # Entity::update
    (0x2a1b34, 0x0c6, "7f44863f30d9952d448e3f34416be2c41727a141c2dd9e92747fdc5b25340f08"),  # EntityFish::update LOD
    (0x2a526a, 0x11a, "14e212ac5b19171ffda34523d3e9a1ccfe94d4f32a06515217cad488cacb52ca"),  # EntityFish::{ctor} kinds
    (0x1a6620, 0x03a, "a0e08ee41364fa2373ad28a77fa8def3544d490f0c331f6a301984ed1fcc45d6"),  # IsoMap::{ctor} +0x150=1
    (0x1a675a, 0x084, "2ef453c476ab1547a94fb357ce5f1948c960b981fb960f5a04e066ee26c7b2e6"),  # IsoMap::{ctor} +0x170
    (0x1a6868, 0x004, "7b5162138ba6d8ae67efbf14d2266a9b11a531bf8e8b090e4bb2586f8f87a52e"),  # its literal 25.0
    (0x1a55d4, 0x034, "c11e65cf50d91591db29cda77bcedbdf883616baf7d6ca455bf467cf49be63c3"),  # getZoomFromPercent
    (0x1a41c8, 0x0f0, "950e138cac7845ab045f2e1721df59ff1f844c3e3a2e85a9e8cc452353a0c5bb"),  # onDrawablePreRender
)
_WORD = struct.Struct("<I")
_FLOAT = struct.Struct("<f")


def _value(bits):
    return _FLOAT.unpack(_WORD.pack(bits))[0]


class _State:
    def __init__(self):
        self.notes = None
        self.noted = 0
        self.applied = False
        self.phase = "off"             # off / switched off / wait / on / failed / uninstalled
        self.why = None
        self.frame_module = self.frame_previous = self.frame_wrapper = None
        self.runtime = None
        self.searched = 0
        self.checked = False
        self.site = None               # restored / already original / put back / stuck (install failed, not undone)
        self.restored = False
        self.clock = time.monotonic
        self.settings_path = None
        self.last_poll = None
        self.seen = None               # (mtime_ns, size) of the settings file last read
        self.setting = False
        self.setting_file = "not looked at"
        self.reads = self.damaged = self.polls = 0
        self.map = None                # current map pointer
        self.mode = None               # fresh / on / after
        self.game_bits = None          # the current map's own threshold
        self.expect = None             # (lod byte, threshold bits) this file left in the current map
        self.maps = self.unexpected = self.switched_on = self.frames = self.errors = 0


S = _State()


def _note(text):
    try:
        if S.notes is not None and S.noted < MAX_NOTES and len(S.notes) < 400:
            S.notes.append("small fish: " + str(text))
            S.noted += 1
    except Exception:
        pass


def _describe(error):
    try:
        return "%s: %s" % (type(error).__name__, error)
    except Exception:
        return "an error that could not be described"


# ---------------------------------------------------------------- the setting

def _default_settings_path():
    try:
        import desktop_paths
        return os.path.join(str(desktop_paths.desktop_directory()), SETTINGS_NAME)
    except Exception as error:
        _note("the settings folder is not known (%s); the setting counts as off" % _describe(error))
        return None


def _poll_setting():
    """The setting as the file says now; at most one look per POLL_SECONDS. Never raises."""
    now = S.clock()
    if S.last_poll is not None and now - S.last_poll < POLL_SECONDS:
        return S.setting
    S.last_poll = now
    S.polls += 1
    path = S.settings_path
    if not path:
        S.setting, S.setting_file = False, "no path"
        return False
    try:
        info = os.stat(path)
    except FileNotFoundError:
        S.setting, S.setting_file, S.seen = False, "missing", None
        return False
    except OSError as error:
        S.damaged += 1
        S.setting_file = "unreadable (%s)" % type(error).__name__
        return S.setting
    stamp = (info.st_mtime_ns, info.st_size)
    if stamp == S.seen:
        return S.setting
    try:
        if info.st_size > MAX_SETTINGS_BYTES:
            raise ValueError("the file is larger than %d bytes" % MAX_SETTINGS_BYTES)
        import json
        with open(path, "r", encoding="utf-8") as source:
            data = json.loads(source.read(MAX_SETTINGS_BYTES + 1))
        if not isinstance(data, dict):
            raise ValueError("the file does not hold a JSON object")
    except Exception as error:
        S.damaged += 1
        S.setting_file = "damaged (%s); last good value kept" % type(error).__name__
        if S.damaged == 1:
            _note("the settings file could not be read (%s); the last good value is kept" % _describe(error))
        return S.setting
    S.reads += 1
    S.seen = stamp
    S.setting = data.get(SETTING_KEY) is True
    S.setting_file = "read"
    return S.setting


# ---------------------------------------------------------------- the game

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


def _write_code(machine, data):
    address = BASE + SITE
    machine.mem_write(address, data)                       # the fast engine's mem_write drops its compiled copy
    remove = getattr(machine, "ctl_remove_cache", None)
    if callable(remove):
        remove(address, address + len(data))               # as gameplay_compatibility.install does


def _take_back(machine, error):
    """After a failed write: the Revival's nop back at the site. Returns why the install stopped."""
    try:
        machine.mem_write(BASE + SITE, REVIVAL_NOP)
        if bytes(machine.mem_read(BASE + SITE, 2)) != REVIVAL_NOP:
            raise RuntimeError("the nop did not read back")
    except Exception as second:
        S.site = "stuck"
        return "putting the original store back failed (%s), and so did taking it out again (%s)" % (
            _describe(error), _describe(second))
    try:
        remove = getattr(machine, "ctl_remove_cache", None)
        if callable(remove):
            remove(BASE + SITE, BASE + SITE + 2)
    except Exception:
        pass                                               # best effort: the fast engine's mem_write already dropped it
    return "putting the original store back failed (%s); the nop is back" % _describe(error)


def _install(runtime):
    """Check the code and put the original store back. None when done, else why not (nothing left changed)."""
    problem = _check_code(runtime)
    if problem:
        return problem
    machine = runtime.machine
    here = bytes(machine.mem_read(BASE + SITE, 2))
    if here == REVIVAL_NOP:
        try:
            _write_code(machine, ORIGINAL_STORE)
            if bytes(machine.mem_read(BASE + SITE, 2)) != ORIGINAL_STORE:
                raise RuntimeError("the original store did not read back")
        except Exception as error:
            return _take_back(machine, error)
        S.site, S.restored = "restored", True
    elif here == ORIGINAL_STORE:
        S.site = "already original"
    else:
        return "the bytes at %#x are %s, neither the original store nor the Revival's nop" % (SITE, here.hex())
    S.checked = True
    S.runtime = runtime
    S.settings_path = S.settings_path or _default_settings_path()
    return None


def _read_map(machine, pointer):
    lod = bytes(machine.mem_read(pointer + MAP_LOD, 1))[0]
    bits = _WORD.unpack(bytes(machine.mem_read(pointer + MAP_THRESHOLD, 4)))[0]
    return lod, bits


def _plausible(lod, bits):
    value = _value(bits)
    return lod == 1 and math.isfinite(value) and 0.0 < value < 10.0


def _tick(runtime):
    """Make the current map follow the setting (called at every frame boundary, outside the game's code)."""
    wanted = _poll_setting()
    machine = runtime.machine
    S.frames += 1
    pointer = _WORD.unpack(bytes(machine.mem_read(BASE + MAP_INSTANCE_ADDRESS, 4)))[0]
    if not pointer:
        S.map = S.expect = None
        return
    lod, bits = _read_map(machine, pointer)
    if pointer != S.map or (S.expect is not None and (lod, bits) != S.expect):
        S.map, S.expect, S.mode = pointer, None, None
        if not _plausible(lod, bits):
            S.unexpected += 1
            if S.unexpected == 1:
                _note("left a map alone, values it does not know: +0x150 %d, +0x170 %08x" % (lod, bits))
            S.expect = (lod, bits)                      # same values again = same map, still left alone
            return
        S.maps += 1
        S.mode, S.game_bits = "fresh", bits
    if S.mode is None:
        return                                          # a map left alone
    if wanted:
        if S.mode != "on":
            S.switched_on += 1
        S.mode = "on"
        want = (1, S.game_bits)
    elif S.mode == "fresh":
        want = (0, S.game_bits)
    else:
        S.mode = "after"
        want = (1, ZERO_BITS)
    if want[0] != lod:
        machine.mem_write(pointer + MAP_LOD, bytes([want[0]]))
    if want[1] != bits:
        machine.mem_write(pointer + MAP_THRESHOLD, _WORD.pack(want[1]))
    S.expect = want


def _put_back(runtime):
    """The Revival's behaviour again: every fish of the current map shown, the nop back. Returns problems."""
    problems = []
    if runtime is None:
        return problems
    machine = runtime.machine
    try:
        pointer = S.map
        # only a map that still holds what this file left in it (a rebuilt or freed one would not)
        if pointer is not None and S.mode in ("on", "after") and _read_map(machine, pointer) == S.expect:
            machine.mem_write(pointer + MAP_LOD, bytes([1]))
            machine.mem_write(pointer + MAP_THRESHOLD, _WORD.pack(ZERO_BITS))
            S.mode, S.expect = "after", (1, ZERO_BITS)
    except Exception as error:
        problems.append("map: %s" % _describe(error))
    try:
        if S.restored and bytes(machine.mem_read(BASE + SITE, 2)) == ORIGINAL_STORE:
            _write_code(machine, REVIVAL_NOP)
            S.restored = False
            S.site = "put back"
    except Exception as error:
        problems.append("code: %s" % _describe(error))
    return problems


def _fail(error):
    S.errors += 1
    S.phase, S.why = "failed", _describe(error)
    problems = _put_back(S.runtime)
    _note("switched itself off after an error; no fish is hidden from now on: %s%s"
          % (S.why, ("; putting back failed: " + "; ".join(problems)) if problems else ""))


# ---------------------------------------------------------------- the frame boundary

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


def _frame_end_with(runtime):
    if S.phase != "on":
        return
    try:
        _tick(runtime)
    except Exception as error:
        _fail(error)


def _frame_end():
    if S.phase == "wait":
        runtime = _find_runtime()
        if runtime is None:
            if S.searched >= SEARCH_TRIES:
                S.phase, S.why = "off", "the game's runtime was not found"
                _note("the game's runtime was not found; stays off")
            return
        try:
            problem = _install(runtime)
        except Exception as error:
            problem = "installing failed: %s" % _describe(error)
        if problem:
            S.phase, S.why = "refused", str(problem)[:300]
            if S.site == "stuck":
                _note("stays off, but the original store could not be taken out again (small fish fade "
                      "when zoomed out until the game restarts): " + S.why)
            else:
                _note("stays off; the Revival's fish visibility is unchanged: " + S.why)
            return
        S.phase = "on"
        _note("on (%s): code checked, store %s; follows %r in %s" % (VERSION, S.site, SETTING_KEY, SETTINGS_NAME))
    if S.phase == "on":
        _frame_end_with(S.runtime)


def _make_frame_hook(original):
    def wait_for_frame(*args, **kwargs):
        try:
            return original(*args, **kwargs)
        finally:
            try:
                _frame_end()
            except Exception as error:
                _fail(error)
    wait_for_frame.__wrapped__ = original
    wait_for_frame._nemo_smallfish = True
    return wait_for_frame


# ---------------------------------------------------------------- apply / uninstall / summary

def apply(notes=None):
    """Wrap frame_pacing.wait_for_frame if NEMO_FIX_SMALLFISH is exactly '1'. True when waiting or on. Never raises."""
    try:
        if notes is not None:
            S.notes = notes
        if os.environ.get(SWITCH) != "1":
            if not S.applied:
                S.phase = "switched off"
            return False
        if S.applied:
            return S.phase in ("wait", "on")
        S.applied = True
        import frame_pacing
        current = frame_pacing.wait_for_frame
        if getattr(current, "_nemo_smallfish", False):
            S.phase, S.why = "refused", "frame_pacing.wait_for_frame is already wrapped by another copy of this file"
            return False
        S.frame_module, S.frame_previous = frame_pacing, current
        S.frame_wrapper = _make_frame_hook(current)
        S.phase = "wait"
        frame_pacing.wait_for_frame = S.frame_wrapper
        return True
    except Exception as error:
        S.phase, S.why = "failed", "could not be started: %s" % _describe(error)
        _note(S.why)
        return False


def uninstall():
    """Put the Revival's behaviour and the frame function back (call between frames). Never raises."""
    try:
        if S.phase in ("on", "wait", "failed", "refused"):
            problems = _put_back(S.runtime)
            S.phase, S.why = "uninstalled", "uninstall() was called" + (
                ("; putting back failed: " + "; ".join(problems)) if problems else "")
        module, wrapper = S.frame_module, S.frame_wrapper
        if module is not None and wrapper is not None and getattr(module, "wait_for_frame", None) is wrapper:
            module.wait_for_frame = S.frame_previous
            S.frame_wrapper = None
    except Exception as error:
        _note("uninstall: %s" % _describe(error))


def summary():
    """The 'small_fish' entry of the session report: plain JSON values only. Never raises."""
    try:
        return {"version": VERSION, "switch": SWITCH, "state": S.phase, "why": S.why, "code_checked": S.checked,
                "site": S.site, "setting_key": SETTING_KEY, "setting": S.setting, "setting_file": S.setting_file,
                "setting_polls": S.polls, "setting_reads": S.reads, "setting_damaged": S.damaged,
                "maps_seen": S.maps, "mode": S.mode, "switched_on": S.switched_on,
                "game_threshold": None if S.game_bits is None else _value(S.game_bits),
                "frames": S.frames, "unexpected": S.unexpected, "errors": S.errors}
    except Exception as error:
        return {"version": VERSION, "error": _describe(error)}
