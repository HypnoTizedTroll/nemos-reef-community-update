"""Early fast engine: the game's own WarmJit switched on before the first loading frame instead of after frame 60 -
part of KL's local package for Nemo's Reef Revival (2026-12-07). PROTOTYPE, not yet tried in the game.

OPT-IN: it runs only when the environment has NEMO_FIX_EARLYJIT=1 (exactly "1"). Without it apply() returns False
and changes nothing. NEMO_EARLYJIT_FRAME=<n> (0-59, default 0) picks the frame: the switch happens right before
frame n+1 is drawn (0 = before the first frame). Anything else keeps this file off.

Why
    run_client.launch (commit 02cc458, lines 110-119) starts the faster ARM engine (experimental_jit.WarmJit with
    enable_dispatch and enable_native_proxy) only once 60 frames are done. Loading (frames 1-14, 38-52 s, and
    frames 15-60, 4-18 s, in the runs of 12-06 and 12-07) therefore runs on the slower Unicorn engine;
    jit_activation_seconds was 60-71 s in every run.

What it does
    It wraps CooperativePlatform.call_address while it waits. At the drawFrame call of the chosen frame it checks
    that the caller is the game's run_client.launch of the version it was written for (shape check, and the
    frame-60 strings), that the game chose the fast engine (launch's own requested_backend == 'dynarmic'), that no
    engine exists yet, that the hook recorder and the compiled bridge are in place and that no global code hook
    exists. Then it runs the SAME four statements as launch's frame-60 block: WarmJit(runtime), enable_dispatch(),
    enable_native_proxy(), runtime._experimental_jit = backend, and writes report['jit_activation_seconds'] as
    launch does. launch's own block then never runs (it only acts while runtime._experimental_jit is None).
    Right after, it puts the game's call_address back on the class (or leaves itself as a pass-through when
    something wrapped it after this file), so play runs without it.
    Any surprise before the switch: it stays off and the game switches at frame 60 as before. A failure during
    the switch: the half-made engine is closed again (WarmJit.close, the game's own), its memory is kept alive,
    runtime._experimental_jit stays None, and the game switches at frame 60 as before.
    nemo_local_budget.py also wraps call_address until the first drawFrame; both orders work (each one puts back
    only its own wrapper). The frame hooks of the other files (wait_for_frame) are not touched.

Report: summary() (key "early_jit" once nemo_local_fixes.py loads this file) and the game's own
report['jit_activation_seconds'].
Undo: start the game without NEMO_FIX_EARLYJIT=1. Python 3.12 to 3.14, standard library only.
"""
import os
import sys
import time

VERSION = "KL local package 2026-12-07 / early jit 1"
SWITCH = "NEMO_FIX_EARLYJIT"
FRAME_SETTING = "NEMO_EARLYJIT_FRAME"
FRAME_SYMBOL = "Java_net_livingmobile_sdr_app_SdrRenderer_drawFrame"
GAME_SWITCH_FRAME = 60          # run_client.py:110
SEARCH_DEPTH = 8                # frames between call_address and launch: this file, the budget wrapper, launch
LAUNCH_STRINGS = ("dynarmic", "_experimental_jit", "jit_activation_seconds", "NEMO_CPU_BACKEND", FRAME_SYMBOL)
UC_HOOK_CODE = 4                # unicorn_const.UC_HOOK_CODE

# Shapes of the game functions this file relies on, read from the INSTALLED bundle (Python 3.14 code objects) by
# diagnosis/2026-12-07_earlyjit/bundle_shapes.py: file, first line, arguments, number and digest of names, number
# and digest of locals. Any difference keeps this file off.
# BEGIN GENERATED SHAPES
EXPECTED = {
    'cooperative_platform:CooperativePlatform._emulate_slice':
        ('cooperative_platform.py', 67, 5, 10, 0x0e60ddc12940c88d, 7, 0x817a1edc67c1c1e9),
    'cooperative_platform:CooperativePlatform.call_address':
        ('cooperative_platform.py', 295, 2, 9, 0x462c3e7c2153e70f, 6, 0x1ddcd4b1e363d98d),
    'cooperative_platform:CooperativePlatform.close_timing':
        ('cooperative_platform.py', 81, 1, 4, 0xa7d3a43acd1ed075, 3, 0xc3a375dba141106e),
    'cooperative_platform:CooperativePlatform.resume_call':
        ('cooperative_platform.py', 304, 3, 26, 0xb5dfa4552337fe2a, 12, 0xca049536f069cc36),
    'experimental_jit:WarmJit.__init__':
        ('experimental_jit.py', 49, 2, 67, 0x893e29054a29dcf6, 10, 0xf1f96f41b244dfa6),
    'experimental_jit:WarmJit.close':
        ('experimental_jit.py', 319, 1, 25, 0xddc96cae14008111, 1, 0x2d19e518d40792b7),
    'experimental_jit:WarmJit.enable_dispatch':
        ('experimental_jit.py', 157, 1, 42, 0x385d03e87524328a, 5, 0x0a3482af885b4285),
    'experimental_jit:WarmJit.enable_native_proxy':
        ('experimental_jit.py', 189, 1, 14, 0xe76809b119181571, 4, 0xea21064bd7135d95),
    'run_client:launch':
        ('run_client.py', 18, 1, 130, 0xbef9b317113ed172, 32, 0xba23c2081dd1075a),
}
# END GENERATED SHAPES


