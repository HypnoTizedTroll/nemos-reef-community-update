"""Discord "Playing" status (Rich Presence) - part of KL's local package for Nemo's Reef Revival (2026-12-11).

OPT-IN: it runs only when the environment has NEMO_FIX_PRESENCE exactly '1' AND DISCORD_APP_ID below holds the id of
our Discord application. With an empty id apply() returns False and nothing at all happens (no thread, no file, no pipe).

What the player's Discord profile shows: "Playing <name of our Discord application>", our logo (art asset "logo" of the
application, hover text "Nemo's Reef community update"), the line "Building a reef" (or the reef's name, only when the
player turned "Show reef name" on), the time played since the game started, and a "Join our Discord" button when
DISCORD_INVITE holds an https invite. No level line: the client has no cheap, safe place to read the level (see RESULT).

How: one background thread talks to the Discord app on this PC over its local IPC pipe (\\\\.\\pipe\\discord-ipc-0..9 on
Windows, $XDG_RUNTIME_DIR/discord-ipc-N on Linux): handshake (op 0, v=1, client_id) and SET_ACTIVITY frames (op 1).
No network, no SDK, standard library only (ctypes on Windows). Nothing runs on the game's own thread: no hook, no wrap.
The thread wakes every TICK_SECONDS, looks at the settings file's date only, and sends at most one update per
MIN_UPDATE_SECONDS and only when something changed (removing information - name off, Discord off - goes out at once).
Discord not running, closed mid-game, or any pipe error: retried quietly every RETRY_SECONDS; the game is never stopped.
The activity is cleared at a normal exit (atexit); if the game is killed Discord drops it when the pipe closes.
The real Discord pipe is used only in the packaged game (sys.frozen). Plain-Python test runs use the test pipe named in
NEMO_PRESENCE_PIPE (names holding "discord-ipc" are refused) or nothing, so a test can never reach a player's Discord.

Settings ("Show on Discord" on by default, "Show reef name" OFF by default) are keys discord_presence and
discord_show_reef_name of <game data folder>/nemo_settings.json, the file of the sound panel (other keys are kept).
Sent to Discord: only the activity above and this process's id (Discord needs it to tie the status to the game).
Never sent or reported: player ids, account or player names, file paths, anything of requests.log or
client-session.json. Report key "presence" (summary()): states and counts only.
"""
import atexit
import json
import os
import re
import struct
import sys
import threading
import time
import uuid

VERSION = "KL local package 2026-12-11 / discord presence 2"
SWITCH = "NEMO_FIX_PRESENCE"
DISCORD_APP_ID = "1580905812044292179"  # KL: the Application ID of our Discord application (Developer Portal); empty = do nothing
DISCORD_INVITE = ""      # KL: e.g. "https://discord.gg/xxxx" for the "Join our Discord" button; empty = no button
TEST_PIPE = "NEMO_PRESENCE_PIPE"    # tests only, and only outside the packaged game: base name of a test pipe

DETAILS = "Building a reef"
LARGE_IMAGE = "logo"
LARGE_TEXT = "Nemo's Reef community update"
BUTTON_LABEL = "Join our Discord"

SETTINGS_NAME = "nemo_settings.json"
SETTINGS_PATH = None                # None = <desktop_paths.desktop_directory()>/nemo_settings.json
SETTINGS_MAX_BYTES = 65536
KEY_SHOW = "discord_presence"
KEY_REEF = "discord_show_reef_name"
DEFAULTS = {KEY_SHOW: True, KEY_REEF: False}

TICK_SECONDS = 1.0
RETRY_SECONDS = 30.0
MIN_UPDATE_SECONDS = 15.0
REPLY_SECONDS = 5.0                 # wait for Discord's answer to the handshake
EXIT_REPLY_SECONDS = 0.5            # wait for the answer to the last "clear" at exit
MAX_FRAME_BYTES = 1 << 20
MAX_NOTES = 5
APP_ID = re.compile(r"[0-9]{15,22}")
DEFAULT_NAME = re.compile(r"Reef [0-9]")
_UNSET = object()                   # nothing sent on this connection yet


