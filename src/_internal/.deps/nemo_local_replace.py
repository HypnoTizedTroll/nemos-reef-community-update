"""Place again - part of KL's local package for Nemo's Reef Revival (2026-12-10).

OPT-IN: it runs only when the environment has NEMO_FIX_REPLACE exactly '1'. Otherwise apply() returns False and
changes nothing.

What the player gets (KL, 2026-12-10: "Yes build it, make sure it matches the ui and vibe and feel of the original
game"): after the green tick, once the server has CONFIRMED the purchase, the same item comes back in the game's own
placement mode, exactly as when its shop card is tapped (the game's own ShopScreen::build: the preview at the best
free tile near the screen centre, the game's own tick, cross and mirror bar). Place another, or stop with the red
cross. No new picture, text or button. (Escape after the tick drops the repeat too: see ESCAPE below.)

Which items (decided from the game's own data, at the moment of the repeat; rule() below):
  repeat only a coral, living plant, ornamental plant, ordinary decoration or mystery seed (ServerPrototype::getType
  ET_CORAL / ET_LIVING_PLANT / ET_ORN_PLANT / ET_NORMAL_DECORATION / ET_SEED; a seed only of getSpecificType
  EST_SEED_COIN, the plain Mystery Seed: never the Enigmatic Seed, which grows rare plants for 10000, KL 2026-12-11)
  that was bought from its shop card (not GET IT EARLY), priced in sand dollars only (getPrice: sand dollars > 0;
  pearls, algae and tools 0), with no count limit (maxInstancesCount present and >= 999), no time window
  (getVisibleToTime 0), not newUsersOnly, unlocked by no quest (QuestManager::getQuestUnlockingPrototype), not one of
  the server's holiday items (SEASONAL, the same list as the server's quests.SEASONAL_ITEMS: the server sells them
  without any time window or mark in the data, so the list is the only way to know them), and only when the game's
  own ShopManager::canBuildPrototype says yes (money after the server's reply, level, limits, quest lock).
  So never: houses (Tank Gang, Bloat's ...), the Patch, pearl items, GET IT EARLY, time-limited or holiday items,
  quest items, anything with a count limit, rare plants and the seed that grows them, fish, scenery.

When: code hooks, no change to the game's code.
  STARTED  IsoMap::startBuildMode, after MapBuilder::init (0x1a7132; only ShopScreen::build calls it): r7 = the item,
           r8 = early, the preview entity at [[r5+0x13c]+8]. Any start of placement ends a repeat still waiting.
  PLACED   MapBuilder::buildPrototype, at 'bl EntityManager::registerEntity' (0x1b6cf4): r1 = the preview being placed.
  CONFIRMED (0x2feb48, after EntityManager::confirmEntityInserting in EntityToGaMapper::processResponse; reached only
           on result code 200 of entityConstruct, placeItemForCleaning or entitySeed): r0 = the confirmed entity.
  SEED_CONFIRMED (0x2fed10, same function, seedEntitySeed with code 200, before the seed becomes its plant):
           r8 = the seed entity, r9 = its item.
  REFUSED  (0x2fef74 and 0x2fefa0, the failure blocks: the game deletes the entity it had not confirmed with
           EntityManager::deleteEntity): r8 = that entity.
  TOUCH    sdrx::ndk::Events::addTouches entry (0x177274; every press, move and release the desktop delivers): any
           player input after the tick drops the repeat.
  ESCAPE   never reaches addTouches (nemo_local_esc holds it back and serves it between frames): a press it counted
           after the tick drops the repeat as well.
  At the second frame boundary after the confirmation (the reply's status, the quest count and any dialog it brings
  all ran in that frame), with the guest idle (as desktop_input.touch requires): the map in view mode with nothing
  selected (IsoMap::getSelectedEntity 0), no dialog, no desktop message box, the game screen showing (shop closed)
  and no screen change waiting (sdrx::BaseApplication's next screen 0), no friend visit, no tutorial; then rule() and
  canBuildPrototype; then ShopScreen::build(shop screen, item), the call the shop card makes (ShopScreen::hide is a
  no-op on the game screen), with the time budget the game gives its own frame. No reply within 3 s, a refusal, any
  input after the tick, or anything else: the game's own end of placement stays. If a game call fails, the runtime
  is put back to "between frames" (main thread idle) so the next frame and the next tap run, and the fix goes off.
Money: every repeat is a new, ordinary purchase (one server action per tick, charged by the server, refused when
short). Quests count each placement as before (the game's own completeTask after each confirmation).

Cost: the frame wrapper tests one attribute when nothing waits; while placing it reads one word per frame.

How it gets on: as nemo_local_questarrow.py (frame_pacing.wait_for_frame wrapper; at a frame boundary it finds the
runtime, checks the game's code (CODE_RANGES), the fast engine's hook code (EXPECTED) and the game's key strings,
then adds the hooks). Any difference or error: it stays off or switches itself off and says why; hooks come off at
the next frame boundary. Counters for the session report: summary() (report key "replace"). Undo: start the game
without NEMO_FIX_REPLACE=1 (nothing is saved). uninstall() takes the hooks and the frame wrapper off.
Runs on Python 3.12 to 3.14; standard library only.
"""
import os
import struct
import sys
import time

