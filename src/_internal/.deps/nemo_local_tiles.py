"""Tile-highlight clean-up - part of KL's local package for Nemo's Reef Revival (2026-12-09).

OPT-IN: it runs only when the environment has NEMO_FIX_TILES exactly '1'. Otherwise apply() returns False and changes
nothing.

The bug (diagnosis/2026-12-09_tiles-build): TileHighlight::addVisualiseEntity (libsdr.so 0x1d7f2c) makes an entity
("prototypes/rectangle_pat") for every highlighted tile. When its colour effect ends, TileHighlight::update calls
TileHighlight::purgeTileCache (0x1d7ca0), which takes the entity off the screen and out of its own list but never
deletes it, so it stays in the EntityManager's map for the whole session (run 20261209-124312: 1,887 of 2,069). Every
search of that map walks them: the Nursery shortcut about 1,650 entities a call, 134 ms per Nursery refresh frame.

What it does: a code hook on the instruction right after 'bl purgeTileCache' in TileHighlight::update's loop over
highlights whose effect has ended (0x1d81e8; r4 the loop's set node, entity at +0x10; r5 the TileHighlight). After
the checks below it writes 1 to the entity's byte +0x13c, the game's own "delete now" flag (read only by
Entity::isToDelete), as Treasure::removeChest and EntityFish::updateLeaveVillage do. On the next frame the game's own
EntityManager::updateAllEntities deletes it with deleteEntity(iterator): its listeners (the effect manager drops the
ended effect), the map, the scene (already out), the destructor. Checks: the TileHighlight is the map's
([[IsoMap::m_Instance]+0x160]), the entity is a plain Entity (vtable:Entity) inside the heap with the TileHighlight's
own prototype (+0xcc == TH+0x44), nothing scheduled it yet (+0x13c 0, deadline +0xe4 -1), it is no longer in the
TileHighlight's list and not already waiting; the selected entity (IsoMap+0x154) is left alone and counted. So is
(left leaked, as without this file) a highlight that a PatternArea's entity set still holds: makeListOfEntities
(0x1cf77c) copies every entity on an area's tiles into it when a central plant is added, grows or is moved, nothing
takes a deleted entity out, and getColoredEntity (0x1ce8fa) calls through every entry. All sets are read once per
TileHighlight::update pass (PatternSystem [IsoMap+0x144], areas in its map at +4; checked node by node). Other hooks
only count: EntityManager::deleteEntity(iterator) (0x27ddd8, r1 the map node: confirms the deletion),
EntityManager::update (0x27ded8, once per game update: map size, and a flagged entity still there after
PENDING_UPDATES updates is a doubt), TileHighlight::hideAll (0x1d7d1c: entities it leaves off screen are NOT deleted).

How it gets on: as nemo_local_questarrow.py (frame_pacing.wait_for_frame wrapper; at a frame boundary the runtime, the
game's code (CODE_RANGES) and GOT words, the fast engine's Python (EXPECTED, when NEMO_CPU_BACKEND is dynarmic), then
the hooks and one flush). Any difference, doubt or error: it stays off or switches itself off (hooks return at once
and come off at the next frame boundary) and says why; nothing of this file can stop the game.
Counters for the session report: summary() (report key "tiles"). Undo: start the game without NEMO_FIX_TILES=1
(nothing is saved). uninstall() takes the hooks and the frame wrapper off.
Runs on Python 3.12 to 3.14; standard library only (hashlib, os, struct, sys).
"""
import os
import struct
import sys

