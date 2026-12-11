"""Bubbles rising from Bloat's Ring of Fire - part of KL's local package for Nemo's Reef Revival (2026-12-09).

A deliberate change to the original look, asked for by KL for his PC build only (bugs_and_fixes.md #20). The
original house has no bubbles: its prototype file has two pictures and no particle node.

OPT-IN: it runs only when the environment has NEMO_FIX_BUBBLES exactly '1'. Otherwise apply() leaves one note and
returns False: no hook, no wrapper, nothing mapped, and nothing is imported beyond os and sys.

What it changes (and nothing else): the bytes the game reads for ONE file, prototypes/spec_house_bloat.ipro, while
the game loads it (IsoPrototypeLoader::load 0x9dda7c). No file on disk is changed or written and no game data is
shipped: at install the module reads the player's own APK (runtime.files.apk, read-only) and builds the changed copy
in memory, only if every fingerprint below matches:
    spec_house_bloat.ipro   the file that is served changed (SHA-256, size, CRC-32, method)
    spec_house_spring.ipro  Squirt's house: its 'particle_0' node is the template (131 bytes, copied from the APK)
    particles3D.ped         both device folders: the emitter named below exists in it (a missing name would crash
                            the game: ParticleEmitorCatalogue::get returns NULL and 0x9e2368 calls through it)
The copy = the original with one node added at the end of its drawable list (count at 0xb0: 2 -> 3): Squirt's
particle_0 with three values changed - the emitter, the scale and the position. Like Squirt's it is not running at
creation; the house's own code (EntitySpecHouse::updateState 0x70ac08) starts 'particle_0' only when the house is
finished, every 7 s. The default emitter, '3Dbubbles01', is Disney's own and unused by every shipped effect: named
directly, the game sets it up alone (Directional3DParticleEmitorParameters::setup 0x9b5a18 -> addEmitter(e, NULL) ->
_sDefaultParameter, which the library's constructor 0x9b4e7c sets to start 0, end 1000 s): the house starts it again
every 7 s, so that end is never reached (ParticleEffect::update 0x9b42b0): a slow steady stream (4 a second, at most 7
alive, small and big together), not a burst every 7 s.

At one code hook - the instruction after the loader's call to Resolver::openFileBE (0x9dda92), where [sp+4] holds the
new stream and r5 the loader ([r5+4] = &file name) - a plain stream (BigEndianZipInputStream over the game's one APK
Zip, position 0, libzip state fresh) of exactly that file (name, size 546, CRC-32 0x841757fa, method 8) gets its vtable
pointer set to a COPY of the game's own vtable in this module's memory region. The copy differs in one slot, read
(+0xc): it copies from the changed bytes and moves the File's position as Zip::File::read does. The File's size is
set to the changed size. Every other slot is the game's own, so the game destroys the stream as usual (its destructor
writes the real vtable back; zip_fclose frees the untouched libzip state). Every other file is never touched.

More, bigger, higher (KL 2026-12-10, "way more bubbles ... bigger ... travel further upwards"): the size comes from
the node's scale (34 instead of 20; ParticleEffectIsoDrawable::render scales the whole emitter, size and path). The
count and the height come from four numbers of 3Dbubbles01's parameters object, which the game has loaded from
particles3D.ped: rate, max, life and the upward push (rise). Nothing else in the game names 3Dbubbles01 (no shipped
effect, prototype, layout or code), so only the volcano sees them. At a second code hook - the instruction after
ParticleEffectIsoDrawable::setParticleEffect's call to ParticleEmitorCatalogue::get (0x9e2368), where r0 holds the
parameters found and r4 the name asked for - a request for exactly '3Dbubbles01' whose object is a Directional3D one
named 3Dbubbles01 holding exactly the .ped's numbers (rate 4, max 7, life 1.4-2.0 s, push 0,5,0) gets the new
numbers written into that object, before the game's own setup reads them (Directional3DParticleEmitorParameters::
setup 0x9b5a18 -> new QuadParticleEmitor(max, rate), Base3D setup 0x9b6f50 copies life and push). An object already
holding the new numbers is left alone; any other numbers are a doubt: the tuning stops for the session (the bubbles
stay, with the numbers the object has). Every other emitter is never touched; the max stays below the catalogue's own
largest (200, ParticleEmitorCatalogue::load), so nothing shared grows.

Any doubt or error at a file opening switches it off for the session: no new stream is served (the game's own bytes
are read again), the hooks come off at the next frame boundary, one note is left. A house already loaded keeps its node
(it names an emitter that exists, so nothing can fail later). Settings (all optional; a bad value is never guessed):
    NEMO_BUBBLES_EFFECT  one of EFFECTS (default 3Dbubbles01)                         a bad value: the module stays off
    NEMO_BUBBLES_SCALE   2..200 (default 34; 20 when not tuned): bubble size and path together, pixels per emitter unit
    NEMO_BUBBLES_AT      x,y,z in the house's own units (default: the crater, see DEFAULTS)    ditto: stays off
    NEMO_BUBBLES_TUNE    1 (default) or 0: 0 = the look of 2026-12-09 exactly (scale 20, the .ped's numbers)
    NEMO_BUBBLES_RATE    bubbles a second, 0.5..30 (default 8; the game emits whole bubbles per frame, so at 25-30
                         frames a second 8 gives 6.25-7.5 a second)
    NEMO_BUBBLES_MAX     most alive at once, 1..100 (default 30)
    NEMO_BUBBLES_LIFE    shortest,longest life in seconds, 0.2..8 (default 2.5,3.6)
    NEMO_BUBBLES_RISE    upward push in emitter units per second squared, 0.5..20 (default 2; the .ped's 5 is faster)
A bad RATE/MAX/LIFE/RISE/TUNE value keeps the look of 2026-12-09 (no tuning, scale 20 unless SCALE is set) and says
why in the notes; the tuning applies only to 3Dbubbles01. Counters for the session report: summary(). Undo: start the
game without NEMO_FIX_BUBBLES=1 (no bubbles) or with NEMO_BUBBLES_TUNE=0 (the first bubbles).
Runs on Python 3.12 to 3.14; standard library only (os, sys, struct, time; when on: hashlib, math, zipfile, unicorn).
"""
import os
import sys

