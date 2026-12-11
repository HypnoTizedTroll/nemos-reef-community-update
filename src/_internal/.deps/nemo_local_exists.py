"""Checked fast file-exists - part of KL's local package for Nemo's Reef Revival (2026-12-10).

OPT-IN: it runs only when the environment has NEMO_FIX_EXISTS exactly '1'. Otherwise apply() returns False and
changes nothing (no wrapper, no hook, nothing imported beyond os and sys).

Why
    Before loading a picture or a model the game asks Resolver::preResolvedFileExists (libsdr.so 0xa5c8cc) whether a
    file is there, about 2,100 times when the fish book first opens, every answer "no" (study
    diagnosis/2026-12-10_perf3-study, rank 3). Each question builds strings in the emulated code ("assets/" + name,
    split and joined again by normalizePath, converted to a std::string), takes a lock and frees it all again: about
    0.4 ms each, about 0.9 s of the first book opening and about 2 s of loading. The answer itself is one look-up.

What it does while on (the developer's own "acceleration" way, as reference desktop/zip_lookup_acceleration.py)
    At the first frame end it checks that the game's code of the routine and of everything it calls for these names
    is the code read from the APK (CODE_RANGES, SHA-256), that the game's own zip look-up acceleration and stat are
    the versions this file was written for (shapes), and puts code hooks on the routine's entry and exit (and on two
    points inside, used only while comparing). At the entry it reads the asked name (an sdr::String) and answers
    only names it covers; everything else runs the game's routine unchanged:
      * names of printable ASCII (0x20-0x7e) only;
      * "@name": the file <the game's cache folder> + name - the game's own runtime.files.stat_arm32 says whether
        it is there (so NEMO_FIX_STAT applies as before); when it is not, the guest errno is written exactly as the
        game's stat import writes it;
      * other names without an empty, "." or ".." part and without a backslash (normalizePath then changes
        nothing): "assets/" + name looked up in the game's own index of the APK directory, the same look-up, cache
        and conditions as zip_lookup_acceleration (archive unchanged, acceleration on); on a miss the archive's
        error is set to (9, 0) as there. Names starting "~", an unopened APK or anything unusual: the game runs it.
    An answer is r0 = 1 or 0 and a return to the caller through the game's own runtime.return_value.

Self-checking
    For each of the two kinds ("cache", "zip") the first SELF_CHECK calls run the game's routine and are compared
    with this file's answer: the result, the path or normalised name the routine built (read at the points inside),
    the guest errno ("cache" misses) and the archive's error ("zip" misses). Only then does it answer that kind
    itself; after that one call in AUDIT_EVERY of each kind is compared again. Any difference, doubt or error: the
    game's routine runs every call from then on, and the hooks come off at the next frame end.

Differences it accepts: the guest's temporary strings and heap blocks are not made (the heap ends the same, maybe
laid out differently); the lock around the stat is not taken (the host stat needs none; a guest thread holding it
is not waited for); the stat record is not written into the routine's own (dead) stack space.

Counters for the session report: summary(). Undo: start the game without NEMO_FIX_EXISTS=1.
Python 3.12 to 3.14; standard library and the game's own modules only.
"""
import os
import sys

