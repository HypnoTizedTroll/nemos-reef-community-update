"""Local server fixes (KL's copy of Nemo's Reef Revival, 2026-12-06). Goes in <game folder>/server/.

The game's private server process looks in the "server" folder beside NemosReef.exe before its own bundle
(portable.py puts that folder first on sys.path). This file runs the game's own, unchanged nemo_server module from
the packaged bundle in this module's namespace, then applies the fixes below. Each fix has its own switch, is
installed inside its own try/except and leaves the original function in place if it cannot be installed.

Undo with "Uninstall Update.cmd". A reef that owns one of the new items
(NURSERY, RARE) does not load without this file and those switches: it then needs its save from before the update.
NEMO_LOCAL_FIXES=0 runs the original server with none of the local code applied.

Switches (each of these eight fixes is ON unless its variable is set to 0):
  NEMO_SRV_STATUS   the freeze fix: an answer to the game's queued actions carries the player's status (coins,
                    level and so on) only when it changed, not every 10 seconds; an open Nursery or shop refreshes
                    every card each time a status arrives. Still sent: in the first two answers after a game start,
                    a visit, an error or anything out of step, and when none went out for NEMO_SRV_STATUS_EVERY
                    seconds (default 120, 30 to 3600, 0 = never)
  NEMO_SRV_ANEMONE  new reefs and the visited starter reef keep all three pieces of Nemo's anemone home
                    (Peach's house stays out: building it is a level-20 quest); a reef made before, with the cup
                    only, gets the missing pieces once at game start if the cup stands where the level put it
                    (a cup the player moved, stored or sold is left alone). Such a reef, or one already whole, is
                    then marked "nemoAnemoneRepaired" and never changed again (a piece sold later stays sold)
  NEMO_SRV_Q1       seed quests are no longer finished silently by the server during play; the game's own report
                    finishes them (seed recovery stays at game start, as in the Linux build)
  NEMO_SRV_Q2       a restart no longer counts the same grown plant or built house again for a grow/build quest
  NEMO_SRV_Q3       "grow any coral/plant" quests are not credited from plants that were already in the reef
  NEMO_SRV_PLACE    "place N plants on a Patch" quests: after each move onto a Patch the game gets the message it
                    counts them from (type 17, which the original never sends; held during a friend visit), and at
                    game start they are credited from what stands on the Patches
  NEMO_SRV_VISIT    while a friend's reef is shown, "finished growing/building" messages for the own reef wait
                    until the player is home again
  NEMO_SRV_PARENTWATCH  the server child ends by itself when the game process that started it is gone (the game
                    ended hard: closed while not responding, a crash, Task Manager), after a request or save in
                    progress has finished; a server started by anything but the game itself is not watched

Eleven switches work the other way round: each is OFF unless its variable is exactly 1.
  NEMO_SRV_ALIVE    fallback for the same freeze: the game asks "anything new?" every NEMO_SRV_ALIVE_SECONDS
                    (default 60, 10 to 600) instead of every 10 seconds; "finished growing/building" messages then
                    arrive with that delay when the player does nothing else (the game downloads its item data once
                    more; nothing is written into the save)
  NEMO_SRV_COLOURS  gives a colour to corals and plants that the rebuilt game data leaves white (the game then
                    downloads its item data once more; nothing is written into the save)
                    NEMO_SRV_COLOURS_TIERS, only read when the switch is on: which groups of the colour table are
                    used. Not set: group 1 (colours with some evidence). 12 adds group 2 (guesses), 123 also
                    group 3 (Snowy Moss and Green-shaded Moss, drawn blue today).
  NEMO_SRV_HUD      the eye button hides the buttons and counters until it is pressed again, or at the latest
                    after NEMO_SRV_HUD_SECONDS (default 600, 10 to 3600); without it they come back at once (the
                    game downloads its item data once more; nothing is written into the save)
  NEMO_SRV_PACE     a slower game nearer the original (revival economy only): plant numbers between the classic
                    ones and today's (NEMO_SRV_PACE_DIAL 0..100, default 25), slower levels above 7 (NEMO_SRV_PACE_XP
                    0..100, default 70; a reef keeps today's XP thresholds up to its level and stores that level as
                    "nemoPaceXpFrom"), story quests pay as written in story.json, one of each Tank Gang house (sold
                    from its quest's level, so a quest opened in play finds it), early items back to the fan wiki's level, reef areas at the original
                    levels, homework harvests capped, the Nursery shows items up to 3 levels ahead and GET IT EARLY
                    costs 10 x the price plus 25 free algae, Mystery Seeds too (the game downloads its item data once more)
  NEMO_SRV_NURSERY  the Nursery also sells the 27 items of the original game's Nursery that the revival never
                    priced, at the original level and price (the game downloads its item data once more). Keep it
                    on once a reef owns one: with it off (menu letter 7, an older package, the plain revival) the
                    game stops while loading a reef that owns one of the 10 new colour versions or holds a full
                    Patch of Blue Bubble, Egg Shell, Cat's Paw, Orange Table, Violet Plateau or White Tube Sponge
  NEMO_SRV_RARE     the original game's rare plants the revival lacks grow from the Mystery Seeds again (Orange and
                    Mint Water Hyssop, White Sea Nymph, Red Feather Star, White Mermaid's Fan, Blue Kelp on Rock),
                    each bringing its rare fish (White Clown Frogfish is new), the Current of Change event gives
                    the new Short Mint Seamoth, and the Orange Dusky Batfish and White Lionfish are drawn orange
                    and white (the game downloads its item data once more). A reef that owns one of these 8 new
                    colour versions must keep this switch on: without it the game stops while loading the reef
  NEMO_SRV_XMAS     the original game's Christmas extras during the revival's Christmas window (8-31 December,
                    by the PC's own date, the same clock as the homework's day): Mr. Ray's homework is extra
                    easy (each count halved, at least 1; rewards unchanged; one already opened that day is kept,
                    also when the switch changes) and says so, and on 20 December every treasure chest opens for
                    free and more of them come (the game downloads its item data once more at each change: the
                    PC's midnight of 8, 20, 21 December and 1 January). NEMO_SRV_XMAS_TEST_CHESTS=1 (tests only,
                    no start sets it) makes it a chest day now, on a copy of a save only
  NEMO_SRV_NEWS     the game's own "What's new" message shows this update's changes once (the game remembers
                    each page it has shown; a new text is shown again). The lines are _NEMO_NEWS_ITEMS: only
                    those whose builds ship in the same install (_NEMO_NEWS_SHIPS) and whose server switches
                    are on; none in the safety start (NEMO_FULL_UPDATE=0, menu choice 3). The game downloads its
                    item data and texts once more. Nothing is written into the save
  NEMO_SRV_BOOK     the collection book lists only fish the game can give: 15 plain "base" fish, the guest crab and
                    the gold seahorse leave it (the Orange Ordinary Fish stays: Bruce's game needs it); a fish that a
                    reef holds or the story gives stays; the visited starter reef shows look-alikes (the game
                    downloads its item data once more; nothing is written into the save)
  NEMO_SRV_GUESTS   Crush and Squirt arrive at level 6 and Deb at 33, as players saw in the original game (their
                    quests and houses open then); guest fish come one at a time, in the Revival's order, from the
                    levels players reported (5 and 11 by several, 15 by two, 9, 18, 21, 23, 25, 31, 36, 38, 40 by
                    one forum post) and our guess for the last five (43, 46, 48, 50, 53); a guest whose plants
                    unlock later comes when they do; reefs keep the friends and guests they have
  NEMO_SRV_FREESHOP the game's own Treasures Cave offers free packs with the original pack art: the Family Pack
                    (all three currencies) and one pack per tab, the amounts growing with the reef's level
                    (_NEMO_FREESHOP_PACKS), one free claim per reef per day (the PC's midnight); nothing is given
                    without a tap and an unused day is not saved up. Only while the PC side's NEMO_FIX_FREESHOP=1
                    runs (not in the safety start): the plain game stops when its shop holds a pack. The last claim
                    day and count are stored in the save as "nemoFreeShop"

Problems are written, one plain entry each, to <game data>/reports/local-fixes-problems.txt (never into
server-data). All names of this file start with _nemo_ / _NEMO_ so they cannot collide with a name of the
original module, which is executed in this same namespace. Runs on Python 3.12 to 3.14.
"""
import os as _nemo_os
import sys as _nemo_sys

_NEMO_STATE = {'on': {}, 'results': {}, 'counters': {}, 'reported': {}, 'after_init': [], 'local': None}


def _nemo_say(text):
    """Print when there is a console or log; never raises."""
    try:
        print(text, flush=True)
    except Exception:
        pass


def _nemo_reports_folder():
    """<game data>/reports. The server gets its data folder as --data <game data>/work/play/server-data (play.py);
    the reports folder is beside "work". Falls back to desktop_paths, the way portable.py finds its log folder."""
    try:
        argv = [a for a in (getattr(_nemo_sys, 'argv', None) or []) if isinstance(a, str)]
        data = None
        for index, arg in enumerate(argv):
            if arg == '--data' and index + 1 < len(argv):
                data = argv[index + 1]
            elif arg.startswith('--data='):
                data = arg[len('--data='):]
        if data:
            full = _nemo_os.path.abspath(data)
            play = _nemo_os.path.dirname(full)
            work = _nemo_os.path.dirname(play)
            root = _nemo_os.path.dirname(work)
            names = [_nemo_os.path.basename(x).lower() for x in (full, play, work)]
            if names == ['server-data', 'play', 'work'] and root and root != work:
                return _nemo_os.path.join(root, 'reports')
    except Exception:
        pass
    try:
        import desktop_paths
        return _nemo_os.path.join(_nemo_os.fspath(desktop_paths.desktop_directory()), 'reports')
    except Exception:
        return None


def _nemo_problem(text, key=None):
    """Tell the log and leave an entry in <game data>/reports/local-fixes-problems.txt. Never raises.
    With a key, the same problem is written at most three times per run (it could repeat on every request)."""
    try:
        if key is not None:
            seen = _NEMO_STATE['reported'].get(key, 0) + 1
            _NEMO_STATE['reported'][key] = seen
            if seen > 3:
                return
        text = 'server: ' + str(text)
        _nemo_say(text)
        folder = _nemo_reports_folder()
        if not folder:
            return
        import time
        _nemo_os.makedirs(folder, exist_ok=True)
        with open(_nemo_os.path.join(folder, 'local-fixes-problems.txt'), 'a', encoding='utf-8') as output:
            output.write(time.strftime('%Y-%m-%d %H:%M:%S') + '\n' + text + '\n\n')
    except Exception:
        pass


def _nemo_error_text(what, error):
    text = '%s: %s: %s' % (what, type(error).__name__, error)
    try:
        import traceback
        text += '\n' + ''.join(traceback.format_exception(type(error), error, error.__traceback__))
    except Exception:
        pass
    return text


# ---------------------------------------------------------------------------------------------- the loader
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
            if (_nemo_os.path.normcase(_nemo_os.path.abspath(origin))
                    == _nemo_os.path.normcase(_nemo_os.path.abspath(own_file))):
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
    # frozen finder (PyiFrozenFinder), whose find_spec gives a spec with a PyiFrozenLoader.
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
        own_folder = (_nemo_os.path.normcase(_nemo_os.path.abspath(_nemo_os.path.dirname(own_file)))
                      if own_file else None)
        path = [entry for entry in _nemo_sys.path
                if not isinstance(entry, str)
                or _nemo_os.path.normcase(_nemo_os.path.abspath(entry or '.')) != own_folder]
        found = _nemo_usable(PathFinder.find_spec(name, path), name, own_file, False)
        if found is not None:
            return found
    except Exception:
        pass
    raise ImportError('the original %s module was not found in the game bundle' % name)


def _nemo_run_original(namespace):
    """Execute the bundle's own compiled copy of this module in this module's namespace."""
    name = namespace['__name__']
    own_file = namespace.get('__file__')
    try:
        code, origin = _nemo_original(name, own_file)
    except ImportError as error:
        # Nothing to run: the server cannot start, and the game then says "The local server could not start".
        folder = _nemo_os.path.dirname(own_file) if own_file else 'server'
        text = ('%s. The local server fixes are in the way: close the game, delete the folder %s and start the '
                'game again (a reef that owns one of the update\'s new items then needs its save from before the '
                'update).' % (error, folder))
        _nemo_problem(text)
        raise ImportError(text) from None
    if origin:
        namespace['__file__'] = origin
    exec(code, namespace)


_nemo_run_original(globals())


# ---------------------------------------------------------------------------------------------- shared tools
def _nemo_count(name, amount=1):
    counters = _NEMO_STATE['counters']
    counters[name] = counters.get(name, 0) + amount


def _nemo_local():
    local = _NEMO_STATE['local']
    if local is None:
        import threading
        local = _NEMO_STATE['local'] = threading.local()
    return local


def _nemo_patch(journal, owner, name, new):
    """Replace owner.name and remember how to put the old one back."""
    old = owner.__dict__[name] if isinstance(owner, type) and name in owner.__dict__ else getattr(owner, name)
    setattr(owner, name, new)
    journal.append(lambda: setattr(owner, name, old))


def _nemo_after_init(journal, namespace, name, hook):
    """Run hook(game) after Game.__init__, each hook inside its own try/except."""
    hooks = _NEMO_STATE['after_init']
    if not _NEMO_STATE.get('init_wrapped'):
        game_class = namespace['Game']
        original = game_class.__init__

        def __init__(self, args):
            original(self, args)
            for hook_name, one in list(hooks):
                try:
                    one(self)
                except Exception as error:
                    _nemo_problem(_nemo_error_text('Fix %s could not be set up; that part runs as the original'
                                                   % hook_name, error))

        __init__._nemo_original = original
        game_class.__init__ = __init__
        _NEMO_STATE['init_wrapped'] = True

        def undo():
            game_class.__init__ = original
            _NEMO_STATE['init_wrapped'] = False
        journal.append(undo)
    entry = (name, hook)
    hooks.append(entry)
    journal.append(lambda: hooks.remove(entry) if entry in hooks else None)


def _nemo_track_endpoint(journal, namespace):
    """Remember, per thread, which endpoint Game.game is answering (startgame or a play request)."""
    if _NEMO_STATE.get('game_wrapped'):
        return
    game_class = namespace['Game']
    original = game_class.game
    local = _nemo_local()

    def game(self, endpoint, p):
        previous = getattr(local, 'endpoint', None)
        local.endpoint = endpoint
        try:
            return original(self, endpoint, p)
        finally:
            local.endpoint = previous

    game._nemo_original = original
    game_class.game = game
    _NEMO_STATE['game_wrapped'] = True

    def undo():
        game_class.game = original
        _NEMO_STATE['game_wrapped'] = False
    journal.append(undo)


# ---------------------------------------------------------------------------------------------- ANEMONE
_NEMO_ANEMONE_LAYERS = ('spec_house_nemo_2', 'spec_house_nemo_3')
_NEMO_STARTER_EXCLUDED = ('spec_house_peach',)


def _nemo_fix_anemone(journal, namespace):
    """level.iscn puts spec_house_nemo (cup), _2 (tentacles) and _3 (front lip) on one tile; the server drops _2
    and _3 from every starter reef. Keep them. Peach's house stays out (a level-20 quest builds it)."""
    zip_module, scene_module = namespace['zipfile'], namespace['iscn']

    def after_init(game):
        with zip_module.ZipFile(game.apk) as archive:
            entities = scene_module.entities(archive.read('assets/level.iscn'))
        starter = [e for e in entities if e['ipro'][:-5] not in _NEMO_STARTER_EXCLUDED]
        without = [e for e in starter if e['ipro'][:-5] not in _NEMO_ANEMONE_LAYERS]
        if without != list(game.starter):
            raise ValueError('the starter reef list is not the one this fix was written for')
        game.starter = starter

    _nemo_after_init(journal, namespace, 'ANEMONE', after_init)
    _nemo_fix_anemone_repair(journal, namespace)


_NEMO_ANEMONE_MARK = 'nemoAnemoneRepaired'
_NEMO_ENTITY_LISTS = ('corals', 'houses', 'decorations', 'livingPlants', 'ornamentalPlants', 'fishes', 'rarePlants',
                      'patches')


def _nemo_anemone_missing(w, places):
    """The layers an unmarked reef lacks (placed or stored layers count as there; () = whole), or None when it
    stays as it is: marked already, or no single cup standing on level.iscn's own tile and facing (sold, stored or
    moved by the player)."""
    if not isinstance(w, dict) or w.get(_NEMO_ANEMONE_MARK):
        return None
    entities = [e for name in _NEMO_ENTITY_LISTS for e in (w.get(name) or []) if isinstance(e, dict)]
    cups = [e for e in entities if e.get('prototypeId') == 'spec_house_nemo']
    x, z, mirror = places['spec_house_nemo']
    position = cups[0].get('position') if len(cups) == 1 else None
    if (not isinstance(position, dict) or cups[0].get('inventory') or position.get('x') != x
            or position.get('z') != z or position.get('transform', 0) != int(mirror)):
        return None
    owned = {e.get('prototypeId') for e in entities}
    return tuple(pid for pid in _NEMO_ANEMONE_LAYERS if pid not in owned)


def _nemo_fix_anemone_repair(journal, namespace):
    """A reef first made by the plain Revival (the normal way in) has the cup only, and starter_reef never runs for
    it again. At game start, add each missing layer once where level.iscn puts it, all or nothing; mark the reef.
    A reef already whole is only marked, so a layer the player sells later does not come back for free."""
    zip_module, scene_module = namespace['zipfile'], namespace['iscn']
    game_class, now_ms = namespace['Game'], namespace['now_ms']
    original = game_class.user_world
    _nemo_track_endpoint(journal, namespace)

    def after_init(game):
        with zip_module.ZipFile(game.apk) as archive:
            entities = scene_module.entities(archive.read('assets/level.iscn'))
        wanted = ('spec_house_nemo',) + _NEMO_ANEMONE_LAYERS
        found = [e for e in entities if e['ipro'][:-5] in wanted]
        places = {e['ipro'][:-5]: (e['x'], e['z'], bool(e['mirror'])) for e in found}
        if len(found) != 3 or len(set(places.values())) != 1:
            raise ValueError('level.iscn does not hold the one anemone this fix was written for')
        game._nemo_anemone_places = places

    def user_world(self, uid):
        w = original(self, uid)
        places = getattr(self, '_nemo_anemone_places', None)
        if w is None or places is None or getattr(_nemo_local(), 'endpoint', None) != 'startgame':
            return w
        try:
            missing = _nemo_anemone_missing(w, places)
            if missing == ():
                w[_NEMO_ANEMONE_MARK] = 1
            elif missing:
                import copy
                before = copy.deepcopy(w)
                try:
                    for pid in missing:
                        x, z, mirror = places[pid]
                        if not self.reef.add_entity(w, pid, x, z, mirror, now_ms()):
                            raise ValueError('the server does not know %s' % pid)
                    w[_NEMO_ANEMONE_MARK] = 1
                except BaseException:
                    w.clear()
                    w.update(before)
                    raise
                _nemo_count('ANEMONE layers added to an existing reef', len(missing))
        except Exception as error:
            _nemo_problem(_nemo_error_text('Fix ANEMONE could not repair the reef; it is left as it was', error),
                          'ANEMONE repair')
        return w

    user_world._nemo_original = original
    _nemo_patch(journal, game_class, 'user_world', user_world)
    _nemo_after_init(journal, namespace, 'ANEMONE repair', after_init)


# ---------------------------------------------------------------------------------------------- Q1 and Q3
_NEMO_PLANT_LISTS = ('corals', 'livingPlants', 'ornamentalPlants', 'rarePlants')


def _nemo_hide_unseeded(w):
    """Take plants that did not grow from a seed out of the plant lists; returns the full lists.
    Every list is read before the first one is changed, so a failure here leaves the world untouched."""
    full, seeded = {}, {}
    for name in _NEMO_PLANT_LISTS:
        entities = w.get(name)
        if isinstance(entities, list):
            full[name] = entities
            seeded[name] = [e for e in entities if isinstance(e, dict) and e.get('seedPrototypeId')]
    for name, entities in seeded.items():
        w[name] = entities
    return full


def _nemo_show_all(w, full):
    """Put the full plant lists back (same list objects, same order); anything added meanwhile is kept.
    The full list goes back first, for every list, before anything else is tried: the world is saved right
    after the recovery and must never be saved with plants left out."""
    shortened = {}
    for name, entities in full.items():
        current = w.get(name)
        if current is not entities:
            shortened[name] = current
            w[name] = entities
    for name, current in shortened.items():
        if isinstance(current, list):
            entities = full[name]
            known = {id(e) for e in entities}
            entities.extend(e for e in current if id(e) not in known)


def _nemo_recover_seeded_only(original, w, protos, finish):
    """Story.recover_seed_tasks, seeing only plants grown from seeds (its docstring: "from any seed"). The
    original collects the plants once, at its start; the lists are put back before any reward is paid, so
    quest_done sees the whole reef."""
    try:
        full = _nemo_hide_unseeded(w)
    except Exception as error:
        _nemo_problem(_nemo_error_text('Fix Q3 could not run; the original seed recovery ran instead', error), 'Q3')
        return original(w, protos, finish)
    shown = [False]

    def restoring_finish(q, r):
        if not shown[0]:
            _nemo_show_all(w, full)
            shown[0] = True     # only once the lists are really back: otherwise the finally below tries again
        return finish(q, r)

    try:
        return original(w, protos, restoring_finish)
    finally:
        if not shown[0]:
            _nemo_show_all(w, full)
            shown[0] = True


def _nemo_story_wraps(journal, namespace):
    """One wrapper around this server's Story.recover_seed_tasks, shared by Q1 and Q3."""
    if _NEMO_STATE.get('seed_wrap'):
        return
    local = _nemo_local()

    def after_init(game):
        story = game.story
        original = story.recover_seed_tasks

        def recover_seed_tasks(w, protos, finish):
            on = _NEMO_STATE['on']
            if on.get('Q1') and getattr(local, 'endpoint', None) not in (None, 'startgame'):
                _nemo_count('Q1 skipped during play')
                return None
            if on.get('Q3'):
                _nemo_count('Q3 seeded-only recovery')
                return _nemo_recover_seeded_only(original, w, protos, finish)
            return original(w, protos, finish)

        recover_seed_tasks._nemo_original = original
        story.recover_seed_tasks = recover_seed_tasks

    _nemo_after_init(journal, namespace, 'Q1/Q3', after_init)
    _NEMO_STATE['seed_wrap'] = True
    journal.append(lambda: _NEMO_STATE.__setitem__('seed_wrap', False))


def _nemo_fix_q1(journal, namespace):
    """/api runs reef.refresh, then Story.recover_seed_tasks: a seed plant that matures is credited and its quest
    finished by the server before the game can report it, and the game is never told (message type 6 is never
    sent). Skip the recovery outside startgame, as the Linux build does; the game's own questTaskSetState then
    gets questFinished: true."""
    _nemo_track_endpoint(journal, namespace)
    _nemo_story_wraps(journal, namespace)