VERSION = "KL local package 2026-12-09 / tiles 2 (purged tile highlights deleted by the game)"
SWITCH = "NEMO_FIX_TILES"
BASE = 0x01000000                 # load address of libsdr.so in the guest (reference smoke_original.py:25)
PURGED = BASE + 0x1d81e8          # TileHighlight::update: 'adds r0, r4, #0' after 'bl purgeTileCache'
DELETING = BASE + 0x27ddd8        # EntityManager::deleteEntity(iterator), first instruction
EM_UPDATE = BASE + 0x27ded8       # EntityManager::update, first instruction
HIDE_ALL = BASE + 0x1d7d1c        # TileHighlight::hideAll, first instruction
ISOMAP_STATIC = BASE + 0xc49c9c   # IsoMap::m_Instance
ENTITY_VPTR = BASE + 0xc1af78     # vtable:Entity + 8
GOT_WORDS = ((BASE + 0xc2f0d8, BASE + 0xc49c9c), (BASE + 0xc2f204, BASE + 0xca70ec), (BASE + 0xc2f1b8, BASE + 0xc1af70))
PATTERNS = 0x144                  # IsoMap -> PatternSystem* (IsoMap::update 0x1a490a)
ENTITY_BYTES = 0x140
MAX_AREAS = 512
MAX_ENTRIES = 4096                # all pattern area sets together; both caps keep one read of them under about 9 ms
MAX_VECTOR = 8192
MAX_PENDING = 4096
PENDING_UPDATES = 4               # the game deletes a flagged entity at the next update; 4 leaves room
SAMPLE_UPDATES = 30
SEARCH_FRAMES = 600
SEARCH_DEPTH = 24                 # frames above the frame wrapper searched for 'runtime' (G and H stack up to 8 wrappers)
MAX_NOTES = 20