VERSION = "KL local package 2026-12-10 / checked fast file-exists 1"
SWITCH = "NEMO_FIX_EXISTS"
BASE = 0x01000000                   # load address of libsdr.so (reference smoke_original.py:25)
ENTRY = BASE + 0xa5c8cc             # Resolver::preResolvedFileExists(const String&), first instruction
EXIT = BASE + 0xa5c950              # its 'pop {r4,r5,r6,pc}': r0 = the answer, SP = SP at entry - 16
AFTER_NORMALIZE = BASE + 0xa5c902   # normalizePath returned: the normalised name at SP + 0x28 (SP = entry - 72)
AFTER_RESOLVE = BASE + 0xa5c95a     # resolvePreResolvedFileName returned: the full path at SP + 8
EXIT_DROP, INNER_DROP = 16, 72
CACHE_PATH = BASE + 0xfcca20        # Resolver::_cachePath (an sdr::String), what cacheDirectory() copies
ZIP = BASE + 0xfcca1c               # Resolver::_zip (sdr::io::Zip*, the zip_t* at +4)
CODE_RANGES = (   # libsdr.so offsets, sizes and SHA-256 from the APK (2026-12-10)
    (0xa5c8cc, 248, "cad599cde32fd43a185276198a8b20cbab6ba1b5b9ad09ba0be912ec16247c6c"),   # preResolvedFileExists
    (0xa5b9e0, 216, "4840053fbc08b2a7494bf02bb3383193cf03f71d2f3f79f126a977b1e6e18084"),   # resolvePreResolvedFileName
    (0xa5b9b4, 44, "0c1c32ffcb5403065c937349cb319f6a95d12119b4160c95c1bccbe7212e8848"),    # cacheDirectory
    (0xa5bc34, 116, "896bc5559eae36998d65bf73db0ecac124cda00c271a07afff1b2504b1b5a907"),   # fileExists
    (0xa5bfd0, 56, "1615abf38e86a1d5e9a94bce9256806ad3620f0605795a762e1a48e2dd7e1843"),    # ensureZipOpen
    (0xa5f3a4, 12, "8d2305462791566a950b0e5d93d42d490a72fe890d4688d5b2f3d6fc538dc1fd"),    # zip_name_locate
    (0xa5c518, 948, "5d35185d9b2b2691176a348c013a5235c10bb385338b46d6612ee5c51a25f42d"),   # normalizePath
    (0xa576a0, 340, "437338c6ec2ad3127630391d57e35b1c12e288128362b1efeebf7a331dac1610"),   # String::split
    (0xa569f4, 124, "23ff0eb120fc967ad0d909cdc627e2310451d97c0005676d25fe0ca49c313bd3"),   # String::concat
    (0xa56908, 104, "d1d9241dcdbfac06d628052a9c06d878cc1d96e767a62553722ef2356faf633e"),   # String::substring
)
# Shapes (see nemo_local_atomics.py) of the installed bundle; the constants digest for 3.14 and 3.12.
EXPECTED = {
    "zip_lookup_acceleration:install.<locals>.lookup":
        ("zip_lookup_acceleration.py", 46, 4, 20, 0xa0e56aaf7cadd6fc, 19, 0x0af7993eb8939c40, (0x329ca4201df428f1,)),
    "guest_files:GuestFiles.stat_arm32":
        ("guest_files.py", 97, 2, 19, 0x58a3380a38177973, 8, 0x66ea7f23998862b9,
         (0x029f23d527b31ecd, 2375014657174210137)),
}
_LABELS = ("file", "first line", "arguments", "number of names", "names", "number of locals", "locals", "constants")
SELF_CHECK = {"cache": 32, "zip": 32}
AUDIT_EVERY = 256
MAX_UNITS = 512
MAX_PENDING = 16
SEARCH_DEPTH = 24
SEARCH_TRIES = 600
MAX_NOTES = 40
CHECK, LEAN = "check", "lean"


class _Hand(Exception):
    """Not covered: the game's routine runs this call. Not an error."""


class _Kind:
    __slots__ = ("name", "mode", "calls", "answered", "compared", "equal", "different", "audits", "since_audit",
                 "hits", "misses")

    def __init__(self, name):
        self.name, self.mode = name, CHECK
        self.calls = self.answered = self.compared = self.equal = self.different = self.audits = 0
        self.since_audit = self.hits = self.misses = 0

    def report(self):
        return {"phase": self.mode, "calls": self.calls, "answered": self.answered, "compared": self.compared,
                "equal": self.equal, "different": self.different, "audits": self.audits, "found": self.hits,
                "not_found": self.misses, "self_check": SELF_CHECK[self.name]}