VERSION = "KL local package 2026-12-11 / place again 3"
SWITCH = "NEMO_FIX_REPLACE"
BASE = 0x01000000                  # load address of libsdr.so in the guest (reference smoke_original.py:25)
STARTED = BASE + 0x1a7132          # IsoMap::startBuildMode: 'movs r2,#2' after 'bl MapBuilder::init'
PLACED = BASE + 0x1b6cf4           # MapBuilder::buildPrototype: 'bl EntityManager::registerEntity'
CONFIRMED = BASE + 0x2feb48        # processResponse: 'str r0,[sp,#0x18]' after 'bl confirmEntityInserting'
SEED_CONFIRMED = BASE + 0x2fed10   # processResponse, seedEntitySeed success: 'bl EntityManager::getInstance'
REFUSED = (BASE + 0x2fef74, BASE + 0x2fefa0)   # the place actions' and seedEntitySeed's failure blocks
TOUCHED = BASE + 0x177274          # sdrx::ndk::Events::addTouches entry: a press, move or release reaches the game
ISOMAP = BASE + 0xc49c9c           # IsoMap::m_Instance
MODE, BUILDER, PREVIEW = 0xc4, 0x13c, 0x8      # IsoMap mode (0 view, 2 build), its MapBuilder*, MapBuilder's entity
SELECTED = 0x154                   # IsoMap::getSelectedEntity
APP, NEXT_SCREEN = BASE + 0xfc9abc, 0x8        # sdrx::internal::Root::_app; BaseApplication's screen waiting to show
ENTITY_ITEM = 0xd4                 # Entity::getServerPrototype
DIALOGS = BASE + 0xd912e0          # DialogManager::m_Instance (isSomeDialog: +0x24 != +0x28 and [+0x3c] != 0)
SCREENS = BASE + 0xe0e1bc          # ScreenManager::m_Instance; actual screen [+0x1c]; its name String at +0x30
SCREEN_GAME = BASE + 0xe0e1e0      # the static String "SCREEN_GAME" ShopScreen::hide compares with
SHOP_SCREEN = BASE + 0xe11d84      # ShopScreen::m_Instance
CU_GUARD, CU = BASE + 0xe28388, BASE + 0xe2838c   # CU::get's static (guard bit 0); visiting a friend: [CU+0x58]
TUTORIALS = BASE + 0xd52c90        # TutorialManager::m_Instance; running: byte +8 or quest [+0x24]
MAX_COUNT_KEY = BASE + 0xd1fc0c    # the static String "maxInstancesCount" getMaxInstancesCount reads
THUMB = 1
CALLS = {                          # library offset of each game function this file calls (all Thumb)
    "build": 0x5be454,             # ShopScreen::build(const ServerPrototype&)
    "shop_manager": 0x63cc74,      # shop::ShopManager::getInstance()
    "can_build": 0x63d244,         # shop::ShopManager::canBuildPrototype(const ServerPrototype*)
    "quest_manager": 0x3ab968,     # quest::QuestManager::getInstance()
    "unlocking": 0x3a8bb4,         # QuestManager::getQuestUnlockingPrototype(const String&) const
    "type": 0x38dcdc,              # ServerPrototype::getType() const -> String
    "specific_type": 0x38dd00,     # ServerPrototype::getSpecificType() const -> String
    "price": 0x38d540,             # ServerPrototype::getPrice(bool&) const -> Cost
    "has_key": 0x38da60,           # ServerPrototype::hasJsonKey(const String&) const
    "max_count": 0x38d6a8,         # ServerPrototype::getMaxInstancesCount() const
    "visible_to": 0x38d97c,        # ServerPrototype::getVisibleToTime() const -> long long
    "new_users": 0x38d9fc,         # ServerPrototype::getNewUsersOnly() const
    "free_string": 0x175ee4,       # sdr::String::~String()
}
KINDS = ("ET_CORAL", "ET_LIVING_PLANT", "ET_ORN_PLANT", "ET_NORMAL_DECORATION", "ET_SEED")
SEEDS = ("EST_SEED_COIN",)         # the plain Mystery Seed only (not EST_SEED_COIN_EXPENSIVE nor EST_SEED_PEARL)
NO_LIMIT = 999                     # the Revival's maxInstancesCount for "no limit"
SEASONAL = ("deco_halloween_rock_orange", "deco_halloween_skull")   # = the server's quests.SEASONAL_ITEMS keys
WAIT_FRAMES = 2
TIMEOUT = 3.0                      # seconds from the tick to the server's confirmation (local server: one round trip)
CALL_LIMIT = 50_000_000
CALL_TIMEOUT_US = 5_000_000
BUILD_LIMIT = 2_000_000_000        # ShopScreen::build gets what run_client gives a whole frame
BUILD_TIMEOUT_US = 600_000_000
SEARCH_FRAMES = 600
SEARCH_DEPTH = 24
MAX_NOTES = 20
MAX_KINDS = 12

