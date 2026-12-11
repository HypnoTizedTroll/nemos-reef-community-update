"""Which of the game's own routines take the time - a guest-code sampler for the fast engine, part of KL's local
package for Nemo's Reef Revival (2026-12-09).

OPT-IN: it runs only when the environment has NEMO_DEEP_PCSAMPLE=1 (exactly "1"). Without it apply() returns False
and changes nothing. It READS ONLY: no register, guest memory byte or result is changed.

Why
    A busy frame is ~39 ms, of which the Python side is a few ms; the rest runs inside the fast engine (the
    game's ARM code), where no Python timer can see which routine is busy. The book's opening frame takes 6.5 s
    there. This file says which routines (by libsdr.so symbol) that time goes to.

How
    * The fast engine's dispatcher checks its own wall-clock deadline (jd_run's "remaining" argument) after every
      import call, native or Python, and every 100,000 guest instructions. This file puts a wrapper on the
      engine object's dispatch_lib.jd_run (an instance attribute; WarmJit.dispatch_inner, the game's or the
      NEMO_FIX_JIT one, is not touched) that passes min(time to the next sample, the game's own remaining).
    * When jd_run comes back with HALT and that halt is provably this file's deadline (no halt reported by the
      engine core, no stop by the game, no hook error, the game's deadline not reached, no instruction limit),
      the guest PC, LR and Thumb bit are read and jd_run is called again at that PC: the dispatch loop never
      sees it. Every other result goes back to the caller unchanged.
    * A sample is taken every NEMO_PCSAMPLE_US microseconds of guest time (default 1000; 100-100000) and weighs
      the guest time since the sample before. Time inside imports called from the guest (Python or native)
      counts to the routine that made the call; a routine that calls no import and runs under 100,000
      instructions counts to the routine that next calls one.
    * Routines: named FUNC symbols of libsdr.so (runtime.elf); unnamed code (about three quarters of .text) is
      keyed by the nearest PUSH {..., lr} before it, after the previous named routine ("?<name>+0x<offset>").
    * Frames of NEMO_PCSAMPLE_MS or more (else NEMO_DEEP_MS, else 250 ms) are "long". In their long part each
      sample also scans 48 words of the guest stack for return addresses that follow a BL/BLX: the routines
      found there count as "on stack" (who called the busy routine).

Report (summary(), report key once wired): totals; top 40 routines of ordinary frames; top 40 of all long frames
plus top 20 on stack; for the 8 longest frames top 20 each plus top 12 on stack. Symbol names, code addresses,
counts and times only: nothing that names the player.

Mid frames (only with NEMO_PCSAMPLE_MID exactly "1"; otherwise none of this runs): frames from NEMO_PCSAMPLE_MID_MS
(default 80) up to the long threshold are detailed too. Stack scans start NEMO_PCSAMPLE_MID_AFTER ms (default 60)
into every frame (they count to the long tables only from the long threshold, as before); report key "mid": the
mid frames' routines and on-stack table, and the MID_KEEP longest mid frames, each with its top routines and
callers. Every detailed frame (mid and long) also counts the game's kernel-helper steps (atomic steps: growth of
runtime.kernel_events plus the steps nemo_local_atomics.py answered without it) and, with NEMO_PCSAMPLE_COUNT_JSON
exactly "1", the calls of the game's JSONDict::get (two counting code hooks; they cost about a host round trip per
call, so they are a separate switch). The session totals then also give len(kernel_events) and len(destructors).

Fingerprints: the two engine DLLs by SHA-256 (the installed ones), jd_run's ctypes signature, the dispatcher and
stop record layouts, the shapes of WarmJit.dispatch_inner and start_dispatch (installed bundle). Any doubt or error
switches this file off with a reason in the report; the game goes on.
Undo: start the game without NEMO_DEEP_PCSAMPLE=1. Python 3.12 to 3.14, standard library only.
"""
import bisect
import ctypes
import hashlib
import os
import struct
import sys
import time