class _State:
    def __init__(self):
        self.applied = False
        self.phase = "off"             # off | wait | on | stopped
        self.why = None
        self.notes = None
        self.noted = 0
        self.searched = 0
        self.runtime = self.machine = None
        self.handles = []
        self.unhook_pending = False
        self.frame_module = self.frame_previous = self.frame_wrapper = None
        self.kinds = dict((name, _Kind(name)) for name in SELF_CHECK)
        self.pending = {}
        self.hand_reasons = {}
        self.calls = self.passed_while_off = self.errors = self.frames = 0
        self.time_us = 0
        self.regs = None
        self.errno = None
        self.lookup = None


S = _State()


def _note(text):
    try:
        if S.notes is not None and S.noted < MAX_NOTES:
            S.noted += 1
            S.notes.append("fast file-exists: " + str(text))
    except Exception:
        pass


def _describe(error):
    return "%s: %s" % (type(error).__name__, str(error)[:200])


def _digest(names):
    value = 0xcbf29ce484222325
    for byte in "\n".join(sorted(names)).encode("utf-8"):
        value = ((value ^ byte) * 0x100000001b3) & 0xffffffffffffffff
    return value


def _constants(values):
    return _digest(repr(v) for v in values if type(v) in (str, float) or (type(v) is int and not 0 <= v <= 255))


def _shape_problem(key, function):
    code = getattr(function, "__code__", None)
    if code is None:
        return "%s is not a plain Python function" % key
    found = (os.path.basename(code.co_filename.replace("\\", "/")), code.co_firstlineno, code.co_argcount,
             len(code.co_names), _digest(code.co_names), len(code.co_varnames), _digest(code.co_varnames),
             _constants(code.co_consts))
    wanted = EXPECTED[key]
    differ = [label for label, here, want in zip(_LABELS, found, wanted)
              if (here not in want if label == "constants" else here != want)]
    if differ:
        return "%s is not the version this file was written for (differs in: %s)" % (key, ", ".join(differ))
    return None


def _hand(reason):
    S.hand_reasons[reason] = S.hand_reasons.get(reason, 0) + 1


# ---------------------------------------------------------------- the answer

def _word(machine, address):
    return int.from_bytes(bytes(machine.mem_read(address, 4)), "little")


def _text(machine, string):
    """The printable-ASCII text of an sdr::String, else _Hand."""
    raw = bytes(machine.mem_read(string + 4, 8))
    data, length = int.from_bytes(raw[:4], "little"), int.from_bytes(raw[4:], "little")
    if not data or not 0 < length <= MAX_UNITS:
        raise _Hand("empty, missing or long name")
    units = bytes(machine.mem_read(data, 2 * length))
    if any(units[1::2]) or not all(0x20 <= c <= 0x7e for c in units[0::2]):
        raise _Hand("not printable ASCII")
    return units[0::2].decode("ascii")


def _zip_index(runtime, machine):
    """(archive, index) as zip_lookup_acceleration's lookup would use them for flags 0, else _Hand."""
    import struct
    if not getattr(runtime, "zip_lookup_acceleration", False):
        raise _Hand("zip look-up acceleration off")
    holder = _word(machine, ZIP)
    if not holder:
        raise _Hand("APK not opened yet")
    archive = _word(machine, holder + 4)
    if not archive:
        raise _Hand("no archive")
    directory = _word(machine, archive + 28)
    if not directory:
        raise _Hand("no directory")
    entries, count = struct.unpack("<II", bytes(machine.mem_read(directory, 8)))
    if not 0 < count <= 100_000 or _word(machine, archive + 40) != count:
        raise _Hand("directory count")
    changes = _word(machine, archive + 48)
    if not changes:
        raise _Hand("no change table")
    words = memoryview(bytes(machine.mem_read(changes, count * 20))).cast("I")
    if any(words[::5]) or any(words[2::5]):
        raise _Hand("archive changed")
    key = (archive, directory, entries, count, 0)
    index = runtime.zip_lookup_cache.get(key)
    if index is None:
        index = {}
        raw = bytes(machine.mem_read(entries, count * 60))
        for n in range(count):
            pointer = struct.unpack_from("<I", raw, n * 60 + 24)[0]
            if pointer:
                index.setdefault(runtime.bytestring(pointer), n)
        runtime.zip_lookup_cache[key] = index
        runtime.zip_lookup_stats["indexes"] += 1
    return archive, index


