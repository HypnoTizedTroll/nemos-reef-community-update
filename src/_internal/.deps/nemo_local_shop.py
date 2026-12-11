"""Shop and fish-album shortcut - part of KL's local package for Nemo's Reef Revival (2026-12-07).

OPT-IN: it runs only when the environment has NEMO_FIX_SHOP exactly '1'. Otherwise apply() leaves one note and
returns False: no hook, no wrapper, no file, and nothing is imported beyond os and sys.

Why: opening the shop (Nursery) or the fish album makes the game call one routine of its own library,
EntityManager::getEntitiesByPrototypeId (libsdr.so 0x27e380), once per card or fish, and each call builds a fresh
copy of the prototype name of EVERY entity on the reef (one malloc, one memcpy, one free each, every one a slow
emulated system call). In KL's run of 2026-12-06 22:48 one opening grew from 3 s to 38 s.

What it does while on (the developer's own "acceleration" way, as in reference desktop/json_lookup_acceleration.py):
  1. It wraps frame_pacing.wait_for_frame (calls what was there with the same arguments, hands back its result or
     exception). At a frame boundary it finds the game's runtime (a local called 'runtime' in the frame loop), checks
     that the game's code bytes it relies on are exactly the ones read from the APK (CODE_RANGES, SHA-256), and puts
     two code hooks on the routine: its first instruction (ENTRY) and its single exit block (EXIT).
  2. At ENTRY it reads the game's memory (the heap through its live buffer, one view per call; anything outside the
     heap through the machine) and works out the same list of entities the routine would return: the entity map
     (std::map<int, Entity*> at manager+8) in key order, an entity matches when its ServerPrototype's id (the
     prototype object IS that sdr::String: data +4, length +8, UTF-16) equals the asked id, kept when the byte at
     entity+0xf1 (in the inventory) is 0 or the flag argument is set.
  3. SELF-CHECKING START: for the first calls (at least SELF_CHECK_CALLS, with at least SELF_CHECK_NONEMPTY
     non-empty results) it changes nothing: the original runs, and at EXIT the original's result (entities,
     length, capacity, and the heap block's recorded size) is compared with the copy's. Only when every comparison
     was equal does it take over. A result of SELF_CHECK_BIG or more entries (the first size where the vector's
     doubling shows) is answered only after one such result was compared equal; until then those calls keep
     running the original and are compared. AUDITS after takeover: one call in min(AUDIT_MAX_EVERY,
     max(AUDIT_EVERY, entities in the map)) calls is compared the same way again (an audit costs about one slow
     original walk of the map), so at least one in AUDIT_MAX_EVERY calls across frames; from AUDIT_LIMIT_FROM
     entities at most one per frame (a due audit waits for the next frame).
  RECORD ONLY: on the first call after the map passes SNAPSHOT_AT entities, and on a frame's first call when the
  map size changed, the walk also counts the entities without a ServerPrototype by IsoPrototype; the SNAPSHOT_TOP
  biggest groups are described in summary()["no_prototype"] (graphics file name, a sample's vtable, map key,
  +0xe4 and +0x13c). Nothing is written to the game's memory for it.
  4. TAKING OVER: one malloc through the game's own heap (runtime.heap.malloc, looked up at call time) of
     4 * next_power_of_two(n) bytes - exactly the block the original's vector ends with - the n entity pointers
     written into it, {begin, end, capacity} written to the caller's result, then runtime.return_value(result),
     which returns to the caller as the original does (r0 = the result pointer). An empty result is {0, 0, 0} with
     no allocation, as in the original. Nothing else in the game's memory is written.
  5. Calls the copy does not cover are handed to the original untouched (counted by reason): an id starting "Iso"
     while an entity has no ServerPrototype, out-of-limit lengths, null pointers the original would fault on, a
     result that overlaps its inputs, a full heap.
  ANY DIFFERENCE, ERROR OR DOUBT switches it off for the rest of the session: the original keeps running for every
  later call, one note is left, and a difference is written to
      %LOCALAPPDATA%/NemosReef/reports/shop_diff_<date-time>.json
  (addresses, lengths and counts only; no text of the game). The hooks are taken off at the next frame boundary.

SHOP SHORTCUT 3 (only when NEMO_FIX_SHOP_INDEX is also exactly '1'; otherwise everything above is unchanged):
  the first call of a frame walks the entity map once and keeps an index (entities with a prototype grouped by the
  prototype id's length, in map order; the first entity without prototype; the first call-independent hand-over).
  Later calls of the same frame on the same manager, with the same map header (root, leftmost, rightmost, count),
  answer from it: the asked id's text is compared with the prototypes of its length (once per id and index).
  Before an index is used again, every byte the walk
  read (each node's links, key and entity, each entity's prototype, graphics and inventory, each prototype's string
  header and text) is compared with a copy taken at the walk, from the heap's own buffer: anything changed, e.g. an
  entity erased and another inserted with the header unchanged, walks the map again. This does not depend on the
  allocator (NEMO_FIX_NATIVE_ALLOC included). An index reading memory outside the heap buffer is not reused, and
  without the buffer every call walks as shortcut 2 does. Calls run through the same self-checking start,
  proofs and audits as above (so the index's answers are what is compared), and audits rotate: the gap is the
  interval plus a step that cycles through AUDIT_ROTATE values, so they do not land on the same call of every
  refresh (the mean rate is unchanged). summary()["index"] has its counters.

Counters for the session report: summary(). Undo: start the game without NEMO_FIX_SHOP=1.
Runs on Python 3.12 to 3.14; standard library only (os, sys, struct, time, and when on: hashlib, json).
"""
import os
import sys

VERSION = "KL local package 2026-12-10 / shop shortcut 2 (audits spaced by map size, entity snapshots) + shop shortcut 3 (one index per frame)"
INDEX_SWITCH = "NEMO_FIX_SHOP_INDEX"

BASE = 0x01000000                 # load address of libsdr.so in the guest (reference smoke_original.py:25)
ENTRY = BASE + 0x27e380           # EntityManager::getEntitiesByPrototypeId(const sdr::String&, bool), first instruction
EXIT = BASE + 0x27e454            # its exit block 'add sp, #0x10': r7 = result pointer, SP = SP at entry - 48
EXIT_SP_DROP = 48                 # push {r4-r7,lr} 20 + push {r5-r7} 12 + sub sp, #0x10 16
VTABLE_GOT = BASE + 0xc2f200      # GOT word holding &vtable:EntityManager (EntityManager ctor 0x27d290-0x27d2a0)
CODE_LOW, CODE_HIGH = BASE, BASE + 0xc00000