# (library address, length, SHA-256 of the bytes in nemo.apk lib/armeabi/libsdr.so); no relocation falls inside any
# of them. Made by diagnosis/2026-12-10_replace-build/q/q_ranges.py.
CODE_RANGES = (
    (0x1a70d0, 0x12c, "dedb65ac0ea6c9f6001163c6e511301dcdff9d53e1897c9892a3127b39eb2992"),  # IsoMap::startBuildMode
    (0x1a6978, 0xfc, "113483f74f3eb27910884592abd52e95a8025cb1e9385e7270e6557bfde3c20d"),   # IsoMap::applyInMode
    (0x1a68a8, 0xd0, "746e3502a17fb71883b1246a2d28ef46b54bb7f037b37fe55bc0a01a89db5826"),   # IsoMap::startViewMode
    (0x1a6874, 0x34, "3d0e9a0e8e5b326f4060aa5c463ae573876d08a75750722c85acaaa4599bb62a"),   # IsoMap::getInstance
    (0x1b6cc4, 0x68, "48bdc434eedd3a19b1fcabe669ad2e194673eab6aade7071b23bc9b15bc72208"),   # MapBuilder::buildPrototype
    (0x1b8274, 0xd0, "738d94310998e0b48cf33bf28e7d6920d18a10b9d64de9fef108566d3c11c746"),   # MapBuilder::init
    (0x2fe7f0, 0x1308, "20286379b931786c4b59e5a6a503f721d3851f4bd06b6221094c0645f020fb3e"),  # processResponse
    (0x27ca2c, 0x100, "00d218d34edbf21fe07dabe46f11dcd5bd08d62161eb1562aea2e5e8c693255e"),  # confirmEntityInserting
    (0x24eb50, 0x06, "3249023172c5f496b7ad63902973e681480a491381ca3d4ccc784e7ab6fe6dc7"),   # Entity::getServerPrototype
    (0x48f944, 0x14, "bf3e108144d46711a201853c18634e9b115ce2c648c47ac608c851c115e4e16f"),   # DialogManager::isSomeDialog
    (0x494ea0, 0x30, "0d855f0c9d456f6c3c30f75c654df77ab36505204c15ff183202ec4dcf7d0b74"),   # DialogManager::getInstance
    (0x5b5068, 0x30, "c0abc7a831064e804d71db6b953cba4761caa84825df88af16c3b5b26a4a44c1"),   # ScreenManager::getInstance
    (0x5b50ec, 0x04, "4364c4e11050cbae18db57d41eb4a01bcbfb92ca9c17bbe77fa0a68c3b4f3a3e"),   # ScreenManager::getActualScreen
    (0x5f85e4, 0x70, "408de893a5b235b17235ef066ec098fd7a9477bccd85d9a61cbcea6ce86075ec"),   # CU::get
    (0x5f7c4c, 0x08, "fb9ed1ef9e83e4ea1018783447a27d5cb32155b614284d16e6ae0ef527bd6b8f"),   # CU::isFriendToVisit
    (0x3fffd4, 0x30, "c33c021da42663290edec77d2469d7f34692378117f5104ab869d1a86d89cb76"),   # TutorialManager::getInstance
    (0x3feee4, 0x24, "b245d6a0b42104a81a8a7842d95c36d2891fe76e62faed16595d56e8b0a72768"),   # TutorialManager::endTutorial
    (0x404148, 0x24, "b7f7abedf6c1398141fe2b7aa2e6eaab1393d12841b4348390ab8988c371033c"),   # TutorialManager::update
    (0x5be438, 0x26, "65c8c5389146bec721a7495435fa8eea79652b1c5673d585adbdb7b8b895bebc"),   # ShopScreen::build (both)
    (0x5bd5d4, 0x58, "1c93113abb1808c2135da47dadfdeef967463ea417776aa1406eeefb028ee029"),   # ShopScreen::hide
    (0x5be9c4, 0x3dc, "0c014f09b5c268eef31ebbd27c3ef660f74a70802a9d9d7983f1e030fe97abc0"),  # actionPerformForShopItem
    (0x63cc74, 0x20, "6dde4b23ee159e48ff54f67724bfbed7a4fb4795a9d675bbfcd5819dea9ae90c"),   # ShopManager::getInstance
    (0x63d244, 0x5c, "723c490f0a376f9113cebaa5480ae5bbc6668c20ced5197d7724e9aad016f12d"),   # canBuildPrototype
    (0x63cee4, 0x2bc, "4726fa6c25cff593678f427a8f20eaa4619d3bd083719ae0d8efd7d057cbfc6f"),  # canBuildPrototype(cond)
    (0x3ab968, 0x30, "047f5ecff669d71a01a9fcfa5fb6091b3c2221de41c3d740647b36691d93cffb"),   # QuestManager::getInstance
    (0x3a8bb4, 0xea, "78f8f54ea4c49f1db693a2b7fc7124921bbc971253e7652c9ea6c2453d6638fb"),   # getQuestUnlockingPrototype
    (0x38d0a8, 0x02, "c7dfbb7d02759eacb64dbc916c1bb6f21eabaff1c1032ea5c9176abf7fd28df8"),   # ServerPrototype::getId
    (0x38d0c4, 0x58, "26690683a7b6680882bca3299094d3850d5a75d8b2676cc631e52de2361ab1df"),   # getActiveShopData
    (0x38dcdc, 0x24, "e0094693c7244e692d0e91d5080cf1ad4273a5b35bd022bfb0f65406d57e42f8"),   # getType
    (0x38d540, 0xa0, "d25a52d6f5147257bd43b5f8febac6975ce77c0c3d7fa74c8a1f8a3583f48fe0"),   # getPrice
    (0x38ce08, 0xc0, "92ef52ac696de4af6138d3a3472ecd9482b4966a9c1e79ec0e23b7d567934b5e"),   # Cost from JSON
    (0x38da60, 0x3a, "0ce582387e87344d181c2d6d1936f4d384e79c2554cd56e86c734ccb7487e26b"),   # hasJsonKey
    (0x38d6a8, 0x44, "a3a2965f1bec5b2ab37799311a4b3c89b0657f81262d27d6b44ff736018cfdaf"),   # getMaxInstancesCount
    (0x38d97c, 0x80, "36f74b033e6f58d4bcfc3b1efddce89174900f67b19da0a499920b2f25e0af2a"),   # getVisibleToTime
    (0x38d9fc, 0x64, "187e0ef7925395d063b39524eea531adf472c3ff616e2ee4e560ee955186a00e"),   # getNewUsersOnly
    (0x175ee4, 0x20, "422f11d69c1b857f272a2fd0a99ab10ee7a26f084db37f0219d2ac720ddcef41"),   # sdr::String::~String
    (0x38dd00, 0x24, "7666cd6be446af4f8a938a5779c6093cc69bb3b282154f428299c14d36df0aaf"),   # getSpecificType
    (0x1a43d8, 0x08, "3956f7b0d7f036dcaf329151d778d171de56285dafdf7ef8c7f78f1cdfd862f1"),   # IsoMap::getSelectedEntity
    (0x1a43e0, 0x14, "54a0e66bd6b1591a5b8153ec62262aab463f88971c20e15d0cdd9b1a50f69736"),   # IsoMap::unselectEntity
    (0x97edfc, 0x50, "90046ebe624876e390ec2dfb44e6d782719828320e1bedce1e721979323f9157"),   # BaseApplication::update
    (0x97eebc, 0x44, "d1af42deaaaf4037fb66fbd986cd28b5355ca627363c6b32fd0d70748facddab"),   # BaseApplication::setScreen
    (0x97eeac, 0x10, "69086e34dff93c21b0fe81f603ae4aafa449b8cbbf180789d9d5ed2303b53690"),   # currentScreen
    (0x177274, 0x5a, "1742f657cc4cdc54f2bb9a7498e112481a3111615a14958fb5f1fcf255a27f5b"),   # Events::addTouches
)

