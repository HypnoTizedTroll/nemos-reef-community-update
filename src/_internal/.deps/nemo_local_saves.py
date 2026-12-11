"""Save, load, reef slots and restart from the game's settings - part of KL's local package for Nemo's Reef Revival
(2026-12-10/11).

OPT-IN: works only when the environment has NEMO_FIX_SAVES exactly '1' (the full update sets it) and after
nemo_local_fixes.apply() has called apply() at game start. Otherwise available() says why and nothing is done.

KL 2026-12-10: "add an option to restart your game and save your current game in settings ... And load saves."
KL 2026-12-11: three reef slots, like a "Choose a Reef" screen. The settings panel (nemo_local_sound.py, F8, "Game")
calls the functions below; diagnosis/2026-12-10_saves-build/API.md has the exact answers, study.md the evidence.

The save = work/play/server-data (minus *.log) + work/play/client-data (minus .cache): what NEMO_FIX_BACKUP copies.
Its save_files/survey/fingerprint/copy_verified/prune are used here (no second copy routine). Folders in <home>:
  backups/manual/<stamp>       "Save game now". NEVER removed by this file.
  backups/before-load/<stamp>  automatic copy made right before a load replaces the save; newest 10 kept.
  backups/auto/<stamp>         NEMO_FIX_BACKUP's copy at each start: listed and loadable, never changed here.
  slots/<n>/<stamp>            a parked reef slot (n = 1..3): the slot's reef as it was when another slot was chosen.
                               The one slots.json names as "current" is the slot; the others are history,
                               newest 10 kept per slot (never the one just made).
  slots/slots.json             which slot is in work/play now; each slot's name, current copy, created and play time.
  backups/deleted/<stamp>_slot<n>  a slot removed with delete_slot (moved, not erased; restore_deleted puts it back);
                               newest 5 and all younger than 30 days kept. Folder names never hold a reef name.
                               A delete cut off half-way (<id>.partial) is undone or finished at the next start.
  work/play/.nemo-slot.json    which slot (and name) the reef being played is, in case slots.json is lost.
Reef names are ours (slots.json, copied into every copy's backup_info.json as slot_name); the game's own player
name (users.name, chosen in the game's name dialog, unique on the server) is shown apart as player_name.
The reef being played is always work/play; it belongs to the active slot (slot 1 when slots were never used).

save_now: the database through SQLite's online backup (one read transaction: the last committed state, even while
the server writes), the client files copied, read back and compared. What the game has not yet sent to its server
(at most ~10 s) is not in it. load_save / play_slot / new_game check first (every file's SHA-256, SQLite's quick_check,
same install id, same player, the update's server part when the save needs it, nothing being written) and then
restart the game: the files are changed only after the game and its server have closed (atexit, which runs after
play.py has stopped the server), with a copy of the current reef first (before-load copy, or the parked slot copy)
and a journal (work/play/.nemo-load); any failure puts that copy back, and a swap cut off by a power cut is put back
at the next start (apply()). restart_game: waits for the game's next exchange with its server (max 12 s, so queued
actions go out), closes the window the normal way (glfw.set_window_should_close), and the atexit handler starts the
game again with the same environment (the launch menu's choice), arguments and folder, PYINSTALLER_RESET_ENVIRONMENT=1
and NEMO_SAVES_AFTER_PID; the new copy waits in apply() until the old one has gone before its server starts.
Every function catches its own errors: the game never stops because of this file. Session report key "saves" (no
paths, names or labels). Runs on Python 3.12 to 3.14; standard library only.
"""
import atexit
import json
import os
import re
import shutil
import sys
import threading
import time
import uuid

VERSION = "KL local package 2026-12-11 / save, load, slots and restart 2"
SWITCH = "NEMO_FIX_SAVES"
MADE_BY = "NEMO_FIX_SAVES"
MADE_BY_BEFORE_LOAD = "NEMO_FIX_SAVES before-load"
MADE_BY_SLOT = "NEMO_FIX_SAVES slot"
FOLDERS = {"manual": MADE_BY, "before-load": MADE_BY_BEFORE_LOAD, "auto": "NEMO_FIX_BACKUP"}
KIND_TEXT = {"manual": "Saved by you", "before-load": "Before a load", "auto": "Copy at game start"}
KIND_ORDER = {"manual": 0, "before-load": 1, "auto": 2}
NAME = re.compile(r"(manual|before-load|auto)/(\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d(?:_\d{1,3})?)")
STAMP_ONLY = re.compile(r"\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d(?:_\d{1,3})?")
ENTRY_PATH = re.compile(r"(server-data|client-data)(/[^/\\:*?\"<>|\x00-\x1f]+)+")
DB = "server-data/nemo.db"
ID_FILE = "client-data/.desktop-installation-id"
JOURNALS = ("-journal", "-wal", "-shm")
SERVER_PART = ("NEMO_SRV_COLOURS", "NEMO_SRV_COLOURS_TIERS", "NEMO_SRV_HUD", "NEMO_SRV_PACE", "NEMO_SRV_NURSERY",
               "NEMO_SRV_RARE")
NEW_ITEMS = ("NEMO_SRV_NURSERY", "NEMO_SRV_RARE")   # a reef that owns their items does not load without them
SLOTS = (1, 2, 3)
MADE_BY_DELETED = "NEMO_FIX_SAVES deleted"
DELETED_INFO = "deleted_info.json"
DELETED_ID = re.compile(r"(\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d(?:_\d{1,3})?)_slot([123])")
KEEP_DELETED = 5
KEEP_DELETED_DAYS = 30
SLOT_MARKER = ".nemo-slot.json"      # beside the reef in work/play: which slot it is, if slots.json is ever lost
NAME_MAX = 24
NAME_PUNCTUATION = " -'!."
AFTER_PID = "NEMO_SAVES_AFTER_PID"
LAST_FILE = "nemo_saves_last.json"
WORK = ".nemo-load"
TEMP = ".nemo-saves-tmp"
MAX_LABEL = 40
MAX_BYTES = 512 * 1024 * 1024
SAVE_SECONDS = 10.0
CHECK_SECONDS = 30.0
SWAP_SECONDS = 60.0
FLUSH_SECONDS = 12.0
POLL_SECONDS = 0.1
WAIT_OLD_SECONDS = 30.0
DB_TIMEOUT = 3.0
CARD_TIMEOUT = 0.15         # Choose a Reef reads on the game's thread: a busy database shows "-" after ~0.6 s (SQLite
                            # waits twice, for the schema and the query: 0.5 here measured 1.1 s)
REPLACE_TRIES = 5
MAX_NOTES = 20


class _State:
    def __init__(self):
        self.notes = None
        self.noted = 0
        self.applied = False
        self.state = "off"               # off / switched off / on / failed
        self.reason = None
        self.home = None
        self.env = None                  # the environment at start = the launch menu's choice
        self.argv = None
        self.orig_argv = None
        self.cwd = None
        self.executable = None
        self.command = None              # tests only: the command that starts the game again
        self.lock = threading.Lock()
        self.restart_pending = False
        self.pending = None              # {"action": "load"/"slot"/"new", ...} done at exit
        self.exit_done = False
        self.atexit_registered = False
        self.close_thread = None
        self.flush = None
        self.session_start = None
        self.counters = {"saves_made": 0, "loads_requested": 0, "slot_switches_requested": 0, "new_games_requested": 0,
                         "restarts_requested": 0, "renames": 0, "deletes": 0, "restores": 0, "errors": 0}
        self.refused = {}
        self.recovered = None
        self.waited = None
        self.waited_ms = None
        self.last_message = None
        self.exit_result = None
        self.ms = None
        self.start_offered = False
        self.restarted_by_us = False
        self.delete_repaired = False
        self.reef_name = None            # active_reef_name()'s answer, kept up to date by _write_slots


S = _State()


class Refused(Exception):
    """A plain-English reason not to go ahead; nothing was changed."""


# ---------------------------------------------------------------- small helpers

def _note(text):
    try:
        if S.notes is not None and S.noted < MAX_NOTES and len(S.notes) < 400:
            S.notes.append("saves: " + str(text))
            S.noted += 1
    except Exception:
        pass


def _problem(home, text):
    """A line in <home>/reports/local-fixes-problems.txt, as the loader writes them. Never raises."""
    try:
        folder = os.path.join(home, "reports")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "local-fixes-problems.txt"), "a", encoding="utf-8") as output:
            output.write(time.strftime("%Y-%m-%d %H:%M:%S") + "\nSave, load and restart: " + str(text) + "\n\n")
    except Exception:
        pass


def _refuse(key, message):
    S.refused[key] = S.refused.get(key, 0) + 1
    raise Refused(message)


def _backup():
    import nemo_local_backup
    return nemo_local_backup


def _sqlite():
    import sqlite3
    return sqlite3


def _home():
    if S.home is not None:
        return S.home
    import desktop_paths
    return os.fspath(desktop_paths.desktop_directory())


def _play(home):
    return os.path.join(home, "work", "play")


def _folder(home, kind):
    return os.path.join(home, "backups", kind)


def _slot_folder(home, slot):
    return os.path.join(home, "slots", str(slot))


def _join(root, relative):
    return os.path.join(root, *relative.split("/"))


def _read_json(path):
    try:
        with open(path, "r", encoding="utf-8") as source:
            return json.load(source)
    except Exception:
        return None