class _State:
    def __init__(self):
        self.applied = False
        self.state = "off"                   # off / no app id / bad app id / on / failed
        self.reason = None
        self.notes = None
        self.noted = set()
        self.app_id = None
        self.names = []
        self.transport = None
        self.session_start = None
        self.thread = None
        self.stop = threading.Event()
        self.stopped = False
        self.conn = None
        self.shown = _UNSET
        self.last_sent = None
        self.next_connect = 0.0
        self.settings = dict(DEFAULTS)
        self.settings_file = "not read"
        self.settings_key = None
        self.settings_path = None
        self.name_fetched = False
        self.name_cached = None
        self.name_source = "none"
        self.close_codes = {}
        self.cycles = 0
        self.busy = 0.0                      # seconds the thread ran (perf_counter; thread_time is 15 ms coarse)
        self.worst_cycle = 0.0
        self.counters = {"connect_attempts": 0, "connects": 0, "not_found": 0, "no_answer": 0, "refused": 0, "lost": 0,
                         "activities_sent": 0, "clears_sent": 0, "accepted": 0, "discord_errors": 0, "pings": 0,
                         "errors": 0}


S = _State()


def _note(kind, text):
    """One line per kind of trouble, at most MAX_NOTES in all: a missing Discord is never written down."""
    if kind in S.noted or len(S.noted) >= MAX_NOTES:
        return
    S.noted.add(kind)
    if isinstance(S.notes, list):
        S.notes.append("discord presence: " + text)


def _frozen():
    return bool(getattr(sys, "frozen", False))


# ======================================================================== transports

def _real_names(platform, environ=None):
    """The places a Discord app listens on, in Discord's own order."""
    if platform == "win32":
        return ["\\\\.\\pipe\\discord-ipc-%d" % number for number in range(10)]
    environ = os.environ if environ is None else environ
    folders = []
    for key in ("XDG_RUNTIME_DIR", "TMPDIR", "TMP", "TEMP"):
        if environ.get(key) and environ[key].rstrip("/") not in folders:
            folders.append(environ[key].rstrip("/"))
    if "/tmp" not in folders:
        folders.append("/tmp")
    names = []
    for folder in folders:
        for sub in ("", "/app/com.discordapp.Discord", "/snap.discord"):
            names.extend("%s%s/discord-ipc-%d" % (folder, sub, number) for number in range(10))
    return names


class _WinPipe:
    """A client end of a Windows named pipe (blocking mode; reads only what PeekNamedPipe says is there)."""
    _k32 = None

    @classmethod
    def _kernel(cls):
        if cls._k32 is None:
            import ctypes
            from ctypes import wintypes
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.CreateFileW.restype = wintypes.HANDLE
            k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                                        wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
            k32.PeekNamedPipe.restype = wintypes.BOOL
            k32.PeekNamedPipe.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
                                          ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(wintypes.DWORD),
                                          ctypes.POINTER(wintypes.DWORD)]
            for name in ("ReadFile", "WriteFile"):
                function = getattr(k32, name)
                function.restype = wintypes.BOOL
                function.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
                                     ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
            k32.CloseHandle.restype = wintypes.BOOL
            k32.CloseHandle.argtypes = [wintypes.HANDLE]
            cls._k32 = (k32, ctypes, wintypes)
        return cls._k32

    def __init__(self, name):
        k32, ctypes, wintypes = self._kernel()
        handle = k32.CreateFileW(name, 0xC0000000, 0, None, 3, 0, None)      # read+write, OPEN_EXISTING
        if handle is None or handle == ctypes.c_void_p(-1).value:
            code = ctypes.get_last_error()
            if code in (2, 3):
                raise FileNotFoundError(code, "no Discord pipe")
            raise OSError(code, "pipe could not be opened")
        self.handle = handle

    def available(self):
        k32, ctypes, wintypes = self._kernel()
        count = wintypes.DWORD(0)
        if not k32.PeekNamedPipe(self.handle, None, 0, None, ctypes.byref(count), None):
            raise BrokenPipeError(ctypes.get_last_error(), "pipe closed")
        return count.value

    def read_exact(self, size, deadline, stop=None):
        k32, ctypes, wintypes = self._kernel()
        data = bytearray()
        while len(data) < size:
            have = self.available()
            if not have:
                if time.monotonic() > deadline or (stop is not None and stop.is_set()):
                    raise TimeoutError("no answer from Discord")
                time.sleep(0.01)
                continue
            buffer = ctypes.create_string_buffer(min(have, size - len(data)))
            got = wintypes.DWORD(0)
            if not k32.ReadFile(self.handle, buffer, len(buffer), ctypes.byref(got), None):
                raise BrokenPipeError(ctypes.get_last_error(), "pipe closed")
            data += buffer.raw[:got.value]
        return bytes(data)

    def write(self, data):
        k32, ctypes, wintypes = self._kernel()
        view = memoryview(data)
        while len(view):
            done = wintypes.DWORD(0)
            chunk = bytes(view)
            if not k32.WriteFile(self.handle, chunk, len(chunk), ctypes.byref(done), None) or not done.value:
                raise BrokenPipeError(ctypes.get_last_error(), "pipe closed")
            view = view[done.value:]

    def close(self):
        handle, self.handle = self.handle, None
        if handle is not None:
            self._kernel()[0].CloseHandle(handle)


