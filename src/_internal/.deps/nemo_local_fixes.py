"""Measuring core of KL's local package for Nemo's Reef Revival (2026-12-06).

Loaded once by the loader beside it (.deps/initialize_client.py), which calls apply().
This file MEASURES ONLY. It never changes what the game does: every hook calls the
game's own function with the same arguments and hands back the same result or the
same exception. The three optional fixes live in nemo_local_switches.py (another
file); this file only asks that module to switch them on and reports what it said.

What it records, in %LOCALAPPDATA%/NemosReef/reports/ (the folder desktop_paths gives):
  hitches_<date-time>.csv   one line, written at once, for every frame over 50 ms,
                            plus event lines (dialog open/close, fullscreen switch,
                            F9 marker, slow server request, long gap between frames,
                            slow garbage collection, running totals once a minute)
  session_<date-time>.json  a dated copy of the game's own session report, which the
                            next launch would otherwise overwrite
and inside the session report, an entry "local_fixes" with totals per timer, the 20
worst frames, the hitch count, the switches and any notes.

Switches (environment):  NEMO_LOCAL_FIXES=0  the loader skips this file altogether
                         NEMO_MEASURE=0      apply() returns at once, installs nothing
                                             (the three optional fixes stay OFF too: this file is
                                             the only caller of nemo_local_switches)
                         NEMO_ART=1 / NEMO_ART_DUMP=1  load nemo_local_art.py (report key "art")
                         NEMO_FIX_SHOP=1     load nemo_local_shop.py (report key "shop_shortcut")
                         NEMO_FIX_CALLS=1    load nemo_local_fastcalls.py (report key "fast_calls")
                         NEMO_FIX_NATIVE_ALLOC=1  load nemo_local_nativealloc.py (report key "native_alloc");
                                             malloc/free in C (nemo_native_alloc.dll, SHA-256 checked)
                         NEMO_FIX_STAT=1     load nemo_local_statfast.py (report key "stat_fast")
                         NEMO_DEEP_CALLERS=1 load nemo_local_callers.py (report key "callers"; off with NEMO_FIX_CALLS=1)
                         NEMO_FIX_BUDGET=1   load nemo_local_budget.py (report key "loading_budget")
                         NEMO_FIX_GUEST=1    load nemo_local_guestcalls.py (report key "guest_calls"), but only
                                             with NEMO_FIX_GUEST_SET=mutex (its memory routines are not reviewed)
                         NEMO_FIX_UICACHE=1  load nemo_local_uicache.py (report key "ui_cache")
                         NEMO_FIX_CARDFRAME=1 load nemo_local_cardframe.py (report key "card_frames"): Nursery
                                             cards unlocked by a level-up get their card frame back
                         NEMO_FIX_SOUND=1    load nemo_local_sound.py (report key "sound"): F8 Settings panel,
                                             volumes, music player
                         NEMO_FIX_MOUSE=1    load nemo_local_mouse.py (report key "mouse")
                         NEMO_FIX_EARLYJIT=1 load nemo_local_earlyjit.py (report key "early_jit")
                         NEMO_FIX_ZOOM=1     load nemo_local_zoom.py (report key "zoom")
                         NEMO_FIX_QUESTARROW=1 load nemo_local_questarrow.py (report key "questarrow")
                         NEMO_FIX_REPLACE=1  load nemo_local_replace.py (report key "replace")
                         NEMO_FIX_GPUSKIN=1  load nemo_local_gpuskin.py (report key "gpu_skinning");
                                             NEMO_FIX_GPUSKIN_SET=all|draw|road picks its parts
                         NEMO_FIX_TILES=1    load nemo_local_tiles.py (report key "tiles")
                         NEMO_FIX_BUBBLES=1  load nemo_local_bubbles.py (report key "bubbles")
                         NEMO_FIX_BUNDLES=1  load nemo_local_bundles.py (report key "bundles")
                         NEMO_FIX_ATOMICS=1  load nemo_local_atomics.py (report key "atomics")
                         NEMO_FIX_EXISTS=1   load nemo_local_exists.py (report key "file_exists")
                         NEMO_FIX_SMALLFISH=1 load nemo_local_smallfish.py (report key "small_fish"); hides
                                             the small fish when zoomed out while the player's setting is on
                         NEMO_FIX_BACKUP=1   load nemo_local_backup.py (report key "backup"): a copy of the save,
                                             made first of all (before the server opens it)
                         NEMO_FIX_WINDOW=1   load nemo_local_window.py (report key "window")
                         NEMO_FIX_SCREENSHOT=1 load nemo_local_screenshot.py (report key "screenshot"): F12 / Shift+F12
                         NEMO_FIX_ESC=1      load nemo_local_esc.py (report key "esc"): Escape = the phone's Back
                         NEMO_FIX_SAVES=1    load nemo_local_saves.py (report key "saves"): save, load, reef slots and
                                             restart from the settings panel; started before the backup
                         NEMO_FIX_PRESENCE=1 load nemo_local_presence.py (report key "presence"): the Discord
                                             "Playing" status on its own thread; nothing without its app id
                         NEMO_FIX_FREESHOP=1 load nemo_local_freeshop.py (report key "free_shop"): the store
                                             of the game's own Treasures Cave, for the server's free packs
                         NEMO_FIX_OWNEDHOUSE=1 load nemo_local_ownedhouse.py (report key "owned_house"): an owned
                                             Tank Gang house keeps its Nursery card as "Already placed"
                         NEMO_DEEP_PCSAMPLE=1 load nemo_local_pcsample.py (report key "pcsample"); applied last,
                                             so its frame wrapper is the outermost
Undo: delete the .deps folder (or just this file) with the game closed.

Written to run on Python 3.12 to 3.14. It imports only gc, json, os, sys and time,
because a packaged game carries only the standard-library modules the game itself uses.
Timers are inclusive and can overlap (see TIMER_NOTE).
"""
import gc
import json
import os
import sys
import time

VERSION = "KL local package 2026-12-06 / measure-core 1"

HITCH_MS = 50.0            # a frame longer than this gets its own line
GAP_MS = 50.0              # time between two frames (dialogs, engine switch) worth a line
SLOW_REQUEST_MS = 100.0    # a server request slower than this gets a line
SLOW_GC_MS = 20.0          # a garbage-collection pause longer than this gets a line
WORST_KEPT = 20
MAX_HITCH_LINES = 200000   # runaway guard only (about 45 MB, two hours of nothing but slow frames); still counted after
TOTALS_EVERY_FRAMES = 1800  # about once a minute at 30 frames a second
KEY_F9_DEFAULT = 298       # GLFW_KEY_F9
PRESS_DEFAULT = 1          # GLFW_PRESS

