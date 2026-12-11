"""Sharper art for KL's own copy of the Nemo's Reef desktop build (art hook 1, 2026-12-07).

LOCAL. Nothing here is part of the game as shipped. It swaps a picture sheet for its larger replacement (made
offline by tools/art/build_art_pack.py) at the moment the game hands the sheet to the graphics card. The game keeps
believing the sheet has its old size, so nothing in its layout moves; the card simply holds a sharper picture.

Switches (environment, read once by apply(); each is OFF unless it is exactly '1'):

    NEMO_ART=1            replacement on
    NEMO_ART_DUMP=1       dump mode: every level-0 picture of at least 64x64 that has no entry in the pack is
                          written once to <reports>/art-dump_<stamp>/ (CONTRACT.md section 4); with or without NEMO_ART
    NEMO_ART_PACK=<dir>   the pack folder (manifest.json + sheets); unset or unreadable: no replacement, one note
    NEMO_ART_TRILINEAR=1  only with NEMO_ART: a replaced sheet whose shrinking filter is plain GL_LINEAR when it is
                          uploaded gets GL_LINEAR_MIPMAP_LINEAR (smooth instead of shimmering when shown smaller)

When NEMO_ART and NEMO_ART_DUMP are both not exactly '1', apply() returns at once: nothing is patched and nothing
is imported (this file itself imports only os, sys and time, which the measuring core has loaded already). With
NEMO_ART=1 but no usable pack and no dump, only json is loaded (to read the manifest) and nothing is patched.

    import nemo_local_art
    nemo_local_art.apply(notes)    # AFTER nemo_local_switches.apply(), BEFORE the measuring core's timers
    nemo_local_art.summary()       # counters for the session report
    nemo_local_art.uninstall()     # offline tests only

Why that place: NEMO_FIX_TEXCACHE and NEMO_FIX_CLEAR refuse to patch a function that already carries the
"__nemo_switch__" mark (nemo_local_switches.py _install_texcache and _install_clear), and this hook marks its two
wrappers, so before the switches it would cost those two fixes; the timers put on afterwards then also time it.
After the timers it works as well (tests/package/art/compose_child.py, both orders).

Every entry point catches its own errors: an unexpected error runs the game's own call with the game's own values
(or hands back the value of the game's call when that had already run; the game's own exceptions pass unchanged),
leaves one note, and after INTERNAL_ERROR_LIMIT of them the hook switches itself off for the session.

Contract: fixes/package-extras/art/CONTRACT.md (version 1) and art_fingerprint.py. This file carries its own copy of
the two key functions (_pvrtc_key, _raw_key); tests/package/art/test_art.py proves the copies give the same keys and
the same self_test() answers.

HOW IT WORKS (reference source desktop/ at commit 02cc458, which matches the installed bundle; file:line)

Two wrappers, installed over whatever is in place when apply() runs:
- pvrtc_texture.decode (module attribute; its only caller imports it inside the function at every call,
  graphics_platform.py:325; other module-level holders are rebound as nemo_local_switches.py does). It returns
  exactly what the decode in place returns (the game's own, or NEMO_FIX_TEXCACHE's) and remembers its arguments as a
  PENDING MATCH. Nothing is hashed here.
- DesktopGL.checked (class attribute; the object is made later, in run_client.launch, so the class is what counts).
  The compressed path is, in this exact order: decode (graphics_platform.py:345), glPixelStorei(UNPACK_ALIGNMENT, 1)
  (348), glTexImage2D(target, level, RGB or RGBA, w, h, 0, RGBA, UNSIGNED_BYTE, buffer) (351-353), glPixelStorei back
  (358). So a pending match is CONSUMED by the first glTexImage2D after it, DROPPED by any other call except
  glPixelStorei, and used only when that glTexImage2D has the decode's width and height, a level from 0 to 14,
  format RGBA / UNSIGNED_BYTE, border 0, the internal format line 351 gives, a buffer of exactly w*h*4 (+1) bytes,
  and the same bytes as the decode's result at three sample places. Anything else: treated as a plain upload.
- Plain uploads (graphics_platform.py:362-380): the key is taken over the ctypes buffer without its trailing zero.

THE SWAP (level 0 only): the replacement's bytes go to the checked() that was in place, as glTexImage2D(target, 0,
<the game's own internal format>, W2, H2, 0, RGBA or RGB (by the file's channels), UNSIGNED_BYTE, pixels), with
GL_UNPACK_ALIGNMENT 1 for the call and the previous value put back afterwards. The texture's name comes from
glGetIntegerv(GL_TEXTURE_BINDING_2D) through the raw entry point (DesktopGL.function), because glBindTexture is
handled in C by the native bridge and never passes through Python (compiled_bridge.py:27-35). A complete mip chain
is built (glGenerateMipmap when the context has it, else the GL_GENERATE_MIPMAP texture setting). After the swap the
hook itself reads glGetError until it is empty and checks the level size: during play run_client.py:23 turns
check_each_call OFF and run_client.py:159 raises on ANY pending error after each frame, so an error left behind by
the hook would stop the game. Any doubt or error: the game's own call runs with its own values, the key is marked
bad for the session, and one note says so. Known cost of reading glGetError first: an error the game itself left
pending before a swap is read (and so cleared) by the hook; that sheet then stays original, the key is NOT marked
bad, and the note and the counter gl_errors_before_swap record it (OpenGL offers no way to look without clearing).

For a replaced sheet afterwards: the game's own uploads of levels above 0 are skipped (they no longer fit; the card
built them); glGetTexLevelParameteriv answers the sizes the game believes (graphics_platform.py:334-339 compares
them); glDeleteTextures forgets the name; a new level 0 on the same name first puts our settings back; a partial
update (glTexSubImage2D, also the decoded glCompressedTexSubImage2D, 355-356) is enlarged by the whole-number scale,
each pixel becoming a scale x scale block, and written at the scaled place, then the mip chain is rebuilt.

Fullscreen (Alt+Enter, F11): desktop_gl.py:170-193 (toggle_fullscreen) and 138-161 (refresh_display) only change
the window's decoration, position and size and swap buffers; the window, its OpenGL context and every texture stay.

Runs on Python 3.12 to 3.14 with the standard library only (zlib and _sha2 are built into the game's python314.dll;
hashlib, json and ctypes are in its bundle).
"""
import os
import sys
import time

VERSION = "KL local package 2026-12-07 / art hook 1"
CONTRACT = "nemo-art-fingerprint/1"
# GL_COMPRESSED_{RGB,RGBA}_PVRTC_{4,2}BPPV1_IMG -> (bits per pixel, has alpha); copied from art_fingerprint.py
PVRTC_FORMATS = {0x8c00: (4, False), 0x8c01: (2, False), 0x8c02: (4, True), 0x8c03: (2, True)}
ART_MAGIC = b"NRART\x00\x01\x00"
HEADER_BYTES = 60
MB = 1024 * 1024

CACHE_LIMIT_BYTES = 256 * MB            # replacement pixels kept in memory; least recently used dropped first
CACHE_ENTRY_LIMIT_BYTES = CACHE_LIMIT_BYTES // 2
FILE_LIMIT_BYTES = 256 * MB             # largest picture accepted (8192 x 8192 RGBA)
MANIFEST_LIMIT_BYTES = 64 * MB
MAX_SCALE = 8
MAX_SIDE = 16384
DUMP_LIMIT_BYTES = 256 * MB             # CONTRACT.md section 4: fingerprinted bytes dumped in one session
DUMP_MIN_SIDE = 64
SUBIMAGE_LINES_LIMIT = 2000
SUBIMAGE_LIMIT_BYTES = 64 * MB          # an enlarged partial update larger than this is handed on unchanged
TRACKED_LIMIT = 16384
SLOW_LOAD_MS = 50.0                     # a replacement load slower than this gets an ART line in the hitch log
EVENT_LINES_LIMIT = 100
NOTES_LIMIT = 60                        # lines this module adds to the session notes
BAD_KEYS_KEPT = 50
INTERNAL_ERROR_LIMIT = 20               # unexpected errors before the hook switches itself off

