"""Mouse buttons for the desktop client - part of KL's local package for Nemo's Reef Revival (2026-12-07).

OPT-IN: it runs only when the environment has NEMO_FIX_MOUSE exactly '1'. Otherwise apply() returns False and
changes nothing.

What the player gets (swapped on KL's request after playing it, 2026-12-07 16:23): the LEFT button is the camera
button and behaves exactly as the game's own left button today (a left drag moves the camera, a left click without
moving still taps); the RIGHT button is a clean click (collect, interact, press buttons): it reaches the game as the
left touch, the camera never moves while it is held, and the game gets the release at the same point as the press,
so a right click never becomes a swipe. A long right press still reaches the game as one press and one release.

How: the game's own mouse code is three closures inside run_client.launch (02cc458, lines 44-64): position(), button()
and motion(), registered with glfw.set_mouse_button_callback / glfw.set_cursor_pos_callback (lines 84-85). The game
looks at the left button only and turns it into one touch. apply() replaces those two glfw setters with wrappers.
When - and only when - they are called from run_client.launch whose nested position/button/motion have the shapes of
02cc458 (EXPECTED below; the installed bundle's code objects gave the same values) and the callback is that launch's
own button / motion, the wrapper registers an adapted callback instead:
  - left press/release and the moves while it is held reach the game's button()/motion() as they are;
  - right press/release reach the game's button() as the LEFT button (one touch), and motion is dropped while the
    RIGHT button is the one held;
  - only one button counts at a time: a second button, and its release, are ignored while the first is held (a
    second press of the held button starts over: its release was lost);
  - during the game's own calls for the right press and right release only, glfw.get_cursor_pos answers the press
    position for the game window (graphics.window); before and after, it is glfw's own function again.
Any other caller or callback passes through untouched; on any difference from 02cc458 the game's callbacks are
registered unchanged (if one of the pair was already adapted, the game's own is put back) and a note says why.
The check happens at registration, not in apply(): apply() runs while run_client is still being imported (its line
13 imports initialize_client, which loads this package), before launch exists.

Counters for the session report: summary(). Undo: start the game without NEMO_FIX_MOUSE=1.
Runs on Python 3.12 to 3.14; standard library only (os, sys).
"""
import os
import sys

VERSION = "KL local package 2026-12-07 / mouse 2 (left camera, right click)"
SWITCH = "NEMO_FIX_MOUSE"
MAX_NOTES = 20

# Shapes of run_client.launch's closures at 02cc458: file, first line, arguments, number and FNV-1a digest of names,
# of plain locals, and the digest of the closure (free) variables. Read from the INSTALLED bundle's Python 3.14 code
# objects by diagnosis/2026-12-07_mouse/scripts/mouse_shapes.py; the reference source compiled by 3.12 gives the same.
EXPECTED = {
    "position": ("run_client.py", 44, 0, 4, 0x64293cd31bd833ea, 2, 0xbe74b5197ee0cbea, 0x3f48931e121266ec),
    "button": ("run_client.py", 48, 4, 5, 0x49af4fa92a07c3d9, 5, 0x4b804d94264334a7, 0xa4b6e6ea547cdd75),
    "motion": ("run_client.py", 58, 3, 2, 0x4c26976926cd558c, 3, 0x1c312168719b75da, 0xa4b6e6ea547cdd75),
}
_LABELS = ("file", "first line", "number of arguments", "number of names", "names", "number of locals", "locals",
           "closure variables")


class _State:
    def __init__(self):
        self.notes = None
        self.noted = 0
        self.applied = False
        self.state = "off"            # off / switched off / waiting / half / on / refused / failed
        self.reason = None
        self.glfw = None
        self.set_button = self.set_cursor = None
        self.window = None
        self.launch_code = None
        self.button_original = None
        self.left = self.right = self.press = self.release = None
        self.active = None            # the button that counts right now (LEFT, RIGHT or None)
        self.ignored = set()          # buttons pressed while another was held: their release is ignored too
        self.press_point = None
        self.right_clicks = self.left_presses = 0
        self.ignored_buttons = 0
        self.dropped_moves = 0
        self.pinned_calls = 0
        self.other_callers = 0
        self.errors = 0


S = _State()


def _note(text):
    try:
        if S.notes is not None and S.noted < MAX_NOTES and len(S.notes) < 400:
            S.notes.append("mouse: " + str(text))
            S.noted += 1
    except Exception:
        pass


def _digest(names):
    """FNV-1a, 64 bit, over the sorted names joined by line breaks (same as nemo_local_guestcalls.py)."""
    value = 0xcbf29ce484222325
    for byte in "\n".join(sorted(names)).encode("utf-8"):
        value = ((value ^ byte) * 0x100000001b3) & 0xffffffffffffffff
    return value