TIMER_NOTE = ("Timers are inclusive and overlap: worker_pump contains whatever the workers did "
              "(stdio, net_call...); net_call contains guest_poll; stdio contains file_open; "
              "text_bitmap contains rgba4444; python_draw contains skinning. A frame's timer values "
              "cover everything since the previous frame ended, including any gap.")

# label, module, class (or the name of an object inside the module), attribute, kind
TARGETS = (
    ("pvrtc_decode", "pvrtc_texture", None, "decode", "timer"),
    ("rgba4444", "bitmap_conversion", None, "rgba4444", "timer"),
    ("text_bitmap", "graphics_platform", "GraphicsPlatform", "accelerate_bitmap", "timer"),
    ("skinning", "palette_skinning", "Palette", "transform_indexed", "timer"),
    ("python_draw", "graphics_platform", "GraphicsPlatform", "draw", "timer"),
    ("stdio", "native_platform", "NativePlatform", "stdio", "timer"),
    ("file_open", "guest_files", "GuestFiles", "open", "timer"),
    ("file_stat", "guest_files", "GuestFiles", "stat_arm32", "timer"),
    ("asset_zip_read", "guest_files", "GuestFiles", "read_asset", "timer"),
    ("text_entry", "desktop_text", None, "create_entry", "timer"),
    ("net_call", "desktop_network", "DesktopNetwork", "call", "net_call"),
    ("guest_poll", "desktop_network", "DesktopNetwork", "poll", "timer"),
    ("network_probe", "desktop_network", "DesktopNetwork", "connected", "timer"),
    ("worker_pump", "cooperative_platform", "CooperativePlatform", "pump_workers", "timer"),
    ("dialog_sync", "message_box_overlay", "MessageBoxOverlay", "sync", "dialog"),
    ("fullscreen", "desktop_gl", "DesktopGL", "toggle_fullscreen", "fullscreen"),
    ("swap_buffers", "desktop_gl", "glfw", "swap_buffers", "timer"),
    ("poll_events", "desktop_gl", "glfw", "poll_events", "timer"),
)
LABELS = [target[0] for target in TARGETS] + ["gc"]
GC_SLOT = len(LABELS) - 1
ACC = [0.0] * len(LABELS)    # seconds, running total per timer
CNT = [0] * len(LABELS)      # calls per timer
MAXV = [0.0] * len(LABELS)   # worst single call per timer
LAST = [0.0] * len(LABELS)   # ACC as it stood when the previous frame ended
INSTALLED = {}               # hook name -> True / False
NOTES = []                   # plain lines: everything that could not be installed or written
_MISSING = object()
_TRACKED = ("connect", "send", "recv", "close")
_BUCKET_NAMES = ("up_to_34.5_ms", "up_to_40_ms", "up_to_50_ms", "up_to_100_ms",
                 "up_to_250_ms", "up_to_1000_ms", "over_1000_ms")


class _Run:
    """Everything this session has counted so far."""

    def __init__(self):
        self.applied = False
        self.result = None
        self.stamp = time.strftime("%Y%m%d-%H%M%S")
        self.folder = None
        self.log = None
        self.log_path = None
        self.copy_path = None
        self.copies = 0
        self.frames = 0
        self.frame_seconds = 0.0
        self.previous_end = None
        self.buckets = [0] * len(_BUCKET_NAMES)
        self.hitches = 0
        self.hitch_lines = 0
        self.gaps = 0
        self.worst = []            # (seconds, dict), longest first
        self.worst_floor = 0.0
        self.events = {}           # kind -> count
        self.recent_events = []    # last lines, kept in memory in case the file cannot be written
        self.marks = 0
        self.dialog_token = None
        self.dialog_opened = 0.0
        self.requests = {}         # socket number -> record
        self.request_count = 0
        self.request_seconds = 0.0
        self.request_worst = 0.0
        self.slow_requests = 0
        self.gc_started = None
        self.gc_pending = []       # slow collections, written at the next frame
        self.switches = None
        self.report_hooked = False
        self.noted = set()


RUN = _Run()


# ---------------------------------------------------------------- small helpers

def _note(text):
    if len(NOTES) < 400:
        NOTES.append(str(text))


def _note_once(key, error):
    if key not in RUN.noted:
        RUN.noted.add(key)
        _note("%s failed once and was skipped: %s: %s" % (key, type(error).__name__, error))


def _now_text(moment=None):
    moment = time.time() if moment is None else moment
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(moment)) + ".%03d" % int((moment % 1) * 1000)


def _ms(seconds):
    return "%.2f" % (seconds * 1000.0)


def _write(line):
    log = RUN.log
    if log is None:
        return
    try:
        log.write(line + "\n")
        log.flush()
    except Exception as error:
        RUN.log = None
        _note("the hitch log could not be written and was closed: %s: %s" % (type(error).__name__, error))


def _event(kind, detail=""):
    """One event line in the hitch log, written and flushed at once."""
    RUN.events[kind] = RUN.events.get(kind, 0) + 1
    detail = str(detail).replace('"', "'").replace("\r", " ").replace("\n", " ")
    stamp = _now_text()
    RUN.recent_events.append("%s %s frame %d %s" % (stamp, kind, RUN.frames, detail))
    if len(RUN.recent_events) > 300:
        del RUN.recent_events[:100]
    _write(",".join([stamp, kind, str(RUN.frames), "", "", ""] + [""] * len(LABELS) + ['"%s"' % detail]))


def _open_log():
    try:
        import desktop_paths
        folder = os.path.join(os.fspath(desktop_paths.desktop_directory()), "reports")
        os.makedirs(folder, exist_ok=True)
        RUN.folder = folder
        RUN.copy_path = os.path.join(folder, "session_%s.json" % RUN.stamp)
        path = os.path.join(folder, "hitches_%s.csv" % RUN.stamp)
        new = not os.path.exists(path)
        RUN.log = open(path, "a", encoding="utf-8")
        RUN.log_path = path
        if new:
            _write(",".join(["time", "kind", "frame", "total_ms", "before_wait_ms", "gap_ms"]
                            + [label + "_ms" for label in LABELS] + ["detail"]))
    except Exception as error:
        RUN.log = None
        _note("the reports folder or hitch log could not be opened; events are kept in memory only: %s: %s"
              % (type(error).__name__, error))


# ---------------------------------------------------------------- wrappers

def _make_timer(original, slot):
    acc, cnt, worst, clock = ACC, CNT, MAXV, time.perf_counter

    def timed(*args, **kwargs):
        started = clock()
        try:
            return original(*args, **kwargs)
        finally:
            spent = clock() - started
            acc[slot] += spent
            cnt[slot] += 1
            if spent > worst[slot]:
                worst[slot] = spent
    return timed


