"""Sharper Art Maker (Nemo's Reef Community Update): makes the sharper-art pack on this PC from the player's own game.

Started by "Make Sharper Art.cmd" with the Maker's own Python (python -I -B make_sharper_art.py [--game <folder>]
[--no-window]). It:
  1. finds the game folder (the folder holding this Maker folder, or the one above it, or asks), like the installer;
  2. stops while NemosReef.exe runs;
  3. reads <game>/nemo.apk read-only (as a zip; nothing of the game is run);
  4. tries the upscaler once on a tiny picture (it needs a Vulkan graphics driver); on failure it stops, changing nothing;
  5. builds the pack into <data>/art-pack/2x-anime.making, checks every file, then swaps it in as
     <data>/art-pack/2x-anime (an earlier finished pack is replaced; a half pack is never left there).
<data> is the game's own data folder: NEMO_DESKTOP_HOME when set, else %LOCALAPPDATA%/NemosReef.
It never writes into the game folder or the saves. Same enlargement as tools/art/build_art_pack.py (art_pack_lib).
"""
import json
import os
import shutil
import subprocess
import sys
import struct
import tempfile
import time
import zipfile
import zlib

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

MAKER_VERSION = '1.1.0'
PACK_NAME = '2x-anime'
MADE_BY = 'made-by-sharper-art-maker.json'
SETS = ('device640', 'fonts640')
BATCH_PIXELS = 1_600_000     # padded input pixels per upscaler run for small sheets (as build_art_pack.py)
BATCH_ITEMS = 24
UPSCALE_TIMEOUT = 3600       # seconds per upscaler run (slow graphics cards are far slower)
NEED_FREE = 1_000_000_000    # bytes: the pack is about 380 MB, plus the upscaler's work files
WORK_PREFIX = 'nemo-art-maker-'
OWNER = 'owner.txt'          # in the work folder: the process id of the Maker that uses it
STATE = {'swapped': False}


class Stop(Exception):
    """A clean refusal: the text is for the player; nothing was changed."""


def say(text=''):
    print(text, flush=True)


def data_home(environ, game=None):
    """The game's data folder (reference desktop/desktop_paths.py desktop_directory, frozen Windows build). A relative
    NEMO_DESKTOP_HOME is taken from the game folder, where the game itself is started."""
    override = environ.get('NEMO_DESKTOP_HOME')
    if override:
        override = os.path.expanduser(override)
        if game and not os.path.isabs(override):
            override = os.path.join(game, override)
        return os.path.abspath(override)
    base = environ.get('LOCALAPPDATA') or os.path.join(os.path.expanduser('~'), 'AppData', 'Local')
    return os.path.join(base, 'NemosReef')


def is_game_folder(folder):
    return bool(folder) and os.path.isfile(os.path.join(folder, 'NemosReef.exe')) and \
        os.path.isdir(os.path.join(folder, '_internal'))


def pick_folder_window():
    script = ("Add-Type -AssemblyName System.Windows.Forms; $d = New-Object System.Windows.Forms.FolderBrowserDialog; "
              "$d.Description = 'Pick the Nemo''s Reef game folder (the folder with NemosReef.exe in it)'; "
              "if ($d.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) { $d.SelectedPath }")
    try:
        done = subprocess.run(['powershell', '-NoProfile', '-Command', script], capture_output=True, text=True,
                              timeout=600)
        return done.stdout.strip()
    except Exception:
        return ''


def find_game(argv):
    if '--game' in argv:
        if argv.index('--game') + 1 >= len(argv):
            raise Stop('--game needs the game folder after it, in quotes if it has spaces.')
        folder = argv[argv.index('--game') + 1]
        if is_game_folder(folder):
            return os.path.abspath(folder)
        raise Stop('%s is not the game folder (no NemosReef.exe in it).' % folder)
    top = os.path.dirname(os.path.dirname(HERE))          # the Maker folder (maker/app/ is two levels below it)
    parent = os.path.dirname(top)
    for candidate in (parent, os.path.dirname(parent)):
        if is_game_folder(candidate):
            return candidate
    say('  I could not find the game next to this folder.')
    folder = ''
    if '--no-window' not in argv:
        say('  A window opens now: pick the Nemo\'s Reef folder (the one with NemosReef.exe in it).')
        folder = pick_folder_window()
    if not is_game_folder(folder):
        try:
            folder = input('  Or paste the game folder path here and press Enter: ').strip().strip('"').strip()
        except EOFError:
            folder = ''
    if is_game_folder(folder):
        return os.path.abspath(folder)
    raise Stop('that is not the game folder (no NemosReef.exe in it).')