def _write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    temporary = path + ".writing"
    with open(temporary, "w", encoding="utf-8") as output:
        json.dump(data, output, indent=1)
        output.flush()
        os.fsync(output.fileno())
    _replace(temporary, path)
    _sync_dir(os.path.dirname(path))


def _sync_dir(folder):
    """POSIX: make a rename in this folder survive a power cut (Windows has no directory handles for this)."""
    if os.name != "posix":
        return
    try:
        handle = os.open(folder, os.O_RDONLY)
        try:
            os.fsync(handle)
        finally:
            os.close(handle)
    except OSError:
        pass


def _sync_tree(folder):
    """Every file below a folder forced to disk: a copy we rely on after a power cut must really be there."""
    for root, _, names in os.walk(folder):
        for name in names:
            with open(os.path.join(root, name), "rb+") as handle:
                os.fsync(handle.fileno())
        _sync_dir(root)


def _when_text(moment):
    try:
        return time.strftime("%d %b %Y %H:%M", time.localtime(moment)).lstrip("0")
    except Exception:
        return ""


def _duration_text(seconds):
    seconds = int(seconds or 0)
    if seconds < 3600:
        return "%dm" % (seconds // 60)
    return "%dh %dm" % (seconds // 3600, (seconds % 3600) // 60)


def _stamp_time(stamp):
    """Seconds since 1970 of a folder stamp (local time); the _n suffix keeps copies of one second in order."""
    base = time.mktime(time.strptime(stamp[:19], "%Y-%m-%d_%H-%M-%S"))
    return base + (int(stamp[20:]) - 1) * 0.001 if len(stamp) > 19 else base


def _clean_label(label):
    if label is None:
        return None
    text = "".join(" " if (ord(ch) < 32 or ord(ch) == 127) else ch for ch in str(label))
    text = " ".join(text.split())[:MAX_LABEL].strip()
    return text or None


def clean_name(name):
    """A reef name as the player typed it, trimmed; None when it breaks the rules (then the default is used).
    Rules: 1 to 24 characters; letters (Latin, accents included), digits, spaces and - ' ! . only."""
    if not isinstance(name, str):
        return None
    text = name.strip()
    if not 1 <= len(text) <= NAME_MAX:
        return None
    for ch in text:
        if not ((ch.isalpha() and ord(ch) < 0x250) or ("0" <= ch <= "9") or ch in NAME_PUNCTUATION):
            return None
    return text


def _default_name(slot):
    return "Reef %d" % slot


def _read_id(path):
    """The installation id (a UUID) in a client-data/.desktop-installation-id file, or None."""
    try:
        with open(path, "r", encoding="ascii") as source:
            return str(uuid.UUID(source.read().strip()))
    except Exception:
        return None


def _uri(path, immutable=False):
    from pathlib import Path
    return Path(os.path.abspath(path)).as_uri() + "?mode=ro" + ("&immutable=1" if immutable else "")


def _has_journal(db_path):
    return any(os.path.exists(db_path + suffix) for suffix in JOURNALS)


def _player(db_path, install_id, immutable=False, timeout=DB_TIMEOUT):
    """The player of this install in a database: uid, name, level, xp, algae, coins, pearls, created. Read only.
    The account is found by the device id (= installation id); else a database with exactly one player counts as his,
    else the one player who owns a reef (the game's device token is not the installation id, and the server keeps a
    fallback account "unknown" without a reef: KL's save 2026-12-11)."""
    sqlite3 = _sqlite()
    connection = sqlite3.connect(_uri(db_path, immutable), uri=True, timeout=timeout)
    try:
        connection.execute("BEGIN")
        connection.execute("SELECT count(*) FROM sqlite_master").fetchone()   # one wait if busy, then one snapshot
        row = None
        if install_id:
            for sql in ("SELECT users.uid, users.name, users.created FROM devices JOIN users ON users.uid = devices.uid "
                        "WHERE devices.udid=?", "SELECT uid, name, created FROM users WHERE udid=?"):
                try:
                    row = connection.execute(sql, (install_id,)).fetchone()
                except sqlite3.OperationalError:
                    row = None
                if row:
                    break
        if not row:
            try:
                rows = connection.execute("SELECT uid, name, created FROM users").fetchall()
                if len(rows) != 1:
                    rows = connection.execute("SELECT users.uid, users.name, users.created FROM users JOIN worlds "
                                              "ON worlds.uid = users.uid").fetchall()
            except sqlite3.OperationalError:
                rows = []
            row = rows[0] if len(rows) == 1 else None
        player = {"uid": None, "name": None, "created": None, "level": None, "xp": None, "algae": None,
                  "coins": None, "pearls": None}
        if not row:
            return player
        player.update(uid=str(row[0]), name=row[1] if isinstance(row[1], str) else None,
                      created=row[2] if isinstance(row[2], int) and not isinstance(row[2], bool) and row[2] > 0 else None)
        found = connection.execute("SELECT world FROM worlds WHERE uid=?", (player["uid"],)).fetchone()
        if found and found[0]:
            status = (json.loads(found[0]) or {}).get("status") or {}
            for key, field in (("level", "level"), ("xp", "xp"), ("algae", "energy"), ("coins", "virtualMoney"),
                               ("pearls", "hardMoney")):
                value = status.get(field)
                player[key] = value if isinstance(value, int) and not isinstance(value, bool) else None
        return player
    finally:
        connection.close()


def _stats(player):
    return {key: player.get(key) for key in ("level", "xp", "algae", "coins", "pearls")}


def _quick_check(db_path):
    sqlite3 = _sqlite()
    connection = sqlite3.connect(_uri(db_path), uri=True, timeout=DB_TIMEOUT)
    try:
        return connection.execute("PRAGMA quick_check").fetchall() == [("ok",)]
    finally:
        connection.close()


def _settle(db_path):
    """Open a database read-write once: SQLite rolls a hot journal back (what the server would do at its next open)."""
    sqlite3 = _sqlite()
    connection = sqlite3.connect(db_path, timeout=DB_TIMEOUT)
    try:
        connection.execute("PRAGMA quick_check").fetchall()
    finally:
        connection.close()


def _snapshot(source, target, deadline):
    """The last committed state of a live database, through SQLite's online backup (one read transaction)."""
    sqlite3 = _sqlite()

    def progress(status, remaining, total):
        if time.monotonic() > deadline:
            raise TimeoutError("the database stayed busy")
    src = sqlite3.connect(_uri(source), uri=True, timeout=DB_TIMEOUT)
    try:
        dst = sqlite3.connect(target)
        try:
            src.backup(dst, pages=-1, progress=progress, sleep=0.05)
        finally:
            dst.close()
    finally:
        src.close()


def _move(source, target):
    os.makedirs(os.path.dirname(target), exist_ok=True)
    _replace(source, target)


def _replace(source, target):
    """os.replace with a few tries: a virus scanner, or any reader (on Windows even a stat), may hold the target."""
    for attempt in range(REPLACE_TRIES):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if attempt == REPLACE_TRIES - 1:
                raise
            time.sleep(0.2)


def _new_temp(home):
    root = os.path.join(home, "backups", TEMP)
    os.makedirs(root, exist_ok=True)
    import tempfile
    return tempfile.mkdtemp(prefix="%d-" % os.getpid(), dir=root)


def _environ():
    return S.env if S.env is not None else os.environ


def _server_part_needs(environ):
    if environ.get("NEMO_LOCAL_FIXES") == "0":
        return []
    return [name for name in NEW_ITEMS if environ.get(name) == "1"]


def _missing_server_part(needs, environ):
    if not needs:
        return []
    if environ.get("NEMO_LOCAL_FIXES") == "0":
        return list(needs)
    missing = [name for name in needs if environ.get(name) != "1"]
    if not missing and getattr(sys, "frozen", False):
        server = os.path.join(os.path.dirname(sys.executable), "server", "nemo_server.py")
        if not os.path.isfile(server):
            missing = list(needs)
    return missing


# ---------------------------------------------------------------- the game (found in the loop's locals)

def _find_game():
    """(runtime, window): the game loop (run_client.launch) keeps them in locals named runtime and graphics."""
    runtime = window = None
    try:
        frame = sys._getframe(1)
    except Exception:
        frame = None
    depth = 0
    while frame is not None and depth < 80 and (runtime is None or window is None):
        try:
            local = frame.f_locals
            candidate = local.get("runtime")
            if runtime is None and candidate is not None and hasattr(candidate, "files") and hasattr(candidate, "network"):
                runtime = candidate
            graphics = local.get("graphics")
            if window is None and graphics is not None and getattr(graphics, "window", None) is not None:
                window = graphics.window
        except Exception:
            pass
        frame = frame.f_back
        depth += 1
    if window is None:
        glfw = sys.modules.get("glfw")
        try:
            window = glfw.get_current_context() if glfw is not None else None
        except Exception:
            window = None
        if not window:
            window = None
    return runtime, window


def _client_writing(runtime):
    """True when the game has one of its own files (client-data, not .cache) open for writing."""
    try:
        for stream in list(runtime.files.streams.values()):
            path = getattr(stream, "path", "")
            if not isinstance(path, str) or not path.startswith("/desktop/data/") or path.startswith("/desktop/data/.cache"):
                continue
            handle = getattr(stream, "file", None)
            if handle is not None and not getattr(handle, "closed", False) and handle.writable():
                return True
    except Exception:
        return False
    return False


def _check_unfinished(home):
    if os.path.exists(os.path.join(_play(home), WORK, "journal.json")):
        _refuse("unfinished", "An earlier change could not be finished, so nothing more can be changed now. "
                              "Ask for help (reports/local-fixes-problems.txt).")


def _check_not_writing(home, runtime, live_journal=True):
    if live_journal and _has_journal(_join(_play(home), DB)):
        _refuse("server writing", "The game is saving right now. Try again in a moment.")
    if runtime is not None and _client_writing(runtime):
        _refuse("game writing", "The game is writing its files. Try again in a moment.")


def _exchange_done(network, start):
    """A request sent after the click has had its answer (the game's queued actions went to the server)."""
    events = getattr(network, "events", None)
    if not isinstance(events, list) or len(events) < start:
        return True
    sent = False
    for event in events[start:]:
        operation = event.get("operation") if isinstance(event, dict) else None
        if operation == "send":
            sent = True
        elif operation == "recv" and sent and (event.get("bytes") or 0) > 0:
            return True
    return False


# ---------------------------------------------------------------- copies

def _copy_live(home, folder, made_by, extra, deadline):
    """A verified copy of the save of the RUNNING game into <folder>/<stamp>: the database through the online
    backup, every other file copied and read back (copy_verified). One more try when a client file changed."""
    backup = _backup()
    play = _play(home)
    live = backup.save_files(play)
    if not any(relative == DB for relative, _ in live):
        _refuse("no save", "There is no game to save yet.")
    os.makedirs(folder, exist_ok=True)
    temp = _new_temp(home)
    try:
        for attempt in (1, 2):
            snap = _join(temp, DB)
            os.makedirs(os.path.dirname(snap), exist_ok=True)
            if os.path.exists(snap):
                os.remove(snap)
            try:
                _snapshot(_join(play, DB), snap, deadline)
            except Exception as error:
                if isinstance(error, TimeoutError) or "locked" in str(error) or "busy" in str(error):
                    _refuse("server busy", "The game is busy saving. Try again in a moment.")
                raise
            if not _quick_check(snap):
                _refuse("database check", "The game's database did not pass its check, so no copy was made.")
            files = [(DB, snap)] + [(relative, path) for relative, path in backup.save_files(play)
                                    if relative != DB and not any(relative == DB + suffix for suffix in JOURNALS)]
            entries, total = backup.survey(files, deadline)
            whole = backup.fingerprint(entries)
            player = _player(snap, _read_id(_join(play, ID_FILE)))
            info_extra = dict(extra, player=_stats(player))
            name = backup._stamp_name(folder, time.time())
            try:
                backup.copy_verified(files, entries, whole, total, folder, name, deadline, made_by=made_by,
                                     extra=info_extra)
                return name, player
            except backup.Stop:
                if attempt == 2:
                    _refuse("changing", "The game kept changing its files. Try again in a moment.")
    finally:
        shutil.rmtree(temp, ignore_errors=True)


def _copy_closed(home, folder, made_by, extra, deadline):
    """A verified raw copy of the save while the game is CLOSED (at exit): exact bytes, a journal pair included."""
    backup = _backup()
    play = _play(home)
    live = backup.save_files(play)
    if not live:
        return None, None
    entries, total = backup.survey(live, deadline)
    whole = backup.fingerprint(entries)
    player = {}
    db = _join(play, DB)
    if os.path.isfile(db) and not _has_journal(db):
        try:
            player = _player(db, _read_id(_join(play, ID_FILE)), immutable=True)
        except Exception:
            player = {}
    os.makedirs(folder, exist_ok=True)
    name = backup._stamp_name(folder, time.time())
    backup.copy_verified(live, entries, whole, total, folder, name, deadline, made_by=made_by,
                         extra=dict(extra, player=_stats(player)))
    return name, player


def _save_extra(kind, label):
    environ = _environ()
    home, slot = _home(), _active_slot()
    return {"kind": kind, "label": label, "time": time.time(), "saves_version": VERSION, "slot": slot,
            "slot_name": _slot_name(home, slot), "server_part": {name: environ.get(name) for name in SERVER_PART + ("NEMO_LOCAL_FIXES",)},
            "needs_server_part": _server_part_needs(environ)}


def _locate(home, name):
    """(folder, info, kind) of a finished copy listed by list_saves(), or Refused."""
    match = NAME.fullmatch(name) if isinstance(name, str) else None
    if not match:
        _refuse("unknown", "That save was not found.")
    kind, stamp = match.groups()
    folder = os.path.join(_folder(home, kind), stamp)
    info = _read_json(os.path.join(folder, _backup().INFO))
    if not isinstance(info, dict) or info.get("made_by") != FOLDERS[kind]:
        _refuse("unknown", "That save was not found.")
    _check_entries(info)
    return folder, info, kind


def _check_entries(info):
    files = info.get("files")
    if not isinstance(files, list) or not files:
        _refuse("incomplete", "This save is incomplete, so it can't be loaded.")
    paths = set()
    for entry in files:
        path = entry.get("path") if isinstance(entry, dict) else None
        if (not isinstance(path, str) or not ENTRY_PATH.fullmatch(path) or ".." in path.split("/")
                or not isinstance(entry.get("size"), int) or not isinstance(entry.get("sha256"), str)):
            _refuse("incomplete", "This save is incomplete, so it can't be loaded.")
        paths.add(path)
    if DB not in paths or ID_FILE not in paths:
        _refuse("incomplete", "This save is incomplete, so it can't be loaded.")
    if sum(entry["size"] for entry in files) > MAX_BYTES:
        _refuse("too big", "This save is too big to load here.")


def _verify_copy(home, folder, info, deadline):
    """Every listed file present with its recorded size and SHA-256; the database passes SQLite's own check.
    Returns (installation id of the copy, its player)."""
    backup = _backup()
    for entry in info["files"]:
        path = _join(folder, entry["path"])
        if not os.path.isfile(path):
            _refuse("incomplete", "This save is incomplete, so it can't be loaded.")
        if backup._hash_file(path, deadline, time.monotonic) != (entry["size"], entry["sha256"]):
            _refuse("damaged", "This save is damaged, so it can't be loaded.")
    if backup.fingerprint(info["files"]) != info.get("fingerprint"):
        _refuse("damaged", "This save is damaged, so it can't be loaded.")
    temp = _new_temp(home)
    try:
        for entry in info["files"]:
            if entry["path"] == DB or any(entry["path"] == DB + suffix for suffix in JOURNALS):
                shutil.copyfile(_join(folder, entry["path"]), os.path.join(temp, entry["path"].split("/")[-1]))
        db = os.path.join(temp, "nemo.db")
        try:
            if _has_journal(db):
                _settle(db)
            good = _quick_check(db)
        except Exception:
            good = False
        if not good:
            _refuse("damaged", "This save is damaged, so it can't be loaded.")
        copy_id = _read_id(_join(folder, ID_FILE))
        return copy_id, _player(db, copy_id)
    finally:
        shutil.rmtree(temp, ignore_errors=True)


def _check_same_reef(home, folder, info, kind, deadline):
    """All checks of a copy that is to replace the current reef. Returns its player."""
    copy_id, player = _verify_copy(home, folder, info, deadline)
    play = _play(home)
    live_id = _read_id(_join(play, ID_FILE))
    if live_id is None or not os.path.isfile(_join(play, DB)):
        _refuse("no current game", "Play the game once before loading a save.")
    if copy_id != live_id:
        _refuse("other install", "This save is from another install of the game, so it can't be loaded here.")
    if player.get("uid") is None:
        _refuse("no player", "This save's player could not be found, so it can't be loaded.")
    try:
        live = _player(_join(play, DB), live_id)
    except Exception:
        _refuse("server busy", "The game is busy saving. Try again in a moment.")
    if live.get("uid") is None:
        _refuse("no player", "Play this reef once (choose a name) before loading a save into it.")
    if live["uid"] != player["uid"]:
        if info.get("slot") in SLOTS and info["slot"] != _active_slot():
            _refuse("other reef", "This save belongs to another reef (saved in slot %d). Switch to that reef first, "
                                  "then load it." % info["slot"])
        _refuse("other player", "This save belongs to another player, so it can't be loaded here.")
    needs = info.get("needs_server_part") if kind != "auto" else None
    if not isinstance(needs, list):
        needs = list(NEW_ITEMS)          # unknown: the reef may own the update's new items
    if _missing_server_part(needs, _environ()):
        _refuse("server part", "This save needs the update's server part. Start the game from the menu (1, 2 or 3), "
                               "then load it.")
    return player


# ---------------------------------------------------------------- the swap (game closed)

def _install(home, folder, info, tag, deadline):
    """Put the files of a verified copy into work/play: staged in work/play/.nemo-load/new-<tag> and checked, a hot
    journal pair settled there, live files the copy does not have moved out first (journal files before anything
    else), then each file moved into place (server-data first) and everything checked again on disk."""
    backup = _backup()
    play = _play(home)
    work = os.path.join(play, WORK)
    staged_root = os.path.join(work, "new-" + tag)
    shutil.rmtree(staged_root, ignore_errors=True)
    for entry in info["files"]:
        target = _join(staged_root, entry["path"])
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.copyfile(_join(folder, entry["path"]), target)
        if backup._hash_file(target, deadline, time.monotonic) != (entry["size"], entry["sha256"]):
            raise backup.Stop("the copy changed (%s)" % entry["path"])
    _sync_tree(staged_root)
    staged_db = _join(staged_root, DB)
    if os.path.isfile(staged_db):
        if _has_journal(staged_db):
            _settle(staged_db)
        if not _quick_check(staged_db):
            raise backup.Stop("the copy's database did not pass its check")
    staged = backup.save_files(staged_root)
    entries, _ = backup.survey(staged, deadline)
    wanted = {entry["path"] for entry in entries}
    holding = os.path.join(work, "old-" + tag)
    extras = [(relative, path) for relative, path in backup.save_files(play) if relative not in wanted]
    extras.sort(key=lambda item: (not item[0].endswith(JOURNALS), item[0]))
    for relative, path in extras:
        _move(path, _join(holding, relative))
    for relative, path in sorted(staged, key=lambda item: (not item[0].startswith("server-data/"), item[0])):
        _move(path, _join(play, relative))
    after, _ = backup.survey(backup.save_files(play), deadline)
    if sorted((e["path"], e["size"], e["sha256"]) for e in after) != sorted(
            (e["path"], e["size"], e["sha256"]) for e in entries):
        raise backup.Stop("the files on disk are not the copy's after the swap")
    return entries


def _clear_for_new(home, deadline):
    """New game: move the save files out of work/play except the installation id (and .cache, logs): the server makes
    a new database at its start and the game asks for a name, as on a first start."""
    backup = _backup()
    play = _play(home)
    holding = os.path.join(play, WORK, "old-new")
    files = [(relative, path) for relative, path in backup.save_files(play) if relative != ID_FILE]
    files.sort(key=lambda item: (not item[0].endswith(JOURNALS), item[0]))
    for relative, path in files:
        _move(path, _join(holding, relative))
    left = [relative for relative, _ in backup.save_files(play)]
    if left != [ID_FILE]:
        raise backup.Stop("work/play still holds %s" % ", ".join(left))


def _swap(home, pending, rollback=True):
    """At exit, game and server closed: copy of the current reef, then the change, with a journal. Returns a result."""
    backup = _backup()
    deadline = time.monotonic() + SWAP_SECONDS
    play = _play(home)
    work = os.path.join(play, WORK)
    action = pending["action"]
    if os.path.isdir(work):
        if os.path.exists(os.path.join(work, "journal.json")):
            raise backup.Stop("an earlier change is not finished")
        shutil.rmtree(work)
    if action in ("load", "slot"):
        folder, info = pending["folder"], _read_json(os.path.join(pending["folder"], backup.INFO))
        if not isinstance(info, dict) or info.get("fingerprint") != pending["fingerprint"]:
            raise backup.Stop("the chosen copy changed after it was chosen")
        _check_entries(info)
        _verify_copy(home, folder, info, deadline)
    os.makedirs(work)
    # the current reef first: a before-load copy, or (slots) the active slot's parked copy
    if action == "load":
        keep_folder, keep_made_by = _folder(home, "before-load"), MADE_BY_BEFORE_LOAD
        extra = dict(_save_extra("before-load", 'Before loading "%s"' % pending["label"]), before_loading=pending["name"])
    else:
        keep_folder, keep_made_by = _slot_folder(home, pending["from_slot"]), MADE_BY_SLOT
        extra = dict(_save_extra("slot", None), slot=pending["from_slot"])
    kept, _ = _copy_closed(home, keep_folder, keep_made_by, extra, deadline)
    if kept:
        _sync_tree(os.path.join(keep_folder, kept))
    live_db = _join(play, DB)
    if os.path.isfile(live_db) and _has_journal(live_db):
        _settle(live_db)
    slots_before = _read_json(_slots_file(home))
    marker_before = _read_json(os.path.join(play, SLOT_MARKER))
    _write_json(os.path.join(work, "journal.json"), {"state": "swapping", "action": action, "time": time.time(),
                                                     "keep_folder": keep_folder, "kept": kept,
                                                     "slots_before": slots_before, "marker_before": marker_before})
    try:
        if action == "new":
            _clear_for_new(home, deadline)
        else:
            _install(home, pending["folder"], info, "chosen", deadline)
        if action in ("slot", "new"):
            _set_active(home, pending["slot"], new=(action == "new"), name=pending.get("name"),
                        parked=(pending["from_slot"], kept))
    except BaseException as error:
        if not rollback:
            raise
        why = str(error) or type(error).__name__
        slots_back = action not in ("slot", "new") or _put_slots_back(home, slots_before, marker_before)
        if kept and _put_back(home, keep_folder, kept):
            if not slots_back:
                _problem(home, "a change at exit failed (%s); the reef was put back but the slot list was not" % why)
                try:
                    _write_json(os.path.join(work, "journal.json"), {"state": "repair-failed", "time": time.time()})
                except Exception:
                    pass
                return {"ok": False, "message": "That did not work. Your reef is safe, but the list of reefs could "
                                                "not be put back, so nothing more can be changed for now. Ask for "
                                                "help (reports/local-fixes-problems.txt)."}
            shutil.rmtree(work, ignore_errors=True)
            return {"ok": False, "message": "That did not work (%s), so your game was put back as it was." % why}
        _problem(home, "a change at exit failed and the copy could not be put back: %s" % why)
        return {"ok": False, "message": "That did not work and your game could not be put back by itself. Start the "
                                        "game again: it tries once more."}
    _write_json(os.path.join(work, "journal.json"), {"state": "done", "time": time.time()})
    shutil.rmtree(work, ignore_errors=True)
    try:
        backup.prune(keep_folder, keep=backup.KEEP, made_by=keep_made_by, protect=kept)
    except Exception as error:
        _note("old automatic copies were not pruned: %s" % type(error).__name__)
    if action == "load":
        return {"ok": True, "message": 'Loaded "%s". To undo it, load "Before loading %s" from the list.'
                                       % (pending["label"], pending["label"]), "kept": kept}
    if action == "new":
        return {"ok": True, "message": "Slot %d: a new reef. Choose a name to start." % pending["slot"]}
    return {"ok": True, "message": "Now playing slot %d." % pending["slot"]}


def _put_back(home, keep_folder, kept):
    """Restore the copy made just before a change (no new copy). True when work/play holds it again."""
    try:
        backup = _backup()
        folder = os.path.join(keep_folder, kept)
        info = _read_json(os.path.join(folder, backup.INFO))
        _install(home, folder, info, "back", time.monotonic() + SWAP_SECONDS)
        return True
    except Exception as error:
        _problem(home, "putting the copy back failed: %s: %s" % (type(error).__name__, error))
        return False


def _recover(home):
    """At start: a change cut off half-way (power cut) is undone from the copy named in the journal."""
    work = os.path.join(_play(home), WORK)
    if not os.path.isdir(work):
        return None
    journal_path = os.path.join(work, "journal.json")
    journal = _read_json(journal_path)
    if os.path.exists(journal_path) and not (isinstance(journal, dict) and journal.get("state") == "swapping"):
        if isinstance(journal, dict) and journal.get("state") == "done":
            shutil.rmtree(work, ignore_errors=True)
            return "cleaned"
        _problem(home, "work/play/%s holds an unreadable or failed change journal; it was left for a person to check" % WORK)
        return "failed"
    if isinstance(journal, dict) and journal.get("state") == "swapping":
        kept, keep_folder = journal.get("kept"), journal.get("keep_folder")
        allowed = {os.path.normcase(os.path.abspath(path)) for path in
                   [_folder(home, "before-load")] + [_slot_folder(home, slot) for slot in SLOTS]}
        if (isinstance(kept, str) and STAMP_ONLY.fullmatch(kept) and isinstance(keep_folder, str)
                and os.path.normcase(os.path.abspath(keep_folder)) in allowed and _put_back(home, keep_folder, kept)
                and (journal.get("action") not in ("slot", "new")
                     or _put_slots_back(home, journal.get("slots_before"), journal.get("marker_before")))):
            shutil.rmtree(work, ignore_errors=True)
            _write_last(home, {"ok": False, "message": "The last change was cut off, so your game was put back as it was."})
            return "put back"
        _problem(home, "a change was cut off and could not be undone; work/play/%s was left as it is" % WORK)
        try:
            _write_json(journal_path, dict(journal, state="repair-failed"))
        except Exception:
            pass
        _write_last(home, {"ok": False, "message": "An earlier change was cut off and could not be put back by itself. "
                                                   "Nothing more was changed. Ask for help before loading or switching."})
        return "failed"
    shutil.rmtree(work, ignore_errors=True)       # staging only: nothing had been moved
    return "cleaned"


def _write_last(home, result):
    try:
        _write_json(os.path.join(home, LAST_FILE), {"time": time.time(), "ok": bool(result.get("ok")),
                                                    "message": str(result.get("message"))})
    except Exception:
        pass


def _read_last(home):
    path = os.path.join(home, LAST_FILE)
    data = _read_json(path)
    try:
        if os.path.exists(path):
            os.remove(path)
    except Exception:
        pass
    return str(data["message"]) if isinstance(data, dict) and data.get("message") else None


# ---------------------------------------------------------------- slots bookkeeping

def _slots_file(home):
    return os.path.join(home, "slots", "slots.json")


def _slots_data(home, strict=False):
    """slots.json; if it is missing, rebuilt from the marker beside the reef. strict: refuse when it is damaged."""
    path = _slots_file(home)
    data = _read_json(path)
    if isinstance(data, dict) and data.get("active") in SLOTS and isinstance(data.get("slots"), dict):
        return data
    if strict and os.path.exists(path):
        _refuse("slot list", "The reef slot list is damaged, so slots can't be changed now.")
    marker = _read_json(os.path.join(_play(home), SLOT_MARKER))
    data = {"version": 1, "active": 1, "slots": {}}
    if isinstance(marker, dict) and marker.get("slot") in SLOTS:
        data["active"] = marker["slot"]
        if clean_name(marker.get("name")):
            data["slots"][str(marker["slot"])] = {"name": clean_name(marker.get("name"))}
        currents = marker.get("currents") if isinstance(marker.get("currents"), dict) else {}
        for slot in SLOTS:
            if isinstance(currents.get(str(slot)), str) and STAMP_ONLY.fullmatch(currents[str(slot)]):
                data["slots"].setdefault(str(slot), {})["current"] = currents[str(slot)]
    return data


def _write_slots(home, data):
    _write_json(_slots_file(home), data)
    active = data["active"]
    record = data["slots"].get(str(active)) or {}
    currents = {number: item["current"] for number, item in data["slots"].items()
                if isinstance(item, dict) and isinstance(item.get("current"), str)}
    _write_json(os.path.join(_play(home), SLOT_MARKER), {"slot": active, "name": record.get("name"),
                                                          "currents": currents})
    S.reef_name = _active_name(data)


def _active_name(data):
    record = data["slots"].get(str(data["active"]))
    return (clean_name(record.get("name")) if isinstance(record, dict) else None) or _default_name(data["active"])


def _slot_name(home, slot, data=None):
    """The slot's display name: slots.json, else the newest copy that recorded it, else "Reef n"."""
    data = data if data is not None else _slots_data(home)
    record = data["slots"].get(str(slot))
    if isinstance(record, dict) and clean_name(record.get("name")):
        return clean_name(record["name"])
    candidates = []
    try:
        for name in _parked(home, slot):
            candidates.append(os.path.join(_slot_folder(home, slot), name))
        for kind in ("manual", "before-load"):
            folder = _folder(home, kind)
            for name in os.listdir(folder) if os.path.isdir(folder) else []:
                candidates.append(os.path.join(folder, name))
    except Exception:
        pass
    best = None
    for folder in candidates:
        info = _read_json(os.path.join(folder, "backup_info.json"))
        if (isinstance(info, dict) and info.get("slot") == slot and clean_name(info.get("slot_name"))
                and isinstance(info.get("time"), (int, float)) and (best is None or info["time"] > best[0])):
            best = (info["time"], clean_name(info["slot_name"]))
    return best[1] if best else _default_name(slot)


def _active_slot():
    try:
        return _slots_data(_home())["active"]
    except Exception:
        return 1


def _set_active(home, slot, new=False, name=None, parked=None):
    data = _slots_data(home)
    _add_play_time(data)
    if parked and parked[1]:
        data["slots"].setdefault(str(parked[0]), {})["current"] = parked[1]
    for number in SLOTS:                     # names found only in copies are written down while we are here
        if (number == data["active"] or _parked(home, number)) and not (data["slots"].get(str(number)) or {}).get("name"):
            data["slots"].setdefault(str(number), {})["name"] = _slot_name(home, number, data)
    data["active"] = slot
    record = data["slots"].setdefault(str(slot), {})
    if new:
        data["slots"][str(slot)] = record = {"created": time.time(), "play_seconds": 0,
                                             "name": clean_name(name) or _default_name(slot)}
    record.setdefault("play_seconds", 0)
    _write_slots(home, data)


def _put_slots_back(home, before, marker):
    """slots.json and the marker as they were before a change that did not finish (no file then = no file now).
    True when both are back."""
    try:
        for path, data in ((_slots_file(home), before), (os.path.join(_play(home), SLOT_MARKER), marker)):
            if isinstance(data, dict):
                _write_json(path, data)
            elif os.path.exists(path):
                os.remove(path)
        return True
    except Exception as error:
        _problem(home, "slots.json could not be put back: %s" % error)
        return False


def _add_play_time(data):
    """Adds this session's play time (since start or the last addition) to the active slot's record."""
    if S.session_start is None:
        return
    now = time.monotonic()
    record = data["slots"].setdefault(str(data["active"]), {})
    record["play_seconds"] = int(record.get("play_seconds") or 0) + max(0, int(now - S.session_start))
    S.session_start = now


def _parked(home, slot, data=None):
    """Names of the finished parked copies of a slot, oldest first; the copy slots.json records as the slot's own is
    last whatever the clock said when the others were stamped."""
    backup = _backup()
    folder = _slot_folder(home, slot)
    try:
        names = os.listdir(folder)
    except OSError:
        return []
    found = []
    for name in names:
        if backup.ours(folder, name, MADE_BY_SLOT):
            info = _read_json(os.path.join(folder, name, backup.INFO)) or {}
            if any(isinstance(e, dict) and e.get("path") == DB for e in info.get("files") or []):
                moment = info.get("time") if isinstance(info.get("time"), (int, float)) else _stamp_time(name)
                found.append((moment, backup._order(name), name))
    names = [name for _, _, name in sorted(found)]
    record = (data if data is not None else _slots_data(home))["slots"].get(str(slot))
    current = record.get("current") if isinstance(record, dict) else None
    if current in names:
        names.remove(current)
        names.append(current)
    return names


def _record_play_time_at_exit():
    try:
        if S.state != "on" or S.session_start is None:
            return
        home = _home()
        data = _slots_data(home)
        _add_play_time(data)
        _write_slots(home, data)
    except Exception:
        pass


# ---------------------------------------------------------------- restart

def _command():
    if S.command is not None:
        return list(S.command)
    executable = S.executable or sys.executable
    argv = list(S.argv if S.argv is not None else sys.argv)
    if getattr(sys, "frozen", False):
        return [executable] + argv[1:]
    if S.orig_argv:
        return [executable] + list(S.orig_argv[1:])
    return [executable] + argv


def _launch_env():
    env = dict(_environ())
    for key in list(env):
        if key.startswith("_PYI_") or key == "_MEIPASS2":
            del env[key]
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    env[AFTER_PID] = str(os.getpid())
    if sys.platform.startswith("linux") and getattr(sys, "frozen", False):
        original = env.pop("LD_LIBRARY_PATH_ORIG", None)
        if original is not None:
            env["LD_LIBRARY_PATH"] = original
        else:
            env.pop("LD_LIBRARY_PATH", None)
    return env


def _relaunch():
    import subprocess
    command = _command()
    cwd = S.cwd if S.cwd and os.path.isdir(S.cwd) else (os.path.dirname(command[0]) or None)
    options = {"env": _launch_env(), "cwd": cwd, "stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL,
               "stderr": subprocess.DEVNULL, "close_fds": True}
    if sys.platform == "win32":
        options["creationflags"] = 0x00000008 | 0x00000200      # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    else:
        options["start_new_session"] = True
    return subprocess.Popen(command, **options).pid


def _wait_for_old(pid, seconds):
    """'gone' once the process that restarted us has ended (its server was stopped before), else 'still running'."""
    if pid <= 0 or pid == os.getpid():
        return "gone"
    if sys.platform == "win32":
        import ctypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.restype = ctypes.c_void_p
        kernel.OpenProcess.argtypes = (ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32)
        kernel.WaitForSingleObject.restype = ctypes.c_uint32
        kernel.WaitForSingleObject.argtypes = (ctypes.c_void_p, ctypes.c_uint32)
        kernel.CloseHandle.argtypes = (ctypes.c_void_p,)
        handle = kernel.OpenProcess(0x00100000, 0, pid)          # SYNCHRONIZE
        if not handle:
            return "gone"
        try:
            return "gone" if kernel.WaitForSingleObject(handle, int(seconds * 1000)) == 0 else "still running"
        finally:
            kernel.CloseHandle(handle)
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return "gone"
        except PermissionError:
            pass
        try:
            with open("/proc/%d/stat" % pid, "r") as source:
                if source.read().rsplit(")", 1)[1].split()[0] == "Z":
                    return "gone"
        except Exception:
            pass
        time.sleep(0.1)
    return "still running"


def _close_later(window, network, start):
    """Thread: wait for the game's next exchange with its server (max FLUSH_SECONDS), then close the window."""
    try:
        if network is None:
            S.flush = "no runtime"
        else:
            deadline = time.monotonic() + FLUSH_SECONDS
            while time.monotonic() < deadline and S.restart_pending and not _exchange_done(network, start):
                time.sleep(POLL_SECONDS)
            S.flush = "exchange" if _exchange_done(network, start) else "timeout"
        if S.restart_pending:
            sys.modules["glfw"].set_window_should_close(window, True)
    except Exception as error:
        S.counters["errors"] += 1
        _note("the window could not be closed: %s: %s" % (type(error).__name__, error))


def _begin_restart(runtime, window, pending):
    glfw = sys.modules.get("glfw")
    if window is None or glfw is None or not hasattr(glfw, "set_window_should_close"):
        _refuse("not running", "Restart works only while the game is running.")
    command = _command()
    if not command or not os.path.exists(command[0]):
        _refuse("no program", "The game's program was not found, so it cannot restart.")
    if not S.atexit_registered:
        atexit.register(_at_exit)
        S.atexit_registered = True
    S.pending = pending
    S.restart_pending = True
    S.exit_done = False
    network = getattr(runtime, "network", None) if runtime is not None else None
    events = getattr(network, "events", None)
    start = len(events) if isinstance(events, list) else 0
    S.close_thread = threading.Thread(target=_close_later, args=(window, network, start), name="nemo-saves-close",
                                      daemon=True)
    S.close_thread.start()


def _at_exit():
    """After play.py has stopped the server and the client has closed its files: do the change, start the game."""
    if not S.restart_pending or S.exit_done:
        return
    S.exit_done = True
    try:
        home = _home()
    except Exception:
        return
    try:
        if S.pending is not None:
            try:
                result = _swap(home, S.pending)
            except Exception as error:
                result = {"ok": False, "message": "That did not work (%s); your game is as it was." % (
                    str(error) or type(error).__name__)}
            S.exit_result = result
            _write_last(home, result)
        else:
            _record_play_time_at_exit()
    except Exception as error:
        _problem(home, "at exit: %s: %s" % (type(error).__name__, error))
    try:
        _relaunch()
    except Exception as error:
        _problem(home, "the game could not be started again: %s: %s" % (type(error).__name__, error))
        previous = S.exit_result.get("message") + " " if isinstance(S.exit_result, dict) else ""
        _write_last(home, {"ok": False, "message": previous + "The game did not start again by itself: start it as usual."})


# ---------------------------------------------------------------- the API

def available():
    """(True, "Ready.") when save, load, slots and restart can be used now; else (False, plain reason)."""
    try:
        if os.environ.get(SWITCH) != "1":
            return False, "Saving from the settings is switched off."
        if not S.applied or S.state != "on":
            return False, "The save tools did not start with the game."
        backup = _backup()
        code_cv, code_pr = backup.copy_verified.__code__, backup.prune.__code__
        if ("extra" not in code_cv.co_varnames[:code_cv.co_argcount + code_cv.co_kwonlyargcount]
                or "made_by" not in code_pr.co_varnames[:code_pr.co_argcount + code_pr.co_kwonlyargcount]):
            return False, "The save tools need the newer automatic backup part."
        if not (sys.platform == "win32" or sys.platform.startswith("linux")):
            return False, "Not available on this kind of PC."
        _home()
        return True, "Ready."
    except Exception as error:
        return False, "The save tools are not available (%s)." % type(error).__name__


def _guarded(action, failure):
    """Run one API action: switch and start checked, one at a time, never raises."""
    ok, reason = available()
    if not ok:
        return failure(reason)
    if S.restart_pending:
        return failure("The game is restarting. Try again after it opens.")
    if not S.lock.acquire(blocking=False):
        S.refused["busy"] = S.refused.get("busy", 0) + 1
        return failure("Busy with another save. Try again in a moment.")
    try:
        return action()
    except Refused as refusal:
        return failure(str(refusal))
    except Exception as error:
        S.counters["errors"] += 1
        _note("%s: %s" % (type(error).__name__, error))
        try:
            _problem(_home(), "%s: %s" % (type(error).__name__, error))
        except Exception:
            pass
        return failure("That did not work (%s)." % type(error).__name__)
    finally:
        S.lock.release()


def save_now(label=None):
    """(ok, message, name): a named copy of the current reef in backups/manual. name is for load_save()."""
    runtime, _ = _find_game()

    def action():
        home = _home()
        _check_not_writing(home, runtime, live_journal=False)
        text = _clean_label(label)
        name, player = _copy_live(home, _folder(home, "manual"), MADE_BY, _save_extra("manual", text),
                                  time.monotonic() + SAVE_SECONDS)
        S.counters["saves_made"] += 1
        return True, ('Saved as "%s".' % text) if text else "Game saved.", "manual/" + name
    return _guarded(action, lambda reason: (False, reason, None))


def list_saves():
    """[dict] of every loadable copy, newest first (see API.md). [] when off or on any error."""
    try:
        if not available()[0]:
            return []
        home = _home()
        backup = _backup()
        live_id = _read_id(_join(_play(home), ID_FILE))
        found = []
        for kind, made_by in FOLDERS.items():
            folder = _folder(home, kind)
            try:
                names = os.listdir(folder)
            except OSError:
                continue
            for stamp in names:
                if backup.STAMP.fullmatch(stamp):
                    entry = _entry(kind, os.path.join(folder, stamp), stamp, made_by, live_id)
                    if entry is not None:
                        found.append(entry)
        found.sort(key=lambda entry: (-entry["time"], KIND_ORDER[entry["kind"]], entry["name"]))
        return found
    except Exception as error:
        _note("list_saves: %s: %s" % (type(error).__name__, error))
        return []


_PLAYER_CACHE = {}


def _copy_stats(path, files):
    """The five numbers of a copy (folder `path`), read from its own database, cached per file and change time."""
    db = os.path.join(path, "server-data", "nemo.db")
    try:
        state = os.stat(db)
    except OSError:
        return {}
    key = (db, state.st_mtime_ns, state.st_size)
    if key not in _PLAYER_CACHE:
        journal = any(isinstance(e, dict) and str(e.get("path", "")).startswith(DB + "-") for e in files)
        try:
            _PLAYER_CACHE[key] = (_stats(_player(db, _read_id(_join(path, ID_FILE)), immutable=True,
                                                 timeout=CARD_TIMEOUT))
                                  if not journal and state.st_size < 64 * 1024 * 1024 else {})
        except Exception:
            _PLAYER_CACHE[key] = {}
    return _PLAYER_CACHE[key]


def _stored_stats(info):
    """The numbers an info file keeps, or None when it has none (entries made before 2026-12-11 kept all None)."""
    player = info.get("player")
    return player if isinstance(player, dict) and any(player.get(key) is not None for key in _stats({})) else None


def _entry(kind, path, stamp, made_by, live_id):
    info = _read_json(os.path.join(path, "backup_info.json"))
    if not isinstance(info, dict) or info.get("made_by") != made_by or not isinstance(info.get("files"), list):
        return None
    player = _stored_stats(info)
    if player is None:
        player = _copy_stats(path, info["files"])
    copy_id = _read_id(_join(path, ID_FILE))
    needs = info.get("needs_server_part") if kind != "auto" else None
    moment = _stamp_time(stamp)
    return {"name": kind + "/" + stamp, "kind": kind, "kind_text": KIND_TEXT[kind],
            "label": _clean_label(info.get("label")) if kind != "auto" else None,
            "time": moment, "time_text": _when_text(moment),
            "size": info.get("bytes") if isinstance(info.get("bytes"), int) else 0,
            "level": player.get("level"), "coins": player.get("coins"), "pearls": player.get("pearls"),
            "slot": info.get("slot") if info.get("slot") in SLOTS else None,
            "this_player": (copy_id == live_id) if copy_id and live_id else None,
            "needs_server_part": list(needs) if isinstance(needs, list) else list(NEW_ITEMS)}


def load_save(name):
    """(ok, message). Checks the copy, then restarts the game; the copy replaces the reef after the game closed."""
    runtime, window = _find_game()

    def action():
        home = _home()
        folder, info, kind = _locate(home, name)
        _check_unfinished(home)
        _check_not_writing(home, runtime)
        player = _check_same_reef(home, folder, info, kind, time.monotonic() + CHECK_SECONDS)
        label = _clean_label(info.get("label")) or "%s, %s" % (KIND_TEXT[kind], _when_text(_stamp_time(name.split("/")[1])))
        _check_not_writing(home, runtime)
        _begin_restart(runtime, window, {"action": "load", "name": name, "folder": folder, "label": label,
                                         "fingerprint": info.get("fingerprint")})
        S.counters["loads_requested"] += 1
        return True, 'Loading "%s". The game will close and open again in a few seconds.' % label
    return _guarded(action, lambda reason: (False, reason))


def restart_game():
    """(ok, message). The game closes the normal way (after its next server exchange) and starts again."""
    runtime, window = _find_game()

    def action():
        home = _home()
        _check_not_writing(home, runtime)
        _begin_restart(runtime, window, None)
        S.counters["restarts_requested"] += 1
        return True, "Restarting. The game will close and open again in a few seconds."
    return _guarded(action, lambda reason: (False, reason))


def list_slots():
    """[dict] x 3, one per reef slot (see API.md). [] when off or on any error."""
    try:
        if not available()[0]:
            return []
        home = _home()
        data = _slots_data(home)
        active = data["active"]
        play = _play(home)
        cards = []
        for slot in SLOTS:
            record = data["slots"].get(str(slot)) if isinstance(data["slots"].get(str(slot)), dict) else {}
            card = {"slot": slot, "active": slot == active, "used": False, "name": None, "player_name": None,
                    "level": None, "xp": None,
                    "algae": None, "coins": None, "sand_dollars": None, "pearls": None, "play_seconds": None,
                    "play_text": None,
                    "saved": None, "saved_text": None, "created": None, "created_text": None,
                    "needs_server_part": []}
            if slot == active:
                db = _join(play, DB)
                source = db if os.path.isfile(db) else None
                saved = os.path.getmtime(db) if source else None
                card["needs_server_part"] = _server_part_needs(_environ())
                immutable = False
            else:
                parked = _parked(home, slot)
                source = _join(os.path.join(_slot_folder(home, slot), parked[-1]), DB) if parked else None
                saved = _stamp_time(parked[-1]) if parked else None
                if parked:
                    info = _read_json(os.path.join(_slot_folder(home, slot), parked[-1], "backup_info.json")) or {}
                    needs = info.get("needs_server_part")
                    card["needs_server_part"] = list(needs) if isinstance(needs, list) else list(NEW_ITEMS)
                immutable = True
            if source is not None or slot == active:
                card["used"] = True
                player = {}
                if source is not None:
                    try:
                        folder = os.path.dirname(os.path.dirname(source))
                        player = _player(source, _read_id(_join(folder, ID_FILE)),
                                         immutable=immutable and not _has_journal(source), timeout=CARD_TIMEOUT)
                    except Exception:
                        player = {}
                for key in ("level", "xp", "algae", "coins", "pearls"):
                    card[key] = player.get(key)
                card["player_name"] = player.get("name")
                card["name"] = _slot_name(home, slot, data)
                card["sand_dollars"] = card["coins"]
                created = player.get("created") or record.get("created")
                card["created"] = created if isinstance(created, (int, float)) else None
                card["saved"] = saved
                seconds = int(record.get("play_seconds") or 0)
                if slot == active and S.session_start is not None:
                    seconds += max(0, int(time.monotonic() - S.session_start))
                card["play_seconds"] = seconds
                card["play_text"] = _duration_text(seconds)
                card["saved_text"] = _when_text(saved) if saved else None
                card["created_text"] = _when_text(card["created"]) if card["created"] else None
            cards.append(card)
        return cards
    except Exception as error:
        _note("list_slots: %s: %s" % (type(error).__name__, error))
        return []


def _slot_number(slot):
    if isinstance(slot, bool) or not isinstance(slot, int) or slot not in SLOTS:
        _refuse("unknown slot", "There is no such slot.")
    return slot


def play_slot(slot):
    """(ok, message). Park the reef being played in its slot, then restart into the chosen used slot."""
    runtime, window = _find_game()

    def action():
        home = _home()
        number = _slot_number(slot)
        _check_unfinished(home)
        active = _slots_data(home, strict=True)["active"]
        if number == active:
            _refuse("same slot", "You are playing this reef now.")
        parked = _parked(home, number)
        if not parked:
            _refuse("empty slot", "This slot is empty. Use New Game to start a reef there.")
        folder = os.path.join(_slot_folder(home, number), parked[-1])
        info = _read_json(os.path.join(folder, _backup().INFO))
        if not isinstance(info, dict):
            _refuse("damaged", "This slot's reef is damaged, so it can't be played.")
        _check_entries(info)
        _check_not_writing(home, runtime)
        copy_id, player = _verify_copy(home, folder, info, time.monotonic() + CHECK_SECONDS)
        if copy_id != _read_id(_join(_play(home), ID_FILE)):
            _refuse("other install", "This slot is from another install of the game.")
        needs = info.get("needs_server_part")
        if _missing_server_part(needs if isinstance(needs, list) else list(NEW_ITEMS), _environ()):
            _refuse("server part", "This reef needs the update's server part. Start the game from the menu (1, 2 or 3).")
        _begin_restart(runtime, window, {"action": "slot", "slot": number, "from_slot": active, "folder": folder,
                                         "fingerprint": info.get("fingerprint")})
        S.counters["slot_switches_requested"] += 1
        return True, "Switching to slot %d. The game will close and open again in a few seconds." % number
    return _guarded(action, lambda reason: (False, reason))


def new_game(slot, name=None):
    """(ok, message). Park the reef being played in its slot, then restart into a new reef in an EMPTY slot.
    name: the reef's display name (clean_name rules); empty or bad means "Reef <slot>", never a refusal."""
    runtime, window = _find_game()

    def action():
        home = _home()
        number = _slot_number(slot)
        _check_unfinished(home)
        _slots_data(home, strict=True)
        if number == _active_slot() or _parked(home, number):
            _refuse("slot used", "This slot already has a reef. Choose an empty slot.")
        play = _play(home)
        if _read_id(_join(play, ID_FILE)) is None:
            _refuse("no current game", "Play the game once before starting a new reef.")
        _check_not_writing(home, runtime)
        text = clean_name(name) or _default_name(number)
        _begin_restart(runtime, window, {"action": "new", "slot": number, "from_slot": _active_slot(), "name": text})
        S.counters["new_games_requested"] += 1
        return True, ('Starting a new reef "%s" in slot %d. The game will close and open again in a few seconds.'
                      % (text, number))
    return _guarded(action, lambda reason: (False, reason))


def rename_slot(slot, name):
    """(ok, message). A new display name for a used slot, stored at once (no restart). Bad name = "Reef <slot>"."""
    def action():
        home = _home()
        number = _slot_number(slot)
        data = _slots_data(home, strict=True)
        if number != data["active"] and not _parked(home, number):
            _refuse("empty slot", "This slot is empty.")
        text = clean_name(name) or _default_name(number)
        data["slots"].setdefault(str(number), {})["name"] = text
        _write_slots(home, data)
        S.counters["renames"] += 1
        return True, 'Slot %d is now called "%s".' % (number, text)
    return _guarded(action, lambda reason: (False, reason))


def _deleted_root(home):
    return os.path.join(home, "backups", "deleted")


def _tree(folder, deadline):
    """{relative path: (size, sha256)} of every file below a folder."""
    backup = _backup()
    found = {}
    for root, _, names in os.walk(folder):
        for name in names:
            path = os.path.join(root, name)
            found[os.path.relpath(path, folder).replace(os.sep, "/")] = backup._hash_file(path, deadline, time.monotonic)
    return found


def _sizes(folder):
    """{relative path: size} of every file below a folder: enough to check a rename on one disk."""
    found = {}
    for root, _, names in os.walk(folder):
        for name in names:
            path = os.path.join(root, name)
            found[os.path.relpath(path, folder).replace(os.sep, "/")] = os.path.getsize(path)
    return found


def _move_dir(source, target):
    os.replace(source, target)


def _ours_deleted(root, name):
    """(info) of a finished deleted reef this file made, else None."""
    if not DELETED_ID.fullmatch(name):
        return None
    info = _read_json(os.path.join(root, name, DELETED_INFO))
    if (isinstance(info, dict) and info.get("made_by") == MADE_BY_DELETED and info.get("id") == name
            and isinstance(info.get("time"), (int, float)) and os.path.isdir(os.path.join(root, name, "reef"))):
        return info
    return None


def _prune_deleted(home):
    """Keep the newest KEEP_DELETED deleted reefs and every one younger than KEEP_DELETED_DAYS; ours only."""
    root = _deleted_root(home)
    ours = sorted(((info["time"], name) for name in os.listdir(root)
                   for info in [_ours_deleted(root, name)] if info is not None), reverse=True)
    removed = 0
    for position, (moment, name) in enumerate(ours):
        if position >= KEEP_DELETED and time.time() - moment > KEEP_DELETED_DAYS * 86400:
            shutil.rmtree(os.path.join(root, name))
            removed += 1
    return removed


def delete_slot(slot):
    """(ok, message). Moves a parked slot's reef (all its copies) into backups/deleted/<stamp>_slot<n>, checks the
    move, then the slot is empty. Never the reef being played. Undo with restore_deleted()."""
    runtime, _ = _find_game()

    def action():
        home = _home()
        number = _slot_number(slot)
        _check_unfinished(home)
        data = _slots_data(home, strict=True)
        if number == data["active"]:
            _refuse("active slot", "You are playing this reef now. Switch to another reef first.")
        parked = _parked(home, number)
        if not parked:
            _refuse("empty slot", "This slot is empty.")
        _check_not_writing(home, runtime)
        deadline = time.monotonic() + CHECK_SECONDS
        source = _slot_folder(home, number)
        before = _tree(source, deadline)
        name = _slot_name(home, number, data)
        newest = _read_json(os.path.join(source, parked[-1], "backup_info.json")) or {}
        root = _deleted_root(home)
        os.makedirs(root, exist_ok=True)
        item = "%s_slot%d" % (_backup()._stamp_name(root, time.time()), number)
        while os.path.exists(os.path.join(root, item)) or os.path.exists(os.path.join(root, item + ".partial")):
            item = "%s_slot%d" % (_backup()._stamp_name(root, time.time() + 1), number)
        partial = os.path.join(root, item + ".partial")
        os.makedirs(partial)
        moved = False
        try:
            # the info file first: a delete cut off after it is found and undone at the next start
            _write_json(os.path.join(partial, DELETED_INFO), {
                "made_by": MADE_BY_DELETED, "id": item, "time": time.time(), "slot": number, "name": name,
                "record": data["slots"].get(str(number)) or {},
                "player": newest.get("player") if isinstance(newest.get("player"), dict) else {},
                "files": {path: list(value) for path, value in before.items()}})
            _move_dir(source, os.path.join(partial, "reef"))
            moved = True
            if (_sizes(os.path.join(partial, "reef")) != {path: value[0] for path, value in before.items()}
                    or os.path.exists(source)):
                raise _backup().Stop("the moved reef is not the same as before")
            os.replace(partial, os.path.join(root, item))
        except BaseException as error:
            if moved and not os.path.exists(source):
                try:
                    _move_dir(os.path.join(partial, "reef"), source)
                except Exception as back_error:
                    _problem(home, "a deleted reef could not be moved back into slot %d: %s (it is in %s)"
                             % (number, back_error, partial))
                    raise Refused("That did not work, and the reef is now in backups/deleted. Ask for help.")
            if not os.path.exists(os.path.join(partial, "reef")):
                shutil.rmtree(partial, ignore_errors=True)
            if isinstance(error, Exception):
                return False, "That did not work (%s); the slot is as it was." % (str(error) or type(error).__name__)
            raise
        data["slots"].pop(str(number), None)
        _write_slots(home, data)
        try:
            _prune_deleted(home)
        except Exception as error:
            _note("old deleted reefs were not pruned: %s" % type(error).__name__)
        S.counters["deletes"] += 1
        return True, 'Deleted "%s" from slot %d. You can restore it from Deleted reefs.' % (name, number)
    return _guarded(action, lambda reason: (False, reason))


def _repair_deletes(home):
    """At start: a delete cut off half-way (game killed, power cut) is undone, or finished when its slot has a reef
    again. Only folders exactly as delete_slot makes them. Returns a message for the player, or None."""
    root = _deleted_root(home)
    message = None
    for name in sorted(os.listdir(root)) if os.path.isdir(root) else []:
        item = name[:-len(".partial")]
        match = DELETED_ID.fullmatch(item) if name.endswith(".partial") else None
        if match is None:
            continue
        folder, number = os.path.join(root, name), int(match.group(2))
        try:
            inside = set(os.listdir(folder))
            if not inside:
                os.rmdir(folder)
                continue
            info = _read_json(os.path.join(folder, DELETED_INFO))
            if (not isinstance(info, dict) or info.get("made_by") != MADE_BY_DELETED or info.get("id") != item
                    or info.get("slot") != number or not inside <= {DELETED_INFO, "reef"}):
                continue
            reef, target = os.path.join(folder, "reef"), _slot_folder(home, number)
            if os.path.isdir(reef) and os.path.lexists(target):
                if not os.path.lexists(os.path.join(root, item)):
                    os.replace(folder, os.path.join(root, item))
                continue
            if os.path.isdir(reef):
                _move_dir(reef, target)
                message = 'A delete was cut off, so "%s" is back in slot %d.' % (
                    clean_name(info.get("name")) or _default_name(number), number)
            os.remove(os.path.join(folder, DELETED_INFO))
            os.rmdir(folder)                                   # fails, and is reported, if anything else is in it
        except Exception as error:
            _problem(home, "a cut-off delete (%s) could not be repaired: %s: %s" % (name, type(error).__name__, error))
    return message


def _deleted_stats(reef):
    """The numbers of a deleted reef's newest copy, read from its own database (read only, cached)."""
    backup = _backup()
    copies = []
    for name in os.listdir(reef) if os.path.isdir(reef) else []:
        if backup.ours(reef, name, MADE_BY_SLOT):
            info = _read_json(os.path.join(reef, name, backup.INFO)) or {}
            if isinstance(info.get("files"), list):
                moment = info.get("time") if isinstance(info.get("time"), (int, float)) else _stamp_time(name)
                copies.append((moment or 0, name, info["files"]))
    return _copy_stats(os.path.join(reef, max(copies)[1]), max(copies)[2]) if copies else {}


def list_deleted():
    """[dict] of deleted reefs that can be restored, newest first (see API.md). [] when off or on any error."""
    try:
        if not available()[0]:
            return []
        root = _deleted_root(_home())
        found = []
        for name in os.listdir(root) if os.path.isdir(root) else []:
            info = _ours_deleted(root, name)
            if info is None:
                continue
            player = _stored_stats(info)
            if player is None:
                player = _deleted_stats(os.path.join(root, name, "reef"))
            slot = info.get("slot") if info.get("slot") in SLOTS else None
            found.append({"id": name, "slot": slot, "name": clean_name(info.get("name")) or _default_name(slot or 1),
                          "time": info["time"], "time_text": _when_text(info["time"]),
                          "level": player.get("level"), "xp": player.get("xp"), "algae": player.get("algae"),
                          "coins": player.get("coins"), "sand_dollars": player.get("coins"),
                          "pearls": player.get("pearls"),
                          "days_kept": KEEP_DELETED_DAYS})
        found.sort(key=lambda entry: -entry["time"])
        return found
    except Exception as error:
        _note("list_deleted: %s: %s" % (type(error).__name__, error))
        return []


def restore_deleted(item, slot):
    """(ok, message). Moves a deleted reef back into an EMPTY slot (any of the three), checked file by file."""
    runtime, _ = _find_game()

    def action():
        home = _home()
        root = _deleted_root(home)
        info = _ours_deleted(root, item) if isinstance(item, str) else None
        if info is None:
            _refuse("unknown", "That deleted reef was not found.")
        number = _slot_number(slot)
        _check_unfinished(home)
        data = _slots_data(home, strict=True)
        target = _slot_folder(home, number)
        if number == data["active"] or _parked(home, number, data):
            _refuse("slot used", "That slot is not empty. Choose an empty slot.")
        leftover = os.path.lexists(target)
        if leftover and not (os.path.isdir(target) and not os.listdir(target)):
            _refuse("slot folder", "That slot's folder holds other files, so nothing was restored there. "
                                   "Choose another slot.")
        _check_not_writing(home, runtime, live_journal=False)
        deadline = time.monotonic() + CHECK_SECONDS
        source = os.path.join(root, item, "reef")
        wanted = {path: tuple(value) for path, value in (info.get("files") or {}).items()}
        if _tree(source, deadline) != wanted:
            _refuse("damaged", "This deleted reef is damaged, so it can't be restored.")
        if leftover:
            os.rmdir(target)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        _move_dir(source, target)
        if _sizes(target) != {path: value[0] for path, value in wanted.items()}:
            _move_dir(target, source)
            _refuse("damaged", "This deleted reef did not move back cleanly, so it was left in Deleted reefs.")
        record = dict(info.get("record") or {})
        record["name"] = clean_name(info.get("name")) or _default_name(number)
        data["slots"][str(number)] = record
        _write_slots(home, data)
        shutil.rmtree(os.path.join(root, item))            # only our info file is left in it
        S.counters["restores"] += 1
        return True, 'Restored "%s" into slot %d.' % (record["name"], number)
    return _guarded(action, lambda reason: (False, reason))


def active_reef_name():
    """The name of the reef being played ("Reef 1" when never named), or None when off. For the Discord status
    thread: it returns the name kept in memory (set at start and by every write of the slot list), so it touches no
    file, takes no lock and never gets in the way of the game's own writes (on Windows even a stat can)."""
    if os.environ.get(SWITCH) != "1" or S.state != "on":
        return None
    return S.reef_name


def show_slots_at_start():
    """True once per game start when the reef cards are worth showing at start: two or more slots hold a reef and
    this start was not a restart made by this file (then the player has just chosen)."""
    try:
        if S.start_offered or not available()[0] or S.restarted_by_us:
            return False
        S.start_offered = True
        return sum(1 for card in list_slots() if card["used"]) >= 2
    except Exception:
        return False


def take_message():
    """The result of the last load / slot change / restart, once, after the game opened again; else None."""
    message, S.last_message = S.last_message, None
    return message


def apply(notes=None, home=None):
    """Game start (nemo_local_fixes.apply(), before the server is started and before NEMO_FIX_BACKUP copies the save):
    remember the launch, wait for the copy that restarted us, repair a cut-off change. True when on. Never raises."""
    if notes is not None:
        S.notes = notes
    if os.environ.get(SWITCH) != "1":
        if not S.applied:
            S.state = "switched off"
        return False
    if S.applied:
        return S.state == "on"
    S.applied = True
    started = time.perf_counter()
    try:
        if home is not None:
            S.home = os.fspath(home)
        after = os.environ.pop(AFTER_PID, None)
        S.env = dict(os.environ)
        S.argv, S.orig_argv = list(sys.argv), list(getattr(sys, "orig_argv", None) or [])
        S.cwd, S.executable = os.getcwd(), sys.executable
        if after:
            S.restarted_by_us = True
            began = time.perf_counter()
            try:
                S.waited = _wait_for_old(int(after), WAIT_OLD_SECONDS)
            except Exception as error:
                S.waited = "unknown (%s)" % type(error).__name__
            S.waited_ms = round((time.perf_counter() - began) * 1000.0, 1)
            if S.waited != "gone":
                _note("the game that restarted this one had not ended after %d s" % WAIT_OLD_SECONDS)
        path = _home()
        _backup()
        shutil.rmtree(os.path.join(path, "backups", TEMP), ignore_errors=True)
        S.recovered = _recover(path)
        try:
            repaired = _repair_deletes(path)
        except Exception as error:
            repaired = None
            _note("cut-off deletes were not checked: %s" % type(error).__name__)
        S.delete_repaired = repaired is not None
        S.last_message = _read_last(path) or repaired
        S.session_start = time.monotonic()
        try:
            S.reef_name = _active_name(_slots_data(path))
        except Exception:
            S.reef_name = _default_name(1)
        try:
            atexit.register(_record_play_time_at_exit)
        except Exception:
            pass
        S.state = "on"
        return True
    except Exception as error:
        S.state, S.reason = "failed", "%s: %s" % (type(error).__name__, error)
        _note("could not start: " + S.reason)
        return False
    finally:
        S.ms = round((time.perf_counter() - started) * 1000.0, 1)


def summary():
    """The session report entry (no paths, names or labels)."""
    return {"version": VERSION, "state": S.state, "why": S.reason, "counters": dict(S.counters),
            "refused": dict(S.refused), "repair_at_start": S.recovered, "delete_repaired": S.delete_repaired,
            "waited_for_old_game": S.waited,
            "waited_ms": S.waited_ms, "flush": S.flush, "restart_pending": S.restart_pending,
            "restarts_requested": S.counters["restarts_requested"], "message_waiting": S.last_message is not None,
            "ms": S.ms}