# (library address, length, SHA-256 of the bytes in nemo.apk lib/armeabi/libsdr.so); no relocation falls inside any
# of them, so guest memory must hold the same bytes. Made by diagnosis/2026-12-08_questarrow-build/q_ranges.py.
CODE_RANGES = (
    (0x1d81a0, 0x6a, "b2c7b69d16d813db7f000165a6309e12695f60cc16918d6881a56398288c0a5b"),  # TileHighlight::update
    (0x1d7ca0, 0x7c, "ef9c0343aa484afd08841cede0aaf39497d62d669b9dda287a79e289ba8da58f"),  # TileHighlight::purgeTileCache
    (0x1d7d1c, 0x0a, "107fa4429484e0c18de4cae3141591613f2b1bb44f4004eb31f744109459d648"),  # TileHighlight::hideAll
    (0x1d7f2c, 0x1c8, "fc94a05c7422dc125c4357827bd2b100c9d8a00a6a9c44f627924021e01869f2"),  # ::addVisualiseEntity
    (0x27de68, 0x6c, "96cc6f5e6eb0872b87c6f31d73764cd4a693b0d9dd5401dd3ed0b0d630fd8c37"),  # EM::updateAllEntities
    (0x27ded8, 0x18, "309542ceb2f3a0884252788aef8c1205547d9f287368551ed76ed94c9bb745b8"),  # EntityManager::update
    (0x27ddd8, 0x8c, "8e966d73a7f01ae9cf0e53c2edda25a963c1e6d3409c1d069c71db51c76b031a"),  # EM::deleteEntity(iterator)
    (0x24f0f0, 0x28, "ad55b4ab7ab0b6283e98c324ca973e1e0f5e7214b8ff935b713b712d835fedeb"),  # Entity::isToDelete
    (0x24fb8c, 0x170, "90280c77198a4596134ddbd2ddfb53a5ddd914c5cb7ef63b5611bf6032f37ee9"),  # Entity::{dtor}
    (0x24fd24, 0x12, "366e2753cc59b30b9d06882c48bda540280d12321100d899b27127cffa66997d"),  # Entity deleting {dtor}
    (0x65f410, 0x0c, "37316e557fb50a9a90dcacb56052eca14cc460b54e4b223d8cbb1f73ef10b7ba"),  # EEPM::entityStateChange..
    (0x65f3c0, 0x50, "d1d5860f804c92f033d829f5b5445a4be0c142913e116dbe2f52880aa594f852"),  # EEPM::deletePresetForEntity
    (0x65f498, 0x2c, "25eeb60a5a58dd9b321cfbf7ab37ba848ec5f1f90a11f9e4aeec42ec639fc1c3"),  # EEPM::isPresetRunning..
    (0x65f4c4, 0x42, "2c256fa0f3c9929ae54a061e5d6a7a0ac89ab9466fbffffbe7e2af7ff272e1ea"),  # EEPM::update
    (0x65f428, 0x50, "25c9a8800e74f831fb3d841305bd4c0cb3f49dc856876a188acf53a0fa1e4da9"),  # EEPM::getInstance
    (0x2869ec, 0x20, "3ad80485a848b4a75d7108361842dc05f0496fee462d142542097df6efbbe8f6"),  # EntityStateListener ctor
    (0x1a6874, 0x34, "3d0e9a0e8e5b326f4060aa5c463ae573876d08a75750722c85acaaa4599bb62a"),  # IsoMap::getInstance
    (0x27d370, 0x30, "21c6e9674fe30910ac193c1d5f03b3b39fb75b81488fccc6ee4d887b5453ef90"),  # EntityManager::getInstance
    (0x1a43d8, 0x08, "3956f7b0d7f036dcaf329151d778d171de56285dafdf7ef8c7f78f1cdfd862f1"),  # IsoMap::getSelectedEntity
    (0x1a43f4, 0x1c, "1c4d8938ca559b43c14bf32a9409bb3635cab7c91f3641cbb374b3cdb01d06eb"),  # IsoMap::selectEntity head
    (0x1a4924, 0x0a, "fa7dd610ab1299eb1b855b0f5fe5132f47f2b68e1cd427074b6435adff47e817"),  # IsoMap::update TH call
    (0x27c3b0, 0x1c0, "a67459f5bcb711087ff4923ead8191dbd49bc82a1ee9fbdbe6f28a1bc993dd81"),  # EM::insertEntityOnTile
    (0x659d28, 0x34, "00fc420a0aca96fe9503a17ec1b50eb531fdc1b1c585023c5536ee73dc80d7bf"),  # EntityTransformEffect dtor
    (0x659cf8, 0x2e, "906c92f05f4ead729818b3d110651b233481ca9fa77570b9e27db205f4d570ed"),  # ::release
    (0x1a490a, 0x0a, "38deeecba03c73ec72f22a766f0c788116afdecfa04921108ac3affa83b4ff49"),  # IsoMap::update PS call
    (0x1cddac, 0x38, "6c942ec9e836e2ce537343fe8c1a3a51ce7a344f3dfd2beaa08fdab4a30cacc8"),  # PatternSystem::{ctor}
    (0x1cd698, 0x78, "374c88eb452a14b3e2f7d25c5e7d4a0d6bb0bb5b1ce74b0623cffa6ab21e9bd0"),  # area map insert_unique
    (0x1cf1a8, 0x6e, "c587d36389279ee0f9c9d34fdaebe178280c43c4f2ad19fecdb99265947e7f5e"),  # ::getPatternAreasWithEntity
    (0x1cef68, 0x42, "f705c8bc0be3ff038888bda25e5b8d3e5367011f4264aca65d677dc69fc60fbf"),  # ::removeAllPatternAreas
    (0x1cf8ac, 0x5c, "f975c75f505121c80fadbae8cd6d434b6601cdbbc352bc711b7c711e7f75622e"),  # PatternArea::init
    (0x1cf77c, 0x130, "e53df66022e17429d931240153aa1bb51329e43daa918c55238b967bbc629293"),  # ::makeListOfEntities
    (0x1cf714, 0x68, "180f179479cb2e029608774fea844302c13368886331a6baf68b7c6e588dcd4e"),  # entity set insert_unique
    (0x1cf6b0, 0x62, "65739d65396df2eb61c6d30a870cb64e296328e62b19830aedcedee71e641bc9"),  # entity set _M_insert_
    (0x1cdd68, 0x2e, "21221437d11b5d4ab2fde41cb2664cf23dc29859fdc14c8a79f98df3902418e1"),  # ::hasEntityInList
    (0x1ce8d8, 0xc8, "163129dc3817e5ed9d799ad88d85a65097e268cb37dd41ae967228ed6893683a"),  # ::getColoredEntity
)