def tasklist(condition):
    program = os.path.join(os.environ.get('SystemRoot', r'C:\Windows'), 'System32', 'tasklist.exe')
    try:
        done = subprocess.run([program, '/fi', condition, '/fo', 'csv', '/nh'], capture_output=True, text=True,
                              timeout=60)
    except Exception as problem:
        raise Stop('I could not check which programs are running (%s).' % problem)
    if done.returncode != 0:
        raise Stop('I could not check which programs are running (tasklist exit %d).' % done.returncode)
    return done.stdout.lower()


def game_running():
    return '"nemosreef.exe"' in tasklist('imagename eq NemosReef.exe')


def pid_running(pid):
    """True when a process with this id runs (an unrelated one that reused the id counts too: the safe side)."""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    return pid > 0 and ('"%d"' % pid) in tasklist('pid eq %d' % pid)


def ansi_safe(path):
    """The upscaler reads its -i/-o folders in the Windows ANSI code page: other letters crash it (0xC0000409)."""
    try:
        path.encode('mbcs' if os.name == 'nt' else 'ascii', 'strict')
        return True
    except UnicodeError:
        return False


def work_bases(home):
    """Where the upscaler's work folder may go, best first: the temp folder, the pack's own folder, Public, C:\\."""
    bases = [tempfile.gettempdir(), os.path.join(home, 'art-pack')]
    if os.environ.get('PUBLIC'):
        bases.append(os.environ['PUBLIC'])
    bases.append((os.environ.get('SystemDrive') or 'C:') + os.sep)
    return bases


def only_our_work_files(folder):
    """A work folder holds only owner.txt and in/, out/, run/in/, run/out/ with .png files, and no links."""
    allowed = {'': {OWNER}, 'run': set(), 'in': '.png', 'out': '.png', os.path.join('run', 'in'): '.png',
               os.path.join('run', 'out'): '.png'}
    for base, dirs, files in os.walk(folder):
        rel = os.path.relpath(base, folder)
        rel = '' if rel == '.' else rel
        if rel not in allowed:
            return False
        for name in dirs:
            path = os.path.join(base, name)
            if os.path.islink(path) or getattr(os.path, 'isjunction', lambda p: False)(path):
                return False
        if rel == '' and OWNER not in files:
            return False
        if isinstance(allowed[rel], set) and not set(files) <= allowed[rel]:
            return False
        if isinstance(allowed[rel], str) and not all(name.lower().endswith(allowed[rel]) for name in files):
            return False
        if any(os.path.islink(os.path.join(base, name)) for name in files):
            return False
    return True


def remove_old_work(home):
    """Work folders of an earlier Maker that was killed (its process is gone) are removed."""
    for base in work_bases(home):
        try:
            names = os.listdir(base)
        except OSError:
            continue
        for name in names:
            folder = os.path.join(base, name)
            if (not name.startswith(WORK_PREFIX) or not os.path.isdir(folder) or os.path.islink(folder)
                    or getattr(os.path, 'isjunction', lambda p: False)(folder)):
                continue
            try:
                with open(os.path.join(folder, OWNER), encoding='ascii') as handle:
                    owner = handle.read().strip()
            except OSError:
                owner = ''
            if not owner.isdigit() or pid_running(owner) or not only_our_work_files(folder):
                continue
            shutil.rmtree(folder, ignore_errors=True)
            if not os.path.lexists(folder):
                say('  Removed work files of an earlier run that was stopped.')


def make_work(home):
    for base in work_bases(home):
        if not ansi_safe(base):
            continue
        try:
            if base == os.path.join(home, 'art-pack'):
                os.makedirs(base, exist_ok=True)
            work = tempfile.mkdtemp(prefix=WORK_PREFIX, dir=base)
        except OSError:
            continue
        with open(os.path.join(work, OWNER), 'w', encoding='ascii') as handle:
            handle.write(str(os.getpid()))
        return work
    raise Stop('the picture enlarger cannot use folders whose names have letters outside your Windows language '
               'settings, and every folder I could use has such a name (%s). Ask on our Discord.'
               % tempfile.gettempdir())


