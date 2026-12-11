"""Screenshot key - part of KL's local package for Nemo's Reef Revival (2026-12-10).

OPT-IN: it runs only when the environment has NEMO_FIX_SCREENSHOT exactly '1'. Otherwise apply() returns False and
changes nothing.

What the player gets: F12 saves a picture of the reef WITHOUT the game's buttons and counters; Shift+F12 saves it WITH
them. Pictures go to the Windows Pictures folder, subfolder "Nemo's Reef" (one PNG each, named by date and time); the
window title says "picture saved" for 3 seconds. The buttons disappear for exactly one frame and come back (sliding in,
as after the eye button). Outside the reef (loading, Nursery), in move or build mode, or while a dialog is open, F12
saves the picture as it is (the title then says "with buttons").

How: the key wrapper (DesktopGL.key, inside glfw.poll_events) only notes the request. Between two frames
(DesktopInput.flush_text, the guest idle) a picture without buttons calls the game's own GameScreen::setHudVisible(false)
- the eye button's own call - when the reef is the current screen in no move or build mode (IsoMap+0xc4 == 0: those
modes hide parts of the HUD that setHudVisible(true) would show again), no dialog is open and the HUD is shown. That
frame is drawn by the game as always; the glfw.swap_buffers wrapper reads it from the back buffer (glReadPixels of
the game's picture area, no letterbox bars) before it is shown. At the next frame boundary setHudVisible(true) brings
the HUD back (only if it is still hidden and still the same screen; while the game is busy or in a mode it waits for
a later boundary). The PNG is encoded and written by a worker thread (temporary name, then renamed), so the game
waits only for the read-back of one frame. The addresses and code bytes of
the game functions are checked first (nemo_local_gameui.check); on a difference F12 still saves, always with buttons.
Needs the HUD timeout of the server part (NEMO_SRV_HUD); if the HUD came back during the frame, the report says so.
Counters for the session report: summary(). Runs on Python 3.12 to 3.14; standard library only.
"""
import os
import sys
import time

VERSION = "KL local package 2026-12-11 / screenshot key 2"
SWITCH = "NEMO_FIX_SCREENSHOT"
KEY_F12 = 301             # GLFW_KEY_F12
PRESS = 1                 # GLFW_PRESS
MOD_SHIFT = 0x1           # GLFW_MOD_SHIFT
MOD_OTHERS = 0x2 | 0x4 | 0x8   # Ctrl, Alt, Super: F12 with these is left alone
EXPIRE_SECONDS = 2.0
MAX_ARMED_FRAMES = 3      # frames to wait for a readable default framebuffer before giving up
TITLE = "Nemo's Reef"
TITLE_SECONDS = 3.0
FOLDER_NAME = "Nemo's Reef"
MAX_NOTES = 20


class _State:
    def __init__(self):
        self.notes = None
        self.noted = 0
        self.applied = False
        self.state = "off"           # off / switched off / waiting (until the code check) / on / refused / failed
        self.reason = None
        self.key_f12, self.press, self.mod_shift = KEY_F12, PRESS, MOD_SHIFT
        self.request = None          # (monotonic, "clean" | "buttons", DesktopGL)
        self.armed = None            # dict: what the next swap must capture
        self.restore = None          # (game screen pointer) the HUD hidden by this file, to show at the next boundary
        self.game = None             # nemo_local_gameui.Game when the code check passed
        self.code_problem = None
        self.runtime = None
        self.graphics = None
        self.worker = None
        self.finished = []           # by the worker: ("saved", path, kept_buttons) / ("failed", text, kept_buttons)
        self.title_until = None
        self.folder = None
        self.saved = 0
        self.saved_clean = 0
        self.saved_buttons = 0
        self.hud_kept = {}           # why a clean picture kept the buttons
        self.hud_came_back = 0
        self.failed = 0
        self.dropped = {}
        self.read_ms_worst = 0.0
        self.write_ms_worst = 0.0
        self.errors = 0
        self.last = None


S = _State()


def _note(text):
    try:
        if S.notes is not None and S.noted < MAX_NOTES and len(S.notes) < 400:
            S.notes.append("screenshot: " + str(text))
            S.noted += 1
    except Exception:
        pass


def _count(table, why):
    table[why] = table.get(why, 0) + 1


# ---------------------------------------------------------------- where pictures go

