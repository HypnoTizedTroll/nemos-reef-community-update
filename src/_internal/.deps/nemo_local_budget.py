"""Loading-time budget: the game's window time is not charged to a guest call's deadline - part of KL's local
package for Nemo's Reef Revival (2026-12-07).

OPT-IN: it runs only when the environment has NEMO_FIX_BUDGET=1 (exactly "1"). Without it apply() returns
False and changes nothing.

Why
    cooperative_platform.CooperativePlatform.resume_call gives every host->guest call a WALL-CLOCK deadline
    (timeout_us; 5 s for each of the 596 static initializers, 2 s for JNI_OnLoad and the other runtime.call
    phases, 10 s for initPaths and init). Inside that loop it calls host_poll (run_client.poll ->
    glfw.poll_events), so time the WINDOW spends is charged to the guest. On 2026-12-07 03:45:50 one
    glfw.poll_events call blocked 5.52 s during initializer 164 (libsdr.so 0x58beec) and the launch stopped:
    "function at 0x158beec exceeded its cooperative execution budget". Every 12-07 launch had such a stall
    while loading (0.7 to 5.5 s).

What it does
    While the game is LOADING - from apply() until the first call of SdrRenderer.drawFrame - it wraps
    CooperativePlatform.call_address. Each call is passed to the game's own call_address unchanged; host_poll
    is timed for the length of the call. Only when the game's own code raises its budget error, and only when
    the guest itself (the call's time minus the window's time) has used LESS than the call's budget, the call
    is continued with the game's own resume_call for the budget that is left. The guest therefore gets exactly
    its budget of guest time: a guest that really hangs is still stopped after the same guest time, with the
    same message. It does not continue when: the instruction-counted mode is on (time_slice_us 0), the main
    guest thread is not in a state resume_call accepts ("running"/"ready"), a worker thread is current, another
    guest call was made inside this one (the error may be that call's; the game itself never does this), or more
    than HOST_CAP_SECONDS of window time has been forgiven in this call (or MAX_RESUMES continuations made). Every other error passes unchanged.
    At the first drawFrame call it puts the game's call_address back on the class, so play (per-frame calls,
    touches) runs the game's own function with no wrapper at all.

Undo: start the game without NEMO_FIX_BUDGET=1. Python 3.12 to 3.14, standard library only.
"""
import os
import time

VERSION = "KL local package 2026-12-07 / loading budget 1"
SWITCH = "NEMO_FIX_BUDGET"
BUDGET_TEXT = " exceeded its cooperative execution budget"
FRAME_SYMBOL = "Java_net_livingmobile_sdr_app_SdrRenderer_drawFrame"
HOST_CAP_SECONDS = 600.0
RESUMABLE = ("running", "ready")
MIN_RESUME_US = 1000      # every continuation runs at least one slice, so each loop turn makes progress
MAX_RESUMES = 1000


class _State:
    def __init__(self):
        self.applied = False
        self.state = "off"           # off / on / ended / stopped
        self.why = None
        self.notes = None
        self.holder = None
        self.original = None
        self.wrapper = None
        self.base = None
        self.frame_address = None
        self.clock = time.monotonic  # the clock resume_call uses for its deadline
        self.c = {"calls": 0, "budget_errors": 0, "resumes": 0, "rescued_calls": 0, "final_budget_errors": 0,
                  "not_resumed_counted_mode": 0, "not_resumed_state": 0, "not_resumed_cap": 0,
                  "not_resumed_nested": 0,
                  "host_seconds_total": 0.0, "worst_host_seconds_in_one_call": 0.0, "internal_errors": 0}
        self.rescued = []            # up to 20 {"address", "budget_s", "host_s", "guest_s", "resumes"}


S = _State()


def _note(text):
    try:
        if S.notes is not None and len(S.notes) < 400:
            S.notes.append("loading budget: " + str(text))
    except Exception:
        pass


def _is_budget_error(error):
    return type(error) is RuntimeError and str(error).endswith(BUDGET_TEXT)


def _end(why):
    """Loading is over (or this file gives up): put the game's own call_address back on the class."""
    if S.state == "on":
        S.state = "ended" if why == "first drawFrame call" else "stopped"
        S.why = why
        try:
            if S.holder is not None and S.holder.__dict__.get("call_address") is S.wrapper:
                setattr(S.holder, "call_address", S.original)
            else:
                _note("call_address was wrapped again after this file; it stays as a pass-through")
        except Exception as error:
            S.c["internal_errors"] += 1
            _note("could not put call_address back: %s: %s" % (type(error).__name__, error))
        _note("%s (%s)" % (S.state, why))