VERSION = "KL local package 2026-12-09 / guest pc sampler 1"
SWITCH = "NEMO_DEEP_PCSAMPLE"
BASE = 0x01000000                      # load address of libsdr.so (smoke_original.py:25)
IMPORTS_LOW, IMPORTS_HIGH = 0x06000000, 0x06100000
FULL_BUDGET = 1 << 50                  # dispatch_inner passes this when the game set no instruction count
STOP_HALT = 4
NO_RUN = 0xffffffffffffffff               # stop.ticks marker: dp_run always overwrites the whole record
TICK_SLACK = 2e-6                      # a remainder this small would only cost an empty dispatch round
CALL_END = "[call end]"
OTHER = "(other)"
TOP_ALL, TOP_LONG, LONGEST, TOP_STACK, TOP_STACK_ALL = 40, 20, 8, 12, 20
SCAN_WORDS = 48
BACK_LIMIT = 8192                      # bytes searched back for a PUSH in unnamed code
MAX_KEYS = 20000
MAX_CACHE = 200000
NAME_CHARS = 150
SEARCH_DEPTH = 24                      # frames searched up for 'runtime'; 10 was only enough when outermost in K
SEARCH_TRIES = 600
MAX_NOTES = 40
MID_SWITCH, JSON_SWITCH = "NEMO_PCSAMPLE_MID", "NEMO_PCSAMPLE_COUNT_JSON"
MID_KEEP, MID_TOP, MID_STACK = 200, 8, 6
JSON_GET = (("_ZNK3sdr8JSONDict3getERKNS_6StringE", 0xa544cc), ("_ZNK3sdr8JSONDict3getEj", 0xa539c4))
DLL_SHA256 = {   # the installed copies (C:/Games/NemosReef/_internal/native), 2026-12-09
    "jit_dispatch_v7.dll": "30bd1aeb19bd0a654145beb2203b971bf9f2050cb10931b63b8983b3d7f78c2d",
    "jit_core.dll": "e049a543de7017a64f5c9e9e25faf62ebea5851e5a91878c63907ccbd201ef2e",
}
DISPATCHER_FIELDS = ("engine", "cpu", "read", "write", "ids", "values", "pointers", "hits", "stopped", "saved_api",
                     "bridge", "saved_fallback", "native_callback", "fetch", "hooks_changed")
STOP_FIELDS = ("reasons", "pc", "fault_addr", "fault_size", "fault_write", "detail", "ticks")
KEY_INNER, KEY_START = "experimental_jit:WarmJit.dispatch_inner", "experimental_jit:WarmJit.start_dispatch"
# From the installed NemosReef.exe (diagnosis/2026-12-08_questarrow-build/q_shapes_any.py): file, first line,
# arguments, number and digest of names, number and digest of locals, digest of the constants 3.12 and 3.14 keep.
EXPECTED = {
    KEY_INNER: ('experimental_jit.py', 210, 5, 47, 0xf66bb545c4a1d8d1, 23, 0x00ef2bc0dd563cb9, 0xc505cc635f3f9570),
    KEY_START: ('experimental_jit.py', 203, 5, 2, 0x39cf2e9c3f59c4b6, 5, 0x68e39ce64a16822e, 0xcbf29ce484222325),
}
_LABELS = ("file", "first line", "arguments", "number of names", "names", "number of locals", "locals", "constants")
WAIT = "wait"


class _State:
    def __init__(self):
        self.applied = False
        self.phase = "off"             # off / wait / on / stopped
        self.why = None
        self.notes = None
        self.noted = 0
        self.clock = time.perf_counter
        self.interval = 0.001
        self.long_s = 0.25
        self.frame_module = self.frame_previous = self.frame_wrapper = None
        self.searched = 0
        self.frames = 0
        self.runtime = self.backend = self.dispatch_lib = self.real = self.wrapper = None
        self.lib = self.handle = self.machine = None
        self.dispatch_label = None
        self.attached = 0
        self.starts, self.ends, self.names = [], [], []
        self.by_start = {}
        self.code_low = self.code_high = 0
        self.data, self.seg_addr, self.seg_off, self.seg_end = b"", 0, 0, 0
        self.import_names = {}
        self.cache, self.returns = {}, {}
        self.tick_left = 0.001
        self.acc = 0.0
        self.ordinary, self.long, self.long_stack = {}, {}, {}
        self.ord_meta = [0, 0.0, 0, 0.0]   # frames, guest seconds, samples, sampled seconds
        self.long_meta = [0, 0.0, 0, 0.0]
        self.long_scanned = 0.0
        self.longest = []              # (ms, record), longest first
        self.t = dict.fromkeys(("frames", "frames_long", "samples", "landed_after_call", "landed_in_code",
                                "landed_at_return", "landed_before_run", "reentries", "scans", "scan_failed", "overflow_samples",
                                "errors"), 0)
        self.t.update(dict.fromkeys(("guest_s", "guest_s_long", "sampled_s", "unsampled_s", "sampler_s"), 0.0))
        self.mid = self.count_json = False
        self.mid_s, self.mid_after = 0.08, 0.06
        self.mid_table, self.mid_stack, self.mid_meta, self.mid_scanned = {}, {}, [0, 0.0, 0, 0.0], 0.0
        self.mid_longest, self.mid_seq = [], 0
        self.json_calls, self.json_hooks, self.json_why = 0, [], None
        self.reset_frame(None)

    def reset_frame(self, started):
        self.started = started
        self.f_self, self.f_stack = {}, {}
        self.f_guest = self.f_sampled = self.f_scanned = 0.0
        self.f_samples = 0
        if self.mid:
            self.f_mstack, self.f_mscanned = {}, 0.0
            self.f_mark = _counts(self) if started is not None else None


S = _State()


def _note(text):
    try:
        if S.notes is not None and S.noted < MAX_NOTES:
            S.noted += 1
            S.notes.append("pc sampler: " + str(text))
    except Exception:
        pass


def _describe(error):
    try:
        return "%s: %s" % (type(error).__name__, error)
    except Exception:
        return "an error that could not be described"


# ---------------------------------------------------------------- fingerprints