class _State:
    def __init__(self):
        self.applied = False
        self.state = "off"            # off / waiting / on / refused / failed / ended / uninstalled
        self.why = None
        self.notes = None
        self.holder = self.original = self.wrapper = None
        self.base = None
        self.frame_address = None
        self.at_frame = 0
        self.draw_calls = 0
        self.keep = []                # every engine object this file made, kept alive (its memory may be mapped)
        self.backend = None
        self.activation = None        # dict, once switched


S = _State()


class _Refuse(Exception):
    pass


def _note(text):
    try:
        if S.notes is not None and len(S.notes) < 400:
            S.notes.append("early jit: " + str(text))
    except Exception:
        pass


def _describe(error):
    try:
        return "%s: %s" % (type(error).__name__, error)
    except Exception:
        return "an error that could not be described"


def _need(condition, reason):
    if not condition:
        raise _Refuse(reason)


def _digest(names):
    """FNV-1a, 64 bit, over the sorted names joined by line breaks (same as nemo_local_guestcalls.py)."""
    value = 0xcbf29ce484222325
    for byte in "\n".join(sorted(names)).encode("utf-8"):
        value = ((value ^ byte) * 0x100000001b3) & 0xffffffffffffffff
    return value


def _shape(code):
    return (os.path.basename(code.co_filename.replace("\\", "/")), code.co_firstlineno, code.co_argcount,
            len(code.co_names), _digest(code.co_names), len(code.co_varnames), _digest(code.co_varnames))


def _shape_problem(key, thing):
    expected = EXPECTED.get(key)
    if expected is None:
        return "no expected shape is recorded for %s" % key
    code = getattr(thing, "__code__", thing)
    if not hasattr(code, "co_names"):
        return "%s was not found or is not a plain Python function" % key
    found = _shape(code)
    if found == tuple(expected):
        return None
    labels = ("file", "first line", "number of arguments", "number of names", "names", "number of locals", "locals")
    return "%s is not the version this file was written for (differs in: %s)" % (
        key, ", ".join(label for label, here, wanted in zip(labels, found, expected) if here != wanted))


def _need_shape(key, thing):
    problem = _shape_problem(key, thing)
    if problem:
        raise _Refuse(problem)


def _game_call_address(current):
    """The game's call_address behind nemo_local_budget.py's wrapper (its closure cell 'original'), if any."""
    for _ in range(4):
        if not getattr(current, "_nemo_budget", False):
            return current
        names = current.__code__.co_freevars
        current = current.__closure__[names.index("original")].cell_contents
    return current


def _frame_setting():
    text = os.environ.get(FRAME_SETTING)
    if text is None or text == "":
        return 0
    if not text.isdigit() or not 0 <= int(text) < GAME_SWITCH_FRAME:
        raise _Refuse("%s must be a whole number from 0 to %d (it is %r)" % (FRAME_SETTING, GAME_SWITCH_FRAME - 1, text))
    return int(text)


# ---------------------------------------------------------------- the switch

def _find_launch():
    """The frame of run_client.launch that made this call_address call, or None."""
    frame = sys._getframe(2)
    try:
        for _ in range(SEARCH_DEPTH):
            if frame is None:
                return None
            code = frame.f_code
            if code.co_name == "launch" and os.path.basename(code.co_filename.replace("\\", "/")) == "run_client.py":
                return frame
            frame = frame.f_back
        return None
    finally:
        frame = None