# Shapes of the fast engine's Python that calls a code hook and carries its memory write into the engine, read from
# the INSTALLED bundle by diagnosis/2026-12-08_questarrow-build/q_shapes_any.py (the reference compiled by 3.12 gives
# the same). Checked only when NEMO_CPU_BACKEND is dynarmic.
EXPECTED = {
    "experimental_jit:record_hooks.<locals>.add":
        ("experimental_jit.py", 19, 6, 5, 0x58a2b306d3dc1339, 11, 0xae187a15ea9b671f, 0x734cd28da29abdb5),
    "experimental_jit:WarmJit.dispatch_inner":
        ("experimental_jit.py", 210, 5, 47, 0xf66bb545c4a1d8d1, 23, 0x00ef2bc0dd563cb9, 0xc505cc635f3f9570),
    "experimental_jit:WarmJit.write":
        ("experimental_jit.py", 254, 3, 5, 0x55bf5bd4c2e851a6, 3, 0x23dff64aaa551f05, 0xcbf29ce484222325),
}
_LABELS = ("file", "first line", "number of arguments", "number of names", "names", "number of locals", "locals",
           "constants")
_WORD = struct.Struct("<I")
_PAIR = struct.Struct("<2I")
_TREE = struct.Struct("<5I")      # _Rb_tree header (colour, root, leftmost, rightmost, count); set node (colour,
_MAP_NODE = struct.Struct("<6I")  # parent, left, right, entity); map node (the same with key, then PatternArea*)


class _Doubt(Exception):
    """Memory does not look as the game's code leaves it."""


class _State:
    def __init__(self):
        self.notes = None
        self.noted = 0
        self.applied = False
        self.state = "off"            # off / switched off / waiting / on / refused / gave up / failed / uninstalled
        self.why = None
        self.watching = False         # the frame wrapper has work to do (find the runtime, or take the hooks off)
        self.frames = 0
        self.frame_module = self.frame_original = self.frame_hook = None
        self.machine = None
        self.handles = []
        self.registers = None
        self.heap = (0, 0)
        self.em = None
        self.pending = {}             # flagged entity -> EntityManager updates seen when it was flagged
        self.purged = self.flagged = self.deleted = self.skipped = self.held = self.forgotten = self.errors = 0
        self.pattern_areas = 0
        self.held_now = None          # what the pattern areas hold, read once per TileHighlight::update pass
        self.hide_all_calls = self.hide_all_entities = self.updates = 0
        self.map_size = {"first": None, "latest": None, "max": None, "samples": 0}


S = _State()


def _note(text):
    try:
        if S.notes is not None and S.noted < MAX_NOTES and len(S.notes) < 400:
            S.notes.append("tiles: " + str(text))
            S.noted += 1
    except Exception:
        pass


def _describe(error):
    try:
        return "%s: %s" % (type(error).__name__, str(error)[:200])
    except Exception:
        return "an error that could not be described"


def _digest(names):
    """FNV-1a, 64 bit, over the sorted names joined by line breaks (same as nemo_local_zoom.py)."""
    value = 0xcbf29ce484222325
    for byte in "\n".join(sorted(names)).encode("utf-8"):
        value = ((value ^ byte) * 0x100000001b3) & 0xffffffffffffffff
    return value


def _constants(values):
    return _digest(repr(v) for v in values if type(v) in (str, float) or (type(v) is int and not 0 <= v <= 255))


def _shape(code):
    return (os.path.basename(code.co_filename.replace("\\", "/")), code.co_firstlineno, code.co_argcount,
            len(code.co_names), _digest(code.co_names), len(code.co_varnames), _digest(code.co_varnames),
            _constants(code.co_consts))


