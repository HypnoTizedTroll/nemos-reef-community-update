"""Lean atomic step - part of KL's local package for Nemo's Reef Revival (2026-12-10).

OPT-IN: it runs only when the environment has NEMO_FIX_ATOMICS exactly '1'. Otherwise apply() returns False and
changes nothing (no wrapper, no hook, nothing imported beyond os and sys).

Why
    The game's library does its atomic steps (reference counts of std::string, guard variables, ...) through the
    ARM "kernel helpers" at 0xffff0fc0 (compare-and-exchange), 0xffff0fa0 (memory barrier) and 0xffff0fe0 (thread
    pointer). The game answers them with one Python code hook (trace_startup.StartupProbe.kernel_helper, with
    CooperativePlatform.kernel_helper in front for the thread pointer). Each step reads the registers one by one,
    and every step also appends a small record to runtime.kernel_events, a list nothing reads during play, so it
    grows all session (study diagnosis/2026-12-10_perf3-study, rank 2: about 1.4 s of loading and 0.2 s of the
    first book opening are spent in this hook).

What it does while on
    At the first frame end it finds the game's runtime and the hook record of that helper page (the fast engine's
    hook recorder, experimental_jit.record_hooks, keeps it: every letter runs NEMO_CPU_BACKEND=dynarmic). If the
    game's Python is the version this file was written for (the two kernel_helper functions by shape, and nothing
    else overriding them), it registers its own hook on the same page and takes the game's off. Its hook does
    exactly the same work - the same registers, the same word of memory written through machine.mem_write, the
    same carry flag, the same result in r0 and the return through the game's own runtime.return_value (which keeps
    the time-slice check) - with fewer host round trips and without the kernel_events record. Anything unusual (an
    unaligned word, another helper address) goes to the game's own hook unchanged, so it fails the same way.

Self-checking
    For each helper the first SELF_CHECK steps run the game's own hook and are compared with what this file would
    have done (the word, the flags, r0, the return address); only then does it answer that helper itself. After that
    one step in AUDIT_EVERY is compared again. Any difference: from that step on every step goes to the game's own
    hook, and at the next frame end the game's own hook is registered again (for the rest of the session).

Counters for the session report: summary(). Undo: start the game without NEMO_FIX_ATOMICS=1.
Python 3.12 to 3.14; standard library and the game's own unicorn binding only.
"""
import os
import sys

VERSION = "KL local package 2026-12-10 / lean atomic step 1"
SWITCH = "NEMO_FIX_ATOMICS"
LOW, HIGH = 0xffff0000, 0xffff0fff     # the helper page the game hooks (trace_startup.py:55-59)
CMPXCHG, BARRIER, GET_TLS = 0xffff0fc0, 0xffff0fa0, 0xffff0fe0
C_FLAG = 1 << 29                       # the carry flag kuser_cmpxchg sets on success
SELF_CHECK = {"cmpxchg": 64, "barrier": 16, "get_tls": 16}
AUDIT_EVERY = 4096
SEARCH_DEPTH = 24
SEARCH_TRIES = 600
MAX_NOTES = 40
OWNERS = (("cooperative_platform", "CooperativePlatform.kernel_helper"),
          ("trace_startup", "StartupProbe.kernel_helper"))
# Shapes (file, first line, arguments, number and digest of names, number and digest of locals, digest of
# constants) of the installed bundle (diagnosis/2026-12-08_questarrow-build/q_shapes_any.py on NemosReef.exe
# a3797e3c...); the constants digest is kept for both 3.14 (bundle) and 3.12 (the reference compiled here), the only
# field that differs between them.
EXPECTED = {
    "cooperative_platform:CooperativePlatform.kernel_helper":
        ("cooperative_platform.py", 102, 5, 7, 0xba9ec8d464540af6, 5, 0x9128cb2f84e161fe,
         (0xfccb0eb2ca25bdc7, 15396819125533909751)),
    "trace_startup:StartupProbe.kernel_helper":
        ("trace_startup.py", 62, 5, 15, 0xf8abc7ff14bedf42, 10, 0x22d6db9aa8fce96a,
         (0x71f5858de57c4316, 10686157331617329473)),
}
_LABELS = ("file", "first line", "arguments", "number of names", "names", "number of locals", "locals", "constants")
CHECK, LEAN = "check", "lean"