# (library address, length, SHA-256 of the bytes in nemo.apk lib/armeabi/libsdr.so); no relocation falls inside any
# of them, so guest memory must hold the same bytes. Made by diagnosis/2026-12-07_shop/q_fingerprint.py.
CODE_RANGES = (
    (0x27e380, 0xf8, "7df3cbd143c7922652bd4bc5c83e396f09fe63f0a52df6f1b0341d9f1ca32638"),  # getEntitiesByPrototypeId
    (0x24eb68, 0xa0, "66c51fc2cc76cd42c1e610d746fb3d7267090bfbc4036a6b5523a71f5386151e"),  # Entity::getPrototypeId
    (0x38d0a8, 0x02, "c7dfbb7d02759eacb64dbc916c1bb6f21eabaff1c1032ea5c9176abf7fd28df8"),  # ServerPrototype::getId
    (0x177e7c, 0x4a, "ef5c5f0e28673fee21f4645133390701b012bca0027887b50c1120fb3239ab36"),  # String::assign
    (0xafb254, 0x78, "a0a1978fbb5d1b3cf2bc63190b983b80c8c4fd7fd2faec54686d38d70244ce9d"),  # _Rb_tree_increment
    (0x1a6218, 0xe8, "e6934de4b834dcb468ced5a15939c992d8e9213326e75fe1de06629bb7eda137"),  # vector::_M_insert_aux
    (0xb365ac, 0x28, "de6ea1a7fe1b7307de007086c5228ab752f1b1d1dc2b138b619ed191e9ba1608"),  # operator new
    (0xb34938, 0x0c, "819d81990d0f304a343e0cfe53ab8af662037b224bcd84584a6a4e865aadc480"),  # operator delete
    (0xb34950, 0x04, "e054e654dff4d5ab47158dcfbbf720d3cca283bbc34a6363050918b53bf0043f"),  # operator delete[]
    (0x569880, 0x0c, "34213edeb1e479877942102e10b686265dde92c621c980cd7f4c666feb021401"),  # veneer: new
    (0x569838, 0x0c, "aaebd045cd16f7251494b0037b66e616b0895574edbda46dc1348d98857a1c67"),  # veneer: delete
    (0x5698b0, 0x0c, "600cca54ad3836705c920172112e8e7be8e3d257543d8029c06a4cec909cd5ff"),  # veneer: delete[]
    (0x569ad0, 0x0c, "ab3f1ec52554a89f06679fa04f31b7354809f880427356b38337abb3b3a7b4a5"),  # veneer: increment
    (0xa569f4, 0x7c, "23ff0eb120fc967ad0d909cdc627e2310451d97c0005676d25fe0ca49c313bd3"),  # String::concat
    (0xa56a70, 0x60, "8097981c6e01682fdac16c349f172d432e5c805668b868bdaaefa2e122729694"),  # String(const char*)
    (0xa568c0, 0x48, "820b42c658d89ee1a1cd14182ee7ed7579278b2537359bc4e25861714705e521"),  # String::ensureCapacity
    (0x569a18, 0x0c, "e7efed05fe5dd518fb972a82d2ffacea7530b1d06e0f3dd95cdcb999bbe20b64"),  # veneer: ensureCapacity
    (0x27d288, 0x2c, "5168191ca6ae116b06715fcc4bd5ee681ed28346408af8b1ee0df16e432e6968"),  # EntityManager ctor head
)

SELF_CHECK_CALLS = 40      # equal comparisons needed before taking over
SELF_CHECK_NONEMPTY = 8    # of them, with at least one entity in the result
SELF_CHECK_BIG = 3         # results this big are answered only after one was compared equal (the vector's doubling)
SELF_CHECK_MAX = 4000      # compared calls after which, still without takeover, it stops trying (stays off)
AUDIT_EVERY = 50           # after takeover, at least this many calls between audits
AUDIT_MAX_EVERY = 1000     # and at most this many, whatever the map size (audits never stop)
AUDIT_LIMIT_FROM = 300     # map size from which audits are limited to one per frame (smaller: cheap, spread out)
SNAPSHOT_AT = (500, 1000, 2000)   # map sizes after which the entities without prototype are counted once
SNAPSHOT_TOP = 8           # IsoPrototypes described per snapshot
NAME_UNITS = 24            # UTF-16 units read of a graphics file name (48 bytes)
MAX_ID_UNITS = 4096        # longer ids are handed to the original
MAX_ENTITIES = 250000      # a larger map counts as a doubt
MAX_DEPTH = 128            # deeper tree counts as a doubt (a red-black tree of 250000 nodes is under 40 deep)
MAX_PENDING = 32           # compared calls that entered and have not yet left; more counts as a doubt
SEARCH_TRIES = 600         # frame boundaries at which the runtime is looked for
SEARCH_DEPTH = 8
TOP_CALLERS = 16
TOP_FRAMES = 10
MAX_NOTES = 40
AUDIT_ROTATE = 13          # shortcut 3: the audit gap is the interval -6..+6 (same mean rate), stepping by AUDIT_STEP
AUDIT_STEP = 5

_ISO = b"I\x00s\x00o\x00"


class _Hand(Exception):
    """This call is not covered by the copy: the original runs it. Not an error."""


class _Doubt(Exception):
    """Something does not look as the static reading says: switch off for the session."""


class _State:
    def __init__(self):
        self.reset()

    def reset(self):
        self.applied = False
        self.phase = "off"            # off | wait (no runtime yet) | check | on | stopped
        self.stop_reason = None
        self.notes = None
        self.noted = 0
        self.runtime = None
        self.machine = None
        self.handles = []
        self.frame_wrapper = None
        self.frame_previous = None
        self.frame_module = None
        self.searched = 0
        self.unhook_pending = False
        self.vptrs = None
        self.regs = None
        self.exit_regs = None
        self.pc_register = None
        self.checked = self.checked_nonempty = self.checked_big = self.since_audit = 0
        self.pending = {}
        self.diff_written = None
        self.reports_folder = None    # tests put a folder here
        self.clock = None
        self.c = dict.fromkeys(COUNTERS, 0)
        self.hand_reasons = {}
        self.callers = {}
        self.frames = []              # (calls, frame number, entities scanned, microseconds, largest map)
        self.frame_calls = 0
        self.frame_entities = 0
        self.frame_us = 0
        self.frame_map = 0
        self.frame_audits = 0
        self.audit_every = AUDIT_EVERY   # audit interval in use (follows the map size)
        self.snapshots = []           # snapshots taken when the map passed a SNAPSHOT_AT size
        self.snapshot_latest = None
        self.snap_next = SNAPSHOT_AT[0]   # None after a failed snapshot: no more for this session
        self.snap_count = -1          # map size of the last snapshot
        self.index_on = False         # shortcut 3 (NEMO_FIX_SHOP_INDEX)
        self.index = None
        self.rotation = 0
        self.ix = {"builds": 0, "answered": 0, "entities_walked": 0, "build_us": 0, "answer_us": 0,
                   "builds_this_frame": 0, "builds_this_frame_max": 0, "ids_cached": 0, "moved": 0,
                   "untracked": 0, "walked_without_index": 0}