def _nemo_fix_q3(journal, namespace):
    """A CID_GROW_ANY task without a named seed matches every mature plant of its category, starter and Nursery
    plants included. Count only plants grown from a seed (seedPrototypeId)."""
    _nemo_story_wraps(journal, namespace)


# ---------------------------------------------------------------------------------------------- Q2
def _nemo_trim_unstick(game, namespace, w, before, next_id, prequeued):
    """After the original unstick_quests: keep, of the completion messages it just added, only what each
    grow/build task still needs. The saved progress is the game's own last report; its "counter" counts down."""
    acts = namespace['actions']
    messages = w.get('messages')
    if not isinstance(messages, list) or len(messages) <= before:
        return
    added = messages[before:]
    keep = set()
    for q in w.get('quests', []):
        proto = game.story.quests.get(q['prototypeId'], {})
        for i, task in enumerate(proto.get('tasks', [])):
            st = next((t for t in q['tasks'] if t['tid'] == i + 1), {})
            if st.get('finished') or task['cid'] not in ('CID_GROWN', 'CID_BUILT') or len(task.get('params', [])) < 2:
                continue
            ready = []      # the same items, in the same order, as the original loop
            for lst in ('corals', 'livingPlants', 'ornamentalPlants', 'rarePlants', 'houses', 'decorations',
                        'patches'):
                for e in w.get(lst, []):
                    if e.get('prototypeId') != task['params'][1]:
                        continue
                    if task['cid'] == 'CID_GROWN' and e.get('state') in (acts.BUILT, acts.PRODUCING, acts.READY):
                        ready.append((acts.END_FEED, e['id']))
                    elif task['cid'] == 'CID_BUILT' and e.get('state') == acts.BUILT:
                        ready.append((acts.END_CONSTRUCT, e['id']))
            try:
                count = max(1, int(task['params'][0]))
                left = max(0, min(count, int((st.get('progress') or {}).get('counter', count))))
                waiting = sum(1 for item in ready if item in prequeued)
                wanted = min(len(ready), count) - (count - left) - waiting
            except (TypeError, ValueError):
                wanted = len(ready)     # unreadable progress: as the original
            for item in ready:
                if wanted <= 0:
                    break
                if item in prequeued:
                    continue            # already waiting in the queue; counted in "waiting"
                keep.add(item)          # (an item another task already keeps serves this task too)
                wanted -= 1
    kept = [m for m in added if (m.get('type'), (m.get('data') or {}).get('id')) in keep]
    if len(kept) == len(added):
        return
    for offset, message in enumerate(kept):
        message['id'] = next_id + offset
    w['messages'] = messages[:before] + kept
    w['nextMessageId'] = next_id + len(kept)
    _nemo_count('Q2 repeat messages held back', len(added) - len(kept))


def _nemo_fix_q2(journal, namespace):
    """unstick_quests (startgame) resends the completion message of every finished item that matches a running
    grow/build task, whatever the game has already counted, so every restart counts the same items again.
    Run it unchanged, then drop the messages a task no longer needs."""
    game_class = namespace['Game']
    original = game_class.unstick_quests

    def unstick_quests(self, w):
        try:
            messages = w.get('messages')
            before = len(messages) if isinstance(messages, list) else 0
            next_id = w.get('nextMessageId', 1)
            prequeued = {(m['type'], m['data'].get('id')) for m in (messages or [])
                         if isinstance(m.get('data'), dict)}
            ready = True
        except Exception as error:
            ready = False
            _nemo_problem(_nemo_error_text('Fix Q2 could not prepare; the original ran instead', error), 'Q2')
        result = original(self, w)
        if ready:
            try:
                _nemo_trim_unstick(self, namespace, w, before, next_id, prequeued)
            except Exception as error:
                _nemo_problem(_nemo_error_text('Fix Q2 could not trim; the messages stay as the original made '
                                               'them', error), 'Q2')
        return result

    unstick_quests._nemo_original = original
    _nemo_patch(journal, game_class, 'unstick_quests', unstick_quests)


# ---------------------------------------------------------------------------------------------- PLACE
_NEMO_ENTITY_UPGRADED = 17      # pushed message type read by EntityManager::processEntityUpgradeMessage


def _nemo_recover_patch_tasks(game, w, finish):
    """Credit running CID_MOVED_ON_PATCH tasks ("place N <plant> on a <patch>") from what stands on the Patches.
    The game counts this task only when it handles pushed message type 17 (EntityManager::
    processEntityUpgradeMessage -> EntityPatch::placePlantCompleted), which this server never sends. A lower
    bound from the saved patches, like the seed recovery: never raises a counter, finishes through task_state so
    the reward is paid exactly once."""
    story = game.story
    for entry in list(w.get('quests', [])):
        if entry.get('state') != 9:     # quests.RUNNING
            continue
        q = story.quests.get(entry.get('prototypeId'), {})
        changed, last_tid = False, None
        for tid, task in enumerate(q.get('tasks', []), 1):
            params = task.get('params', [])
            if task.get('cid') != 'CID_MOVED_ON_PATCH' or len(params) < 2:
                continue
            count, plant = int(params[0]), params[1]
            patch_kind = params[2] if len(params) > 2 else None
            saved = next((s for s in entry['tasks'] if s['tid'] == tid), None)
            if count <= 0 or saved is None or saved.get('finished'):
                continue
            placed = 0
            for patch in w.get('patches', []):
                if patch_kind and patch.get('prototypeId') != patch_kind:
                    continue
                if patch.get('plantPrototypeId') == plant:
                    placed += max(0, int(patch.get('plantCount', 0)))
            if placed <= 0:
                continue
            progress = saved.setdefault('progress', {})
            remaining = min(int(progress.get('counter', count)), max(0, count - placed))
            if remaining > 0 and progress.get('count') == count and progress.get('counter') == remaining:
                continue                # nothing new since the last start
            progress.update(count=count, counter=remaining, state=1, prototypeId=plant)
            if remaining == 0:
                saved['finished'] = True
            changed, last_tid = True, tid
            _nemo_count('PLACE tasks credited')
        if changed and all(s.get('finished') for s in entry['tasks']):
            story.task_state(w, {'id': entry['id'], 'tid': last_tid, 'finished': True}, finish)
            _nemo_count('PLACE quests finished')