def _predict(runtime, machine, string):
    """(kind, built text, answer, side effect) for a covered name, else _Hand. Writes nothing."""
    text = _text(machine, string)
    first = text[0]
    if first == "@":
        cache = _text(machine, CACHE_PATH)
        path = cache + text[1:]
        try:
            runtime.files.stat_arm32(path)
            return "cache", path, 1, None
        except OSError as error:
            return "cache", path, 0, S.errno.from_host(error)
    if first == "~":
        raise _Hand("document folder name")
    if text[0] == "/" or text[-1] == "/" or "\\" in text or "//" in text or any(
            part in (".", "..") for part in text.split("/")):
        raise _Hand("name normalizePath would change")
    name = "assets/" + text
    archive, index = _zip_index(runtime, machine)
    found = index.get(name.encode("ascii"), -1)
    return "zip", name, 1 if found != -1 else 0, None if found != -1 else archive + 8


def _apply_effect(runtime, machine, kind, effect):
    if effect is None:
        return
    if kind == "cache":
        runtime.word(runtime.errno_address, effect)
    else:
        machine.mem_write(effect, (9).to_bytes(4, "little") + bytes(4))   # _zip_error_set(error, ZIP_ER_NOENT, 0)


def _effect_now(runtime, machine, kind, effect):
    """What the side effect's place holds now (for comparing after the game's routine ran)."""
    if effect is None:
        return None
    if kind == "cache":
        return _word(machine, runtime.errno_address)
    return bytes(machine.mem_read(effect, 8))


# ---------------------------------------------------------------- hooks

def _on_entry(machine, address, size, data):
    import time
    started = time.perf_counter()
    try:
        S.calls += 1
        if S.phase != "on":
            S.passed_while_off += 1
            return
        runtime = S.runtime
        r0, sp = machine.reg_read(S.regs[0]), machine.reg_read(S.regs[1])
        try:
            kind_name, built, answer, effect = _predict(runtime, machine, r0)
        except _Hand as reason:
            _hand(str(reason))
            return
        kind = S.kinds[kind_name]
        kind.calls += 1
        audit = False
        if kind.mode == LEAN:
            kind.since_audit += 1
            if kind.since_audit < AUDIT_EVERY:
                _apply_effect(runtime, machine, kind_name, effect)
                if kind_name == "zip":
                    runtime.zip_lookup_stats["calls"] += 1
                kind.answered += 1
                if answer:
                    kind.hits += 1
                else:
                    kind.misses += 1
                runtime.return_value(answer)
                return
            kind.since_audit = 0
            audit = True
        if len(S.pending) >= MAX_PENDING:
            raise RuntimeError("%d compared calls entered and never left" % MAX_PENDING)
        expected_effect = None
        if effect is not None:
            expected_effect = effect if kind_name == "cache" else (9).to_bytes(4, "little") + bytes(4)
        S.pending[sp] = {"kind": kind, "built": built, "answer": answer, "effect": effect,
                         "expected_effect": expected_effect, "seen": None, "audit": audit}
    except Exception as error:
        S.errors += 1
        _stop("error at the routine's entry: %s" % _describe(error))
    finally:
        S.time_us += int((time.perf_counter() - started) * 1e6)


def _on_inner(machine, address, size, data):
    try:
        if not S.pending:
            return
        sp = machine.reg_read(S.regs[1])
        record = S.pending.get(sp + INNER_DROP)
        if record is None:
            return
        string = sp + (0x28 if address == AFTER_NORMALIZE else 8)
        try:
            record["seen"] = _text(machine, string)
        except _Hand:
            record["seen"] = "(not printable)"
    except Exception as error:
        S.errors += 1
        _stop("error inside the routine: %s" % _describe(error))