def _make_wrapper(original):
    state = S

    def call_address(self, address, *args, instruction_limit=100_000, timeout_us=2_000_000):
        st = state
        if st.state != "on":
            return original(self, address, *args, instruction_limit=instruction_limit, timeout_us=timeout_us)
        try:
            if st.frame_address is None:
                st.frame_address = st.base + self.elf.symbol(FRAME_SYMBOL)["address"]
            frame = address == st.frame_address
        except Exception as error:
            st.c["internal_errors"] += 1
            _end("drawFrame address not found: %s: %s" % (type(error).__name__, error))
            frame = True
        if frame:
            if st.state == "on":
                _end("first drawFrame call")
            return original(self, address, *args, instruction_limit=instruction_limit, timeout_us=timeout_us)
        st.c["calls"] += 1
        mark = st.c["calls"]
        clock = st.clock
        poll = self.host_poll
        spent = [0.0]
        timed = None
        if poll is not None:
            def timed():
                began = clock()
                try:
                    return poll()
                finally:
                    spent[0] += clock() - began
            self.host_poll = timed
        started = clock()
        resumes = 0
        try:
            try:
                return original(self, address, *args, instruction_limit=instruction_limit, timeout_us=timeout_us)
            except RuntimeError as error:
                if not _is_budget_error(error):
                    raise
                first = error
            st.c["budget_errors"] += 1
            budget = timeout_us / 1_000_000
            while True:
                guest = (clock() - started) - spent[0]
                if not self.time_slice_us:
                    st.c["not_resumed_counted_mode"] += 1
                    break
                if guest >= budget:
                    break
                # a guest call made inside this one: the error may be its own and the CPU holds its state
                if st.c["calls"] != mark:
                    st.c["not_resumed_nested"] += 1
                    break
                if spent[0] > HOST_CAP_SECONDS or resumes >= MAX_RESUMES:
                    st.c["not_resumed_cap"] += 1
                    break
                if self.current_thread != 0 or self.threads[0]["state"] not in RESUMABLE:
                    st.c["not_resumed_state"] += 1
                    break
                resumes += 1
                st.c["resumes"] += 1
                try:
                    value = self.resume_call(instruction_limit=instruction_limit,
                                             timeout_us=max(MIN_RESUME_US, int((budget - guest) * 1_000_000)))
                except RuntimeError as again:
                    if not _is_budget_error(again):
                        raise
                    continue
                st.c["rescued_calls"] += 1
                if len(st.rescued) < 20:
                    st.rescued.append({"address": "%#x" % address, "budget_s": round(budget, 3),
                                       "host_s": round(spent[0], 3),
                                       "guest_s": round((clock() - started) - spent[0], 3), "resumes": resumes})
                return value
            st.c["final_budget_errors"] += 1
            if resumes == 0:
                raise first
            raise RuntimeError(str(first))
        finally:
            if timed is not None and self.__dict__.get("host_poll") is timed:
                self.host_poll = poll
            st.c["host_seconds_total"] += spent[0]
            if spent[0] > st.c["worst_host_seconds_in_one_call"]:
                st.c["worst_host_seconds_in_one_call"] = spent[0]

    call_address._nemo_budget = True
    return call_address


def _fits(holder):
    """Why the game's code is not the shape this file was written for, or None when it is."""
    current = holder.__dict__.get("call_address")
    resume = holder.__dict__.get("resume_call")
    if getattr(current, "__code__", None) is None or getattr(resume, "__code__", None) is None:
        return "call_address or resume_call is missing or not a plain function"
    if getattr(current, "_nemo_budget", False):
        return "call_address is already wrapped by this file"
    for function in (current, resume):
        names = function.__code__.co_varnames[:function.__code__.co_argcount + function.__code__.co_kwonlyargcount]
        if "instruction_limit" not in names or "timeout_us" not in names:
            return "%s has no instruction_limit/timeout_us" % function.__name__
    if not any(type(c) is str and BUDGET_TEXT in c for c in resume.__code__.co_consts):
        return "resume_call does not raise the budget message this file knows"
    if "host_poll" not in resume.__code__.co_names:
        return "resume_call does not call host_poll"
    return None


def install(holder, base):
    """Wrap holder.call_address (tests pass a stand-in class). True when on."""
    why = _fits(holder)
    if why is not None:
        S.why = why
        _note("stays off: " + why)
        return False
    S.holder, S.original, S.base = holder, holder.__dict__["call_address"], base
    S.wrapper = _make_wrapper(S.original)
    setattr(holder, "call_address", S.wrapper)
    S.state = "on"
    S.applied = True
    _note("on until the first drawFrame call (%s)" % VERSION)
    return True


def apply(notes=None):
    """Switch on if NEMO_FIX_BUDGET is exactly '1'. Must run before the game's run() starts. Never raises."""
    try:
        if notes is not None:
            S.notes = notes
        if S.applied:
            return S.state == "on"
        if os.environ.get(SWITCH) != "1":
            return False
        import cooperative_platform
        import smoke_original
        return install(cooperative_platform.CooperativePlatform, smoke_original.BASE)
    except Exception as error:
        S.state = "off"
        S.why = "could not be switched on: %s: %s" % (type(error).__name__, error)
        _note(S.why)
        return False


def uninstall():
    try:
        _end("uninstall()")
    except Exception as error:
        _note("uninstall: %s: %s" % (type(error).__name__, error))


def summary():
    """The 'loading_budget' entry of the session report: plain JSON values only. Never raises."""
    try:
        c = dict(S.c)
        c["host_seconds_total"] = round(c["host_seconds_total"], 3)
        c["worst_host_seconds_in_one_call"] = round(c["worst_host_seconds_in_one_call"], 3)
        return {"version": VERSION, "applied": S.applied, "state": S.state, "why": S.why, "counters": c,
                "rescued": list(S.rescued)}
    except Exception as error:
        return {"version": VERSION, "error": "%s: %s" % (type(error).__name__, error)}