class _UnixSocket:
    """Discord's IPC on Linux: a Unix socket. (Not tested on Linux in this build.)"""

    def __init__(self, name):
        import socket
        self.socket = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            self.socket.settimeout(2.0)
            self.socket.connect(name)
        except Exception:
            self.socket.close()
            raise

    def available(self):
        import select
        readable = select.select([self.socket], [], [], 0)[0]
        if not readable:
            return 0
        import socket
        peek = self.socket.recv(8, socket.MSG_PEEK | socket.MSG_DONTWAIT)
        if not peek:
            raise BrokenPipeError("socket closed")
        return len(peek)

    def read_exact(self, size, deadline, stop=None):
        data = bytearray()
        while len(data) < size:
            self.socket.settimeout(max(0.01, min(0.1, deadline - time.monotonic())))
            try:
                chunk = self.socket.recv(size - len(data))
            except OSError as error:
                if "timed out" in str(error):
                    if time.monotonic() > deadline or (stop is not None and stop.is_set()):
                        raise TimeoutError("no answer from Discord") from None
                    continue
                raise
            if not chunk:
                raise BrokenPipeError("socket closed")
            data += chunk
        return bytes(data)

    def write(self, data):
        self.socket.settimeout(5.0)
        self.socket.sendall(data)

    def close(self):
        self.socket.close()


def _open_pipe(name):
    if name.startswith("\\\\.\\pipe\\"):
        return _WinPipe(name)
    return _UnixSocket(name)


# ======================================================================== frames

def _frame(op, payload):
    body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    return struct.pack("<II", op, len(body)) + body


def _read_frame(conn, seconds, stop=None):
    deadline = time.monotonic() + seconds
    op, size = struct.unpack("<II", conn.read_exact(8, deadline, stop))
    if size > MAX_FRAME_BYTES:
        raise ValueError("frame too big")
    body = conn.read_exact(size, deadline) if size else b"{}"
    try:
        data = json.loads(body.decode("utf-8"))
    except Exception:
        data = None
    return op, data if isinstance(data, dict) else {}


def _close():
    conn, S.conn = S.conn, None
    S.shown = _UNSET
    if conn is not None:
        try:
            conn.close()
        except Exception:
            pass


def _connect():
    """Open the first pipe that answers and shake hands. True when Discord said READY."""
    S.counters["connect_attempts"] += 1
    silent = False
    for name in S.names:
        try:
            conn = _open_pipe(name)
        except OSError:
            continue
        try:
            conn.write(_frame(0, {"v": 1, "client_id": S.app_id}))
            op, data = _read_frame(conn, REPLY_SECONDS, S.stop)      # the game's exit ends this wait at once
        except Exception as error:
            silent = silent or isinstance(error, TimeoutError)
            try:
                conn.close()
            except Exception:
                pass
            continue
        if op == 1 and data.get("evt") == "READY":           # its data (the Discord user) is not kept
            S.conn = conn
            S.shown = _UNSET
            S.counters["connects"] += 1
            return True
        try:
            conn.close()
        except Exception:
            pass
        if op == 2:                                           # Discord refused us (bad or unknown application id)
            code = data.get("code")
            code = str(code) if isinstance(code, int) and not isinstance(code, bool) else "other"
            S.close_codes[code] = S.close_codes.get(code, 0) + 1
            S.counters["refused"] += 1
            _note("refused", "Discord refused the application id (code %s); tried again every %d s"
                  % (code, RETRY_SECONDS))
            return False
    S.counters["no_answer" if silent else "not_found"] += 1
    return False