GL_TEXTURE_2D = 0x0de1
GL_TEXTURE_BINDING_2D = 0x8069
GL_UNPACK_ALIGNMENT = 0x0cf5
GL_MAX_TEXTURE_SIZE = 0x0d33
GL_TEXTURE_WIDTH = 0x1000
GL_TEXTURE_HEIGHT = 0x1001
GL_TEXTURE_MIN_FILTER = 0x2801
GL_LINEAR = 0x2601
GL_LINEAR_MIPMAP_LINEAR = 0x2703
GL_GENERATE_MIPMAP = 0x8191
GL_ALPHA, GL_RGB, GL_RGBA, GL_LUMINANCE, GL_LUMINANCE_ALPHA, GL_BGRA = 0x1906, 0x1907, 0x1908, 0x1909, 0x190a, 0x80e1
GL_UNSIGNED_BYTE = 0x1401
PACKED_16 = (0x8363, 0x8033, 0x8034)    # 5_6_5, 4_4_4_4, 5_5_5_1 (graphics_platform.py:371)
CHANNELS = {GL_ALPHA: 1, GL_RGB: 3, GL_RGBA: 4, GL_LUMINANCE: 1, GL_LUMINANCE_ALPHA: 2, GL_BGRA: 4}  # ibid. :368
KEEPS_ALPHA = frozenset((GL_ALPHA, GL_RGBA, GL_LUMINANCE_ALPHA, GL_BGRA, 2, 4))
HAS_ALPHA = frozenset((GL_ALPHA, GL_RGBA, GL_LUMINANCE_ALPHA, GL_BGRA))

_WATCHED = frozenset(("glTexImage2D", "glTexSubImage2D", "glDeleteTextures", "glGetTexLevelParameteriv",
                      "glPixelStorei"))
_MARK = "__nemo_switch__"     # nemo_local_switches.py refuses to patch over a function that carries it
_MODULE_TYPE = type(sys)
_PENDING = [None]             # (data, width, height, pixel_format, decoded) of the last decode, until its upload
_OFF = [False]                # True once the hook has switched itself off: every call runs the game's own way

COUNTERS = (
    "decodes_seen",             # compressed sheets decoded while the hook was on
    "pending_consumed",         # ... matched to the glTexImage2D that followed
    "pending_dropped",          # ... followed by another call first: forgotten, never used
    "pending_mismatch",         # the next glTexImage2D did not carry that decode's picture: treated as plain
    "uploads_seen",             # level-0 glTexImage2D calls seen
    "uploads_hashed",           # ... fingerprinted
    "uploads_matched",          # ... found in the pack
    "replaced_uploads",         # ... sent to the card as the larger replacement
    "replaced_bytes",           # bytes of those replacement pictures
    "fallbacks",                # matched uploads that ran the game's own call instead (see fallback_reasons)
    "skipped_bad_keys",         # uploads of a key already marked bad: the game's own call at once
    "keys_marked_bad",
    "loads",                    # replacement files read from disk
    "load_bytes",               # bytes read from disk
    "cache_hits",               # replacements served from memory
    "cache_evictions",
    "cache_too_big",            # replacements too large to keep
    "skipped_mip_levels",       # the game's own levels above 0 of a replaced sheet, left out
    "level_answers",            # glGetTexLevelParameteriv answered with the size the game believes
    "subimage_calls",           # glTexSubImage2D calls seen
    "subimage_on_replaced",     # ... on a replaced sheet
    "subimage_scaled",          # ... enlarged and written at the scaled place
    "subimage_passed",          # ... handed on unchanged (could not be enlarged; see notes)
    "subimage_skipped_levels",  # ... on a level above 0 of a replaced sheet (the card rebuilds those)
    "respecified",              # replaced sheets given a new level 0 by the game
    "forgotten",                # replaced sheets deleted by the game
    "filters_raised",           # NEMO_ART_TRILINEAR: GL_LINEAR raised to GL_LINEAR_MIPMAP_LINEAR
    "filters_restored",
    "gl_errors_before_swap",    # OpenGL already held an error before a swap (see notes)
    "dumps_written",
    "dump_bytes",               # fingerprinted bytes dumped (the 256 MB cap counts these)
    "dump_bytes_on_disk",
    "dump_skipped_small",
    "dump_skipped_seen",
    "dump_skipped_in_pack",
    "subimage_events_written",
    "internal_errors",
)

# Filled by _install() (lazy imports: nothing of this is loaded while the hook is off)
_C = _U = _I = _P = _sha256 = _zlib = _json = None
_clock = time.perf_counter


class _Doubt(Exception):
    """Something about a replacement is not as the contract says: the game's own picture is used instead."""

    def __init__(self, code, text):
        Exception.__init__(self, text)
        self.code = code


class _Entry(object):
    __slots__ = ("file", "path", "orig", "size", "scale", "channels", "alpha")

    def __init__(self, file, path, orig, size, scale, channels, alpha):
        self.file, self.path, self.orig, self.size = file, path, orig, size
        self.scale, self.channels, self.alpha = scale, channels, alpha


class _Replaced(object):
    """A texture name that holds a replacement now."""
    __slots__ = ("key", "orig", "scale", "levels", "auto_mips", "previous_auto", "raised")

    def __init__(self, key, orig, scale, auto_mips, previous_auto, raised):
        self.key, self.orig, self.scale = key, orig, scale
        self.levels = {0: orig}       # level -> (width, height) as the game uploaded it (it believes these)
        self.auto_mips, self.previous_auto, self.raised = auto_mips, previous_auto, raised


class _Job(object):
    __slots__ = ("texture", "previous", "internal", "width", "height", "fmt", "gltype", "kind", "source",
                 "prefix", "key", "entry", "pixel_format")

    def __init__(self, texture, previous, internal, width, height, fmt, gltype):
        self.texture, self.previous, self.internal = texture, previous, internal
        self.width, self.height, self.fmt, self.gltype = width, height, fmt, gltype
        self.kind = self.source = self.prefix = self.key = self.entry = self.pixel_format = None


class _State(object):
    def __init__(self):
        self.notes = None
        self.reset()

    def reset(self):
        self.installed = False
        self.result = None
        self.noted = set()
        self.note_lines = 0
        self.own_notes = []
        self.replace = False
        self.dump = False
        self.trilinear = False
        self.pack = None
        self.manifest = {}            # key -> _Entry
        self.prefixes = frozenset()   # key without its digest: only uploads with one of these are hashed
        self.rejected = {}            # reason -> manifest entries refused
        self.bad = {}                 # key -> reason, for this session
        self.bad_list = []
        self.bad_files = {}           # path -> reason
        self.cache = {}               # path -> (width, height, channels, pixels); insertion order = use order
        self.cache_bytes = 0
        self.cache_peak = 0
        self.replaced = {}            # texture name -> _Replaced
        self.tracked = {}             # texture name -> (key or None, width, height), dump mode
        self.subimage_keys = {}       # key -> partial updates seen on a replaced sheet
        self.subimage_counts = {}
        self.dumped = set()
        self.dump_folder = None
        self.dump_n = 0
        self.dump_capped = False
        self.dump_failed = False
        self.subimage_lines = 0
        self.event_lines = 0
        self.mip_method = None
        self.generate_mipmap = None
        self.max_size = None
        self.ints = None
        self.undo = []
        self.wrapped = {}
        self.internal_errors = 0
        self.count = dict.fromkeys(COUNTERS, 0)
        self.reasons = {}             # fallback reason code -> count
        self.filters = {}             # GL_TEXTURE_MIN_FILTER at level-0 upload time -> count
        self.load_ms = [0.0, 0.0]     # total, worst
        self.swap_ms = [0.0, 0.0]
        self.hash_ms = [0.0]


S = _State()


# ------------------------------------------------------------------------------------------ small helpers

def _note(text):
    """One plain line into the session notes (bounded). Never raises."""
    try:
        text = str(text)
        if len(S.own_notes) < NOTES_LIMIT:
            S.own_notes.append(text)
        notes = S.notes
        if notes is not None and S.note_lines < NOTES_LIMIT and len(notes) < 400:
            notes.append(text)
            S.note_lines += 1
    except Exception:
        pass