def _digest(names):
    value = 0xcbf29ce484222325
    for byte in "\n".join(sorted(names)).encode("utf-8"):
        value = ((value ^ byte) * 0x100000001b3) & 0xffffffffffffffff
    return value


def _constants(values):
    return _digest(repr(v) for v in values if type(v) in (str, float) or (type(v) is int and not 0 <= v <= 255))


def _shape_problem(key, thing):
    code = getattr(thing, "__code__", None)
    if code is None:
        return "%s was not found or is not a plain Python function" % key
    found = (os.path.basename(code.co_filename.replace("\\", "/")), code.co_firstlineno, code.co_argcount,
             len(code.co_names), _digest(code.co_names), len(code.co_varnames), _digest(code.co_varnames),
             _constants(code.co_consts))
    if found == EXPECTED[key]:
        return None
    return "%s is not the version this file was written for (differs in: %s)" % (
        key, ", ".join(label for label, here, wanted in zip(_LABELS, found, EXPECTED[key]) if here != wanted))


def _dll_problem(path, expected):
    if not path:
        return "the path of %s is unknown" % expected
    if os.path.basename(str(path).replace("\\", "/")).lower() != expected:
        return "the engine library is not %s" % expected
    try:
        with open(path, "rb") as handle:
            digest = hashlib.sha256(handle.read()).hexdigest()
    except OSError as error:
        return "%s could not be read: %s" % (expected, _describe(error))
    if digest != DLL_SHA256[expected]:
        return "%s is not the version this file was written for" % expected
    return None


def _field_names(kind):
    return tuple(entry[0] for entry in getattr(kind, "_fields_", ()))


# ---------------------------------------------------------------- symbols

def _load_symbols(elf):
    items = []
    for symbol in getattr(elf, "symbols", None) or ():
        if symbol.get("type") == 2 and symbol.get("section") and symbol.get("name"):
            items.append((BASE + (symbol["address"] & ~1), -(symbol.get("size") or 0), symbol["name"]))
    if not items:
        return "the game library has no function symbols"
    items.sort()
    starts, ends, names = [], [], []
    for start, negative, name in items:
        if starts and starts[-1] == start:
            continue                   # an alias of the same routine: the longest entry was kept
        starts.append(start)
        ends.append(start + max(-negative, 2))
        names.append(name)
    spans = [(s["address"], s["address"] + s["size"]) for s in getattr(elf, "sections", ())
             if s.get("name") in (".plt", ".text")]
    if not spans:
        return "the game library has no .text section"
    low, high = min(a for a, _ in spans), max(b for _, b in spans)
    segment = next((s for s in getattr(elf, "segments", ()) if s.get("type") == 1 and s.get("flags", 0) & 1
                    and s["address"] <= low and high <= s["address"] + s["file_size"]), None)
    data = getattr(elf, "data", None)
    if segment is None or not isinstance(data, (bytes, bytearray)):
        return "the game library's code bytes are not available"
    S.starts, S.ends, S.names = starts, ends, names
    S.by_start = dict(zip(starts, names))
    S.code_low, S.code_high = BASE + low, BASE + high
    S.data, S.seg_addr, S.seg_off = data, segment["address"], segment["offset"]
    S.seg_end = min(len(data), segment["offset"] + segment["file_size"])
    S.cache, S.returns = {}, {}
    return None


def _offset(address):
    offset = address - BASE - S.seg_addr + S.seg_off
    return offset if S.seg_off <= offset <= S.seg_end else None


def _address(offset):
    return BASE + S.seg_addr + offset - S.seg_off


def _prologue(low, pc, thumb):
    """Address of the nearest PUSH {..., lr} (Thumb) or STMDB sp!, {..., lr} (ARM) in [low, pc], else None."""
    lo, hi, data = _offset(low), _offset(pc), S.data
    if lo is None or hi is None:
        return None
    if thumb:
        end = hi + 2
        while True:
            found = data.rfind(b"\xb5", lo, end)
            if found < 0:
                return None
            if found - 1 >= lo and not _address(found - 1) & 1:
                return _address(found - 1)
            end = found
    end = min(hi + 4, S.seg_end)
    while True:
        found = data.rfind(b"\x2d\xe9", lo, end)
        if found < 0:
            return None
        start = found - 2
        if start >= lo and not _address(start) & 3 and data[start + 1] & 0x40:
            return _address(start)
        end = found + 1


def _code_key(pc, thumb):
    index = bisect.bisect_right(S.starts, pc) - 1
    if index >= 0 and pc < S.ends[index]:
        return S.starts[index]
    floor = S.ends[index] if index >= 0 else S.code_low
    found = _prologue(max(floor, pc - BACK_LIMIT), pc, thumb)
    return found if found is not None else floor


def _key(pc, thumb):
    """The routine (start address) or region (text) a guest address belongs to."""
    st = S
    key = st.cache.get(pc)
    if key is not None:
        return key
    if st.code_low <= pc < st.code_high:
        key = _code_key(pc, thumb)
    elif IMPORTS_LOW <= pc < IMPORTS_HIGH:
        name = st.import_names.get(pc)
        key = "import:" + (str(name) if name else "0x%08x" % pc)
    else:
        key = "[0x%08x]" % (pc & ~0xfffff)
    if len(st.cache) < MAX_CACHE:
        st.cache[pc] = key
    return key