def _request_line(args, count):
    """'POST /api/name' from the first bytes the game just sent (read-only look at guest memory)."""
    try:
        data = bytes(args[1].machine.mem_read(args[3][1], min(int(count), 200)))
        words = data.split(b"\r\n", 1)[0].decode("latin-1").split(" ")
        if len(words) < 2 or not words[0].isalpha():
            return "?"
        parts = []
        for part in words[1].split("?", 1)[0].split("/"):
            # anything long or number-like could be an identity: keep it out of the log
            parts.append("~" if len(part) > 20 or sum(ch.isdigit() for ch in part) >= 5 else part)
        return (words[0] + " " + "/".join(parts))[:100]
    except Exception:
        return "?"


def _finish_request(descriptor, record, now):
    if not record["sent"]:
        return
    end = record["last"] if record["last"] is not None else now
    seconds = max(0.0, end - record["start"])
    RUN.request_count += 1
    RUN.request_seconds += seconds
    if seconds > RUN.request_worst:
        RUN.request_worst = seconds
    if seconds * 1000.0 > SLOW_REQUEST_MS:
        RUN.slow_requests += 1
        first = "" if record["first"] is None else _ms(record["first"] - record["start"])
        _event("SERVER_REQUEST", "ms=%s; what=%s; started=%s; first_byte_ms=%s; sent=%d; received=%d; "
               "inside_socket_calls_ms=%s; socket=%s; answered=%s"
               % (_ms(seconds), record["what"] or "?", _now_text(record["wall"]), first, record["sent"],
                  record["received"], _ms(record["busy"]), descriptor, "yes" if record["last"] is not None else "no"))


def _new_request(started):
    return {"start": started, "wall": time.time(), "sent": 0, "received": 0, "first": None, "last": None,
            "busy": 0.0, "what": None}


def _track_request(args, result, started, ended):
    name = args[2]
    if name not in _TRACKED:
        return
    values = args[3]
    descriptor = values[0]
    requests = RUN.requests
    record = requests.get(descriptor)
    if name == "connect":
        if record is not None:
            _finish_request(descriptor, record, started)
        record = requests[descriptor] = _new_request(started)
    elif record is None:
        if name == "close":
            return
        record = requests[descriptor] = _new_request(started)
    elif name == "send" and record["received"]:
        _finish_request(descriptor, record, started)   # the same connection is used for another request
        record = requests[descriptor] = _new_request(started)
    record["busy"] += ended - started
    if name == "send":
        if isinstance(result, int) and result > 0:
            record["sent"] += result
            if record["what"] is None:
                record["what"] = _request_line(args, result)
    elif name == "recv":
        if isinstance(result, int) and result >= 0 and not (len(values) > 3 and values[3] & 2):
            record["received"] += result
            record["last"] = ended
            if result and record["first"] is None:
                record["first"] = ended
    elif name == "close":
        del requests[descriptor]
        _finish_request(descriptor, record, ended)


def _make_net_call(original, slot):
    acc, cnt, worst, clock = ACC, CNT, MAXV, time.perf_counter

    def call(*args, **kwargs):
        started = clock()
        failed = True
        result = None
        try:
            result = original(*args, **kwargs)
            failed = False
            return result
        finally:
            ended = clock()
            spent = ended - started
            acc[slot] += spent
            cnt[slot] += 1
            if spent > worst[slot]:
                worst[slot] = spent
            if not failed:
                try:
                    _track_request(args, result, started, ended)
                except Exception as error:
                    _note_once("server request timing", error)
    return call


def _dialog_seen(args, kwargs, now):
    token = args[1] if len(args) > 1 else kwargs.get("token")
    if token is RUN.dialog_token:
        return
    if RUN.dialog_token is not None:
        _event("DIALOG_CLOSE", "shown_ms=%s" % _ms(now - RUN.dialog_opened))
    RUN.dialog_token = token
    if token is not None:
        RUN.dialog_opened = now
        title = args[2] if len(args) > 2 else kwargs.get("title", "")
        _event("DIALOG_OPEN", "title=%s" % str(title)[:80])


def _make_dialog(original, slot):
    acc, cnt, worst, clock = ACC, CNT, MAXV, time.perf_counter

    def sync(*args, **kwargs):
        started = clock()
        try:
            return original(*args, **kwargs)
        finally:
            ended = clock()
            spent = ended - started
            acc[slot] += spent
            cnt[slot] += 1
            if spent > worst[slot]:
                worst[slot] = spent
            try:
                _dialog_seen(args, kwargs, ended)
            except Exception as error:
                _note_once("dialog event", error)
    return sync


def _make_fullscreen(original, slot):
    acc, cnt, worst, clock = ACC, CNT, MAXV, time.perf_counter

    def toggle_fullscreen(*args, **kwargs):
        started = clock()
        failed = True
        try:
            result = original(*args, **kwargs)
            failed = False
            return result
        finally:
            spent = clock() - started
            acc[slot] += spent
            cnt[slot] += 1
            if spent > worst[slot]:
                worst[slot] = spent
            try:
                state = getattr(args[0], "fullscreen", None) if args else None
                _event("FULLSCREEN", "now=%s; took_ms=%s%s" % (
                    "on" if state is True else "off" if state is False else "unknown", _ms(spent),
                    "; the switch raised an error" if failed else ""))
            except Exception as error:
                _note_once("fullscreen event", error)
    return toggle_fullscreen


def _make_key(original, slot):
    key_f9, press = KEY_F9_DEFAULT, PRESS_DEFAULT
    try:
        glfw = getattr(sys.modules.get("desktop_gl"), "glfw", None)
        key_f9 = int(getattr(glfw, "KEY_F9", KEY_F9_DEFAULT))
        press = int(getattr(glfw, "PRESS", PRESS_DEFAULT))
    except Exception as error:
        _note_once("reading the F9 key number", error)

    def key(*args, **kwargs):
        try:   # args: self, window, key, scancode, action, modifiers
            if len(args) >= 5 and args[2] == key_f9 and args[4] == press:
                RUN.marks += 1
                _event("MARK", "MARK %d" % RUN.marks)
        except Exception as error:
            _note_once("F9 marker", error)
        return original(*args, **kwargs)
    return key


def _gc_callback(phase, info):
    try:
        if phase == "start":
            RUN.gc_started = time.perf_counter()
        elif RUN.gc_started is not None:
            spent = time.perf_counter() - RUN.gc_started
            RUN.gc_started = None
            ACC[GC_SLOT] += spent
            CNT[GC_SLOT] += 1
            if spent > MAXV[GC_SLOT]:
                MAXV[GC_SLOT] = spent
            if spent * 1000.0 > SLOW_GC_MS and len(RUN.gc_pending) < 50:
                RUN.gc_pending.append((time.time(), spent, info.get("generation"), info.get("collected")))
    except Exception:
        pass


_MAKERS = {"timer": _make_timer, "net_call": _make_net_call, "dialog": _make_dialog,
           "fullscreen": _make_fullscreen, "key": _make_key}