def check_apk(apk):
    """nemo.apk must be a readable zip holding the game's 640 pictures; read-only."""
    try:
        with zipfile.ZipFile(apk) as archive:
            names = archive.namelist()
            if not any(n.startswith(tuple(lib.SETS.values())) for n in names):
                raise Stop('this nemo.apk has none of the game\'s 640 pictures. Is it the original Nemo\'s Reef game?')
            bad = archive.testzip()
    except Stop:
        raise
    except (zipfile.BadZipFile, OSError, EOFError, zlib.error, ValueError, RuntimeError) as problem:
        raise Stop('nemo.apk could not be read (%s). It is damaged or not the game file: copy your own game file '
                   'there again as nemo.apk.' % problem)
    if bad:
        raise Stop('nemo.apk is damaged (%s does not read back correctly): copy your own game file there again.' % bad)


def pack_state(folder):
    """'none', 'complete' (a finished pack: its manifest reads and names our contract) or 'other'."""
    if not os.path.lexists(folder):
        return 'none'
    try:
        with open(os.path.join(folder, 'manifest.json'), encoding='utf-8') as handle:
            manifest = json.load(handle)
        if manifest.get('contract') == lib.fingerprint.CONTRACT and isinstance(manifest.get('entries'), dict):
            return 'complete'
    except Exception:
        pass
    return 'other'


def only_pack_files(folder):
    """True if `folder` holds only what a pack of this Maker holds (manifest, marker, sheets/*.art, build/ files)."""
    for base, dirs, files in os.walk(folder):
        rel = os.path.relpath(base, folder)
        if rel not in ('.', 'sheets', 'build'):
            return False
        if any(os.path.islink(os.path.join(base, n)) or getattr(os.path, 'isjunction', lambda p: False)(
                os.path.join(base, n)) for n in dirs + files):
            return False
        if rel == '.' and not set(dirs) <= {'sheets', 'build'}:
            return False
        names = [n[:-5] if n.endswith('.part') else n for n in files]
        if rel == '.' and not set(names) <= {'manifest.json', MADE_BY}:
            return False
        if rel == 'sheets' and not all(n.endswith('.art') for n in names):
            return False
    return True


def remove_tree(folder):
    if os.path.lexists(folder):
        shutil.rmtree(folder)


def tidy_leftovers(root):
    """A run that was cut off may leave <pack>.making (ours: it holds MADE_BY) or <pack>.old (the swap's earlier pack)."""
    target = os.path.join(root, PACK_NAME)
    making, old = target + '.making', target + '.old'
    if os.path.isdir(making) and os.path.isfile(os.path.join(making, MADE_BY)):
        try:
            owner = lib.load_json(os.path.join(making, MADE_BY), {}).get('pid')
        except Exception:
            owner = None
        if not pid_running(owner):
            say('  Removing a half-made pack from an earlier run that was stopped.')
            remove_tree(making)
    if os.path.isdir(old) and not os.path.islink(old):
        if pack_state(old) == 'complete' and not os.path.lexists(target):
            os.rename(old, target)          # the swap stopped between its two steps: put the earlier pack back
        elif pack_state(target) == 'complete' and (pack_state(old) == 'complete' or only_pack_files(old)):
            say('  Removing the earlier pack that an earlier run could not remove completely.')
            try:
                remove_tree(old)
            except OSError:
                pass                        # run() stops clearly while it is still there


def last_words(problem):
    """The upscaler's most telling line: the last one that says 'fail' or 'error', else its last line."""
    lines = [line.strip() for line in str(problem).splitlines() if line.strip()]
    telling = [line for line in lines if 'fail' in line.lower() or 'error' in line.lower()]
    return ((telling or lines or ['none'])[-1])[:300]


def check_upscaler(work):
    """Run the upscaler once on a tiny picture; raise Stop with a clear message if it cannot run here."""
    for path in (lib.UPSCALER, lib.MODELS + '/' + lib.MODEL + '.param', lib.MODELS + '/' + lib.MODEL + '.bin'):
        if not os.path.isfile(path):
            raise Stop('a file of the Maker is missing: %s. Extract the whole zip again.' % os.path.basename(path))
    vulkan = os.path.join(os.environ.get('SystemRoot', r'C:\Windows'), 'System32', 'vulkan-1.dll')
    if not os.path.isfile(vulkan):
        raise Stop('your PC has no Vulkan graphics driver (vulkan-1.dll), which the picture enlarger needs. '
                   'Updating the graphics driver from NVIDIA, AMD or Intel usually adds it.')
    trial = lib.Image.new('RGB', (48, 48), (40, 110, 160))
    try:
        enlarged, seconds, _text = lib.upscale_batch({'trial': trial}, work, timeout=300)
    except Exception as problem:
        raise Stop('the picture enlarger could not run on your graphics card. Its words: %s' % last_words(problem))
    if enlarged['trial'].size != (192, 192):
        raise Stop('the picture enlarger gave a wrong result on a test picture.')
    return seconds