def _on_exit(machine, address, size, data):
    try:
        if not S.pending:
            return
        sp = machine.reg_read(S.regs[1])
        record = S.pending.pop(sp + EXIT_DROP, None)
        if record is None or S.phase != "on":
            return
        kind = record["kind"]
        problems = []
        if machine.reg_read(S.regs[0]) != record["answer"]:
            problems.append("answer")
        if record["seen"] != record["built"]:
            problems.append("built name")
        if record["effect"] is not None and _effect_now(S.runtime, machine, kind.name, record["effect"]) != \
                record["expected_effect"]:
            problems.append("errno" if kind.name == "cache" else "archive error")
        kind.compared += 1
        if record["audit"]:
            kind.audits += 1
        if problems:
            kind.different += 1
            _stop("%s name differed from the game's routine (%s)" % (kind.name, ", ".join(problems)))
            return
        kind.equal += 1
        if kind.mode == CHECK and kind.equal >= SELF_CHECK[kind.name]:
            kind.mode = LEAN
            kind.since_audit = 0
            _note("%s names answered here after %d equal comparisons" % (kind.name, kind.equal))
    except Exception as error:
        S.errors += 1
        _stop("error at the routine's exit: %s" % _describe(error))


def _stop(reason):
    try:
        if S.phase == "on":
            S.phase = "stopped"
            S.why = str(reason)[:300]
            S.pending.clear()
            S.unhook_pending = True
            _note("switched off, the game's routine runs from now on: %s" % S.why)
    except Exception:
        pass


# ---------------------------------------------------------------- install

def _check_code(machine):
    import hashlib
    for offset, length, digest in CODE_RANGES:
        if hashlib.sha256(bytes(machine.mem_read(BASE + offset, length))).hexdigest() != digest:
            return "the game's code at %#x is not the code this file was written for" % offset
    return None


def _install(runtime):
    machine = runtime.machine
    for owner, name in ((runtime, "return_value"), (runtime, "word"), (runtime, "bytestring"),
                        (machine, "hook_add"), (machine, "hook_del"), (machine, "mem_read"), (machine, "mem_write"),
                        (machine, "reg_read")):
        if not callable(getattr(owner, name, None)):
            return "the game's runtime has no %s" % name
    if not isinstance(getattr(runtime, "errno_address", None), int):
        return "the game's runtime has no errno address"
    files = getattr(runtime, "files", None)
    stat = getattr(type(files), "stat_arm32", None)
    stat = getattr(stat, "__wrapped__", stat)               # the core's file_stat timer
    stat_fix = getattr(sys.modules.get("nemo_local_statfast"), "S", None)
    if stat is not None and stat is getattr(stat_fix, "wrapper", None):
        stat = stat_fix.original                                # NEMO_FIX_STAT under it (same answers, checked by itself)
    problem = _check_code(machine) or _shape_problem("guest_files:GuestFiles.stat_arm32", stat)
    if problem:
        return problem
    records = getattr(machine, "_jit_hook_records", None)
    fast = os.environ.get("NEMO_CPU_BACKEND", "unicorn") == "dynarmic"
    if fast and not isinstance(records, dict):
        return "the fast engine would not see the hooks (its hook recorder is not in place)"
    callbacks = getattr(machine, "_callbacks", {})
    hooks = getattr(runtime, "zip_lookup_hooks", None)
    if not hooks or not isinstance(getattr(runtime, "zip_lookup_cache", None), dict) or \
            not isinstance(getattr(runtime, "zip_lookup_stats", None), dict):
        return "the game's zip look-up acceleration is not installed"
    lookup = None
    if isinstance(records, dict) and hooks[0] in records:
        lookup = records[hooks[0]][3]
    elif isinstance(callbacks, dict) and hooks[0] in callbacks:
        entry = callbacks[hooks[0]]
        lookup = entry[0] if isinstance(entry, tuple) else entry
    problem = _shape_problem("zip_lookup_acceleration:install.<locals>.lookup", lookup)
    if problem:
        return problem
    errno_module = sys.modules.get("guest_errno")
    if not callable(getattr(errno_module, "from_host", None)):
        return "the game's guest_errno is not loaded"
    import unicorn
    from unicorn import arm_const
    S.regs = (arm_const.UC_ARM_REG_R0, arm_const.UC_ARM_REG_SP)
    S.errno, S.runtime, S.machine = errno_module, runtime, machine
    handles = []
    try:
        handles.append(machine.hook_add(unicorn.UC_HOOK_CODE, _on_entry, begin=ENTRY, end=ENTRY))
        handles.append(machine.hook_add(unicorn.UC_HOOK_CODE, _on_exit, begin=EXIT, end=EXIT))
        for point in (AFTER_NORMALIZE, AFTER_RESOLVE):
            handles.append(machine.hook_add(unicorn.UC_HOOK_CODE, _on_inner, begin=point, end=point))
    except Exception:
        for handle in handles:
            try:
                machine.hook_del(handle)
            except Exception:
                pass
        raise
    S.handles = handles
    if fast:
        if any(handle not in records for handle in handles):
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


