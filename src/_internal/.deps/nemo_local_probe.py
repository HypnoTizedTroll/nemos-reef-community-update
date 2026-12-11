"""Deep look at long frames - part of KL's local package for Nemo's Reef Revival (2026-12-06).

OPT-IN: it runs only when the environment has NEMO_DEEP=1 (the test-mode menu sets that).
It READS ONLY. It wraps one function, frame_pacing.wait_for_frame, calls the function that was
there with the same arguments and hands back the same result or the same exception.

Why: one frame of the game sometimes takes seconds (opening the Nursery). The measuring core says
how long the frame took and which of its timers ran. This file says where the game's main thread
actually was. While a frame has been running for longer than the threshold (250 ms unless
NEMO_DEEP_MS says otherwise), a helper thread looks every 10 ms at which Python functions the
main thread is in. When that frame ends, ONE line of JSON is added to
    %LOCALAPPDATA%/NemosReef/reports/deep_<date-time>.jsonl
holding:
  ms             how long it was from the end of the frame before to the end of this frame's work
  gap_ms         the part of ms that passed BETWEEN frames, before the game began this frame (a dialog
                 on screen, the engine switching); only when the game's own frame start is known
  work_ms        the rest: this frame's own work. A line with a large gap_ms and a small work_ms is a
                 pause between frames, not a freeze inside one
  samples        how many looks were possible. Far fewer than (ms - threshold) / 10 means the time
                 went into native code that keeps Python locked (the emulator core itself)
  innermost      the functions the main thread was found in, most frequent first
  innermost_lines   the same by source line
  on_stack       functions that were anywhere on the stack (who called the slow part)
  stacks         the most frequent whole call chains
  imports        which of the game's system calls ran during that frame and how often
  heap           size of the game's memory allocator lists when the frame ended
Short frames cost two clock reads and one small dictionary copy; nothing is written for them.

Undo: delete this file with the game closed, or start the game without NEMO_DEEP=1.
Runs on Python 3.12 to 3.14 and imports only modules that are built into Python or that the
measuring core already uses (_thread, atexit, json, os, sys, time).
"""
import _thread
import atexit
import json
import os
import sys
import time

VERSION = "KL local package 2026-12-06 / deep probe 2"
INTERVAL = 0.010     # seconds between two looks at the main thread during a long frame
IDLE = 0.050         # seconds between checks while no frame is long
DEPTH = 14           # stack entries kept per look, innermost first
MAX_SAMPLES = 12000  # looks kept for one frame (two minutes at 10 ms)
MAX_LINES = 400      # lines written in one session


class _State:
    def __init__(self):
        self.applied = False
        self.threshold = 0.25
        self.main = None       # ident of the thread that runs the frames
        self.started = None    # clock value when the current frame's work began; None between frames
        self.samples = []      # (frame start, clock, stack), appended by the helper thread
        self.stop = False
        self.runtime = None    # the game's runtime object, found once, read only
        self.searched = 0
        self.before = None     # import counts when the current frame began
        self.frames = 0
        self.long_frames = 0
        self.lines = 0
        self.dropped = 0
        self.log = None
        self.path = None
        self.notes = None
        self.noted = set()


S = _State()


def _note(text):
    try:
        notes = S.notes
        if notes is not None and len(notes) < 400:
            notes.append("deep probe: " + str(text))
    except Exception:
        pass


def _note_once(key, error):
    if key not in S.noted:
        S.noted.add(key)
        _note("%s failed once and was skipped: %s: %s" % (key, type(error).__name__, error))


def _now_text():
    moment = time.time()
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(moment)) + ".%03d" % int((moment % 1) * 1000)