def shape_problem(key, thing):
    """None when 'thing' has the installed shape recorded for 'key', else why not."""
    expected = EXPECTED.get(key)
    if expected is None:
        return "no expected shape is recorded for %s" % key
    code = getattr(thing, "__code__", thing)
    if not hasattr(code, "co_names"):
        return "%s was not found or is not a plain Python function" % key
    found = _shape(code)
    if found == tuple(expected):
        return None
    return "%s is not the version this file was written for (differs in: %s)" % (
        key, ", ".join(label for label, here, wanted in zip(_LABELS, found, expected) if here != wanted))


def _word(machine, address):
    return _WORD.unpack(bytes(machine.mem_read(address, 4)))[0]


def _inside(address, size):
    low, high = S.heap
    return not address & 3 and low <= address <= high - size


def _tree(machine, header, what, limit, shape):
    """The last word (set: entity +0x10; map: PatternArea* +0x14) of every node of the _Rb_tree under 'header', with
    every node inside the heap, its parent link right, and exactly the header's count of nodes, at most 'limit'."""
    root, count = _TREE.unpack(bytes(machine.mem_read(header, 0x14)))[1::3]
    if count > limit:
        raise _Doubt("%s holds %d entries" % (what, count))
    read, unpack, size = machine.mem_read, shape.unpack, shape.size
    low, high = S.heap[0], S.heap[1] - size
    found, todo = [], ([(root, header)] if root else [])
    while todo:
        node, parent = todo.pop()
        if len(found) == count:
            raise _Doubt("%s holds more than its %d entries" % (what, count))
        if node & 3 or not low <= node <= high:
            raise _Doubt("%s has a node at %#x" % (what, node))
        fields = unpack(bytes(read(node, size)))
        if fields[1] != parent:
            raise _Doubt("%s has a node with another parent" % what)
        found.append(fields[-1])
        if fields[2]:
            todo.append((fields[2], node))
        if fields[3]:
            todo.append((fields[3], node))
    if len(found) < count:
        raise _Doubt("%s holds %d of its %d entries" % (what, len(found), count))
    return found


def _area_entities(machine, isomap):
    """Every entity a PatternArea's set holds (PatternArea::makeListOfEntities puts there every type-0 entity on the
    area's tiles, highlights included). The game never takes a deleted entity out and PatternArea::getColoredEntity
    calls through every entry; every reader reaches an area through this map, and a purged entity is off the grid, so
    no area can take it before the game deletes it."""
    system = _word(machine, isomap + PATTERNS)
    if not _inside(system, 0x18):
        raise _Doubt("the pattern system pointer is %#x" % system)
    areas = _tree(machine, system + 4, "the pattern area map", MAX_AREAS, _MAP_NODE)
    S.pattern_areas = max(S.pattern_areas, len(areas))
    held, room = set(), MAX_ENTRIES
    for area in areas:
        if not _inside(area, 0x2c):
            raise _Doubt("a pattern area pointer is %#x" % area)
        entities = _tree(machine, area + 0x18, "a pattern area's entity set", room, _TREE)
        room -= len(entities)
        held.update(entities)
    return held


# ---------------------------------------------------------------- the hooks