def _name(key):
    if isinstance(key, str):
        return key[:NAME_CHARS]
    name = S.by_start.get(key)
    if name is None:
        index = bisect.bisect_right(S.starts, key) - 1
        name = "?%s+0x%x" % (S.names[index], key - S.starts[index]) if index >= 0 else "?0x%08x" % key
    return name[:NAME_CHARS]


def _half(address):
    offset = _offset(address)
    if offset is None or offset + 2 > S.seg_end:
        return None
    return struct.unpack_from("<H", S.data, offset)[0]


def _word(address):
    offset = _offset(address)
    if offset is None or offset + 4 > S.seg_end:
        return None
    return struct.unpack_from("<I", S.data, offset)[0]


def _return_key(word):
    """The calling routine when 'word' is a return address right after a BL/BLX, else False."""
    if word & 1:
        target = word & ~1
        second = _half(target - 2)
        if second is None:
            return False
        if second & 0xff87 == 0x4780:                       # blx rN
            return _key(target - 2, 1)
        first = _half(target - 4)
        if first is not None and first & 0xf800 == 0xf000 and second & 0xe800 == 0xe800:   # bl / blx imm
            return _key(target - 4, 1)
        return False
    if word & 3:
        return False
    value = _word(word - 4)
    if value is None:
        return False
    if (value & 0x0f000000 == 0x0b000000 and value >> 28 != 0xf) or value & 0xfe000000 == 0xfa000000 \
            or value & 0x0ffffff0 == 0x012fff30:            # bl / blx imm / blx rN
        return _key(word - 4, 0)
    return False


# ---------------------------------------------------------------- samples

def _add(table, key, samples, seconds):
    entry = table.get(key)
    if entry is None:
        if len(table) >= MAX_KEYS and key != OTHER:
            S.t["overflow_samples"] += samples
            key = OTHER
            entry = table.get(OTHER)
        if entry is None:
            entry = table[key] = [0, 0.0]
    entry[0] += samples
    entry[1] += seconds


def _add_stack(table, key, seconds):
    if key not in table and len(table) >= MAX_KEYS:
        key = OTHER
    table[key] = table.get(key, 0.0) + seconds


def _scan(st, own, sp, lr, weight, long_part=True):
    try:
        raw = bytes(st.machine.mem_read(sp, SCAN_WORDS * 4))
    except Exception:
        raw = b""
    if len(raw) != SCAN_WORDS * 4:
        st.t["scan_failed"] += 1       # the stack pointer is near the end of its region: no scan this time
        return
    st.t["scans"] += 1
    keys = {own}
    low, high, returns = st.code_low, st.code_high, st.returns
    for word in (lr,) + struct.unpack("<%dI" % SCAN_WORDS, raw):     # a leaf's caller is only in LR
        if low <= word < high:
            key = returns.get(word)
            if key is None:
                key = _return_key(word)
                if len(returns) < MAX_CACHE:
                    returns[word] = key
            if key is not False:
                keys.add(key)
    if long_part:
        for key in keys:
            _add_stack(st.f_stack, key, weight)
        st.f_scanned += weight
    if st.mid:
        for key in keys:
            _add_stack(st.f_mstack, key, weight)
        st.f_mscanned += weight


def _sample(st, until, now, passed):
    began = st.clock()
    lib, handle = st.lib, st.handle
    if passed is None:
        pc = lib.dp_get_reg(handle, 15) & ~1
        thumb = (lib.dp_get_cpsr(handle) >> 5) & 1
    else:                              # no dp_run ran: R15 still holds Unicorn's old PC, the guest is at 'passed'
        pc, thumb = passed & ~1, passed & 1
    lr = lib.dp_get_reg(handle, 14)
    weight, st.acc = st.acc, 0.0
    if pc == until & ~1:
        key = CALL_END
        st.t["landed_at_return"] += 1
    else:
        key = _key(pc, thumb)
        st.t["landed_before_run" if passed is not None else
             "landed_after_call" if pc == lr & ~1 else "landed_in_code"] += 1
    _add(st.f_self, key, 1, weight)
    st.f_samples += 1
    st.f_sampled += weight
    if st.started is not None and now - st.started >= st.long_s:
        _scan(st, key, lib.dp_get_reg(handle, 13), lr, weight)
    elif st.mid and st.started is not None and now - st.started >= st.mid_after:
        _scan(st, key, lib.dp_get_reg(handle, 13), lr, weight, False)
    st.t["sampler_s"] += st.clock() - began