VERSION = "KL local package 2026-12-10 / volcano bubbles 2"
SWITCH = "NEMO_FIX_BUBBLES"

BASE = 0x01000000                  # load address of libsdr.so in the guest (reference smoke_original.py:25)
HOOK = BASE + 0x9dda92             # IsoPrototypeLoader::load: after 'bl Resolver::openFileBE'; [sp+4] = stream, r5 = loader
BEZIS_VTABLE = BASE + 0xc29500     # vtable for sdr::io::BigEndianZipInputStream (vptr = this + 8)
BEZIS_VTABLE_GOT = BASE + 0xc3054c
FILE_VTABLE = BASE + 0xc29390      # vtable for sdr::io::Zip::File
FILE_VTABLE_GOT = BASE + 0xc3052c
ZIP_POINTER_GOT = BASE + 0xc30510  # GOT word holding &Resolver::_zip
ZIP_POINTER = BASE + 0xfcca1c      # Resolver::_zip (the APK's sdr::io::Zip*)
DEFAULT_PARAMETER = BASE + 0xfc9d00  # ParticleEffect::_sDefaultParameter {start, end, flag}, in .bss
DEFAULT_PARAMETER_WORDS = (0, 0x447a0000, 0)  # what the library's constructor stores: 0.0, 1000.0, 0
READ_SLOT = 0xc
PARAMS_HOOK = BASE + 0x9e2368      # setParticleEffect: after 'bl ParticleEmitorCatalogue::get'; r0 = parameters, r4 = &name
D3_VTABLE = BASE + 0xc26a38        # vtable for sdr::Directional3DParticleEmitorParameters (vptr = this + 8)
D3_VTABLE_GOT = BASE + 0xc30040
STRING_VTABLE = BASE + 0xc1a7b0    # vtable for sdr::String (vptr = this + 8)
STRING_VTABLE_GOT = BASE + 0xc2efe0
TUNED_EMITTER = "3Dbubbles01"
# in the parameters object (BaseParticleEmitorParameters::load 0x9b7368, Base3D load 0x9b74a8): name String at 0x8,
# life min/max floats at 0x48, rate float at 0x64 and max int at 0x68, push (acceleration) x,y,z floats at 0x8c
PARAM_NAME_AT, PARAM_LIFE_AT, PARAM_RATE_AT, PARAM_PUSH_AT = 0x8, 0x48, 0x64, 0x8c
ORIGINAL_TUNING = {"rate": 4.0, "max": 7, "life": (1.4, 2.0), "rise": 5.0}   # 3Dbubbles01 in particles3D.ped

# The 24 words of the BigEndianZipInputStream vtable (each relocated by BASE in the guest; 0 stays 0).
VTABLE_WORDS = (0x0, 0xc294f0, 0xa67b85, 0xa67be1, 0xa67bc9, 0xa67ca1, 0xa67d15, 0xa6765d, 0xa676b1, 0xa67709,
                0xa67761, 0xa677c5, 0xa67829, 0xa6789d, 0xa67911, 0xa67985, 0xa679f9, 0xa67a61, 0xa67ac9, 0xa67b3d,
                0xa5a72d, 0xa5a681, 0xa67bf5, 0xa67ded)