def _flag(machine):
    st = S
    st.purged += 1
    node, th = machine.reg_read(st.registers[2]), machine.reg_read(st.registers[3])
    isomap = _word(machine, ISOMAP_STATIC)
    if not isomap or not th or _word(machine, isomap + 0x160) != th:
        raise _Doubt("the purging TileHighlight %#x is not the map's" % th)
    if node == _word(machine, th + 0x20):     # the first of this pass (TileHighlight::update 0x1d81da)
        st.held_now = None
    entity = _word(machine, node + 0x10)
    low, high = st.heap
    if not entity or entity & 3 or not low <= entity <= high - ENTITY_BYTES:
        raise _Doubt("the purged entity pointer is %#x" % entity)
    data = bytes(machine.mem_read(entity, ENTITY_BYTES))
    if _WORD.unpack_from(data, 0)[0] != ENTITY_VPTR:
        raise _Doubt("the purged entity is not a plain Entity")
    proto = _WORD.unpack_from(data, 0xcc)[0]
    if not proto or proto != _word(machine, th + 0x44):
        raise _Doubt("the purged entity does not have the highlight prototype")
    if data[0x13c] or _WORD.unpack_from(data, 0xe4)[0] != 0xffffffff:
        raise _Doubt("the purged entity is already scheduled for deletion")
    begin, end = _PAIR.unpack(bytes(machine.mem_read(th + 0x8, 8)))
    count = (end - begin) >> 2
    if end < begin or (end - begin) & 3 or count > MAX_VECTOR:
        raise _Doubt("the highlight list runs from %#x to %#x" % (begin, end))
    if count and entity in struct.unpack("<%dI" % count, bytes(machine.mem_read(begin, 4 * count))):
        raise _Doubt("the purged entity is still in the highlight list")
    if entity in st.pending:
        raise _Doubt("the purged entity is already waiting for deletion")
    if entity == _word(machine, isomap + 0x154):
        st.skipped += 1
        return
    if st.held_now is None:
        st.held_now = _area_entities(machine, isomap)
    if entity in st.held_now:
        st.held += 1
        return
    if len(st.pending) >= MAX_PENDING:
        raise _Doubt("%d flagged entities are waiting for deletion" % len(st.pending))
    machine.mem_write(entity + 0x13c, b"\x01")
    st.pending[entity] = st.updates
    st.flagged += 1
    if st.flagged == 1:
        _note("flagged the first purged highlight for the game's own deletion")


def _on_purged(machine, address, size, data):
    if S.state != "on":
        return
    try:
        _flag(machine)
    except _Doubt as doubt:
        _fail("a purged highlight does not look as expected: %s" % doubt)
    except Exception as error:
        _fail("internal error in the purge hook: %s" % _describe(error))


def _on_deleting(machine, address, size, data):
    if S.state != "on" or not S.pending:
        return
    try:
        entity = _word(machine, machine.reg_read(S.registers[1]) + 0x14)
        if S.pending.pop(entity, None) is not None:
            S.deleted += 1
    except Exception as error:
        _fail("internal error in the deletion hook: %s" % _describe(error))


def _waiting(machine):
    st = S
    while st.pending:
        entity, since = next(iter(st.pending.items()))
        if st.updates - since <= PENDING_UPDATES:
            return
        data = bytes(machine.mem_read(entity, ENTITY_BYTES))
        if _WORD.unpack_from(data, 0)[0] == ENTITY_VPTR and data[0x13c] == 1:
            raise _Doubt("an entity flagged %d game updates ago was not deleted" % (st.updates - since))
        del st.pending[entity]        # freed by another route (its memory no longer holds the flagged entity)
        st.forgotten += 1


def _on_em_update(machine, address, size, data):
    st = S
    if st.state != "on":
        return
    try:
        st.updates += 1
        em = machine.reg_read(st.registers[0])
        if em != st.em:
            if st.em is not None:
                st.forgotten += len(st.pending)
                st.pending.clear()
            st.em = em
        if st.pending:
            _waiting(machine)
        if st.updates % SAMPLE_UPDATES == 1:
            count = _word(machine, em + 0x1c)
            sizes = st.map_size
            if sizes["first"] is None:
                sizes["first"] = count
            sizes["latest"], sizes["max"] = count, max(count, sizes["max"] or 0)
            sizes["samples"] += 1
    except _Doubt as doubt:
        _fail(str(doubt))
    except Exception as error:
        _fail("internal error in the update hook: %s" % _describe(error))