# The fast engine's Python that runs a code hook (same shapes as nemo_local_questarrow.py; checked only when
# NEMO_CPU_BACKEND is dynarmic).
EXPECTED = {
    "experimental_jit:record_hooks.<locals>.add":
        ("experimental_jit.py", 19, 6, 5, 0x58a2b306d3dc1339, 11, 0xae187a15ea9b671f, 0x734cd28da29abdb5),
    "experimental_jit:WarmJit.dispatch_inner":
        ("experimental_jit.py", 210, 5, 47, 0xf66bb545c4a1d8d1, 23, 0x00ef2bc0dd563cb9, 0xc505cc635f3f9570),
}
_LABELS = ("file", "first line", "number of arguments", "number of names", "names", "number of locals", "locals",
           "constants")
_WORD = struct.Struct("<I")


def rule(item, kind, cost, max_count, visible_to, new_users_only, quest_unlocked, early, specific=None):
    """(True, why) when this item may come back after a confirmed placement, else (False, why).
    cost = (algae, sand dollars, pearls, low tool, high tool) of the shop entry, or None when it has no price;
    specific = getSpecificType (read for seeds only)."""
    if early:
        return False, "a GET IT EARLY buy"
    if kind not in KINDS:
        return False, "kind %s is never repeated" % kind
    if kind == "ET_SEED" and specific not in SEEDS:
        return False, "seed kind %s is never repeated (only the plain Mystery Seed)" % specific
    if item in SEASONAL:
        return False, "a holiday item"
    if max_count is None or max_count < NO_LIMIT:
        return False, "has a count limit (%s)" % max_count
    if visible_to:
        return False, "sold for a limited time"
    if new_users_only:
        return False, "for new players only"
    if quest_unlocked:
        return False, "unlocked by a quest"
    if cost is None:
        return False, "has no shop price"
    algae, coins, pearls, low, high = cost
    if pearls:
        return False, "priced in pearls"
    if low or high:
        return False, "needs tools"
    if algae:
        return False, "costs algae"
    if coins <= 0:
        return False, "not priced in sand dollars"
    return True, "%s for %d sand dollars" % (kind, coins)