def shape_problem(name, code):
    """None when 'code' has the 02cc458 shape of launch's closure 'name', else why not."""
    expected = EXPECTED.get(name)
    if expected is None:
        return "no expected shape is recorded for %s" % name
    if not hasattr(code, "co_names"):
        return "launch has no %s() of its own" % name
    found = (os.path.basename(code.co_filename.replace("\\", "/")), code.co_firstlineno, code.co_argcount,
             len(code.co_names), _digest(code.co_names), len(code.co_varnames), _digest(code.co_varnames),
             _digest(code.co_freevars))
    if found == expected:
        return None
    return "launch's %s() is not the 02cc458 version (differs in: %s)" % (
        name, ", ".join(label for label, here, wanted in zip(_LABELS, found, expected) if here != wanted))


def _from_launch(frame):
    code = frame.f_code if frame is not None else None
    return (code is not None and code.co_name == "launch"
            and os.path.basename(code.co_filename.replace("\\", "/")) == "run_client.py")


def _launch_problem(code, which, cbfun):
    """None when 'cbfun' is the 02cc458 launch's own closure 'which' and its three closures have the known shapes."""
    nested = {}
    for const in code.co_consts:
        if hasattr(const, "co_name") and const.co_name in EXPECTED:
            if const.co_name in nested:
                return "launch has two %s() functions" % const.co_name
            nested[const.co_name] = const
    problems = [problem for problem in (shape_problem(name, nested.get(name)) for name in EXPECTED) if problem]
    if problems:
        return "; ".join(problems)
    if getattr(cbfun, "__code__", None) is not nested[which]:
        return "launch registered something other than its own %s() as the %s callback" % (
            which, "mouse button" if which == "button" else "cursor")
    return None


def _refuse(reason):
    S.state = "refused"
    S.reason = reason
    _note("stays off; the game's own mouse code runs unchanged: " + reason)
    if S.button_original is not None:
        try:          # the button callback was already adapted: give the game its own back (on together or not at all)
            S.set_button(S.window, S.button_original)
        except Exception as error:
            S.errors += 1
            _note("putting the game's own button callback back failed: %s: %s" % (type(error).__name__, error))
        S.button_original = None


# ---------------------------------------------------------------- the adapted callbacks

def _pinned(original, args):
    """Call the game's button() with glfw.get_cursor_pos answering the press point for the game window."""
    glfw, window, point = S.glfw, S.window, S.press_point
    real = glfw.get_cursor_pos

    def get_cursor_pos(asked, *rest):
        if asked is window and not rest:
            return point
        return real(asked, *rest)

    S.pinned_calls += 1
    glfw.get_cursor_pos = get_cursor_pos
    try:
        return original(*args)
    finally:
        if glfw.get_cursor_pos is get_cursor_pos:
            glfw.get_cursor_pos = real


def _make_button(original):
    def button(window, which, action, modifiers):
        if S.state != "on":
            return original(window, which, action, modifiers)
        try:
            left, right = S.left, S.right
            if which not in (left, right) or action not in (S.press, S.release):
                step = "pass"
            elif action == S.press:
                if S.active is None or S.active == which:     # the same button again: its release was lost
                    S.ignored.discard(which)
                    S.active = which
                    if which == right:
                        S.press_point = tuple(S.glfw.get_cursor_pos(S.window))
                        step = "pinned"
                    else:
                        step = "pass"
                else:
                    S.ignored.add(which)
                    S.ignored_buttons += 1
                    return None
            elif which in S.ignored:
                S.ignored.discard(which)
                S.ignored_buttons += 1
                return None
            elif which == S.active:
                S.active = None
                if which == right:
                    S.right_clicks += 1
                    step = "pinned"
                else:
                    S.left_presses += 1
                    step = "pass"
            else:
                step = "pass"
        except Exception as error:
            S.errors += 1
            S.state = "failed"
            _note("switched itself off after an error; the game's own mouse code runs from now on: %s: %s"
                  % (type(error).__name__, error))
            return original(window, which, action, modifiers)
        if step == "pinned":
            return _pinned(original, (window, left, action, modifiers))
        return original(window, which, action, modifiers)

    button.__wrapped__ = original
    button._nemo_mouse = "button"
    return button


def _make_motion(original):
    def motion(window, x, y):
        if S.state == "on" and S.active is not None and S.active == S.right:
            S.dropped_moves += 1
            return None
        return original(window, x, y)

    motion.__wrapped__ = original
    motion._nemo_mouse = "motion"
    return motion


# ---------------------------------------------------------------- the two glfw setters