class _Kind:
    __slots__ = ("name", "mode", "calls", "lean", "compared", "equal", "different", "audits", "since_audit",
                 "handed")

    def __init__(self, name):
        self.name, self.mode = name, CHECK
        self.calls = self.lean = self.compared = self.equal = self.different = self.audits = 0
        self.since_audit = self.handed = 0

    def report(self):
        return {"phase": self.mode, "calls": self.calls, "lean": self.lean, "compared": self.compared,
                "equal": self.equal, "different": self.different, "audits": self.audits,
                "to_game_hook": self.handed, "self_check": SELF_CHECK[self.name]}


class _State:
    def __init__(self):
        self.applied = False
        self.phase = "off"             # off | wait | on | stopped
        self.why = None
        self.notes = None
        self.noted = 0
        self.searched = 0
        self.runtime = self.machine = None
        self.token = None              # our hook
        self.original = None           # the game's own bound kernel_helper
        self.restore_pending = False
        self.frame_module = self.frame_previous = self.frame_wrapper = None
        self.kinds = dict((name, _Kind(name)) for name in SELF_CHECK)
        self.passed_while_off = 0
        self.errors = 0
        self.events_at_install = None
        self.frames = 0


S = _State()


def _note(text):
    try:
        if S.notes is not None and S.noted < MAX_NOTES:
            S.noted += 1
            S.notes.append("lean atomic step: " + str(text))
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


# ---------------------------------------------------------------- the hook