def _note_once(key, text):
    if key not in S.noted:
        S.noted.add(key)
        _note(text)


def _now_text():
    moment = time.time()
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(moment)) + ".%03d" % int((moment % 1) * 1000)


def _short(key):
    return key if key is None or len(key) <= 40 else key[:40] + "..."


def _core_event(detail):
    """An ART line in the measuring core's hitch log, when the core is there (bounded). Never raises."""
    if S.event_lines >= EVENT_LINES_LIMIT:
        return
    try:
        event = getattr(sys.modules.get("nemo_local_fixes"), "_event", None)
        if callable(event):
            S.event_lines += 1
            event("ART", detail)
    except Exception:
        pass


def _switch_off(reason):
    if not _OFF[0]:
        _OFF[0] = True
        _PENDING[0] = None
        _note("art: switched itself off for the rest of the session (%s); every call runs the game's own way "
              "from now on" % reason)
        _core_event("switched off; %s" % reason)


def _internal_error(where, error):
    S.internal_errors += 1
    S.count["internal_errors"] += 1
    _note_once("internal:" + where, "art: unexpected %s while %s; that call ran unchanged (%s)"
               % (type(error).__name__, where, error))
    if S.internal_errors >= INTERNAL_ERROR_LIMIT:
        _switch_off("%d unexpected errors" % S.internal_errors)


def _mark_bad(key, code, text):
    S.reasons[code] = S.reasons.get(code, 0) + 1
    if key is None or key in S.bad:
        return
    S.bad[key] = text
    S.count["keys_marked_bad"] += 1
    if len(S.bad_list) < BAD_KEYS_KEPT:
        S.bad_list.append([key, code, text])
    _note("art: sheet %s stays original for this session: %s" % (_short(key), text))
    _core_event("fallback; key=%s; %s" % (_short(key), text))


# ------------------------------------------------------------------------------------------ keys (contract copy)

def _pvrtc_key(data, width, height, pixel_format):
    """Copy of art_fingerprint.pvrtc_key."""
    bpp = PVRTC_FORMATS[pixel_format][0]
    return 'pvrtc%d:%dx%d:%s' % (bpp, width, height, _sha256(data).hexdigest())


def _raw_key(pixels, width, height, gl_format, gl_type):
    """Copy of art_fingerprint.raw_key."""
    return 'raw:%04x:%04x:%dx%d:%s' % (gl_format, gl_type, width, height, _sha256(pixels).hexdigest())


def _pvrtc_payload_length(width, height, pixel_format):
    """Copy of art_fingerprint.pvrtc_payload_length."""
    bpp = PVRTC_FORMATS[pixel_format][0]
    padded_width = max(width, 16 if bpp == 2 else 8)
    padded_height = max(height, 8)
    return padded_width * padded_height * bpp // 8


def _pvrtc_prefix(width, height, pixel_format):
    """A pvrtc key without ':<digest>' (key = prefix + ':' + digest)."""
    return 'pvrtc%d:%dx%d' % (PVRTC_FORMATS[pixel_format][0], width, height)


def _raw_prefix(width, height, gl_format, gl_type):
    return 'raw:%04x:%04x:%dx%d' % (gl_format, gl_type, width, height)


def _self_test():
    """The same fixed answers as art_fingerprint.self_test()."""
    return {
        'pvrtc_length_8x8_4bpp': _pvrtc_payload_length(8, 8, 0x8c02),
        'pvrtc_length_8x8_2bpp': _pvrtc_payload_length(8, 8, 0x8c03),
        'pvrtc_key_zero32': _pvrtc_key(bytes(32), 8, 8, 0x8c02),
        'raw_key_rgba_2x1': _raw_key(bytes([1, 2, 3, 4, 5, 6, 7, 8]), 2, 1, 0x1908, 0x1401),
    }


# ------------------------------------------------------------------------------------------ the pack

def _pair(value):
    if (type(value) in (list, tuple) and len(value) == 2 and type(value[0]) is int and type(value[1]) is int
            and value[0] > 0 and value[1] > 0):
        return (value[0], value[1])
    return None


def _parse_key(key):
    """(width, height) of a contract key, or _Doubt."""
    if type(key) is not str:
        raise _Doubt("key", "a key is not text")
    parts = key.split(":")
    if len(parts) == 3 and parts[0] in ("pvrtc4", "pvrtc2"):
        size, digest = parts[1], parts[2]
    elif (len(parts) == 5 and parts[0] == "raw" and len(parts[1]) == 4 and len(parts[2]) == 4
          and all(ch in "0123456789abcdef" for ch in parts[1] + parts[2])):
        size, digest = parts[3], parts[4]
    else:
        raise _Doubt("key", "a key is not in the contract's form")
    width, mark, height = size.partition("x")
    if (len(digest) != 64 or any(ch not in "0123456789abcdef" for ch in digest) or mark != "x"
            or not width.isdigit() or not height.isdigit() or not width.isascii() or not height.isascii()
            or int(width) <= 0 or int(height) <= 0):
        raise _Doubt("key", "a key is not in the contract's form")
    return int(width), int(height)


def _entry(root, key, value):
    orig_from_key = _parse_key(key)
    if type(value) is not dict:
        raise _Doubt("entry", "an entry is not an object")
    name = value.get("file")
    if type(name) is not str or not name or "\x00" in name:
        raise _Doubt("file", "an entry names no file")
    if os.path.isabs(name) or os.path.splitdrive(name)[0] or name.startswith(("/", "\\")):
        raise _Doubt("file", "an entry's file is not relative to the pack folder")
    path = os.path.normpath(os.path.join(root, name))
    try:
        inside = os.path.commonpath([root, path]) == root and path != root
    except ValueError:
        inside = False
    if not inside:
        raise _Doubt("file", "an entry's file lies outside the pack folder")
    orig, size = _pair(value.get("orig")), _pair(value.get("size"))
    if orig is None or size is None:
        raise _Doubt("size", "an entry's orig or size is not two positive whole numbers")
    if orig != orig_from_key:
        raise _Doubt("size", "an entry's orig differs from the size in its key")
    scale = size[0] // orig[0]
    if not 1 <= scale <= MAX_SCALE or size != (orig[0] * scale, orig[1] * scale) or max(size) > MAX_SIDE:
        raise _Doubt("size", "an entry's size is not the same whole multiple (1 to %d) of orig both ways"
                     % MAX_SCALE)
    channels = value.get("channels")
    if type(channels) is not int or channels not in (3, 4):
        raise _Doubt("channels", "an entry's channels is not 3 or 4")
    alpha = value.get("alpha", "straight")
    if alpha not in ("straight", "premultiplied", "opaque"):
        raise _Doubt("alpha", "an entry's alpha is not straight, premultiplied or opaque")
    return _Entry(name, path, orig, size, scale, channels, alpha)


