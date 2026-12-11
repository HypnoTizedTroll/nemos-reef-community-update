"""Automatic save backup at each game start - part of KL's local package for Nemo's Reef Revival (2026-12-10).

OPT-IN: it runs only when the environment has NEMO_FIX_BACKUP exactly '1'. Otherwise apply() returns False and
nothing is copied.

What the player gets: every start of the game keeps a dated copy of the reef in
<game data>\\backups\\auto\\<date_time> (%LOCALAPPDATA%\\NemosReef\\backups\\auto on Windows). The newest 10 are
kept; older AUTOMATIC copies are removed. Nothing else is ever removed: not the installer's backups, not the test
menu's, not anything the player put there. When the reef has not changed since the newest copy, no new copy is made.

When: nemo_local_fixes.apply() calls apply() first of all. The loader runs while play.py imports run_client, before
play.py starts the local server (which opens server-data/nemo.db) and before launch() (which opens client-data), so
nothing of the game has the save open yet (02cc458 desktop/play.py, run_client.py, portable.py).

What is copied (02cc458 SAVES.md: the database is the reef; requests.log is a diagnostic log, not the reef):
  work/play/server-data/*   except files ending in .log      (nemo.db and a journal file, if any)
  work/play/client-data/*   except the .cache folder          (the player's identity and options)
How: first one read pass makes a fingerprint (SHA-256 of every file); equal to the newest automatic copy's -> no copy.
Otherwise the files are copied into <stamp>.partial (with a marker file first), every copy is read back and compared,
the source is listed and fingerprinted again (a save that changed or gained a file during the copy is not kept),
backup_info.json is written and the folder is renamed to <stamp>. Removal only touches folders in backups\\auto whose
name is exactly a stamp of this file and that hold this file's backup_info.json (or, for a .partial folder, its marker
naming this file); the copy just made is never removed.
Limits: 512 MB and 10 seconds; beyond them it stops and only writes a note. It never raises: a problem is a note in
the session report and a line in <game data>\\reports\\local-fixes-problems.txt, and the game starts as always.
Counters for the session report: summary(). Runs on Python 3.12 to 3.14; standard library only.
"""
import hashlib
import json
import os
import re
import shutil
import time

VERSION = "KL local package 2026-12-11 / automatic save backup 2"
SWITCH = "NEMO_FIX_BACKUP"
MADE_BY = "NEMO_FIX_BACKUP"
KEEP = 10
MAX_BYTES = 512 * 1024 * 1024
MAX_SECONDS = 10.0
INFO = "backup_info.json"
MARKER = ".nemo_auto_backup"
STAMP = re.compile(r"\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d(_\d{1,3})?")
CHUNK = 1024 * 1024
MAX_NOTES = 20


class _State:
    def __init__(self):
        self.notes = None
        self.noted = 0
        self.applied = False
        self.state = "off"           # off / switched off / on / failed
        self.reason = None
        self.result = None           # "copied" / "unchanged" / "no save yet" / "not kept: ..."
        self.copy_name = None
        self.files = 0
        self.bytes = 0
        self.removed = []
        self.kept = 0
        self.ms = None


S = _State()


class Stop(Exception):
    """A limit was reached or the save changed: no copy is kept."""


def _note(text):
    try:
        if S.notes is not None and S.noted < MAX_NOTES and len(S.notes) < 400:
            S.notes.append("save backup: " + str(text))
            S.noted += 1
    except Exception:
        pass


def _problem(home, text):
    """A line in <home>/reports/local-fixes-problems.txt, as the loader writes them. Never raises."""
    try:
        folder = os.path.join(home, "reports")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "local-fixes-problems.txt"), "a", encoding="utf-8") as output:
            output.write(time.strftime("%Y-%m-%d %H:%M:%S") + "\nAutomatic save backup: " + text + "\n\n")
    except Exception:
        pass


# ---------------------------------------------------------------- what is the save

def save_files(play):
    """Sorted [(relative path with '/', absolute path)] of the save inside work/play."""
    found = []
    for part, skip_dir, skip_file in (("server-data", None, ".log"), ("client-data", ".cache", None)):
        top = os.path.join(play, part)
        if not os.path.isdir(top):
            continue
        for folder, dirs, names in os.walk(top):
            if skip_dir:
                dirs[:] = [name for name in dirs if name != skip_dir]
            dirs.sort()
            for name in sorted(names):
                if skip_file and name.lower().endswith(skip_file):
                    continue
                path = os.path.join(folder, name)
                if os.path.isfile(path):
                    found.append((os.path.relpath(path, play).replace(os.sep, "/"), path))
    return found