def _drain():
    """Answer pings and read Discord's replies (an ERROR is counted once per activity, never answered by resending)."""
    while S.conn is not None and S.conn.available() >= 8:
        op, data = _read_frame(S.conn, 1.0)
        if op == 3:
            S.conn.write(_frame(4, data))
            S.counters["pings"] += 1
        elif op == 2:
            S.counters["lost"] += 1
            _close()
        elif op == 1 and data.get("cmd") == "SET_ACTIVITY" and data.get("evt") is None:
            S.counters["accepted"] += 1
        elif op == 1 and data.get("evt") == "ERROR":
            S.counters["discord_errors"] += 1
            inner = data.get("data")
            _note("error answer", "Discord did not accept the status (code %s)"
                  % (inner.get("code") if isinstance(inner, dict) else None,))


def _send(activity):
    nonce = uuid.uuid4().hex
    S.conn.write(_frame(1, {"cmd": "SET_ACTIVITY", "args": {"pid": os.getpid(), "activity": activity},
                            "nonce": nonce}))
    S.counters["activities_sent" if activity is not None else "clears_sent"] += 1
    return nonce


# ======================================================================== settings

def _settings_path():
    if S.settings_path is None:
        if SETTINGS_PATH:
            S.settings_path = SETTINGS_PATH
        else:
            import desktop_paths
            S.settings_path = os.path.join(os.fspath(desktop_paths.desktop_directory()), SETTINGS_NAME)
    return S.settings_path


def _parse(data):
    show = data.get(KEY_SHOW)
    return {KEY_SHOW: show if isinstance(show, bool) else DEFAULTS[KEY_SHOW], KEY_REEF: data.get(KEY_REEF) is True}


def _read_file(path):
    """(dict or None, how): how = found / missing / damaged / unreadable."""
    try:
        with open(path, "rb") as source:
            raw = source.read(SETTINGS_MAX_BYTES + 1)
    except FileNotFoundError:
        return None, "missing"
    except Exception:
        return None, "unreadable"
    try:
        if len(raw) > SETTINGS_MAX_BYTES:
            raise ValueError("too big")
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("not an object")
    except Exception:
        return None, "damaged"
    return data, "found"


def _refresh_settings():
    """Read the file again only when its date or size changed (one stat per tick)."""
    try:
        path = _settings_path()
        info = os.stat(path)
        key = (info.st_mtime_ns, info.st_size)
    except FileNotFoundError:
        key = "missing"
    except Exception:
        if S.settings_file == "not read":
            S.settings_file = "unavailable"
        return
    if key == S.settings_key:
        return
    data, how = _read_file(path) if key != "missing" else (None, "missing")
    if how == "unreadable":
        return                                               # someone is writing it: try again next tick
    S.settings_key = key
    S.settings_file = how
    S.settings = _parse(data) if data is not None else dict(DEFAULTS)
    if not S.settings[KEY_REEF]:
        S.name_fetched, S.name_cached = False, None


def get_settings():
    """{discord_presence, discord_show_reef_name} as this module obeys them now (for the panel)."""
    if not S.applied or S.thread is None:
        try:
            data, how = _read_file(_settings_path())
            if data is not None:
                return _parse(data)
        except Exception:
            pass
    return dict(S.settings)


def set_setting(key, value):
    """For the panel: store one of our two switches. Other modules' keys are kept; the file is replaced in one step.
    A file that exists but cannot be read is never overwritten (False; the choice still holds for this session).
    Returns True when written. KeyError for any other key."""
    if key not in DEFAULTS:
        raise KeyError(key)
    value = bool(value)
    S.settings = dict(S.settings, **{key: value})
    if key == KEY_REEF and not value:
        S.name_fetched, S.name_cached = False, None
    temporary = None
    try:
        path = _settings_path()
        data, how = _read_file(path)
        if how == "missing":
            data = {}
        elif data is None:
            _note("settings", "the settings file is %s, so the Discord switch was not written" % how)
            return False
        data[key] = value
        folder = os.path.dirname(path)
        if folder:
            os.makedirs(folder, exist_ok=True)
        temporary = "%s.%d.presence.tmp" % (path, os.getpid())
        with open(temporary, "w", encoding="utf-8") as output:
            output.write(json.dumps(data, indent=1, sort_keys=True))
            output.flush()
            os.fsync(output.fileno())
        for attempt in range(5):
            try:
                os.replace(temporary, path)
                temporary = None
                break
            except PermissionError:                           # Windows: someone reads the file this very moment
                if attempt == 4:
                    raise
                time.sleep(0.01)
        return True
    except Exception as error:
        _note("settings write", "the settings file could not be written: %s" % type(error).__name__)
        return False
    finally:
        if temporary is not None:
            try:
                os.remove(temporary)
            except OSError:
                pass