def _make_hook(runtime, machine, original):
    """Our hook for the helper page. Lean answers after the self-check; everything else to the game's hook."""
    import ctypes
    import struct
    from unicorn import arm_const as A
    from unicorn.unicorn_py3.unicorn import uclib

    def native(name):
        function = uclib[name]          # a fresh pointer; the binding's own stays as declared
        function.restype = ctypes.c_int
        return function
    read_batch, read_one, write_one = native("uc_reg_read_batch"), native("uc_reg_read"), native("uc_reg_write")
    handle = machine._uch
    ids = (ctypes.c_int * 3)(A.UC_ARM_REG_R0, A.UC_ARM_REG_R1, A.UC_ARM_REG_R2)
    values = (ctypes.c_uint32 * 3)()
    pointers = (ctypes.c_void_p * 3)(*(ctypes.addressof(values) + 4 * n for n in range(3)))
    three = ctypes.c_int(3)
    cpsr_id, lr_id, pc_id, r0_id = (ctypes.c_int(r) for r in (A.UC_ARM_REG_CPSR, A.UC_ARM_REG_LR,
                                                                A.UC_ARM_REG_PC, A.UC_ARM_REG_R0))
    cpsr = ctypes.c_uint32()
    cpsr_ref = ctypes.byref(cpsr)
    link = ctypes.c_uint32()
    link_ref = ctypes.byref(link)
    other = ctypes.c_uint32()
    other_ref = ctypes.byref(other)
    word = struct.Struct("<I")
    unpack_from, unpack, pack = word.unpack_from, word.unpack, word.pack
    heap = runtime.heap
    cache = [None, None, 0, 0]          # heap backing object, its byte view, heap base, heap size
    kinds = S.kinds
    k_cas, k_barrier, k_tls = kinds["cmpxchg"], kinds["barrier"], kinds["get_tls"]

    def view():
        backing = getattr(heap, "backing", None)
        if backing is not cache[0]:
            old = cache[1]
            cache[0], cache[1] = backing, None
            if old is not None:
                old.release()
            if backing is not None:
                cast = memoryview(backing).cast("B")
                if cast.nbytes >= heap.size:
                    cache[1], cache[2], cache[3] = cast, heap.base, heap.size
                else:
                    cast.release()
        return cache[1]

    def read_word(pointer):
        # The game's hook reads with machine.mem_read; the heap's shared buffer is the same memory.
        data = view()
        offset = pointer - cache[2]
        if data is not None and 0 <= offset <= cache[3] - 4:
            return unpack_from(data, offset)[0]
        return unpack(bytes(machine.mem_read(pointer, 4)))[0]

    def reg(register_id, holder, ref):
        if read_one(handle, register_id, ref):
            raise RuntimeError("a register could not be read")
        return holder.value

    def compare(kind, problems, audit):
        kind.compared += 1
        if audit:
            kind.audits += 1
        if problems:
            kind.different += 1
            _stop("%s differed from the game's own step (%s)" % (kind.name, ", ".join(problems)))
            return
        kind.equal += 1
        if kind.mode == CHECK and kind.equal >= SELF_CHECK[kind.name]:
            kind.mode = LEAN
            kind.since_audit = 0
            _note("%s answered here after %d equal steps" % (kind.name, kind.equal))

    def checked_cmpxchg(uc, address, size, data, audit):
        r0, r1, r2 = machine.reg_read(A.UC_ARM_REG_R0), machine.reg_read(A.UC_ARM_REG_R1), \
            machine.reg_read(A.UC_ARM_REG_R2)
        if r2 & 3:
            k_cas.handed += 1
            return original(uc, address, size, data)
        current = read_word(r2)
        flags = reg(cpsr_id, cpsr, cpsr_ref)
        lr = reg(lr_id, link, link_ref)
        success = current == r0
        want = (r1 if success else current, (flags | C_FLAG) if success else (flags & ~C_FLAG) & 0xffffffff,
                0 if success else 1, lr & ~1)
        original(uc, address, size, data)
        got = (read_word(r2), reg(cpsr_id, cpsr, cpsr_ref), reg(r0_id, other, other_ref),
               reg(pc_id, other, other_ref) & ~1)
        names = ("word", "flags", "r0", "return address")
        compare(k_cas, [name for name, a, b in zip(names, want, got) if a != b], audit)

    def checked_simple(kind, uc, address, size, data, audit):
        lr = reg(lr_id, link, link_ref)
        want_r0 = runtime.threads[runtime.current_thread]["tls"] if kind is k_tls else None
        original(uc, address, size, data)
        problems = []
        if reg(pc_id, other, other_ref) & ~1 != lr & ~1:
            problems.append("return address")
        if kind is k_tls and reg(r0_id, other, other_ref) != want_r0 & 0xffffffff:
            problems.append("r0")
        compare(kind, problems, audit)

    def _lean_helper(uc, address, size, data):
        if address == CMPXCHG:
            kind = k_cas
            kind.calls += 1
            if kind.mode == LEAN and S.phase == "on":
                kind.since_audit += 1
                if kind.since_audit < AUDIT_EVERY:
                    if read_batch(handle, ids, pointers, three):
                        kind.handed += 1
                        return original(uc, address, size, data)
                    old, new, pointer = values
                    if pointer & 3:
                        kind.handed += 1
                        return original(uc, address, size, data)     # the game's own error
                    current = read_word(pointer)
                    success = current == old
                    if success:
                        machine.mem_write(pointer, pack(new))
                    if read_one(handle, cpsr_id, cpsr_ref):
                        raise RuntimeError("the flags could not be read")
                    cpsr.value = (cpsr.value | C_FLAG) if success else (cpsr.value & ~C_FLAG)
                    if write_one(handle, cpsr_id, cpsr_ref):
                        raise RuntimeError("the flags could not be written")
                    kind.lean += 1
                    runtime.return_value(0 if success else 1)
                    return None
                kind.since_audit = 0
                return checked_cmpxchg(uc, address, size, data, True)
            if S.phase != "on":
                S.passed_while_off += 1
                return original(uc, address, size, data)
            return checked_cmpxchg(uc, address, size, data, False)
        if address == BARRIER:
            kind = k_barrier
        elif address == GET_TLS:
            kind = k_tls
        else:
            return original(uc, address, size, data)                 # the game's own error for other helpers
        kind.calls += 1
        if S.phase != "on":
            S.passed_while_off += 1
            return original(uc, address, size, data)
        if kind.mode == LEAN:
            kind.since_audit += 1
            if kind.since_audit < AUDIT_EVERY:
                if kind is k_tls:
                    kind.lean += 1
                    runtime.return_value(runtime.threads[runtime.current_thread]["tls"])
                    return None
                if read_one(handle, lr_id, link_ref) or write_one(handle, pc_id, link_ref):
                    raise RuntimeError("the return address could not be moved")
                kind.lean += 1
                return None
            kind.since_audit = 0
            return checked_simple(kind, uc, address, size, data, True)
        return checked_simple(kind, uc, address, size, data, False)

    def release():
        if cache[1] is not None:
            cache[1].release()
        cache[0] = cache[1] = None

    _lean_helper.release = release
    return _lean_helper