def _make_jd_run(real, backend, dispatcher, stop_type):
    state = S
    machine = backend.machine
    lib, handle = backend.lib, backend.handle

    def jd_run(d, begin, until, budget, hooks, count, stop, remaining):
        st = state
        if st.phase != "on":
            return real(d, begin, until, budget, hooks, count, stop, remaining)
        clock = st.clock
        stop_obj = getattr(stop, "_obj", None)
        track = type(stop_obj) is stop_type
        can = track and budget >= FULL_BUDGET and getattr(d, "_obj", None) is dispatcher
        deadline = clock() + remaining if remaining >= 0 else None
        pc, first = begin, True
        while True:
            if first or deadline is None:
                rest = remaining
            else:
                rest = deadline - clock()
                rest = rest if rest > 0.0 else 0.0
            arg, mine = rest, False
            if can and st.phase == "on":
                left = st.tick_left
                if deadline is None or rest > left:
                    arg, mine = left, True
            if track:
                ticks, stop_obj.ticks = stop_obj.ticks, NO_RUN
            started = clock()
            reason = real(d, pc, until, budget, hooks, count, stop, arg)
            ended = clock()
            passed = None
            if track and stop_obj.ticks == NO_RUN:
                stop_obj.ticks, passed = ticks, pc
            ours = False
            if mine and reason == STOP_HALT:
                try:
                    ours = (not stop_obj.reasons & STOP_HALT and not dispatcher.stopped and not backend.stopped
                            and not getattr(machine, "_hook_exception", None)
                            and (deadline is None or ended < deadline))
                except Exception as error:
                    _switch_off("the halt could not be checked: %s" % _describe(error))
            if st.phase == "on":
                try:
                    spent = ended - started
                    st.acc += spent
                    st.f_guest += spent
                    st.tick_left -= spent
                    if st.tick_left <= TICK_SLACK:
                        st.tick_left = st.interval
                        _sample(st, until, ended, passed)
                except Exception as error:
                    _switch_off("error while taking a sample: %s" % _describe(error))
            if not ours:
                return reason
            if passed is None:
                try:
                    now_pc = lib.dp_get_reg(handle, 15) & ~1
                    thumb = (lib.dp_get_cpsr(handle) >> 5) & 1
                except Exception as error:
                    _switch_off("the guest PC could not be read: %s" % _describe(error))
                    return reason
                if now_pc == until & ~1:
                    return reason
                pc = now_pc | thumb
            stop_obj.reasons = 0
            first = False
            st.t["reentries"] += 1
    jd_run._nemo_pcsample = True
    return jd_run


# ---------------------------------------------------------------- attaching

def _check_and_wrap(runtime, backend):
    machine = getattr(runtime, "machine", None)
    if machine is None or getattr(backend, "machine", None) is not machine:
        return "the fast engine's machine is not the game's machine"
    if not getattr(backend, "handle", None):
        return "the fast engine is closed"
    for name in ("lib", "dispatch_lib", "dispatcher", "Hook"):
        if not hasattr(backend, name):
            return "the fast engine has no %s (its dispatcher is not enabled)" % name
    for name in ("dispatch_inner", "start_dispatch"):
        if name in vars(backend):
            return "WarmJit.%s is replaced on the engine object" % name
    cls = type(backend)
    inner = getattr(cls, "dispatch_inner", None)
    label = "original"
    if getattr(inner, "__nemo_switch__", None) == "NEMO_FIX_JIT":
        label, inner = "NEMO_FIX_JIT", getattr(inner, "__wrapped__", None)
    problem = _shape_problem(KEY_INNER, inner) or _shape_problem(KEY_START, getattr(cls, "start_dispatch", None))
    if problem:
        return problem
    dispatcher, hook = backend.dispatcher, backend.Hook
    if _field_names(type(dispatcher)) != DISPATCHER_FIELDS:
        return "the dispatcher structure is not the one this file was written for"
    library = backend.dispatch_lib
    real = vars(library).get("jd_run") if hasattr(library, "__dict__") else None
    if not isinstance(real, ctypes._CFuncPtr) or getattr(real, "_nemo_pcsample", False):
        return "jd_run is not the engine's own function (something replaced it)"
    if real.restype is not ctypes.c_uint32:
        return "jd_run returns another type than this file was written for"
    args = tuple(real.argtypes or ())
    wanted = (ctypes.POINTER(type(dispatcher)), ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint64,
              ctypes.POINTER(hook), ctypes.c_uint32, None, ctypes.c_double)
    if len(args) != len(wanted) or any(w is not None and a is not w for a, w in zip(args, wanted)):
        return "jd_run's argument types differ from the ones this file was written for"
    stop_type = getattr(args[6], "_type_", None)
    if _field_names(stop_type) != STOP_FIELDS:
        return "jd_run's stop record differs from the one this file was written for"
    lib = backend.lib
    for name in ("dp_get_reg", "dp_get_cpsr"):
        if getattr(getattr(lib, name, None), "restype", None) is not ctypes.c_uint32:
            return "the engine library has no usable %s" % name
    problem = _dll_problem(getattr(library, "_name", None), "jit_dispatch_v7.dll") or \
        _dll_problem(getattr(lib, "_name", None), "jit_core.dll")
    if problem:
        return problem
    if getattr(ctypes.byref(dispatcher), "_obj", None) is not dispatcher:
        return "this Python's byref objects do not show their target, so the stop record cannot be read"
    problem = _load_symbols(getattr(runtime, "elf", None))
    if problem:
        return problem
    S.import_names = getattr(runtime, "import_names", None) or {}
    S.backend, S.dispatch_lib, S.real, S.lib, S.handle, S.machine = backend, library, real, lib, backend.handle, machine
    S.wrapper = _make_jd_run(real, backend, dispatcher, stop_type)
    library.jd_run = S.wrapper
    S.dispatch_label = label
    S.attached += 1
    S.tick_left, S.acc = S.interval, 0.0
    return None