# (library address, length, SHA-256 of the bytes in nemo.apk lib/armeabi/libsdr.so); no relocation falls inside.
CODE_RANGES = (
    (0x9dda7c, 0x072, "aa14cd28ff3aa64e6f0be26cdc0004dc9e4c936e9ccce6ee27c8e201c9e57f3c"),  # IsoPrototypeLoader::load
    (0x9dc758, 0x0f0, "6efb24917c476d52ca0e38602c8e06468b3d8d5f56f134646bac56458130ab1a"),  # loadParticleEffectData
    (0x9dc848, 0x510, "899c5d05c8a7a37140b330b9f673da48164c921f85ef5a944fe1be965e935fd7"),  # loadDrawable
    (0x9dcd58, 0x028, "e5241e9c9e0a5185d95c7bef78949ad94b2c0909331c5d2133d9d7cf32da3a73"),  # loadDrawableArr
    (0x9dd5c8, 0x088, "431d07117ef2e5da5eddde399735f1a50bac0add50c384ac4d9d8ec8cefa458f"),  # loadPreset
    (0xa5d040, 0x180, "7742843a5470cb9ad846d664532a8f1b99b7ac736b608209506a780f90fdd6ea"),  # Resolver::openFileBE
    (0xa5d7c0, 0x114, "18834545b2266a1fdd041ceca2ca3ea66e913df22f200fcb658673a599aa09c9"),  # Zip::openFile
    (0xa67b84, 0x270, "2e43f5bd9bc1bab1a6beb3b4ece1bd98ae2226813d186f8edbd833492db34b85"),  # BEZIS, Zip::File::read
    (0xa5d5fc, 0x050, "79838e1f552728c6396d291167f8d695908db7780c560b917438a086d7a6a789"),  # Zip::File destructors
    (0x9e2350, 0x074, "7e4e85a596c2a99d29260e4aa60662d87cbe1c5446aacffdd28fb559827e7bf2"),  # setParticleEffect
    (0x9b5a18, 0x066, "e25107095774b3051ce478576f175b768d946cd8361799b932576ffc44149a6d"),  # Directional3D setup
    (0x9b49a8, 0x074, "0605be34cab0cf353ae2580063650d079e1b77848fb2b5cf7a64a4898b6bfbfc"),  # ParticleEffect::addEmitter
    (0x9b42b0, 0x154, "35519fbdf55cf936e2da12e35a7558769b0f65b9592751267963ade9eb33af8c"),  # ParticleEffect::update
    (0x9b4460, 0x078, "352c2f7d6be1c4727d45525130d245215434292df2d04e296b36b50574bef49e"),  # ParticleEffect::start
    (0x70ac08, 0x068, "10dad2ad8ca1dd7bddf915887764e90cccc71268c6bd36680c87deef6fc07a93"),  # EntitySpecHouse::updateState
    (0x70aed8, 0x148, "d55ee0157056ed0c225b5aa25487bf563818bfa0de47b271abcedba758a996a3"),  # EntitySpecHouse ctor
    # the tuning: where the numbers sit in the parameters object and where the game reads them
    (0x9b56ac, 0x00c, "c416e9cb34898d1465917bd1edf78b9beadc9a8c3b0c2c852576d9c0d55bab09"),  # Catalogue::get
    (0x9b56b8, 0x280, "9cd5d801fa35ce9ba877b84135e38db10b830f2ff5acf8cb8d4a40c07dc41d0c"),  # Catalogue::load
    (0x9b7368, 0x140, "2ba0c88220e201f29800885d56443f492c449e9ce89c4783d75e32a27c056415"),  # BaseParameters::load
    (0x9b74a8, 0x0a4, "2651dbabb508f81cb0bc512e10a99ca8d09abfc1ccc8cc3f353b04c8546246b8"),  # Base3D load
    (0x9b6f50, 0x108, "4413e69f0e6c5da4d56974944fee8d27eec344fa13329c40ae916ba8ef21fe5f"),  # Base3D setup(emitter)
    (0x9b7058, 0x036, "e0872074f3f4a292d4f4b90b08092af738fb0cab58d02371277be0664ae1224f"),  # Directional3D setup(e.)
)

TARGET_NAME = "prototypes/spec_house_bloat.ipro"   # as PrototypeManager::loadIsoPrototypes 0x386570 builds it
ORIGINAL = {"member": "assets/prototypes/spec_house_bloat.ipro", "size": 546, "crc": 0x841757fa, "method": 8,
            "sha256": "c52f2392a442bf6ad16c5d9b748845cd599a697027c7a09e7b8534133dbcb0a4"}
TEMPLATE = {"member": "assets/prototypes/spec_house_spring.ipro",
            "sha256": "33de67ec982d086c0f73f1bfca11629975a052200fb04359a16cca75ef1293fb"}
PED_MEMBERS = ("assets/-device_640/particles3D.ped", "assets/-device_320/particles3D.ped")
PED_SHA256 = "b94e1c5f3560fcc21eef8e0640428cb9134693a4cbd741cd02fca8752be2fc30"

# The recipe (offsets only; the bytes come from the player's APK)
COUNT_AT = 0xb0                    # u16 drawable count of spec_house_bloat.ipro (2)
INSERT_AT = 0x188                  # end of its last drawable ('finished'); its presets follow
NODE_AT, NODE_END = 0x17d, 0x200   # spec_house_spring.ipro: the 'particle_0' node
NODE_NAME_AT = 0x35                # in the node: u16 length + 'particle_0'
NODE_SCALE_AT = 0x46               # in the node: the tag-6 float (Squirt: 100.0)
NODE_PED_AT = 0x4a                 # in the node: u16 length + 'particles3D.ped', then the effect name
EFFECTS = ("3Dbubbles01", "3Dbubbles04_2", "3Dbubbles04_1", "spring_bubbles")
# at: the crater (finished frame 272x248 at -142,-239; crater centre at 136,22 -> 6 px left, 217 px up of the anchor
# 227.6,0,221.9), pulled toward the eye as far as Squirt's emitter is (560.6 units), so it draws in front of the house
# tuned (2026-12-10, measured on the game's own particle code, study.md): about 3.5x as many alive, 1.7x the size,
# 2x as high, top speed only 1.2x (a gentler push over a longer life keeps the slow look)
DEFAULTS = {"effect": "3Dbubbles01", "scale": 34.0, "at": (490.0, 468.2, 492.8),
            "rate": 8.0, "max": 30, "life": (2.5, 3.6), "rise": 2.0}
TODAY_SCALE = 20.0                 # the scale of the first bubbles (2026-12-09), kept when the tuning is off
SCALE_LIMITS = (2.0, 200.0)
AT_LIMIT = 2000.0
RATE_LIMITS, MAX_LIMITS, LIFE_LIMITS, RISE_LIMITS = (0.5, 30.0), (1, 100), (0.2, 8.0), (0.5, 20.0)

REGIONS = (0x0F800000, 0x0FC00000, 0x15800000, 0x16800000)   # first free one is used (uicache: 0x0F000000/0x0F400000)
REGION_SIZE = 0x10000
SLOTS_AT, SLOT_SIZE, SLOT_COUNT = 0x1000, 0x80, 4
VTABLE_BYTES = 0x60                # 8 bytes of header + 22 slots; vptr = slot + 8; record = vptr + 0x58 = slot + 0x60
VARIANT_AT = 0x2000
MAX_VARIANT = REGION_SIZE - VARIANT_AT
MAX_NAME_UNITS = 260
SEARCH_TRIES = 600
SEARCH_DEPTH = 24                 # frames above the frame wrapper searched for 'runtime'; 8 left little room for more wrappers
MAX_NOTES = 20
ENTRY_SERVE = 0x0