# ======================================================================== the activity

def _clean_name(name):
    if not isinstance(name, str):
        return None
    if any(ord(character) < 32 or ord(character) == 127 for character in name):
        return None
    name = " ".join(name.split())
    if not 2 <= len(name) <= 32 or DEFAULT_NAME.fullmatch(name):
        return None
    return name


def _reef_name():
    """The active reef's own name from the saves module, only while the player allows it. Never the player name."""
    saves = sys.modules.get("nemo_local_saves")
    if saves is None:
        return None
    getter = getattr(saves, "active_reef_name", None)
    if callable(getter):                                      # cheap (JSON only): asked every tick
        S.name_source = "active_reef_name"
        return _clean_name(getter())
    if not S.name_fetched:                                    # list_slots() opens the save files: once per opt-in
        S.name_fetched = True
        S.name_source = "list_slots once"
        S.name_cached = None
        cards = saves.list_slots() if callable(getattr(saves, "list_slots", None)) else None
        for card in cards if isinstance(cards, list) else ():
            if isinstance(card, dict) and card.get("active") is True:
                S.name_cached = _clean_name(card.get("name"))
                break
    return S.name_cached


def _invite():
    invite = DISCORD_INVITE.strip() if isinstance(DISCORD_INVITE, str) else ""
    if invite.startswith("https://") and len(invite) <= 512 and not any(c.isspace() for c in invite):
        return invite
    return None


def _desired():
    if not S.settings[KEY_SHOW]:
        return None
    details = DETAILS
    if S.settings[KEY_REEF]:
        try:
            details = _reef_name() or DETAILS
        except Exception as error:
            _note("reef name", "the reef name could not be read: %s" % type(error).__name__)
    activity = {"details": details, "timestamps": {"start": S.session_start},
                "assets": {"large_image": LARGE_IMAGE, "large_text": LARGE_TEXT}}
    invite = _invite()
    if invite:
        activity["buttons"] = [{"label": BUTTON_LABEL, "url": invite}]
    return activity


def _reveals_less(new, old):
    if new is None:
        return True
    return old is not _UNSET and old is not None and old.get("details") != DETAILS and new.get("details") == DETAILS


def _cycle():
    _refresh_settings()
    desired = _desired()
    now = time.monotonic()
    if S.conn is None:
        if desired is None or now < S.next_connect:
            return                                            # hidden by the player: the pipe is not even opened
        if not _connect():
            S.next_connect = now + RETRY_SECONDS
            return
    _drain()
    if S.conn is None:
        S.next_connect = now + RETRY_SECONDS
        return
    if desired == S.shown:
        return
    if not _reveals_less(desired, S.shown) and S.last_sent is not None and now - S.last_sent < MIN_UPDATE_SECONDS:
        return
    _send(desired)
    S.shown = desired
    S.last_sent = now
    if desired is None:
        _close()                                              # the player hid it: let go of the pipe


def _finish():
    """At the end: clear what Discord shows, wait a moment for its answer, close."""
    if S.conn is None:
        return
    try:
        if S.shown is not _UNSET and S.shown is not None:
            _drain()                                          # older answers first: not mistaken for this one
            nonce = _send(None)
            deadline = time.monotonic() + EXIT_REPLY_SECONDS
            while S.conn is not None and time.monotonic() < deadline:
                if _read_frame(S.conn, max(0.01, deadline - time.monotonic()))[1].get("nonce") == nonce:
                    break
    except Exception:
        pass
    _close()


