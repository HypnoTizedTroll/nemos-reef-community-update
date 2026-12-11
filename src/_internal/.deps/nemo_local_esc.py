"""Escape closes the open window, like the phone's Back button - part of KL's local package (2026-12-10).

OPT-IN: it runs only when the environment has NEMO_FIX_ESC exactly '1'. Otherwise apply() returns False and the game
keeps today's Escape (it only leaves fullscreen).

What the player gets: Escape closes the open dialog or window (the Nursery, the book, a message, a side panel) exactly
as the phone's Back button did: the game itself decides, because only a button the game gave the Back key reacts, and
it reacts as if it was clicked. In fullscreen it closes an open dialog and otherwise leaves fullscreen, as today (the
reef always has one Back-mapped button, so "nothing open" cannot be told there). It never asks to quit or quits.

How (read from libsdr.so, diagnosis/2026-12-10_qol-build/plan.md): on Android, Back goes keyUp(4) ->
KeyEventCommand::perform -> Application::keyUp -> ScreenManager::keyUp -> the open dialog (DialogManager::keyUp) or
the current screen. This file does NOT queue the key: when nobody answers, perform() calls the Java method
"backKeyEvent", which the desktop build does not have, and on the reef GameScreen::keyUp would open the quit dialog.
Instead, between two frames (DesktopInput.flush_text, the guest idle, where the Revival's own wheel zoom also calls
the game), it calls the same handlers the game would reach, in the game's order:
  a dialog is open        -> DialogManager::keyUp(manager, event)
  fullscreen, no dialog   -> nothing here: it leaves fullscreen as today
  the reef (GameScreen)   -> its panel's keyUp (GameScreen+0x40), then the side menu's (SlideMenu); the quit dialog
                             that GameScreen::keyUp would show next is left out
  the Nursery (ShopScreen) -> ShopScreen::keyUp(screen, event)
  any other screen, a text field open, a message box, the game busy, Application+0x28 set -> nothing.
The Escape press itself is held back from the Revival's key handler (DesktopGL.key) only while this file is on; when
nothing was closed and the window is fullscreen, it leaves fullscreen as before. In fullscreen with a Revival message
box open (no frame runs then) the press goes straight to the Revival's handler: it leaves fullscreen as today.
Before the first use it checks the addresses and the code bytes of every game function it relies on
(nemo_local_gameui.check); on any difference it stays off and Escape works as today.
Counters for the session report: summary().
Runs on Python 3.12 to 3.14; standard library only (os, sys, time).
"""
import os
import sys
import time

VERSION = "KL local package 2026-12-11 / escape = back 2"
SWITCH = "NEMO_FIX_ESC"
KEY_ESCAPE = 256          # GLFW_KEY_ESCAPE, used when glfw does not name it
PRESS = 1                 # GLFW_PRESS
EXPIRE_SECONDS = 1.5      # an Escape not served by then (no frame: a message box was open) is dropped
MAX_NOTES = 20


class _State:
    def __init__(self):
        self.notes = None
        self.noted = 0
        self.applied = False
        self.state = "off"              # off / switched off / waiting (until the code check) / on / refused / failed
        self.reason = None
        self.key_escape = KEY_ESCAPE
        self.press = PRESS
        self.pending = None             # (monotonic time, DesktopGL) of an Escape press not served yet
        self.game = None
        self.presses = 0
        self.closed = {"dialog": 0, "reef window": 0, "side menu": 0, "nursery": 0}
        self.nothing_open = 0
        self.left_fullscreen = 0
        self.skipped = {}
        self.expired = 0
        self.errors = 0
        self.last = None


S = _State()


def _note(text):
    try:
        if S.notes is not None and S.noted < MAX_NOTES and len(S.notes) < 400:
            S.notes.append("escape: " + str(text))
            S.noted += 1
    except Exception:
        pass


def _skip(why):
    S.skipped[why] = S.skipped.get(why, 0) + 1
    S.last = "nothing: " + why
    return None


# ---------------------------------------------------------------- the key (inside glfw.poll_events)

def _make_key(original):
    def key(*args, **kwargs):
        try:   # args: self, window, key, scancode, action, modifiers
            if (S.state == "on" and len(args) >= 5 and not kwargs and args[2] == S.key_escape
                    and not (getattr(args[0], "fullscreen", False) and S.game.message_box_open())):
                if args[4] == S.press:
                    S.presses += 1
                    S.pending = (time.monotonic(), args[0])
                return None          # held back: served between frames (repeats and the release mean nothing)
        except Exception as error:
            S.errors += 1
            _note("key: %s: %s" % (type(error).__name__, error))
        return original(*args, **kwargs)
    key.__wrapped__ = original
    key._nemo_esc = True
    return key


# ---------------------------------------------------------------- between frames

def _leave_fullscreen(graphics):
    if graphics is not None and getattr(graphics, "fullscreen", False):
        graphics.toggle_fullscreen()
        S.left_fullscreen += 1
        S.last = "left fullscreen"
        return True
    return False