def _wrap(label, module_name, holder_name, attribute, kind):
    """Replace one function by its measuring wrapper. Never raises; returns True when installed."""
    where = ".".join(part for part in (module_name, holder_name, attribute) if part)
    try:
        module = sys.modules.get(module_name)
        if module is None:
            module = __import__(module_name)
        owner = module
        if holder_name is not None:
            owner = getattr(module, holder_name, _MISSING)
            if owner is _MISSING:
                _note("%s: %s.%s was not found; not measured" % (label, module_name, holder_name))
                return False
        raw = vars(owner).get(attribute, _MISSING)
        if raw is _MISSING:
            _note("%s: %s was not found; not measured" % (label, where))
            return False
        if isinstance(raw, (staticmethod, classmethod, property)) or not callable(raw):
            _note("%s: %s is not a plain function; left alone" % (label, where))
            return False
        if getattr(raw, "_nemo_measure", None):
            return True
        wrapper = _MAKERS[kind](raw, LABELS.index(label) if label in LABELS else None)
        wrapper._nemo_measure = label
        wrapper.__wrapped__ = raw
        for name in ("__name__", "__qualname__", "__doc__", "__module__"):
            try:
                setattr(wrapper, name, getattr(raw, name))
            except Exception:
                pass
        setattr(owner, attribute, wrapper)
        return True
    except Exception as error:
        _note("%s: %s could not be measured: %s: %s" % (label, where, type(error).__name__, error))
        return False


# ---------------------------------------------------------------- the frame hook

def _frame_values():
    return [ACC[index] - LAST[index] for index in range(len(LABELS))]


def _frame_done(args, kwargs, entered, ended):
    run = RUN
    started = args[0] if args else kwargs.get("started")
    if isinstance(started, bool) or not isinstance(started, (int, float)):
        started = entered
    run.frames += 1
    total = ended - started
    before = entered - started
    gap = 0.0 if run.previous_end is None else started - run.previous_end
    run.previous_end = ended
    run.frame_seconds += total
    ms = total * 1000.0
    run.buckets[0 if ms <= 34.5 else 1 if ms <= 40 else 2 if ms <= 50 else 3 if ms <= 100
                else 4 if ms <= 250 else 5 if ms <= 1000 else 6] += 1
    hitch = ms > HITCH_MS
    if hitch or total > run.worst_floor or len(run.worst) < WORST_KEPT:
        values = _frame_values()
        stamp = _now_text()
        if hitch:
            run.hitches += 1
            if run.hitch_lines < MAX_HITCH_LINES:
                run.hitch_lines += 1
                _write(",".join([stamp, "HITCH", str(run.frames), _ms(total), _ms(before), _ms(gap)]
                                + [_ms(value) for value in values] + [""]))
                if run.hitch_lines == MAX_HITCH_LINES:
                    _event("NOTE", "no more HITCH lines in this file (limit %d); they are still counted"
                           % MAX_HITCH_LINES)
        entry = {"frame": run.frames, "time": stamp, "total_ms": round(ms, 2),
                 "before_wait_ms": round(before * 1000.0, 2), "gap_ms": round(gap * 1000.0, 2)}
        for index, value in enumerate(values):
            if value > 0.00001:
                entry[LABELS[index] + "_ms"] = round(value * 1000.0, 2)
        run.worst.append((total, entry))
        run.worst.sort(key=lambda item: -item[0])
        del run.worst[WORST_KEPT:]
        if len(run.worst) == WORST_KEPT:
            run.worst_floor = run.worst[-1][0]
    LAST[:] = ACC
    if gap * 1000.0 > GAP_MS:
        run.gaps += 1
        _event("GAP", "ms=%s; time between the end of the frame before and the start of this one "
               "(a dialog on screen, or the engine switching)" % _ms(gap))
    if run.gc_pending:
        pending, run.gc_pending = run.gc_pending, []
        for moment, spent, generation, collected in pending:
            _event("GC_PAUSE", "ms=%s; at=%s; generation=%s; collected=%s"
                   % (_ms(spent), _now_text(moment), generation, collected))
    if run.frames % TOTALS_EVERY_FRAMES == 0:
        _write_totals()
    if not run.report_hooked and (run.frames <= 3 or run.frames % 900 == 0):
        _install_report()


def _write_totals():
    """Running totals as one line: the timer columns hold total ms so far, the detail the counts."""
    RUN.events["TOTALS"] = RUN.events.get("TOTALS", 0) + 1
    _write(",".join([_now_text(), "TOTALS", str(RUN.frames), _ms(RUN.frame_seconds), "", ""]
                    + [_ms(value) for value in ACC]
                    + ['"hitches=%d; calls: %s"' % (RUN.hitches, " ".join(
                        "%s=%d" % (LABELS[index], CNT[index]) for index in range(len(LABELS)) if CNT[index]))]))


def _make_frame_hook(original, slot=None):
    clock = time.perf_counter

    def wait_for_frame(*args, **kwargs):
        entered = clock()
        try:
            return original(*args, **kwargs)
        finally:
            try:
                _frame_done(args, kwargs, entered, clock())
            except Exception as error:
                _note_once("frame hook", error)
    return wait_for_frame


_MAKERS["frame"] = _make_frame_hook


# ---------------------------------------------------------------- the report at exit

def _plain(value, depth=0):
    """A copy that json can always write."""
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        return value if value == value and value not in (float("inf"), float("-inf")) else repr(value)
    if depth > 6:
        return repr(value)[:200]
    if isinstance(value, dict):
        return {str(key): _plain(item, depth + 1) for key, item in list(value.items())[:500]}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_plain(item, depth + 1) for item in list(value)[:500]]
    return repr(value)[:200]