def _make_set_button(real):
    def set_mouse_button_callback(*args, **kwargs):
        frame = sys._getframe(1)
        if kwargs or len(args) != 2 or not _from_launch(frame):
            S.other_callers += 1
            return real(*args, **kwargs)
        window, cbfun = args
        try:
            problem = _launch_problem(frame.f_code, "button", cbfun)
            if problem is None:
                glfw = S.glfw
                S.left, S.right = glfw.MOUSE_BUTTON_LEFT, glfw.MOUSE_BUTTON_RIGHT
                S.press, S.release = glfw.PRESS, glfw.RELEASE
                S.window, S.launch_code, S.button_original = window, frame.f_code, cbfun
                S.active, S.ignored, S.press_point = None, set(), None
                S.state, S.reason = "half", None
                return real(window, _make_button(cbfun))
            S.button_original = None
            _refuse(problem)
        except Exception as error:
            S.errors += 1
            S.button_original = None
            _refuse("the check failed: %s: %s" % (type(error).__name__, error))
        return real(*args)

    set_mouse_button_callback.__wrapped__ = real
    set_mouse_button_callback._nemo_mouse = "set_mouse_button_callback"
    return set_mouse_button_callback


def _make_set_cursor(real):
    def set_cursor_pos_callback(*args, **kwargs):
        frame = sys._getframe(1)
        if kwargs or len(args) != 2 or not _from_launch(frame):
            S.other_callers += 1
            return real(*args, **kwargs)
        window, cbfun = args
        try:
            if S.state != "half" or frame.f_code is not S.launch_code or window is not S.window:
                problem = "the cursor callback came without the button callback being adapted first (%s)" % S.state
            else:
                problem = _launch_problem(frame.f_code, "motion", cbfun)
            if problem is None:
                result = real(window, _make_motion(cbfun))
                S.state = "on"
                _note("on: left-drag moves the camera as before, a right click only taps (%s)" % VERSION)
                return result
            if S.state != "refused" or S.reason is None:
                _refuse(problem)
        except Exception as error:
            S.errors += 1
            _refuse("the check failed: %s: %s" % (type(error).__name__, error))
        return real(*args)

    set_cursor_pos_callback.__wrapped__ = real
    set_cursor_pos_callback._nemo_mouse = "set_cursor_pos_callback"
    return set_cursor_pos_callback


# ---------------------------------------------------------------- apply / summary

def _find_glfw():
    module = sys.modules.get("desktop_gl")
    if module is None:
        import desktop_gl as module
    glfw = getattr(module, "glfw", None)
    if glfw is None:
        raise LookupError("desktop_gl has no glfw")
    for name in ("set_mouse_button_callback", "set_cursor_pos_callback", "get_cursor_pos", "MOUSE_BUTTON_LEFT",
                 "MOUSE_BUTTON_RIGHT", "PRESS", "RELEASE"):
        if not hasattr(glfw, name):
            raise LookupError("glfw has no %s" % name)
    return glfw


def apply(notes=None):
    """Put the two setter wrappers in place if NEMO_FIX_MOUSE is exactly '1'. True when waiting or on. Never raises."""
    try:
        if notes is not None:
            S.notes = notes
        if os.environ.get(SWITCH) != "1":
            if not S.applied:
                S.state = "switched off"
            return False
        if S.applied:
            return S.state in ("waiting", "half", "on")
        S.applied = True
        try:
            glfw = _find_glfw()
        except Exception as error:
            S.state, S.reason = "refused", "%s: %s" % (type(error).__name__, error)
            _note("stays off: " + S.reason)
            return False
        S.glfw = glfw
        S.set_button, S.set_cursor = glfw.set_mouse_button_callback, glfw.set_cursor_pos_callback
        if getattr(S.set_button, "_nemo_mouse", None) or getattr(S.set_cursor, "_nemo_mouse", None):
            S.state, S.reason = "refused", "the glfw setters are already wrapped by another copy of this module"
            _note("stays off: " + S.reason)
            return False
        glfw.set_mouse_button_callback = _make_set_button(S.set_button)
        glfw.set_cursor_pos_callback = _make_set_cursor(S.set_cursor)
        S.state = "waiting"
        return True
    except Exception as error:
        S.state, S.reason = "failed", "%s: %s" % (type(error).__name__, error)
        _note("could not be started: " + S.reason)
        return False


def summary():
    """The mouse entry of the session report."""
    return {"version": VERSION, "state": S.state, "refused_because": S.reason, "right_clicks": S.right_clicks,
            "left_presses": S.left_presses,
            "ignored_buttons": S.ignored_buttons, "dropped_moves": S.dropped_moves, "pinned_calls": S.pinned_calls,
            "other_callers": S.other_callers, "errors": S.errors,
            "held_now": None if S.active is None else ("left" if S.active == S.left else "right")}