# The serve routine of nemo_local_uicache.py, unchanged (tests/package/uicache/uicache_asm.py, words 0..36): ARM;
# r0 = stream, r1 = buffer, r2 = offset, r3 = length; record = [stream] + 0x58: data, size, cap, original read,
# flags, reads, total. Copies min(length, size - position) bytes from data + position and moves the File's position.
SERVE = (
    0xe92d4070, 0xe590c000, 0xe28cc058, 0xe5904004, 0xe5945010, 0xe5946014,
    0xe3560000, 0x1a000017, 0xe59c6004, 0xe1550006, 0x8a000014, 0xe0466005,
    0xe1530006, 0x31a06003, 0xe59ce000, 0xe08ee005, 0xe0811002, 0xe0855006,
    0xe5845010, 0xe59c2014, 0xe2822001, 0xe58c2014, 0xe59c2018, 0xe0822006,
    0xe58c2018, 0xe1b00006, 0x0a000003, 0xe4de2001, 0xe4c12001, 0xe2566001,
    0x1afffffb, 0xe8bd8070, 0xe59c2010, 0xe3822001, 0xe58c2010, 0xe3a00000,
    0xe8bd8070,
)


class _Doubt(Exception):
    """Something does not look as the static reading says: switch off for the session."""


class _Slot:
    __slots__ = ("address", "vptr", "record", "busy", "stream")

    def __init__(self, address):
        self.address, self.vptr, self.record = address, address + 8, address + VTABLE_BYTES
        self.busy, self.stream = False, 0


COUNTERS = ("calls", "served", "finished_read_whole", "finished_unread", "finished_partly", "read_errors",
            "passed_while_off", "handed_over", "errors", "frames", "time_us",
            "effect_setups", "tuned", "tuned_already")


class _State:
    def __init__(self):
        self.reset()

    def reset(self):
        self.applied = False
        self.phase = "off"            # off | wait (no runtime yet) | on | stopped
        self.stop_reason = None
        self.notes = None
        self.noted = 0
        self.runtime = self.machine = None
        self.handles = []
        self.frame_wrapper = self.frame_previous = self.frame_module = None
        self.searched = 0
        self.unhook_pending = False
        self.region = None
        self.slots = []
        self.variant = None
        self.variant_sha256 = None
        self.choice = None
        self.bezis_vptr = self.file_vptr = None
        self.original_read = 0
        self.regs = None
        self.name_units = TARGET_NAME.encode("utf-16-le")
        self.tune_phase = "off"       # off (not asked or refused) | on | stopped
        self.tune_reason = None
        self.tune_regs = self.tune_handle = None
        self.tune_original = self.tune_words = None
        self.d3_vptr = self.string_vptr = None
        self.emitter_units = TUNED_EMITTER.encode("utf-16-le")
        self.c = dict.fromkeys(COUNTERS, 0)
        self.hand_reasons = {}


S = _State()


def _note(text, force=False):
    try:
        notes = S.notes
        if notes is not None and (force or S.noted < MAX_NOTES) and len(notes) < 400:
            notes.append("volcano bubbles: " + str(text))
            S.noted += 1
    except Exception:
        pass


def _describe(error):
    return "%s: %s" % (type(error).__name__, str(error)[:200])


def _clock_us():
    import time
    return time.perf_counter() * 1e6


def _words(machine, address, count):
    import struct
    if not 0 <= address <= 0x100000000 - 4 * count:
        raise _Doubt("address out of range")
    return struct.unpack("<%dI" % count, bytes(machine.mem_read(address, 4 * count)))


def _pack(*values):
    import struct
    return struct.pack("<%dI" % len(values), *[value & 0xffffffff for value in values])


# ---------------------------------------------------------------- settings and the changed copy

def _number(environ, name, default, limits, kind=float):
    """(value, None) or (None, the reason)."""
    import math
    if name not in environ:
        return default, None
    try:
        value = kind(environ[name])
    except ValueError:
        return None, "%s is not a%s number" % (name, " whole" if kind is int else "")
    # the range first: a whole number of 309+ digits would overflow math.isfinite
    if not (limits[0] <= value <= limits[1] and math.isfinite(value)):
        return None, "%s must be %g to %g" % (name, limits[0], limits[1])
    return value, None


def tuning(environ, effect):
    """({rate, max, life, rise}, None) or (None, why the 2026-12-09 look is kept). A bad value is never guessed."""
    switch = environ.get("NEMO_BUBBLES_TUNE", "1")
    if switch not in ("0", "1"):
        return None, "NEMO_BUBBLES_TUNE must be 0 or 1"
    if switch == "0":
        return None, "NEMO_BUBBLES_TUNE is 0"
    if effect != TUNED_EMITTER:
        return None, "only %s is tuned" % TUNED_EMITTER
    rate, problem = _number(environ, "NEMO_BUBBLES_RATE", DEFAULTS["rate"], RATE_LIMITS)
    if problem:
        return None, problem
    maximum, problem = _number(environ, "NEMO_BUBBLES_MAX", DEFAULTS["max"], MAX_LIMITS, int)
    if problem:
        return None, problem
    rise, problem = _number(environ, "NEMO_BUBBLES_RISE", DEFAULTS["rise"], RISE_LIMITS)
    if problem:
        return None, problem
    life = DEFAULTS["life"]
    if "NEMO_BUBBLES_LIFE" in environ:
        import math
        try:
            life = tuple(float(part) for part in environ["NEMO_BUBBLES_LIFE"].split(","))
        except ValueError:
            return None, "NEMO_BUBBLES_LIFE must be two numbers shortest,longest"
        if len(life) != 2 or not all(math.isfinite(v) and LIFE_LIMITS[0] <= v <= LIFE_LIMITS[1] for v in life) \
                or life[0] > life[1]:
            return None, "NEMO_BUBBLES_LIFE must be shortest,longest within %g to %g seconds" % LIFE_LIMITS
    return {"rate": rate, "max": maximum, "life": life, "rise": rise}, None