def summary():
    """The 'local_fixes' entry of the session report."""
    frames = max(1, RUN.frames)
    timers = {}
    for index, label in enumerate(LABELS):
        timers[label] = {"installed": bool(INSTALLED.get(label, False)), "calls": CNT[index],
                         "total_ms": round(ACC[index] * 1000.0, 1), "worst_ms": round(MAXV[index] * 1000.0, 2),
                         "ms_per_frame": round(ACC[index] * 1000.0 / frames, 3),
                         "calls_per_frame": round(CNT[index] / frames, 2)}
    switches_module = sys.modules.get("nemo_local_switches")
    state = getattr(switches_module, "STATE", None)
    open_requests = sum(1 for record in RUN.requests.values() if record["sent"])
    return {
        "version": VERSION,
        "python": sys.version.split()[0],
        "switches": _plain(RUN.switches),
        "switch_state": _plain(dict(state)) if isinstance(state, dict) else None,
        "notes": [str(note) for note in NOTES],
        "hooks": dict(INSTALLED),
        "frames": RUN.frames,
        "frame_ms_total": round(RUN.frame_seconds * 1000.0, 1),
        "frame_ms_mean": round(RUN.frame_seconds * 1000.0 / frames, 3),
        "frame_lengths": dict(zip(_BUCKET_NAMES, RUN.buckets)),
        "hitch_threshold_ms": HITCH_MS,
        "hitch_count": RUN.hitches,
        "hitch_lines_written": RUN.hitch_lines,
        "gap_count": RUN.gaps,
        "timers": timers,
        "timer_note": TIMER_NOTE,
        "worst_frames": [item[1] for item in RUN.worst],
        "server_requests": {"count": RUN.request_count, "total_ms": round(RUN.request_seconds * 1000.0, 1),
                            "worst_ms": round(RUN.request_worst * 1000.0, 2),
                            "slow_threshold_ms": SLOW_REQUEST_MS, "slow_count": RUN.slow_requests,
                            "still_open_at_exit": open_requests},
        "events": dict(RUN.events),
        "marks": RUN.marks,
        "last_events": list(RUN.recent_events[-40:]),
        "deep_probe": _deep_probe_summary(),
        "art": _art_summary(),
        "shop_shortcut": _shop_summary(),
        "fast_calls": _fast_calls_summary(),
        "stat_fast": _module_summary("nemo_local_statfast"),
        "callers": _module_summary("nemo_local_callers"),
        "loading_budget": _module_summary("nemo_local_budget"),
        "guest_calls": _module_summary("nemo_local_guestcalls"),
        "ui_cache": _module_summary("nemo_local_uicache"),
        "mouse": _module_summary("nemo_local_mouse"),
        "sound": _module_summary("nemo_local_sound"),
        "early_jit": _module_summary("nemo_local_earlyjit"),
        "native_alloc": _module_summary("nemo_local_nativealloc"),
        "zoom": _module_summary("nemo_local_zoom"),
        "questarrow": _module_summary("nemo_local_questarrow"),
        "gpu_skinning": _module_summary("nemo_local_gpuskin"),
        "tiles": _module_summary("nemo_local_tiles"),
        "bubbles": _module_summary("nemo_local_bubbles"),
        "bundles": _module_summary("nemo_local_bundles"),
        "atomics": _module_summary("nemo_local_atomics"),
        "file_exists": _module_summary("nemo_local_exists"),
        "small_fish": _module_summary("nemo_local_smallfish"),
        "pcsample": _module_summary("nemo_local_pcsample"),
        "replace": _module_summary("nemo_local_replace"),
        "backup": _module_summary("nemo_local_backup"),
        "window": _module_summary("nemo_local_window"),
        "screenshot": _module_summary("nemo_local_screenshot"),
        "esc": _module_summary("nemo_local_esc"),
        "saves": _module_summary("nemo_local_saves"),
        "presence": _module_summary("nemo_local_presence"),
        "card_frames": _module_summary("nemo_local_cardframe"),
        "free_shop": _module_summary("nemo_local_freeshop"),
        "owned_house": _module_summary("nemo_local_ownedhouse"),
        "files": {"reports_folder": RUN.folder, "hitch_log": RUN.log_path, "session_copy": RUN.copy_path},
    }


def _write_copy(value):
    """A dated copy of the whole report, in the game's own format (json, indent 2, utf-8)."""
    if RUN.copy_path is None:
        return
    RUN.copies += 1
    path = RUN.copy_path if RUN.copies == 1 else RUN.copy_path[:-5] + "_%d.json" % RUN.copies
    with open(path, "w", encoding="utf-8") as output:
        output.write(json.dumps(value, indent=2, ensure_ascii=False) + "\n")


def _make_report(original, slot=None):
    def write_json(*args, **kwargs):
        value = args[1] if len(args) > 1 else kwargs.get("value")
        added = False
        try:
            if isinstance(value, dict):
                try:
                    _write_totals()
                    _event("END", "report being written; frames=%d; hitches=%d" % (RUN.frames, RUN.hitches))
                    entry = summary()
                    json.dumps(entry)          # proof that the entry cannot break the game's own writer
                except Exception as error:
                    entry = {"version": VERSION, "error": "%s: %s" % (type(error).__name__, error)}
                value["local_fixes"] = entry
                added = True
        except Exception as error:
            _note_once("adding local_fixes to the report", error)
        try:
            return original(*args, **kwargs)
        finally:
            if added:
                try:
                    _write_copy(value)
                except Exception as error:
                    _note("the dated copy of the report could not be written: %s: %s"
                          % (type(error).__name__, error))
    return write_json


_MAKERS["report"] = _make_report


def _install_report():
    """Hook run_client.write_json. Returns True when it is in place. Safe to call again and again."""
    if RUN.report_hooked:
        return True
    try:
        for name in ("run_client", "__main__"):
            module = sys.modules.get(name)
            if module is None or not callable(vars(module).get("write_json")):
                continue
            if name == "__main__" and not callable(vars(module).get("launch")):
                continue
            if _wrap("report", name, None, "write_json", "report"):
                RUN.report_hooked = True
                INSTALLED["report"] = True
                return True
    except Exception as error:
        _note_once("report hook", error)
    return False


# ---------------------------------------------------------------- apply

def _apply_switches():
    try:
        import nemo_local_switches
    except ImportError as error:
        _note("nemo_local_switches is not here, so no fix can be switched on in this run (%s)" % error)
        return
    except Exception as error:
        _note("nemo_local_switches could not be loaded: %s: %s" % (type(error).__name__, error))
        return
    try:
        result = nemo_local_switches.apply(NOTES)
        if isinstance(result, dict):
            RUN.switches = {str(key): result[key] for key in result}
        else:
            RUN.switches = {}
            _note("nemo_local_switches.apply returned %r instead of a dict of switches" % (result,))
    except Exception as error:
        _note("nemo_local_switches.apply failed; whatever it had not yet switched on stays off: %s: %s"
              % (type(error).__name__, error))


def _apply_deep_probe():
    """The optional deep look at long frames (nemo_local_probe.py). Loaded only when NEMO_DEEP=1."""
    if os.environ.get("NEMO_DEEP") != "1":
        return
    try:
        import nemo_local_probe
        INSTALLED["deep_probe"] = bool(nemo_local_probe.apply(NOTES))
    except Exception as error:
        INSTALLED["deep_probe"] = False
        _note("the deep probe could not be started: %s: %s" % (type(error).__name__, error))


def _deep_probe_summary():
    module = sys.modules.get("nemo_local_probe")
    try:
        return _plain(module.summary()) if module is not None else None
    except Exception:
        return None


def _apply_art():
    """The sharper-art hook (nemo_local_art.py). Loaded only when NEMO_ART or NEMO_ART_DUMP is exactly '1'."""
    if os.environ.get("NEMO_ART") != "1" and os.environ.get("NEMO_ART_DUMP") != "1":
        return
    try:
        import nemo_local_art
        result = nemo_local_art.apply(NOTES)
        INSTALLED["art"] = bool(isinstance(result, dict) and result.get("installed"))
    except Exception as error:
        INSTALLED["art"] = False
        _note("the art hook could not be started: %s: %s" % (type(error).__name__, error))


