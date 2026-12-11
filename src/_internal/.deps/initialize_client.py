"""Local package loader (KL's copy of Nemo's Reef Revival, 2026-12-06).

The game looks in this .deps folder first. This file runs the game's own, unchanged initialize_client module from
the packaged bundle, then calls nemo_local_fixes.apply() (measuring, and the optional fixes behind their switches).
Undo with "Uninstall Update.cmd", not by deleting this folder: a reef that owns
one of the update's new items does not load without it and needs its save from before the update.
NEMO_LOCAL_FIXES=0 runs the original game with none of the local code, the server part included (same warning).

All names of this loader start with _nemo_ so they cannot collide with a name of the original module, which is
executed in this same namespace.
"""
import os as _nemo_os
import sys as _nemo_sys

_nemo_os.environ.pop('NEMO_FREESHOP_STORE', None)   # a restart inherits the old run's; only this run's fix may set it


def _nemo_say(text):
    """Print when there is a console; a windowed program may have none (sys.stdout is then None)."""
    try:
        print(text, flush=True)
    except Exception:
        pass


def _nemo_problem(text):
    """Tell the console and leave a line in <game data>/reports/local-fixes-problems.txt. Never raises."""
    _nemo_say(text)
    try:
        import time
        import desktop_paths
        folder = _nemo_os.path.join(_nemo_os.fspath(desktop_paths.desktop_directory()), 'reports')
        _nemo_os.makedirs(folder, exist_ok=True)
        with open(_nemo_os.path.join(folder, 'local-fixes-problems.txt'), 'a', encoding='utf-8') as output:
            output.write(time.strftime('%Y-%m-%d %H:%M:%S') + '\n' + text + '\n\n')
    except Exception:
        pass


def _nemo_usable(spec, name, own_file, frozen_only):
    """(code, origin) when the spec is the bundle's own copy of the module, else None."""
    loader = getattr(spec, 'loader', None)
    if loader is None or not hasattr(loader, 'get_code'):
        return None
    if frozen_only and type(loader).__name__ != 'PyiFrozenLoader':
        return None
    origin = getattr(spec, 'origin', None)
    if origin and own_file:
        try:
            if _nemo_os.path.normcase(_nemo_os.path.abspath(origin)) == _nemo_os.path.normcase(_nemo_os.path.abspath(own_file)):
                return None     # that is this very file, not the original
        except Exception:
            pass
    code = loader.get_code(name)
    if code is None:
        return None
    return code, origin


def _nemo_original(name, own_file):
    """Find the bundle's own compiled copy of module `name`."""
    top = getattr(_nemo_sys, '_MEIPASS', None)
    if top is None:
        raise ImportError('the local fix loader only runs inside the packaged game')
    # First way: ask each path hook for a finder of the bundle folder; the packager's hook answers with its
    # frozen finder, whose find_spec gives a spec with a PyiFrozenLoader.
    for hook in list(_nemo_sys.path_hooks):
        try:
            found = _nemo_usable(hook(top).find_spec(name), name, own_file, True)
        except ImportError:
            continue
        except Exception:
            continue
        if found is not None:
            return found
    # Second way: the ordinary path search with this folder left out.
    try:
        from importlib.machinery import PathFinder
        own_folder = _nemo_os.path.normcase(_nemo_os.path.abspath(_nemo_os.path.dirname(own_file))) if own_file else None
        path = [entry for entry in _nemo_sys.path
                if not isinstance(entry, str)
                or _nemo_os.path.normcase(_nemo_os.path.abspath(entry or '.')) != own_folder]
        found = _nemo_usable(PathFinder.find_spec(name, path), name, own_file, False)
        if found is not None:
            return found
    except Exception:
        pass
    raise ImportError(f'the original {name} module was not found in the game bundle')


def _nemo_run_original(namespace):
    """Execute the bundle's own compiled copy of this module in this module's namespace."""
    name = namespace['__name__']
    own_file = namespace.get('__file__')
    try:
        code, origin = _nemo_original(name, own_file)
    except ImportError as error:
        # Nothing to run: the game cannot start. Leave a line in the problems file and say how to undo.
        folder = _nemo_os.path.dirname(own_file) if own_file else _nemo_os.path.join('_internal', '.deps')
        text = ('%s. The local package is in the way: close the game, delete the folder %s and start the game again '
                '(a reef that owns one of the update\'s new items then needs its save from before the update).'
                % (error, folder))
        _nemo_problem(text)
        raise ImportError(text) from None
    if origin:
        namespace['__file__'] = origin
    exec(code, namespace)


if _nemo_os.environ.get('NEMO_LOCAL_FIXES') != '0':
    # The server part must not hang on another file: a reef that owns a new item does not load without it.
    _nemo_server_part = (('NEMO_SRV_COLOURS', '1'), ('NEMO_SRV_COLOURS_TIERS', '12'), ('NEMO_SRV_HUD', '1'),
                         ('NEMO_SRV_PACE', '1'), ('NEMO_SRV_NURSERY', '1'), ('NEMO_SRV_RARE', '1'),
                         ('NEMO_SRV_XMAS', '1'), ('NEMO_SRV_NEWS', '1'), ('NEMO_SRV_BOOK', '1'),
                         ('NEMO_SRV_GUESTS', '1'), ('NEMO_SRV_FREESHOP', '1'))
    if _nemo_os.environ.get('NEMO_FULL_UPDATE') != '0':
        for _nemo_name, _nemo_value in _nemo_server_part:
            _nemo_os.environ.setdefault(_nemo_name, _nemo_value)
    # The full update's switches (nemo_full_update.py), before the server is started and the engine chosen.
    try:
        import nemo_full_update as _nemo_full_update
        _nemo_full_update.apply()
    except Exception as _nemo_error:
        _nemo_problem('The full update\'s switches could not be set; the server part is on, the PC-side fixes may be off: %s: %s'
                      % (type(_nemo_error).__name__, _nemo_error))

_nemo_run_original(globals())

if _nemo_os.environ.get('NEMO_LOCAL_FIXES') != '0':
    try:
        import nemo_local_fixes as _nemo_fixes
        _nemo_fixes.apply()
    except Exception as _nemo_error:  # broken local code must never stop the game: report it and run the original
        _nemo_text = 'Local fixes could not be applied; the original game runs unchanged: %s: %s' % (
            type(_nemo_error).__name__, _nemo_error)
        try:
            import traceback as _nemo_traceback
            _nemo_text += '\n' + _nemo_traceback.format_exc()
        except Exception:
            pass
        _nemo_problem(_nemo_text)
else:
    _nemo_say('Local fixes switched off for this run (NEMO_LOCAL_FIXES=0).')