def _hash_file(path, deadline, clock):
    digest = hashlib.sha256()
    size = 0
    with open(path, "rb") as source:
        while True:
            block = source.read(CHUNK)
            if not block:
                break
            size += len(block)
            digest.update(block)
            if clock() > deadline:
                raise Stop("it took longer than %d seconds" % MAX_SECONDS)
    return size, digest.hexdigest()


def fingerprint(entries):
    digest = hashlib.sha256()
    for entry in entries:
        digest.update(("%s\0%d\0%s\n" % (entry["path"], entry["size"], entry["sha256"])).encode("utf-8"))
    return digest.hexdigest()


def survey(files, deadline, clock=time.monotonic):
    """([{'path','size','sha256'}], total bytes) of the save; raises Stop beyond the limits."""
    entries, total = [], 0
    for relative, path in files:
        size, digest = _hash_file(path, deadline, clock)
        total += size
        if total > MAX_BYTES:
            raise Stop("the save is larger than %d MB" % (MAX_BYTES // (1024 * 1024)))
        entries.append({"path": relative, "size": size, "sha256": digest})
    return entries, total


# ---------------------------------------------------------------- the automatic copies

def ours(auto, name, made_by=MADE_BY):
    """True when backups/auto/<name> is a finished copy made by this file (or by the given made_by)."""
    if not STAMP.fullmatch(name):
        return False
    try:
        with open(os.path.join(auto, name, INFO), "r", encoding="utf-8") as source:
            info = json.load(source)
        return isinstance(info, dict) and info.get("made_by") == made_by
    except Exception:
        return False


def our_partial(auto, name, made_by=MADE_BY):
    """True when backups/auto/<name> is an unfinished copy whose marker names made_by."""
    if not (name.endswith(".partial") and STAMP.fullmatch(name[:-len(".partial")]) is not None):
        return False
    try:
        with open(os.path.join(auto, name, MARKER), "r", encoding="utf-8") as source:
            return source.read().strip() == made_by
    except Exception:
        return False


def newest_info(auto):
    """backup_info.json of the newest finished copy of this file, or None."""
    try:
        names = sorted((name for name in os.listdir(auto) if ours(auto, name)), key=_order)
    except FileNotFoundError:
        return None
    if not names:
        return None
    with open(os.path.join(auto, names[-1], INFO), "r", encoding="utf-8") as source:
        return json.load(source)


def _order(name):
    match = STAMP.fullmatch(name)
    suffix = int(match.group(1)[1:]) if match and match.group(1) else 1
    return (name[:19], suffix)


def prune(auto, keep=KEEP, remove=shutil.rmtree, protect=None, made_by=MADE_BY):
    """Remove this file's copies beyond the newest `keep`, and its own unfinished .partial folders. Returns names.
    `protect` (the copy just made) is never removed, even when copies stamped later exist (the clock was ahead).
    nemo_local_saves.py prunes its before-load and slot folders with its own made_by; never backups/manual."""
    removed = []
    try:
        names = os.listdir(auto)
    except FileNotFoundError:
        return removed
    finished = sorted((name for name in names if ours(auto, name, made_by)), key=_order)
    doomed = finished[:-keep] if keep > 0 else finished
    doomed = [name for name in doomed if name != protect]
    doomed += [name for name in names if our_partial(auto, name, made_by)]
    for name in doomed:
        try:
            remove(os.path.join(auto, name))
            removed.append(name)
        except Exception as error:
            _note("an old automatic copy (%s) could not be removed: %s" % (name, type(error).__name__))
    return removed


def _stamp_name(auto, moment):
    """<date_time>, or <date_time>_<n> after the highest number of that second already there (so names keep their order)."""
    stamp = time.strftime("%Y-%m-%d_%H-%M-%S", time.localtime(moment))
    taken = [_order(name[:-len(".partial")] if name.endswith(".partial") else name)[1]
             for name in os.listdir(auto) if name.startswith(stamp)
             and STAMP.fullmatch(name[:-len(".partial")] if name.endswith(".partial") else name)]
    if not taken:
        return stamp
    return "%s_%d" % (stamp, max(taken) + 1)


def make_copy(home, moment=None, clock=time.monotonic):
    """The whole job for one start. Returns a result dict. Raises Stop (or OSError) when no copy is kept."""
    started = clock()
    deadline = started + MAX_SECONDS
    play = os.path.join(home, "work", "play")
    auto = os.path.join(home, "backups", "auto")
    files = save_files(play)
    if not any(relative.startswith("server-data/") for relative, _ in files):
        return {"result": "no save yet", "removed": prune(auto)}
    entries, total = survey(files, deadline, clock)
    whole = fingerprint(entries)
    newest = newest_info(auto)
    if newest is not None and newest.get("fingerprint") == whole:
        return {"result": "unchanged", "copy": None, "files": len(entries), "bytes": total,
                "removed": prune(auto)}
    os.makedirs(auto, exist_ok=True)
    name = _stamp_name(auto, time.time() if moment is None else moment)
    copy_verified(files, entries, whole, total, auto, name, deadline, clock, play=play)
    return {"result": "copied", "copy": name, "files": len(entries), "bytes": total,
            "removed": prune(auto, protect=name)}


def copy_verified(files, entries, whole, total, folder, name, deadline, clock=time.monotonic, made_by=MADE_BY,
                  play=None, extra=None):
    """Copy surveyed save files (save_files + survey + fingerprint) into <folder>/<name>: built in <name>.partial
    (MARKER first), every copy hashed again, the source surveyed again, backup_info.json written, then renamed.
    With play (the work/play folder `files` came from) the save is also listed again: a file added or removed during
    the copy (a journal of a running server) is a Stop. A raw copy is only a consistent save with the server stopped.
    Raises Stop or OSError and then leaves nothing behind. Importable for other save tools (with their own made_by
    and their own folder: prune() only ever removes made_by NEMO_FIX_BACKUP copies in backups/auto)."""
    partial = os.path.join(folder, name + ".partial")
    os.makedirs(partial)
    try:
        with open(os.path.join(partial, MARKER), "w", encoding="utf-8") as output:
            output.write(made_by + "\n")
        for entry, (relative, path) in zip(entries, files):
            target = os.path.join(partial, *relative.split("/"))
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.copyfile(path, target)
            size, digest = _hash_file(target, deadline, clock)
            if (size, digest) != (entry["size"], entry["sha256"]):
                raise Stop("the copy of %s did not read back equal (a disk problem?)" % relative)
        again, _ = survey(files, deadline, clock)
        if fingerprint(again) != whole:
            raise Stop("the save changed while it was copied; is the game already running?")
        if play is not None and [relative for relative, _ in save_files(play)] != [relative for relative, _ in files]:
            raise Stop("a save file appeared or went away while it was copied; is the game already running?")
        info = {"made_by": made_by, "version": VERSION, "stamp": name, "fingerprint": whole, "bytes": total,
                "files": entries}
        info.update(extra or {})             # nemo_local_saves.py: kind, label, player, slot (never the core keys)
        info.update(made_by=made_by, stamp=name, fingerprint=whole, bytes=total, files=entries)
        with open(os.path.join(partial, INFO), "w", encoding="utf-8") as output:
            json.dump(info, output, indent=1)
        os.replace(partial, os.path.join(folder, name))
    except BaseException:
        shutil.rmtree(partial, ignore_errors=True)
        raise
    return info


# ---------------------------------------------------------------- apply / summary

def apply(notes=None, home=None):
    """Make this start's copy if NEMO_FIX_BACKUP is exactly '1'. True when it ran (copy made, not needed or no save
    yet). Never raises."""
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
        if home is None:
            import desktop_paths
            home = desktop_paths.desktop_directory()
        home = os.fspath(home)
    except Exception as error:
        S.state, S.reason = "failed", "the game's data folder is unknown: %s: %s" % (type(error).__name__, error)
        _note(S.reason)
        return False
    try:
        done = make_copy(home)
        S.state = "on"
        S.result = done["result"]
        S.copy_name = done.get("copy")
        S.files, S.bytes = done.get("files", 0), done.get("bytes", 0)
        S.removed = done.get("removed", [])
        try:
            S.kept = sum(1 for name in os.listdir(os.path.join(home, "backups", "auto")) if ours(
                os.path.join(home, "backups", "auto"), name))
        except Exception:
            S.kept = 0
        return True
    except Stop as stop:
        S.state, S.result = "on", "not kept: %s" % stop
        _note("no copy this start: %s" % stop)
        _problem(home, "no copy this start: %s" % stop)
        return True
    except Exception as error:
        S.state, S.reason = "failed", "%s: %s" % (type(error).__name__, error)
        _note("no copy this start (the game starts as always): " + S.reason)
        _problem(home, "no copy this start: " + S.reason)
        return False
    finally:
        S.ms = round((time.perf_counter() - started) * 1000.0, 1)


def summary():
    """The save backup entry of the session report (folder names only, no paths)."""
    return {"version": VERSION, "state": S.state, "why": S.reason, "result": S.result, "copy": S.copy_name,
            "files": S.files, "bytes": S.bytes, "removed_old": list(S.removed), "automatic_copies_now": S.kept,
            "ms": S.ms}