def _sampler():
    """Helper thread: looks at the main thread's stack while a frame is running long."""
    try:
        clock, sleep, current = time.perf_counter, time.sleep, sys._current_frames
        while not S.stop:
            started, main = S.started, S.main
            if started is None or main is None:
                sleep(IDLE)
                continue
            now = clock()
            waited = now - started
            if waited < S.threshold:
                sleep(min(IDLE, S.threshold - waited + 0.001))
                continue
            try:
                frame = current().get(main)
                stack = []
                while frame is not None and len(stack) < DEPTH:
                    code = frame.f_code
                    stack.append((code.co_filename, frame.f_lineno, code.co_name))
                    frame = frame.f_back
                frame = None
                samples = S.samples
                if len(samples) < MAX_SAMPLES:
                    samples.append((started, now, tuple(stack)))
                else:
                    S.dropped += 1
            except Exception as error:
                _note_once("a look at the main thread", error)
            sleep(INTERVAL)
    except BaseException:
        return   # the program is closing; go quietly


def _find_runtime():
    """The frame loop keeps the game's runtime in a local called 'runtime'; read it, change nothing."""
    S.searched += 1
    frame = sys._getframe(2)
    for _ in range(6):
        if frame is None:
            return
        candidate = frame.f_locals.get("runtime")
        if candidate is not None and hasattr(candidate, "import_counts"):
            S.runtime = candidate
            return
        frame = frame.f_back


def _frame_begin(now):
    S.main = _thread.get_ident()
    S.frames += 1
    runtime = S.runtime
    if runtime is None and S.searched < 300:
        _find_runtime()
        runtime = S.runtime
        if runtime is None and S.searched == 300:
            _note("the game's runtime object was not found; lines will lack 'imports' and 'heap'")
    if runtime is not None:
        S.before = dict(runtime.import_counts)
    S.started = now


def _frame_end(now, frame_started=None):
    started = S.started
    if started is None:
        return
    S.started = None
    try:
        spent = now - started
        if spent >= S.threshold:
            _dump(started, now, spent, frame_started)
    finally:
        # Whatever happened above, the looks of this frame never stay behind for the next one.
        if S.samples:
            S.samples = []


def _top(counts, limit):
    return sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:limit]


def _dump(started, ended, spent, frame_started=None):
    S.long_frames += 1
    if S.lines >= MAX_LINES:
        return
    mine = [sample for sample in S.samples if sample[0] == started]
    record = {"kind": "long_frame", "time": _now_text(), "frame": S.frames, "ms": round(spent * 1000.0, 1),
              "threshold_ms": round(S.threshold * 1000.0, 1), "interval_ms": INTERVAL * 1000.0,
              "samples": len(mine)}
    if type(frame_started) in (int, float) and started <= frame_started <= ended:
        # The game read the same clock at the top of this frame (run_client.py:125). What lies before
        # that reading passed between two frames: the dialog loop, or the engine being switched.
        record["gap_ms"] = round((frame_started - started) * 1000.0, 1)
        record["work_ms"] = round((ended - frame_started) * 1000.0, 1)
    if mine:
        moments = [sample[1] for sample in mine]
        edges = [started + S.threshold] + moments + [ended]
        record["first_sample_ms"] = round((moments[0] - started) * 1000.0, 1)
        record["longest_gap_ms"] = round(max(later - earlier for earlier, later in zip(edges, edges[1:])) * 1000.0, 1)
        innermost, lines, on_stack, stacks = {}, {}, {}, {}
        for _, _, stack in mine:
            if not stack:
                continue
            names = ["%s:%s" % (os.path.basename(entry[0]), entry[2]) for entry in stack]
            first = stack[0]
            line = "%s:%s %s" % (os.path.basename(first[0]), first[1], first[2])   # the line can be None
            innermost[names[0]] = innermost.get(names[0], 0) + 1
            lines[line] = lines.get(line, 0) + 1
            for name in set(names):
                on_stack[name] = on_stack.get(name, 0) + 1
            chain = tuple(names[:8])
            stacks[chain] = stacks.get(chain, 0) + 1
        record["innermost"] = _top(innermost, 20)
        record["innermost_lines"] = _top(lines, 20)
        record["on_stack"] = _top(on_stack, 30)
        record["stacks"] = [[count, list(chain)] for chain, count in _top(stacks, 6)]
    if S.dropped:
        record["samples_dropped"] = S.dropped
    runtime, before = S.runtime, S.before
    if runtime is not None:
        try:
            if before is not None:
                delta = {}
                for name, value in dict(runtime.import_counts).items():
                    change = value - before.get(name, 0)
                    if change:
                        delta[str(name)] = change
                record["imports_total"] = sum(delta.values())
                record["imports"] = _top(delta, 40)
        except Exception as error:
            _note_once("reading the import counts", error)
        try:
            heap = runtime.heap
            record["heap"] = {"free_blocks": len(heap.free_blocks), "live": len(heap.live)}
        except Exception as error:
            _note_once("reading the allocator lists", error)
    _write(record)