def record_of(item, convention, keys, result, check, timing):
    return {'member': item['member'], 'orig': [item['width'], item['height']], 'size': list(result.size),
              'channels': 3 if result.mode == 'RGB' else 4, 'alpha': convention, 'keys': keys, 'damage': check,
              'timing': timing}


def build(apk, making, work):
    """Enlarge every sheet of both sets into `making`; returns the records (same layout as build_art_pack.py)."""
    os.makedirs(os.path.join(making, 'sheets'))
    os.makedirs(os.path.join(making, 'build'))
    records = {}
    with zipfile.ZipFile(apk) as archive:
        pending = []
        for which in SETS:
            try:
                items = lib.sources(archive, which)
            except (zipfile.BadZipFile, zlib.error, EOFError, ValueError, struct.error) as problem:
                raise Stop('nemo.apk could not be read completely (%s): it may be damaged.' % problem)
            pending += [(which, it) for it in sorted(items, key=lambda it: (-it['width'] * it['height'], it['short']))]
        if not pending:
            raise Stop('this nemo.apk has none of the game\'s 640 pictures. Is it the original Nemo\'s Reef game?')
        total, done_count, started = len(pending), 0, time.perf_counter()
        say('  %d picture sheets to look at.' % total)
        while pending:
            batch, pixels = [], 0
            while pending and len(batch) < BATCH_ITEMS:
                which, it = pending[0]
                size = (it['width'] + 2 * lib.PAD) * (it['height'] + 2 * lib.PAD)
                if batch and pixels + size > BATCH_PIXELS:
                    break
                batch.append(pending.pop(0))
                pixels += size
            jobs, prepared = {}, []
            for which, it in batch:
                t0 = time.perf_counter()
                try:
                    picture, keys = lib.load_sheet(archive, it)
                except (zipfile.BadZipFile, zlib.error, EOFError, ValueError, OSError, struct.error) as problem:
                    raise Stop('%s in nemo.apk could not be read (%s): the file may be damaged.' % (it['short'], problem))
                convention = lib.alpha_convention(picture)
                rid = '%s:%s' % (which, it['short'])
                reason = None
                if picture.mode == 'RGBA' and picture.getchannel('A').getextrema()[1] == 0:
                    reason = 'fully transparent: nothing to enlarge'
                elif min(it['width'], it['height']) < 2 * lib.PAD:
                    reason = 'smaller than %d px on a side: too small to pad and enlarge' % (2 * lib.PAD)
                if reason:
                    records[rid] = {'member': it['member'], 'orig': [it['width'], it['height']], 'keys': keys,
                                    'status': 'left-out', 'reason': reason, 'alpha': convention}
                    done_count += 1
                    continue
                t1 = time.perf_counter()
                parts = lib.prepare(picture, convention)
                stem = lib.sheet_name(it['short'])
                for part, image in parts.items():
                    jobs['%s__%s' % (stem, part)] = image
                prepared.append((rid, it, picture, convention, keys, stem, list(parts),
                                 {'decode': round(t1 - t0, 2), 'prepare': round(time.perf_counter() - t1, 2)}))
            if not jobs:
                continue
            say('  Enlarging %s (%d of %d) ...' % (
                prepared[0][1]['short'] if len(prepared) == 1 else '%d smaller sheets' % len(prepared),
                done_count + len(prepared), total))
            try:
                enlarged, seconds, _text = lib.upscale_batch(jobs, work, timeout=UPSCALE_TIMEOUT)
            except Exception as problem:
                raise Stop('the picture enlarger failed on %s. Its words: %s' % (
                    ', '.join(p[1]['short'] for p in prepared), last_words(problem)))
            in_pixels = sum(img.width * img.height for img in jobs.values())
            for rid, it, picture, convention, keys, stem, parts, timing in prepared:
                mine = sum(jobs['%s__%s' % (stem, p)].width * jobs['%s__%s' % (stem, p)].height for p in parts)
                timing['upscale_share'] = round(seconds * mine / in_pixels, 2)
                t2 = time.perf_counter()
                result = lib.combine(picture, convention, {p: enlarged.pop('%s__%s' % (stem, p)) for p in parts})
                check = lib.damage(picture, result)
                record = record_of(it, convention, keys, result, check, timing)
                if check['over_limit']:
                    record.update(status='left-out', reason='damage check over limit: %s'
                                  % ', '.join(check['over_limit']))
                else:
                    record['file'] = 'sheets/%s.art' % lib.sheet_name(it['short'])
                    record['art'] = lib.write_art(os.path.join(making, record['file']), result, 0)
                    record['compression'] = 0
                    record['status'] = 'done'
                timing['finish'] = round(time.perf_counter() - t2, 2)
                records[rid] = record
                done_count += 1
        say('  All %d sheets looked at in %.1f minutes.' % (total, (time.perf_counter() - started) / 60))
    lib.atomic_json(os.path.join(making, 'build', 'records.json'), records)
    return records