class _Doubt(Exception):
    """Game memory does not look as this file reads it."""


class _State:
    def __init__(self):
        self.notes = None
        self.noted = 0
        self.applied = False
        self.state = "off"         # off / switched off / waiting / on / refused / gave up / failed / uninstalled
        self.why = None
        self.watching = False      # the frame wrapper must find the runtime or take the hooks off
        self.frames = 0
        self.frame_module = self.frame_original = self.frame_hook = None
        self.runtime = self.machine = None
        self.handles = []
        self.regs = None
        self.watch = None          # (item, preview entity) of the placement on show, started from a shop card
        self.pending = None        # [item, entity, tick time, frames since confirmation or None, Escape count]
        self.started = self.placed = self.confirmed = self.refused = self.reopened = self.errors = 0
        self.ended = {}
        self.slowest_ms = 0.0


S = _State()


def _note(text):
    try:
        if S.notes is not None and S.noted < MAX_NOTES and len(S.notes) < 400:
            S.notes.append("place again: " + str(text))
            S.noted += 1
    except Exception:
        pass


def _describe(error):
    try:
        return "%s: %s" % (type(error).__name__, str(error)[:200])
    except Exception:
        return "an error that could not be described"


def _count(table, key):
    if key in table or len(table) < MAX_KINDS:
        table[key] = table.get(key, 0) + 1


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


# ---------------------------------------------------------------- reading game memory

def _word(machine, address):
    return _WORD.unpack(bytes(machine.mem_read(address, 4)))[0]


def _text(machine, string):
    """The text of an sdr::String {vtable, UTF-16 text*, length, capacity} at 'string'."""
    pointer, length = _word(machine, string + 4), _word(machine, string + 8)
    if length > 200 or (length and not pointer):
        raise _Doubt("a game string at %#x has length %d" % (string, length))
    return bytes(machine.mem_read(pointer, length * 2)).decode("utf-16-le") if length else ""


# ---------------------------------------------------------------- the hooks (inside the game's frame)

def _on_started(machine, address, size, data):
    """A placement starts (a shop card, GET IT EARLY, or this file's own repeat). Never raises."""
    st = S
    if st.state != "on":
        return
    try:
        r5, r7, r8 = st.regs["r5"], st.regs["r7"], st.regs["r8"]
        isomap, item, early = machine.reg_read(r5), machine.reg_read(r7), machine.reg_read(r8)
        st.started += 1
        if st.pending is not None:
            _count(st.ended, "another placement began first")
            st.pending = None
        builder = _word(machine, isomap + BUILDER)
        entity = _word(machine, builder + PREVIEW) if builder else 0
        st.watch = (item, entity) if (not early and item and entity) else None
    except Exception as error:
        _fail("the start-of-placement hook failed: %s" % _describe(error))