def _find_runtime():
    S.searched += 1
    frame = sys._getframe(1)
    try:
        for _ in range(SEARCH_DEPTH):
            if frame is None:
                return None
            candidate = frame.f_locals.get("runtime")
            if candidate is not None and hasattr(candidate, "machine") and hasattr(candidate, "files"):
                return candidate
            frame = frame.f_back
        return None
    finally:
        frame = None


def _frame_end():
    S.frames += 1
    if S.phase == "wait":
        runtime = _find_runtime()
        if runtime is None:
            if S.searched >= SEARCH_TRIES:
                S.phase, S.why = "off", "the game's runtime was not found"
                _note("stays off: %s" % S.why)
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
            S.phase, S.why = "off", problem
            _note("stays off: %s" % problem)
        else:
            S.phase = "on"
            _note("hooks on; comparing with the game's routine before answering")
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
                S.errors += 1
                if S.phase == "wait":
                    S.phase, S.why = "off", "error at a frame end: %s" % _describe(error)
                else:
                    _stop("error at a frame end: %s" % _describe(error))
    wait_for_frame._nemo_exists = True
    return wait_for_frame


# ---------------------------------------------------------------- public

def summary():
    """The entry for the session report."""
    try:
        return {"version": VERSION, "switch": SWITCH, "state": S.phase, "why": S.why, "calls": S.calls,
                "kinds": dict((name, kind.report()) for name, kind in S.kinds.items()),
                "handed_over": dict(S.hand_reasons), "passed_while_off": S.passed_while_off, "errors": S.errors,
                "us_in_hooks": S.time_us, "audit_every": AUDIT_EVERY}
    except Exception as error:
        return {"version": VERSION, "error": _describe(error)}


def uninstall():
    """Hooks and the frame function back (call between frames). Never raises."""
    try:
        if S.phase in ("on", "wait"):
            S.phase = "stopped"
            S.why = S.why or "uninstall()"
        S.pending.clear()
        if S.handles:
            _unhook()
        module, wrapper = S.frame_module, S.frame_wrapper
        if module is not None and wrapper is not None and getattr(module, "wait_for_frame", None) is wrapper:
            module.wait_for_frame = S.frame_previous
            S.frame_wrapper = None
    except Exception as error:
        _note("uninstall: %s" % _describe(error))


def apply(notes=None):
    """Switch on if NEMO_FIX_EXISTS is exactly '1'. True when waiting or on. Never raises."""
    try:
        if notes is not None:
            S.notes = notes
        if S.applied:
            return S.phase in ("wait", "on")
        if os.environ.get(SWITCH) != "1":
            return False
        import frame_pacing
        current = frame_pacing.wait_for_frame
        if getattr(current, "_nemo_exists", False):
            return False
        wrapper = _make_frame_hook(current)
        S.frame_module, S.frame_previous, S.frame_wrapper = frame_pacing, current, wrapper
        frame_pacing.wait_for_frame = wrapper
        S.phase = "wait"
        S.applied = True
        _note("waiting for the first frame end; %s" % VERSION)
        return True
    except Exception as error:
        S.phase = "off"
        S.why = "could not be switched on: %s" % _describe(error)
        _note(S.why)
        return False