def verify(making):
    """Every manifest entry's file is there and its pixels match their SHA-256; returns (entries, files)."""
    manifest = lib.load_json(os.path.join(making, 'manifest.json'), {})
    entries = manifest.get('entries') or {}
    if manifest.get('contract') != lib.fingerprint.CONTRACT or not entries:
        raise Stop('the new pack has no usable list of pictures; it was not put in place.')
    files = sorted({entry['file'] for entry in entries.values()})
    for name in files:
        w, h, channels, raw = lib.read_art(os.path.join(making, name))
        del raw
    return len(entries), len(files)


class NotMine(Stop):
    """The .making folder is not this run's finished pack any more; it must be left alone."""


class InUse(Exception):
    """A file of the earlier pack is held open by another program, so it cannot be moved yet."""


def swap(making, target):
    old = target + '.old'
    owner = lib.load_json(os.path.join(making, MADE_BY), {}).get('pid') if os.path.isfile(
        os.path.join(making, MADE_BY)) else None
    if owner != os.getpid() or pack_state(making) != 'complete':
        raise NotMine('the new pack in %s was changed by another Maker window, so it was not put in place. Close '
                      'other Maker windows, then run this again.' % making)
    if os.path.lexists(target):
        try:
            os.rename(target, old)
        except PermissionError as problem:
            raise InUse(str(problem))
    try:
        os.rename(making, target)
    except Exception:
        if os.path.lexists(old) and not os.path.lexists(target):
            os.rename(old, target)
        raise
    STATE['swapped'] = True
    if os.path.lexists(old):
        try:
            remove_tree(old)
        except Exception:
            say('  Note: the earlier pack could not be removed completely: %s (you can delete it).' % old)


def wait_until_closed():
    while game_running():
        say('  Nemo\'s Reef is running. The new pack is ready, but it can only be put in place while the game is closed.')
        try:
            input('  Close the game, then press Enter (or close this window to stop): ')
        except EOFError:
            return False
    return True