def pictures_folder():
    """The user's Pictures folder (Windows known folder, so a moved or OneDrive Pictures folder is found)."""
    override = os.environ.get("NEMO_SCREENSHOT_DIR")
    if override:
        return override
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes

            class GUID(ctypes.Structure):
                _fields_ = [("a", wintypes.DWORD), ("b", wintypes.WORD), ("c", wintypes.WORD), ("d", ctypes.c_ubyte * 8)]
            folder_id = GUID(0x33E28130, 0x4E1E, 0x4676, (ctypes.c_ubyte * 8)(0x83, 0x5A, 0x98, 0x39, 0x5C, 0x3B, 0xC3, 0xBB))
            path = ctypes.c_wchar_p()
            shell = ctypes.windll.shell32
            if shell.SHGetKnownFolderPath(ctypes.byref(folder_id), 0, None, ctypes.byref(path)) == 0:
                try:
                    if path.value:
                        return os.path.join(path.value, FOLDER_NAME)
                finally:
                    ctypes.windll.ole32.CoTaskMemFree(path)
        except Exception:
            pass
    return os.path.join(os.path.expanduser("~"), "Pictures", FOLDER_NAME)


def picture_name(folder, moment=None, exists=os.path.exists):
    stamp = time.strftime("%Y-%m-%d %H-%M-%S", time.localtime(moment))
    name = os.path.join(folder, "Nemo's Reef %s.png" % stamp)
    number = 2
    while exists(name):
        name = os.path.join(folder, "Nemo's Reef %s (%d).png" % (stamp, number))
        number += 1
    return name


def encode_png(rgba, width, height):
    """PNG (8-bit RGB, no alpha: the game's alpha channel is not a picture's transparency) of bottom-up RGBA rows."""
    import struct
    import zlib
    pixels = width * height
    if len(rgba) < pixels * 4:
        raise ValueError("too few pixels")
    rgb = bytearray(pixels * 3)
    rgb[0::3] = rgba[0:pixels * 4:4]
    rgb[1::3] = rgba[1:pixels * 4:4]
    rgb[2::3] = rgba[2:pixels * 4:4]
    stride = width * 3
    raw = b"".join(b"\0" + rgb[y * stride:(y + 1) * stride] for y in range(height - 1, -1, -1))

    def chunk(kind, value):
        return struct.pack(">I", len(value)) + kind + value + struct.pack(">I", zlib.crc32(kind + value) & 0xffffffff)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))


def write_picture(rgba, width, height, folder, moment):
    """Encode and write one picture; returns its path. Runs in the worker thread."""
    started = time.perf_counter()
    data = encode_png(rgba, width, height)
    os.makedirs(folder, exist_ok=True)
    path = picture_name(folder, moment)
    temporary = path + ".part"
    with open(temporary, "wb") as output:
        output.write(data)
    os.replace(temporary, path)
    S.write_ms_worst = max(S.write_ms_worst, (time.perf_counter() - started) * 1000.0)
    return path


def _work(rgba, width, height, moment, kept_buttons=False):
    try:
        if S.folder is None:
            S.folder = pictures_folder()
        path = write_picture(rgba, width, height, S.folder, moment)
        S.finished.append(("saved", path, kept_buttons))
    except Exception as error:
        S.finished.append(("failed", "%s: %s" % (type(error).__name__, error), kept_buttons))


# ---------------------------------------------------------------- reading the frame

def read_frame(graphics):
    """(rgba bytes, width, height) of the game's picture area in the back buffer, or (None, why)."""
    import ctypes as C
    glfw = sys.modules["desktop_gl"].glfw
    from display_layout import content_rect
    I, U, P = C.c_int, C.c_uint, C.c_void_p
    fn = graphics.function
    get = fn("glGetIntegerv", None, U, P)
    value = (I * 4)()
    try:
        get(0x88ED, value)                 # GL_PIXEL_PACK_BUFFER_BINDING: a bound pack buffer would take the pixels
        if value[0]:
            return None, "a pixel pack buffer is bound"
    except Exception:
        pass
    framebuffer_w, framebuffer_h = glfw.get_framebuffer_size(graphics.window)
    x, y, w, h = content_rect(framebuffer_w, framebuffer_h, graphics.width, graphics.height)
    if w <= 0 or h <= 0:
        return None, "the window has no picture area (minimised?)"
    get(0x0D05, value)                     # GL_PACK_ALIGNMENT, restored below
    alignment = value[0]
    store = fn("glPixelStorei", None, U, I)
    pixels = (C.c_ubyte * (w * h * 4))()
    store(0x0D05, 4)
    try:
        fn("glReadPixels", None, I, I, I, I, U, U, P)(x, y, w, h, 0x1908, 0x1401, pixels)
    finally:
        store(0x0D05, alignment if alignment in (1, 2, 4, 8) else 4)
    return (bytes(pixels), w, h), None


def _from_refresh():
    """True when swap_buffers is called by DesktopGL.refresh_display (a resize, not a game frame)."""
    frame = sys._getframe(2)
    for _ in range(8):
        if frame is None:
            return False
        if frame.f_code.co_name == "refresh_display":
            return True
        frame = frame.f_back
    return False