def _on_hide_all(machine, address, size, data):
    if S.state != "on":
        return
    try:
        begin, end = _PAIR.unpack(bytes(machine.mem_read(machine.reg_read(S.registers[0]) + 0x8, 8)))
        S.hide_all_calls += 1
        S.hide_all_entities += min(max(end - begin, 0) >> 2, MAX_VECTOR)
    except Exception as error:
        _fail("internal error in the hideAll hook: %s" % _describe(error))


def _fail(why):
    """Off for the rest of the session; the hooks come off at the next frame boundary (not inside a hook)."""
    try:
        S.errors += 1
        S.state, S.why = "failed", why
        S.watching = True
        _note("switched itself off; the game's own code runs from now on: " + why)
    except Exception:
        pass


# ---------------------------------------------------------------- install

def _fast_engine():
    return os.environ.get("NEMO_CPU_BACKEND", "unicorn") == "dynarmic"


def _check_code(machine):
    """None when the game's code and GOT words in guest memory are the ones this file was written for."""
    import hashlib
    for start, length, digest in CODE_RANGES:
        try:
            if hashlib.sha256(bytes(machine.mem_read(BASE + start, length))).hexdigest() != digest:
                return "the game's code at %#x is not the code this file was written for" % start
        except Exception as error:
            return "the game's code at %#x could not be read (%s)" % (start, _describe(error))
    for address, wanted in GOT_WORDS:
        if _word(machine, address) != wanted:
            return "the game's GOT word at %#x does not point where this file expects" % (address - BASE)
    return None


def _check_engine(machine):
    """None when no fast engine is chosen, or when its hook and write code is the version this file was written for."""
    if not _fast_engine():
        return None
    warm = getattr(sys.modules.get("experimental_jit"), "WarmJit", None)
    if warm is None:
        return "the fast engine is chosen but experimental_jit.WarmJit is not loaded"
    dispatch = warm.__dict__.get("dispatch_inner")
    if getattr(dispatch, "__nemo_switch__", None) == "NEMO_FIX_JIT":    # the same loop; only its hook table is kept
        dispatch = getattr(dispatch, "__wrapped__", None)
    return (shape_problem("experimental_jit:record_hooks.<locals>.add", getattr(type(machine), "hook_add", None))
            or shape_problem("experimental_jit:WarmJit.dispatch_inner", dispatch)
            or shape_problem("experimental_jit:WarmJit.write", warm.__dict__.get("write")))


def _install(runtime):
    """Add the hooks. Returns None when on, else why it stays off. Called between frames only."""
    machine = runtime.machine
    for name in ("hook_add", "hook_del", "mem_read", "mem_write", "reg_read"):
        if not callable(getattr(machine, name, None)):
            return "the game's machine has no %s" % name
    heap = getattr(runtime, "heap", None)
    base, size = getattr(heap, "base", None), getattr(heap, "size", None)
    if type(base) is not int or type(size) is not int or size <= 0:
        return "the game's heap does not look as expected"
    problem = _check_code(machine) or _check_engine(machine)
    if problem:
        return problem
    unicorn = sys.modules.get("unicorn")
    if unicorn is None:
        import unicorn
    from unicorn import arm_const
    S.registers = (arm_const.UC_ARM_REG_R0, arm_const.UC_ARM_REG_R1, arm_const.UC_ARM_REG_R4,
                   arm_const.UC_ARM_REG_R5)
    S.heap, S.machine = (base, base + size), machine
    for callback, address in ((_on_purged, PURGED), (_on_deleting, DELETING), (_on_em_update, EM_UPDATE),
                              (_on_hide_all, HIDE_ALL)):
        S.handles.append(machine.hook_add(unicorn.UC_HOOK_CODE, callback, begin=address, end=address))
    records = getattr(machine, "_jit_hook_records", None)
    if _fast_engine() and (not isinstance(records, dict) or any(h not in records for h in S.handles)):
        _unhook()
        return "the fast engine would not see the hooks (its hook recorder is not in place)"
    flush = getattr(machine, "ctl_flush_tb", None)
    if callable(flush):
        flush()   # code translated before the hooks existed is translated again with them
    return None