def _load_manifest(folder):
    """(root, {key: _Entry}, {reason: count}) or _Doubt."""
    root = os.path.abspath(folder)
    path = os.path.join(root, "manifest.json")
    if not os.path.isfile(path):
        raise _Doubt("manifest", "%s has no manifest.json" % root)
    if os.path.getsize(path) > MANIFEST_LIMIT_BYTES:
        raise _Doubt("manifest", "manifest.json is larger than %d MB" % (MANIFEST_LIMIT_BYTES // MB))
    with open(path, "rb") as handle:
        raw = handle.read(MANIFEST_LIMIT_BYTES + 1)
    try:
        document = _json.loads(raw.decode("utf-8"))
    except ValueError as error:
        raise _Doubt("manifest", "manifest.json is not readable JSON (%s)" % error)
    if type(document) is not dict:
        raise _Doubt("manifest", "manifest.json is not an object")
    if document.get("contract") != CONTRACT:
        raise _Doubt("manifest", "manifest.json is for contract %r; this hook reads %r"
                     % (document.get("contract"), CONTRACT))
    entries = document.get("entries")
    if type(entries) is not dict:
        raise _Doubt("manifest", "manifest.json has no entries object")
    manifest, rejected = {}, {}
    for key, value in entries.items():
        try:
            manifest[key] = _entry(root, key, value)
        except _Doubt as doubt:
            rejected[str(doubt)] = rejected.get(str(doubt), 0) + 1
    return root, manifest, rejected


def _read_art(path, entry):
    """(width, height, channels, pixels, bytes on disk) of one .art file checked as CONTRACT.md section 3 says."""
    name = entry.file
    with open(path, "rb") as handle:
        on_disk = os.fstat(handle.fileno()).st_size
        head = handle.read(HEADER_BYTES)
        if len(head) != HEADER_BYTES:
            raise _Doubt("header", "%s is shorter than its 60-byte header" % name)
        if head[:8] != ART_MAGIC:
            raise _Doubt("header", "%s is not a version-1 .art file" % name)
        width = int.from_bytes(head[8:12], "little")
        height = int.from_bytes(head[12:16], "little")
        channels, compression = head[16], head[17]
        raw_length = int.from_bytes(head[20:28], "little")
        digest = head[28:60]
        if head[18:20] != b"\x00\x00" or channels not in (3, 4) or compression not in (0, 1):
            raise _Doubt("header", "%s has a header this hook does not know (channels %d, compression %d)"
                         % (name, channels, compression))
        if (width, height) != entry.size or channels != entry.channels:
            raise _Doubt("header", "%s holds %dx%d with %d channels; the manifest says %dx%d with %d"
                         % (name, width, height, channels, entry.size[0], entry.size[1], entry.channels))
        if raw_length != width * height * channels or raw_length > FILE_LIMIT_BYTES:
            raise _Doubt("length", "%s gives a raw length of %d, not width x height x channels" % (name, raw_length))
        if compression == 0:
            if on_disk != HEADER_BYTES + raw_length:
                raise _Doubt("length", "%s is %d bytes, not 60 + %d" % (name, on_disk, raw_length))
            pixels = handle.read(raw_length + 1)
            if len(pixels) != raw_length:
                raise _Doubt("length", "%s held %d pixel bytes, not %d" % (name, len(pixels), raw_length))
        else:
            limit = raw_length + raw_length // 64 + 4096      # far above what zlib can ever add
            if on_disk - HEADER_BYTES > limit:
                raise _Doubt("length", "%s is larger than any packing of %d bytes" % (name, raw_length))
            packed = handle.read(limit + 1)
            try:
                inflater = _zlib.decompressobj()
                pixels = inflater.decompress(packed, raw_length + 1)
                complete = (len(pixels) == raw_length and inflater.eof and not inflater.unconsumed_tail
                            and not inflater.unused_data)
            except _zlib.error as error:
                raise _Doubt("length", "%s: the packed pixels are damaged (%s)" % (name, error))
            del packed
            if not complete:
                raise _Doubt("length", "%s: the packed pixels do not unpack to exactly %d bytes" % (name, raw_length))
    if _sha256(pixels).digest() != digest:
        raise _Doubt("sha256", "%s: the SHA-256 of the pixels differs from the header" % name)
    return width, height, channels, pixels, on_disk


def _replacement(entry):
    """(width, height, channels, pixels) from memory or from disk; _Doubt when anything is off."""
    path = entry.path
    cached = S.cache.pop(path, None)
    if cached is not None:
        S.cache[path] = cached                   # now the most recently used
        S.count["cache_hits"] += 1
        if (cached[0], cached[1]) != entry.size or cached[2] != entry.channels:
            raise _Doubt("header", "%s holds %dx%d with %d channels; the manifest says %dx%d with %d"
                         % (entry.file, cached[0], cached[1], cached[2], entry.size[0], entry.size[1],
                            entry.channels))
        return cached
    reason = S.bad_files.get(path)
    if reason is not None:
        raise reason
    started = _clock()
    try:
        width, height, channels, pixels, on_disk = _read_art(path, entry)
    except _Doubt as doubt:
        S.bad_files[path] = doubt
        raise
    except OSError as error:
        doubt = _Doubt("file", "%s could not be read (%s)" % (entry.file, error.strerror or type(error).__name__))
        S.bad_files[path] = doubt
        raise doubt
    spent = (_clock() - started) * 1000.0
    S.count["loads"] += 1
    S.count["load_bytes"] += on_disk
    S.load_ms[0] += spent
    if spent > S.load_ms[1]:
        S.load_ms[1] = spent
    if spent > SLOW_LOAD_MS:
        _core_event("load_ms=%.1f; file=%s; bytes_on_disk=%d" % (spent, entry.file, on_disk))
    value = (width, height, channels, pixels)
    if len(pixels) <= CACHE_ENTRY_LIMIT_BYTES:
        S.cache[path] = value
        S.cache_bytes += len(pixels)
        while S.cache_bytes > CACHE_LIMIT_BYTES and S.cache:
            oldest = next(iter(S.cache))
            S.cache_bytes -= len(S.cache.pop(oldest)[3])
            S.count["cache_evictions"] += 1
        if S.cache_bytes > S.cache_peak:
            S.cache_peak = S.cache_bytes
    else:
        S.count["cache_too_big"] += 1
    return value


# ------------------------------------------------------------------------------------------ GL helpers

def _bound_texture(gl):
    """The texture name bound to GL_TEXTURE_2D of the active unit, read through the raw entry point."""
    try:
        ints = S.ints
        ints[0] = -1
        gl.function("glGetIntegerv", None, _U, _P)(GL_TEXTURE_BINDING_2D, ints)
        value = ints[0]
        return value if value >= 0 else None
    except Exception as error:
        _internal_error("reading the bound texture", error)
        return None


def _integer(gl, pname):
    ints = S.ints
    ints[0] = 0
    gl.function("glGetIntegerv", None, _U, _P)(pname, ints)
    return ints[0]


def _texture_parameter(gl, pname):
    ints = S.ints
    ints[0] = 0
    gl.function("glGetTexParameteriv", None, _U, _U, _P)(GL_TEXTURE_2D, pname, ints)
    return ints[0]


def _level_size(gl, level):
    get = gl.function("glGetTexLevelParameteriv", None, _U, _I, _U, _P)
    ints = S.ints
    ints[0] = ints[1] = -1
    get(GL_TEXTURE_2D, level, GL_TEXTURE_WIDTH, ints)
    width = ints[0]
    get(GL_TEXTURE_2D, level, GL_TEXTURE_HEIGHT, ints)
    return width, ints[0]


def _drain(gl):
    """Read glGetError until it is empty; the codes found (an empty list when there were none)."""
    get_error = gl.function("glGetError", _U)
    found = []
    for _ in range(16):
        code = get_error()
        if not code:
            break
        found.append(code)
    return found


def _mip_method(gl):
    """'glGenerateMipmap' (or its EXT name) when the context has it, else 'GL_GENERATE_MIPMAP'. Once a session."""
    if S.mip_method is None:
        method, function = "GL_GENERATE_MIPMAP", None
        try:
            version = str((getattr(gl, "info", None) or {}).get("version", ""))
            head = version.split(".")[0]
            major = int(head) if head.isdigit() else 0
            extensions = getattr(gl, "extensions", None) or ()
            name = None
            if major >= 3 or "GL_ARB_framebuffer_object" in extensions:
                name = "glGenerateMipmap"
            elif "GL_EXT_framebuffer_object" in extensions:
                name = "glGenerateMipmapEXT"
            if name is not None:
                function = gl.function(name, None, _U)
                method = name
        except Exception as error:
            method, function = "GL_GENERATE_MIPMAP", None
            _note("art: the card's own mipmap call could not be used (%s: %s); the texture setting is used"
                  % (type(error).__name__, error))
        S.mip_method, S.generate_mipmap = method, function
    return S.mip_method


def _max_size(gl):
    if S.max_size is None:
        try:
            value = _integer(gl, GL_MAX_TEXTURE_SIZE)
        except Exception:
            value = 0
        S.max_size = value if 64 <= value <= 65536 else 4096
    return S.max_size


def _raw_pixels(data):
    """The bytes a plain upload hands over, without the zero byte create_string_buffer appends; or None."""
    if data is None:
        return None
    if type(data) is bytes:
        return data
    if isinstance(data, _C.Array) and getattr(data, "_type_", None) is _C.c_char:
        view = memoryview(data)
        return view[:len(view) - 1] if len(view) else None
    return None


def _write_integer(destination, value):
    """Write one GLint where glGetTexLevelParameteriv would. True when it was possible."""
    C = _C
    target = getattr(destination, "_obj", None)          # C.byref(...) as graphics_platform.py:337 passes it
    if target is None:
        target = destination
    if isinstance(target, (C.c_int, C.c_uint)):
        target.value = value
        return True
    if isinstance(target, C.Array) and len(target) >= 1 and target._type_ in (C.c_int, C.c_uint):
        target[0] = value
        return True
    return False


# ------------------------------------------------------------------------------------------ decode wrapper

def _make_decode(inner):
    pending = _PENDING
    off = _OFF
    formats = PVRTC_FORMATS

    def decode(data, width, height, pixel_format):
        pending[0] = None
        result = inner(data, width, height, pixel_format)
        if not off[0]:
            try:
                if (type(result) is bytes and type(data) is bytes and type(width) is int and type(height) is int
                        and type(pixel_format) is int and pixel_format in formats):
                    pending[0] = (data, width, height, pixel_format, result)
                    S.count["decodes_seen"] += 1
            except Exception:
                pending[0] = None
        return result

    setattr(decode, _MARK, "NEMO_ART")
    decode.__wrapped__ = inner
    return decode


# ------------------------------------------------------------------------------------------ checked wrapper

def _make_checked(inner):
    watched = _WATCHED
    pending = _PENDING
    off = _OFF

    def checked(self, name, result, types, values):
        if name in watched:
            if not off[0]:
                ran = [0, None]
                try:
                    return _watched_call(inner, self, name, result, types, values, ran)
                except Exception as error:
                    if ran[0] == 1:          # the game's own call raised: its error, unchanged
                        raise
                    _internal_error("handling %s" % name, error)
                    if ran[0] == 2:          # the game's own call had already run: its value
                        return ran[1]
                    return inner(self, name, result, types, values)
        elif pending[0] is not None:
            pending[0] = None
            S.count["pending_dropped"] += 1
        return inner(self, name, result, types, values)

    setattr(checked, _MARK, "NEMO_ART")
    checked.__wrapped__ = inner
    return checked


def _game(inner, gl, name, result, types, values, ran):
    """The game's own call with its own values; `ran` tells the guard in checked() whether it ran."""
    ran[0] = 1
    value = inner(gl, name, result, types, values)
    ran[0], ran[1] = 2, value
    return value


def _watched_call(inner, gl, name, result, types, values, ran):
    if name == "glPixelStorei":                  # sits between a decode and its upload (graphics_platform.py:348)
        return _game(inner, gl, name, result, types, values, ran)
    pending = _PENDING[0]
    _PENDING[0] = None
    if name == "glTexImage2D":
        return _tex_image(inner, gl, result, types, values, pending, ran)
    if pending is not None:
        S.count["pending_dropped"] += 1
    if name == "glTexSubImage2D":
        return _tex_sub_image(inner, gl, result, types, values, ran)
    if name == "glDeleteTextures":
        return _delete_textures(inner, gl, result, types, values, ran)
    return _level_query(inner, gl, result, types, values, ran)


# ---- glTexImage2D

def _pending_matches(pending, values):
    data, width, height, pixel_format, decoded = pending
    target, level, internal, w, h, border, fmt, gltype, buffer = values
    if (w, h) != (width, height) or border != 0 or fmt != GL_RGBA or gltype != GL_UNSIGNED_BYTE:
        return False
    if type(level) is not int or not 0 <= level <= 14:
        return False
    if internal != (GL_RGB if pixel_format in (0x8c00, 0x8c01) else GL_RGBA):     # graphics_platform.py:351
        return False
    size = len(decoded)
    pixels = _raw_pixels(buffer)
    if size != width * height * 4 or pixels is None or len(pixels) != size:
        return False
    for start in (0, max(0, size // 2 - 32), max(0, size - 64)):
        if bytes(pixels[start:start + 64]) != decoded[start:start + 64]:
            return False
    return True


def _plan_tex_image(gl, values, pending):
    """None (nothing to do), ('skip', None), ('pass', job) or ('swap', job). Changes no GL state."""
    if type(values) not in (tuple, list) or len(values) != 9:
        _note_once("args-teximage", "art: a glTexImage2D call had unexpected arguments; it ran unchanged")
        return None
    target, level, internal, width, height, border, fmt, gltype, data = values
    if (target != GL_TEXTURE_2D or type(level) is not int or type(width) is not int or type(height) is not int
            or width <= 0 or height <= 0):
        return None
    texture = _bound_texture(gl)
    previous = S.replaced.get(texture) if texture is not None else None
    if level != 0:
        if previous is not None:
            previous.levels[level] = (width, height)
            S.count["skipped_mip_levels"] += 1
            return ("skip", None)
        return None
    S.count["uploads_seen"] += 1
    try:
        found = _texture_parameter(gl, GL_TEXTURE_MIN_FILTER)
        if found in S.filters or len(S.filters) < 16:
            S.filters[found] = S.filters.get(found, 0) + 1
    except Exception as error:
        _internal_error("reading a sheet's filter", error)
    job = _Job(texture, previous, internal, width, height, fmt, gltype)
    if pending is not None:
        if _pending_matches(pending, values):
            S.count["pending_consumed"] += 1
            job.kind, job.source, job.pixel_format = "pvrtc", pending[0], pending[3]
            job.prefix = _pvrtc_prefix(width, height, pending[3])
        else:
            S.count["pending_mismatch"] += 1
    if job.kind is None:
        pixels = _raw_pixels(data)
        if pixels is not None and type(fmt) is int and type(gltype) is int and fmt >= 0 and gltype >= 0:
            job.kind, job.source = "raw", pixels
            job.prefix = _raw_prefix(width, height, fmt, gltype)
    if job.kind is None:
        return ("pass", job)
    candidate = S.replace and job.prefix in S.prefixes
    if candidate or S.dump:
        started = _clock()
        job.key = job.prefix + ":" + _sha256(job.source).hexdigest()
        S.hash_ms[0] += (_clock() - started) * 1000.0
        S.count["uploads_hashed"] += 1
    if candidate and job.key in S.manifest:
        S.count["uploads_matched"] += 1
        if job.key in S.bad:
            S.count["skipped_bad_keys"] += 1
            return ("pass", job)
        if texture is None:
            _mark_bad(job.key, "binding", "the texture it goes to could not be read")
            return ("pass", job)
        job.entry = S.manifest[job.key]
        return ("swap", job)
    return ("pass", job)


def _tex_image(inner, gl, result, types, values, pending, ran):
    try:
        plan = _plan_tex_image(gl, values, pending)
    except Exception as error:
        _internal_error("looking at a glTexImage2D call", error)
        plan = None
    if plan is None:
        return _game(inner, gl, "glTexImage2D", result, types, values, ran)
    action, job = plan
    if action == "skip":
        return None          # what the original returns for glTexImage2D (its result type is None)
    if job.previous is not None:
        _forget_replaced(gl, job.texture, job.previous, True)
    if action == "swap":
        started = _clock()
        failure = _swap(inner, gl, types, values, job)
        spent = (_clock() - started) * 1000.0
        S.swap_ms[0] += spent
        if spent > S.swap_ms[1]:
            S.swap_ms[1] = spent
        if failure is None:
            _after_upload(job)
            return None
        code, text, bad = failure
        if bad:
            _mark_bad(job.key, code, text)
        else:
            S.reasons[code] = S.reasons.get(code, 0) + 1
        S.count["fallbacks"] += 1
    value = _game(inner, gl, "glTexImage2D", result, types, values, ran)
    _after_upload(job)
    return value


def _swap(inner, gl, types, values, job):
    """None when the replacement is on the card; else (code, text, mark the key bad). Never raises."""
    try:
        entry = job.entry
        try:
            width2, height2, channels, pixels = _replacement(entry)
        except _Doubt as doubt:
            return (doubt.code, str(doubt), True)
        if (width2, height2) != (job.width * entry.scale, job.height * entry.scale):
            return ("size", "the replacement is %dx%d, not %d times %dx%d"
                    % (width2, height2, entry.scale, job.width, job.height), True)
        if channels == 3 and entry.alpha != "opaque" and job.internal in KEEPS_ALPHA:
            has_alpha = (PVRTC_FORMATS[job.pixel_format][1] if job.kind == "pvrtc" else job.fmt in HAS_ALPHA)
            if has_alpha:
                return ("alpha", "the replacement has no alpha channel and the game's picture has one", True)
        limit = _max_size(gl)
        if width2 > limit or height2 > limit:
            return ("max-size", "the card takes at most %d pixels a side" % limit, True)
        return _upload(inner, gl, types, values, job, width2, height2, channels, pixels)
    except Exception as error:
        _internal_error("swapping a sheet", error)
        try:
            _drain(gl)
        except Exception:
            pass
        return ("internal", "unexpected %s" % type(error).__name__, True)


def _upload(inner, gl, types, values, job, width2, height2, channels, pixels):
    early = _drain(gl)
    if early:
        S.count["gl_errors_before_swap"] += 1
        _note_once("early-error", "art: OpenGL already held error %s before a swap (the game's own); that sheet "
                   "stayed original and the error was cleared by the check" % ", ".join("%#x" % c for c in early))
        return ("gl-error-before", "OpenGL already held an error", False)
    function = gl.function
    set_parameter = function("glTexParameteri", None, _U, _U, _I)
    pixel_store = function("glPixelStorei", None, _U, _I)
    alignment = _integer(gl, GL_UNPACK_ALIGNMENT)
    if alignment not in (1, 2, 4, 8):
        alignment = 4
    _mip_method(gl)
    auto = S.generate_mipmap is None
    previous_auto = None
    if auto:
        previous_auto = _texture_parameter(gl, GL_GENERATE_MIPMAP)
        set_parameter(GL_TEXTURE_2D, GL_GENERATE_MIPMAP, 1)
    transfer = GL_RGBA if channels == 4 else GL_RGB
    failure = None
    pixel_store(GL_UNPACK_ALIGNMENT, 1)
    try:
        try:
            inner(gl, "glTexImage2D", None, types,
                  (GL_TEXTURE_2D, 0, job.internal, width2, height2, 0, transfer, GL_UNSIGNED_BYTE, pixels))
        except Exception as error:       # check_each_call on: the original raises on a GL error
            failure = "the upload raised %s: %s" % (type(error).__name__, error)
        if failure is None and not auto:
            S.generate_mipmap(GL_TEXTURE_2D)
    finally:
        pixel_store(GL_UNPACK_ALIGNMENT, alignment)
    errors = _drain(gl)
    if failure is None and errors:
        failure = "OpenGL error %s" % ", ".join("%#x" % code for code in errors)
    if failure is None:
        size = _level_size(gl, 0)
        if size != (width2, height2):
            failure = "level 0 is %dx%d after the upload, not %dx%d" % (size[0], size[1], width2, height2)
    if failure is not None:
        if auto and previous_auto is not None:
            set_parameter(GL_TEXTURE_2D, GL_GENERATE_MIPMAP, previous_auto)
        _drain(gl)
        return ("gl-error", failure, True)
    raised = False
    if S.trilinear and _texture_parameter(gl, GL_TEXTURE_MIN_FILTER) == GL_LINEAR:
        set_parameter(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR_MIPMAP_LINEAR)
        if _drain(gl):
            set_parameter(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR)
            _drain(gl)
        else:
            raised = True
            S.count["filters_raised"] += 1
    S.replaced[job.texture] = _Replaced(job.key, (job.width, job.height), job.width and width2 // job.width,
                                        auto, previous_auto, raised)
    S.count["replaced_uploads"] += 1
    S.count["replaced_bytes"] += len(pixels)
    return None


def _forget_replaced(gl, texture, info, respecified):
    """A replaced name is deleted (respecified False) or gets a new level 0 (True; put our settings back first)."""
    S.replaced.pop(texture, None)
    if not respecified:
        S.count["forgotten"] += 1
        return
    S.count["respecified"] += 1
    try:
        if info.raised or (info.auto_mips and info.previous_auto is not None):
            set_parameter = gl.function("glTexParameteri", None, _U, _U, _I)
            if info.raised and _texture_parameter(gl, GL_TEXTURE_MIN_FILTER) == GL_LINEAR_MIPMAP_LINEAR:
                set_parameter(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR)
                S.count["filters_restored"] += 1
            if info.auto_mips and info.previous_auto is not None:
                set_parameter(GL_TEXTURE_2D, GL_GENERATE_MIPMAP, info.previous_auto)
            _drain(gl)
    except Exception as error:
        _internal_error("putting a sheet's settings back", error)


def _after_upload(job):
    """Dump mode: remember which key a texture name holds, and write the picture once. Never raises."""
    if job is None or not S.dump:
        return
    try:
        if job.texture is not None:
            tracked = S.tracked
            if len(tracked) >= TRACKED_LIMIT and job.texture not in tracked:
                for name in list(tracked)[:TRACKED_LIMIT // 2]:
                    del tracked[name]
            tracked[job.texture] = (job.key, job.width, job.height)
        if job.key is None:
            return
        if job.key in S.manifest:
            S.count["dump_skipped_in_pack"] += 1
        elif job.width < DUMP_MIN_SIDE or job.height < DUMP_MIN_SIDE:
            S.count["dump_skipped_small"] += 1
        elif job.key in S.dumped:
            S.count["dump_skipped_seen"] += 1
        else:
            _dump(job)
    except Exception as error:
        _internal_error("dumping a picture", error)


# ---- dump mode

def _reports_folder():
    folder = getattr(getattr(sys.modules.get("nemo_local_fixes"), "RUN", None), "folder", None)
    if folder:
        return folder
    import desktop_paths
    return os.path.join(os.fspath(desktop_paths.desktop_directory()), "reports")


def _dump_folder():
    if S.dump_folder is None:
        stamp = getattr(getattr(sys.modules.get("nemo_local_fixes"), "RUN", None), "stamp", None)
        if not stamp or type(stamp) is not str:
            stamp = time.strftime("%Y%m%d-%H%M%S")
        folder = os.path.join(_reports_folder(), "art-dump_%s" % stamp)
        os.makedirs(folder, exist_ok=True)
        S.dump_folder = folder
    return S.dump_folder


def _index_line(record):
    with open(os.path.join(_dump_folder(), "index.jsonl"), "a", encoding="utf-8") as handle:
        handle.write(_json.dumps(record) + "\n")


def _dump(job):
    if S.dump_failed or S.dump_capped:
        return
    size = len(job.source)
    if S.count["dump_bytes"] + size > DUMP_LIMIT_BYTES:
        S.dump_capped = True
        _note("art: the dump reached its limit of %d MB; later pictures were not written" % (DUMP_LIMIT_BYTES // MB))
        try:
            _index_line({"event": "cap", "limit_bytes": DUMP_LIMIT_BYTES, "dumped_bytes": S.count["dump_bytes"],
                         "time": _now_text()})
        except Exception as error:
            S.dump_failed = True
            _note("art: the dump stopped: %s: %s" % (type(error).__name__, error))
        return
    try:
        folder = _dump_folder()
        number = S.dump_n + 1
        record = {"n": number, "key": job.key, "kind": job.kind, "width": job.width, "height": job.height,
                  "level": 0}
        if job.kind == "pvrtc":
            record["pixel_format"] = job.pixel_format
        else:
            record["gl_format"] = job.fmt
            record["gl_type"] = job.gltype
        record["internal_format"] = job.internal
        record["time"] = _now_text()
        record["bytes"] = size
        packed = _zlib.compress(job.source, 1)
        with open(os.path.join(folder, "%d.bin" % number), "wb") as handle:
            handle.write(packed)
        with open(os.path.join(folder, "%d.json" % number), "w", encoding="utf-8") as handle:
            handle.write(_json.dumps(record) + "\n")
        _index_line(record)
        S.dump_n = number
        S.dumped.add(job.key)
        S.count["dumps_written"] += 1
        S.count["dump_bytes"] += size
        S.count["dump_bytes_on_disk"] += len(packed)
    except Exception as error:
        S.dump_failed = True
        _note("art: the dump stopped: %s: %s" % (type(error).__name__, error))


def _subimage_event(texture, info, values):
    if S.dump_failed or S.subimage_lines >= SUBIMAGE_LINES_LIMIT:
        return
    tracked = S.tracked.get(texture) if texture is not None else None
    key = info.key if info is not None else (tracked[0] if tracked is not None else None)
    counter = key if key is not None else "texture %s" % texture
    number = S.subimage_counts.get(counter, 0) + 1
    if counter in S.subimage_counts or len(S.subimage_counts) < TRACKED_LIMIT:
        S.subimage_counts[counter] = number
    target, level, x, y, width, height, fmt, gltype, data = values
    line = {"event": "subimage", "key": key, "count": number, "time": _now_text(), "level": level, "x": x, "y": y,
            "width": width, "height": height, "gl_format": fmt, "gl_type": gltype, "replaced": info is not None}
    if tracked is not None:
        line["texture_size"] = [tracked[1], tracked[2]]
    try:
        _index_line(line)
        S.subimage_lines += 1
        S.count["subimage_events_written"] += 1
    except Exception as error:
        S.dump_failed = True
        _note("art: the dump stopped: %s: %s" % (type(error).__name__, error))


# ---- glTexSubImage2D

def _enlarge(pixels, width, height, size, stride, scale):
    """Each pixel of a width x height picture (rows `stride` bytes apart) as a scale x scale block; tight rows."""
    row = width * size
    if stride == row:
        tight = bytes(pixels[:row * height])
    else:
        tight = b"".join(bytes(pixels[y * stride:y * stride + row]) for y in range(height))
    step = size * scale
    wide = bytearray(len(tight) * scale)
    for channel in range(size):
        source = tight[channel::size]
        for copy in range(scale):
            wide[copy * size + channel::step] = source
    line = row * scale
    return b"".join(bytes(wide[y * line:(y + 1) * line]) * scale for y in range(height))


def _scaled_sub_image(inner, gl, types, values, info):
    """None when the enlarged update is in place; else a short reason. Never raises."""
    try:
        target, level, x, y, width, height, fmt, gltype, data = values
        scale = info.scale
        full_width, full_height = info.orig
        if not all(type(value) is int for value in (x, y, width, height, fmt, gltype)):
            return "unexpected argument types"
        if x < 0 or y < 0 or width <= 0 or height <= 0 or x + width > full_width or y + height > full_height:
            return "the update does not lie inside the sheet"
        if gltype == GL_UNSIGNED_BYTE and fmt in CHANNELS:
            size = CHANNELS[fmt]
        elif gltype in PACKED_16 and fmt in CHANNELS:
            size = 2
        else:
            return "a pixel format this hook does not enlarge"
        pixels = _raw_pixels(data)
        if pixels is None:
            return "no pixel data"
        if width * height * size * scale * scale > SUBIMAGE_LIMIT_BYTES:
            return "the enlarged update would be larger than %d MB" % (SUBIMAGE_LIMIT_BYTES // MB)
        alignment = _integer(gl, GL_UNPACK_ALIGNMENT)
        if alignment not in (1, 2, 4, 8):
            return "unpack alignment %r" % alignment
        row = width * size
        stride = (row + alignment - 1) // alignment * alignment
        if len(pixels) < stride * (height - 1) + row:
            return "the update holds fewer bytes than its size needs"
        enlarged = _enlarge(pixels, width, height, size, stride, scale)
        early = _drain(gl)
        if early:
            S.count["gl_errors_before_swap"] += 1
            return "OpenGL already held error %s" % ", ".join("%#x" % code for code in early)
        pixel_store = gl.function("glPixelStorei", None, _U, _I)
        failure = None
        pixel_store(GL_UNPACK_ALIGNMENT, 1)
        try:
            try:
                inner(gl, "glTexSubImage2D", None, types,
                      (target, 0, x * scale, y * scale, width * scale, height * scale, fmt, gltype, enlarged))
            except Exception as error:
                failure = "the update raised %s" % type(error).__name__
            if failure is None and not info.auto_mips and S.generate_mipmap is not None:
                S.generate_mipmap(GL_TEXTURE_2D)
        finally:
            pixel_store(GL_UNPACK_ALIGNMENT, alignment)
        errors = _drain(gl)
        if failure is None and errors:
            failure = "OpenGL error %s" % ", ".join("%#x" % code for code in errors)
        return failure
    except Exception as error:
        _internal_error("enlarging a partial update", error)
        try:
            _drain(gl)
        except Exception:
            pass
        return "unexpected %s" % type(error).__name__


def _tex_sub_image(inner, gl, result, types, values, ran):
    S.count["subimage_calls"] += 1
    if not S.replaced and not S.dump:
        return _game(inner, gl, "glTexSubImage2D", result, types, values, ran)
    info = None
    try:
        if type(values) in (tuple, list) and len(values) == 9 and values[0] == GL_TEXTURE_2D:
            texture = _bound_texture(gl)
            info = S.replaced.get(texture) if texture is not None else None
            if S.dump:
                _subimage_event(texture, info, values)
    except Exception as error:
        _internal_error("looking at a glTexSubImage2D call", error)
        info = None
    if info is None:
        return _game(inner, gl, "glTexSubImage2D", result, types, values, ran)
    S.count["subimage_on_replaced"] += 1
    if info.key in S.subimage_keys or len(S.subimage_keys) < BAD_KEYS_KEPT:
        S.subimage_keys[info.key] = S.subimage_keys.get(info.key, 0) + 1
    if values[1] != 0:
        S.count["subimage_skipped_levels"] += 1
        return None
    failure = _scaled_sub_image(inner, gl, types, values, info)
    if failure is None:
        S.count["subimage_scaled"] += 1
        return None
    S.count["subimage_passed"] += 1
    _note_once("subimage:" + failure, "art: a partial update of a replaced sheet could not be enlarged (%s); "
               "it ran unchanged" % failure)
    return _game(inner, gl, "glTexSubImage2D", result, types, values, ran)


# ---- glDeleteTextures and glGetTexLevelParameteriv

def _delete_textures(inner, gl, result, types, values, ran):
    names = ()
    if S.replaced or S.tracked:
        try:
            count, array = values
            if isinstance(array, _C.Array) and type(count) is int:
                names = [int(array[index]) for index in range(max(0, min(count, len(array))))]
            else:
                _switch_off("the names of deleted textures could not be read")
        except Exception as error:
            _internal_error("reading the names of deleted textures", error)
            _switch_off("the names of deleted textures could not be read")
    try:
        return _game(inner, gl, "glDeleteTextures", result, types, values, ran)
    finally:
        for name in names:
            info = S.replaced.get(name)
            if info is not None:
                _forget_replaced(gl, name, info, False)
            S.tracked.pop(name, None)


def _level_query(inner, gl, result, types, values, ran):
    if S.replaced:
        try:
            target, level, pname, destination = values
            if target == GL_TEXTURE_2D and pname in (GL_TEXTURE_WIDTH, GL_TEXTURE_HEIGHT) and type(level) is int:
                texture = _bound_texture(gl)
                info = S.replaced.get(texture) if texture is not None else None
                if info is not None:
                    size = info.levels.get(level)
                    answer = 0 if size is None else size[0 if pname == GL_TEXTURE_WIDTH else 1]
                    if _write_integer(destination, answer):
                        S.count["level_answers"] += 1
                        return None
                    _note_once("level-answer", "art: a size question about a replaced sheet came with an "
                               "unexpected argument type; the card's real size was given")
        except Exception as error:
            _internal_error("answering a size question", error)
    return _game(inner, gl, "glGetTexLevelParameteriv", result, types, values, ran)


# ------------------------------------------------------------------------------------------ install / report

def _describe(function):
    mark = getattr(function, _MARK, None)
    if mark:
        return "the %s patch" % mark
    if getattr(function, "_nemo_measure", None):
        return "the measuring timer %r (the timers should be put on after this hook)" % function._nemo_measure
    return "the game's own function"


def _rebind_everywhere(old, new):
    """Point every other module-level name that still holds `old` at `new` (as nemo_local_switches.py does)."""
    count = 0
    for module_name, module in list(sys.modules.items()):
        if type(module) is not _MODULE_TYPE or module_name.startswith("nemo_local"):
            continue
        namespace = module.__dict__
        for key, value in list(namespace.items()):
            if value is old and type(key) is str and not key.startswith("_"):
                namespace[key] = new
                S.undo.append(("item", namespace, key, old, new))
                count += 1
    return count


def _install(replace_wanted, dump_wanted):
    global _C, _U, _I, _P, _sha256, _zlib, _json
    import json
    _json = json
    notes = S.notes
    S.reset()
    S.notes = notes
    _OFF[0] = False
    _PENDING[0] = None
    folder = os.environ.get("NEMO_ART_PACK")
    if folder:
        try:
            root, manifest, rejected = _load_manifest(folder)
            S.pack, S.manifest, S.rejected = root, manifest, rejected
            S.prefixes = frozenset(key.rpartition(":")[0] for key in manifest)
            pack_text = "%d sheet(s) from %s" % (len(manifest), root)
            if rejected:
                pack_text += ", %d entr(ies) refused: %s" % (sum(rejected.values()),
                                                             "; ".join(sorted(rejected)[:3]))
        except _Doubt as doubt:
            pack_text = "pack not used: %s" % doubt
        except Exception as error:
            pack_text = "pack not used: %s: %s" % (type(error).__name__, error)
    else:
        pack_text = "pack not used: NEMO_ART_PACK is not set"
    S.replace = replace_wanted and bool(S.manifest)
    S.dump = dump_wanted
    S.trilinear = S.replace and os.environ.get("NEMO_ART_TRILINEAR") == "1"
    if not S.replace and not S.dump:
        _note("art: off, nothing patched (replacement wanted but %s; dump not wanted)" % pack_text)
        S.result = {"installed": False, "NEMO_ART": False, "NEMO_ART_DUMP": False, "pack": pack_text}
        return dict(S.result)
    import ctypes
    import zlib
    try:
        from hashlib import sha256
    except ImportError:          # a packaged program may lack hashlib.py; the built-in module is enough
        from _sha2 import sha256
    _C, _U, _I, _P = ctypes, ctypes.c_uint, ctypes.c_int, ctypes.c_void_p
    _sha256, _zlib = sha256, zlib
    import pvrtc_texture
    import desktop_gl
    owner = desktop_gl.__dict__.get("DesktopGL")
    decode_now = pvrtc_texture.__dict__.get("decode")
    checked_now = owner.__dict__.get("checked") if isinstance(owner, type) else None
    if not callable(decode_now) or getattr(decode_now, _MARK, None) == "NEMO_ART":
        raise RuntimeError("pvrtc_texture.decode is missing or already wrapped by this hook")
    if getattr(checked_now, "__code__", None) is None or getattr(checked_now, _MARK, None) == "NEMO_ART":
        raise RuntimeError("DesktopGL.checked is missing, not a plain function, or already wrapped by this hook")
    S.ints = (ctypes.c_int * 4)()
    try:
        new_decode = _make_decode(decode_now)
        setattr(pvrtc_texture, "decode", new_decode)
        S.undo.append(("attr", pvrtc_texture, "decode", decode_now, new_decode))
        rebound = _rebind_everywhere(decode_now, new_decode)
        new_checked = _make_checked(checked_now)
        setattr(owner, "checked", new_checked)
        S.undo.append(("attr", owner, "checked", checked_now, new_checked))
    except Exception:
        _undo()
        raise
    S.wrapped = {"decode": _describe(decode_now), "checked": _describe(checked_now)}
    S.installed = True
    _note("art: on (replacement %s: %s; dump %s; trilinear %s); pvrtc_texture.decode wraps %s, DesktopGL.checked "
          "wraps %s; %d other holder(s) of decode rebound"
          % ("on" if S.replace else "off", pack_text, "on" if S.dump else "off", "on" if S.trilinear else "off",
             S.wrapped["decode"], S.wrapped["checked"], rebound))
    S.result = {"installed": True, "NEMO_ART": S.replace, "NEMO_ART_DUMP": S.dump,
                "NEMO_ART_TRILINEAR": S.trilinear, "pack": pack_text, "entries": len(S.manifest)}
    return dict(S.result)


def apply(notes=None):
    """Switch the hook on when NEMO_ART or NEMO_ART_DUMP is exactly '1'. Returns a dict of what it did; one plain
    line goes into `notes`. Never raises."""
    try:
        if notes is not None:
            S.notes = notes
        replace_wanted = os.environ.get("NEMO_ART") == "1"
        dump_wanted = os.environ.get("NEMO_ART_DUMP") == "1"
        if not replace_wanted and not dump_wanted:
            _note("art: off (NEMO_ART and NEMO_ART_DUMP are not exactly '1'); nothing patched")
            return {"installed": False, "NEMO_ART": False, "NEMO_ART_DUMP": False}
        if S.installed:
            _note("art: on (already installed by an earlier call)")
            return dict(S.result)
        return _install(replace_wanted, dump_wanted)
    except Exception as error:
        try:
            _undo()
            S.installed = False
        except Exception:
            pass
        _note("art: could not be switched on; the game runs unchanged (%s: %s)" % (type(error).__name__, error))
        return {"installed": False, "NEMO_ART": False, "NEMO_ART_DUMP": False,
                "error": "%s: %s" % (type(error).__name__, error)}


def _undo():
    """Put back every replaced object that still holds our wrapper. True when all of them did."""
    clean = True
    for kind, owner, name, old, new in reversed(S.undo):
        try:
            current = owner.__dict__.get(name) if kind == "attr" else owner.get(name)
            if current is new:
                if kind == "attr":
                    setattr(owner, name, old)
                else:
                    owner[name] = old
            else:
                clean = False
        except Exception:
            clean = False
    S.undo = []
    return clean


def uninstall():
    """Offline tests: put the original functions back and forget everything. True when all were put back; when
    something has been wrapped over this hook since, that wrapper keeps calling it and it passes every call on.
    Never raises."""
    try:
        clean = _undo()
        notes = S.notes
        S.reset()
        S.notes = notes
        _PENDING[0] = None
        _OFF[0] = not clean
        return clean
    except Exception:
        _OFF[0] = True
        return False


def summary():
    """The 'art' entry of the session report: plain JSON values only. Never raises."""
    try:
        loads = max(1, S.count["loads"])
        return {
            "version": VERSION,
            "contract": CONTRACT,
            "on": bool(S.installed and not _OFF[0]),
            "switched_off": bool(_OFF[0]),
            "replace": S.replace,
            "dump": S.dump,
            "trilinear": S.trilinear,
            "pack": S.pack,
            "pack_entries": len(S.manifest),
            "pack_entries_refused": sum(S.rejected.values()),
            "pack_refused_reasons": dict(sorted(S.rejected.items())[:10]),
            "wrapped": dict(S.wrapped),
            "mip_method": S.mip_method,
            "max_texture_size": S.max_size,
            "counters": dict(S.count),
            "fallback_reasons": dict(S.reasons),
            "bad_keys": [list(item) for item in S.bad_list],
            "keys_with_partial_updates": [[key, number] for key, number in list(S.subimage_keys.items())[:50]],
            "replaced_textures_now": len(S.replaced),
            "min_filter_at_upload": dict(("%#x" % key, number) for key, number in S.filters.items()),
            "cache": {"limit_mb": CACHE_LIMIT_BYTES // MB, "bytes_now": S.cache_bytes, "entries_now": len(S.cache),
                      "bytes_peak": S.cache_peak},
            "load_ms": {"total": round(S.load_ms[0], 1), "worst": round(S.load_ms[1], 1),
                        "mean": round(S.load_ms[0] / loads, 1)},
            "swap_ms": {"total": round(S.swap_ms[0], 1), "worst": round(S.swap_ms[1], 1)},
            "hash_ms_total": round(S.hash_ms[0], 1),
            "dump_folder": S.dump_folder,
            "dump_capped": S.dump_capped,
            "dump_failed": S.dump_failed,
            "notes": list(S.own_notes),
        }
    except Exception as error:
        return {"version": VERSION, "error": "%s: %s" % (type(error).__name__, error)}