def _make_swap(original):
    def swap_buffers(*args, **kwargs):
        armed = S.armed
        if armed is not None:
            try:
                if not _from_refresh():
                    _capture(armed)
            except Exception as error:
                S.armed = None
                S.errors += 1
                S.failed += 1
                S.last = "failed: %s: %s" % (type(error).__name__, error)
                _note("a picture could not be taken: %s: %s" % (type(error).__name__, error))
        return original(*args, **kwargs)
    swap_buffers.__wrapped__ = original
    swap_buffers._nemo_screenshot = True
    return swap_buffers


def _capture(armed):
    graphics = armed["graphics"]
    if getattr(graphics, "_framebuffer", 0):
        armed["frames_left"] -= 1
        if armed["frames_left"] <= 0:
            S.armed = None
            _count(S.dropped, "the game kept another framebuffer bound")
        return
    started = time.perf_counter()
    found, why = read_frame(graphics)
    S.read_ms_worst = max(S.read_ms_worst, (time.perf_counter() - started) * 1000.0)
    S.armed = None
    if found is None:
        _count(S.dropped, why)
        S.last = "not taken: " + why
        return
    rgba, width, height = found
    clean = armed["hud_hidden_on"] is not None
    if clean:
        try:
            if S.game.hud_shown(armed["hud_hidden_on"]):
                clean = False
                S.hud_came_back += 1
        except Exception:
            pass
    if armed["mode"] == "clean" and clean:
        S.saved_clean += 1
    else:
        S.saved_buttons += 1
    kept_buttons = armed["mode"] == "clean" and not clean
    import threading
    S.worker = threading.Thread(target=_work, args=(rgba, width, height, time.time(), kept_buttons),
                                name="nemo-screenshot")
    S.worker.start()


# ---------------------------------------------------------------- the key and the frame boundary

def _make_key(original):
    def key(*args, **kwargs):
        try:   # args: self, window, key, scancode, action, modifiers
            if (S.state in ("waiting", "on") and len(args) >= 6 and not kwargs and args[2] == S.key_f12
                    and args[4] == S.press and not (args[5] & MOD_OTHERS)):
                if S.request is None and S.armed is None:
                    S.request = (time.monotonic(), "buttons" if args[5] & S.mod_shift else "clean", args[0])
                else:
                    _count(S.dropped, "a picture was still being taken")
        except Exception as error:
            S.errors += 1
            _note("key: %s: %s" % (type(error).__name__, error))
        return original(*args, **kwargs)
    key.__wrapped__ = original
    key._nemo_screenshot = True
    return key


def _set_title(graphics, text):
    try:
        sys.modules["desktop_gl"].glfw.set_window_title(graphics.window, text)
    except Exception:
        pass


def _hide_hud():
    """The game screen whose HUD this call hid, or (None, why the buttons stay)."""
    game = S.game
    if game is None:
        return None, S.code_problem or "the game's code was not checked"
    if game.text_field_open() or game.message_box_open():
        return None, "a text field or message box is open"
    if not game.idle():
        return None, "the game is busy"
    if game.dialog_manager_with_dialog():
        return None, "a dialog is open"
    kind, screen = game.current_screen()
    if kind != "reef":
        return None, "not on the reef"
    if game.map_mode() != 0:
        return None, "move or build mode"
    if not game.hud_shown(screen):
        return None, "the buttons were already hidden"
    game.call(game.fn["set_hud_visible"], screen, 0)
    if game.hud_shown(screen):
        return None, "the game kept its buttons (no bottom menu yet)"
    return screen, None


def _show_hud(screen):
    """Show the HUD this file hid. True when nothing is left to do; False: not now (busy, a mode), try again later."""
    game = S.game
    kind, current = game.current_screen()
    if kind != "reef" or current != screen or game.hud_shown(screen):
        return True          # another screen now, or shown already (the eye button, the server's HUD timeout)
    if not game.idle() or game.map_mode() != 0:
        return False
    game.call(game.fn["set_hud_visible"], screen, 1)
    return True