def _run():
    while not S.stop.is_set():
        started = time.perf_counter()
        try:
            _cycle()
        except Exception as error:
            if isinstance(error, (OSError, TimeoutError, ValueError, struct.error)):
                S.counters["lost"] += 1                       # Discord went away mid-talk: quietly later again
            else:
                S.counters["errors"] += 1
                _note("error " + type(error).__name__, "%s; tried again in %d s" % (type(error).__name__, RETRY_SECONDS))
            _close()
            S.next_connect = time.monotonic() + RETRY_SECONDS
        took = time.perf_counter() - started
        S.cycles += 1
        S.busy += took
        S.worst_cycle = max(S.worst_cycle, took)
        S.stop.wait(TICK_SECONDS)
    _finish()


# ======================================================================== start, stop, report

def apply(notes=None, environ=None):
    """Start the status thread. Returns True when it runs. Never raises, never waits for Discord."""
    environ = os.environ if environ is None else environ
    if S.applied:
        return S.state == "on"
    S.applied = True
    S.notes = notes
    try:
        if environ.get(SWITCH) != "1":
            S.state = "off"
            return False
        app_id = DISCORD_APP_ID.strip() if isinstance(DISCORD_APP_ID, str) else ""
        if not app_id:
            S.state, S.reason = "no app id", "DISCORD_APP_ID is empty in this version"
            return False
        if not APP_ID.fullmatch(app_id):
            S.state, S.reason = "bad app id", "DISCORD_APP_ID is not a Discord application id"
            return False
        S.app_id = app_id
        if _frozen():
            S.names = _real_names(sys.platform)
            S.transport = "discord pipe" if sys.platform == "win32" else "discord socket"
        else:
            base = environ.get(TEST_PIPE) or ""
            if base and "discord-ipc" not in base.lower():
                S.names = [base + str(number) for number in range(10)]
                S.transport = "test pipe"
            else:
                S.names, S.transport = [], "none (not the packaged game)"
        S.session_start = int(time.time())
        S.thread = threading.Thread(target=_run, name="nemo-discord-presence", daemon=True)
        S.thread.start()
        atexit.register(_at_exit)
        S.state = "on"
        return True
    except Exception as error:
        S.state, S.reason = "failed", type(error).__name__
        _note("start", "could not start: %s" % type(error).__name__)
        return False


def stop(timeout=1.0):
    """Clear the status and end the thread (waits at most `timeout` seconds; the thread is a daemon anyway)."""
    S.stop.set()
    thread = S.thread
    if thread is not None and thread is not threading.current_thread():
        thread.join(timeout)
    S.stopped = True


def _at_exit():
    try:
        stop(EXIT_REPLY_SECONDS + 1.0)
    except Exception:
        pass


def _discord_word():
    """One word for the report reader: did Discord take our status?"""
    counters = S.counters
    for word, key in (("accepted", "accepted"), ("error answer", "discord_errors"), ("connected", "connects"),
                      ("refused", "refused"), ("no answer", "no_answer"), ("not found", "not_found")):
        if counters[key]:
            return word
    return "hidden" if not S.settings[KEY_SHOW] else "not tried"


def summary():
    """Report entry "presence": states and counts only (no names, ids, paths or Discord account data)."""
    alive = bool(S.thread is not None and S.thread.is_alive())
    state = S.state
    if state == "on" and not alive and not S.stopped:
        state = "failed"
    return {
        "version": VERSION,
        "state": state,
        "reason": S.reason if state != "failed" or S.reason else "the status thread ended",
        "transport": S.transport,
        "thread_alive": alive,
        "connected": S.conn is not None,
        "discord": _discord_word(),
        "showing": S.shown is not _UNSET and S.shown is not None,
        "settings": {"show": S.settings[KEY_SHOW], "show_reef_name": S.settings[KEY_REEF], "file": S.settings_file},
        "reef_name_source": S.name_source,
        "has_button": _invite() is not None,
        "counters": dict(S.counters),
        "discord_close_codes": dict(S.close_codes),
        "cycles": S.cycles,
        "worker_busy_ms": round(S.busy * 1000.0, 3),
        "worker_busy_us_per_cycle": round(S.busy * 1e6 / S.cycles, 2) if S.cycles else None,
        "worst_cycle_ms": round(S.worst_cycle * 1000.0, 3),
        "tick_seconds": TICK_SECONDS,
    }