def _attach(runtime):
    """None when on, WAIT while the game has no fast engine yet, else why not."""
    backend = getattr(runtime, "_experimental_jit", None)
    if backend is None:
        return WAIT
    try:
        return _check_and_wrap(runtime, backend)
    except Exception as error:
        return "the engine check failed: %s" % _describe(error)


def _restore_jd_run():
    library = S.dispatch_lib
    if library is not None and S.wrapper is not None and vars(library).get("jd_run") is S.wrapper:
        library.jd_run = S.real


def _switch_off(reason):
    S.t["errors"] += 1
    if S.phase in ("on", "wait"):
        S.phase = "stopped"
        S.why = reason
        _note("switched off: %s" % reason)
    try:
        _restore_jd_run()
    except Exception as error:
        _note("putting jd_run back failed: %s" % _describe(error))


def _find_runtime():
    frame = sys._getframe(1)
    try:
        for _ in range(SEARCH_DEPTH):
            if frame is None:
                return None
            candidate = frame.f_locals.get("runtime")
            if candidate is not None and hasattr(candidate, "machine") and hasattr(candidate, "import_names"):
                return candidate
            frame = frame.f_back
        return None
    finally:
        frame = None


# ---------------------------------------------------------------- mid frames: counts

def _counts(st):
    """(kernel-helper steps so far, JSONDict::get calls so far). Never raises."""
    steps = None
    try:
        events = getattr(st.runtime, "kernel_events", None)
        if events is not None:
            steps = len(events)
            atomics = sys.modules.get("nemo_local_atomics")
            kinds = getattr(getattr(atomics, "S", None), "kinds", None)
            if isinstance(kinds, dict):
                steps += sum(int(getattr(kind, "lean", 0)) for kind in kinds.values())
    except Exception:
        steps = None
    return steps, st.json_calls if st.json_hooks else None


def _count_json(uc, address, size, data):
    S.json_calls += 1


def _add_json_hooks(runtime):
    """Two counting code hooks on JSONDict::get, after checking the symbols there. None when on, else why not."""
    machine = runtime.machine
    for name, offset in JSON_GET:
        if S.by_start.get(BASE + offset) != name:
            return "the symbol at %#x is not %s" % (offset, name)
    records = getattr(machine, "_jit_hook_records", None)
    if not isinstance(records, dict):
        return "the fast engine's hook recorder is not in place"
    import unicorn
    for name, offset in JSON_GET:
        S.json_hooks.append(machine.hook_add(unicorn.UC_HOOK_CODE, _count_json, begin=BASE + offset,
                                             end=BASE + offset))
    if any(handle not in records for handle in S.json_hooks):
        _remove_json_hooks()
        return "the fast engine would not see the counting hooks"
    flush = getattr(machine, "ctl_flush_tb", None)
    if callable(flush):
        flush()
    return None


def _remove_json_hooks():
    machine, hooks = S.machine or getattr(S.runtime, "machine", None), S.json_hooks
    S.json_hooks = []
    for handle in hooks:
        try:
            machine.hook_del(handle)
        except Exception as error:
            _note("a counting hook could not be taken off: %s" % _describe(error))


def _delta(now, mark):
    return [None if a is None or b is None else a - b for a, b in zip(now, mark or (None, None))]


# ---------------------------------------------------------------- frames and the record

def _merge(target, source):
    for key, (samples, seconds) in source.items():
        _add(target, key, samples, seconds)


def _rows(table, limit, total):
    items = sorted(table.items(), key=lambda item: (-item[1][1], -item[1][0], str(item[0])))[:limit]
    return [[_name(key), "" if isinstance(key, str) else "0x%08x" % key, samples, round(seconds * 1000.0, 3),
             round(100.0 * seconds / total, 1) if total else 0.0] for key, (samples, seconds) in items]


def _stack_rows(table, limit, total):
    items = sorted(table.items(), key=lambda item: (-item[1], str(item[0])))[:limit]
    return [[_name(key), "" if isinstance(key, str) else "0x%08x" % key, round(seconds * 1000.0, 3),
             round(100.0 * seconds / total, 1) if total else 0.0] for key, seconds in items]