def _examine(runtime, launch):
    """Everything the switch relies on, read only. Returns launch's locals the switch uses. Raises _Refuse."""
    import cooperative_platform
    import experimental_jit
    _need(launch is not None, "the drawFrame call does not come from run_client.launch")
    _need_shape("run_client:launch", launch.f_code)
    consts = launch.f_code.co_consts
    for text in LAUNCH_STRINGS:
        _need(text in consts, "run_client.launch has no %r" % text)
    names = launch.f_locals
    report, started, wanted = names.get("report"), names.get("launch_started"), names.get("requested_backend")
    _need(names.get("runtime") is runtime, "launch's runtime is not the object making this call")
    _need(wanted == "dynarmic", "the game did not choose the fast engine (requested_backend is %r)" % (wanted,))
    _need(isinstance(report, dict) and type(report.get("frames_completed")) is int, "launch has no frame count")
    _need(report["frames_completed"] == S.at_frame,
          "this is frame %d, not %d" % (report["frames_completed"] + 1, S.at_frame + 1))
    _need(isinstance(started, float), "launch has no start time")
    owner = cooperative_platform.CooperativePlatform
    _need(isinstance(runtime, owner), "the runtime is not a CooperativePlatform")
    _need_shape("cooperative_platform:CooperativePlatform.call_address", _game_call_address(S.original))
    for name in ("resume_call", "_emulate_slice", "close_timing"):
        _need(getattr(type(runtime), name, None) is owner.__dict__.get(name),
              "%s is replaced on %s" % (name, type(runtime).__name__))
        _need_shape("cooperative_platform:CooperativePlatform." + name, owner.__dict__.get(name))
    engine = experimental_jit.__dict__.get("WarmJit")
    _need(isinstance(engine, type), "experimental_jit.WarmJit is missing")
    for name in ("__init__", "enable_dispatch", "enable_native_proxy", "close"):
        _need_shape("experimental_jit:WarmJit." + name, engine.__dict__.get(name))
    _need(getattr(runtime, "_experimental_jit", None) is None, "the fast engine is already on")
    machine = runtime.machine
    _need(getattr(machine, "_jit_backend", None) is None, "the machine already has an engine")
    start = getattr(machine, "emu_start", None)
    _need(getattr(start, "__func__", None) is getattr(type(machine), "emu_start", None),
          "machine.emu_start is not Unicorn's own")
    records = getattr(machine, "_jit_hook_records", None)
    _need(isinstance(records, dict), "the hook recorder (experimental_jit.record_hooks) is not in place")
    callbacks = getattr(machine, "_callbacks", {})
    for token, (kind, begin, end, _callback, _data) in list(records.items()):
        if token in callbacks and kind & UC_HOOK_CODE:
            _need(end >= begin, "a global code hook exists (the engine refuses those)")
    bridge = getattr(runtime, "_native_bridge", None)
    _need(bridge is not None and getattr(bridge, "native_handle", None) in callbacks,
          "the compiled bridge is not installed (enable_native_proxy needs it)")
    _need(runtime.current_thread == 0, "a worker thread is current")
    return report, started


def _rollback(runtime, backend):
    """Undo a half-made engine. The memory it mapped stays alive in S.keep. Returns a list of problems."""
    problems = []
    machine = runtime.machine
    try:
        if getattr(machine, "_jit_backend", None) is backend:
            backend.close()                   # the game's own: puts emu_start, mem_write, mem_map... back
        elif getattr(backend, "handle", None):
            backend.lib.dp_destroy(backend.handle)
            backend.handle = None
    except Exception as error:
        problems.append(_describe(error))
    try:
        if getattr(runtime, "_experimental_jit", None) is backend:
            runtime._experimental_jit = None
        start = getattr(machine, "emu_start", None)
        if getattr(start, "__func__", None) is not getattr(type(machine), "emu_start", None):
            problems.append("machine.emu_start is still not Unicorn's own")
    except Exception as error:
        problems.append(_describe(error))
    return problems


def _switch(runtime):
    """The four statements of run_client.py:115-118. Raises with the engine undone on any failure."""
    import experimental_jit
    engine = experimental_jit.WarmJit
    backend = engine.__new__(engine)
    S.keep.append(backend)
    began = time.perf_counter()
    try:
        engine.__init__(backend, runtime)
        backend.enable_dispatch()
        backend.enable_native_proxy()
    except BaseException as error:
        problems = _rollback(runtime, backend)
        if not isinstance(error, Exception):
            raise
        raise RuntimeError("switching on failed: %s%s" % (
            _describe(error), ("; undo problems: " + "; ".join(problems)) if problems else ""))
    runtime._experimental_jit = backend
    return backend, time.perf_counter() - began


def _end(state, why):
    """Stop waiting: put the game's call_address back on the class when it still holds this file's wrapper."""
    S.state, S.why = state, why
    try:
        if S.holder is not None and S.holder.__dict__.get("call_address") is S.wrapper:
            setattr(S.holder, "call_address", S.original)
        elif S.holder is not None:
            _note("call_address was wrapped again after this file; it stays as a pass-through")
    except Exception as error:
        _note("could not put call_address back: %s" % _describe(error))
    _note("%s: %s" % (state, why))