def _answered(value):
    return bool(value & 0xff)   # the handlers return a bool in r0; Application::keyUp's markActivity is left out


def serve(game, graphics):
    """Close what the game's own Back would close. Returns what was closed, or None."""
    if game.text_field_open():
        return _skip("a text field is open")
    if game.message_box_open():
        return _skip("a message box is open")
    if not game.idle():
        return _skip("the game is busy")
    if not game.app_takes_keys():
        return _skip("the game takes no keys right now")
    event = game.key_event()
    try:
        manager = game.dialog_manager_with_dialog()
        if manager:
            if _answered(game.call(game.fn["dialog_key_up"], manager, event)):
                return "dialog"
            return None
        if getattr(graphics, "fullscreen", False):
            return None          # fullscreen: Escape leaves it as today (the reef always has a Back-mapped button)
        kind, screen = game.current_screen()
        if kind == "reef":
            panel = game.u32(screen + 0x40)
            if panel:
                handler = game.virtual(panel, 0x1c)
                if handler and _answered(game.call(handler, panel, event)):
                    return "reef window"
            menu = game.instance("slide_menu")
            holder = game.u32(menu + 0x10) if menu else 0
            inner = game.u32(holder + 0x24) if holder else 0
            if inner:
                handler = game.virtual(inner, 0x1c)
                if handler and _answered(game.call(handler, inner, event)):
                    return "side menu"
            return None
        if kind == "shop":
            if game.u32(screen + 0x40) and _answered(game.call(game.fn["shop_key_up"], screen, event)):
                return "nursery"
            return None
        return _skip("not on the reef or in the Nursery")
    finally:
        game.free(event)


def _make_flush(original):
    def flush_text(self, *args, **kwargs):
        result = original(self, *args, **kwargs)
        if S.state == "waiting":
            try:
                _check(getattr(self, "runtime", None))      # once, at the first frame
            except Exception as error:
                S.state, S.reason = "failed", "%s: %s" % (type(error).__name__, error)
                _note("stays off: " + S.reason)
        pending = S.pending
        if pending is None or S.state != "on":
            return result
        S.pending = None
        try:
            started, graphics = pending
            if time.monotonic() - started > EXPIRE_SECONDS:
                S.expired += 1
                return result
            closed = serve(S.game, graphics)
            if closed:
                S.closed[closed] += 1
                S.last = "closed: " + closed
            elif not _leave_fullscreen(graphics):
                S.nothing_open += 1
                if S.last is None or not S.last.startswith("nothing: "):
                    S.last = "nothing open"
        except Exception as error:
            S.errors += 1
            S.state, S.reason = "failed", "%s: %s" % (type(error).__name__, error)
            _note("switched itself off after an error; Escape works as before from now on: " + S.reason)
        return result
    flush_text.__wrapped__ = original
    flush_text._nemo_esc = True
    return flush_text


def _check(runtime):
    import nemo_local_gameui
    game, why = nemo_local_gameui.check(runtime)
    if game is None:
        S.state, S.reason = "refused", why
        _note("stays off; Escape works as before: " + why)
        return
    S.game = game
    S.state = "on"


# ---------------------------------------------------------------- apply / summary

def _wrap(owner, attribute, maker):
    current = vars(owner).get(attribute)
    if current is None or not callable(current):
        raise LookupError("%s.%s is missing" % (owner.__name__, attribute))
    if getattr(current, "_nemo_esc", None):
        raise LookupError("%s.%s is already wrapped by this file" % (owner.__name__, attribute))
    setattr(owner, attribute, maker(current))


def apply(notes=None):
    """Wrap DesktopGL.key and DesktopInput.flush_text if NEMO_FIX_ESC is exactly '1'. True when on. Never raises."""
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
        glfw = getattr(desktop_gl, "glfw", None)
        S.key_escape = int(getattr(glfw, "KEY_ESCAPE", KEY_ESCAPE))
        S.press = int(getattr(glfw, "PRESS", PRESS))
        _wrap(desktop_gl.DesktopGL, "key", _make_key)
        try:
            _wrap(desktop_input.DesktopInput, "flush_text", _make_flush)
        except Exception:
            original = vars(desktop_gl.DesktopGL)["key"].__wrapped__
            desktop_gl.DesktopGL.key = original        # on together or not at all
            raise
        S.state = "waiting"          # "on" after the code check at the first frame
        _note("waiting: Escape will close the open window like the phone's Back button (%s)" % VERSION)
        return True
    except Exception as error:
        S.state, S.reason = "refused", "%s: %s" % (type(error).__name__, error)
        _note("stays off: " + S.reason)
        return False


def summary():
    """The escape entry of the session report."""
    return {"version": VERSION, "state": S.state, "why": S.reason, "presses": S.presses, "closed": dict(S.closed),
            "nothing_open": S.nothing_open, "left_fullscreen": S.left_fullscreen, "skipped": dict(S.skipped),
            "expired": S.expired, "errors": S.errors, "last": S.last,
            "code_checked": S.game is not None}