def _frame_end(now):
    st = S
    if st.phase != "on" or st.started is None:
        return
    seconds = now - st.started
    t = st.t
    t["frames"] += 1
    t["unsampled_s"] += st.acc
    st.acc = 0.0
    t["guest_s"] += st.f_guest
    t["samples"] += st.f_samples
    t["sampled_s"] += st.f_sampled
    if seconds >= st.long_s:
        t["frames_long"] += 1
        t["guest_s_long"] += st.f_guest
        meta, target = st.long_meta, st.long
        for key, value in st.f_stack.items():
            _add_stack(st.long_stack, key, value)
        st.long_scanned += st.f_scanned
        ms = seconds * 1000.0
        if len(st.longest) < LONGEST or ms > st.longest[-1][0]:
            record = {"frame": st.frames, "ms": round(ms, 1), "guest_ms": round(st.f_guest * 1000.0, 1),
                      "samples": st.f_samples, "functions": _rows(st.f_self, TOP_LONG, st.f_sampled),
                      "on_stack": _stack_rows(st.f_stack, TOP_STACK, st.f_scanned)}
            if st.mid:
                record["kernel_helper_steps"], record["json_lookups"] = _delta(_counts(st), st.f_mark)
            st.longest.append((ms, record))
            st.longest.sort(key=lambda item: -item[0])
            del st.longest[LONGEST:]
    elif st.mid and seconds >= st.mid_s:
        meta, target = st.mid_meta, st.mid_table
        for key, value in st.f_mstack.items():
            _add_stack(st.mid_stack, key, value)
        st.mid_scanned += st.f_mscanned
        ms = seconds * 1000.0
        if len(st.mid_longest) < MID_KEEP or ms > st.mid_longest[0][0]:
            steps, lookups = _delta(_counts(st), st.f_mark)
            record = {"frame": st.frames, "ms": round(ms, 1), "guest_ms": round(st.f_guest * 1000.0, 1),
                      "samples": st.f_samples, "kernel_helper_steps": steps, "json_lookups": lookups,
                      "functions": _rows(st.f_self, MID_TOP, st.f_sampled),
                      "on_stack": _stack_rows(st.f_mstack, MID_STACK, st.f_mscanned)}
            st.mid_seq += 1
            item = (ms, st.mid_seq, record)
            import heapq
            if len(st.mid_longest) < MID_KEEP:
                heapq.heappush(st.mid_longest, item)
            else:
                heapq.heapreplace(st.mid_longest, item)
    else:
        meta, target = st.ord_meta, st.ordinary
    meta[0] += 1
    meta[1] += st.f_guest
    meta[2] += st.f_samples
    meta[3] += st.f_sampled
    _merge(target, st.f_self)
    st.reset_frame(None)


def _frame_begin(now):
    st = S
    st.frames += 1
    if st.json_hooks and st.phase != "on":
        _remove_json_hooks()
    if st.phase == "wait":
        runtime = st.runtime or _find_runtime()
        if runtime is None:
            st.searched += 1
            if st.searched >= SEARCH_TRIES:
                st.phase, st.why = "off", "the game's runtime was not found"
                _note("stays off: %s" % st.why)
            return
        st.runtime = runtime
        problem = _attach(runtime)
        if problem is WAIT:
            return
        if problem:
            st.phase, st.why = "off", problem
            _note("stays off: %s" % problem)
            return
        st.phase = "on"
        _note("on (%s dispatch): a sample every %d us of guest time, frames from %d ms count as long"
              % (st.dispatch_label, round(st.interval * 1e6), round(st.long_s * 1000)))
        if st.count_json:
            try:
                st.json_why = _add_json_hooks(runtime)
            except Exception as error:
                st.json_why = "the counting hooks failed: %s" % _describe(error)
                _remove_json_hooks()
            _note("JSONDict::get %s" % ("counted" if st.json_why is None else "not counted: %s" % st.json_why))
    elif st.phase == "on":
        current = getattr(st.runtime, "_experimental_jit", None)
        if current is not None and current is not st.backend:
            _restore_jd_run()
            problem = _attach(st.runtime)
            if problem:
                st.phase, st.why = "stopped", "a new fast engine could not be followed: %s" % problem
                _note(st.why)
                return
    if st.phase == "on":
        st.reset_frame(now)


def _make_frame_hook(original):
    def wait_for_frame(*args, **kwargs):
        try:
            _frame_end(S.clock())
        except Exception as error:
            _switch_off("error at the end of a frame: %s" % _describe(error))
        try:
            return original(*args, **kwargs)
        finally:
            try:
                _frame_begin(S.clock())
            except Exception as error:
                _switch_off("error at the start of a frame: %s" % _describe(error))
    wait_for_frame._nemo_pcsample = True
    return wait_for_frame


# ---------------------------------------------------------------- public