COUNTERS = (
    "calls",                  # entries of the routine seen while installed
    "compared",               # calls where the original ran and its result was compared with the copy's
    "equal",                  # comparisons that were equal
    "different",              # comparisons that were not (the first one switches it off)
    "taken_over",             # calls answered by the copy (the original did not run)
    "handed_over",            # calls the copy does not cover, run by the original (reasons in hand_reasons)
    "passed_while_off",       # calls seen after a switch-off (the original ran)
    "results_nonempty",       # compared or taken-over calls with at least one entity in the result
    "result_entries_total",   # entities returned by those calls
    "result_entries_max",     # largest result
    "entities_total",         # entities scanned by the copy (summed over calls)
    "entities_max",           # most entities in one call (= map size)
    "entities_last",          # entities in the last call
    "map_size_max",           # largest node count seen in the manager's map (+0x1c)
    "no_prototype_max",       # most entities without a ServerPrototype in one call
    "inventory_max",          # most entities with the inventory byte set in one call
    "prototypes_max",         # most distinct prototype objects in one call
    "flag_calls",             # calls with the 'also in the inventory' flag set
    "allocated_bytes",        # bytes the copy allocated for results (caller frees them)
    "syscalls_avoided_est",   # estimate: malloc+memcpy+free per entity with a prototype id, plus vector growth
    "time_us",                # microseconds spent inside this module's hooks
    "time_takeover_us",       # of which in calls taken over
    "frames",                 # frame boundaries seen while installed
    "frames_with_calls",      # frames in which the routine ran
    "calls_per_frame_max",    # most calls in one frame
    "audits",                 # compared calls after takeover
    "proofs",                 # compared calls after takeover because no result of SELF_CHECK_BIG+ was compared yet
    "snapshots",              # calls that also counted the entities without prototype (summary "no_prototype")
    "errors",                 # internal errors (each switches it off)
)


S = _State()


def _note(text, force=False):
    try:
        notes = S.notes
        if notes is not None and (force or S.noted < MAX_NOTES) and len(notes) < 400:
            notes.append("shop shortcut: " + str(text))
            S.noted += 1
    except Exception:
        pass


def _describe(error):
    return "%s: %s" % (type(error).__name__, str(error)[:200])


def _clock_us():
    clock = S.clock
    if clock is None:
        import time
        S.clock = clock = time.perf_counter
    return clock() * 1e6


# ---------------------------------------------------------------- memory

class _Memory:
    """Reads for one call. The heap through its live buffer (looked up now, never kept), the rest via the machine."""
    __slots__ = ("machine", "base", "size", "view")

    def __init__(self, runtime, machine):
        self.machine, self.view = machine, None
        heap = runtime.heap
        self.base, self.size = heap.base, heap.size
        buffer = getattr(heap, "backing", None)
        if buffer is not None:
            view = memoryview(buffer)
            try:
                view = view.cast("B")
            except Exception:
                view.release()
                raise
            if view.nbytes >= self.size:
                self.view = view
            else:
                view.release()

    def release(self):
        if self.view is not None:
            self.view.release()
            self.view = None

    def unpack(self, form, address):
        offset = address - self.base
        if self.view is not None and 0 <= offset <= self.size - form.size:
            return form.unpack_from(self.view, offset)
        if not 0 <= address <= 0xffffffff - form.size:
            raise _Doubt("address out of range")
        return form.unpack(bytes(self.machine.mem_read(address, form.size)))

    def read(self, address, length):
        offset = address - self.base
        if self.view is not None and 0 <= offset <= self.size - length:
            return bytes(self.view[offset:offset + length])
        if not 0 <= address <= 0xffffffff - length:
            raise _Doubt("address out of range")
        return bytes(self.machine.mem_read(address, length))


def _forms():
    import operator
    import struct
    return {
        "manager": struct.Struct("<2I4x5I"),     # +0 vptr, +4 vptr, +0xc colour, +0x10 root, +0x14 left, +0x18 right, +0x1c n
        "node": struct.Struct("<IIIiI"),         # at node+4: parent, left, right, key (int), Entity*
        "entity": struct.Struct("<I4xI25xB"),    # at entity+0xcc: IsoPrototype*, +0xd4 ServerPrototype*, +0xf1 inventory
        "string": struct.Struct("<II"),          # at string+4: data, length in UTF-16 units
        "unit": struct.Struct("<H"),
        "words3": struct.Struct("<3I"),
        "word": struct.Struct("<I"),
        "int": struct.Struct("<i"),
        "struct": struct,
        "itemgetter": operator.itemgetter,
    }


_F = {}


def _prepare(memory, this, id_pointer, result_pointer):
    """The per-call checks before any walk. Returns the map header and the asked id. Raises _Hand or _Doubt."""
    F = _F
    unpack = memory.unpack
    if not this or not id_pointer:
        raise _Hand("null this or id")
    vptr0, vptr1, colour, root, leftmost, rightmost, count = unpack(F["manager"], this)
    if (vptr0, vptr1) != S.vptrs:
        raise _Hand("this is not the EntityManager")
    header = this + 0xc
    # The original zeroes its result before reading anything: a result over its inputs would change them.
    if result_pointer < id_pointer + 12 and id_pointer < result_pointer + 12:
        raise _Hand("result overlaps the id")
    if result_pointer < this + 0x20 and this < result_pointer + 12:
        raise _Hand("result overlaps the map")
    id_data, id_length = unpack(F["string"], id_pointer + 4)
    if id_length > MAX_ID_UNITS:
        raise _Hand("id too long")
    if id_length and not id_data:
        raise _Hand("id with length and no text")
    id_bytes = memory.read(id_data, 2 * id_length) if id_length else b""
    id_iso = id_length >= 3 and id_bytes[:6] == _ISO
    if count > MAX_ENTITIES:
        raise _Doubt("map larger than %d" % MAX_ENTITIES)
    if count == 0:
        if root or leftmost != header or rightmost != header:
            raise _Doubt("empty map with links")
    elif not root:
        raise _Doubt("map count without a root")
    return root, leftmost, rightmost, count, header, id_length, id_bytes, id_iso