def _stop(reason):
    """From now on every step goes to the game's own hook; it is registered again at the next frame end."""
    try:
        if S.phase == "on":
            S.phase = "stopped"
            S.why = str(reason)[:300]
            S.restore_pending = True
            _note("switched off, the game's own step from now on: %s" % S.why)
    except Exception:
        pass


# ---------------------------------------------------------------- install / restore

def _find_record(runtime, machine):
    import unicorn
    records = getattr(machine, "_jit_hook_records", None)
    if not isinstance(records, dict):
        return None, "the fast engine's hook recorder is not in place (NEMO_CPU_BACKEND is not dynarmic)"
    callbacks = getattr(machine, "_callbacks", None)
    if not isinstance(callbacks, dict):
        return None, "the engine keeps no callback table"
    wanted = getattr(type(runtime), "kernel_helper", None)
    found = []
    for token, record in list(records.items()):
        if not isinstance(record, tuple) or len(record) != 5 or token not in callbacks:
            continue
        kind, begin, end, callback, _data = record
        if begin <= HIGH and end >= LOW:
            if not kind & unicorn.UC_HOOK_CODE or (begin, end) != (LOW, HIGH):
                return None, "another hook covers the helper page"
            if getattr(callback, "__self__", None) is not runtime or getattr(callback, "__func__", None) is not wanted:
                return None, "a hook on the helper page is not the game's kernel_helper"
            found.append((token, record))
    if len(found) != 1:
        return None, "%d hooks on the helper page (one expected)" % len(found)
    return found[0], None


def _check_python(runtime):
    owners = [(vars(klass)["kernel_helper"], klass) for klass in type(runtime).__mro__
              if "kernel_helper" in vars(klass)]
    names = tuple((getattr(function, "__module__", None), getattr(function, "__qualname__", None))
                  for function, _ in owners)
    if names != OWNERS:
        return "kernel_helper is defined by %r, not only the game's two classes" % (names,)
    for (function, _), key in zip(owners, ("cooperative_platform:CooperativePlatform.kernel_helper",
                                           "trace_startup:StartupProbe.kernel_helper")):
        problem = _shape_problem(key, function)
        if problem:
            return problem
    for name in ("return_value", "threads", "current_thread", "kernel_events", "heap"):
        if not hasattr(runtime, name):
            return "the game's runtime has no %s" % name
    if not callable(runtime.return_value) or not isinstance(runtime.threads, dict):
        return "the game's runtime does not look as expected"
    return None


