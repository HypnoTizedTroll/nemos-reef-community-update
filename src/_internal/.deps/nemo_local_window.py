"""Remember the window - part of KL's local package for Nemo's Reef Revival (2026-12-10).

OPT-IN: it runs only when the environment has NEMO_FIX_WINDOW exactly '1'. Otherwise apply() returns False and the
window opens as today (960 x 540 where Windows puts it, not fullscreen).

What the player gets: the game opens where it was closed, fullscreen if it was closed fullscreen. If that place is
no longer on any screen (a monitor was unplugged or changed), the window opens where Windows puts it.

How: the Revival makes the window in DesktopGL.__init__ (fixed size; run_client makes it not resizable, so the size
only changes with fullscreen) and switches fullscreen with DesktopGL.toggle_fullscreen (F11, Alt+Enter, Esc).
  - a DesktopGL.__init__ wrapper moves a VISIBLE window to the saved place, only when its title bar lands inside a
    monitor's work area (glfw monitors), checked with the window's own size; it never sets a size (the player could
    not undo it in a window that cannot be resized);
  - fullscreen is restored at the first glfw.poll_events after that (inside the game's own poll, where F11 itself
    works), unless the window is already fullscreen (play.py --fullscreen);
  - a DesktopGL.close wrapper saves the windowed place and the fullscreen state (no size) before the window is
    destroyed, into <game data>/nemo_window.json (desktop_paths.desktop_directory(), next to nemo_sound.json), written
    to a temporary file and renamed. A minimised window keeps the place saved before. A missing or broken file means
    defaults.
Hidden windows (the game's own --hidden checks, the test rigs) are left alone and nothing is saved.
Counters for the session report: summary(). Runs on Python 3.12 to 3.14; standard library only (json, os, sys).
"""
import json
import os
import sys

VERSION = "KL local package 2026-12-11 / remember the window 2"
SWITCH = "NEMO_FIX_WINDOW"
FILE_NAME = "nemo_window.json"
TITLE_BAR = 30            # pixels above the client area that must also be on a screen (the title bar)
MIN_VISIBLE = 100         # pixels of the window's width that must be on a screen
LIMIT = 100000            # any saved number beyond this is nonsense (Windows reports -32000 for minimised windows)
MAX_NOTES = 20


class _State:
    def __init__(self):
        self.notes = None
        self.noted = 0
        self.applied = False
        self.state = "off"             # off / switched off / on / refused / failed
        self.reason = None
        self.glfw = None
        self.graphics = None
        self.visible = None
        self.saved = None              # what the file held at the start (or None)
        self.file_problem = None
        self.pending_fullscreen = False
        self.restored = []             # what was restored: "position", "fullscreen"
        self.kept_default = None       # why the saved place was not used
        self.written = None            # what was written at close
        self.errors = 0


S = _State()


def _note(text):
    try:
        if S.notes is not None and S.noted < MAX_NOTES and len(S.notes) < 400:
            S.notes.append("window: " + str(text))
            S.noted += 1
    except Exception:
        pass


# ---------------------------------------------------------------- the file

def settings_path(home=None):
    if home is None:
        import desktop_paths
        home = desktop_paths.desktop_directory()
    return os.path.join(os.fspath(home), FILE_NAME)


def _number(value):
    return isinstance(value, int) and not isinstance(value, bool) and -LIMIT < value < LIMIT


def read_settings(path):
    """(settings dict, None) or (None, why). Only well-formed values are kept."""
    try:
        with open(path, "r", encoding="utf-8") as source:
            data = json.load(source)
    except FileNotFoundError:
        return None, "no file yet"
    except Exception as error:
        return None, "unreadable (%s)" % type(error).__name__
    if not isinstance(data, dict):
        return None, "not a settings object"
    found = {}
    if all(_number(data.get(key)) for key in ("x", "y")):
        found["x"], found["y"] = data["x"], data["y"]
    if isinstance(data.get("fullscreen"), bool):
        found["fullscreen"] = data["fullscreen"]
    if not found:
        return None, "no usable values"
    return found, None


def write_settings(path, values):
    temporary = path + ".tmp"
    with open(temporary, "w", encoding="utf-8") as output:
        json.dump(dict(values, version=1, written_by=VERSION), output, indent=1)
    os.replace(temporary, path)


# ---------------------------------------------------------------- the screen check

def place_on_screen(x, y, width, height, areas):
    """True when the title bar of a window at (x, y) of this size is on one of the monitors' work areas
    (each (left, top, width, height)): MIN_VISIBLE pixels of its width and its title bar's height."""
    for left, top, area_w, area_h in areas:
        overlap = min(x + width, left + area_w) - max(x, left)
        if overlap < min(MIN_VISIBLE, width):
            continue
        if top <= y - TITLE_BAR and y + TITLE_BAR <= top + area_h:
            return True
    return False


def work_areas(glfw):
    areas = []
    for monitor in glfw.get_monitors() or ():
        try:
            areas.append(tuple(int(value) for value in glfw.get_monitor_workarea(monitor)))
        except Exception:
            x, y = glfw.get_monitor_pos(monitor)
            mode = glfw.get_video_mode(monitor)
            areas.append((int(x), int(y), int(mode.size.width), int(mode.size.height)))
    return areas