def _unhook():
    machine, handles = S.machine, S.handles
    S.handles = []
    for handle in handles:
        try:
            machine.hook_del(handle)
        except Exception as error:
            _note("a hook could not be taken off: %s" % _describe(error))


def _stop(state, why):
    S.state, S.why, S.watching = state, why, False
    _note("stays off; the game's own code runs unchanged: " + why)


def _find_runtime():
    frame = sys._getframe(2)
    try:
        for _ in range(SEARCH_DEPTH):
            if frame is None:
                return None
            candidate = frame.f_locals.get("runtime")
            if candidate is not None and hasattr(candidate, "machine"):
                return candidate
            frame = frame.f_back
        return None
    finally:
        frame = None


def _frame_step():
    st = S
    if st.state != "waiting":
        st.watching = False
        _unhook()
        return
    st.frames += 1
    runtime = _find_runtime()
    if runtime is None:
        if st.frames >= SEARCH_FRAMES:
            _stop("gave up", "the game's runtime was not found in %d frames" % st.frames)
        return
    try:
        problem = _install(runtime)
    except Exception as error:
        _unhook()
        problem = "installing failed: %s" % _describe(error)
    if problem:
        _stop("refused", problem)
        return
    st.state, st.watching = "on", False
    _note("on (%s): purged tile highlights are deleted by the game" % VERSION)


def _make_frame_hook(original):
    def wait_for_frame(*args, **kwargs):
        result = original(*args, **kwargs)
        if S.watching:
            try:
                _frame_step()
            except Exception as error:
                _fail("the end-of-frame step failed: %s" % _describe(error))
        return result
    wait_for_frame.__wrapped__ = original
    wait_for_frame._nemo_tiles = True
    return wait_for_frame


# ---------------------------------------------------------------- apply / uninstall / summary

def apply(notes=None):
    """Arm the clean-up if NEMO_FIX_TILES is exactly '1'. True when waiting or on. Never raises."""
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
        import frame_pacing
        current = frame_pacing.wait_for_frame
        if getattr(current, "_nemo_tiles", False):
            _stop("refused", "frame_pacing.wait_for_frame is already wrapped by another copy of this file")
            return False
        hook = _make_frame_hook(current)
        S.frame_module, S.frame_original, S.frame_hook = frame_pacing, current, hook
        S.state, S.watching = "waiting", True
        frame_pacing.wait_for_frame = hook
        return True
    except Exception as error:
        S.state, S.why, S.watching = "failed", "could not be started: %s" % _describe(error), False
        _note(S.why)
        return False


def uninstall():
    """Take the hooks and the frame wrapper off. Never raises."""
    try:
        if S.state in ("waiting", "on", "failed", "refused", "gave up"):
            S.state, S.why = "uninstalled", "uninstall() was called"
        S.watching = False
        _unhook()
        module, hook = S.frame_module, S.frame_hook
        if module is not None and hook is not None and module.__dict__.get("wait_for_frame") is hook:
            module.wait_for_frame = S.frame_original
    except Exception as error:
        _note("uninstall: %s" % _describe(error))


def summary():
    """The 'tiles' entry of the session report: plain JSON values only. Never raises."""
    try:
        st = S
        return {"version": VERSION, "switch": SWITCH, "state": st.state, "why": st.why, "frames": st.frames,
                "hooks_on": bool(st.handles), "purged": st.purged, "flagged": st.flagged, "deleted": st.deleted,
                "pending": len(st.pending), "skipped": st.skipped, "held": st.held,
                "pattern_areas": st.pattern_areas, "forgotten": st.forgotten,
                "hide_all_calls": st.hide_all_calls, "hide_all_entities": st.hide_all_entities,
                "updates": st.updates, "errors": st.errors, "map_size": dict(st.map_size)}
    except Exception as error:
        return {"version": VERSION, "switch": SWITCH, "state": "unknown", "why": "summary failed: %s" % _describe(error)}