def _art_summary():
    module = sys.modules.get("nemo_local_art")
    try:
        return _plain(module.summary()) if module is not None else None
    except Exception:
        return None


def _apply_shop():
    """The optional shop and fish-album shortcut (nemo_local_shop.py). Loaded only when NEMO_FIX_SHOP=1."""
    if os.environ.get("NEMO_FIX_SHOP") != "1":
        return
    try:
        import nemo_local_shop
        INSTALLED["shop_shortcut"] = bool(nemo_local_shop.apply(NOTES))
    except Exception as error:
        INSTALLED["shop_shortcut"] = False
        _note("the shop shortcut could not be started: %s: %s" % (type(error).__name__, error))


def _shop_summary():
    module = sys.modules.get("nemo_local_shop")
    try:
        return _plain(module.summary()) if module is not None else None
    except Exception:
        return None


def _apply_fast_calls():
    """The optional cheaper malloc/free path (nemo_local_fastcalls.py). Loaded only when NEMO_FIX_CALLS=1."""
    if os.environ.get("NEMO_FIX_CALLS") != "1":
        return
    try:
        import nemo_local_fastcalls
        INSTALLED["fast_calls"] = bool(nemo_local_fastcalls.apply(NOTES))
    except Exception as error:
        INSTALLED["fast_calls"] = False
        _note("fast calls could not be started: %s: %s" % (type(error).__name__, error))


def _fast_calls_summary():
    module = sys.modules.get("nemo_local_fastcalls")
    try:
        return _plain(module.summary()) if module is not None else None
    except Exception:
        return None


def _apply_native_alloc():
    """The optional C allocator (nemo_local_nativealloc.py). Loaded only when NEMO_FIX_NATIVE_ALLOC=1."""
    if os.environ.get("NEMO_FIX_NATIVE_ALLOC") != "1":
        return
    try:
        import nemo_local_nativealloc
        INSTALLED["native_alloc"] = bool(nemo_local_nativealloc.apply(NOTES))
    except Exception as error:
        INSTALLED["native_alloc"] = False
        _note("the native allocator could not be started: %s: %s" % (type(error).__name__, error))


def _apply_stat():
    """The optional fast answer for missing files (nemo_local_statfast.py). Loaded only when NEMO_FIX_STAT=1."""
    if os.environ.get("NEMO_FIX_STAT") != "1":
        return
    try:
        import nemo_local_statfast
        INSTALLED["stat_fast"] = bool(nemo_local_statfast.apply(NOTES))
    except Exception as error:
        INSTALLED["stat_fast"] = False
        _note("the stat fast path could not be started: %s: %s" % (type(error).__name__, error))


def _apply_callers():
    """The optional caller recorder (nemo_local_callers.py). Loaded only when NEMO_DEEP_CALLERS=1."""
    if os.environ.get("NEMO_DEEP_CALLERS") != "1":
        return
    try:
        import nemo_local_callers
        INSTALLED["callers"] = bool(nemo_local_callers.apply(NOTES))
    except Exception as error:
        INSTALLED["callers"] = False
        _note("the caller recorder could not be started: %s: %s" % (type(error).__name__, error))


def _apply_budget():
    """The optional loading-time budget (nemo_local_budget.py). Loaded only when NEMO_FIX_BUDGET=1."""
    if os.environ.get("NEMO_FIX_BUDGET") != "1":
        return
    try:
        import nemo_local_budget
        INSTALLED["loading_budget"] = bool(nemo_local_budget.apply(NOTES))
    except Exception as error:
        INSTALLED["loading_budget"] = False
        _note("the loading budget could not be started: %s: %s" % (type(error).__name__, error))


def _apply_guest():
    """The optional guest mutex routines (nemo_local_guestcalls.py). Loaded only when NEMO_FIX_GUEST=1 and
    NEMO_FIX_GUEST_SET=mutex: the module's own default would also take over memcpy/memmove/memset."""
    if os.environ.get("NEMO_FIX_GUEST") != "1":
        return
    if os.environ.get("NEMO_FIX_GUEST_SET") != "mutex":
        INSTALLED["guest_calls"] = False
        _note("guest calls stay off: only NEMO_FIX_GUEST_SET=mutex is allowed (it is %r)"
              % (os.environ.get("NEMO_FIX_GUEST_SET"),))
        return
    try:
        import nemo_local_guestcalls
        INSTALLED["guest_calls"] = bool(nemo_local_guestcalls.apply(NOTES))
    except Exception as error:
        INSTALLED["guest_calls"] = False
        _note("guest calls could not be started: %s: %s" % (type(error).__name__, error))


def _apply_uicache():
    """The optional layout-file cache (nemo_local_uicache.py). Loaded only when NEMO_FIX_UICACHE=1."""
    if os.environ.get("NEMO_FIX_UICACHE") != "1":
        return
    try:
        import nemo_local_uicache
        INSTALLED["ui_cache"] = bool(nemo_local_uicache.apply(NOTES))
    except Exception as error:
        INSTALLED["ui_cache"] = False
        _note("the layout-file cache could not be started: %s: %s" % (type(error).__name__, error))


def _apply_sound():
    """Settings panel (F8), volumes and music player (nemo_local_sound.py). Loaded only when NEMO_FIX_SOUND=1."""
    if os.environ.get("NEMO_FIX_SOUND") != "1":
        return
    try:
        import nemo_local_sound
        INSTALLED["sound"] = bool(nemo_local_sound.apply(NOTES))
    except Exception as error:
        INSTALLED["sound"] = False
        _note("the sound panel could not be started: %s: %s" % (type(error).__name__, error))


def _apply_mouse():
    """Left-drag moves the camera, a right click only taps (nemo_local_mouse.py). Loaded only when NEMO_FIX_MOUSE=1."""
    if os.environ.get("NEMO_FIX_MOUSE") != "1":
        return
    try:
        import nemo_local_mouse
        INSTALLED["mouse"] = bool(nemo_local_mouse.apply(NOTES))
    except Exception as error:
        INSTALLED["mouse"] = False
        _note("the mouse buttons change could not be started: %s: %s" % (type(error).__name__, error))


def _apply_earlyjit():
    """The game's fast engine from the first frame on (nemo_local_earlyjit.py). Loaded only when NEMO_FIX_EARLYJIT=1."""
    if os.environ.get("NEMO_FIX_EARLYJIT") != "1":
        return
    try:
        import nemo_local_earlyjit
        INSTALLED["early_jit"] = bool(nemo_local_earlyjit.apply(NOTES))
    except Exception as error:
        INSTALLED["early_jit"] = False
        _note("the early fast engine could not be started: %s: %s" % (type(error).__name__, error))