def _on_placed(machine, address, size, data):
    """The green tick registers the preview. Never raises."""
    st = S
    if st.state != "on" or st.watch is None:
        return
    try:
        item, entity = st.watch
        if machine.reg_read(st.regs["r1"]) == entity and _word(machine, entity + ENTITY_ITEM) == item:
            st.placed += 1
            st.pending = [item, entity, time.monotonic(), None, _escape_presses()]
            st.watch = None
    except Exception as error:
        _fail("the tick hook failed: %s" % _describe(error))


def _confirm(item_matches):
    st = S
    st.confirmed += 1
    if item_matches:
        st.pending[3] = 0
    else:
        _count(st.ended, "the confirmed entity is not the item placed")
        st.pending = None


def _on_confirmed(machine, address, size, data):
    """The server said yes to entityConstruct / placeItemForCleaning / entitySeed. Never raises."""
    st = S
    if st.state != "on" or st.pending is None or st.pending[3] is not None:
        return
    try:
        entity = machine.reg_read(st.regs["r0"])
        if entity and entity == st.pending[1]:
            _confirm(_word(machine, entity + ENTITY_ITEM) == st.pending[0])
    except Exception as error:
        _fail("the confirmation hook failed: %s" % _describe(error))


def _on_seed_confirmed(machine, address, size, data):
    """The server said yes to seedEntitySeed (a mystery seed). Never raises."""
    st = S
    if st.state != "on" or st.pending is None or st.pending[3] is not None:
        return
    try:
        if machine.reg_read(st.regs["r8"]) == st.pending[1]:
            _confirm(machine.reg_read(st.regs["r9"]) == st.pending[0])
    except Exception as error:
        _fail("the seed confirmation hook failed: %s" % _describe(error))


def _on_touched(machine, address, size, data):
    """A press, move or release reaches the game. After the tick it drops the repeat. Never raises."""
    st = S
    if st.state == "on" and st.pending is not None:
        _count(st.ended, "the player did something after the tick")
        st.pending = None


def _on_refused(machine, address, size, data):
    """The server said no; the game removes the item and shows its own message. Never raises."""
    st = S
    if st.state != "on" or st.pending is None:
        return
    try:
        if machine.reg_read(st.regs["r8"]) == st.pending[1]:
            st.refused += 1
            _count(st.ended, "the server refused the placement")
            st.pending = None
    except Exception as error:
        _fail("the refusal hook failed: %s" % _describe(error))


def _fail(why):
    """Off for the rest of the session; the hooks come off at the next frame boundary (not inside one)."""
    try:
        S.errors += 1
        S.state, S.why = "failed", why
        S.watch = S.pending = None
        S.watching = True
        _note("switched itself off; the game's own placing runs from now on: " + why)
    except Exception:
        pass


# ---------------------------------------------------------------- the repeat (between frames)

def _idle(runtime):
    import smoke_original
    from unicorn import arm_const
    return (runtime.current_thread == 0 and runtime.threads[0]["state"] == "main"
            and runtime.machine.reg_read(arm_const.UC_ARM_REG_PC) == smoke_original.RETURN)


def _call(runtime, name, *args):
    limit, timeout = (BUILD_LIMIT, BUILD_TIMEOUT_US) if name == "build" else (CALL_LIMIT, CALL_TIMEOUT_US)
    try:
        return runtime.call_address(BASE + CALLS[name] + THUMB, *args, instruction_limit=limit, timeout_us=timeout)
    except BaseException:
        _settle(runtime)
        raise


def _settle(runtime):
    """After a game call that did not return: the main thread back to 'between frames', as the run loop and
    desktop_input expect (the next frame's call starts afresh). Never raises."""
    try:
        import smoke_original
        from unicorn import arm_const
        runtime.machine.reg_write(arm_const.UC_ARM_REG_PC, smoke_original.RETURN)
        if getattr(runtime, "current_thread", 0) == 0:
            runtime.threads[0]["state"] = "main"
    except Exception as error:
        _note("the game could not be put back between frames: %s" % _describe(error))


def _facts(runtime, item):
    """rule()'s arguments for 'item', read with the game's own functions."""
    machine = runtime.machine
    from unicorn import arm_const
    work = runtime.allocate_bytes(bytes(40))
    try:
        _call(runtime, "type", work, item)
        try:
            kind = _text(machine, work)
        finally:
            _call(runtime, "free_string", work)
        specific = None
        if kind == "ET_SEED":       # every seed has it; other kinds are not asked
            _call(runtime, "specific_type", work, item)
            try:
                specific = _text(machine, work)
            finally:
                _call(runtime, "free_string", work)
        _call(runtime, "price", work + 16, item, work + 36)
        cost = struct.unpack("<5i", bytes(machine.mem_read(work + 16, 20)))
        has_cost = bytes(machine.mem_read(work + 36, 1))[0]
    finally:
        runtime.heap.free(work)
    has_max = _call(runtime, "has_key", item, MAX_COUNT_KEY) & 0xff
    max_count = struct.unpack("<i", struct.pack("<I", _call(runtime, "max_count", item)))[0] if has_max else None
    low = _call(runtime, "visible_to", item)
    visible_to = low | (machine.reg_read(arm_const.UC_ARM_REG_R1) << 32)
    new_users = bool(_call(runtime, "new_users", item) & 0xff)
    quests = _call(runtime, "quest_manager")
    unlocked = bool(_call(runtime, "unlocking", quests, item))
    return dict(item=_text(machine, item), kind=kind, cost=cost if has_cost else None, max_count=max_count,
                visible_to=visible_to, new_users_only=new_users, quest_unlocked=unlocked, early=False,
                specific=specific)