def _compute(memory, this, id_pointer, flag, result_pointer, tally=None):
    """The routine's answer, read from memory. Returns (entities, stats). Raises _Hand or _Doubt.
    tally (snapshot calls only): {IsoPrototype: [entities without prototype, first entity, its map key]}."""
    F = _F
    unpack = memory.unpack
    root, leftmost, rightmost, count, header, id_length, id_bytes, id_iso = _prepare(memory, this, id_pointer,
                                                                                    result_pointer)
    node_form, entity_form, string_form, unit_form = F["node"], F["entity"], F["string"], F["unit"]
    view, base, size = memory.view, memory.base, memory.size
    node_room, entity_room = size - node_form.size, size - entity_form.size
    node_unpack, entity_unpack = node_form.unpack_from, entity_form.unpack_from
    matches = {}
    found = []
    stack = []
    push, pop = stack.append, stack.pop
    visited = no_prototype = inventory = 0
    previous_key = first = last = None
    node, expected_parent = root, header
    while True:
        while node:
            if len(stack) >= MAX_DEPTH:
                raise _Doubt("tree deeper than %d" % MAX_DEPTH)
            offset = node + 4 - base
            if view is not None and 0 <= offset <= node_room:
                parent, left, right, key, entity = node_unpack(view, offset)
            else:
                parent, left, right, key, entity = unpack(node_form, node + 4)
            if parent != expected_parent:
                raise _Doubt("parent link does not match")
            push((node, right, key, entity))
            expected_parent, node = node, left
        if not stack:
            break
        node, right, key, entity = pop()
        visited += 1
        if visited > count:
            raise _Doubt("more nodes than the map's count")
        if previous_key is not None and key <= previous_key:
            raise _Doubt("keys not rising")
        previous_key = key
        if first is None:
            first = node
        last = node
        if not entity:
            raise _Hand("null entity")
        offset = entity + 0xcc - base
        if view is not None and 0 <= offset <= entity_room:
            graphics, prototype, in_inventory = entity_unpack(view, offset)
        else:
            graphics, prototype, in_inventory = unpack(entity_form, entity + 0xcc)
        if in_inventory:
            inventory += 1
        match = matches.get(prototype)
        if match is None:
            if not prototype:
                # Entity::getPrototypeId then builds "Iso" + graphical id: never equal unless the id starts "Iso".
                if id_iso:
                    raise _Hand("Iso id and an entity without prototype")
                match = False
            else:
                data, length = unpack(string_form, prototype + 4)
                if not data or not unpack(unit_form, data)[0]:
                    copied = 0              # String::assign leaves the copy empty
                elif not length:
                    raise _Hand("prototype id of length 0 with text")   # the original would write to address 0
                elif length > MAX_ID_UNITS:
                    raise _Hand("prototype id too long")
                else:
                    copied = length
                if copied != id_length:
                    match = False
                elif not copied:
                    match = True
                else:
                    match = memory.read(data, 2 * copied) == id_bytes
            matches[prototype] = match
        if not prototype:
            no_prototype += 1
            if not graphics:
                raise _Hand("entity without prototype and graphics")   # the original would fault
            if tally is not None:
                group = tally.get(graphics)
                if group is None:
                    tally[graphics] = [1, entity, key]
                else:
                    group[0] += 1
        if match and (not in_inventory or flag):
            found.append(entity)
        node, expected_parent = right, node
    if visited != count:
        raise _Doubt("fewer nodes than the map's count")
    if count and (first != leftmost or last != rightmost):
        raise _Doubt("first or last node is not the map's leftmost or rightmost")
    return found, (visited, no_prototype, inventory, len(matches))


# ---------------------------------------------------------------- shortcut 3: one index per frame

class _Index:
    __slots__ = ("this", "frame", "header", "by_length", "prototypes", "first_without", "hand", "stats", "answers",
                 "getter", "snapshot")


def _build(memory, this, header_words, header, tally):
    """One walk of the map in key order, as _compute walks it, but for any id. Raises _Doubt as _compute does; a
    call-independent hand-over is kept (with its place in the walk) instead of raised."""
    import time
    started = time.perf_counter()
    F = _F
    unpack = memory.unpack
    root, leftmost, rightmost, count = header_words
    node_form, entity_form, string_form, unit_form = F["node"], F["entity"], F["string"], F["unit"]
    view, base, size = memory.view, memory.base, memory.size
    node_room, entity_room = size - node_form.size, size - entity_form.size
    node_unpack, entity_unpack = node_form.unpack_from, entity_form.unpack_from
    prototypes = {}                 # prototype -> (units compared, data, length); 0 -> None
    by_length = {}                  # units compared -> [(entity, prototype, inventory byte)] in key order
    stack = []
    push, pop = stack.append, stack.pop
    visited = no_prototype = inventory = 0
    first_without = hand = None
    previous_key = first = last = None
    blocks = []
    node, expected_parent = root, header
    while hand is None:
        while node:
            if len(stack) >= MAX_DEPTH:
                raise _Doubt("tree deeper than %d" % MAX_DEPTH)
            offset = node + 4 - base
            if view is not None and 0 <= offset <= node_room:
                parent, left, right, key, entity = node_unpack(view, offset)
            else:
                parent, left, right, key, entity = unpack(node_form, node + 4)
            if parent != expected_parent:
                raise _Doubt("parent link does not match")
            push((node, right, key, entity))
            expected_parent, node = node, left
        if not stack:
            break
        node, right, key, entity = pop()
        blocks.append(node)
        blocks.append(entity)
        visited += 1
        if visited > count:
            raise _Doubt("more nodes than the map's count")
        if previous_key is not None and key <= previous_key:
            raise _Doubt("keys not rising")
        previous_key = key
        if first is None:
            first = node
        last = node
        if not entity:
            hand = (visited, "null entity")
            break
        offset = entity + 0xcc - base
        if view is not None and 0 <= offset <= entity_room:
            graphics, prototype, in_inventory = entity_unpack(view, offset)
        else:
            graphics, prototype, in_inventory = unpack(entity_form, entity + 0xcc)
        if in_inventory:
            inventory += 1
        if prototype not in prototypes:
            if not prototype:
                prototypes[0] = None
            else:
                data, length = unpack(string_form, prototype + 4)
                if not data or not unpack(unit_form, data)[0]:
                    copied = 0
                elif not length:
                    hand = (visited, "prototype id of length 0 with text")
                    break
                elif length > MAX_ID_UNITS:
                    hand = (visited, "prototype id too long")
                    break
                else:
                    copied = length
                prototypes[prototype] = (copied, data, length)
        if not prototype:
            no_prototype += 1
            if first_without is None:
                first_without = visited
            if not graphics:
                hand = (visited, "entity without prototype and graphics")
                break
            if tally is not None:
                group = tally.get(graphics)
                if group is None:
                    tally[graphics] = [1, entity, key]
                else:
                    group[0] += 1
        else:
            group = by_length.get(prototypes[prototype][0])
            if group is None:
                by_length[prototypes[prototype][0]] = [(entity, prototype, in_inventory)]
            else:
                group.append((entity, prototype, in_inventory))
        node, expected_parent = right, node
    if hand is None:
        if visited != count:
            raise _Doubt("fewer nodes than the map's count")
        if count and (first != leftmost or last != rightmost):
            raise _Doubt("first or last node is not the map's leftmost or rightmost")
    index = _Index()
    index.this, index.frame, index.header = this, S.c["frames"], header_words
    index.by_length, index.prototypes = by_length, prototypes
    index.first_without, index.hand = first_without, hand
    index.stats = (visited, no_prototype, inventory, len(prototypes))
    index.answers = {}
    index.getter = _spots(blocks, prototypes, base, size, entity_form.size)
    index.snapshot = b"".join(index.getter(view)) if index.getter is not None else None
    ix = S.ix
    ix["builds"] += 1
    ix["builds_this_frame"] += 1
    if ix["builds_this_frame"] > ix["builds_this_frame_max"]:
        ix["builds_this_frame_max"] = ix["builds_this_frame"]
    ix["entities_walked"] += visited
    ix["build_us"] += int((time.perf_counter() - started) * 1e6)
    S.index = index
    return index