def settings(environ):
    """({effect, scale, at, tune, tune_refused}, None) or (None, the reason). A bad value is refused, never guessed:
    a bad effect, scale or place keeps the module off; a bad tuning value keeps the 2026-12-09 look (tune None)."""
    import math
    effect = environ.get("NEMO_BUBBLES_EFFECT", DEFAULTS["effect"])
    if effect not in EFFECTS:
        return None, "NEMO_BUBBLES_EFFECT must be one of %s" % ", ".join(EFFECTS)
    tune, tune_refused = tuning(environ, effect)
    scale = DEFAULTS["scale"] if tune else TODAY_SCALE
    if "NEMO_BUBBLES_SCALE" in environ:
        try:
            scale = float(environ["NEMO_BUBBLES_SCALE"])
        except ValueError:
            return None, "NEMO_BUBBLES_SCALE is not a number"
        if not (math.isfinite(scale) and SCALE_LIMITS[0] <= scale <= SCALE_LIMITS[1]):
            return None, "NEMO_BUBBLES_SCALE must be %g to %g" % SCALE_LIMITS
    at = DEFAULTS["at"]
    if "NEMO_BUBBLES_AT" in environ:
        parts = environ["NEMO_BUBBLES_AT"].split(",")
        try:
            at = tuple(float(part) for part in parts)
        except ValueError:
            return None, "NEMO_BUBBLES_AT must be three numbers x,y,z"
        if len(at) != 3 or not all(math.isfinite(v) and abs(v) <= AT_LIMIT for v in at):
            return None, "NEMO_BUBBLES_AT must be three numbers x,y,z within +-%g" % AT_LIMIT
    return {"effect": effect, "scale": scale, "at": at, "tune": tune, "tune_refused": tune_refused}, None


def tuning_words(tune):
    """The parameters' words for the given numbers: (life 2 words, rate + max 2 words, push 3 words)."""
    import struct
    life = struct.unpack("<2I", struct.pack("<2f", *tune["life"]))
    rate, = struct.unpack("<I", struct.pack("<f", tune["rate"]))
    push = struct.unpack("<3I", struct.pack("<3f", 0.0, tune["rise"], 0.0))
    return life, (rate, int(tune["max"]) & 0xffffffff), push


def _utf(data, at):
    import struct
    if at + 2 > len(data):
        raise _Doubt("text out of the file")
    length, = struct.unpack_from(">H", data, at)
    if at + 2 + length > len(data):
        raise _Doubt("text out of the file")
    return data[at + 2:at + 2 + length]


def build_variant(original, template, effect, scale, at):
    """The original with Squirt's particle_0 node added (emitter, scale and position changed). Raises _Doubt."""
    import struct
    if len(original) != ORIGINAL["size"] or len(template) < NODE_END:
        raise _Doubt("a file has an unexpected size")
    if original[COUNT_AT:COUNT_AT + 2] != b"\x00\x02" or original[INSERT_AT:INSERT_AT + 2] != b"\x00\x01":
        raise _Doubt("spec_house_bloat.ipro is not laid out as expected")
    node = template[NODE_AT:NODE_END]
    if node[:4] != b"\x00\x00\x00\x05" or _utf(node, NODE_NAME_AT) != b"particle_0" or \
            node[NODE_SCALE_AT - 1] != 6 or _utf(node, NODE_PED_AT) != b"particles3D.ped":
        raise _Doubt("Squirt's particle_0 node is not laid out as expected")
    effect_at = NODE_PED_AT + 2 + len(b"particles3D.ped")
    old_effect = _utf(node, effect_at)
    if old_effect != b"spring_bubbles" or template[NODE_END:NODE_END + 4] != b"\x00\x00\x00\x05":
        raise _Doubt("Squirt's particle_0 node is not laid out as expected")
    name = effect.encode("ascii")
    node = (node[:4] + struct.pack(">3f", *at) + node[16:NODE_SCALE_AT] + struct.pack(">f", scale)
            + node[NODE_SCALE_AT + 4:effect_at] + struct.pack(">H", len(name)) + name
            + node[effect_at + 2 + len(old_effect):])
    return original[:COUNT_AT] + b"\x00\x03" + original[COUNT_AT + 2:INSERT_AT] + node + original[INSERT_AT:]


def variant_from_apk(path, choice):
    """(the changed copy, None) or (None, the reason). Reads the APK read-only; checks every fingerprint."""
    import hashlib
    import zipfile
    try:
        with zipfile.ZipFile(str(path)) as apk:
            info = apk.getinfo(ORIGINAL["member"])
            original = apk.read(ORIGINAL["member"])
            template = apk.read(TEMPLATE["member"])
            peds = [apk.read(name) for name in PED_MEMBERS]
    except Exception as error:
        return None, "the APK could not be read: %s" % _describe(error)
    if (info.file_size, info.CRC, info.compress_type) != (ORIGINAL["size"], ORIGINAL["crc"], ORIGINAL["method"]) \
            or hashlib.sha256(original).hexdigest() != ORIGINAL["sha256"]:
        return None, "spec_house_bloat.ipro is not the file this change was written for"
    if hashlib.sha256(template).hexdigest() != TEMPLATE["sha256"]:
        return None, "spec_house_spring.ipro is not the file this change was written for"
    if any(hashlib.sha256(ped).hexdigest() != PED_SHA256 for ped in peds):
        return None, "particles3D.ped is not the file whose emitters were checked"
    try:
        out = build_variant(original, template, choice["effect"], choice["scale"], choice["at"])
    except _Doubt as reason:
        return None, str(reason)
    if len(out) > MAX_VARIANT:
        return None, "the changed copy is too large"
    return out, None