def _apply_zoom():
    """The mouse wheel zooms out to 0.75 x the game's limit (nemo_local_zoom.py). Loaded only when NEMO_FIX_ZOOM=1."""
    if os.environ.get("NEMO_FIX_ZOOM") != "1":
        return
    try:
        import nemo_local_zoom
        INSTALLED["zoom"] = bool(nemo_local_zoom.apply(NOTES))
    except Exception as error:
        INSTALLED["zoom"] = False
        _note("the further zoom-out could not be started: %s: %s" % (type(error).__name__, error))


def _apply_questarrow():
    """A quest arrow with no shop tab no longer stops the game (nemo_local_questarrow.py). Only if NEMO_FIX_QUESTARROW=1."""
    if os.environ.get("NEMO_FIX_QUESTARROW") != "1":
        return
    try:
        import nemo_local_questarrow
        INSTALLED["questarrow"] = bool(nemo_local_questarrow.apply(NOTES))
    except Exception as error:
        INSTALLED["questarrow"] = False
        _note("the quest arrow guard could not be started: %s: %s" % (type(error).__name__, error))


def _apply_replace():
    """The same shop item again after a confirmed placement (nemo_local_replace.py). Only if NEMO_FIX_REPLACE=1."""
    if os.environ.get("NEMO_FIX_REPLACE") != "1":
        return
    try:
        import nemo_local_replace
        INSTALLED["replace"] = bool(nemo_local_replace.apply(NOTES))
    except Exception as error:
        INSTALLED["replace"] = False
        _note("placing the same item again could not be started: %s: %s" % (type(error).__name__, error))


def _apply_gpuskin():
    """Skinned fish drawn on the graphics card (nemo_local_gpuskin.py). Loaded only when NEMO_FIX_GPUSKIN=1."""
    if os.environ.get("NEMO_FIX_GPUSKIN") != "1":
        return
    try:
        import nemo_local_gpuskin
        INSTALLED["gpu_skinning"] = bool(nemo_local_gpuskin.apply(NOTES))
    except Exception as error:
        INSTALLED["gpu_skinning"] = False
        _note("the graphics-card skinning could not be started: %s: %s" % (type(error).__name__, error))


def _apply_tiles():
    """Purged tile highlights deleted by the game (nemo_local_tiles.py). Loaded only when NEMO_FIX_TILES=1."""
    if os.environ.get("NEMO_FIX_TILES") != "1":
        return
    try:
        import nemo_local_tiles
        INSTALLED["tiles"] = bool(nemo_local_tiles.apply(NOTES))
    except Exception as error:
        INSTALLED["tiles"] = False
        _note("the tile-highlight clean-up could not be started: %s: %s" % (type(error).__name__, error))


def _apply_bubbles():
    """Bubbles rising from Bloat's Ring of Fire (nemo_local_bubbles.py). Loaded only when NEMO_FIX_BUBBLES=1."""
    if os.environ.get("NEMO_FIX_BUBBLES") != "1":
        return
    try:
        import nemo_local_bubbles
        INSTALLED["bubbles"] = bool(nemo_local_bubbles.apply(NOTES))
    except Exception as error:
        INSTALLED["bubbles"] = False
        _note("the volcano bubbles could not be started: %s: %s" % (type(error).__name__, error))


def _apply_smallfish():
    """The original zoom-out fade of the small fish, as an option (nemo_local_smallfish.py). Only if NEMO_FIX_SMALLFISH=1."""
    if os.environ.get("NEMO_FIX_SMALLFISH") != "1":
        return
    try:
        import nemo_local_smallfish
        INSTALLED["small_fish"] = bool(nemo_local_smallfish.apply(NOTES))
    except Exception as error:
        INSTALLED["small_fish"] = False
        _note("hiding the small fish could not be started: %s: %s" % (type(error).__name__, error))


def _apply_bundles():
    """The bundle list written in one step at each save (nemo_local_bundles.py). Only if NEMO_FIX_BUNDLES=1."""
    if os.environ.get("NEMO_FIX_BUNDLES") != "1":
        return
    try:
        import nemo_local_bundles
        INSTALLED["bundles"] = bool(nemo_local_bundles.apply(NOTES))
    except Exception as error:
        INSTALLED["bundles"] = False
        _note("the faster bundle-list save could not be started: %s: %s" % (type(error).__name__, error))


def _apply_atomics():
    """The lean atomic step (nemo_local_atomics.py). Loaded only when NEMO_FIX_ATOMICS=1."""
    if os.environ.get("NEMO_FIX_ATOMICS") != "1":
        return
    try:
        import nemo_local_atomics
        INSTALLED["atomics"] = bool(nemo_local_atomics.apply(NOTES))
    except Exception as error:
        INSTALLED["atomics"] = False
        _note("the lean atomic step could not be started: %s: %s" % (type(error).__name__, error))


def _apply_exists():
    """The checked fast file-exists answer (nemo_local_exists.py). Loaded only when NEMO_FIX_EXISTS=1."""
    if os.environ.get("NEMO_FIX_EXISTS") != "1":
        return
    try:
        import nemo_local_exists
        INSTALLED["file_exists"] = bool(nemo_local_exists.apply(NOTES))
    except Exception as error:
        INSTALLED["file_exists"] = False
        _note("the fast file-exists answer could not be started: %s: %s" % (type(error).__name__, error))


def _apply_saves():
    """Save, load, reef slots and restart (nemo_local_saves.py). Only if NEMO_FIX_SAVES=1."""
    if os.environ.get("NEMO_FIX_SAVES") != "1":
        return
    try:
        import nemo_local_saves
        INSTALLED["saves"] = bool(nemo_local_saves.apply(NOTES))
    except Exception as error:
        INSTALLED["saves"] = False
        _note("save, load and restart could not be started: %s: %s" % (type(error).__name__, error))


def _apply_backup():
    """The automatic save backup (nemo_local_backup.py). Only if NEMO_FIX_BACKUP=1."""
    if os.environ.get("NEMO_FIX_BACKUP") != "1":
        return
    try:
        import nemo_local_backup
        INSTALLED["backup"] = bool(nemo_local_backup.apply(NOTES))
    except Exception as error:
        INSTALLED["backup"] = False
        _note("the automatic save backup could not run: %s: %s" % (type(error).__name__, error))


def _apply_qol(switch, module_name, label):
    """One of the PC comforts of 2026-12-10 (window, screenshot key, Escape). Only if its switch is exactly '1'."""
    if os.environ.get(switch) != "1":
        return
    try:
        module = __import__(module_name)
        INSTALLED[label] = bool(module.apply(NOTES))
    except Exception as error:
        INSTALLED[label] = False
        _note("%s could not be started: %s: %s" % (label, type(error).__name__, error))