def _spots(blocks, prototypes, base, size, entity_size):
    """One getter of every heap slice the walk read (nodes, entities, prototype strings), or None if one lies outside
    the heap buffer."""
    pieces = []
    for n in range(0, len(blocks), 2):
        pieces.append((blocks[n] + 4, 20))
        if blocks[n + 1]:
            pieces.append((blocks[n + 1] + 0xcc, entity_size))
    for prototype, info in prototypes.items():
        if prototype:
            copied, data, length = info
            pieces.append((prototype + 4, 8))
            if data:
                pieces.append((data, 2 * max(copied, 1)))
    slices = [slice(0, 0)]
    for address, length in pieces:
        offset = address - base
        if not 0 <= offset <= size - length:
            return None
        slices.append(slice(offset, offset + length))
    return _F["itemgetter"](*slices)


def _lookup(memory, index, id_length, id_bytes, id_iso, flag):
    """The answer from the index (its snapshot is still what the walk read). Raises _Hand as _compute would."""
    hand = index.hand
    if id_iso and index.first_without is not None:      # the walk stops at a hand-over: this one came first
        raise _Hand("Iso id and an entity without prototype")
    if hand is not None:
        raise _Hand(hand[1])
    answer = index.answers.get(id_bytes)
    if answer is None:
        group = index.by_length.get(id_length, ())
        prototypes = index.prototypes
        matched = {}
        for _, prototype, _ in group:
            if prototype in matched:
                continue
            copied, data, length = prototypes[prototype]
            matched[prototype] = not copied or memory.read(data, 2 * copied) == id_bytes
        answer = [entry for entry in group if matched[entry[1]]]
        index.answers[id_bytes] = answer
        S.ix["ids_cached"] += 1
    return [entity for entity, _, in_inventory in answer if not in_inventory or flag]


def _answer(memory, this, id_pointer, flag, result_pointer, tally=None):
    """Shortcut 3's answer: as _compute's, from the frame's index. Raises _Hand or _Doubt."""
    import time
    started = time.perf_counter()
    if memory.view is None:                            # no cheap copy of what the walk read
        S.ix["walked_without_index"] += 1
        return _compute(memory, this, id_pointer, flag, result_pointer, tally)
    root, leftmost, rightmost, count, header, id_length, id_bytes, id_iso = _prepare(memory, this, id_pointer,
                                                                                    result_pointer)
    words = (root, leftmost, rightmost, count)
    index = S.index
    if (tally is not None or index is None or index.this != this or index.frame != S.c["frames"]
            or index.header != words):
        index = _build(memory, this, words, header, tally)
    elif index.getter is None:
        S.ix["untracked"] += 1
        index = _build(memory, this, words, header, None)
    elif b"".join(index.getter(memory.view)) != index.snapshot:
        S.ix["moved"] += 1
        index = _build(memory, this, words, header, None)
    found = _lookup(memory, index, id_length, id_bytes, id_iso, flag)
    S.ix["answered"] += 1
    S.ix["answer_us"] += int((time.perf_counter() - started) * 1e6)
    return found, index.stats


def _capacity(count):
    capacity = 1
    while capacity < count:
        capacity <<= 1
    return capacity




# ---------------------------------------------------------------- hooks

def _registers(machine):
    try:
        return machine.reg_read_batch(S.regs)
    except AttributeError:
        return [machine.reg_read(register) for register in S.regs]


def _account(entities, stats):
    c = S.c
    visited, no_prototype, inventory, prototypes = stats
    c["entities_total"] += visited
    c["entities_last"] = visited
    if visited > c["entities_max"]:
        c["entities_max"] = visited
    if no_prototype > c["no_prototype_max"]:
        c["no_prototype_max"] = no_prototype
    if inventory > c["inventory_max"]:
        c["inventory_max"] = inventory
    if prototypes > c["prototypes_max"]:
        c["prototypes_max"] = prototypes
    S.frame_entities += visited
    n = len(entities)
    if n:
        c["results_nonempty"] += 1
        c["result_entries_total"] += n
        if n > c["result_entries_max"]:
            c["result_entries_max"] = n


def _hand(reason):
    S.c["handed_over"] += 1
    S.hand_reasons[reason] = S.hand_reasons.get(reason, 0) + 1


def _snapshot(memory, stats, tally, started):
    """Describe the biggest groups of entities without prototype (report only). Never raises."""
    try:
        visited, no_prototype = stats[0], stats[1]
        why = "latest"
        if visited >= S.snap_next:
            why = "map passed %d" % max(level for level in SNAPSHOT_AT if level <= visited)
            S.snap_next = min([level for level in SNAPSHOT_AT if level > visited] or [1 << 62])
        S.snap_count = visited
        word, signed, name_form = _F["word"], _F["int"], _F["string"]
        rows = []
        for iso, (count, entity, key) in sorted(tally.items(), key=lambda item: -item[1][0])[:SNAPSHOT_TOP]:
            row = {"iso_proto": "%#x" % iso, "count": count, "sample_id": key}
            try:
                row["vtable"] = "%#x" % memory.unpack(word, entity)[0]
                row["delete_at"] = memory.unpack(signed, entity + 0xe4)[0]
                row["delete_now"] = memory.read(entity + 0x13c, 1)[0]
                data, length = memory.unpack(name_form, iso + 0x38)    # file name String at +0x34 (getFileName)
                units = min(length, NAME_UNITS)
                row["name"] = memory.read(data, 2 * units).decode("utf-16-le", "replace") if data and units else ""
            except Exception as error:
                row["error"] = _describe(error)[:120]
            rows.append(row)
        snapshot = {"why": why, "call": S.c["calls"], "frame": S.c["frames"], "map_size": visited,
                    "without_prototype": no_prototype, "keys": len(tally), "top": rows,
                    "call_us": int(_clock_us() - started)}
        if why != "latest":
            S.snapshots.append(snapshot)
        S.snapshot_latest = snapshot
        S.c["snapshots"] += 1
    except Exception as error:
        S.snap_next = None             # a broken snapshot must not come back (nor use up the notes)
        _note("a snapshot of the entities without prototype failed, no more this session: %s" % _describe(error),
              force=True)