def _scene(machine, runtime=None):
    """None when the reef is on show and nothing else is going on, else why not."""
    isomap = _word(machine, ISOMAP)
    if not isomap:
        return "no map"
    if _word(machine, isomap + MODE) != 0:
        return "the map is not in view mode"
    if _word(machine, isomap + SELECTED):
        return "an item on the reef is selected"
    if getattr(runtime, "message_box", None) is not None:
        return "a message box is open"
    dialogs = _word(machine, DIALOGS)
    if dialogs and _word(machine, dialogs + 0x24) != _word(machine, dialogs + 0x28) and _word(machine, dialogs + 0x3c):
        return "a dialog is open"
    screens = _word(machine, SCREENS)
    screen = _word(machine, screens + 0x1c) if screens else 0
    if not screen or _text(machine, screen + 0x30) != _text(machine, SCREEN_GAME):
        return "the game screen is not showing (shop or another screen open)"
    app = _word(machine, APP)
    if not app or _word(machine, app + NEXT_SCREEN):
        return "a screen change is waiting"
    if not _word(machine, CU_GUARD) & 1 or _word(machine, CU + 0x58):
        return "visiting a friend"
    tutorials = _word(machine, TUTORIALS)
    if tutorials and (bytes(machine.mem_read(tutorials + 8, 1))[0] or _word(machine, tutorials + 0x24)):
        return "a tutorial is running"
    return None


def _reopen(runtime, item):
    """Open placement with 'item' again, or say why not."""
    machine = runtime.machine
    why = _scene(machine, runtime)
    if why:
        return why
    allowed, why = rule(**_facts(runtime, item))
    if not allowed:
        return "not repeated: " + why
    if not _call(runtime, "can_build", _call(runtime, "shop_manager"), item) & 0xff:
        return "the game's own check says no (money, level or limit)"
    shop = _word(machine, SHOP_SCREEN)
    if not shop:
        raise _Doubt("there is no shop screen")
    _call(runtime, "build", shop, item)
    return None


def _escape_presses():
    esc = sys.modules.get("nemo_local_esc")
    try:
        return esc.S.presses if esc is not None else 0
    except Exception:
        return 0


def _repeat_step():
    st = S
    machine = st.machine
    if st.watch is not None:
        isomap = _word(machine, ISOMAP)
        if not isomap or _word(machine, isomap + MODE) != 2:
            st.watch = None             # cancelled with the red cross, or placement ended another way
    p = st.pending
    if p is None:
        return
    if _escape_presses() != p[4]:
        _count(st.ended, "the player pressed Escape after the tick")
        st.pending = None
        return
    if p[3] is None:
        if time.monotonic() - p[2] > TIMEOUT:
            _count(st.ended, "no reply from the server within %d s" % TIMEOUT)
            st.pending = None
        return
    p[3] += 1
    if p[3] < WAIT_FRAMES:
        return
    if not _idle(st.runtime):
        if time.monotonic() - p[2] > TIMEOUT:
            _count(st.ended, "the game was never idle at a frame boundary")
            st.pending = None
        return
    st.pending = None
    began = time.perf_counter()
    why = _reopen(st.runtime, p[0])
    st.slowest_ms = max(st.slowest_ms, (time.perf_counter() - began) * 1000.0)
    if why:
        _count(st.ended, why)
    else:
        st.reopened += 1
        if st.reopened == 1:
            _note("opened placement again with the same item (first time this session)")


# ---------------------------------------------------------------- install

def _fast_engine():
    return os.environ.get("NEMO_CPU_BACKEND", "unicorn") == "dynarmic"


def _check_code(machine):
    import hashlib
    for start, length, digest in CODE_RANGES:
        try:
            if hashlib.sha256(bytes(machine.mem_read(BASE + start, length))).hexdigest() != digest:
                return "the game's code at %#x is not the code this file was written for" % start
        except Exception as error:
            return "the game's code at %#x could not be read (%s)" % (start, _describe(error))
    return None