def _nemo_whole(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _nemo_patch_move(reef, w, d):
    """Before Reef.a_placeEntityInPatch: (the plant's prototype id, the patch, its plant count) when the action
    names a plant and a Patch of this reef, else None."""
    if not isinstance(d, dict):
        return None
    plant_list, plant = reef.find(w, d.get('id'))
    patch_list, patch = reef.find(w, d.get('patchId'))
    if plant_list not in _NEMO_PLANT_LISTS or patch_list != 'patches':
        return None
    plant_id, count = plant.get('prototypeId'), patch.get('plantCount', 0)
    if not (isinstance(plant_id, str) and plant_id and _nemo_whole(patch.get('id')) and _nemo_whole(count)):
        return None
    return plant_id, patch, count


def _nemo_patch_message(before, out):
    """Message 17 for a move the server accepted (the Patch holds one plant more), with every key the game reads
    without a check: the Patch's id, "full" as the server decided it, and the moved plant's own prototype id (the
    quest names it, not the upgraded one)."""
    plant_id, patch, count = before
    if patch.get('plantCount') != count + 1:
        return None
    return _NEMO_ENTITY_UPGRADED, {'id': patch['id'], 'full': bool(out['full']), 'plantPrototypeId': plant_id}


def _nemo_drop_patch_messages(w):
    """At game start: a message 17 the game has not confirmed would be counted again by the restarted game, and
    _nemo_recover_patch_tasks has just credited the same plants from the saved Patches."""
    messages = w.get('messages')
    if not isinstance(messages, list):
        return
    kept = [m for m in messages if not (isinstance(m, dict) and m.get('type') == _NEMO_ENTITY_UPGRADED)]
    if len(kept) != len(messages):
        w['messages'] = kept
        _nemo_count('PLACE patch messages dropped at start', len(messages) - len(kept))


def _nemo_fix_place_messages(journal, namespace):
    """Reef.a_placeEntityInPatch moves the plant and queues nothing, so the game never counts "move N <plant> on
    the Patch" (EntityPatch::placePlantCompleted runs only for message 17) nor, for a full Patch, "grow the
    upgraded plant". Queue message 17 after each real move; the server's push_events sends it in the same reply.
    On any failure the reply is the original's and no message goes out."""
    reef_class = namespace['actions'].Reef
    original = reef_class.a_placeEntityInPatch

    def a_placeEntityInPatch(self, w, d, now):
        try:
            before = _nemo_patch_move(self, w, d)
        except Exception as error:
            before = None
            _nemo_problem(_nemo_error_text('Fix PLACE could not read the move; no Patch message is sent', error),
                          'PLACE message')
        out = original(self, w, d, now)
        if before is not None:
            try:
                message = _nemo_patch_message(before, out)
                if message is not None:
                    self.events.append(message)
                    _nemo_count('PLACE patch messages queued')
            except Exception as error:
                _nemo_problem(_nemo_error_text('Fix PLACE could not queue the Patch message; the reply is the '
                                               'original', error), 'PLACE message')
        return out

    a_placeEntityInPatch._nemo_original = original
    _nemo_patch(journal, reef_class, 'a_placeEntityInPatch', a_placeEntityInPatch)


def _nemo_fix_place(journal, namespace):
    """Runs right after Story.recover_collection_tasks, which the server calls only at startgame, before it
    builds the quest list of the reply. During play, message 17 (_nemo_fix_place_messages)."""
    _nemo_fix_place_messages(journal, namespace)

    def after_init(game):
        story = game.story
        original = story.recover_collection_tasks

        def recover_collection_tasks(w, protos, uid, log_path, finish):
            result = original(w, protos, uid, log_path, finish)
            try:
                _NEMO_PLACE_RECOVER[0](game, w, finish)
            except Exception as error:
                _nemo_problem(_nemo_error_text('Fix PLACE could not run; nothing was credited', error), 'PLACE')
            try:
                _nemo_drop_patch_messages(w)
            except Exception as error:
                _nemo_problem(_nemo_error_text('Fix PLACE could not drop the waiting Patch messages', error),
                              'PLACE drop')
            return result

        recover_collection_tasks._nemo_original = original
        story.recover_collection_tasks = recover_collection_tasks

    _nemo_after_init(journal, namespace, 'PLACE', after_init)


_NEMO_PLACE_RECOVER = [_nemo_recover_patch_tasks]


# ---------------------------------------------------------------------------------------------- VISIT
_NEMO_HELD_TYPES = (3, 4, 17)   # actions.END_CONSTRUCT, actions.END_FEED, PLACE's Patch message


def _nemo_fix_visit(journal, namespace):
    """friend_world sets w['visitedFriend'] and startgame clears it (finish_visit), but push_events and the /api
    reply ignore it: growth and construction completions of the player's own reef are delivered while the game
    shows the friend's reef, which comes with no quests. Keep those two message types out of the replies during
    a visit; they stay queued in the save and are delivered when the player is home again."""
    game_class = namespace['Game']
    local = _nemo_local()
    original_push = game_class.push_events
    original_envelope = game_class.envelope
    original_finish = game_class.finish_visit

    def push_events(self, w):
        try:
            local.visiting = isinstance(w, dict) and bool(w.get('visitedFriend'))
        except Exception:
            local.visiting = False
        return original_push(self, w)

    def envelope(self, body, req):
        try:
            if getattr(local, 'visiting', False):
                local.visiting = False
                messages = body.get('messages') if isinstance(body, dict) else None
                if isinstance(messages, list):
                    kept = [m for m in messages
                            if not (isinstance(m, dict) and m.get('type') in _NEMO_HELD_TYPES)]
                    if len(kept) != len(messages):
                        _nemo_count('VISIT messages held', len(messages) - len(kept))
                        if kept:
                            body['messages'] = kept
                        else:
                            del body['messages']
        except Exception as error:
            _nemo_problem(_nemo_error_text('Fix VISIT could not hold messages; the reply is the original',
                                           error), 'VISIT')
        return original_envelope(self, body, req)

    def finish_visit(self, w):
        was_visiting = isinstance(w, dict) and bool(w.get('visitedFriend'))
        result = original_finish(self, w)
        if was_visiting:
            try:    # a held "finished growing" message carries the plant's state: bring it up to date
                for message in w.get('messages', []):
                    data = message.get('data')
                    if message.get('type') == 4 and isinstance(data, dict):
                        _, entity = self.reef.find(w, data.get('id'))
                        if entity and entity.get('state') in (1, 6, 7) and data.get('state') != entity['state']:
                            data['state'] = entity['state']
            except Exception as error:
                _nemo_problem(_nemo_error_text('Fix VISIT could not refresh held messages', error), 'VISIT')
        return result

    push_events._nemo_original = original_push
    envelope._nemo_original = original_envelope
    finish_visit._nemo_original = original_finish
    _nemo_patch(journal, game_class, 'push_events', push_events)
    _nemo_patch(journal, game_class, 'envelope', envelope)
    _nemo_patch(journal, game_class, 'finish_visit', finish_visit)


# ---------------------------------------------------------------------------------------------- COLOURS
# The game tints one layer of each coral and plant picture with a colour the server names ("colorVariantId" on
# the prototype, looked up in "colorVariantList"). The rebuilt game data names none for a number of items, and
# the game then uses white. The table below adds those colours to the world definition the server builds.
#
# The lines between the two markers are a copy of fixes/package-extras/colours/nemo_colour_variants.py (from its
# TABLE_VERSION line to its end) with every top-level name given the _nemo_colour_ / _NEMO_COLOUR_ prefix. The
# copy is made and checked by tests/package/server/embed_colours.py; change the source, not the copy.
# >>> copied colour code: begin
_NEMO_COLOUR_TABLE_VERSION = '2026-12-06.1'

# Every colour id this module creates starts with this, so they can never be mistaken for the
# revival's own ids and are easy to find in a dumped definition.
_NEMO_COLOUR_ID_PREFIX = 'klfix_'

# (prototype id, graphical id it must have, colour id, (red, green, blue), tier, confidence, basis)
_NEMO_COLOUR_TABLE = (
    # ---- tier 1: evidence
    ('coral_cup', 'coral_cup', 'klfix_cup_apricot', (245, 186, 88), 1, 'medium',
     'pixels f5ba58 fbc770 face80 sampled from the 2014 fan-wiki picture COR_Cup_Coral.png '
     '(yellow-orange centre, pink edge); the most saturated sample is used'),
    ('coral_pillar', 'coral_pillar', 'klfix_pillar_lime', (164, 209, 84), 1, 'medium',
     'pixels 8bb83f a4d154 b1dc66 sampled from the 2014 fan-wiki picture COR_Pillar_Coral.png; '
     'the middle sample is used'),
    ('coral_finger', 'coral_finger', 'klfix_finger_red', (215, 50, 50), 1, 'low',
     '2014 fan-wiki picture COR_Finger_Coral.png seen as red by an earlier check; no pixel value '
     'was recorded, so the revival\'s own "red" is used'),
    ('coral_tentacle', 'coral_tentacle', 'klfix_tentacle_amber', (245, 170, 60), 1, 'low',
     '2014 fan-wiki picture COR_Tentacle_Coral.png seen as yellow-orange by an earlier check; no '
     'pixel value recorded; agrees with the orange ribs painted in the item\'s own top layer'),
    ('coral_psychadelic_tree', 'coral_psychadelic_tree', 'klfix_psychedelic_turquoise', (60, 200, 190), 1, 'low',
     '2014 fan-wiki picture COR_Psychedelic_Coral.png seen as turquoise by an earlier check; no '
     'pixel value recorded; agrees with the light-blue highlights in the item\'s own top layer'),
    ('coral_christmas_tree', 'coral_christmas_tree', 'klfix_christmas_tree_green', (80, 180, 60), 1, 'low',
     'a 2015 player list calls it "Grn Xmas tree"; the game names its siblings "Red" and "White" '
     'Christmas Tree Coral; no picture seen'),
    ('plant_giant_seabush_gold', 'plant_giant_seabush', 'klfix_seabush_gold', (230, 180, 40), 1, 'medium',
     'the game\'s own name "Giant Golden Seabush"; the revival\'s own "gold"'),
    ('orn_plant_bell_mauve', 'orn_plant_bell', 'klfix_bell_mauve', (200, 140, 210), 1, 'medium',
     'the game\'s own name "Mauve Bell Sea Pen"; shade chosen'),
    ('orn_plant_java_moss_saffron', 'orn_plant_java_moss', 'klfix_java_moss_saffron', (244, 196, 48), 1, 'medium',
     'the game\'s own name "Saffron Java Moss"; standard saffron'),
    ('orn_plant_sea_flower_ruby', 'orn_plant_sea_flower01', 'klfix_sea_flower_ruby', (200, 30, 80), 1, 'medium',
     'the game\'s own name "Ruby Sea Flower"; shade chosen'),
    ('orn_plant_seaweed_big_seagreen', 'orn_plant_big_seaweed', 'klfix_big_seaweed_seagreen', (60, 179, 113), 1, 'medium',
     'the game\'s own name "Big Sea-Green Seaweed"; standard medium sea green'),
    ('orn_plant_seaweed_big_yellowgreen', 'orn_plant_big_seaweed', 'klfix_big_seaweed_yellowgreen', (154, 205, 50), 1, 'medium',
     'the game\'s own name "Big Yellow-Green Seaweed"; standard yellow-green'),
    ('rare_plant_halimeda_orange', 'rare_plant_halimeda_plant', 'klfix_halimeda_pastel_orange', (255, 179, 71), 1, 'medium',
     'the game\'s own name "Pastel Orange Halimeda Plant"; standard pastel orange'),
    ('rare_plant_himanthalia_olive', 'rare_plant_himanthalia_elongata', 'klfix_himanthalia_olive', (150, 150, 50), 1, 'medium',
     'the game\'s own name "Olive Himanthalia Elongata"; a light olive'),
    # ---- tier 2: best guesses (no picture of the original was available)
    ('coral_fire', 'coral_fire', 'klfix_fire_orange', (240, 120, 50), 2, 'guess',
     'the item\'s own top layer is painted red-orange; real fire coral is mustard to orange'),
    ('plant_barrel_sponge', 'plant_barrel_sponge', 'klfix_barrel_brown', (190, 120, 70), 2, 'guess',
     'the item\'s own top layer is painted orange-brown; the coloured sibling is named "Rose", so '
     'the plain one is not rose; real barrel sponges are red-brown'),
    ('orn_plant_postelsia', 'orn_plant_postelsia', 'klfix_sea_palm_green', (120, 150, 60), 2, 'guess',
     'the item\'s own top layer is painted yellow-green; real sea palm is olive green'),
    ('coral_bamboo', 'coral_bamboo', 'klfix_bamboo_cream', (245, 225, 190), 2, 'guess',
     'nothing found; kept close to white on purpose (real bamboo coral polyps are white to cream)'),
    ('coral_pipe_organ', 'coral_pipe_organ', 'klfix_pipe_blue', (80, 140, 230), 2, 'guess',
     'the item\'s own top layer is painted blue and teal; nothing else found'),
    ('coral_vase', 'coral_vase', 'klfix_vase_violet', (170, 120, 220), 2, 'guess',
     'the item\'s own base is painted violet; the game names a sibling "Orange Vase Coral", so the '
     'plain one is not orange; nothing else found'),
    ('coral_tubipora', 'coral_pipe', 'klfix_tubipora_red', (210, 50, 60), 2, 'guess',
     'real Tubipora musica (organ-pipe coral) has a red skeleton; nothing else found'),
    # ---- tier 3: wrong colour copied from the base item (replace only this exact wrong value)
    ('orn_plant_moss_white', 'orn_plant_coral_04', 'klfix_moss_snowy', (240, 240, 235), 3, 'medium',
     'the game\'s own name "Snowy Moss"; it is drawn with the base item\'s blue'),
    ('orn_plant_moss_green', 'orn_plant_coral_04', 'klfix_moss_green', (80, 180, 60), 3, 'medium',
     'the game\'s own name "Green-shaded Moss"; it is drawn with the base item\'s blue'),
)

# Tier 3 replaces a colour only while the prototype still holds exactly this value.
_NEMO_COLOUR_REPLACES = {
    'orn_plant_moss_white': 'moss_blue',
    'orn_plant_moss_green': 'moss_blue',
}

# Tintable shop items that are left alone, with the reason.
_NEMO_COLOUR_UNRESOLVED = {
    'seed_coin': 'Mystery Seed: all three seeds share one picture; the original tints are not established',
    'seed_coin_expensive': 'Enigmatic Seed: as above',
    'seed_pearl': 'Extraordinary Mystery Seed: as above',
}

_NEMO_COLOUR_DEFAULT_TIERS = (1,)
_NEMO_COLOUR_KEYS = ('alpha', 'red', 'green', 'blue')


def _nemo_colour_table():
    """The data table as a list of dicts (for reports and tests)."""
    return [{'prototype': pid, 'graphical': gfx, 'colour_id': cid, 'rgb': tuple(rgb), 'tier': tier,
             'confidence': conf, 'basis': basis}
            for pid, gfx, cid, rgb, tier, conf, basis in _NEMO_COLOUR_TABLE]


def _nemo_colour_value(rgb):
    # same shape and key order as the server writes (quests.py add_items)
    return {'alpha': 255, 'red': int(rgb[0]), 'green': int(rgb[1]), 'blue': int(rgb[2])}


def _nemo_colour_prototype_lists(wd):
    """The lists the server itself treats as prototype lists (quests.py add_items)."""
    return [k for k in wd if isinstance(k, str) and (k.endswith('PrototypeList') or k == 'patchList')
            and isinstance(wd[k], list)]


def _nemo_colour_empty(value):
    return value is None or value == ''


def _nemo_colour_plan(wd, tiers=_NEMO_COLOUR_DEFAULT_TIERS):
    """Works out what apply() would do.  Never changes wd.

    Returns (ok, colours, patches, skipped, notes):
      colours  [colour-list entry to append]
      patches  [(prototype dict, prototype id, colour id, value it must hold now)]
      skipped  [(prototype id, reason)]
    ok is False when the definition does not look the way this module expects; then nothing is planned.
    """
    notes, skipped = [], []
    if not isinstance(wd, dict):
        return False, [], [], skipped, ['world definition is %s, not a dict' % type(wd).__name__]
    cvl = wd.get('colorVariantList')
    if not isinstance(cvl, list):
        return False, [], [], skipped, ['colorVariantList is missing or not a list']
    try:
        wanted_tiers = set(int(t) for t in tiers)
    except Exception:
        return False, [], [], skipped, ['tiers must be a sequence of 1, 2, 3']
    if not wanted_tiers <= {1, 2, 3}:
        return False, [], [], skipped, ['tiers must be a sequence of 1, 2, 3']

    existing = {}
    for entry in cvl:
        if not (isinstance(entry, dict) and isinstance(entry.get('id'), str) and isinstance(entry.get('color'), dict)):
            return False, [], [], skipped, ['colorVariantList holds an entry of an unknown shape']
        existing.setdefault(entry['id'], entry['color'])

    by_id = {}
    for key in _nemo_colour_prototype_lists(wd):
        for p in wd[key]:
            if isinstance(p, dict) and isinstance(p.get('id'), str):
                by_id.setdefault(p['id'], []).append(p)
    if not by_id:
        return False, [], [], skipped, ['no prototype lists found']

    colours, patches, planned_colours = [], [], {}
    for pid, gfx, cid, rgb, tier, _conf, _basis in _NEMO_COLOUR_TABLE:
        if tier not in wanted_tiers:
            continue
        targets = by_id.get(pid)
        if not targets:
            skipped.append((pid, 'no such prototype'))
            continue
        if any((p.get('graphicalId') or pid) != gfx for p in targets):
            skipped.append((pid, 'graphicalId is not %s' % gfx))
            continue
        want = _nemo_colour_value(rgb)
        have = existing.get(cid, planned_colours.get(cid))
        if have is not None and any(have.get(k) != want[k] for k in _NEMO_COLOUR_KEYS):
            skipped.append((pid, 'colour id %s already exists with another colour' % cid))
            continue
        # the prototype itself, and the plant a full Patch of it becomes (same picture)
        group = list(targets)
        twin_ids = []
        for p in targets:
            up = p.get('upgradePrototypeId')
            if isinstance(up, str) and up and up != pid and up not in twin_ids:
                twin_ids.append(up)
        for tid in twin_ids:
            for t in by_id.get(tid, []):
                if (t.get('graphicalId') or tid) == gfx:
                    group.append(t)
        todo = []
        for p in group:
            now = p.get('colorVariantId')
            if tier == 3:
                if now == _NEMO_COLOUR_REPLACES.get(pid):
                    todo.append((p, p['id'], cid, now))
                elif now != cid:
                    skipped.append((p['id'], 'holds %r, not the value this fix replaces' % (now,)))
            elif _nemo_colour_empty(now):
                todo.append((p, p['id'], cid, now))
            elif now != cid:
                skipped.append((p['id'], 'already has colour %r' % (now,)))
        if not todo:
            continue
        if have is None:
            entry = {'id': cid, 'color': want}
            colours.append(entry)
            planned_colours[cid] = want
        patches.extend(todo)
    return True, colours, patches, skipped, notes


def _nemo_colour_apply(wd, tiers=_NEMO_COLOUR_DEFAULT_TIERS):
    """Adds the missing colour variants to wd in place.  Never raises; all or nothing.

    Returns a report dict:
      ok       False when wd was left untouched because something was not as expected
      changed  True when wd was modified (the caller must then re-stamp the version)
      colours_added, prototypes_patched [(prototype id, colour id)], skipped [(id, reason)], notes
    """
    report = {'ok': False, 'changed': False, 'colours_added': [], 'prototypes_patched': [],
              'skipped': [], 'notes': [], 'table_version': _NEMO_COLOUR_TABLE_VERSION}
    try:
        ok, colours, patches, skipped, notes = _nemo_colour_plan(wd, tiers)
    except Exception as exc:  # a shape nobody thought of: leave everything alone
        report['notes'].append('planning failed, nothing changed: %r' % (exc,))
        return report
    report['skipped'] = list(skipped)
    report['notes'] = list(notes)
    if not ok:
        report['notes'].append('nothing changed')
        return report
    if not patches:
        report['ok'] = True
        report['notes'].append('nothing to do')
        return report

    cvl = wd['colorVariantList']
    length_before = len(cvl)
    undo = []
    try:
        cvl.extend(colours)
        for p, _pid, cid, _now in patches:
            had_key = 'colorVariantId' in p
            undo.append((p, had_key, p.get('colorVariantId')))
            p['colorVariantId'] = cid
    except Exception as exc:
        try:
            for p, had_key, old in reversed(undo):
                if had_key:
                    p['colorVariantId'] = old
                else:
                    p.pop('colorVariantId', None)
            del cvl[length_before:]
            report['notes'].append('applying failed and was undone, nothing changed: %r' % (exc,))
        except Exception as exc2:
            report['notes'].append('applying failed and the undo failed too: %r / %r' % (exc, exc2))
            report['changed'] = True
        return report
    report['ok'] = True
    report['changed'] = True
    report['colours_added'] = [c['id'] for c in colours]
    report['prototypes_patched'] = [(pid, cid) for _p, pid, cid, _now in patches]
    return report


def _nemo_colour_summary(report):
    """One line for a log file."""
    try:
        return 'colour variants %s: ok=%s changed=%s colours+%d prototypes+%d skipped=%d%s' % (
            report.get('table_version'), report.get('ok'), report.get('changed'),
            len(report.get('colours_added') or ()), len(report.get('prototypes_patched') or ()),
            len(report.get('skipped') or ()),
            ('; ' + '; '.join(str(n) for n in report.get('notes') or ())) if report.get('notes') else '')
    except Exception as exc:
        return 'colour variants: unreadable report (%r)' % (exc,)
# <<< copied colour code: end


def _nemo_colour_tiers(environment):
    """(groups of the table to use, complaint or None). NEMO_SRV_COLOURS_TIERS is made of the digits 1, 2, 3;
    not set or empty means group 1."""
    value = environment.get('NEMO_SRV_COLOURS_TIERS')
    if value is None or value == '':
        return (1,), None
    if isinstance(value, str) and len(value) <= 3 and all(c in '123' for c in value):
        return tuple(sorted({int(c) for c in value})), None
    return (1,), ('NEMO_SRV_COLOURS_TIERS is %r, which is not made of the digits 1, 2 and 3; only group 1 of the '
                  'colour table is used' % (value,))


def _nemo_colour_snapshot(wd):
    """Everything the colour fix may touch, so that it can be put back exactly."""
    colours = wd['colorVariantList']
    fields = []
    for key in _nemo_colour_prototype_lists(wd):
        for p in wd[key]:
            if isinstance(p, dict):
                fields.append((p, 'colorVariantId' in p, p.get('colorVariantId')))
    return {'list': colours, 'length': len(colours), 'fields': fields,
            'has_version': 'version' in wd, 'version': wd.get('version')}


def _nemo_colour_restore(wd, snapshot):
    """Put the definition back as it was when the snapshot was taken."""
    for p, had, old in snapshot['fields']:
        if not had:
            p.pop('colorVariantId', None)
        elif 'colorVariantId' not in p or p['colorVariantId'] != old:
            p['colorVariantId'] = old
    colours = snapshot['list']
    del colours[snapshot['length']:]
    if wd.get('colorVariantList') is not colours:
        wd['colorVariantList'] = colours
    if snapshot['has_version']:
        wd['version'] = snapshot['version']
    else:
        wd.pop('version', None)


def _nemo_colour_check(wd, snapshot, report):
    """After a change: new colours stand at the end of the list and carry this fix's prefix, and every prototype
    whose colour field changed now names a colour of this fix that is in the list. Raises when not."""
    colours = wd['colorVariantList']
    if colours is not snapshot['list']:
        raise ValueError('the colour list was replaced')
    old_ids = {entry.get('id') for entry in colours[:snapshot['length']]}
    new_ids = [entry.get('id') for entry in colours[snapshot['length']:]]
    if (len(new_ids) != len(report['colours_added']) or len(set(new_ids)) != len(new_ids)
            or any(not isinstance(i, str) or not i.startswith(_NEMO_COLOUR_ID_PREFIX) or i in old_ids
                   for i in new_ids)):
        raise ValueError('the new colour entries are not what was planned')
    known = old_ids | set(new_ids)
    changed = 0
    for p, had, old in snapshot['fields']:
        if ('colorVariantId' in p) == had and p.get('colorVariantId') == old:
            continue
        now = p.get('colorVariantId')
        if not isinstance(now, str) or not now.startswith(_NEMO_COLOUR_ID_PREFIX) or now not in known:
            raise ValueError('prototype %r got the colour %r, which is not one of this fix' % (p.get('id'), now))
        changed += 1
    if changed != len(report['prototypes_patched']):
        raise ValueError('%d prototypes changed, %d were planned' % (changed, len(report['prototypes_patched'])))


def _nemo_colour_into(wd, definitions, tiers):
    """Add the missing colours to one freshly built world definition and stamp its new version, or leave it
    exactly as it was. Returns the report of the copied code."""
    if not isinstance(wd, dict) or not isinstance(wd.get('colorVariantList'), list):
        raise ValueError('the world definition has no colour list')
    snapshot = _nemo_colour_snapshot(wd)
    try:
        report = _nemo_colour_apply(wd, tiers)
        if report.get('changed'):
            if not report.get('ok'):
                raise ValueError(_nemo_colour_summary(report))
            _nemo_colour_check(wd, snapshot, report)
            definitions.finish(wd)      # the version is a hash of the content: the game fetches the new one
    except BaseException:
        _nemo_colour_restore(wd, snapshot)
        raise
    return report


def _nemo_colour_problem(text):
    """One entry per run: the same failure would repeat for every definition the server builds (the normal
    one, the Kids one, and both again when a timed event ends)."""
    if _NEMO_STATE['reported'].get('COLOURS'):
        _nemo_count('COLOURS problems not written again')
        return
    _nemo_problem(text, 'COLOURS')


def _nemo_fix_colours(journal, namespace):
    """worlddef.build makes every definition this server sends (Game.__init__, publish_worlddefs for the normal
    and the Kids edition, and again when a timed event ends); the server always calls it through the module, so
    replacing the module's function covers all of them. The definitions sent per player level are deep copies
    of these, stamped again by the server itself."""
    definitions = namespace['worlddef']
    original = definitions.build
    if not callable(original) or not callable(definitions.finish):
        raise TypeError('worlddef.build or worlddef.finish is not a function')
    tiers, complaint = _nemo_colour_tiers(_nemo_os.environ)
    if complaint:
        _nemo_problem(complaint)

    def build(apk_path, story=None):
        wd = original(apk_path, story)
        try:
            report = _nemo_colour_into(wd, definitions, tiers)
            _nemo_count('COLOURS definitions changed' if report.get('changed') else 'COLOURS definitions left')
            line = 'Local server fix COLOURS, groups %s: %s' % (
                ''.join(str(t) for t in tiers), _nemo_colour_summary(report))
            if report.get('ok'):
                _nemo_say(line)
            else:
                _nemo_colour_problem(line + ' (the item colours stay as the original)')
        except Exception as error:
            _nemo_colour_problem(_nemo_error_text('Fix COLOURS could not run; the item colours stay as the '
                                                  'original', error))
        return wd

    build._nemo_original = original
    _nemo_patch(journal, definitions, 'build', build)


# ---------------------------------------------------------------------------------------------- HUD
def _nemo_hud_seconds(environment):
    """NEMO_SRV_HUD_SECONDS: whole seconds from 10 to 3600, default 600; 0, a negative number or anything that is
    not a whole number gives the default."""
    try:
        value = int(str(environment.get('NEMO_SRV_HUD_SECONDS', '600')).strip())
    except (TypeError, ValueError):
        return 600
    if value <= 0:
        return 600
    return min(3600, max(10, value))


def _nemo_fix_hud(journal, namespace):
    """OFF unless NEMO_SRV_HUD=1. The eye button hides the buttons and counters (GameScreen::setHudVisible); every
    frame GameScreen::update shows them again once globalSettings.hudHidingTimeout seconds have passed. worlddef.build
    does not send that key, the game reads 0, so they come back on the next frame and the button seems dead. This
    sets it to NEMO_SRV_HUD_SECONDS (default 600; pressing the eye again shows them at once) when it is missing or not
    a whole number above 0, and stamps the definition again as ALIVE does, so the game fetches the new one."""
    worlddef_module = namespace['worlddef']
    original_build = worlddef_module.build
    if not callable(original_build) or not callable(worlddef_module.finish):
        raise TypeError('worlddef.build or worlddef.finish is not a function')
    seconds = _nemo_hud_seconds(_nemo_os.environ)

    def build(*args, **kwargs):
        definition = original_build(*args, **kwargs)
        try:
            settings = definition.get('globalSettings') if isinstance(definition, dict) else None
            if not isinstance(settings, dict):
                _nemo_problem('Fix HUD found no globalSettings in the world definition; it is left as it was', 'HUD')
                return definition
            value = settings.get('hudHidingTimeout')
            if isinstance(value, int) and not isinstance(value, bool) and value > 0:
                _nemo_count('HUD left (the definition has its own hudHidingTimeout)')
                return definition
            had_key, had_version = 'hudHidingTimeout' in settings, 'version' in definition
            version = definition.get('version')
            settings['hudHidingTimeout'] = seconds
            try:
                worlddef_module.finish(definition)
            except BaseException:
                if had_key:
                    settings['hudHidingTimeout'] = value
                else:
                    del settings['hudHidingTimeout']
                if had_version:
                    definition['version'] = version
                else:
                    definition.pop('version', None)
                raise
            _nemo_count('HUD hiding time set to %d s' % seconds)
        except Exception as error:
            _nemo_problem(_nemo_error_text('Fix HUD could not set the hiding time of the eye button; the '
                                           'definition is the original', error), 'HUD')
        return definition

    build._nemo_original = original_build
    _nemo_patch(journal, worlddef_module, 'build', build)


# ---------------------------------------------------------------------------------------------- PACE
# >>> PACE: begin (2026-12-10; docs/superpowers/specs/2026-12-09-progression-pace-design.md, rework 2026-12-10)
_NEMO_PACE_HOUSES = ('spec_house_dory', 'spec_house_spring', 'spec_house_bloat', 'spec_house_bubble', 'spec_house_peach',
                     'spec_house_jacque', 'spec_house_gurgle', 'spec_house_deb', 'spec_house_gill')
_NEMO_PACE_PRICES = {'spec_house_bubble': 700}      # sand dollars, as the original-game video shows
_NEMO_PACE_HIDDEN = 999                             # visibleAtLevel no reef reaches (levels end at 60)
_NEMO_PACE_WINDOW = 3                               # the original Nursery showed locked items up to 3 levels ahead
_NEMO_PACE_EARLY = (10, 25)                         # the original GET IT EARLY: price x10 plus 25 free algae
# Fan-wiki unlock levels of the items the Revival opens earlier (diagnosis/2026-12-09_nursery-study, level_differences)
_NEMO_PACE_WIKI_LEVELS = {
    'coral_acropora': 7, 'coral_brain_silver': 54, 'coral_bubble_silver': 13, 'coral_christmas_tree': 9,
    'coral_christmas_tree_red': 47, 'coral_cup': 15, 'coral_fire': 14, 'coral_pillar_violet': 44,
    'coral_psychadelic_tree': 25, 'coral_ricordea_orange': 42, 'deco_bangia': 7, 'deco_boulder': 11,
    'deco_color_stones': 54, 'deco_mineral_hedge_golden': 40, 'deco_mollusk_shell': 42, 'deco_pavona': 8,
    'deco_sand_dunes': 17, 'deco_sand_dunes_2': 7, 'deco_shell': 23, 'deco_stone_tower': 12,
    'orn_plant_big_seaweed_green': 24, 'orn_plant_bonsai_green': 22, 'orn_plant_branches_silver': 14,
    'orn_plant_cactus_green': 19, 'orn_plant_cluster_seaweed_green': 9, 'orn_plant_eucheuma_blue': 37,
    'orn_plant_eucheuma_orange': 55, 'orn_plant_eucheuma_red': 34, 'orn_plant_heap_seamoss_orange': 22,
    'orn_plant_mangrove_green': 26, 'orn_plant_marine_shrub_green': 16, 'orn_plant_marine_shrub_pink': 25,
    'orn_plant_pillow_violet': 48, 'orn_plant_postelsia': 45, 'orn_plant_sea_blossom_pink': 16,
    'orn_plant_sea_flower_green': 25, 'orn_plant_sea_flower_indigo': 35, 'orn_plant_sea_flower_ruby': 31,
    'orn_plant_seabed_rose': 15, 'orn_plant_seaweed02_red': 27, 'orn_plant_seaweed_big_yellowgreen': 36,
    'orn_plant_seaweed_pink': 50, 'orn_plant_stems_orange': 43, 'plant_giant_kelp_red': 27,
    'plant_giant_seabush_gold': 45, 'plant_plateau_yellow': 6, 'plant_small_grass_yellow': 11,
    'plant_sponge_beds_red': 52, 'plant_table_red': 48, 'plant_tube_sponge_blue': 41}
# Reef areas at the original game's levels (fan wiki Reef_Expansions); the eighth has no original data
_NEMO_PACE_EXPANSIONS = [(4, 'tiles'), (13, 'tiles_2'), (20, 'tiles_3'), (23, 'tiles_4'), (33, 'tiles_5'),
                         (40, 'tiles_6'), (46, 'tiles_7'), (50, 'tiles_8')]
# The original's XP to reach a level, estimated (diagnosis/2026-12-09_video-survey): L7 seen, L18 and L24 from a blog
_NEMO_PACE_XP_POINTS = ((7, 1300), (18, 58900), (24, 201000))
_NEMO_PACE_PLANT_FIELDS = (('growingTime', 'duration', 1000), ('growingCycleCost', 'energy', 1),
                           ('producingTime', 'duration', 1000), ('producedReward', 'energy', 1),
                           ('producedReward', 'virtualMoney', 1))
_NEMO_PACE_HOMEWORK_MS = 12 * 3600 * 1000           # a day's homework asks for what ~12 h of harvests give
_NEMO_PACE_ANCHOR_KEY = 'nemoPaceXpFrom'


def _nemo_pace_settings(environment):
    """(plant dial, XP dial, notes). NEMO_SRV_PACE_DIAL 0..100 (0 = classic numbers, 100 = today's), default 25;
    NEMO_SRV_PACE_XP 0..100 (0 = today's XP table, 100 = the original estimate), default 70."""
    values, notes = [], []
    for name, default in (('NEMO_SRV_PACE_DIAL', 25), ('NEMO_SRV_PACE_XP', 70)):
        raw, value = environment.get(name), default
        if raw is not None and raw != '':
            try:
                value = int(str(raw).strip())
                if not 0 <= value <= 100:
                    raise ValueError
            except (TypeError, ValueError):
                value = default
                notes.append('%s is %r, not a whole number from 0 to 100; %d is used' % (name, raw, default))
        values.append(value)
    return values[0], values[1], notes


def _nemo_pace_mix(classic, today, dial, step=1):
    """classic at dial 0, today at dial 100, geometric between; rounded to step and kept between the two."""
    if dial <= 0 or classic == today:
        return classic
    if dial >= 100:
        return today
    if classic > 0 and today > 0:
        value = classic * (today / float(classic)) ** (dial / 100.0)
    else:
        value = classic + (today - classic) * dial / 100.0
    import math
    value = int(math.floor(value / step + 0.5)) * step
    return min(max(classic, today), max(min(classic, today), value))


def _nemo_pace_balance(original, dial):
    """economy.balance_prototype with the plant numbers set between classic (before it) and today (after it)."""
    def balance_prototype(p, item, profile):
        before = {(k, f): (p.get(k) or {}).get(f) for k, f, _ in _NEMO_PACE_PLANT_FIELDS}
        xp = (p.get('producedReward') or {}).get('xp')
        old_level = (_NEMO_STATE.get('pace_balance_levels') or {}).get(p.get('id'))
        if old_level is not None and isinstance(item, dict):
            item = dict(item, level=old_level)      # today's numbers are the Revival's at today's level
        result = original(p, item, profile)
        if profile != 'revival':
            return result
        try:
            c_wait, r_wait = before[('producingTime', 'duration')], (p.get('producingTime') or {}).get('duration')
            for key, sub, step in _NEMO_PACE_PLANT_FIELDS:
                c, r = before[(key, sub)], (p.get(key) or {}).get(sub)
                if _nemo_whole(c) and _nemo_whole(r) and c != r:
                    p[key] = dict(p[key], **{sub: _nemo_pace_mix(c, r, dial, step)})
            if _nemo_whole(xp) and _nemo_whole(c_wait) and c_wait > 0 and c_wait != r_wait:
                # the Revival's own rule: XP per hour never above the classic XP per hour
                wait = int(p['producingTime']['duration'])
                p['producedReward'] = dict(p['producedReward'], xp=int(xp) * wait // c_wait)
        except Exception as error:
            _nemo_problem(_nemo_error_text('Fix PACE could not set the numbers of %s; they are today\'s'
                                           % p.get('id'), error), 'PACE balance')
        return result

    balance_prototype._nemo_original = original
    return balance_prototype


def _nemo_pace_configure(original):
    """economy.configure_story, then story quests pay as story.json says (the original game's values): the Revival
    raise of sand dollars and algae is undone, its pearl raise kept. Bubble's Stone Chest gets its original price."""
    def configure_story(data, profile):
        saved = []
        for q in data.get('quests', []):
            reward = q.get('reward')
            if isinstance(reward, dict):
                saved.append((reward, {k: reward[k] for k in ('energy', 'virtualMoney') if k in reward}))
        result = original(data, profile)
        if profile != 'revival':
            return result
        for reward, old in saved:
            for key in ('energy', 'virtualMoney'):
                if key in old:
                    reward[key] = old[key]
                else:
                    reward.pop(key, None)
        for pid, coins in _NEMO_PACE_PRICES.items():
            item = data.get('items', {}).get(pid)
            if isinstance(item, dict) and isinstance(item.get('price'), dict):
                item['price'] = dict(item['price'], virtualMoney=coins)
        return result

    configure_story._nemo_original = original
    return configure_story


def _nemo_pace_item_level(pid, item):
    """The unlock level of one sold item with PACE: its own level, or the fan wiki's where that is later."""
    level = int(item.get('level', 1))
    return max(level, _NEMO_PACE_WIKI_LEVELS.get(pid, level))


def _nemo_pace_asks(data, prototype_tasks):
    """{quest id: items its tasks name}, fish combinations included (their centre and near items, Kids ones too)."""
    patterns = {pt.get('id'): pt for pt in data.get('patterns', []) if isinstance(pt, dict)}
    out = {}
    for q in data.get('quests', []):
        items = set()
        for task in q.get('tasks', []):
            params = task.get('params') or []
            if len(params) < 2:
                continue
            if task.get('cid') in prototype_tasks:
                items.add(params[1])
            elif task.get('cid') == 'CID_PATTERN':
                for name in (params[1], (q.get('kids') or {}).get('pattern')):
                    pt = patterns.get(name)
                    if pt:
                        items.add(pt.get('centralPrototype'))
                        items.update(pt.get('nearPrototypes') or [])
        out[q['id']] = items
    return out


def _nemo_pace_story_levels(data, prototype_tasks):
    """Every sold item of data["items"] to _nemo_pace_item_level, then every quest that is not a time event or
    homework and asks for a sold item above its own level moves up to that level. Works on whatever items are there
    (also ones added by other fixes); running it again changes nothing. Returns [(kind, id, old level, new level)]."""
    items = data.get('items', {})
    changes = []
    for pid, item in items.items():
        if isinstance(item, dict) and item.get('price'):
            new = _nemo_pace_item_level(pid, item)
            if new != int(item.get('level', 1)):
                changes.append(('item', pid, int(item.get('level', 1)), new))
                item['level'] = new
    asks = _nemo_pace_asks(data, prototype_tasks)
    for q in data.get('quests', []):
        if q.get('event') or q.get('homework'):
            continue
        need = [int(items[pid].get('level', 1)) for pid in asks.get(q['id'], ())
                if isinstance(items.get(pid), dict) and items[pid].get('price')]
        if need and max(need) > int(q.get('level', 1)):
            changes.append(('quest', q['id'], int(q.get('level', 1)), max(need)))
            q['level'] = max(need)
    return changes


def _nemo_pace_house_levels(data, prototype_tasks):
    """{house: the lowest level of a quest (not a time event or homework) that asks for it}."""
    out = {}
    for q in data.get('quests', []):
        if not (q.get('event') or q.get('homework')):
            for pid in _nemo_pace_asks({'quests': [q]}, prototype_tasks).get(q['id'], ()):
                if pid in _NEMO_PACE_HOUSES:
                    out[pid] = min(out.get(pid, _NEMO_PACE_HIDDEN), int(q.get('level', 1)))
    return out


def _nemo_pace_houses(wd, levels):
    """One of each Tank Gang house, sold from its quest's level (the game checks the level itself during play, so a
    quest that opens in play finds its house); no reef's own copy hides one (any hiding missed quests opening in play)."""
    for key, entries in wd.items():
        if not (key.endswith('PrototypeList') or key == 'patchList' or key == 'ingameShopItems'):
            continue
        for entry in entries if isinstance(entries, list) else ():
            pid = entry.get('prototypeId', entry.get('id')) if isinstance(entry, dict) else None
            if pid in _NEMO_PACE_HOUSES:
                entry.update(maxInstancesCount=1, visibleAtLevel=levels.get(pid, _NEMO_PACE_HIDDEN))


def _nemo_pace_window(wd, data, prototype_tasks):
    """Each sold item shows from 3 levels before it unlocks, or from the level of a quest (not a time event) that asks
    for it if that is earlier; the game hides an item below its visibleAtLevel (ShopManager::isPrototypeVisibeInShop).
    Only entries the Revival made visible from level 1 change; houses keep their own rule."""
    quests = {q.get('id'): q for q in data.get('quests', []) if isinstance(q, dict)}
    floor = {}
    for qid, items in _nemo_pace_asks(data, prototype_tasks).items():
        if not (quests.get(qid) or {}).get('event'):
            for pid in items:
                floor[pid] = min(floor.get(pid, _NEMO_PACE_HIDDEN), int(quests[qid].get('level', 1)))
    shown = {}
    for s in wd.get('ingameShopItems', []):
        pid = s.get('prototypeId') if isinstance(s, dict) else None
        if pid is not None and pid not in _NEMO_PACE_HOUSES and s.get('visibleAtLevel') == 1:
            shown[pid] = s['visibleAtLevel'] = max(1, min(int(s.get('requiredLevel', 1)) - _NEMO_PACE_WINDOW,
                                                          floor.get(pid, _NEMO_PACE_HIDDEN)))
    for key, entries in wd.items():
        if key.endswith('PrototypeList') or key == 'patchList':
            for entry in entries if isinstance(entries, list) else ():
                if isinstance(entry, dict) and entry.get('id') in shown and entry.get('visibleAtLevel') == 1:
                    entry['visibleAtLevel'] = shown[entry['id']]
    settings = wd.get('globalSettings')
    if isinstance(settings, dict):
        settings.update(getItEarlyCostMultiplier=_NEMO_PACE_EARLY[0], getItEarlyBonusAlgaeAmount=_NEMO_PACE_EARLY[1])


def _nemo_pace_xp_new(today, dial):
    """The new thresholds (index = level - 1) from today's: L1-7 today's, L8-24 today * (original / today) **
    (dial / 100) rounded to 100, from L25 today's shape scaled to the new L24."""
    import math
    if dial <= 0:
        return list(today)
    (l1, x1), (l2, x2), (l3, x3) = _NEMO_PACE_XP_POINTS

    def original(level):
        if level <= l2:
            return x1 * (x2 / float(x1)) ** ((level - l1) / float(l2 - l1))
        return x2 * (x3 / float(x2)) ** ((level - l2) / float(l3 - l2))

    def hundred(value):
        return int(math.floor(value / 100.0 + 0.5)) * 100
    new = list(today[:l1])
    for level in range(l1 + 1, min(len(today), l3) + 1):
        t = today[level - 1]
        new.append(hundred(t * (original(level) / float(t)) ** (dial / 100.0)))
    for level in range(l3 + 1, len(today) + 1):
        new.append(hundred(new[l3 - 1] * today[level - 1] / float(today[l3 - 1])))
    return new


def _nemo_pace_xp_table(today, new, anchor):
    """Today's thresholds up to the anchor level, then the new table's gaps."""
    a = min(len(today), max(anchor, _NEMO_PACE_XP_POINTS[0][0]))
    return [today[i] if i < a else today[a - 1] + new[i] - new[a - 1] for i in range(len(today))]


def _nemo_pace_fits(table, level, xp):
    return (_nemo_whole(level) and _nemo_whole(xp) and 1 <= level <= len(table) and table[level - 1] <= xp
            and (level == len(table) or xp < table[level]))


def _nemo_pace_anchor(reefs, today, new):
    """(anchor of the one table, {uid: anchor of that reef}). A reef keeps the anchor it stored while it still fits
    that table (it levelled with it), else its level (it levelled with today's table). None = reefs unknown: 60, i.e.
    today's table, so nothing can break."""
    if reefs is None:
        return len(today), {}
    lowest = _NEMO_PACE_XP_POINTS[0][0]
    own = {}
    for uid, (level, xp, stored) in reefs.items():
        if (_nemo_whole(stored) and lowest <= stored <= len(today)
                and _nemo_pace_fits(_nemo_pace_xp_table(today, new, stored), level, xp)):
            own[uid] = stored
        else:
            own[uid] = max(lowest, min(len(today), level if _nemo_whole(level) else 1))
    return max([lowest] + list(own.values())), own


def _nemo_pace_read_reefs(args):
    """{uid: (level, xp, stored anchor)} of the saved reefs, read-only, before the server opens its store; {} after a
    reset or with no save; None when the save cannot be read."""
    if getattr(args, 'reset_all', False) or getattr(args, 'reset_worlds', False):
        return {}
    path = _nemo_os.path.join(str(getattr(args, 'data', '')), 'nemo.db')
    if not _nemo_os.path.isfile(path):
        return {}
    try:
        import json
        import sqlite3
        import urllib.request
        db = sqlite3.connect('file:%s?mode=ro' % urllib.request.pathname2url(_nemo_os.path.abspath(path)), uri=True)
        try:
            rows = db.execute('SELECT uid, world FROM worlds').fetchall()
        finally:
            db.close()
        out = {}
        for uid, text in rows:
            w = json.loads(text)
            status = w.get('status') or {}
            out[str(uid)] = (int(status.get('level', 1)), int(status.get('xp', 0)), w.get(_NEMO_PACE_ANCHOR_KEY))
        return out
    except Exception as error:
        _nemo_problem(_nemo_error_text('Fix PACE could not read the saved reefs; the XP table stays today\'s', error))
        return None


def _nemo_pace_levels(original, xp_dial):
    """Story.levels, then the XP thresholds of the pace table anchored for the saved reefs."""
    def levels(self, wd):
        result = original(self, wd)
        if getattr(self, 'economy_mode', None) != 'revival':
            return result
        try:
            rows = sorted(wd.get('levelList', []), key=lambda l: l['level'])
            today = [int(l['requiredXP']) for l in rows]
            if [l['level'] for l in rows] != list(range(1, len(rows) + 1)) or len(rows) <= _NEMO_PACE_XP_POINTS[2][0]:
                raise ValueError('the level list is not levels 1 to %d' % len(rows))
            new = _nemo_pace_xp_new(today, xp_dial)
            if _NEMO_STATE.get('pace_anchor') is None:
                anchor, own = _nemo_pace_anchor(_NEMO_STATE.get('pace_reefs', {}), today, new)
                _NEMO_STATE.update(pace_anchor=anchor, pace_anchors=own)
            table = _nemo_pace_xp_table(today, new, _NEMO_STATE['pace_anchor'])
            for row, xp in zip(rows, table):
                row['requiredXP'] = xp
        except Exception as error:
            _nemo_problem(_nemo_error_text('Fix PACE could not set the XP table; it is today\'s', error), 'PACE xp')
        return result

    levels._nemo_original = original
    return levels


def _nemo_pace_start(game, w):
    """At game start: the reef remembers its anchor, and its "XP for next level" follows the table in use."""
    if _NEMO_STATE.get('pace_anchor') is None or not isinstance(w.get('status'), dict):
        return
    st = w['status']
    level = int(st.get('level', 1))
    uid = str((w.get('user') or {}).get('uid'))
    anchor = _NEMO_STATE.get('pace_anchors', {}).get(uid, max(_NEMO_PACE_XP_POINTS[0][0], level))
    if _NEMO_STATE.get('pace_reefs') is not None and w.get(_NEMO_PACE_ANCHOR_KEY) != anchor:
        w[_NEMO_PACE_ANCHOR_KEY] = anchor
    nxt = next((l for l in game.reef.protos.levels if l['level'] == level + 1), None)
    if nxt:
        st['xpForNextLevel'] = nxt['requiredXP']


def _nemo_pace_reef_quests(game, w):
    """(quests open, quests done) once this game start has opened what it opens (a dry run on a copy)."""
    import copy
    import time
    wc = copy.deepcopy(w)
    story = game.story
    story.migrate(wc)
    wc.setdefault('quests', [])
    wc.setdefault('finishedTutorialQuests', [])
    story.catch_up(wc, push=False)
    story.run_events(wc, int(time.time() * 1000), push=False)
    return {e['prototypeId'] for e in wc['quests']}, set(wc['finishedTutorialQuests'])


def _nemo_pace_reef_extras(game, w, prototype_tasks):
    """(houses to show, items sold at the normal price although above the level) for one reef, or None."""
    if not isinstance(w, dict) or not isinstance(w.get('status'), dict):
        return None
    asks = getattr(game, '_nemo_pace_asks', None)
    if asks is None:
        asks = game._nemo_pace_asks = _nemo_pace_asks(game.story.data, prototype_tasks)
    open_ids, done = _nemo_pace_reef_quests(game, w)
    level = int(w['status'].get('level', 1))
    required = {}
    for s in game.worlddef.get('ingameShopItems', []):
        required[s['prototypeId']] = max(required.get(s['prototypeId'], 0), int(s.get('requiredLevel', 1)))
    houses = frozenset(h for h in _NEMO_PACE_HOUSES if any(h in asks.get(q, ()) for q in open_ids | done))
    unlocked = frozenset(pid for q in open_ids for pid in asks.get(q, ())
                         if pid not in _NEMO_PACE_HOUSES and required.get(pid, 0) > level)
    return (houses, unlocked) if houses or unlocked else None


def _nemo_pace_show(wd, houses, unlocked):
    for key, entries in wd.items():
        if not (key.endswith('PrototypeList') or key == 'patchList' or key == 'ingameShopItems'):
            continue
        for entry in entries if isinstance(entries, list) else ():
            pid = entry.get('prototypeId', entry.get('id')) if isinstance(entry, dict) else None
            if pid in houses:
                entry.update(visibleAtLevel=1, requiredLevel=1)
            elif pid in unlocked:
                entry.update(requiredLevel=1, visibleAtLevel=1)


def _nemo_pace_version(namespace, original, prototype_tasks):
    """Game.player_world_version: a reef whose quests have reached a house, or an item above its level, gets its own
    copy of the definition (made like the server's own per-level copies)."""
    copy_module, economy, definitions = namespace['copy'], namespace['economy'], namespace['worlddef']

    def player_world_version(self, w, exchange_client=False):
        try:
            extras = _nemo_pace_reef_extras(self, w, prototype_tasks)
        except Exception as error:
            extras = None
            _nemo_problem(_nemo_error_text('Fix PACE could not work out this reef\'s shop',
                                           error), 'PACE shop')
        own = extras and self.story.economy_mode == 'revival' and not self.args.worlddef
        if isinstance(w, dict):
            _NEMO_STATE.setdefault('pace_sold', {})[str((w.get('user') or {}).get('uid'))] = extras[1] if own else ()
        if not own:
            return original(self, w, exchange_client)
        houses, unlocked = extras
        kids = bool(w.get('kids'))
        level = max(1, min(economy.MAX_LEVEL, int(w['status'].get('level', 1))))
        key = (kids, level, bool(exchange_client), houses, unlocked)
        cache = self.__dict__.setdefault('_nemo_pace_versions', {})
        with self.world_lock:
            version = cache.get(key)
            if version is None or version not in self.worlddef_blobs:
                wd = copy_module.deepcopy(self.worlddefs.get(kids, self.worlddef))
                wd['exchangePackagePrototypes'] = economy.packages(level) if exchange_client else []
                _nemo_pace_show(wd, houses, unlocked)
                definitions.finish(wd)
                version = str(wd['version'])
                self.worlddef_blobs[version] = namespace['encode_worlddef'](wd)
                cache[key] = version
                _nemo_count('PACE reef definitions made')
            return version

    player_world_version._nemo_original = original
    return player_world_version


def _nemo_pace_seed_early(reef, w, pid):
    """(extra price, algae) a Mystery Seed bought below its level costs on top of its normal price, or None. The game's
    seedEntitySeed names no 'early'; below its level a seed is sold by the GET IT EARLY dialog only, unless this reef's
    copy of the definition (its last game start) sells it at the normal price for an open quest."""
    protos, level = reef.protos, reef.level(w)
    if protos.economy_mode != 'revival':
        return None
    uid = str((w.get('user') or {}).get('uid'))
    if pid in _NEMO_STATE.get('pace_sold', {}).get(uid, ()):
        return None
    entry = next((s for s in protos.shop.get(pid, [])
                  if s.get('visibleAtLevel', 1) <= level <= s.get('visibleMaxLevel', 999)), None)
    if entry is None or level >= int(entry.get('requiredLevel', 1)):
        return None
    times, algae = _NEMO_PACE_EARLY
    reef.require_funds(w, {k: int(v) * times for k, v in entry['cost'].items()})
    return {k: int(v) * (times - 1) for k, v in entry['cost'].items()}, {'energy': algae}


def _nemo_pace_house_refused(reef, w, pid):
    """Why the server sells this reef no copy of house pid now (one of each; a house whose quest asks to PLACE it only
    with that quest, as a copy placed earlier is never counted), or None."""
    if pid not in _NEMO_PACE_HOUSES or reef.protos.economy_mode != 'revival':
        return None
    for name in ('corals', 'houses', 'decorations', 'livingPlants', 'ornamentalPlants', 'fishes', 'rarePlants', 'patches'):
        if any(isinstance(e, dict) and e.get('prototypeId') == pid for e in w.get(name, [])):
            return 'This reef already has this house (placed or in the storage): one of each.'
    place_first = getattr(reef, '_nemo_pace_place_first', {}).get(pid)
    if place_first and not place_first & ({e.get('prototypeId') for e in w.get('quests', []) if isinstance(e, dict)}
                                          | set(w.get('finishedTutorialQuests', []))):
        return 'This house comes with its quest.'
    return None


def _nemo_pace_unstick_new(game, w, entries):
    """A quest opened in play: the "built"/"grown" messages unstick_quests sends at game start, for this quest only
    (the game's counters of the other quests may be ahead of the save). Q2's trim applies when it is on."""
    if not isinstance(w.get('messages'), list):
        w['messages'] = []
    view = dict(w, quests=list(entries))
    game.unstick_quests(view)
    for key in ('messages', 'nextMessageId'):
        if key in view:
            w[key] = view[key]


def _nemo_pace_cap_homework(game, w, weekday, targets):
    """Harvest counts of the day's homework: at most what the reef's plants of that kind give in ~12 hours."""
    quest = game.story.quests.get('homework_%d' % weekday) or {}
    tasks = quest.get('tasks', [])
    out = []
    for i, (pid, count) in enumerate(targets):
        if i < len(tasks) and tasks[i].get('cid') == 'CID_HARVESTED':
            _, p = game.reef.protos.get(pid)
            wait = int(((p or {}).get('producingTime') or {}).get('duration', 0))
            owned = sum(1 for name in ('corals', 'livingPlants') for e in w.get(name, []) if e.get('prototypeId') == pid)
            if wait > 0 and owned > 0:
                count = min(count, max(1, owned * max(1, _NEMO_PACE_HOMEWORK_MS // wait)))
        out.append((pid, count))
    return out


def _nemo_fix_pace(journal, namespace):
    """OFF unless NEMO_SRV_PACE=1 (revival economy only). Plants grow, cost and yield between the classic numbers and
    today's (NEMO_SRV_PACE_DIAL); slower levels above 7 (NEMO_SRV_PACE_XP), a reef above 7 keeps today's thresholds up
    to its level; story quests pay as story.json; one of each Tank Gang house, sold from its quest's level; early
    items back to the fan wiki's level and quests moved with them; reef areas at the original levels; a quest opened
    in play gets the "built" message of what is built; homework harvests capped; the Nursery shows items up to 3 levels
    ahead and GET IT EARLY costs 10 x the price plus 25 free algae (the original). Changes made while the definition is
    built are in its own version stamp, so the game downloads them."""
    economy, quests_module, game_class = namespace['economy'], namespace['quests'], namespace['Game']
    dial, xp_dial, notes = _nemo_pace_settings(_nemo_os.environ)
    for note in notes:
        _nemo_problem('Fix PACE: ' + note)
    tasks = tuple(quests_module.PROTOTYPE_TASKS)
    _nemo_patch(journal, economy, 'balance_prototype', _nemo_pace_balance(economy.balance_prototype, dial))
    _nemo_patch(journal, economy, 'configure_story', _nemo_pace_configure(economy.configure_story))
    story_class = quests_module.Story
    original_add = story_class.add_items

    def add_items(self, wd):
        revival = getattr(self, 'economy_mode', None) == 'revival'
        if revival:
            try:
                before = self.__dict__.setdefault('_nemo_pace_level_before', {})
                for kind, pid, old, _ in _nemo_pace_story_levels(self.data, tasks):
                    if kind == 'item':
                        before.setdefault(pid, old)
                _NEMO_STATE['pace_balance_levels'] = before
            except Exception as error:
                _nemo_problem(_nemo_error_text('Fix PACE could not set unlock levels', error), 'PACE levels')
        try:
            result = original_add(self, wd)
        finally:
            _NEMO_STATE['pace_balance_levels'] = None
        if revival:
            try:
                _nemo_pace_window(wd, self.data, tasks)
            except Exception as error:
                _nemo_problem(_nemo_error_text('Fix PACE could not set the shop window and early price', error),
                              'PACE window')
            try:
                _nemo_pace_houses(wd, _nemo_pace_house_levels(self.data, tasks))
            except Exception as error:
                _nemo_problem(_nemo_error_text('Fix PACE could not set the house rules', error), 'PACE houses')
        return result

    add_items._nemo_original = original_add
    _nemo_patch(journal, story_class, 'add_items', add_items)
    _nemo_patch(journal, story_class, 'levels', _nemo_pace_levels(story_class.levels, xp_dial))
    old_expansions = namespace['EXPANSIONS']
    namespace['EXPANSIONS'] = list(_NEMO_PACE_EXPANSIONS)
    journal.append(lambda: namespace.__setitem__('EXPANSIONS', old_expansions))

    def after_init(game):
        story = game.story
        original_open, original_homework = story.open, story.open_homework

        def open(w, qid, push=True):
            quests = w.get('quests') if isinstance(w, dict) else None
            before = len(quests) if isinstance(quests, list) else None
            result = original_open(w, qid, push)
            if push and before is not None:
                try:
                    if len(w['quests']) > before:
                        _nemo_pace_unstick_new(game, w, w['quests'][before:])
                except Exception as error:
                    _nemo_problem(_nemo_error_text('Fix PACE could not send what is built for a new quest', error),
                                  'PACE unstick')
            return result

        def open_homework(w, today, weekday, targets):
            try:
                targets = _nemo_pace_cap_homework(game, w, weekday, targets)
            except Exception as error:
                _nemo_problem(_nemo_error_text('Fix PACE could not cap the homework', error), 'PACE homework')
            return original_homework(w, today, weekday, targets)

        open._nemo_original, open_homework._nemo_original = original_open, original_homework
        story.open, story.open_homework = open, open_homework
        place_first = {}
        for q in story.data.get('quests', []):
            for task in q.get('tasks', []):
                params = task.get('params') or []
                if task.get('cid') == 'CID_CREATED' and len(params) > 1 and params[1] in _NEMO_PACE_HOUSES:
                    place_first.setdefault(params[1], set()).add(q['id'])
        game.reef._nemo_pace_place_first = place_first

    _nemo_after_init(journal, namespace, 'PACE', after_init)
    acts = namespace['actions']
    original_seed = acts.Reef.a_seedEntitySeed

    def a_seedEntitySeed(self, w, d, now):
        early = None
        try:
            early = _nemo_pace_seed_early(self, w, d.get('prototypeId'))
        except acts.ActionRejected:
            raise
        except Exception as error:
            _nemo_problem(_nemo_error_text('Fix PACE could not work out a seed\'s early price; the normal one is charged',
                                           error), 'PACE seed')
        result = original_seed(self, w, d, now)
        if early:
            self.pay(w, early[0])
            self.earn(w, early[1])
        return result

    a_seedEntitySeed._nemo_original = original_seed
    _nemo_patch(journal, acts.Reef, 'a_seedEntitySeed', a_seedEntitySeed)
    original_construct = acts.Reef.a_entityConstruct

    def a_entityConstruct(self, w, d, now):
        why = None
        try:
            why = _nemo_pace_house_refused(self, w, d.get('prototypeId'))
        except Exception as error:
            _nemo_problem(_nemo_error_text('Fix PACE could not check a house purchase; it is sold', error), 'PACE house')
        if why:
            raise acts.ActionRejected(409, why)
        return original_construct(self, w, d, now)

    a_entityConstruct._nemo_original = original_construct
    _nemo_patch(journal, acts.Reef, 'a_entityConstruct', a_entityConstruct)
    original_init = game_class.__init__
    definitions = namespace['worlddef']
    early_before = (definitions.GET_IT_EARLY_MULTIPLIER, definitions.GET_IT_EARLY_ALGAE)
    journal.append(lambda: (setattr(definitions, 'GET_IT_EARLY_MULTIPLIER', early_before[0]),
                            setattr(definitions, 'GET_IT_EARLY_ALGAE', early_before[1])))

    def __init__(self, args):
        _NEMO_STATE.update(pace_reefs=_nemo_pace_read_reefs(args), pace_anchor=None, pace_anchors={})
        # the server charges GET IT EARLY with these (actions.place); revival only, like the rest of PACE
        try:
            early = _NEMO_PACE_EARLY if economy.mode(getattr(args, 'economy', None)) == 'revival' else early_before
        except Exception:
            early = early_before
        definitions.GET_IT_EARLY_MULTIPLIER, definitions.GET_IT_EARLY_ALGAE = early
        return original_init(self, args)

    __init__._nemo_original = original_init
    _nemo_patch(journal, game_class, '__init__', __init__)
    original_homework_start = game_class.homework

    def homework(self, w):
        try:
            _nemo_pace_start(self, w)
        except Exception as error:
            _nemo_problem(_nemo_error_text('Fix PACE could not update the XP anchor at game start', error), 'PACE start')
        return original_homework_start(self, w)

    homework._nemo_original = original_homework_start
    _nemo_patch(journal, game_class, 'homework', homework)
    _nemo_patch(journal, game_class, 'player_world_version',
                _nemo_pace_version(namespace, game_class.player_world_version, tasks))
# <<< PACE: end


# ---------------------------------------------------------------------------------------------- NURSERY
# The 27 items of the original Nursery (fan wiki lists Coral, Living_Plants, Ornamental_Plants, Special_Items) that
# tools/build_story.py never priced, as story.json entries made by that tool's own rule: wiki level and price;
# corals and living plants feed, grow seconds, harvest seconds and harvest from the wiki, XP half the harvest
# (the wiki's XP for the _NEMO_NURSERY_KEEP ones);
# ornamental plants a third of the wiki's algae, 60 s per stage, the wiki's hearts. An entry without "base" sells
# the APK's own, so far unsold, prototype. Colours: the tool's colour words; where the name has none, the tool's
# word for the colour of the fan wiki's picture. Patch twins only where the game's text table names one.
# Chosen graphics that are guesses: the bubble corals (coral_bubble), Red Sea Flower (orn_plant_sea_flower02),
# Submarine Standing Stone (deco_rock_3).
_NEMO_NURSERY_COLOURS = {
    'klnursery_christmas_tree_white': (240, 240, 235),
    'klnursery_bubble_turquoise': (60, 200, 190),
    'klnursery_bubble_pink': (240, 120, 170),
    'klnursery_bubble_yellow': (246, 222, 60),
    'klnursery_acropora_orange': (245, 140, 40),
    'klnursery_sea_pen_red': (215, 50, 50),
    'klnursery_sea_pen_orange': (245, 140, 40),
    'klnursery_eggshell_purple': (140, 70, 170),
    'klnursery_lace_pink': (240, 120, 170),
    'klnursery_cats_paw_pink': (240, 120, 170),
    'klnursery_vase_orange': (245, 140, 40),
    'klnursery_lace_blue': (60, 110, 220),
    'klnursery_fan_black': (50, 50, 55),
    'klnursery_brain_black': (50, 50, 55),
    'klnursery_table_orange': (245, 140, 40),
    'klnursery_plateau_violet': (150, 90, 200),
    'klnursery_tube_sponge_white': (240, 240, 235),
    'klnursery_big_seaweed_yellow': (246, 222, 60),
    'klnursery_big_seaweed_orange': (245, 140, 40),
    'klnursery_heap_seamoss_lightgreen': (160, 220, 110),
    'klnursery_eucheuma_green': (80, 180, 60),
    'klnursery_cactus_pink': (230, 60, 150),     # deep: only the cactus's flowers take a tint
    'klnursery_bonsai_orange': (245, 140, 40),
    'klnursery_sea_flower_red': (215, 50, 50),
}

# New colour versions first: a version of one of the own prototypes below must be copied before that one is priced.
_NEMO_NURSERY_ITEMS = (
    ('coral_christmas_tree_white', {
        'base': 'coral_christmas_tree', 'color': 'klnursery_christmas_tree_white', 'name': 'STR_CORAL_CHRISTMAS_WHITE',
        'level': 1, 'price': {'hardMoney': 15}, 'feed': 30, 'step': 30, 'every': 600, 'produce': {'energy': 20, 'xp': 30},
        'upgrade': {'id': 'coral_christmas_tree_white_upr', 'name': 'STR_CORAL_CHRISTMAS_WHITE_UPR'}}),
    ('coral_bubble_pink', {
        'base': 'coral_bubble', 'color': 'klnursery_bubble_pink', 'name': 'STR_CORAL_BUBBLE_CORAL_PINK',
        'level': 1, 'price': {'hardMoney': 10}, 'feed': 50, 'step': 60, 'every': 6000, 'produce': {'energy': 50, 'xp': 40},
        'upgrade': {'id': 'coral_bubble_pink_upr', 'name': 'STR_CORAL_BUBBLE_CORAL_PINK_UPR'}}),
    ('coral_bubble_yellow', {
        'base': 'coral_bubble', 'color': 'klnursery_bubble_yellow', 'name': 'STR_CORAL_BUBBLE_CORAL_YELLOW',
        'level': 1, 'price': {'virtualMoney': 400}, 'feed': 250, 'step': 3600, 'every': 28800,
        'produce': {'energy': 40, 'xp': 55},
        'upgrade': {'id': 'coral_bubble_yellow_upr', 'name': 'STR_CORAL_BUBBLE_CORAL_YELLOW_UPR'}}),
    ('coral_acropora_orange', {
        'base': 'coral_acropora', 'color': 'klnursery_acropora_orange', 'name': 'STR_CORAL_ACROPORA_ORANGE',
        'level': 45, 'price': {'hardMoney': 35}, 'feed': 120, 'step': 120, 'every': 1800,
        'produce': {'energy': 50, 'xp': 25},
        'upgrade': {'id': 'coral_acropora_orange_upr', 'name': 'STR_CORAL_ACROPORA_ORANGE_UPR'}}),
    ('coral_sea_pen_red', {
        'base': 'coral_big_sea_flower', 'color': 'klnursery_sea_pen_red', 'name': 'STR_CORAL_SEAPEN_RED',
        'level': 1, 'price': {'hardMoney': 10}, 'feed': 60, 'step': 60, 'every': 7200, 'produce': {'energy': 60, 'xp': 30}}),
    ('coral_vase_orange', {
        'base': 'coral_vase', 'color': 'klnursery_vase_orange', 'name': 'STR_CORAL_VASE_ORANGE',
        'level': 11, 'price': {'hardMoney': 20}, 'feed': 100, 'step': 90, 'every': 3600, 'produce': {'energy': 25, 'xp': 12},
        'upgrade': {'id': 'coral_vase_orange_upr', 'name': 'STR_CORAL_VASE_ORANGE_UPR'}}),
    ('coral_lace_blue', {
        'base': 'coral_lace', 'color': 'klnursery_lace_blue', 'name': 'STR_CORAL_LACE_BLUE',
        'level': 4, 'price': {'hardMoney': 10}, 'feed': 80, 'step': 60, 'every': 5400, 'produce': {'energy': 40, 'xp': 20}}),
    ('coral_fan_black', {
        'base': 'coral_fan', 'color': 'klnursery_fan_black', 'name': 'STR_CORAL_FAN_BLACK',
        'level': 1, 'price': {'hardMoney': 10}, 'feed': 60, 'step': 60, 'every': 18000,
        'produce': {'energy': 120, 'xp': 80},
        'upgrade': {'id': 'coral_fan_black_upr', 'name': 'STR_CORAL_FAN_BLACK_UPR'}}),
    ('coral_brain_black', {
        'base': 'coral_brain', 'color': 'klnursery_brain_black', 'name': 'STR_CORAL_BRAIN_CORAL_BLACK',
        'level': 1, 'price': {'virtualMoney': 1000}, 'feed': 500, 'step': 600, 'every': 43200,
        'produce': {'energy': 500, 'xp': 100}}),
    ('orn_plant_seaweed_big_orange', {
        'base': 'orn_plant_big_seaweed', 'color': 'klnursery_big_seaweed_orange', 'name': 'STR_ORN_SEAWEED_BIG_ORANGE',
        'level': 17, 'price': {'hardMoney': 19}, 'feed': 200, 'step': 60, 'hearts': 1500}),
    ('coral_bubble', {
        'color': 'klnursery_bubble_turquoise', 'name': 'STR_CORAL_BUBBLE_CORAL_BLUE',
        'level': 1, 'price': {'hardMoney': 20}, 'feed': 80, 'step': 60, 'every': 900, 'produce': {'energy': 30, 'xp': 25},
        'upgrade': {'id': 'coral_bubble_upr', 'name': 'STR_CORAL_BUBBLE_CORAL_BLUE_UPR'}}),
    ('coral_big_sea_flower', {
        'color': 'klnursery_sea_pen_orange', 'name': 'STR_CORAL_SEAPEN',
        'level': 1, 'price': {'hardMoney': 5}, 'feed': 45, 'step': 60, 'every': 3600, 'produce': {'energy': 50, 'xp': 25}}),
    ('coral_eggshell', {
        'color': 'klnursery_eggshell_purple', 'name': 'STR_CORAL_EGG_SHELL',
        'level': 21, 'price': {'virtualMoney': 1100}, 'feed': 500, 'step': 1500, 'every': 3600,
        'produce': {'energy': 35, 'xp': 17},
        'upgrade': {'id': 'coral_eggshell_upr', 'name': 'STR_CORAL_EGG_SHELL_UPR'}}),
    ('coral_lace', {
        'color': 'klnursery_lace_pink', 'name': 'STR_CORAL_LACE',
        'level': 1, 'price': {'hardMoney': 15}, 'feed': 100, 'step': 120, 'every': 43200,
        'produce': {'energy': 200, 'xp': 250}}),
    ('coral_cats_paw', {
        'color': 'klnursery_cats_paw_pink', 'name': 'STR_CORAL_CATS_PAW',
        'level': 18, 'price': {'hardMoney': 30}, 'feed': 100, 'step': 60, 'every': 36000,
        'produce': {'energy': 180, 'xp': 90},
        'upgrade': {'id': 'coral_cats_paw_upr', 'name': 'STR_CORAL_CATS_PAW_UPR'}}),
    ('plant_table', {
        'color': 'klnursery_table_orange', 'name': 'STR_LIVING_TABLE_PLANT_ORANGE',
        'level': 1, 'price': {'virtualMoney': 90}, 'feed': 50, 'step': 60, 'every': 600,
        'produce': {'virtualMoney': 25, 'xp': 12},
        'upgrade': {'id': 'plant_table_upr', 'name': 'STR_LIVING_TABLE_PLANT_ORANGE_UPR'}}),
    ('plant_plateau', {
        'color': 'klnursery_plateau_violet', 'name': 'STR_LIVING_PLATEAU_PLANT_VIOLET',
        'level': 24, 'price': {'hardMoney': 25}, 'feed': 350, 'step': 120, 'every': 7200,
        'produce': {'virtualMoney': 80, 'xp': 40},
        'upgrade': {'id': 'plant_plateau_upr', 'name': 'STR_LIVING_PLATEAU_PLANT_VIOLET_UPR'}}),
    ('plant_living_02', {
        'color': 'klnursery_tube_sponge_white', 'name': 'STR_LIVING_TUBE_SPONGE_WHITE',
        'level': 1, 'price': {'virtualMoney': 550}, 'feed': 200, 'step': 900, 'every': 9000,
        'produce': {'virtualMoney': 45, 'xp': 25},
        'upgrade': {'id': 'plant_living_02_upr', 'name': 'STR_LIVING_TUBE_SPONGE_WHITE_UPR'}}),
    ('orn_plant_big_seaweed', {
        'color': 'klnursery_big_seaweed_yellow', 'name': 'STR_ORN_SEAWEED_BIG_YELLOW',
        'level': 1, 'price': {'virtualMoney': 1}, 'feed': 1, 'step': 60, 'hearts': 500}),
    ('orn_plant_heap_seamoss', {
        'color': 'klnursery_heap_seamoss_lightgreen', 'name': 'STR_ORN_HEAP_SEAMOSS_GREEN',
        'level': 8, 'price': {'virtualMoney': 90}, 'feed': 50, 'step': 60, 'hearts': 65}),
    ('orn_plant_eucheuma_denticulatum', {
        'color': 'klnursery_eucheuma_green', 'name': 'STR_ORN_EUCHEUMA_GREEN',
        'level': 8, 'price': {'hardMoney': 10}, 'feed': 40, 'step': 60, 'hearts': 250}),
    ('orn_plant_underwater_cactus', {
        'color': 'klnursery_cactus_pink', 'name': 'STR_ORN_CACTUS_PINK',
        'level': 10, 'price': {'hardMoney': 13}, 'feed': 40, 'step': 60, 'hearts': 400}),
    ('orn_plant_marine_bonsai', {
        'color': 'klnursery_bonsai_orange', 'name': 'STR_ORN_BONSAI_ORANGE',
        'level': 14, 'price': {'hardMoney': 17}, 'feed': 150, 'step': 60, 'hearts': 800}),
    ('orn_plant_sea_flower02', {
        'color': 'klnursery_sea_flower_red', 'name': 'STR_ORN_SEA_FLOWER_RED',
        'level': 18, 'price': {'hardMoney': 20}, 'feed': 400, 'step': 60, 'hearts': 2000}),
    ('deco_halloween_rock_green', {'name': 'STR_SPECIAL_ROCK_GREEN', 'level': 3, 'price': {'hardMoney': 10}}),
    ('deco_rock_3', {'name': 'STR_STANDING_STONE', 'level': 10, 'price': {'hardMoney': 15}}),
    ('deco_feather_duster', {'name': 'STR_SPECIAL_FEATHER', 'level': 15, 'price': {'virtualMoney': 2000}}),
)


def _nemo_nursery_add(data):
    """Adds the 27 entries and their colours to story.json data (in memory), all or nothing. Each entry goes just
    before the sold item it copies, so its prototype is copied from the APK's and not from that item, whose Patch
    twin it would otherwise keep (Black Brain Coral would become a raspberry Brain Coral Patch). Returns how many."""
    import copy
    items = data.get('items') if isinstance(data, dict) else None
    colours = data.get('colors') if isinstance(data, dict) else None
    if not isinstance(items, dict) or not isinstance(colours, dict):
        return 0
    taken = set(items) | {it['upgrade'].get('id') for it in items.values()
                          if isinstance(it, dict) and isinstance(it.get('upgrade'), dict)}
    ours = {pid for pid, _ in _NEMO_NURSERY_ITEMS} | {it['upgrade']['id'] for _, it in _NEMO_NURSERY_ITEMS
                                                       if 'upgrade' in it}
    clash = sorted(taken & ours) + sorted(set(colours) & set(_NEMO_NURSERY_COLOURS))
    if clash:
        _nemo_problem('Fix NURSERY: story.json already has %s, so none of the 27 Nursery items is added (the Nursery '
                      'is the original)' % ', '.join(clash[:5]), 'NURSERY')
        return 0
    before = {}
    for pid, it in _NEMO_NURSERY_ITEMS:
        before.setdefault(it.get('base') if it.get('base') in items else None, []).append(pid)
    entries = dict(_NEMO_NURSERY_ITEMS)
    merged = {}
    for key, value in items.items():
        for pid in before.get(key, ()):
            merged[pid] = copy.deepcopy(entries[pid])
        merged[key] = value
    for pid in before.get(None, ()):
        merged[pid] = copy.deepcopy(entries[pid])
    items.clear()
    items.update(merged)
    colours.update((cid, list(rgb)) for cid, rgb in _NEMO_NURSERY_COLOURS.items())
    return len(_NEMO_NURSERY_ITEMS)


# Level-1 corals and living plants sold for pearls or 400+ sand dollars keep the wiki's numbers (XP included): the
# revival's level-1 caps (8 algae a feed, a harvest every 4 h, the amount kept) would make them algae faucets. Only
# the entries added here (a klnursery_ colour), not a later story.json's own item with one of these ids.
_NEMO_NURSERY_KEEP = frozenset((
    'coral_christmas_tree_white', 'coral_bubble', 'coral_bubble_pink', 'coral_bubble_yellow', 'coral_big_sea_flower',
    'coral_sea_pen_red', 'coral_lace', 'coral_fan_black', 'coral_brain_black', 'plant_living_02'))


def _nemo_nursery_remove(data):
    for pid, _ in _NEMO_NURSERY_ITEMS:
        data['items'].pop(pid, None)
    for cid in _NEMO_NURSERY_COLOURS:
        data['colors'].pop(cid, None)


def _nemo_nursery_taken(wd):
    """The new ids (colour versions, Patch twins) that the definition already has before add_items runs."""
    ids = {p.get('id') for key, value in wd.items() if (key.endswith('PrototypeList') or key == 'patchList')
           and isinstance(value, list) for p in value if isinstance(p, dict)}
    new = [pid for pid, it in _NEMO_NURSERY_ITEMS if 'base' in it]
    new += [it['upgrade']['id'] for _, it in _NEMO_NURSERY_ITEMS if 'upgrade' in it]
    return sorted(pid for pid in new if pid in ids)


def _nemo_fix_nursery(journal, namespace):
    """OFF unless NEMO_SRV_NURSERY=1. quests.Story hands the freshly read story.json to economy.configure_story before
    anything else touches it; the 27 entries are added there, so the server's own add_items makes their prototypes,
    shop cards, colours and Patch twins exactly as for every sold item, and the Revival economy (and PACE, when on)
    treats them like every other item, the _NEMO_NURSERY_KEEP ones aside. worlddef.build stamps the definition after
    add_items, so the version changes by itself. Should the game data already have one of the new ids, or add_items
    fail with them (a game build without one of the graphics), they are taken out again and the definition is the
    original."""
    import copy
    economy, story_class = namespace['economy'], namespace['quests'].Story
    original_configure, original_add = economy.configure_story, story_class.add_items
    original_balance = getattr(economy, 'balance_prototype', None)
    if not callable(original_configure) or not callable(original_add) or not callable(original_balance):
        raise TypeError('economy.configure_story or balance_prototype, or quests.Story.add_items, is not a function')
    marker = next(iter(_NEMO_NURSERY_COLOURS))

    def configure_story(data, *args, **kwargs):
        try:
            if _nemo_nursery_add(data):
                _nemo_count('NURSERY items added to a story')
        except Exception as error:
            _nemo_problem(_nemo_error_text('Fix NURSERY could not add the Nursery items; the Nursery is the original',
                                           error), 'NURSERY')
        return original_configure(data, *args, **kwargs)

    def balance_prototype(p, item, *args, **kwargs):
        ours = isinstance(item, dict) and item.get('color') in _NEMO_NURSERY_COLOURS
        if ours and isinstance(p, dict) and p.get('id') in _NEMO_NURSERY_KEEP:
            return None
        return original_balance(p, item, *args, **kwargs)

    def add_items(self, wd):
        data = getattr(self, 'data', None)
        if not (isinstance(data, dict) and isinstance(data.get('colors'), dict) and marker in data['colors']):
            return original_add(self, wd)
        taken = _nemo_nursery_taken(wd)
        if taken:
            _nemo_nursery_remove(data)
            _nemo_problem('Fix NURSERY: the game data already has %s, so none of the 27 Nursery items is added (the '
                          'Nursery is the original)' % ', '.join(taken[:5]), 'NURSERY')
            return original_add(self, wd)
        kept = copy.deepcopy(wd)
        try:
            return original_add(self, wd)
        except Exception as error:
            _nemo_nursery_remove(data)
            wd.clear()
            wd.update(kept)
            _nemo_problem(_nemo_error_text('Fix NURSERY: the shop could not be built with the Nursery items, so they '
                                           'are left out (the Nursery is the original)', error), 'NURSERY')
            return original_add(self, wd)

    configure_story._nemo_original = original_configure
    balance_prototype._nemo_original = original_balance
    add_items._nemo_original = original_add
    _nemo_patch(journal, economy, 'configure_story', configure_story)
    _nemo_patch(journal, economy, 'balance_prototype', balance_prototype)
    _nemo_patch(journal, story_class, 'add_items', add_items)


# ---------------------------------------------------------------------------------------------- RARE
# The original game's rare plants (Mystery Seed colours) the Revival lacks and the rare fish they bring. Evidence:
# fan wiki "Rare Plants & Seeds" (level, hearts) and the fish pages (partner plant, hearts, algae, pearls, cycle);
# colours are the Revival's own colour words (build_story COLOUR_WORDS), mint estimated from the wiki sticker.
# _NEMO_RARE_PLANTS and _NEMO_RARE_FISH hold every NEW item (8 colour versions of graphics the APK has): a reef that
# owns one of them must keep NEMO_SRV_RARE on, or the game stops while loading it. _NEMO_RARE_RECOLOUR only changes
# the colour of two fish the Revival already has (ids unchanged, so a save is not affected).
_NEMO_RARE_COLOURS = {
    'klrare_water_hyssop_orange': (245, 140, 40),
    'klrare_sea_nymph_white': (240, 240, 235),
    'klrare_feather_star_red': (215, 50, 50),
    'klrare_mermaids_fan_white': (240, 240, 235),
    'klrare_kelp_on_rock_blue': (60, 110, 220),
    'klrare_water_hyssop_mint': (130, 220, 185),
    'klrare_clown_frogfish_white': (240, 240, 235),
    'klrare_short_seamoth_mint': (130, 220, 185),
    'klrare_dusky_bat_orange': (245, 140, 40),
    'klrare_lion_white': (240, 240, 235),
}
# (plant id, story.json entry, the rare fish it brings; None: an event plant, the Revival's next missing fish)
_NEMO_RARE_PLANTS = (
    ('rare_plant_water_hyssop_orange', {'base': 'rare_plant_water_hyssop', 'color': 'klrare_water_hyssop_orange',
                                        'name': 'STR_RARE_PLANT_WATER_HYSSOP_ORANGE', 'hearts': 300},
     'fish_rare_dusky_bat_white'),          # the Revival's Orange Dusky Batfish
    ('rare_plant_sea_nymph_white', {'base': 'rare_plant_amphibolis_antarctica', 'color': 'klrare_sea_nymph_white',
                                    'name': 'STR_RARE_PLANT_SEA_NYMPH_WHITE', 'hearts': 450},
     'fish_rare_clown_frogfish_white'),
    ('rare_plant_feather_star_red', {'base': 'rare_plant_feather_star', 'color': 'klrare_feather_star_red',
                                     'name': 'STR_RARE_PLANT_FEATHER_STAR_RED', 'hearts': 500},
     'fish_rare_bicolor_angelfish_red'),
    ('rare_plant_mermaids_fan_white', {'base': 'rare_plant_mermaids_fan', 'color': 'klrare_mermaids_fan_white',
                                       'name': 'STR_RARE_PLANT_MERMAID_WHITE', 'hearts': 6500},
     'fish_rare_lion_green'),               # the Revival's White Lionfish
    ('rare_plant_kelp_on_rock_blue', {'base': 'rare_plant_kelp_on_rock', 'color': 'klrare_kelp_on_rock_blue',
                                      'name': 'STR_RARE_PLANT_KELP_ON_ROCK_BLUE', 'hearts': 30000},
     'fish_rare_bicolor_angelfish_blue'),
    ('rare_plant_water_hyssop_mint', {'base': 'rare_plant_water_hyssop', 'color': 'klrare_water_hyssop_mint',
                                      'name': 'STR_RARE_PLANT_WATER_HYSSOP_MINT', 'hearts': 130},
     None),
)
_NEMO_RARE_FISH = (
    ('fish_rare_clown_frogfish_white', {'base': 'fish_rare_clown_frogfish', 'color': 'klrare_clown_frogfish_white',
                                        'name': 'STR_NAME_FROGFISH_WHITE', 'fishFeed': 700, 'every': 259200,
                                        'produce': {'hardMoney': 1}, 'hearts': 550}),
    ('fish_rare_short_seamoth_mint', {'base': 'fish_rare_short_seamoth', 'color': 'klrare_short_seamoth_mint',
                                      'name': 'STR_NAME_MINT_SHORT_SEAMOTH', 'fishFeed': 280, 'every': 259200,
                                      'produce': {'hardMoney': 1}, 'hearts': 120}),
)
# (fish id, its name key, the Revival's colour, the colour its name and the wiki sticker show)
_NEMO_RARE_RECOLOUR = (
    ('fish_rare_dusky_bat_white', 'STR_NAME_BATFISH_ORANGE', 'dusky_bat_white', 'klrare_dusky_bat_orange'),
    ('fish_rare_lion_green', 'STR_NAME_LIONFISH_WHITE', 'lion_green', 'klrare_lion_white'),
)
_NEMO_RARE_PRIZE = ('time_event_easter_01', 'fish_rare_short_seamoth_mint')   # the "Current of Change" event
_NEMO_RARE_SEEDS = ('seed_coin_expensive', 'seed_pearl')   # build_story: each regular rare plant three times


def _nemo_rare_add(data):
    """Adds the plants, fish, colours, pairs, the event prize and the seed results to story.json data (in memory) and
    re-tints the two fish, all or nothing. Returns how many items were added."""
    import copy
    if not isinstance(data, dict):
        return 0
    items, colours, rare = data.get('items'), data.get('colors'), data.get('rareFish')
    pairs = rare.get('pairs') if isinstance(rare, dict) else None
    quest = next((q for q in data.get('quests') or () if isinstance(q, dict) and q.get('id') == _NEMO_RARE_PRIZE[0]),
                 None) if isinstance(data.get('quests'), list) else None
    seeds = [items.get(sid) for sid in _NEMO_RARE_SEEDS] if isinstance(items, dict) else []
    if not isinstance(items, dict) or not isinstance(colours, dict) or not isinstance(pairs, dict) or quest is None \
            or not all(isinstance(s, dict) and isinstance(s.get('results', []), list) for s in seeds) \
            or not isinstance(quest.get('grantFish', []), list):
        _nemo_problem('Fix RARE: story.json lacks the items, colours, rare-fish pairs, the %s event or the %s '
                      'seeds, so no rare plant is added' % (_NEMO_RARE_PRIZE[0], ' and '.join(_NEMO_RARE_SEEDS)),
                      'RARE')
        return 0
    ours = [pid for pid, _, _ in _NEMO_RARE_PLANTS] + [fid for fid, _ in _NEMO_RARE_FISH]
    taken = set(items) | set(pairs) | set(quest.get('grantFish', [])) | set(rare.get('all') or ())
    names = set()
    for it in items.values():
        if isinstance(it, dict):
            taken.update(r for r in it.get('results') or () if isinstance(r, str))
            if isinstance(it.get('upgrade'), dict):
                taken.add(it['upgrade'].get('id'))
            names.add(it.get('name'))
    clash = sorted(taken & set(ours)) + sorted(set(colours) & set(_NEMO_RARE_COLOURS))
    clash += sorted(e['name'] for _, e in _NEMO_RARE_FISH if e['name'] in names)   # a second sticker of that name
    clash += [fid for fid, key, old, _ in _NEMO_RARE_RECOLOUR
              if not isinstance(items.get(fid), dict) or items[fid].get('color') != old or items[fid].get('name') != key]
    if clash:
        _nemo_problem('Fix RARE: story.json already has (or lacks) %s, so no rare plant or fish is added'
                      % ', '.join(clash[:5]), 'RARE')
        return 0
    for pid, entry, _ in _NEMO_RARE_PLANTS:
        items[pid] = copy.deepcopy(entry)
    for fid, entry in _NEMO_RARE_FISH:
        items[fid] = copy.deepcopy(entry)
    colours.update((cid, list(rgb)) for cid, rgb in _NEMO_RARE_COLOURS.items())
    pairs.update((pid, fish) for pid, _, fish in _NEMO_RARE_PLANTS if fish)
    regular = [pid for pid, _, fish in _NEMO_RARE_PLANTS if fish]
    for seed in seeds:
        seed['results'] = list(seed.get('results', [])) + regular * 3
    quest['grantFish'] = list(quest.get('grantFish', [])) + [_NEMO_RARE_PRIZE[1]]
    for fid, _, _, new in _NEMO_RARE_RECOLOUR:
        items[fid]['color'] = new
    return len(ours)


def _nemo_rare_remove(data):
    """Takes every addition of _nemo_rare_add out of story data again (after the economy has used it)."""
    ours = {pid for pid, _, _ in _NEMO_RARE_PLANTS} | {fid for fid, _ in _NEMO_RARE_FISH}
    for pid in ours:
        data['items'].pop(pid, None)
    for fid, _, old, new in _NEMO_RARE_RECOLOUR:
        if isinstance(data['items'].get(fid), dict) and data['items'][fid].get('color') == new:
            data['items'][fid]['color'] = old
    for cid in _NEMO_RARE_COLOURS:
        data['colors'].pop(cid, None)
    pairs = data['rareFish']['pairs']
    for pid, _, fish in _NEMO_RARE_PLANTS:
        if fish and pairs.get(pid) == fish:
            del pairs[pid]
    for it in data['items'].values():
        if isinstance(it, dict) and isinstance(it.get('results'), list):
            it['results'] = [r for r in it['results'] if r not in ours]
    for q in data.get('quests', []):
        if q.get('id') == _NEMO_RARE_PRIZE[0] and isinstance(q.get('grantFish'), list):
            q['grantFish'] = [f for f in q['grantFish'] if f != _NEMO_RARE_PRIZE[1]]
            if not q['grantFish']:
                del q['grantFish']


def _nemo_fix_rare(journal, namespace):
    """OFF unless NEMO_SRV_RARE=1. Like NURSERY: the entries go into the freshly read story.json data before
    economy.configure_story, so the server's own add_items makes the prototypes and colours, the Revival economy
    puts the plants into every Mystery Seed (and caps the fish as all pearl fish), attract_rare_fish brings each
    plant's partner, and quest_done grants the event prize. Should add_items fail with them (a game build without
    one of the graphics), everything is taken out again and the definition is the original."""
    import copy
    economy, story_class = namespace['economy'], namespace['quests'].Story
    original_configure, original_add = economy.configure_story, story_class.add_items
    if not callable(original_configure) or not callable(original_add):
        raise TypeError('economy.configure_story or quests.Story.add_items is not a function')
    marker = next(iter(_NEMO_RARE_COLOURS))

    def configure_story(data, *args, **kwargs):
        try:
            if _nemo_rare_add(data):
                _nemo_count('RARE plants and fish added to a story')
        except Exception as error:
            _nemo_problem(_nemo_error_text('Fix RARE could not add the rare plants and fish; the rare plants are the '
                                           'original', error), 'RARE')
        return original_configure(data, *args, **kwargs)

    def add_items(self, wd):
        data = getattr(self, 'data', None)
        if not (isinstance(data, dict) and isinstance(data.get('colors'), dict) and marker in data['colors']):
            return original_add(self, wd)
        kept = copy.deepcopy(wd)
        try:
            return original_add(self, wd)
        except Exception as error:
            _nemo_rare_remove(data)
            wd.clear()
            wd.update(kept)
            _nemo_problem(_nemo_error_text('Fix RARE: the game data could not be built with the rare plants and fish, '
                                           'so they are left out (the rare plants are the original)', error), 'RARE')
            return original_add(self, wd)

    configure_story._nemo_original = original_configure
    add_items._nemo_original = original_add
    _nemo_patch(journal, economy, 'configure_story', configure_story)
    _nemo_patch(journal, story_class, 'add_items', add_items)


# ---------------------------------------------------------------------------------------------- BOOK
# >>> XMAS: begin (2026-12-10, fix round 2026-12-11; diagnosis/2026-12-10_xmas-news)
# ---------------------------------------------------------------------------------------------- XMAS
# The original's Christmas extras, whose texts are still in the APK: STR_NEW_CHRISTMAS_01 ("Enjoy Extra Easy Homework
# ... Visit on Dec 20th to celebrate our 1 year anniversary with loads of free chests!") and STR_HOMEWORK_TEXT_CHRISTMAS.
# The season is the revival's own Christmas window (quests.Story.SEASONS['christmas'], 8-31 December). One clock for
# all of XMAS: the PC's own date, the one Game.homework names the homework's day with (time.strftime), so the easy
# homework, its text and the free chests change together at the player's midnight.
# The original's chest numbers are unknown: _NEMO_XMAS_APPEAR and _NEMO_XMAS_CHESTS are estimates.
_NEMO_XMAS_TEXT = ('STR_HOMEWORK_TEXT', 'STR_HOMEWORK_TEXT_CHRISTMAS')
_NEMO_XMAS_CHEST_DAY = (12, 20)
_NEMO_XMAS_APPEAR = (180, 480)      # seconds to the next chest on the chest day (worlddef.chest_rule: 600-1800)
_NEMO_XMAS_CHESTS = (3, 5)          # chests each level keeps out on the chest day (worlddef.levels: 1-3)
_NEMO_XMAS_SEASON = [((12, 8), (12, 31))]   # set from quests.Story.SEASONS['christmas'] when the fix is installed
_NEMO_XMAS_TEST = 'NEMO_SRV_XMAS_TEST_CHESTS'   # test only: chest day now, honoured on a copy save only; no start sets it


def _nemo_xmas_day(seconds):
    """(year, month, day) of this time on the PC's own calendar."""
    import time
    day = time.localtime(int(seconds))
    return day.tm_year, day.tm_mon, day.tm_mday


def _nemo_xmas_state(seconds):
    """(Christmas season, chest day) at this time (seconds since 1970), by the PC's own date."""
    _, month, day = _nemo_xmas_day(seconds)
    (m1, d1), (m2, d2) = _NEMO_XMAS_SEASON[0]
    season = (m1, d1) <= (month, day) <= (m2, d2)
    return season, season and (month, day) == _NEMO_XMAS_CHEST_DAY


def _nemo_xmas_homework_season(today, seconds):
    """Whether a homework is Christmas homework: its own day decides (Game.homework passes the PC's 'YYYY-MM-DD',
    the same clock as _nemo_xmas_state); anything else falls back to the PC's date at this time."""
    import re
    found = re.match(r'^\d{4}-(\d{2})-(\d{2})$', today) if isinstance(today, str) else None
    if found:
        (m1, d1), (m2, d2) = _NEMO_XMAS_SEASON[0]
        return (m1, d1) <= (int(found.group(1)), int(found.group(2))) <= (m2, d2)
    return _nemo_xmas_state(seconds)[0]


def _nemo_xmas_next_change(seconds):
    """The next of the PC's midnights (ms) at which _nemo_xmas_state can change: season start, chest day, the days
    after both."""
    import datetime
    import time
    year = _nemo_xmas_day(seconds)[0]
    (m1, d1), (m2, d2) = _NEMO_XMAS_SEASON[0]
    marks = []
    for y in (year, year + 1):
        chest = datetime.date(y, *_NEMO_XMAS_CHEST_DAY)
        for day in (datetime.date(y, m1, d1), chest, chest + datetime.timedelta(days=1),
                    datetime.date(y, m2, d2) + datetime.timedelta(days=1)):
            marks.append(int(time.mktime((day.year, day.month, day.day, 0, 0, 0, 0, 0, -1))))
    return 1000 * min(mark for mark in marks if mark > seconds)


def _nemo_xmas_copy_save():
    """True only when the server's --data folder lies outside this PC's real game-data folder (a copy of a save)."""
    argv = [a for a in (getattr(_nemo_sys, 'argv', None) or []) if isinstance(a, str)]
    data = None
    for index, arg in enumerate(argv):
        if arg == '--data' and index + 1 < len(argv):
            data = argv[index + 1]
        elif arg.startswith('--data='):
            data = arg[len('--data='):]
    if not data:
        return False
    env = _nemo_os.environ
    roots = [_nemo_os.path.join(env['LOCALAPPDATA'], 'NemosReef')] if env.get('LOCALAPPDATA') else []
    roots.append(_nemo_os.path.join(env.get('XDG_DATA_HOME') or _nemo_os.path.join(_nemo_os.path.expanduser('~'),
                                                                                   '.local', 'share'), 'nemos-reef'))
    full = _nemo_os.path.normcase(_nemo_os.path.realpath(data))
    for root in roots:
        root = _nemo_os.path.normcase(_nemo_os.path.realpath(root))
        if full == root or full.startswith(root.rstrip(_nemo_os.sep) + _nemo_os.sep):
            return False
    return True


def _nemo_xmas_easy(targets):
    """Extra easy homework: each task count halved, rounded down, at least 1 (anything that is not a count is kept)."""
    out = []
    for pid, count in targets:
        if isinstance(count, int) and not isinstance(count, bool) and count > 0:
            count = max(1, count // 2)
        out.append((pid, count))
    return out


def _nemo_xmas_definition(wd, definitions, season, chest_day):
    """Change one freshly built definition for the day. True when something changed."""
    changed = False
    if season:
        for p in wd.get('questPrototypeList') or []:
            if isinstance(p, dict) and p.get('type') == 'HOMEWORK' and p.get('descriptionStringId') == _NEMO_XMAS_TEXT[0]:
                p['descriptionStringId'] = _NEMO_XMAS_TEXT[1]
                changed = True
    if chest_day:
        zero = definitions.cost()       # opens without spines, as the tutorial chest (worlddef.chests)
        for chest in wd.get('chestsList') or []:
            for rule in chest.get('costs') or []:
                rule.update(minCost=dict(zero), maxCost=dict(zero), minAppearanceTime=_NEMO_XMAS_APPEAR[0],
                            maxAppearanceTime=_NEMO_XMAS_APPEAR[1])
                changed = True
        for level in wd.get('levelList') or []:
            level['minChests'], level['maxChests'] = _NEMO_XMAS_CHESTS
            changed = True
    return changed


def _nemo_fix_xmas(journal, namespace):
    """OFF unless NEMO_SRV_XMAS=1. During the revival's Christmas window (the PC's date) the day's homework opens with each count
    halved (quests.Story.open_homework itself, so PACE's harvest cap, wrapped around it per game, comes first and the
    halving still counts; a homework already opened that day is kept, so nothing is given twice) and the homework
    quests say STR_HOMEWORK_TEXT_CHRISTMAS; on 20 December every chest
    rule opens for free and chests come more often. worlddef.build makes every definition the server sends, so the
    changes go in there, stamped again; the story's events_until (the server's own rebuild time) is lowered to the next
    change, so the definition is rebuilt then without a restart. Outside the window nothing changes.
    Test only: NEMO_SRV_XMAS_TEST_CHESTS=1 makes every definition a chest day (and season), but only when the server's
    save is a copy outside the PC's real game-data folder; no start of the game sets it."""
    definitions, quests_module = namespace['worlddef'], namespace['quests']
    original_build = definitions.build
    if not callable(original_build) or not callable(definitions.finish) or not callable(getattr(definitions, 'cost', None)):
        raise TypeError('worlddef.build, worlddef.finish or worlddef.cost is not a function')
    (m1, d1), (m2, d2) = quests_module.Story.SEASONS['christmas']
    if not all(isinstance(x, int) for x in (m1, d1, m2, d2)) or not (m1, d1) <= _NEMO_XMAS_CHEST_DAY <= (m2, d2):
        raise ValueError('the Christmas window %r does not hold 20 December' % ((m1, d1), (m2, d2)))
    before = list(_NEMO_XMAS_SEASON)
    _NEMO_XMAS_SEASON[:] = [((m1, d1), (m2, d2))]
    journal.append(lambda: _NEMO_XMAS_SEASON.__setitem__(slice(None), before))
    import copy
    import time
    test_chests = _nemo_os.environ.get(_NEMO_XMAS_TEST) == '1'

    def build(*args, **kwargs):
        wd = original_build(*args, **kwargs)
        try:
            now = time.time()
            season, chest_day = _nemo_xmas_state(now)
            if test_chests:
                if _nemo_xmas_copy_save():
                    season = chest_day = True
                    _nemo_count('XMAS test chest day (copy save)')
                else:
                    _nemo_problem('Fix XMAS: %s=1 is ignored: the save is not a copy' % _NEMO_XMAS_TEST, 'XMAS test')
            story = args[1] if len(args) > 1 else kwargs.get('story')
            if story is not None:
                until = _nemo_xmas_next_change(now)
                if not getattr(story, 'events_until', 0) or until < story.events_until:
                    story.events_until = until
            if season and isinstance(wd, dict):
                kept = {k: copy.deepcopy(wd[k]) for k in ('questPrototypeList', 'chestsList', 'levelList', 'version')
                        if k in wd}
                try:
                    if _nemo_xmas_definition(wd, definitions, season, chest_day):
                        definitions.finish(wd)
                        _nemo_count('XMAS definitions changed' + (' (chest day)' if chest_day else ''))
                except BaseException:
                    wd.update(kept)
                    raise
        except Exception as error:
            _nemo_problem(_nemo_error_text('Fix XMAS could not change the definition; it is the original', error), 'XMAS')
        return wd

    build._nemo_original = original_build
    _nemo_patch(journal, definitions, 'build', build)

    story_class = quests_module.Story
    original_homework = story_class.open_homework
    if not callable(original_homework):
        raise TypeError('quests.Story.open_homework is not a function')

    def open_homework(self, w, today, weekday, targets):
        try:
            if _nemo_xmas_homework_season(today, time.time()):
                targets = _nemo_xmas_easy(targets)
        except Exception as error:
            _nemo_problem(_nemo_error_text('Fix XMAS could not make the homework easy; it is the normal one', error),
                          'XMAS homework')
        return original_homework(self, w, today, weekday, targets)

    open_homework._nemo_original = original_homework
    _nemo_patch(journal, story_class, 'open_homework', open_homework)
# <<< XMAS: end


# >>> NEWS: begin (2026-12-10, fix round 2026-12-11; diagnosis/2026-12-10_xmas-news)
# ---------------------------------------------------------------------------------------------- NEWS
# The game's own "What's new" message (libsdr.so, read only): msg::WhatsNewManager::loadWhatsNewDefs reads each entry
# of worldDef.whatsNewList as {messageId, worldVersion, infoMsg}; checkIfMessageWasShown walks the list from its END,
# skips an entry whose messageId (hashed) the game has already stored in its options, and takes the first one whose
# worldVersion equals the version of the definition it runs (on a first install it stores that one page without
# showing it, so a new player sees the next page at the next start); showWhatsNewMessage shows infoMsg as a TEXT KEY
# (TextManager::getString) under the title STR_TITLE, one page per game start (GameScreen::doPostGetUserSettings), and
# its OK button stores the id. "|" is a line break in the texts.
# Limits from the original's own What's-new texts (STR_INFO_MSG_01..04, STR_NEW_CHRISTMAS_01): at most 230 characters
# and 9 lines; only characters the original English text table uses (no "|" inside a line, no "{", "}" or "$").
# The text is made from _NEMO_NEWS_ITEMS, in this order: (builds, line). A line is sent only when every build it names
# ships ("!build": only when that build does not). A build ships when it is in _NEMO_NEWS_SHIPS (the wiring step
# lists what the same install brings) and, for a server switch (_NEMO_NEWS_SWITCHES), only while that switch is on.
# A changed page gets a new id and key, so the game shows it again.
_NEMO_NEWS_ITEMS = (
    (('pace',), 'Game pace closer to the original.'),
    (('nursery', 'rare'), 'Missing Nursery items and rare plants are back.'),
    (('shop',), 'Shop works like the original.'),
    (('bubbles',), 'Bubbles rise from the volcano.'),
    (('patch',), 'Patch Power quest fixed.'),
    (('eye',), 'The eye button hides the buttons.'),
    (('loading',), 'Faster loading.'),
    (('xmas',), 'Christmas 8-31 Dec: easy homework, free chests on the 20th.'),
    (('book-guests',), 'The collection book can be completed.'),
    (('sound', '!saves'), 'F8: sound and music settings.'),
    (('sound', 'saves'), 'F8: sound, music, save slots.'),
    (('replace',), 'Place items again and again.'),
    (('qol',), 'F12 takes a picture without buttons.'),
)
_NEMO_NEWS_SHIPS = ('pace', 'nursery', 'rare', 'shop', 'bubbles', 'patch', 'eye', 'loading', 'xmas', 'book-guests', 'sound', 'saves', 'replace', 'qol', 'smallfish', 'bubbles2')
_NEMO_NEWS_SWITCHES = {'xmas': ('XMAS',), 'book-guests': ('BOOK', 'GUESTS')}
_NEMO_NEWS_LIMITS = (230, 9, 3)     # characters per page, lines per page, pages
_NEMO_NEWS_DRAWN = frozenset(' !"%&\'()+,-./0123456789:;?@ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz')


def _nemo_news_lines(ships, on):
    """The lines of _NEMO_NEWS_ITEMS whose builds ship, in list order (on: the server switches that are on)."""
    def shipping(build):
        return build in ships and all(on.get(name) for name in _NEMO_NEWS_SWITCHES.get(build, ()))
    return [line for builds, line in _NEMO_NEWS_ITEMS
            if all(not shipping(b[1:]) if b.startswith('!') else shipping(b) for b in builds)]


def _nemo_news_pages(lines):
    """Whole lines filled into pages in order: "What's new (n of N)", an empty line, then the lines."""
    chars, most, _ = _NEMO_NEWS_LIMITS
    head = "What's new (9 of 9)"            # the longest heading, so a page never outgrows its limit afterwards
    groups, current = [], []
    for line in lines:
        if current and (len(head + '||' + '|'.join(current + [line])) > chars or len(current) + 3 > most):
            groups.append(current)
            current = []
        current.append(line)
    if current:
        groups.append(current)
    return ["What's new" + (' (%d of %d)' % (n, len(groups)) if len(groups) > 1 else '') + '||' + '|'.join(group)
            for n, group in enumerate(groups, 1)]


def _nemo_news_problems(pages):
    """What keeps these pages from being sent (empty list: none)."""
    chars, lines, most = _NEMO_NEWS_LIMITS
    out = []
    if not isinstance(pages, (list, tuple)) or not 1 <= len(pages) <= most:
        return ['there must be 1 to %d pages' % most]
    for number, page in enumerate(pages, 1):
        if not isinstance(page, str) or not page.strip('| '):
            out.append('page %d is empty' % number)
            continue
        if len(page) > chars:
            out.append('page %d has %d characters (at most %d)' % (number, len(page), chars))
        if page.count('|') + 1 > lines:
            out.append('page %d has %d lines (at most %d)' % (number, page.count('|') + 1, lines))
        bad = sorted(set(page.replace('|', '')) - _NEMO_NEWS_DRAWN)
        if bad:
            out.append('page %d has characters the game may not draw: %s' % (number, ' '.join(repr(c) for c in bad)))
    return out


def _nemo_news_entries(pages):
    """[(messageId, text key, text)] in list order: page 1 LAST, because the game shows the last unseen entry first."""
    import hashlib
    out = []
    for page in pages:
        digest = hashlib.sha1(page.encode('utf-8')).hexdigest()[:12]
        out.append(('nemo-news-' + digest, 'STR_NEMO_NEWS_' + digest.upper(), page))
    return list(reversed(out))


def _nemo_fix_news(journal, namespace):
    """OFF unless NEMO_SRV_NEWS=1. Two places: quests.Story.texts (the texts the server adds to the downloaded bundle)
    gets one key per page, which also gives the bundle a new id (Story.extend_worlddef and Game.__init__ hash these
    texts; the game keeps a bundle per id and would not ask again otherwise); worlddef.finish, which stamps every
    definition the server sends (the normal and Kids ones, the per-level copies, the rebuilds), adds the entries to
    whatsNewList with worldVersion blank while the stamp is computed and then sets it to that stamp, so the game takes
    them for this very definition. The pages are made at each use from _NEMO_NEWS_ITEMS (after every fix is in, so
    the server switches' state is known). The safety start (menu choice 3, NEMO_FULL_UPDATE=0) sends none: its PC-side
    fixes are off, and a page the game shows there is never shown again (re-review 2026-12-11)."""
    definitions, story_class = namespace['worlddef'], namespace['quests'].Story
    safety_start = _nemo_os.environ.get('NEMO_FULL_UPDATE') == '0'
    original_finish, original_texts = definitions.finish, story_class.texts
    if not (callable(original_finish) and callable(original_texts)):
        raise TypeError('worlddef.finish or Story.texts is not a function')

    def current():
        if safety_start:
            return []
        lines = _nemo_news_lines(_NEMO_NEWS_SHIPS, _NEMO_STATE['on'])
        if not lines:
            return []
        pages = _nemo_news_pages(lines)
        problems = _nemo_news_problems(pages)
        if problems:
            _nemo_problem('Fix NEWS: the What\'s new message is not sent: ' + '; '.join(problems), 'NEWS')
            return []
        return _nemo_news_entries(pages)

    def finish(wd):
        entries = []
        if isinstance(wd, dict) and isinstance(wd.get('whatsNewList'), list):
            try:
                entries = current()
            except Exception as error:
                _nemo_problem(_nemo_error_text('Fix NEWS could not make its entries; none are sent', error), 'NEWS')
        if not entries:
            return original_finish(wd)
        ids = {mid for mid, _, _ in entries}
        others = [e for e in wd['whatsNewList'] if not (isinstance(e, dict) and e.get('messageId') in ids)]
        ours = [{'messageId': mid, 'worldVersion': '', 'infoMsg': key} for mid, key, _ in entries]
        wd['whatsNewList'] = others + ours
        result = original_finish(wd)
        for entry in ours:
            entry['worldVersion'] = str(wd.get('version', ''))
        return result

    def texts(self):
        out = original_texts(self)
        try:
            for _, key, page in current():
                out[key] = page
        except Exception as error:
            _nemo_problem(_nemo_error_text('Fix NEWS could not add its texts', error), 'NEWS texts')
        return out

    finish._nemo_original, texts._nemo_original = original_finish, original_texts
    _nemo_patch(journal, definitions, 'finish', finish)
    _nemo_patch(journal, story_class, 'texts', texts)
# <<< NEWS: end


# >>> BOOK: begin (2026-12-10; diagnosis/2026-12-10_fishbook-study, diagnosis/2026-12-10_book-guests)
# Fish nothing in the game gives (plain "base" graphics shown as their own fish, the guest crab, the gold seahorse):
# the collection book (every ET_CHARACTER prototype, DialogStickersAlbum::getFishipediaPrototypes) shows an empty
# sticker for each forever. The study's 18th, fish_ordinary_orange, stays: Bruce's minigame needs its prototype (the
# Revival's tools/build_story.py, QuestGameBruce). Their colour versions keep working: they name the graphic itself.
_NEMO_BOOK_HIDE = ('fish_guest_crab', 'fish_guest_jellyfish', 'fish_guest_octopus', 'fish_guest_seahorse',
                   'fish_guest_seahorse_gold', 'fish_rare_bicolor', 'fish_rare_clown_frogfish',
                   'fish_rare_emperor_angle_fish', 'fish_rare_hawk', 'fish_rare_lion', 'fish_rare_mandarin',
                   'fish_rare_pajama_cardinal', 'fish_rare_parrot', 'fish_rare_short_seamoth', 'fish_rare_stingray',
                   'fish_rare_trumpet', 'fish_rare_vampire')
# The visited starter reef (Game.friend_world) puts two of them in: the same graphic, uncoloured / nearly white
_NEMO_BOOK_LOOKALIKE = {'fish_rare_lion': 'fish_rare_lion_darkblue', 'fish_guest_seahorse': 'fish_guest_seahorse_white'}
_NEMO_BOOK_LISTS = ('fishPrototypeList', 'ambientFishPrototypeList')


def _nemo_book_found(text):
    """The hidden ids named in a piece of JSON text (as whole strings)."""
    return {pid for pid in _NEMO_BOOK_HIDE if ('"%s"' % pid) in text}


def _nemo_book_saved(args):
    """Hidden ids that a saved reef holds (read-only, before the server opens its store): set() after a reset or with
    no save; None when the save cannot be read (then nothing is hidden)."""
    if getattr(args, 'reset_all', False) or getattr(args, 'reset_worlds', False):
        return set()
    path = _nemo_os.path.join(str(getattr(args, 'data', '')), 'nemo.db')
    if not _nemo_os.path.isfile(path):
        return set()
    try:
        import json
        import sqlite3
        import urllib.request
        db = sqlite3.connect('file:%s?mode=ro' % urllib.request.pathname2url(_nemo_os.path.abspath(path)), uri=True)
        try:
            rows = db.execute('SELECT world FROM worlds').fetchall()
        finally:
            db.close()
        found = set()
        for (text,) in rows:
            found |= _nemo_book_found(json.dumps(json.loads(text)))
        return found
    except Exception as error:
        _nemo_problem(_nemo_error_text('Fix BOOK could not read the saved reefs; the collection book stays as it is',
                                       error), 'BOOK save')
        return None


def _nemo_book_named(data):
    """Hidden ids the story names where a fish is given or shown (quests, dialogs, combinations, rare-plant lists,
    challenge prizes, seed results): such a fish is not hidden. Item entries (an item's own key, a colour version's
    base) do not count."""
    import json
    parts = [data.get(k) for k in ('quests', 'dialogs', 'patterns', 'rareFish', 'challengeFish')]
    parts.append([it.get('results') for it in (data.get('items') or {}).values() if isinstance(it, dict)])
    return _nemo_book_found(json.dumps(parts))


def _nemo_book_strip(story, wd):
    """Takes the hidden fish out of a finished definition (before its version stamp), then runs the server's own
    check again; if that fails, everything is put back. Returns the ids taken out."""
    saved = _NEMO_STATE.get('book_saved')
    if saved is None:
        return []
    keep = set(saved) | set(_NEMO_STATE.get('book_keep') or ()) | _nemo_book_named(story.data)
    gone = {pid for pid in _NEMO_BOOK_HIDE if pid not in keep}
    if not gone:
        return []
    before = {k: wd[k] for k in _NEMO_BOOK_LISTS + ('ingameShopItems',) if k in wd}
    for k in _NEMO_BOOK_LISTS:
        if isinstance(wd.get(k), list):
            wd[k] = [p for p in wd[k] if not (isinstance(p, dict) and p.get('id') in gone)]
    if isinstance(wd.get('ingameShopItems'), list):
        wd['ingameShopItems'] = [s for s in wd['ingameShopItems']
                                 if not (isinstance(s, dict) and s.get('prototypeId') in gone)]
    try:
        story.check(wd)
    except Exception as error:
        wd.update(before)
        _nemo_problem(_nemo_error_text('Fix BOOK: the definition fails the server\'s own check without those fish, so '
                                       'they are kept (the collection book is the original)', error), 'BOOK check')
        return []
    return sorted(gone)


def _nemo_fix_book(journal, namespace):
    """OFF unless NEMO_SRV_BOOK=1. The collection book lists only fish that can be collected: the 17 of
    _NEMO_BOOK_HIDE leave the definition (normal, Kids and every per-reef copy, so the version changes by itself).
    A fish stays when a saved reef holds it (read at server start), when the story gives or shows it, or when the
    player's own reef holds one when its definition is asked for (the definitions are then made again with it), so
    no reef ever holds a fish the game does not know. The visited starter reef gets look-alikes."""
    story_class, game_class, reef_class = namespace['quests'].Story, namespace['Game'], namespace['actions'].Reef
    original_extend, original_init = story_class.extend_worlddef, game_class.__init__
    original_version, original_add = game_class.player_world_version, reef_class.add_entity

    def extend_worlddef(self, wd):
        result = original_extend(self, wd)
        try:
            if _nemo_book_strip(self, wd):
                _nemo_count('BOOK definitions without the never-given fish')
        except Exception as error:
            _nemo_problem(_nemo_error_text('Fix BOOK could not take the never-given fish out of the book', error),
                          'BOOK strip')
        return result

    def __init__(self, args):
        _NEMO_STATE.update(book_saved=_nemo_book_saved(args), book_keep=set())
        return original_init(self, args)

    def player_world_version(self, w, exchange_client=False):
        try:
            if isinstance(w, dict) and _NEMO_STATE.get('book_saved') is not None:
                import json
                new = {pid for pid in _nemo_book_found(json.dumps(w)) if self.reef.protos.get(pid)[0] is None}
                if new:
                    _NEMO_STATE['book_keep'] = set(_NEMO_STATE.get('book_keep') or ()) | new
                    with self.world_lock:
                        self.publish_worlddefs(rebuild=True)
                        for key in _NEMO_BOOK_LISTS:
                            for p in self.worlddef.get(key, []):
                                if isinstance(p, dict) and p.get('id') in new:
                                    self.reef.protos.by_id[p['id']] = ('fishes', p)
                    _nemo_count('BOOK definitions made again for a reef holding a hidden fish')
        except Exception as error:
            _nemo_problem(_nemo_error_text('Fix BOOK could not check this reef\'s fish', error), 'BOOK reef')
        return original_version(self, w, exchange_client)

    def add_entity(self, w, pid, *args, **kwargs):
        other = _NEMO_BOOK_LOOKALIKE.get(pid)
        if other and self.protos.get(pid)[0] is None and self.protos.get(other)[0] is not None:
            pid = other
        return original_add(self, w, pid, *args, **kwargs)

    extend_worlddef._nemo_original, __init__._nemo_original = original_extend, original_init
    player_world_version._nemo_original, add_entity._nemo_original = original_version, original_add
    _nemo_patch(journal, story_class, 'extend_worlddef', extend_worlddef)
    _nemo_patch(journal, game_class, '__init__', __init__)
    _nemo_patch(journal, game_class, 'player_world_version', player_world_version)
    _nemo_patch(journal, reef_class, 'add_entity', add_entity)
# <<< BOOK: end


# ---------------------------------------------------------------------------------------------- GUESTS
# >>> GUESTS: begin (2026-12-10; diagnosis/2026-12-10_book-guests, video-survey-2, ideas)
# Friends whose quest opens at another level than they arrived at in the original game, where the evidence holds:
#   Crush and Squirt (squirt_quest_01) at the end of level 6: Lois Hardage's Let's Play part 2 (level 6 on screen at
#     1124-1131 s, level 7 by 1338 s); seen once.
#   Deb (tankgang_deb) at level 33: Gametrender 2013, the French Noeru Feather forum, GamesDreams and ChapterCheats.
# (quest, level today, original level)
_NEMO_GUESTS_MOVES = (('squirt_quest_01', 7, 6), ('tankgang_deb', 32, 33))
# Guest fish came one at a time, at the start of these levels (KL 2026-12-11: "Have it like in the original"):
#   5, 11: several sources (4PDA topic 410916, ChapterCheats 32832, Lois Hardage's videos);
#   15: two sources (4PDA topic 410916 and one ChapterCheats 32832 answer);
#   9, 21, 25, 31, 36, 40, and 18, 23, 38 (after an update): one forum post only (4PDA 410916, 2013);
#   43, 46, 48, 50, 53: our guess, not seen: where the original's guest vitality cap steps up after 40 (fan wiki
#     table, story.json levels.vitality; up to 40 it steps at 5, 6, 10, 16, 21, 26, 31, 36, 40, so it is a weak hint).
# The Revival's own order stays and its chain is never changed: the server's log-in step (Story.migrate) counts as
# done every quest an open or finished quest waits for, so a new order would lose guests. A guest whose plants unlock
# later comes when they do, and the next ones follow it, one level apart.
_NEMO_GUESTS_LEVELS = (5, 9, 11, 15, 18, 21, 23, 25, 31, 36, 38, 40, 43, 46, 48, 50, 53)
# The brown seadragon (mission_02) already comes at 5 in the opening scenes; the other 16 form one chain, in this order
_NEMO_GUESTS_CHAIN = ('mission_01',) + tuple('mission_%02d' % n for n in range(3, 18))


def _nemo_guests_move(data):
    """Each quest from today's level to the original one, with the house it asks to build when that opens at the
    quest's level today (the Revival's own rule: an item never opens after the first quest that asks for it). Only a
    quest found at today's level moves; one already at the original level counts as done, so running it again
    changes nothing. Returns [(kind, id, old, new)]."""
    quests = {q.get('id'): q for q in data.get('quests', []) if isinstance(q, dict)}
    items = data.get('items') or {}
    out = []
    for qid, today, original in _NEMO_GUESTS_MOVES:
        q = quests.get(qid)
        level = int(q.get('level', 1)) if q else None
        if level == original:
            out.append(('quest', qid, original, original))
        if level != today:
            continue
        q['level'] = original
        out.append(('quest', qid, today, original))
        for task in q.get('tasks', []):
            params = task.get('params') or []
            it = items.get(params[1]) if task.get('cid') == 'CID_BUILT' and len(params) > 1 else None
            if isinstance(it, dict) and it.get('price') and int(it.get('level', 1)) == today:
                it['level'] = original
                out.append(('item', params[1], today, original))
    return out


def _nemo_fix_guests(journal, namespace):
    """OFF unless NEMO_SRV_GUESTS=1. Crush and Squirt's quest opens at level 6 and Deb's at 33, as in the original;
    their houses open with them (done on the freshly read story.json data right after economy.configure_story, so
    the quest rewards stay as today, and before PACE's level rules); the guest missions come one at a time on the
    original guest levels (_nemo_fix_guest_missions). Finished quests stay finished and open ones stay open, and a
    fish is never given twice (quest_done), so a reef that has them keeps them."""
    economy = namespace['economy']
    original_configure = economy.configure_story
    if not callable(original_configure):
        raise TypeError('economy.configure_story is not a function')

    def configure_story(data, *args, **kwargs):
        result = original_configure(data, *args, **kwargs)
        try:
            if _nemo_guests_move(data):
                _nemo_count('GUESTS stories with the original friend levels')
            else:
                _nemo_problem('Fix GUESTS: none of %s is at its expected level in this story; nothing moved'
                              % ', '.join(q for q, _, _ in _NEMO_GUESTS_MOVES), 'GUESTS none')
        except Exception as error:
            _nemo_problem(_nemo_error_text('Fix GUESTS could not move the friend quests; they open as today', error),
                          'GUESTS')
        return result

    configure_story._nemo_original = original_configure
    _nemo_patch(journal, economy, 'configure_story', configure_story)
    _nemo_fix_guest_missions(journal, namespace)


def _nemo_guests_need(data, q):
    """The level from which every sold item of quest q's fish combination can be bought (a Kids one uses one of
    these plants)."""
    items = data.get('items') or {}
    patterns = {pt.get('id'): pt for pt in data.get('patterns', []) if isinstance(pt, dict)}
    asked = set()
    for task in q.get('tasks', []):
        params = task.get('params') or []
        pt = patterns.get(params[1]) if task.get('cid') == 'CID_PATTERN' and len(params) > 1 else None
        if pt:
            asked.update([pt.get('centralPrototype')] + list(pt.get('nearPrototypes') or []))
    sold = [p for p in asked if isinstance(items.get(p), dict) and items[p].get('price')]
    return max([int(items[p].get('level', 1)) for p in sold] or [1])


def _nemo_guests_schedule(data):
    """The 16 chained guest missions, in the Revival's own order, to the original guest levels after 5, one each: the
    next such level, or later when the mission's sold plants unlock later, and always one level after the one
    before. The whole plan is made before anything is written, so a failure changes nothing. Only levels change.
    Returns {mission: level}, or a text saying why nothing changed. Running it again gives the same."""
    quests = {q.get('id'): q for q in data.get('quests', []) if isinstance(q, dict)}
    missing = [m for m in _NEMO_GUESTS_CHAIN if m not in quests]
    if missing:
        return 'guest missions missing from this story (%s)' % ', '.join(missing)
    chain = _NEMO_GUESTS_CHAIN
    if any(quests[m].get('after') != [chain[i - 1]] for i, m in enumerate(chain) if i):
        return 'the guest missions are not the Revival\'s chain in this story'
    plan, level = {}, 0
    for m, slot in zip(chain, _NEMO_GUESTS_LEVELS[1:]):
        level = max(slot, level + 1, _nemo_guests_need(data, quests[m]))
        plan[m] = level
    for m, level in plan.items():
        quests[m]['level'] = level
    return plan


def _nemo_fix_guest_missions(journal, namespace):
    """Guest missions on the original guest levels: done on the story's data when the world definition is made
    (Story.add_items, after PACE's unlock levels, before the quests are written; levels are read only by catch_up).
    Finished missions stay finished and open ones open; the chain is the Revival's, so a reef keeps its place in it
    with GUESTS on or off."""
    story_class = namespace['quests'].Story
    original_add_items = story_class.add_items

    def add_items(self, wd):
        result = original_add_items(self, wd)
        try:
            plan = _nemo_guests_schedule(self.data)
            if isinstance(plan, str):
                _nemo_problem('Fix GUESTS: %s; the guest missions open as today' % plan, 'GUESTS missions')
            else:
                _nemo_count('GUESTS stories with the guest missions on the original levels')
        except Exception as error:
            _nemo_problem(_nemo_error_text('Fix GUESTS could not move the guest missions; they open as today', error),
                          'GUESTS missions')
        return result

    add_items._nemo_original = original_add_items
    _nemo_patch(journal, story_class, 'add_items', add_items)
# <<< GUESTS: end


# ---------------------------------------------------------------------------------------------- FREESHOP
# >>> FREESHOP: begin (2026-12-11; diagnosis/2026-12-11_free-shop)
# Free packs in the game's own Treasures Cave (KL 2026-12-11): the original money packs are free and limited, with no
# money, no ads and no links. Nothing is given without a tap in the shop, an unused day is not saved up, and nothing
# outside the shop points to them. THE TABLE (amounts per reef level; pearls = base + more per 10 whole levels):
#   (pack, point id, original pack art, sand dollars x level, algae x level, pearls base, pearls more per 10 levels)
_NEMO_FREESHOP_PACKS = (
    ('mixed', 9104, 'shop_family_1', 250, 125, 10, 5),          # the original Family Pack card, left on every tab
    ('sanddollars', 9101, 'shop_coin_3', 500, 0, 0, 0),
    ('algae', 9102, 'shop_algae_4', 0, 250, 0, 0),
    ('pearls', 9103, 'shop_pearl_4', 0, 0, 20, 10),
)
_NEMO_FREESHOP_PER_DAY = 1       # free claims per reef per local day, all packs together
_NEMO_FREESHOP_SKU = 'nemo.free.'    # store id: nemo.free.<pack>.<YYYYMMDD>.<claims left that day>; the client reads it
_NEMO_FREESHOP_READY = 'NEMO_FREESHOP_STORE'   # set by the PC side's fix once it is in, before this server starts
# The game's own shop texts, which speak of money and buying (all languages get these English ones)
_NEMO_FREESHOP_TEXTS = {
    'STR_INAPP_PURCHASE': 'Treasures Cave',
    'STR_INAPP_PURCHASE_TEXT': 'One free pack a day: the Family Pack or one pack of Sand Dollars, Algae or Pearls.',
    'STR_INAPP_PURCHASE_TEXT_WIN': 'One free pack a day: the Family Pack or one pack of Sand Dollars, Algae or '
                                   'Pearls.',
    'STR_IAP_THANK_YOU_TITLE': 'Free Pearls', 'STR_IAP_THANK_YOU_TITLE_ALGAE': 'Free Algae',
    'STR_IAP_THANK_YOU_TITLE_SD': 'Free Sand Dollars', 'STR_IAP_THANK_YOU_TITLE_FP': 'Free Family Pack',
    'STR_IAP_THANK_YOU_DESC': 'Your free Pearls are in your reef. Come back tomorrow for another free pack!',
    'STR_IAP_THANK_YOU_DESC_ALGAE': 'Your free Algae are in your reef. Come back tomorrow for another free pack!',
    'STR_IAP_THANK_YOU_DESC_SD': 'Your free Sand Dollars are in your reef. Come back tomorrow for another free pack!',
    'STR_IAP_THANK_YOU_DESC_FP': 'Your free Family Pack is in your reef. Come back tomorrow for another free pack!',
    'STR_PURCHASE_WARNING_PROGRESS': 'Your free pack is still on its way. Please wait a moment.',
    'STR_PURCHASE_WARNING_LOGIN': 'The free packs are not ready. Please start the game again.',
    'STR_STORE_SAVE': 'FREE',    # the Family Pack badge; its percent needs priced single packs (study runs s1, w1)
    'STR_PRICE': 'FREE',         # a card's button when the store's details never came (review 2026-12-11)
}


def _nemo_freeshop_day():
    import time
    return time.strftime('%Y%m%d', time.localtime(time.time()))


def _nemo_freeshop_amounts(row, level):
    """(sand dollars, algae, pearls) of one table row at this reef level."""
    _, _, _, coins, algae, pearls, per10 = row
    return coins * level, algae * level, (pearls + per10 * (level // 10)) if (pearls or per10) else 0


def _nemo_freeshop_left(w, day):
    state = w.get('nemoFreeShop') if isinstance(w, dict) else None
    used = int(state.get('count', 0)) if isinstance(state, dict) and state.get('day') == day else 0
    return max(0, _NEMO_FREESHOP_PER_DAY - used)


def _nemo_freeshop_points(level, day, left):
    """The packs as the game reads its price points (flat: InAppShopManager::initInAppContent; study run e1)."""
    out = []
    for order, row in enumerate(_NEMO_FREESHOP_PACKS, 1):
        pack, pid, art = row[:3]
        coins, algae, pearls = _nemo_freeshop_amounts(row, level)
        reward = {'xp': 0, 'virtualMoney': coins, 'hardMoney': pearls, 'energy': algae, 'lowTool': 0, 'highTool': 0}
        out.append({'id': str(pid), 'active': True, 'shop': 'GOOGLE', 'graphicalId': art, 'price': 0.0,
                    'guiOrder': order, 'reward': reward, 'freeReward': {k: 0 for k in reward},
                    'shopItemId': '%s%s.%s.%d' % (_NEMO_FREESHOP_SKU, pack, day, left), 'currency': 'USD',
                    'packNameId': 'STR_FAMILY_PACK' if pack == 'mixed' else _NEMO_FREESHOP_SKU + pack,
                    'levelRange': {'levelFrom': 1, 'levelTo': 100}})
    return out


def _nemo_fix_freeshop(journal, namespace):
    """OFF unless NEMO_SRV_FREESHOP=1. Sends the free packs and the free wording only while the client's own fix
    (NEMO_FIX_FREESHOP=1, which answers the game's store) is in: it sets NEMO_FREESHOP_STORE=1 before play.py starts
    this server, and the plain client stops the game when the shop has a pack (study run a1). The game asks for a
    pack with confirmPurchase {shopItemId, receipt} and adds nothing itself: the server gives the pack to the reef's
    status and answers the pack's point id (study runs g0, g1); a claim over the day's limit gets nothing (200 with no
    ids: the game does not ask again, study run h2; the PC side stops such a tap before it gets here)."""
    environ = _nemo_os.environ
    if not (environ.get('NEMO_FIX_FREESHOP') == '1' and environ.get(_NEMO_FREESHOP_READY) == '1'
            and environ.get('NEMO_FULL_UPDATE') != '0' and environ.get('NEMO_MEASURE') != '0'):
        _nemo_say('Fix FREESHOP: the game\'s free-shop fix is off for this run, so no free packs are sent.')
        return
    game_class, story_class = namespace['Game'], namespace['quests'].Story
    definitions, economy, xor = namespace['worlddef'], namespace['economy'], namespace['xor']
    original_version, original_reaction, original_texts = (game_class.player_world_version, game_class.reaction,
                                                           story_class.texts)
    if not all(callable(f) for f in (original_version, original_reaction, original_texts, definitions.finish, xor)):
        raise TypeError('Game.player_world_version, Game.reaction, Story.texts or worlddef.finish is not a function')
    rows = {row[0]: row for row in _NEMO_FREESHOP_PACKS}

    def player_world_version(self, w, exchange_client=False):
        version = original_version(self, w, exchange_client)
        try:
            import json
            day = _nemo_freeshop_day()
            if isinstance(w, dict):
                level = max(1, min(economy.MAX_LEVEL, int(w['status'].get('level', 1))))
                left = _nemo_freeshop_left(w, day)
            else:       # a new player asks before its reef exists (getcurrentworldversion comes before startgame)
                level, left = 1, _NEMO_FREESHOP_PER_DAY
            key = (version, level, day, left)
            cache = self.__dict__.setdefault('_nemo_freeshop_versions', {})
            with self.world_lock:
                own = cache.get(key)
                if own is None or own not in self.worlddef_blobs:
                    wd = json.loads(xor(self.worlddef_blobs[version])[:-1].decode('utf-8'))
                    wd['inAppPricePoints'] = _nemo_freeshop_points(*key[1:])
                    # the old offer-wall card (Tapjoy) sits beside the free Pearls pack and does nothing on PC
                    wd.setdefault('globalSettings', {})['tapjoyOn'] = False
                    definitions.finish(wd)
                    own = str(wd['version'])
                    self.worlddef_blobs[own] = namespace['encode_worlddef'](wd)
                    cache[key] = own
                    _nemo_count('FREESHOP definitions made')
                return own
        except Exception as error:
            _nemo_problem(_nemo_error_text('Fix FREESHOP could not add the free packs; the shop has none', error),
                          'FREESHOP definition')
            return version

    def reaction(self, w, action, stamp=None, exchange_client=False):
        data = action.get('data') if isinstance(action, dict) else None
        sku = data.get('shopItemId') if isinstance(data, dict) else None
        if not (isinstance(sku, str) and sku.startswith(_NEMO_FREESHOP_SKU)
                and action.get('action') == 'confirmPurchase'):
            return original_reaction(self, w, action, stamp, exchange_client)
        given = []
        try:
            row = rows.get(sku[len(_NEMO_FREESHOP_SKU):].split('.')[0])
            day = _nemo_freeshop_day()
            if isinstance(w, dict) and row and _nemo_freeshop_left(w, day) > 0:
                level = max(1, min(economy.MAX_LEVEL, int(w['status'].get('level', 1))))
                coins, algae, pearls = _nemo_freeshop_amounts(row, level)
                state = w.get('nemoFreeShop')
                count = int(state.get('count', 0)) if isinstance(state, dict) and state.get('day') == day else 0
                self.reef.earn(w, definitions.reward(coins=coins, pearls=pearls, algae=algae))
                w['nemoFreeShop'] = {'day': day, 'count': count + 1, 'last': row[0]}
                given = [str(row[1])]
                _nemo_count('FREESHOP packs given')
            else:
                _nemo_count('FREESHOP claims refused')
        except Exception as error:
            _nemo_problem(_nemo_error_text('Fix FREESHOP could not give a free pack', error), 'FREESHOP claim')
        return {'aid': action.get('aid'), 'resultCode': 200, 'data': {'inAppPricepointIds': given}}

    def texts(self):
        out = original_texts(self)
        out.update(_NEMO_FREESHOP_TEXTS)
        return out

    player_world_version._nemo_original, reaction._nemo_original = original_version, original_reaction
    texts._nemo_original = original_texts
    _nemo_patch(journal, game_class, 'player_world_version', player_world_version)
    _nemo_patch(journal, game_class, 'reaction', reaction)
    _nemo_patch(journal, story_class, 'texts', texts)
# <<< FREESHOP: end


# ---------------------------------------------------------------------------------------------- PARENTWATCH
# >>> PARENTWATCH: begin (2026-12-12, HANDOVER 12-12 ~02:55). When the game process ends hard (closed while not
# responding, a crash, Task Manager), play.py's "finally: server.terminate()" never runs and the server child ran on.
_NEMO_PARENT_WAIT = 10                              # seconds to let a request or save in progress finish


def _nemo_parent_waiter(ppid):
    """(a function that returns once process ppid has ended, None) when ppid runs this same program (the game's own
    server child), else (None, why). The parent is opened at once, so a reused pid is never mistaken for it."""
    me = _nemo_os.path.normcase(_nemo_os.path.realpath(_nemo_sys.executable))
    if _nemo_sys.platform == 'win32':
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                                      ctypes.POINTER(wintypes.DWORD)]
        kernel.WaitForSingleObject.restype = wintypes.DWORD
        kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        handle = kernel.OpenProcess(0x00100000 | 0x1000, False, ppid)    # SYNCHRONIZE, QUERY_LIMITED_INFORMATION
        if not handle:
            return None, 'cannot open the parent process (error %d)' % ctypes.get_last_error()
        name, size = ctypes.create_unicode_buffer(32768), wintypes.DWORD(32768)
        if not kernel.QueryFullProcessImageNameW(handle, 0, name, ctypes.byref(size)):
            return None, 'cannot read the parent\'s program (error %d)' % ctypes.get_last_error()
        if _nemo_os.path.normcase(_nemo_os.path.realpath(name.value)) != me:
            return None, 'not started by the game (parent: %s)' % _nemo_os.path.basename(name.value)
        return (lambda: kernel.WaitForSingleObject(handle, 0xFFFFFFFF) == 0), None     # WAIT_OBJECT_0 only
    try:
        parent = _nemo_os.path.normcase(_nemo_os.path.realpath('/proc/%d/exe' % ppid))
    except OSError as error:
        return None, 'cannot read the parent\'s program (%s)' % error
    if parent != me:
        return None, 'not started by the game (parent: %s)' % _nemo_os.path.basename(parent)

    def wait():
        import time
        while _nemo_os.getppid() == ppid:       # Linux gives an orphan a new parent
            time.sleep(0.5)
        return True
    return wait, None


def _nemo_parent_gone(namespace, exit, wait):
    """The game process is gone: end this server as terminate() would, once a request or save in progress has
    finished (at most 'wait' seconds for each), holding its locks so no new one starts. Saves nothing itself."""
    import time
    _nemo_say('Local server: the game process has ended; this server ends too (NEMO_SRV_PARENTWATCH).')
    end = time.monotonic() + wait
    game = None
    while game is None and time.monotonic() < end:      # still building the server: let it finish first
        game = getattr(namespace['Handler'], 'game', None)
        if game is None:
            time.sleep(0.1)
    for lock in ((game.world_lock, game.store.lock) if game is not None else ()):
        lock.acquire(timeout=wait)
    exit(0)


def _nemo_fix_parentwatch(journal, namespace):
    """ON unless NEMO_SRV_PARENTWATCH=0. The server child (started by the game, the same program) ends itself when
    the game process is gone; a server started by anything else is not watched."""
    original_main = namespace['main']

    def main(*args, **kwargs):
        try:
            ppid = _nemo_os.getppid()
            waiter, why = _nemo_parent_waiter(ppid)
            if waiter is None:
                _nemo_say('Local server: %s; it is not watched (NEMO_SRV_PARENTWATCH).' % why)
            else:
                def watch():
                    if not waiter():
                        _nemo_say('Local server: the wait for the game process failed; it stops watching '
                                  '(NEMO_SRV_PARENTWATCH).')
                        return
                    _nemo_parent_gone(namespace, _nemo_os._exit, _NEMO_PARENT_WAIT)
                import threading
                threading.Thread(target=watch, name='nemo-parentwatch', daemon=True).start()
                _nemo_say('Local server: watching the game process (pid %d); this server ends when it does.' % ppid)
        except Exception as error:
            _nemo_problem(_nemo_error_text('Fix PARENTWATCH could not watch the game process', error))
        return original_main(*args, **kwargs)

    main._nemo_original = original_main
    namespace['main'] = main
    journal.append(lambda: namespace.__setitem__('main', original_main))
# <<< PARENTWATCH: end


# ---------------------------------------------------------------------------------------------- STATUS
def _nemo_status_every(environment):
    """NEMO_SRV_STATUS_EVERY: after this many seconds without a status, an unchanged one is sent anyway.
    Whole seconds from 30 to 3600, default 120; 0 means never."""
    try:
        value = int(str(environment.get('NEMO_SRV_STATUS_EVERY', '120')).strip())
    except (TypeError, ValueError):
        return 120
    if value == 0:
        return 0
    if value < 0:
        return 120
    return min(3600, max(30, value))


def _nemo_fix_status(journal, namespace):
    """Every answer to the game's queued actions carries the player's whole "status" (Game.game: body['status']
    = w['status']), also when nothing in it changed, and the game treats each one as news: it calls every
    listener, and an open shop screen then refreshes every card it has built (libsdr.so: ComManager::
    loadingFinished -> TheUser::updateUserStatus -> UserStatus::callAllListeners -> ShopScreen::refresh).
    Measured 2026-12-06 with the Nursery open: after every 10-second keep-alive the game made 0.7 to 1.3 million
    C-library calls and stood still for 4 to 7 seconds. The game's own code treats the status as optional
    (hasKey("status") at 0x2e8720), so: send it only when it differs from the one this player's game last got.

    It is still sent, changed or not:
      * in the first TWO answers after anything that could have put the game out of step: an answer that is not
        an answer to queued actions (startgame, a visit, a reset), a request without lastStamp or whose lastStamp
        is not our last stamp, a resumeGame action, any error code or errorData, an odd request or answer.
        Two, because the game ignores the status in the first answer it gets after it starts, and because it
        reads the status of an answer BEFORE that answer's reactions (the data of resumeGame comes as one);
      * when none has gone out for NEMO_SRV_STATUS_EVERY seconds (default 120, 0 = never): the game runs its
        treasure, daily-reward and rare-seed checks only when a status arrives.
    Answers that carry "messages" get no special treatment: unconfirmed messages are repeated with every
    keep-alive, so sending the status with them would bring the 10-second stop back."""
    import json as json_module
    import threading
    import time as time_module
    game_class = namespace['Game']
    original_envelope = game_class.envelope
    lock = threading.Lock()
    every = _nemo_status_every(_nemo_os.environ)
    # uid -> [JSON text of the status the game has, stamp of our last answer, answers that still must carry
    #         the status, clock reading when a status last went out]
    sent = {}
    _NEMO_STATE['status_sent'] = sent
    _NEMO_STATE['status_every'] = every

    def now():
        clock = _NEMO_STATE.get('status_clock')      # tests put their own clock here
        return clock() if clock is not None else time_module.monotonic()

    def out_of_step(body, request, before):
        """True when the game may not hold the status we think it holds."""
        if before is None or 'lastStamp' not in request or before[1] != request['lastStamp']:
            return True
        if body.get('resultCode', 200) != 200 or 'errorData' in body:
            return True
        reactions = body.get('reactions')
        if not isinstance(reactions, list):
            return True
        for reaction in reactions:
            if not isinstance(reaction, dict) or reaction.get('resultCode', 200) != 200:
                return True
        actions = request.get('actions')
        if not isinstance(actions, list):
            return True
        for action in actions:
            if not isinstance(action, dict) or action.get('action') == 'resumeGame':
                return True
        return False

    def envelope(self, body, req):
        try:
            request = req if isinstance(req, dict) else {}
            uid = request.get('uid')
            uid = None if uid is None or uid == '' else str(uid)
            with lock:
                if not isinstance(body, dict) or 'reactions' not in body:
                    if uid is None:     # startgame and friends: the next answers to actions carry the status
                        sent.clear()
                    else:
                        sent.pop(uid, None)
                elif uid is not None:
                    status = body.get('status')
                    if isinstance(status, dict):
                        text = json_module.dumps(status, sort_keys=True)
                        stamp = body.get('stamp', request.get('stamp', 0))
                        before = sent.get(uid)
                        moment = now()
                        if out_of_step(body, request, before):
                            sent[uid] = [text, stamp, 1, moment]
                            _nemo_count('STATUS sent')
                        elif before[2] > 0:
                            sent[uid] = [text, stamp, before[2] - 1, moment]
                            _nemo_count('STATUS sent')
                        elif before[0] != text:
                            sent[uid] = [text, stamp, 0, moment]
                            _nemo_count('STATUS sent')
                        elif every and moment - before[3] >= every:
                            sent[uid] = [text, stamp, 0, moment]
                            _nemo_count('STATUS sent unchanged (none for %d s)' % every)
                        else:
                            sent[uid] = [text, stamp, 0, before[3]]
                            _nemo_count('STATUS left out (unchanged)')
                            del body['status']      # last: a failure above must still send the status
                    else:
                        sent.pop(uid, None)
        except Exception as error:
            try:
                sent.clear()
            except Exception:
                pass
            _nemo_problem(_nemo_error_text('Fix STATUS could not compare the status; the reply is the original',
                                           error), 'STATUS')
        return original_envelope(self, body, req)

    envelope._nemo_original = original_envelope
    _nemo_patch(journal, game_class, 'envelope', envelope)


# ---------------------------------------------------------------------------------------------- ALIVE
def _nemo_alive_seconds(environment):
    """The keep-alive interval asked for with NEMO_SRV_ALIVE_SECONDS: whole seconds from 10 to 600, default 60."""
    try:
        value = int(str(environment.get('NEMO_SRV_ALIVE_SECONDS', '60')).strip())
    except (TypeError, ValueError):
        return 60
    return min(600, max(10, value))


def _nemo_fix_alive(journal, namespace):
    """OFF unless NEMO_SRV_ALIVE=1. A fallback for the same freeze: the game asks the server "anything new?" every
    globalSettings.aliveMessageInterval seconds (10 in worlddef.build). This makes it NEMO_SRV_ALIVE_SECONDS
    (default 60). The price: "finished growing" and "finished building" messages reach the game with that delay
    when the player does nothing else, because they travel in the answers. worlddef.build stamps the definition
    with a version made from its content, so it is stamped again here after the change (the server stamps it
    once more in publish_worlddefs): the version changes and the game fetches the definition again; switching
    the fix off changes the version back the same way."""
    worlddef_module = namespace['worlddef']
    original_build = worlddef_module.build
    if not callable(original_build) or not callable(worlddef_module.finish):
        raise TypeError('worlddef.build or worlddef.finish is not a function')
    seconds = _nemo_alive_seconds(_nemo_os.environ)

    def build(*args, **kwargs):
        definition = original_build(*args, **kwargs)
        try:
            settings = definition.get('globalSettings') if isinstance(definition, dict) else None
            if (isinstance(settings, dict) and isinstance(settings.get('aliveMessageInterval'), int)
                    and not isinstance(settings['aliveMessageInterval'], bool)):
                if settings['aliveMessageInterval'] < seconds:
                    before = settings['aliveMessageInterval']
                    settings['aliveMessageInterval'] = seconds
                    try:
                        worlddef_module.finish(definition)
                    except BaseException:
                        settings['aliveMessageInterval'] = before
                        raise
                    _nemo_count('ALIVE interval set to %d s' % seconds)
            else:
                _nemo_problem('Fix ALIVE found no whole-number aliveMessageInterval in the world definition; '
                              'it is left as it was', 'ALIVE')
        except Exception as error:
            _nemo_problem(_nemo_error_text('Fix ALIVE could not change the keep-alive interval; it is the '
                                           'original', error), 'ALIVE')
        return definition

    build._nemo_original = original_build
    _nemo_patch(journal, worlddef_module, 'build', build)


# ---------------------------------------------------------------------------------------------- the table
# (name, environment variable, on by default, install function). install(journal, namespace) patches the
# classes of this module's namespace and appends an undo callable to journal for everything it changes.
# A fix that is off by default is on only when its variable is exactly 1. To add a fix, add one line.
_NEMO_FIXES = [
    ('ANEMONE', 'NEMO_SRV_ANEMONE', True, _nemo_fix_anemone),
    ('Q1', 'NEMO_SRV_Q1', True, _nemo_fix_q1),
    ('Q2', 'NEMO_SRV_Q2', True, _nemo_fix_q2),
    ('Q3', 'NEMO_SRV_Q3', True, _nemo_fix_q3),
    ('PLACE', 'NEMO_SRV_PLACE', True, _nemo_fix_place),
    ('VISIT', 'NEMO_SRV_VISIT', True, _nemo_fix_visit),
    ('STATUS', 'NEMO_SRV_STATUS', True, _nemo_fix_status),
    ('COLOURS', 'NEMO_SRV_COLOURS', False, _nemo_fix_colours),   # KL agreed 2026-12-08; the menu turns it on (exactly 1)
    ('ALIVE', 'NEMO_SRV_ALIVE', False, _nemo_fix_alive),         # fallback for STATUS: on only when exactly 1
    ('HUD', 'NEMO_SRV_HUD', False, _nemo_fix_hud),               # eye button, bug 17: the menu turns it on
    ('PACE', 'NEMO_SRV_PACE', False, _nemo_fix_pace),            # slower game nearer the original, KL 2026-12-10
    ('NURSERY', 'NEMO_SRV_NURSERY', False, _nemo_fix_nursery),   # the 27 missing original Nursery items
    ('RARE', 'NEMO_SRV_RARE', False, _nemo_fix_rare),            # the original's missing rare plants and fish
    ('XMAS', 'NEMO_SRV_XMAS', False, _nemo_fix_xmas),            # the original's Christmas extras, KL 2026-12-10
    ('NEWS', 'NEMO_SRV_NEWS', False, _nemo_fix_news),            # the game's own What's new message
    ('BOOK', 'NEMO_SRV_BOOK', False, _nemo_fix_book),            # only collectable fish in the book, KL 2026-12-10
    ('GUESTS', 'NEMO_SRV_GUESTS', False, _nemo_fix_guests),      # Crush+Squirt L6, Deb L33, guests one per level
    ('FREESHOP', 'NEMO_SRV_FREESHOP', False, _nemo_fix_freeshop),  # free packs in the game's shop, KL 2026-12-11
    ('PARENTWATCH', 'NEMO_SRV_PARENTWATCH', True, _nemo_fix_parentwatch),  # server ends with the game, 2026-12-12
]


def _nemo_apply(namespace, environment):
    """Install every fix whose switch is on. Returns {name: 'on' | 'off' | 'FAILED'}. Never raises."""
    results = _NEMO_STATE['results']
    for name, variable, default, install in list(_NEMO_FIXES):
        try:
            value = environment.get(variable)
            wanted = (value != '0') if default else (value == '1')
        except Exception:
            wanted = bool(default)
        if not wanted:
            results[name] = 'off'
            continue
        journal = []
        try:
            install(journal, namespace)
            _NEMO_STATE['on'][name] = True
            results[name] = 'on'
        except Exception as error:
            results[name] = 'FAILED'
            _NEMO_STATE['on'].pop(name, None)
            for undo in reversed(journal):
                try:
                    undo()
                except Exception:
                    pass
            _nemo_problem(_nemo_error_text('Fix %s could not be installed; that part of the server runs as the '
                                           'original' % name, error))
    _nemo_say('Local server fixes: ' + ', '.join('%s %s' % (name, results.get(name, '?'))
                                                 for name, _, _, _ in _NEMO_FIXES))
    return results


if _nemo_os.environ.get('NEMO_LOCAL_FIXES') != '0':
    try:
        _nemo_apply(globals(), _nemo_os.environ)
    except Exception as _nemo_failure:   # broken local code must never stop the server
        _nemo_problem(_nemo_error_text('Local server fixes could not be applied', _nemo_failure))
else:
    _nemo_say('Local server fixes switched off for this run (NEMO_LOCAL_FIXES=0).')