def _on_entry(machine, address, size, data):
    """Code hook on the routine's first instruction. Never raises; on any doubt the original runs."""
    try:
        _entry(machine)
    except Exception as error:
        _last_resort("entry", error)


def _on_exit(machine, address, size, data):
    """Code hook on the routine's exit block: compares the original's result with the copy's. Never raises."""
    try:
        _exit(machine)
    except Exception as error:
        _last_resort("exit", error)


def _last_resort(where, error):
    try:
        S.phase = "stopped"
        S.unhook_pending = True
        S.stop_reason = S.stop_reason or "internal error at the routine's %s: %s" % (where, _describe(error))
        _note("switched off for this session: internal error at the routine's %s: %s" % (where, _describe(error)),
              force=True)
    except Exception:
        pass


def _entry(machine):
    started = _clock_us()
    try:
        c = S.c
        c["calls"] += 1
        S.frame_calls += 1
        phase = S.phase
        if phase != "check" and phase != "on":
            c["passed_while_off"] += 1
            return
        r0, r1, r2, r3, sp, lr = _registers(machine)
        caller = (lr & ~1) - BASE
        callers = S.callers
        if not 0 <= caller < CODE_HIGH - BASE or (caller not in callers and len(callers) >= 64):
            caller = -1
        callers[caller] = callers.get(caller, 0) + 1
        flag = r3 != 0
        if flag:
            c["flag_calls"] += 1
        runtime = S.runtime
        memory = _Memory(runtime, machine)
        try:
            tally = None
            if r1:
                count = memory.unpack(_F["word"], r1 + 0x1c)[0]   # the growth counter, read for every call
                if count > c["map_size_max"]:
                    c["map_size_max"] = count
                if count > S.frame_map:
                    S.frame_map = count
                if S.snap_next is not None and (count >= S.snap_next or (S.frame_calls == 1 and count != S.snap_count)):
                    tally = {}
            try:
                entities, stats = (_answer if S.index_on else _compute)(memory, r1, r2, flag, r0, tally)
            except _Hand as reason:
                _hand(str(reason))
                return
            if tally is not None:
                _snapshot(memory, stats, tally, started)
            kind = "check" if phase == "check" else None
            if phase == "on":
                S.since_audit += 1
                # An audit costs about one original walk of the map: spaced by map size; one per frame on big maps
                # (on small ones the interval is shorter than a refresh and carried-over audits would pile on call 0).
                S.audit_every = min(AUDIT_MAX_EVERY, max(AUDIT_EVERY, stats[0]))
                gap = S.audit_every + S.rotation - AUDIT_ROTATE // 2 if S.index_on else S.audit_every
                if (not S.frame_audits or stats[0] < AUDIT_LIMIT_FROM) and S.since_audit >= gap:
                    S.since_audit = 0
                    S.frame_audits = 1
                    kind = "audit"
                    if S.index_on:
                        S.rotation = (S.rotation + AUDIT_STEP) % AUDIT_ROTATE
                elif not S.checked_big and len(entities) >= SELF_CHECK_BIG:
                    kind = "proof"
            if kind is not None:
                if len(S.pending) >= MAX_PENDING:
                    raise _Doubt("%d compared calls entered and never left" % MAX_PENDING)
                header = memory.unpack(_F["words3"], r1 + 0x14)
                S.pending[(sp - EXIT_SP_DROP, r0)] = (entities, stats, kind, r1, header)
                if kind != "check":
                    c["audits" if kind == "audit" else "proofs"] += 1
                return
            _take_over(machine, runtime, r0, entities, stats)
            c["time_takeover_us"] += int(_clock_us() - started)
        finally:
            memory.release()
    except _Doubt as reason:
        _switch_off("doubt at the routine's entry: %s" % reason)
    except Exception as error:
        S.c["errors"] += 1
        _switch_off("error at the routine's entry: %s" % _describe(error))
    finally:
        spent = int(_clock_us() - started)
        S.c["time_us"] += spent
        S.frame_us += spent


def _take_over(machine, runtime, result_pointer, entities, stats):
    pack = _F["struct"].pack
    n = len(entities)
    block = size = 0
    words = (0, 0, 0)
    if n:
        size = 4 * _capacity(n)
        block = runtime.heap.malloc(size)
        if not block:
            _hand("heap full")
            return
        words = (block, block + 4 * n, block + size)
    try:
        if n:
            machine.mem_write(block, pack("<%dI" % n, *entities))
        machine.mem_write(result_pointer, pack("<3I", *words))
        runtime.return_value(result_pointer)
    except Exception as error:
        # Give the block back only when the original is certainly going to run from its first instruction.
        try:
            still_here = (machine.reg_read(S.pc_register) & ~1) == ENTRY
        except Exception:
            still_here = False
        if still_here and block:
            try:
                runtime.heap.free(block)
            except Exception:
                pass
        raise RuntimeError("writing the result failed (%s): %s" % (
            "the original runs this call" if still_here else "state after the error not known", _describe(error)))
    c = S.c
    c["taken_over"] += 1
    c["allocated_bytes"] += size
    c["syscalls_avoided_est"] += 3 * (stats[0] - stats[1]) + 2 * max(0, size.bit_length() - 3)
    _account(entities, stats)