def summary():
    try:
        t = S.t

        def ms(seconds):
            return round(seconds * 1000.0, 1)
        totals = dict((key, value) for key, value in t.items() if not key.endswith("_s"))
        totals.update(guest_ms=ms(t["guest_s"]), guest_ms_long=ms(t["guest_s_long"]), sampled_ms=ms(t["sampled_s"]),
                      unsampled_ms=ms(t["unsampled_s"]), sampler_ms=ms(t["sampler_s"]))
        result = {
            "version": VERSION, "switch": SWITCH, "state": S.phase, "why": S.why,
            "interval_us": round(S.interval * 1e6), "long_ms": round(S.long_s * 1000.0, 1),
            "method": "guest PC at the fast engine's own deadline check after each tick of guest time; "
                      "rows: [routine, start, samples, ms, % of sampled]; on_stack: [routine, start, ms, % of "
                      "scanned], scans from long_ms into a frame",
            "engine": {"attached": S.attached, "dispatch": S.dispatch_label},
            "totals": totals,
            "ordinary": {"frames": S.ord_meta[0], "guest_ms": ms(S.ord_meta[1]), "samples": S.ord_meta[2],
                         "functions": _rows(S.ordinary, TOP_ALL, S.ord_meta[3])},
            "long": {"frames": S.long_meta[0], "guest_ms": ms(S.long_meta[1]), "samples": S.long_meta[2],
                     "scanned_ms": round(S.long_scanned * 1000.0, 3),
                     "functions": _rows(S.long, TOP_ALL, S.long_meta[3]),
                     "on_stack": _stack_rows(S.long_stack, TOP_STACK_ALL, S.long_scanned)},
            "longest": [record for _, record in S.longest],
        }
        if S.mid:
            result["mid"] = _mid_report(ms, totals)
        return result
    except Exception as error:
        return {"version": VERSION, "error": _describe(error)}


def _mid_report(ms, totals):
    runtime = S.runtime
    for name in ("kernel_events", "destructors"):
        try:
            totals[name + "_len"] = len(getattr(runtime, name))
        except Exception:
            totals[name + "_len"] = None
    steps, lookups = _counts(S)
    totals["kernel_helper_steps"], totals["json_lookups"] = steps, lookups
    return {"from_ms": round(S.mid_s * 1000.0, 1), "scans_from_ms": round(S.mid_after * 1000.0, 1),
            "frames": S.mid_meta[0], "guest_ms": ms(S.mid_meta[1]), "samples": S.mid_meta[2],
            "scanned_ms": round(S.mid_scanned * 1000.0, 3), "json_counting": S.count_json, "json_why": S.json_why,
            "functions": _rows(S.mid_table, TOP_ALL, S.mid_meta[3]),
            "on_stack": _stack_rows(S.mid_stack, TOP_STACK_ALL, S.mid_scanned),
            "longest": [record for _, _, record in sorted(S.mid_longest, key=lambda item: (-item[0], item[1]))]}


def uninstall():
    """Take this file's wrappers off (call between frames). Never raises."""
    try:
        if S.phase in ("on", "wait"):
            S.phase = "stopped"
            S.why = S.why or "uninstall()"
        _restore_jd_run()
        if S.json_hooks:
            _remove_json_hooks()
        module, wrapper = S.frame_module, S.frame_wrapper
        if module is not None and wrapper is not None and getattr(module, "wait_for_frame", None) is wrapper:
            module.wait_for_frame = S.frame_previous
            S.frame_wrapper = None
    except Exception as error:
        _note("uninstall: %s" % _describe(error))


def _setting(names, default, low, high):
    for name in names:
        text = os.environ.get(name)
        if text:
            try:
                value = float(text)
                if value != value:
                    raise ValueError("not a number")
                return min(max(value, low), high)
            except ValueError:
                _note("%s=%r is not a number; %s used" % (name, text, default))
    return default


def apply(notes=None):
    """Switch the sampler on if NEMO_DEEP_PCSAMPLE is exactly '1'. True when waiting or on. Never raises."""
    try:
        if notes is not None:
            S.notes = notes
        if S.applied:
            return S.phase in ("wait", "on")
        if os.environ.get(SWITCH) != "1":
            return False
        S.interval = _setting(("NEMO_PCSAMPLE_US",), 1000.0, 100.0, 100000.0) / 1e6
        S.long_s = _setting(("NEMO_PCSAMPLE_MS", "NEMO_DEEP_MS"), 250.0, 50.0, 60000.0) / 1000.0
        if os.environ.get(MID_SWITCH) == "1":
            S.mid = True
            S.mid_s = min(_setting(("NEMO_PCSAMPLE_MID_MS",), 80.0, 20.0, 60000.0) / 1000.0, S.long_s)
            S.mid_after = min(_setting(("NEMO_PCSAMPLE_MID_AFTER",), 60.0, 0.0, 60000.0) / 1000.0, S.mid_s)
            S.count_json = os.environ.get(JSON_SWITCH) == "1"
            S.reset_frame(None)
        S.tick_left = S.interval
        import frame_pacing
        current = frame_pacing.wait_for_frame
        if getattr(current, "_nemo_pcsample", False):
            return False
        wrapper = _make_frame_hook(current)
        S.frame_module, S.frame_previous, S.frame_wrapper = frame_pacing, current, wrapper
        frame_pacing.wait_for_frame = wrapper
        S.phase = "wait"
        S.applied = True
        _note("waiting for the fast engine; %s" % VERSION)
        return True
    except Exception as error:
        S.phase = "off"
        S.why = "could not be switched on: %s" % _describe(error)
        _note(S.why)
        return False