def _check_engine(machine):
    if not _fast_engine():
        return None
    warm = getattr(sys.modules.get("experimental_jit"), "WarmJit", None)
    if warm is None:
        return "the fast engine is chosen but experimental_jit.WarmJit is not loaded"
    dispatch = warm.__dict__.get("dispatch_inner")
    if getattr(dispatch, "__nemo_switch__", None) == "NEMO_FIX_JIT":
        dispatch = getattr(dispatch, "__wrapped__", None)
    return (shape_problem("experimental_jit:record_hooks.<locals>.add", getattr(type(machine), "hook_add", None))
            or shape_problem("experimental_jit:WarmJit.dispatch_inner", dispatch))


def _check_keys(machine):
    """None when the game's own key strings sit where this file reads them."""
    try:
        for address, text in ((SCREEN_GAME, "SCREEN_GAME"), (MAX_COUNT_KEY, "maxInstancesCount")):
            if _text(machine, address) != text:
                return "the game's string at %#x is not %r" % (address, text)
    except Exception as error:
        return "the game's key strings could not be read (%s)" % _describe(error)
    return None


def _install(runtime):
    machine = runtime.machine
    for name in ("hook_add", "hook_del", "mem_read", "reg_read", "reg_write"):
        if not callable(getattr(machine, name, None)):
            return "the game's machine has no %s" % name
    for name in ("call_address", "allocate_bytes"):
        if not callable(getattr(runtime, name, None)):
            return "the game's runtime has no %s" % name
    problem = _check_code(machine) or _check_engine(machine) or _check_keys(machine)
    if problem:
        return problem
    unicorn = sys.modules.get("unicorn")
    if unicorn is None:
        import unicorn
    from unicorn import arm_const
    S.regs = {n: getattr(arm_const, "UC_ARM_REG_" + n.upper()) for n in ("r0", "r1", "r5", "r7", "r8", "r9")}
    S.runtime, S.machine = runtime, machine
    sites = [(STARTED, _on_started), (PLACED, _on_placed), (CONFIRMED, _on_confirmed),
             (SEED_CONFIRMED, _on_seed_confirmed), (TOUCHED, _on_touched)] + [(a, _on_refused) for a in REFUSED]
    for address, callback in sites:
        handle = machine.hook_add(unicorn.UC_HOOK_CODE, callback, begin=address, end=address)
        S.handles.append(handle)
        if _fast_engine() and handle not in getattr(machine, "_jit_hook_records", {}):
            _unhook()
            return "the fast engine would not see the hooks (its hook recorder is not in place)"
    flush = getattr(machine, "ctl_flush_tb", None)
    if callable(flush):
        flush()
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
    _note("stays off; the game's own placing runs unchanged: " + why)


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
    _note("on (%s): a confirmed placement of a repeatable shop item opens placement with it again" % VERSION)


def _make_frame_hook(original):
    def wait_for_frame(*args, **kwargs):
        result = original(*args, **kwargs)
        st = S
        if st.watching:
            try:
                _frame_step()
            except Exception as error:
                _fail("the end-of-frame step failed: %s" % _describe(error))
        elif st.watch is not None or st.pending is not None:
            try:
                _repeat_step()
            except Exception as error:
                _fail("the repeat failed: %s" % _describe(error))
        return result
    wait_for_frame.__wrapped__ = original
    wait_for_frame._nemo_replace = True
    return wait_for_frame


# ---------------------------------------------------------------- apply / uninstall / summary

def apply(notes=None):
    """Arm the repeat if NEMO_FIX_REPLACE is exactly '1'. True when waiting or on. Never raises."""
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
        if getattr(current, "_nemo_replace", False):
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
        S.watch = S.pending = None
        _unhook()
        module, hook = S.frame_module, S.frame_hook
        if module is not None and hook is not None and module.__dict__.get("wait_for_frame") is hook:
            module.wait_for_frame = S.frame_original
    except Exception as error:
        _note("uninstall: %s" % _describe(error))


def summary():
    """The 'replace' entry of the session report: plain JSON values only. Never raises."""
    try:
        return {"version": VERSION, "switch": SWITCH, "state": S.state, "why": S.why, "frames_waited": S.frames,
                "hooks_on": len(S.handles), "started": S.started, "placed": S.placed, "confirmed": S.confirmed,
                "refused": S.refused, "reopened": S.reopened, "ended": dict(S.ended),
                "slowest_reopen_ms": round(S.slowest_ms, 2), "errors": S.errors}
    except Exception as error:
        return {"version": VERSION, "error": _describe(error)}
