"""Faster answer for guest stat() of a file that does not exist - part of KL's local package for
Nemo's Reef Revival (2026-12-07).

OPT-IN: it runs only when the environment has NEMO_FIX_STAT=1 (exactly "1"). Without it apply() returns
False and changes nothing.

Why
    The game asks "does this file exist?" thousands of times while it loads a screen: its resolver tries
    "@/cache/<name>" in the data folder before the APK (libsdr.so Resolver::fileExists 0xa5bc34 via
    preResolvedFileExists 0xa5c8cc). On KL's PC the data folder holds 14 files, so nearly every answer is
    "no". guest_files.GuestFiles.stat_arm32 answers through Path.resolve() (Windows realpath) and then
    stat(): about 400 microseconds for a missing file, against about 32 for a plain os.stat of the same
    path (measured on this PC). The collection book made 2,136 such calls in one frame (909 ms).

What it does
    It wraps GuestFiles.stat_arm32 (the class attribute, so the measuring core's file_stat timer, applied
    later, still times it). For a guest path that is plainly inside the data mount it first does ONE
    os.stat on the path joined by text. Only when that says FileNotFoundError does it answer at once: it
    adds the same {"operation": "stat", "path": name} event the original adds and raises that same
    FileNotFoundError (errno ENOENT; native_platform.py turns it into -1 with errno ENOENT, as before).
    Every other case - the file exists, any other error, the APK path, the music folder, any path with
    '..', '.', '\\', ':', a reserved Windows name, a name ending in '.' or ' ', unusual characters or a long
    path - goes to the original unchanged. Nothing is cached, so nothing can go stale.

Why that is the same answer
    The original joins the same text and resolves links. The join by text follows the same links when
    os.stat runs, so "missing" by text means "missing" after resolving - except where a link inside the
    data folder points outside it: there the original answers EACCES. So at install the data folder is
    walked once: any link or junction in it keeps this file off. The first 64 fast answers and every
    200th after are checked against the original (the original's answer is then the one used); any
    difference switches this file off for the session.

Undo: start the game without NEMO_FIX_STAT=1. Python 3.12 to 3.14, standard library only.
"""
import os
import time

VERSION = "KL local package 2026-12-07 / stat fast path 1"
SWITCH = "NEMO_FIX_STAT"
DATA_PATH = "/desktop/data"
MUSIC_PREFIX = DATA_PATH + "/.cache/cache/music/"
PROVE_FIRST = 64
AUDIT_EVERY = 200
MAX_HOST_PATH = 240
MAX_WALK = 20000
RESERVED = frozenset(["CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"]
                     + ["COM%d" % n for n in range(10)] + ["LPT%d" % n for n in range(10)])
ALLOWED = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-.@#~+=,()[]{}!$%&' ")


class _State:
    def __init__(self):
        self.applied = False
        self.state = "off"          # off / on / stopped
        self.stop_reason = None
        self.notes = None
        self.holder = None
        self.original = None
        self.wrapper = None
        self.checked_folders = {}   # data folder text -> True when it holds no link
        self.c = {"calls": 0, "fast_missing": 0, "to_original": 0, "proved": 0, "audited": 0,
                  "differences": 0, "errors": 0, "fast_seconds": 0.0}


S = _State()


def _note(text):
    try:
        if S.notes is not None and len(S.notes) < 400:
            S.notes.append("stat fast path: " + str(text))
    except Exception:
        pass


def _segments(name):
    """The parts of a guest path that may be joined by text, or None when the original must answer."""
    if type(name) is not str or not name.startswith(DATA_PATH + "/") or name.startswith(MUSIC_PREFIX):
        return None
    relative = name[len(DATA_PATH):].lstrip("/")
    if not relative or relative.endswith("/"):
        return None
    parts = relative.split("/")
    for part in parts:
        if not part or part[-1] in ". " or not ALLOWED.issuperset(part):     # also stops "." and ".."
            return None
        if part.split(".", 1)[0].upper().rstrip(" ") in RESERVED:
            return None
    return parts