def _on_frame_call(runtime):
    S.draw_calls += 1
    launch = _find_launch()
    try:
        if launch is not None:
            report = launch.f_locals.get("report")
            done = report.get("frames_completed") if isinstance(report, dict) else None
            if type(done) is int and done < S.at_frame:
                return                         # not yet the chosen frame
        try:
            report, started = _examine(runtime, launch)
        except _Refuse as refusal:
            _end("refused", str(refusal))
            return
        try:
            backend, seconds = _switch(runtime)
        except Exception as error:
            _end("failed", "%s; the game switches at frame %d as before" % (error, GAME_SWITCH_FRAME))
            return
        since_launch = time.perf_counter() - started
        report["jit_activation_seconds"] = since_launch    # as run_client.py:119 does
        S.backend = backend
        S.activation = {"frame": S.at_frame + 1, "seconds_after_launch": round(since_launch, 3),
                        "switch_seconds": round(seconds, 3), "game_switch_frame": GAME_SWITCH_FRAME + 1}
        _end("on", "fast engine on before frame %d, %.1f s after launch (switch took %.3f s)"
             % (S.at_frame + 1, since_launch, seconds))
    finally:
        launch = None


def _make_wrapper(original):
    state = S

    def call_address(self, address, *args, instruction_limit=100_000, timeout_us=2_000_000):
        st = state
        if st.state == "waiting":
            try:
                if st.frame_address is None:
                    st.frame_address = st.base + self.elf.symbol(FRAME_SYMBOL)["address"]
                if address == st.frame_address:
                    _on_frame_call(self)
            except BaseException as error:
                if not isinstance(error, Exception):
                    raise
                _end("failed", "internal error: %s" % _describe(error))
        return original(self, address, *args, instruction_limit=instruction_limit, timeout_us=timeout_us)

    call_address._nemo_earlyjit = True
    return call_address


def install(holder, base):
    """Wrap holder.call_address (tests pass a stand-in class). True when waiting."""
    current = holder.__dict__.get("call_address")
    if getattr(current, "_nemo_earlyjit", False):
        S.why = "call_address is already wrapped by this file"
        _note("stays off: " + S.why)
        return False
    problem = _shape_problem("cooperative_platform:CooperativePlatform.call_address", _game_call_address(current))
    if problem:
        S.why = problem
        _note("stays off: " + problem)
        return False
    S.holder, S.original, S.base = holder, current, base
    S.wrapper = _make_wrapper(current)
    setattr(holder, "call_address", S.wrapper)
    S.state = "waiting"
    S.applied = True
    _note("waiting for drawFrame %d (%s)" % (S.at_frame + 1, VERSION))
    return True


def apply(notes=None):
    """Switch on if NEMO_FIX_EARLYJIT is exactly '1'. Must run before the game's first drawFrame. Never raises."""
    try:
        if notes is not None:
            S.notes = notes
        if S.applied:
            return S.state in ("waiting", "on")
        if os.environ.get(SWITCH) != "1":
            return False
        try:
            S.at_frame = _frame_setting()
        except _Refuse as refusal:
            S.why = str(refusal)
            _note("stays off: " + S.why)
            return False
        wanted = os.environ.get("NEMO_CPU_BACKEND", "unicorn")
        if wanted != "dynarmic":
            S.why = "the fast engine is not selected (NEMO_CPU_BACKEND is %r)" % (wanted,)
            _note("stays off: " + S.why)
            return False
        import cooperative_platform
        import smoke_original
        return install(cooperative_platform.CooperativePlatform, smoke_original.BASE)
    except Exception as error:
        S.state = "off"
        S.why = "could not be switched on: %s" % _describe(error)
        _note(S.why)
        return False


def uninstall():
    """Stop waiting (an engine already switched on stays: the game closes it at exit). Never raises."""
    try:
        if S.state == "waiting":
            _end("uninstalled", "uninstall() was called")
    except Exception as error:
        _note("uninstall: %s" % _describe(error))


def summary():
    """The 'early_jit' entry of the session report: plain JSON values only. Never raises."""
    try:
        backend = S.backend
        runtime = getattr(backend, "runtime", None)
        active = bool(backend is not None and getattr(runtime, "_experimental_jit", None) is backend
                      and getattr(backend, "handle", None))
        return {"version": VERSION, "switch": SWITCH, "wanted": os.environ.get(SWITCH) == "1",
                "frame_setting": S.at_frame, "applied": S.applied, "state": S.state, "why": S.why,
                "drawframe_calls_seen": S.draw_calls, "activation": dict(S.activation) if S.activation else None,
                "engine_still_active": active,
                "interpreter_fallbacks": int(backend.fallbacks) if active else None,
                "engines_made": len(S.keep)}
    except Exception as error:
        return {"version": VERSION, "error": _describe(error)}