def _write(record):
    log = S.log
    if log is None:
        return
    try:
        log.write(json.dumps(record) + "\n")
        log.flush()
        S.lines += 1
    except Exception as error:
        S.log = None
        _note("the deep-probe file could not be written and was closed: %s: %s" % (type(error).__name__, error))


def _open_log():
    try:
        import desktop_paths
        folder = os.path.join(os.fspath(desktop_paths.desktop_directory()), "reports")
        os.makedirs(folder, exist_ok=True)
        core = sys.modules.get("nemo_local_fixes")
        stamp = getattr(getattr(core, "RUN", None), "stamp", None) or time.strftime("%Y%m%d-%H%M%S")
        S.path = os.path.join(folder, "deep_%s.jsonl" % stamp)
        S.log = open(S.path, "a", encoding="utf-8")
        _write({"kind": "start", "time": _now_text(), "version": VERSION,
                "threshold_ms": round(S.threshold * 1000.0, 1), "python": sys.version.split()[0]})
    except Exception as error:
        S.log = None
        _note("the reports folder or the deep-probe file could not be opened: %s: %s"
              % (type(error).__name__, error))


def _at_exit():
    S.stop = True
    try:
        _write({"kind": "end", "time": _now_text(), "frames": S.frames, "long_frames": S.long_frames,
                "lines": S.lines, "samples_dropped": S.dropped, "runtime_found": S.runtime is not None})
        if S.log is not None:
            S.log.close()
    except Exception:
        pass


def _make_frame_hook(original):
    clock = time.perf_counter

    def wait_for_frame(*args, **kwargs):
        try:
            _frame_end(clock(), args[0] if args else kwargs.get("started"))
        except Exception as error:
            _note_once("the end-of-frame step", error)
        try:
            return original(*args, **kwargs)
        finally:
            try:
                _frame_begin(clock())
            except Exception as error:
                _note_once("the start-of-frame step", error)
    wait_for_frame._nemo_probe = True
    return wait_for_frame


def summary():
    return {"version": VERSION, "on": S.applied, "threshold_ms": round(S.threshold * 1000.0, 1),
            "frames": S.frames, "long_frames": S.long_frames, "lines": S.lines, "file": S.path,
            "runtime_found": S.runtime is not None}


def apply(notes=None):
    """Switch the deep probe on if NEMO_DEEP=1. Returns True when it is on. Never raises."""
    try:
        if notes is not None:
            S.notes = notes
        if S.applied:
            return True
        if os.environ.get("NEMO_DEEP") != "1":
            _note("off (NEMO_DEEP is not 1)")
            return False
        try:
            wanted = float(os.environ.get("NEMO_DEEP_MS", "250"))
            S.threshold = min(max(wanted, 50.0), 60000.0) / 1000.0
        except ValueError:
            S.threshold = 0.25
        import frame_pacing
        current = frame_pacing.wait_for_frame
        if getattr(current, "_nemo_probe", False):
            S.applied = True
            return True
        _open_log()
        frame_pacing.wait_for_frame = _make_frame_hook(current)
        _thread.start_new_thread(_sampler, ())
        atexit.register(_at_exit)
        S.applied = True
        _note("on, threshold %d ms, writing %s" % (int(S.threshold * 1000), S.path))
        return True
    except Exception as error:
        _note("could not be switched on: %s: %s" % (type(error).__name__, error))
        return False