# ---------------------------------------------------------------- the hook

def _on_open(machine, address, size, data):
    """Code hook after Resolver::openFileBE inside IsoPrototypeLoader::load. Never raises."""
    started = _clock_us()
    try:
        _open(machine)
    except _Doubt as reason:
        _switch_off("doubt at a file opening: %s" % reason)
    except Exception as error:
        S.c["errors"] += 1
        _switch_off("error at a file opening: %s" % _describe(error))
    finally:
        S.c["time_us"] += int(_clock_us() - started)


def _hand(reason):
    S.c["handed_over"] += 1
    S.hand_reasons[reason] = S.hand_reasons.get(reason, 0) + 1


def _open(machine):
    c = S.c
    c["calls"] += 1
    if S.phase != "on":
        c["passed_while_off"] += 1
        return
    _collect(machine)
    sp, loader = (machine.reg_read(register) for register in S.regs)
    stream = _words(machine, sp + 4, 1)[0]
    name_pointer = _words(machine, loader + 4, 1)[0] if loader else 0
    if not stream or not name_pointer:
        _hand("no stream or no name")
        return
    data, length = _words(machine, name_pointer + 4, 2)
    if length != len(TARGET_NAME) or bytes(machine.mem_read(data, 2 * length)) != S.name_units:
        _hand("another file")
        return
    vptr, file_ = _words(machine, stream, 2)
    if vptr != S.bezis_vptr or not file_:
        _hand("not a plain stream from the APK")
        return
    file_vptr, zip_, zip_file, _, position_low, position_high, size, size_high = _words(machine, file_, 8)
    if file_vptr != S.file_vptr or not zip_ or zip_ != _words(machine, ZIP_POINTER, 1)[0] or not zip_file:
        _hand("not the game's APK")
        return
    if position_low or position_high or size_high or size != ORIGINAL["size"]:
        _hand("not the original file or already read")
        return
    zip_error, _, _, flags, method, _, bytes_left, _, _, crc = _words(machine, zip_file + 4, 10)
    if zip_error or flags & 1 or bytes_left != size or method != ORIGINAL["method"] or crc != ORIGINAL["crc"]:
        _hand("not the original file or already read")
        return
    slot = next((each for each in S.slots if not each.busy), None)
    if slot is None:
        _hand("no free slot")
        return
    variant = S.variant
    # record first, then the File's size, and the stream's vptr last (the guest is stopped in this hook anyway)
    machine.mem_write(slot.record, _pack(S.region + VARIANT_AT, len(variant), len(variant), S.original_read,
                                         0, 0, 0, 0))
    machine.mem_write(file_ + 0x18, _pack(len(variant)))
    machine.mem_write(stream, _pack(slot.vptr))
    slot.busy, slot.stream = True, stream
    c["served"] += 1


def _collect(machine):
    """Free every slot whose stream no longer points at it (the game destroyed it) and count how it was read."""
    c = S.c
    for slot in S.slots:
        if not slot.busy or _words(machine, slot.stream, 1)[0] == slot.vptr:
            continue
        _, size, _, _, flags, reads, total, _ = _words(machine, slot.record, 8)
        if flags:
            c["read_errors"] += 1
        elif total == size:
            c["finished_read_whole"] += 1
        elif reads == 0:
            c["finished_unread"] += 1
        else:
            c["finished_partly"] += 1
        slot.busy, slot.stream = False, 0


def _switch_off(reason):
    """No new stream is served for the rest of the session. The hook comes off at the next frame boundary."""
    try:
        if S.phase in ("off", "stopped"):
            return
        S.phase = "stopped"
        S.stop_reason = str(reason)[:300]
        S.unhook_pending = True
        if S.tune_phase == "on":
            S.tune_phase, S.tune_reason = "stopped", "the module switched off"
        _note("switched off for this session, the game's own file is read from now on: %s" % S.stop_reason,
              force=True)
    except Exception:
        pass


def _on_params(machine, address, size, data):
    """Code hook after ParticleEmitorCatalogue::get inside setParticleEffect. Never raises."""
    started = _clock_us()
    try:
        _params(machine)
    except _Doubt as reason:
        _tune_stop("doubt at an effect setup: %s" % reason)
    except Exception as error:
        S.c["errors"] += 1
        _tune_stop("error at an effect setup: %s" % _describe(error))
    finally:
        S.c["time_us"] += int(_clock_us() - started)


def _params(machine):
    c = S.c
    c["effect_setups"] += 1
    if S.phase != "on" or S.tune_phase != "on":
        return
    name, params = (machine.reg_read(register) for register in S.tune_regs)
    if not name:
        return
    vptr, data, length = _words(machine, name, 3)
    if length != len(TUNED_EMITTER) or vptr != S.string_vptr or \
            bytes(machine.mem_read(data, 2 * length)) != S.emitter_units:
        return                                       # another effect: the game's own numbers, untouched
    if not params:
        raise _Doubt("the catalogue has no %s" % TUNED_EMITTER)
    vptr, = _words(machine, params, 1)
    own_vptr, own_data, own_length = _words(machine, params + PARAM_NAME_AT, 3)
    if vptr != S.d3_vptr or own_vptr != S.string_vptr or own_length != len(TUNED_EMITTER) or \
            bytes(machine.mem_read(own_data, 2 * own_length)) != S.emitter_units:
        raise _Doubt("the parameters found are not %s's Directional3D ones" % TUNED_EMITTER)
    now = (_words(machine, params + PARAM_LIFE_AT, 2), _words(machine, params + PARAM_RATE_AT, 2),
           _words(machine, params + PARAM_PUSH_AT, 3))
    if now == S.tune_words:
        c["tuned_already"] += 1
        return
    if now != S.tune_original:
        raise _Doubt("%s's numbers are not the .ped's" % TUNED_EMITTER)
    life, rate_max, push = S.tune_words
    machine.mem_write(params + PARAM_LIFE_AT, _pack(*life))
    machine.mem_write(params + PARAM_PUSH_AT, _pack(*push))
    machine.mem_write(params + PARAM_RATE_AT, _pack(*rate_max))
    c["tuned"] += 1