def _exit(machine):
    started = _clock_us()
    try:
        if not S.pending or (S.phase != "check" and S.phase != "on"):
            return
        r7 = machine.reg_read(S.exit_regs[0])
        sp = machine.reg_read(S.exit_regs[1])
        record = S.pending.pop((sp, r7), None)
        if record is None:
            return
        entities, stats, kind, this, header_before = record
        runtime = S.runtime
        memory = _Memory(runtime, machine)
        try:
            if memory.unpack(_F["words3"], this + 0x14) != header_before:
                raise _Doubt("the entity map changed while the original ran")
            begin, end, capacity = memory.unpack(_F["words3"], r7)
            n = len(entities)
            problems = []
            original = None
            if end < begin or (end - begin) & 3 or end - begin > 4 * MAX_ENTITIES:
                problems.append("result end not a whole number of entries after its begin")
            else:
                count = (end - begin) // 4
                original = list(_F["struct"].unpack("<%dI" % count, memory.read(begin, 4 * count))) if count else []
                if original != entities:
                    problems.append("entities differ")
            if not n:
                if (begin, end, capacity) != (0, 0, 0):
                    problems.append("empty result is not three zeros")
            else:
                if capacity - begin != 4 * _capacity(n):
                    problems.append("capacity is not 4 * next power of two")
                live = runtime.heap.live.get(begin)
                if live is None or live[0] != capacity - begin:
                    problems.append("the heap's size for the result block differs")
            c = S.c
            c["compared"] += 1
            if problems:
                c["different"] += 1
                _write_difference(problems, entities, original, (begin, end, capacity), stats, kind)
                _switch_off("the original's result differed from the copy's (%s)" % ", ".join(problems))
                return
            c["equal"] += 1
            _account(entities, stats)
            S.checked_big += 1 if n >= SELF_CHECK_BIG else 0
            if S.phase == "check":
                S.checked += 1
                S.checked_nonempty += 1 if n else 0
                if S.checked >= SELF_CHECK_CALLS and S.checked_nonempty >= SELF_CHECK_NONEMPTY:
                    S.phase = "on"
                    S.since_audit = 0
                    _note("took over after %d equal comparisons (%d non-empty, %d with %d or more entries)"
                          % (S.checked, S.checked_nonempty, S.checked_big, SELF_CHECK_BIG))
                elif c["compared"] >= SELF_CHECK_MAX:
                    _switch_off("still not taken over after %d equal comparisons (%d non-empty, %d with %d or more "
                                "entries); stays off" % (c["compared"], S.checked_nonempty, S.checked_big,
                                                         SELF_CHECK_BIG))
        finally:
            memory.release()
    except _Doubt as reason:
        _switch_off("doubt at the routine's exit: %s" % reason)
    except Exception as error:
        S.c["errors"] += 1
        _switch_off("error at the routine's exit: %s" % _describe(error))
    finally:
        spent = int(_clock_us() - started)
        S.c["time_us"] += spent
        S.frame_us += spent


def _switch_off(reason):
    """For the rest of the session the original runs every call. Hooks come off at the next frame boundary."""
    try:
        if S.phase in ("off", "stopped"):
            return
        S.phase = "stopped"
        S.stop_reason = str(reason)[:300]
        S.pending.clear()
        S.index = None
        S.unhook_pending = True
        _note("switched off for this session, the game's own routine runs from now on: %s" % S.stop_reason,
              force=True)
    except Exception:
        pass


_DURING = {"check": "self-check before takeover", "audit": "audit after takeover",
           "proof": "first result of %d or more entries after takeover" % SELF_CHECK_BIG}


def _write_difference(problems, entities, original, words, stats, kind):
    """One file per session: addresses, lengths and counts only."""
    try:
        if S.diff_written is not None:
            return
        import json
        import time
        folder = S.reports_folder
        if folder is None:
            import desktop_paths
            folder = os.path.join(os.fspath(desktop_paths.desktop_directory()), "reports")
        os.makedirs(folder, exist_ok=True)
        core = sys.modules.get("nemo_local_fixes")
        stamp = getattr(getattr(core, "RUN", None), "stamp", None) or time.strftime("%Y%m%d-%H%M%S")
        path = os.path.join(folder, "shop_diff_%s.json" % stamp)
        first = None
        if original is not None:
            for index in range(max(len(original), len(entities))):
                ours = entities[index] if index < len(entities) else None
                theirs = original[index] if index < len(original) else None
                if ours != theirs:
                    first = {"index": index, "copy": ours, "original": theirs}
                    break
        record = {"version": VERSION, "time": time.strftime("%Y-%m-%d %H:%M:%S"), "problems": problems,
                  "during": _DURING.get(kind, kind),
                  "call": S.c["calls"], "compared_before": S.c["compared"] - 1,
                  "copy_count": len(entities), "original_count": None if original is None else len(original),
                  "original_words": list(words), "first_difference": first,
                  "entities_walked": stats[0], "without_prototype": stats[1], "in_inventory": stats[2],
                  "prototypes": stats[3], "copy_first_entities": entities[:16],
                  "original_first_entities": None if original is None else original[:16]}
        with open(path, "w", encoding="utf-8") as output:
            output.write(json.dumps(record, indent=1) + "\n")
        S.diff_written = path
    except Exception as error:
        _note("the difference file could not be written: %s" % _describe(error))


# ---------------------------------------------------------------- install

def _check_code(machine):
    import hashlib
    for address, length, digest in CODE_RANGES:
        if hashlib.sha256(bytes(machine.mem_read(BASE + address, length))).hexdigest() != digest:
            return "the game's code at %#x is not the code this shortcut was written for" % address
    return None


def _install(runtime):
    """Put the two hooks on. Returns None when on, else the reason it stays off. Called between frames only."""
    global _F
    machine = runtime.machine
    heap = runtime.heap
    for owner, name in ((runtime, "return_value"), (machine, "hook_add"), (machine, "hook_del"),
                        (machine, "mem_read"), (machine, "mem_write"), (machine, "reg_read"),
                        (heap, "malloc"), (heap, "free")):
        if not callable(getattr(owner, name, None)):
            return "the game's runtime has no %s" % name
    if not isinstance(getattr(heap, "live", None), dict) or not isinstance(heap.base, int) or not isinstance(
            heap.size, int):
        return "the game's heap does not look as expected"
    problem = _check_code(machine)
    if problem:
        return problem
    unicorn = sys.modules.get("unicorn")
    if unicorn is None:
        import unicorn
    from unicorn import arm_const
    _F = _forms()
    got = _F["word"].unpack(bytes(machine.mem_read(VTABLE_GOT, 4)))[0]
    S.vptrs = ((got + 8) & 0xffffffff, (got + 0x18) & 0xffffffff)
    S.regs = [arm_const.UC_ARM_REG_R0, arm_const.UC_ARM_REG_R1, arm_const.UC_ARM_REG_R2, arm_const.UC_ARM_REG_R3,
              arm_const.UC_ARM_REG_SP, arm_const.UC_ARM_REG_LR]
    S.exit_regs = (arm_const.UC_ARM_REG_R7, arm_const.UC_ARM_REG_SP)
    S.pc_register = arm_const.UC_ARM_REG_PC
    S.runtime, S.machine = runtime, machine
    handles = []
    try:
        handles.append(machine.hook_add(unicorn.UC_HOOK_CODE, _on_entry, begin=ENTRY, end=ENTRY))
        handles.append(machine.hook_add(unicorn.UC_HOOK_CODE, _on_exit, begin=EXIT, end=EXIT))
    except Exception:
        for handle in handles:
            try:
                machine.hook_del(handle)
            except Exception:
                pass
        raise
    S.handles = handles
    if os.environ.get("NEMO_CPU_BACKEND", "unicorn") == "dynarmic":
        records = getattr(machine, "_jit_hook_records", None)
        if not isinstance(records, dict) or any(handle not in records for handle in handles):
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