def _apply_pcsample():
    """Where the game's own code spends its time (nemo_local_pcsample.py). Only if NEMO_DEEP_PCSAMPLE=1."""
    if os.environ.get("NEMO_DEEP_PCSAMPLE") != "1":
        return
    try:
        import nemo_local_pcsample
        INSTALLED["pcsample"] = bool(nemo_local_pcsample.apply(NOTES))
    except Exception as error:
        INSTALLED["pcsample"] = False
        _note("the guest-code time sampler could not be started: %s: %s" % (type(error).__name__, error))


def _apply_presence():
    """The Discord "Playing" status (nemo_local_presence.py). Loaded only when NEMO_FIX_PRESENCE=1. It wraps nothing:
    one background thread; its state is the report key "presence" (no entry in INSTALLED, it has no hook)."""
    if os.environ.get("NEMO_FIX_PRESENCE") != "1":
        return
    try:
        import nemo_local_presence
        nemo_local_presence.apply(NOTES)
    except Exception as error:
        _note("the Discord status could not be started: %s: %s" % (type(error).__name__, error))


def _apply_cardframe():
    """The Nursery card-frame fix (nemo_local_cardframe.py). Loaded only when NEMO_FIX_CARDFRAME=1."""
    if os.environ.get("NEMO_FIX_CARDFRAME") != "1":
        return
    try:
        import nemo_local_cardframe
        INSTALLED["card_frames"] = bool(nemo_local_cardframe.apply(NOTES))
    except Exception as error:
        INSTALLED["card_frames"] = False
        _note("the card-frame fix could not be started: %s: %s" % (type(error).__name__, error))


def _module_summary(name):
    module = sys.modules.get(name)
    try:
        return _plain(module.summary()) if module is not None else None
    except Exception:
        return None


def apply():
    """Install the measuring hooks. Never raises. Returns a dict of hook name -> installed, or None when off."""
    if os.environ.get("NEMO_MEASURE") == "0":
        return None
    if RUN.applied:
        return RUN.result
    RUN.applied = True
    _apply_saves()        # before the backup: waits for a restarting game to end and repairs a cut-off load
    _apply_backup()       # first of all: the save is copied before the server (started after this) opens it
    try:
        _open_log()
    except Exception as error:
        _note("opening the hitch log failed: %s: %s" % (type(error).__name__, error))
    # The fixes go on first, so that the timers below wrap whatever is actually going to run.
    try:
        _apply_switches()
    except Exception as error:
        _note("switches: %s: %s" % (type(error).__name__, error))
    _apply_qol("NEMO_FIX_FREESHOP", "nemo_local_freeshop", "free_shop")   # after the switches: wraps Disney's jni_call
    _apply_sound()        # before the mouse fix: its glfw setter wrappers must be the inner ones
    _apply_mouse()        # before anything that cares about input; it only wraps two glfw setters (see nemo_local_mouse.py)
    _apply_zoom()         # only replaces camera_zoom.zoom (the wheel); nothing else in the package touches it
    _apply_qol("NEMO_FIX_WINDOW", "nemo_local_window", "window")              # DesktopGL.__init__/close, glfw.poll_events
    _apply_qol("NEMO_FIX_SCREENSHOT", "nemo_local_screenshot", "screenshot")  # before the timers and the F9 marker:
    _apply_qol("NEMO_FIX_ESC", "nemo_local_esc", "esc")                       # they wrap these key/swap/poll hooks outside
    _apply_art()          # after the switches, before the timers (see nemo_local_art.py)
    _apply_earlyjit()     # before the budget: both wrap call_address, and this order leaves the game's own on the class
    _apply_budget()       # before the game starts loading; on only until the first drawFrame (see nemo_local_budget.py)
    _apply_qol("NEMO_FIX_OWNEDHOUSE", "nemo_local_ownedhouse", "owned_house")   # innermost frame wrapper (12-12)
    _apply_cardframe()    # inside all but the owned-house wrapper: adds no frame above any other runtime search
    _apply_smallfish()    # innermost frame wrapper: adds no frame above any other runtime search
    _apply_atomics()      # inner frame wrappers (after the engine switches): F's runtime search keeps its depth
    _apply_exists()
    _apply_fast_calls()   # outside the pacer, inside the frame timer (see nemo_local_fastcalls.py)
    _apply_native_alloc()  # right after F: it takes F out at its takeover (see nemo_local_nativealloc.py)
    _apply_stat()         # before the timers, so the file_stat timer sees every call (see nemo_local_statfast.py)
    _apply_questarrow()   # inside the frame timer, so the wrappers outside it stay as tested (see nemo_local_questarrow.py)
    _apply_replace()      # next to the quest arrow guard: inside the frame timer, its runtime search as tested
    _apply_tiles()        # next to the quest arrow guard: inside the frame timer, the wrappers outside it as tested
    _apply_bundles()      # next to the tiles: inside the frame timer, as its builder tested
    _apply_gpuskin()      # before the timers: python_draw must wrap its draw, and it refuses a draw already wrapped
    for label, module_name, holder_name, attribute, kind in TARGETS:
        INSTALLED[label] = _wrap(label, module_name, holder_name, attribute, kind)
    INSTALLED["key_marker"] = _wrap("key_marker", "desktop_gl", "DesktopGL", "key", "key")
    try:
        if _gc_callback not in gc.callbacks:
            gc.callbacks.append(_gc_callback)
        INSTALLED["gc"] = True
    except Exception as error:
        INSTALLED["gc"] = False
        _note("gc: garbage-collection pauses could not be measured: %s: %s" % (type(error).__name__, error))
    INSTALLED["frame"] = _wrap("frame", "frame_pacing", None, "wait_for_frame", "frame")
    _apply_uicache()      # inside the probe, recorder and shop: their distance to the run loop stays as tested
    _apply_bubbles()      # right outside the layout cache, inside the shop and the sampler (as reviewed)
    _apply_deep_probe()   # wraps the same function once more, outside the hook above
    _apply_callers()      # after the deep probe: writes into its file; its exit line comes before the probe's
    _apply_guest()        # outside the deep probe, so its calls are booked in the right frame; inside the shop
    _apply_shop()   # wraps frame_pacing.wait_for_frame once more; installs its code hooks at a frame boundary
    _apply_pcsample()     # last: its runtime search was reviewed with its frame wrapper outermost
    _apply_presence()     # wraps nothing (one background thread), so every wrapper above stays as reviewed
    INSTALLED["report"] = _install_report()   # tried again from the frame hook when run_client is not loaded yet
    try:
        _event("START", "%s; python %s; switches=%s; hooks off: %s" % (
            VERSION, sys.version.split()[0], RUN.switches,
            ", ".join(name for name, ok in INSTALLED.items() if not ok) or "none"))
    except Exception as error:
        _note_once("start line", error)
    RUN.result = INSTALLED
    return INSTALLED