def _tune_stop(reason):
    """No more numbers are written this session; the bubbles stay (with whatever numbers the object holds)."""
    try:
        if S.tune_phase != "on":
            return
        S.tune_phase = "stopped"
        S.tune_reason = str(reason)[:300]
        _note("tuning stopped for this session, the emitter keeps the numbers it has: %s" % S.tune_reason, force=True)
    except Exception:
        pass


# ---------------------------------------------------------------- install

def _check_code(machine):
    import hashlib
    for address, length, digest in CODE_RANGES:
        if hashlib.sha256(bytes(machine.mem_read(BASE + address, length))).hexdigest() != digest:
            return "the game's code at %#x is not the code this change was written for" % address
    return None


def _free_region(machine):
    regions = [(start, end) for start, end, _ in machine.mem_regions()]
    for candidate in REGIONS:
        last = candidate + REGION_SIZE - 1
        if all(end < candidate or start > last for start, end in regions):
            return candidate
    return None


def _install(runtime):
    """Build the copy, map the region, write the routine and the vtable copies, put the hook on. Between frames only.
    Returns None when on, else the reason it stays off."""
    machine = runtime.machine
    for name in ("hook_add", "hook_del", "mem_read", "mem_write", "mem_map", "mem_regions", "reg_read"):
        if not callable(getattr(machine, name, None)):
            return "the game's machine has no %s" % name
    choice, problem = settings(os.environ)
    if problem:
        return problem
    problem = _check_code(machine)
    if problem:
        return problem
    if _words(machine, BEZIS_VTABLE_GOT, 1)[0] != BEZIS_VTABLE:
        return "the stream vtable is not where the static reading says"
    if _words(machine, FILE_VTABLE_GOT, 1)[0] != FILE_VTABLE:
        return "the zip file vtable is not where the static reading says"
    if _words(machine, ZIP_POINTER_GOT, 1)[0] != ZIP_POINTER:
        return "Resolver::_zip is not where the static reading says"
    if _words(machine, D3_VTABLE_GOT, 1)[0] != D3_VTABLE:
        return "the emitter parameters' vtable is not where the static reading says"
    if _words(machine, STRING_VTABLE_GOT, 1)[0] != STRING_VTABLE:
        return "the String vtable is not where the static reading says"
    if _words(machine, DEFAULT_PARAMETER, 3) != DEFAULT_PARAMETER_WORDS:
        return "an emitter named alone may not run steadily (ParticleEffect::_sDefaultParameter is not 0, 1000, 0)"
    vtable = _words(machine, BEZIS_VTABLE, len(VTABLE_WORDS))
    if list(vtable) != [(word + BASE) if word else 0 for word in VTABLE_WORDS]:
        return "the stream vtable does not hold the routines the static reading says"
    files = getattr(runtime, "files", None)
    path = getattr(files, "apk", None)
    if path is None:
        return "the game's APK path is not known (runtime.files.apk)"
    variant, problem = variant_from_apk(path, choice)
    if problem:
        return problem
    region = _free_region(machine)
    if region is None:
        return "no free address range"
    import hashlib
    unicorn = sys.modules.get("unicorn")
    if unicorn is None:
        import unicorn
    from unicorn import arm_const
    machine.mem_map(region, REGION_SIZE)
    S.region = region
    code = _pack(*SERVE)
    machine.mem_write(region + ENTRY_SERVE, code)
    machine.mem_write(region + VARIANT_AT, variant)
    copy = list(vtable)
    copy[2 + READ_SLOT // 4] = region + ENTRY_SERVE
    template = _pack(*copy)
    S.slots = []
    for index in range(SLOT_COUNT):
        slot = _Slot(region + SLOTS_AT + index * SLOT_SIZE)
        machine.mem_write(slot.address, template + bytes(SLOT_SIZE - VTABLE_BYTES))
        S.slots.append(slot)
    if bytes(machine.mem_read(region, len(code))) != code or \
            bytes(machine.mem_read(region + VARIANT_AT, len(variant))) != variant:
        return "the region did not read back equal"
    S.variant, S.variant_sha256, S.choice = variant, hashlib.sha256(variant).hexdigest(), choice
    S.bezis_vptr, S.file_vptr = BEZIS_VTABLE + 8, FILE_VTABLE + 8
    S.original_read = vtable[2 + READ_SLOT // 4]
    S.regs = (arm_const.UC_ARM_REG_SP, arm_const.UC_ARM_REG_R5)
    S.runtime, S.machine = runtime, machine
    S.handles = [machine.hook_add(unicorn.UC_HOOK_CODE, _on_open, begin=HOOK, end=HOOK)]
    if choice["tune"]:
        S.tune_original, S.tune_words = tuning_words(ORIGINAL_TUNING), tuning_words(choice["tune"])
        S.d3_vptr, S.string_vptr = D3_VTABLE + 8, STRING_VTABLE + 8
        S.tune_regs = (arm_const.UC_ARM_REG_R4, arm_const.UC_ARM_REG_R0)
        S.tune_handle = machine.hook_add(unicorn.UC_HOOK_CODE, _on_params, begin=PARAMS_HOOK, end=PARAMS_HOOK)
        S.handles.append(S.tune_handle)
    else:
        S.tune_reason = choice["tune_refused"]
    if os.environ.get("NEMO_CPU_BACKEND", "unicorn") == "dynarmic":
        records = getattr(machine, "_jit_hook_records", None)
        if not isinstance(records, dict) or any(handle not in records for handle in S.handles):
            _unhook()
            return "the fast engine would not see the hook (its hook recorder is not in place)"
    flush = getattr(machine, "ctl_flush_tb", None)
    if callable(flush):
        flush()
    if choice["tune"] and S.tune_handle is not None and S.tune_handle in S.handles:
        S.tune_phase = "on"
    return None


def _unhook():
    machine, handles = S.machine, S.handles
    S.handles = []
    for handle in handles:
        try:
            machine.hook_del(handle)
        except Exception as error:
            _note("the hook could not be taken off: %s" % _describe(error))


def _find_runtime():
    S.searched += 1
    frame = sys._getframe(2)
    for _ in range(SEARCH_DEPTH):
        if frame is None:
            return None
        candidate = frame.f_locals.get("runtime")
        if candidate is not None and hasattr(candidate, "machine"):
            return candidate
        frame = frame.f_back
    return None


def _frame_end():
    """At each frame boundary (outside the game's code): install once; free finished slots; take the hook off."""
    if S.phase == "wait":
        runtime = _find_runtime()
        if runtime is None:
            if S.searched >= SEARCH_TRIES:
                S.phase, S.stop_reason = "off", "the game's runtime was not found"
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
            S.phase, S.stop_reason = "off", str(problem)[:300]
            S.tune_phase = "off"
            _note("stays off: %s" % problem, force=True)
        else:
            S.phase = "on"
            _note("hook on at %#x, region %#x; serves %s with %s (scale %g) at %s"
                  % (HOOK, S.region, TARGET_NAME, S.choice["effect"], S.choice["scale"],
                     ",".join("%g" % v for v in S.choice["at"])), force=True)
            tune = S.choice["tune"]
            if tune:
                _note("tuning on at %#x: %s rate %g, max %d, life %g-%g s, rise %g"
                      % (PARAMS_HOOK, TUNED_EMITTER, tune["rate"], tune["max"], tune["life"][0], tune["life"][1],
                         tune["rise"]), force=True)
            else:
                _note("no tuning, the look of 2026-12-09: %s" % S.tune_reason, force=True)
        return
    if S.slots and S.machine is not None:
        S.c["frames"] += 1
        try:
            _collect(S.machine)
        except _Doubt as reason:
            _switch_off("doubt at a frame boundary: %s" % reason)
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
    wait_for_frame._nemo_bubbles = True
    return wait_for_frame


# ---------------------------------------------------------------- public

def summary():
    """The module's entry for the session report."""
    try:
        return {
            "version": VERSION, "applied": S.applied, "phase": S.phase, "stopped_because": S.stop_reason,
            "region": None if S.region is None else "%#x" % S.region,
            "settings": None if S.choice is None else {"effect": S.choice["effect"], "scale": S.choice["scale"],
                                                       "at": list(S.choice["at"])},
            "variant": None if S.variant is None else {"size": len(S.variant), "sha256": S.variant_sha256},
            "tuning": {"phase": S.tune_phase, "why": S.tune_reason,
                       "values": None if S.choice is None or not S.choice["tune"] else
                       {"rate": S.choice["tune"]["rate"], "max": S.choice["tune"]["max"],
                        "life": list(S.choice["tune"]["life"]), "rise": S.choice["tune"]["rise"]}},
            "counters": dict(S.c),
            "handed_over_reasons": dict(S.hand_reasons),
            "busy_slots": sum(1 for slot in S.slots if slot.busy),
        }
    except Exception as error:
        return {"version": VERSION, "error": _describe(error)}


def uninstall():
    """Take the hook and the frame wrapper off (call between frames). The region stays mapped. Never raises."""
    try:
        if S.phase in ("on", "wait"):
            S.phase = "stopped"
            S.stop_reason = S.stop_reason or "uninstall()"
        if S.tune_phase == "on":
            S.tune_phase, S.tune_reason = "stopped", "uninstall()"
        if S.handles:
            _unhook()
        module, wrapper = S.frame_module, S.frame_wrapper
        if module is not None and wrapper is not None and getattr(module, "wait_for_frame", None) is wrapper:
            module.wait_for_frame = S.frame_previous
            S.frame_wrapper = None
    except Exception as error:
        _note("uninstall: %s" % _describe(error))


def apply(notes=None):
    """Switch on if NEMO_FIX_BUBBLES is exactly '1'. Returns True when it is waiting or on. Never raises."""
    try:
        if notes is not None:
            S.notes = notes
        if S.applied:
            return S.phase in ("wait", "on")
        if os.environ.get(SWITCH) != "1":
            _note("off (%s is not 1)" % SWITCH, force=True)
            return False
        import frame_pacing
        current = frame_pacing.wait_for_frame
        if getattr(current, "_nemo_bubbles", False):
            return False
        wrapper = _make_frame_hook(current)
        S.frame_module, S.frame_previous, S.frame_wrapper = frame_pacing, current, wrapper
        S.phase = "wait"
        frame_pacing.wait_for_frame = wrapper
        S.applied = True
        _note("on, %s; installs at the first frame" % VERSION, force=True)
        return True
    except Exception as error:
        S.phase = "off"
        _note("could not be switched on: %s" % _describe(error), force=True)
        return False