# ---------------------------------------------------------------- the hooks

def _restore_place(graphics):
    glfw = S.glfw
    saved = S.saved or {}
    if "x" not in saved:
        S.kept_default = S.file_problem or "no place saved"
        return
    width, height = glfw.get_window_size(graphics.window)       # the Revival's fixed size: never changed here
    if not place_on_screen(saved["x"], saved["y"], width, height, work_areas(glfw)):
        S.kept_default = "the saved place is not on any screen now"
        _note("the saved place is not on any screen now; the window opens where Windows puts it")
        return
    glfw.set_window_pos(graphics.window, saved["x"], saved["y"])
    S.restored.append("position")


def _make_init(original):
    def __init__(self, *args, **kwargs):
        original(self, *args, **kwargs)
        try:
            visible = kwargs.get("visible", args[2] if len(args) > 2 else False)
            if S.graphics is None and visible and S.state == "on":
                S.graphics, S.visible = self, True
                path = settings_path()
                S.saved, S.file_problem = read_settings(path)
                _restore_place(self)
                S.pending_fullscreen = bool((S.saved or {}).get("fullscreen"))
            elif not visible and S.visible is None:
                S.visible = False
        except Exception as error:
            S.errors += 1
            _note("restoring the window failed (it opens as today): %s: %s" % (type(error).__name__, error))
    __init__.__wrapped__ = original
    __init__._nemo_window = True
    return __init__


def _make_poll(original):
    def poll_events(*args, **kwargs):
        result = original(*args, **kwargs)
        if S.pending_fullscreen:
            S.pending_fullscreen = False
            try:
                graphics = S.graphics
                if graphics is not None and graphics.window and not graphics.fullscreen:
                    graphics.toggle_fullscreen()
                    S.restored.append("fullscreen")
            except Exception as error:
                S.errors += 1
                _note("fullscreen could not be restored: %s: %s" % (type(error).__name__, error))
        return result
    poll_events.__wrapped__ = original
    poll_events._nemo_window = True
    return poll_events


def current_place(graphics, glfw):
    """{'x','y','fullscreen'} to save ({'fullscreen'} only when the window gives no usable place)."""
    fullscreen = bool(graphics.fullscreen)
    if fullscreen:
        position, size, _ = graphics._windowed
    else:
        try:
            if glfw.get_window_attrib(graphics.window, glfw.ICONIFIED):
                return {"fullscreen": False}
        except Exception:
            pass
        position, size = glfw.get_window_pos(graphics.window), glfw.get_window_size(graphics.window)
    x, y = int(position[0]), int(position[1])
    width, height = int(size[0]), int(size[1])
    if not all(_number(value) for value in (x, y, width, height)) or width <= 0 or height <= 0 or x <= -30000:
        return {"fullscreen": fullscreen}
    return {"x": x, "y": y, "fullscreen": fullscreen}


def _make_close(original):
    def close(self, *args, **kwargs):
        try:
            if self is S.graphics and S.state == "on" and getattr(self, "window", None):
                place = current_place(self, S.glfw)
                values = dict(S.saved or {})
                values.update(place)
                write_settings(settings_path(), values)
                S.written = place
        except Exception as error:
            S.errors += 1
            _note("the window's place could not be saved: %s: %s" % (type(error).__name__, error))
        return original(self, *args, **kwargs)
    close.__wrapped__ = original
    close._nemo_window = True
    return close


# ---------------------------------------------------------------- apply / summary

def apply(notes=None):
    """Wrap DesktopGL.__init__ / close and glfw.poll_events if NEMO_FIX_WINDOW is exactly '1'. True when on."""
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
        desktop_gl = sys.modules.get("desktop_gl")
        if desktop_gl is None:
            import desktop_gl
        glfw = desktop_gl.glfw
        S.glfw = glfw
        done = []
        try:
            for owner, attribute, maker in ((desktop_gl.DesktopGL, "__init__", _make_init),
                                            (desktop_gl.DesktopGL, "close", _make_close),
                                            (glfw, "poll_events", _make_poll)):
                current = vars(owner).get(attribute)
                if current is None or not callable(current) or getattr(current, "_nemo_window", None):
                    raise LookupError("%s cannot be wrapped" % attribute)
                setattr(owner, attribute, maker(current))
                done.append((owner, attribute, current))
        except Exception:
            for owner, attribute, current in done:
                setattr(owner, attribute, current)
            raise
        S.state = "on"
        _note("on: the window opens where it was closed (%s)" % VERSION)
        return True
    except Exception as error:
        S.state, S.reason = "refused", "%s: %s" % (type(error).__name__, error)
        _note("stays off: " + S.reason)
        return False


def summary():
    """The window entry of the session report (no paths)."""
    return {"version": VERSION, "state": S.state, "why": S.reason,
            "window": None if S.visible is None else ("shown" if S.visible else "hidden: left alone"),
            "file": S.file_problem or ("read" if S.saved else None), "restored": list(S.restored),
            "kept_default_because": S.kept_default, "saved_at_close": S.written, "errors": S.errors}