def _install(runtime):
    machine = runtime.machine
    problem = _check_python(runtime)
    if problem:
        return problem
    for name in ("hook_add", "hook_del", "mem_read", "mem_write", "reg_read"):
        if not callable(getattr(machine, name, None)):
            return "the engine has no %s" % name
    record, problem = _find_record(runtime, machine)
    if problem:
        return problem
    old_token, (_kind, _begin, _end, original, _data) = record
    import unicorn
    hook = _make_hook(runtime, machine, original)
    token = machine.hook_add(unicorn.UC_HOOK_CODE, hook, begin=LOW, end=HIGH)
    try:
        machine.hook_del(old_token)
    except Exception:
        try:
            machine.hook_del(token)
        finally:
            hook.release()
        raise
    S.runtime, S.machine, S.token, S.original, S.hook = runtime, machine, token, original, hook
    _flush(machine)
    try:
        S.events_at_install = len(runtime.kernel_events)
    except Exception:
        S.events_at_install = None
    return None


def _flush(machine):
    flush = getattr(machine, "ctl_flush_tb", None)
    if callable(flush):
        try:
            flush()
        except Exception as error:
            _note("translated code could not be flushed: %s" % _describe(error))


def _restore():
    """The game's own hook back on the helper page (between frames). Never raises."""
    S.restore_pending = False
    machine, token, original = S.machine, S.token, S.original
    if machine is None or token is None:
        return
    try:
        import unicorn
        added = machine.hook_add(unicorn.UC_HOOK_CODE, original, begin=LOW, end=HIGH)
        try:
            machine.hook_del(token)
        except Exception:
            machine.hook_del(added)            # two hooks on the page would run every step twice
            raise
        S.token = None
        hook = getattr(S, "hook", None)
        if hook is not None:
            hook.release()
        _flush(machine)
        _note("the game's own hook is registered again")
    except Exception as error:
        S.errors += 1
        _note("the game's own hook could not be registered again (this file's hook keeps passing every step to "
              "it): %s" % _describe(error))


def _find_runtime():
    S.searched += 1
    frame = sys._getframe(1)
    try:
        for _ in range(SEARCH_DEPTH):
            if frame is None:
                return None
            candidate = frame.f_locals.get("runtime")
            if candidate is not None and hasattr(candidate, "machine") and hasattr(candidate, "kernel_helper"):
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
        if problem:
            S.phase, S.why = "off", problem
            _note("stays off: %s" % problem)
        else:
            S.phase = "on"
            _note("on: the game's helper hook is replaced; each helper is answered here after its self-check")
        return
    if S.restore_pending:
        _restore()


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
                _note("error at a frame end: %s" % _describe(error))
    wait_for_frame._nemo_atomics = True
    return wait_for_frame


# ---------------------------------------------------------------- public

def summary():
    """The entry for the session report."""
    try:
        runtime = S.runtime
        events = None
        if runtime is not None:
            try:
                events = len(runtime.kernel_events)
            except Exception:
                events = None
        return {"version": VERSION, "switch": SWITCH, "state": S.phase, "why": S.why,
                "kinds": dict((name, kind.report()) for name, kind in S.kinds.items()),
                "passed_while_off": S.passed_while_off, "errors": S.errors, "frames": S.frames,
                "kernel_events_at_install": S.events_at_install, "kernel_events_now": events,
                "audit_every": AUDIT_EVERY}
    except Exception as error:
        return {"version": VERSION, "error": _describe(error)}


def uninstall():
    """The game's own hook and the frame function back (call between frames). Never raises."""
    try:
        if S.phase in ("on", "wait"):
            S.phase = "stopped"
            S.why = S.why or "uninstall()"
        if S.token is not None:
            _restore()
        module, wrapper = S.frame_module, S.frame_wrapper
        if module is not None and wrapper is not None and getattr(module, "wait_for_frame", None) is wrapper:
            module.wait_for_frame = S.frame_previous
            S.frame_wrapper = None
    except Exception as error:
        _note("uninstall: %s" % _describe(error))


def apply(notes=None):
    """Switch the lean step on if NEMO_FIX_ATOMICS is exactly '1'. True when waiting or on. Never raises."""
    try:
        if notes is not None:
            S.notes = notes
        if S.applied:
            return S.phase in ("wait", "on")
        if os.environ.get(SWITCH) != "1":
            return False
        import frame_pacing
        current = frame_pacing.wait_for_frame
        if getattr(current, "_nemo_atomics", False):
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