def run(argv, environ):
    say('')
    say('  Nemo\'s Reef Sharper Art Maker %s' % MAKER_VERSION)
    say('  ----------------------------------')
    game = find_game(argv)
    say('  Game folder: %s' % game)
    apk = os.path.join(game, 'nemo.apk')
    if not os.path.isfile(apk):
        raise Stop('there is no nemo.apk in the game folder. The Maker makes the pictures from your own copy of the '
                   'game: put it there as nemo.apk, as the Revival\'s guide says.')
    if game_running():
        raise Stop('Nemo\'s Reef is running. Close the game, then run this again.')
    check_apk(apk)
    home = data_home(environ, game)
    root = os.path.join(home, 'art-pack')
    target = os.path.join(root, PACK_NAME)
    making = target + '.making'
    say('  The pack goes to: %s' % target)
    if os.path.isdir(root):
        tidy_leftovers(root)
    created, folder = [], root
    while not os.path.isdir(folder) and os.path.dirname(folder) != folder:
        created.append(folder)
        folder = os.path.dirname(folder)
    state = pack_state(target)
    if state == 'other':
        raise Stop('%s exists but is not a finished pack, so I leave it alone. Rename or delete that folder, '
                   'then run this again.' % target)
    if os.path.lexists(target + '.old'):
        raise Stop('%s is left from an earlier run and could not be removed (a file in it may be in use), or it is '
                   'not a pack of this Maker. Delete that folder, then run this again.' % (target + '.old'))
    if os.path.lexists(making):
        raise Stop('%s is there and is not a stopped run of this Maker, or another Maker window is working now. '
                   'Close other Maker windows; if none is open, delete that folder, then run this again.' % making)
    remove_old_work(home)
    work = None
    try:
        work = make_work(home)
        say('  Checking the picture enlarger on your graphics card ...')
        check_upscaler(work)
        say('  It works.')
        existing = home
        while not os.path.isdir(existing) and os.path.dirname(existing) != existing:
            existing = os.path.dirname(existing)
        free = min(shutil.disk_usage(existing).free, shutil.disk_usage(work).free)
        if free < NEED_FREE:
            raise Stop('there is not enough free disk space: %.1f GB free, about 1 GB needed.' % (free / 1e9))
        if state == 'complete':
            say('  A pack made earlier is there; it is replaced only when the new one is finished.')
        try:
            os.makedirs(making)
        except FileExistsError:
            raise Stop('%s appeared just now: another Maker window is working. Close it, or wait until it is done.'
                       % making)
        try:
            started = time.perf_counter()
            lib.atomic_json(os.path.join(making, MADE_BY), {'maker': MAKER_VERSION, 'pid': os.getpid(),
                                                            'started': time.strftime('%Y-%m-%dT%H:%M:%S')})
            records = build(apk, making, os.path.join(work, 'run'))
            manifest = lib.write_manifest(making)
            say('  Checking the new pack ...')
            entries, files = verify(making)
            done = sum(1 for r in records.values() if r.get('status') == 'done')
            lib.atomic_json(os.path.join(making, MADE_BY), {
                'maker': MAKER_VERSION, 'pid': os.getpid(), 'made': manifest['made'],
                'minutes': round((time.perf_counter() - started) / 60, 1),
                'sheets': len(records), 'in_pack': done, 'left_out': len(records) - done, 'keys': entries})
            while True:
                if not wait_until_closed():
                    raise Stop('the game was still running, so the new pack was not put in place.')
                try:
                    swap(making, target)
                    break
                except InUse:
                    say('  A file of the earlier pack is in use by another program (the game, a picture viewer or '
                        'a virus scanner?).')
                    try:
                        input('  Close that program, then press Enter (or close this window to stop): ')
                    except EOFError:
                        raise Stop('a file of the earlier pack was in use, so the new pack was not put in place. '
                                   'Close the program that uses it, then run this again.')
        except NotMine:
            raise
        except BaseException:
            remove_tree(making)
            raise
    finally:
        if work:
            shutil.rmtree(work, ignore_errors=True)
        for folder in created:              # a stopped run leaves no empty folders behind
            try:
                os.rmdir(folder)
            except OSError:
                pass
    say('')
    say('  DONE. %d of %d picture sheets are sharper now (%d pictures in the pack).' % (done, len(records), entries))
    say('  The Community Update uses them the next time you start the game.')
    say('  To go back to the normal pictures, delete the folder: %s' % target)
    return 0


def main(argv, environ=None):
    environ = os.environ if environ is None else environ
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors='replace')     # a log sent to a file or pipe must not fail on any letter
        except Exception:
            pass
    STATE['swapped'] = False
    try:
        return run(argv, environ)
    except Stop as stop:
        say('')
        say('  STOPPED: %s' % stop)
        say('  Nothing was changed.')
        return 1
    except KeyboardInterrupt:
        say('')
        if STATE['swapped']:
            say('  STOPPED by you, after the new pack was put in place: it is complete and will be used.')
        else:
            say('  STOPPED by you. Nothing was changed.')
        return 1
    except Exception as problem:     # unexpected: the half-made pack is already removed and a swap is undone
        say('')
        say('  STOPPED by an unexpected problem: %s: %s' % (type(problem).__name__, problem))
        say('  Your game and your saves were not touched. Please tell us on Discord, with these last lines.')
        return 1


try:
    import art_pack_lib as lib  # noqa: E402  (beside this file; needs Pillow)
except Exception as problem:   # a broken or partly extracted Maker
    print('  STOPPED: a part of the Maker is missing or damaged (%s). Extract the whole zip again.' % problem)
    print('  Nothing was changed.')
    sys.exit(1)

if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