def _folder_has_no_links(folder):
    known = S.checked_folders.get(folder)
    if known is not None:
        return known
    clean = True
    seen = 0
    for directory, subfolders, files in os.walk(folder, followlinks=False):
        for entry in subfolders + files:
            seen += 1
            path = os.path.join(directory, entry)
            if os.path.islink(path) or (hasattr(os.path, "isjunction") and os.path.isjunction(path)):
                clean = False
            else:
                try:
                    attributes = getattr(os.lstat(path), "st_file_attributes", 0)
                except OSError:
                    attributes = 0
                if attributes & 0x400:      # FILE_ATTRIBUTE_REPARSE_POINT
                    clean = False
            if not clean or seen > MAX_WALK:
                break
        if not clean or seen > MAX_WALK:
            break
    if seen > MAX_WALK:
        clean = False
        _note("the data folder holds more than %d entries; not walked to the end, so stays off" % MAX_WALK)
    S.checked_folders[folder] = clean
    if not clean:
        _note("the data folder holds a link or junction; the original answers every stat")
    return clean


def _differ(text):
    S.c["differences"] += 1
    _switch_off("difference from the original: %s" % text)


def _switch_off(reason):
    if S.state == "on":
        S.state = "stopped"
        S.stop_reason = reason
        _note("switched off: %s" % reason)


def _make_wrapper(original):
    clock = time.perf_counter
    state = S

    def stat_arm32(self, name):
        st = state
        if st.state != "on":
            return original(self, name)
        c = st.c
        c["calls"] += 1
        try:
            parts = _segments(name)
            folder = None
            if parts is not None:
                folder = os.fspath(self.data)
                if len(folder) + len(name) > MAX_HOST_PATH or not _folder_has_no_links(folder):
                    parts = None
        except Exception as error:
            c["errors"] += 1
            _switch_off("error before the stat: %s: %s" % (type(error).__name__, error))
            return original(self, name)
        if parts is None:
            c["to_original"] += 1
            return original(self, name)
        began = clock()
        try:
            os.stat(os.path.join(folder, *parts))
        except FileNotFoundError as error:
            missing = error
        except OSError:
            c["to_original"] += 1
            return original(self, name)
        else:
            c["to_original"] += 1
            return original(self, name)
        hits = c["fast_missing"] + 1
        if c["proved"] < PROVE_FIRST or hits % AUDIT_EVERY == 0:
            # the original answers this one; the fast check only has to agree with it
            c["proved" if c["proved"] < PROVE_FIRST else "audited"] += 1
            c["fast_missing"] = hits
            try:
                value = original(self, name)
            except FileNotFoundError as theirs:
                if getattr(theirs, "errno", None) != getattr(missing, "errno", None):
                    _differ("the original raised errno %r, the fast check %r"
                            % (getattr(theirs, "errno", None), getattr(missing, "errno", None)))
                raise
            except BaseException as theirs:
                _differ("the original raised %s" % type(theirs).__name__)
                raise
            _differ("the original found the file")
            return value
        c["fast_missing"] = hits
        self.events.append({"operation": "stat", "path": name})
        c["fast_seconds"] += clock() - began
        raise missing
    stat_arm32._nemo_statfast = True
    return stat_arm32


def summary():
    c = dict(S.c)
    c["fast_seconds"] = round(c["fast_seconds"], 3)
    c["answered_fast"] = c["fast_missing"] - c["proved"] - c["audited"]
    return {"version": VERSION, "applied": S.applied, "state": S.state, "stopped_because": S.stop_reason,
            "counters": c}


def uninstall():
    try:
        if S.state == "on":
            S.state = "stopped"
            S.stop_reason = S.stop_reason or "uninstall()"
        holder = S.holder
        if holder is not None and holder.__dict__.get("stat_arm32") is S.wrapper:
            holder.stat_arm32 = S.original
    except Exception as error:
        _note("uninstall: %s: %s" % (type(error).__name__, error))


def apply(notes=None):
    """Switch on if NEMO_FIX_STAT is exactly '1'. True when on. Never raises."""
    try:
        if notes is not None:
            S.notes = notes
        if S.applied:
            return S.state == "on"
        if os.environ.get(SWITCH) != "1":
            return False
        import guest_files
        holder = guest_files.GuestFiles
        current = holder.__dict__.get("stat_arm32")
        if current is None or getattr(current, "_nemo_statfast", False):
            return False
        if getattr(guest_files, "DATA_PATH", None) != DATA_PATH:
            S.stop_reason = "guest_files.DATA_PATH is not %s" % DATA_PATH
            _note("stays off: " + S.stop_reason)
            return False
        S.holder, S.original = holder, current
        S.wrapper = _make_wrapper(current)
        holder.stat_arm32 = S.wrapper
        S.state = "on"
        S.applied = True
        _note("on (%s)" % VERSION)
        return True
    except Exception as error:
        S.state = "off"
        S.stop_reason = "could not be switched on: %s: %s" % (type(error).__name__, error)
        _note(S.stop_reason)
        return False