def _boundary(desktop_input):
    """Between two frames: bring the HUD back, start a requested picture, show and clear the title message."""
    if S.state == "waiting":
        import nemo_local_gameui
        S.runtime = getattr(desktop_input, "runtime", None)
        game, why = nemo_local_gameui.check(S.runtime)
        S.game, S.code_problem = game, why
        S.state = "on"
        if game is None:
            _note("pictures are always taken with the buttons: " + why)
    if S.restore is not None and _show_hud(S.restore):
        S.restore = None
    while S.finished:
        what, detail, kept_buttons = S.finished.pop(0)
        graphics = S.graphics
        if what == "saved":
            S.saved += 1
            S.last = "saved " + os.path.basename(detail)
            _set_title(graphics, "%s - picture saved%s in Pictures\\%s"
                       % (TITLE, " with buttons" if kept_buttons else "", FOLDER_NAME))
        else:
            S.failed += 1
            S.last = "failed: " + detail
            _note("a picture could not be saved: " + detail)
            _set_title(graphics, "%s - the picture could not be saved" % TITLE)
        S.title_until = time.monotonic() + TITLE_SECONDS
    if S.title_until is not None and time.monotonic() >= S.title_until:
        S.title_until = None
        _set_title(S.graphics, TITLE)
    request = S.request
    if request is None:
        return
    S.request = None
    started, mode, graphics = request
    if time.monotonic() - started > EXPIRE_SECONDS:
        _count(S.dropped, "no frame came in time")
        return
    if S.worker is not None and S.worker.is_alive():
        _count(S.dropped, "the previous picture was still being written")
        return
    S.graphics = graphics
    hidden = None
    if mode == "clean":
        hidden, why = _hide_hud()
        if hidden is None:
            _count(S.hud_kept, why)
        else:
            S.restore = hidden          # shown again at the next boundary, whatever happens to the capture
    S.armed = {"mode": mode, "graphics": graphics, "hud_hidden_on": hidden, "frames_left": MAX_ARMED_FRAMES}


def _make_flush(original):
    def flush_text(self, *args, **kwargs):
        result = original(self, *args, **kwargs)
        if S.state in ("waiting", "on"):
            try:
                _boundary(self)
            except Exception as error:
                S.errors += 1
                S.armed = None
                S.state, S.reason = "failed", "%s: %s" % (type(error).__name__, error)
                _note("switched itself off after an error: " + S.reason)
                if S.restore is not None and S.game is not None:
                    try:
                        screen, S.restore = S.restore, None
                        _show_hud(screen)
                    except Exception:
                        pass
        return result
    flush_text.__wrapped__ = original
    flush_text._nemo_screenshot = True
    return flush_text


# ---------------------------------------------------------------- apply / summary

def _wrap(owner, attribute, maker, label):
    current = vars(owner).get(attribute)
    if current is None or not callable(current):
        raise LookupError("%s is missing" % label)
    if getattr(current, "_nemo_screenshot", None):
        raise LookupError("%s is already wrapped by this file" % label)
    setattr(owner, attribute, maker(current))
    return current


def apply(notes=None):
    """Wrap DesktopGL.key, DesktopInput.flush_text and glfw.swap_buffers if NEMO_FIX_SCREENSHOT is exactly '1'.
    True when on. Never raises."""
    try:
        if notes is not None:
            S.notes = notes
        if os.environ.get(SWITCH) != "1":
            if not S.applied:
                S.state = "switched off"
            return False
        if S.applied:
            return S.state in ("waiting", "on")
        S.applied = True
        desktop_gl = sys.modules.get("desktop_gl")
        if desktop_gl is None:
            import desktop_gl
        desktop_input = sys.modules.get("desktop_input")
        if desktop_input is None:
            import desktop_input
        glfw = desktop_gl.glfw
        S.key_f12 = int(getattr(glfw, "KEY_F12", KEY_F12))
        S.press = int(getattr(glfw, "PRESS", PRESS))
        S.mod_shift = int(getattr(glfw, "MOD_SHIFT", MOD_SHIFT))
        done = []
        try:
            for owner, attribute, maker, label in ((desktop_gl.DesktopGL, "key", _make_key, "DesktopGL.key"),
                                                   (desktop_input.DesktopInput, "flush_text", _make_flush,
                                                    "DesktopInput.flush_text"),
                                                   (glfw, "swap_buffers", _make_swap, "glfw.swap_buffers")):
                done.append((owner, attribute, _wrap(owner, attribute, maker, label)))
        except Exception:
            for owner, attribute, original in done:       # on together or not at all
                setattr(owner, attribute, original)
            raise
        S.state = "waiting"
        _note("waiting: F12 = picture without buttons, Shift+F12 = with buttons (%s)" % VERSION)
        return True
    except Exception as error:
        S.state, S.reason = "refused", "%s: %s" % (type(error).__name__, error)
        _note("stays off: " + S.reason)
        return False


def summary():
    """The screenshot entry of the session report (no file names with the user's folder: only the picture's name)."""
    return {"version": VERSION, "state": S.state, "why": S.reason, "code_checked": S.game is not None,
            "code_problem": S.code_problem, "saved": S.saved, "saved_clean": S.saved_clean,
            "saved_with_buttons": S.saved_buttons, "buttons_kept_because": dict(S.hud_kept),
            "buttons_came_back_during_frame": S.hud_came_back, "failed": S.failed, "dropped": dict(S.dropped),
            "read_ms_worst": round(S.read_ms_worst, 2), "write_ms_worst": round(S.write_ms_worst, 1),
            "errors": S.errors, "last": S.last}