def _find_runtime():
    S.searched += 1
    frame = sys._getframe(2)
    for _ in range(SEARCH_DEPTH):
        if frame is None:
            return None
        candidate = frame.f_locals.get("runtime")
        if candidate is not None and hasattr(candidate, "machine") and hasattr(candidate, "heap"):
            return candidate
        frame = frame.f_back
    return None


def _frame_end():
    """At each frame boundary (outside the game's code): install once; keep the per-frame counters."""
    c = S.c
    if S.phase == "wait":
        runtime = _find_runtime()
        if runtime is None:
            if S.searched >= SEARCH_TRIES:
                S.phase = "off"
                _note("the game's runtime was not found; stays off", force=True)
            return
        try:
            problem = _install(runtime)
        except Exception as error:
            problem = "installing failed: %s" % _describe(error)
            try:
                _unhook()
            except Exception:
                pass
        if problem:
            S.phase = "off"
            _note("stays off: %s" % problem, force=True)
        else:
            S.phase = "check"
            _note("hooks on; comparing with the game's own routine before taking over", force=True)
        return
    if S.handles:
        c["frames"] += 1
        calls = S.frame_calls
        if calls:
            c["frames_with_calls"] += 1
            if calls > c["calls_per_frame_max"]:
                c["calls_per_frame_max"] = calls
            frames = S.frames
            frames.append((calls, c["frames"], S.frame_entities, S.frame_us, S.frame_map))
            if len(frames) > TOP_FRAMES:
                frames.sort(reverse=True)
                del frames[TOP_FRAMES:]
    S.frame_calls = S.frame_entities = S.frame_us = S.frame_map = S.frame_audits = 0
    S.ix["builds_this_frame"] = 0
    if S.unhook_pending:
        S.unhook_pending = False
        _unhook()


def _make_frame_hook(original):
    def wait_for_frame(*args, **kwargs):
        try:
            return original(*args, **kwargs)
        finally:
            try:
                _frame_end()
            except Exception as error:
                S.c["errors"] += 1
                _switch_off("error at a frame boundary: %s" % _describe(error))
    wait_for_frame._nemo_shop = True
    return wait_for_frame


# ---------------------------------------------------------------- public

def summary():
    """The shortcut's entry for the session report."""
    try:
        c = dict(S.c)
        calls = max(1, c["taken_over"])
        callers = sorted(S.callers.items(), key=lambda item: -item[1])[:TOP_CALLERS]
        report = {
            "version": VERSION, "applied": S.applied, "phase": S.phase, "stopped_because": S.stop_reason,
            "counters": c,
            "self_check": {"equal": getattr(S, "checked", 0), "nonempty": getattr(S, "checked_nonempty", 0),
                           "with_%d_or_more" % SELF_CHECK_BIG: getattr(S, "checked_big", 0),
                           "needed": SELF_CHECK_CALLS, "audit_every": getattr(S, "audit_every", AUDIT_EVERY),
                           "audit_max_every": AUDIT_MAX_EVERY, "audit_limit_from": AUDIT_LIMIT_FROM},
            "no_prototype": {"at_map_size": list(S.snapshots), "latest": S.snapshot_latest},
            "handed_over_reasons": dict(S.hand_reasons),
            "us_per_takeover": round(c["time_takeover_us"] / calls, 1),
            "entities_per_call_mean": round(c["entities_total"] / max(1, c["taken_over"] + c["equal"]), 1),
            "callers": [{"lr": "%#x" % address if address >= 0 else "other", "calls": count}
                        for address, count in callers],
            "busiest_frames": [{"frame": frame, "calls": calls_, "entities": entities, "ms_in_shortcut":
                                round(us / 1000.0, 1), "map_size": size}
                               for calls_, frame, entities, us, size in sorted(S.frames, reverse=True)],
            "difference_file": S.diff_written,
        }
        if S.index_on:
            ix = dict(S.ix)
            del ix["builds_this_frame"]
            ix.update({"switch": INDEX_SWITCH, "audit_rotation": S.rotation, "audit_rotate": AUDIT_ROTATE,
                       "us_per_answer": round(ix["answer_us"] / max(1, ix["answered"]), 1)})
            report["index"] = ix
        return report
    except Exception as error:
        return {"version": VERSION, "error": _describe(error)}


def uninstall():
    """Take the hooks and the frame wrapper off (call between frames). Never raises."""
    try:
        if S.phase in ("check", "on", "wait"):
            S.phase = "stopped"
            S.stop_reason = S.stop_reason or "uninstall()"
        S.pending.clear()
        S.index = None
        if S.handles:
            _unhook()
        module, wrapper = S.frame_module, S.frame_wrapper
        if module is not None and wrapper is not None and getattr(module, "wait_for_frame", None) is wrapper:
            module.wait_for_frame = S.frame_previous
            S.frame_wrapper = None
    except Exception as error:
        _note("uninstall: %s" % _describe(error))


def apply(notes=None):
    """Switch the shortcut on if NEMO_FIX_SHOP is exactly '1'. Returns True when it is waiting or on. Never raises."""
    try:
        if notes is not None:
            S.notes = notes
        if S.applied:
            return S.phase in ("wait", "check", "on")
        if os.environ.get("NEMO_FIX_SHOP") != "1":
            _note("off (NEMO_FIX_SHOP is not 1)", force=True)
            return False
        import frame_pacing
        current = frame_pacing.wait_for_frame
        if getattr(current, "_nemo_shop", False):
            return False
        S.checked = S.checked_nonempty = S.checked_big = S.since_audit = 0
        S.index_on = os.environ.get(INDEX_SWITCH) == "1"
        wrapper = _make_frame_hook(current)
        S.frame_module, S.frame_previous, S.frame_wrapper = frame_pacing, current, wrapper
        S.phase = "wait"
        frame_pacing.wait_for_frame = wrapper
        S.applied = True
        _note("on, %s; takes over only after %d equal comparisons with the game's own routine"
              % (VERSION, SELF_CHECK_CALLS), force=True)
        if S.index_on:
            _note("shortcut 3 on (%s=1): one index of the entity map per frame" % INDEX_SWITCH, force=True)
        return True
    except Exception as error:
        S.phase = "off"
        _note("could not be switched on: %s" % _describe(error), force=True)
        return False
