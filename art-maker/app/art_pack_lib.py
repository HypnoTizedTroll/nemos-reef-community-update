"""Shared pieces of the sharper-art pack (tools/art/build_art_pack.py, tools/art/match_dumps.py, tests/art/).

PC side only (Python 3.12 + Pillow). Reads the APK as a zip: bytes only, nothing of the game is run. The keys come
from fixes/package-extras/art/art_fingerprint.py, loaded by path without writing bytecode beside it.

Contents:
  sources        list the sheets of a set (640 device sheets, 640 fonts) with their parsed headers
  parse_ddspvr   the 128-byte DDS-style header, read the way the game's DDS::DDS reads it (libsdr.so 0x9fc928)
  load_sheet     the picture the game uploads, its alpha convention and its candidate keys
  rgba4444       the game's RGBA8888 -> RGBA4444 conversion, byte for byte (tests/art checks it against the
                 reference model, whose text is copied into the test)
  bleed, wrap_pad, upscale_batch, reduce   the enlargement steps
  damage         the check of a finished 2x sheet against its source
  write_art, read_art, write_manifest      the pack files of CONTRACT.md
"""
import hashlib
import importlib.util
import io
import json
import os
import struct
import subprocess
import sys
import time
import zipfile
import zlib

sys.dont_write_bytecode = True
from PIL import Image, ImageChops  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__)).replace(chr(92), '/')
APK = None                   # the Maker passes <game folder>/nemo.apk
CONTRACT_DIR = HERE          # art_fingerprint.py lies beside this file in the Maker
UPSCALER_DIR = os.path.dirname(HERE) + '/realesrgan'
UPSCALER = UPSCALER_DIR + '/realesrgan-ncnn-vulkan.exe'
MODELS = UPSCALER_DIR + '/models'
MODEL = 'realesrgan-x4plus-anime'
PACK = None                  # the Maker builds into its own folder
NOTES = None
SETS = {'device640': 'assets/-device_640/', 'fonts640': 'assets/-fonts_640/'}
SEA = (40, 110, 160)
PAD = 16                     # wrap padding at 1x, each side
BELOW_NORMAL = 0x00004000    # Windows process priority class for the upscaler

sys.path.insert(0, HERE)
import pvrtc_view  # noqa: E402


def _load_fingerprint():
    spec = importlib.util.spec_from_file_location('art_fingerprint', CONTRACT_DIR + '/art_fingerprint.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


fingerprint = _load_fingerprint()

# ---------------------------------------------------------------- sources and headers

# DDS::DDS (libsdr.so 0x9fc928) maps the fourCC to the engine's PixelFormat; graphics tables give the GL format.
FOURCC_FORMAT = {b'PVR1': 3, b'PVR2': 5, b'PVR3': 4, b'PVR4': 6}
FORMAT_GL = {3: 0x8c01, 4: 0x8c00, 5: 0x8c03, 6: 0x8c02}
FORMAT_NAME = {3: 'PVRTC 2bpp RGB', 4: 'PVRTC 4bpp RGB', 5: 'PVRTC 2bpp RGBA', 6: 'PVRTC 4bpp RGBA'}


def level_lengths(width, height, gl_format, count):
    out = []
    for level in range(count):
        w, h = max(1, width >> level), max(1, height >> level)
        out.append(fingerprint.pvrtc_payload_length(w, h, gl_format))
    return out


def parse_ddspvr(blob):
    """Every field of the 128-byte header, the format the game derives, the level lengths and any misfit."""
    if len(blob) < 128:
        raise ValueError('shorter than the 128-byte header')
    v = struct.unpack_from('<4s31I', blob, 0)
    head = {'magic': v[0].decode('latin-1'), 'dwSize': v[1], 'flags': v[2], 'height': v[3], 'width': v[4],
            'pitch': v[5], 'depth': v[6], 'mipmaps_field': v[7], 'reserved1_nonzero': sum(1 for x in v[8:19] if x),
            'pf_size': v[19], 'pf_flags': v[20], 'fourcc': blob[84:88].decode('latin-1'),
            'pf_bits_and_masks_nonzero': sum(1 for x in v[22:27] if x),
            'caps': v[27], 'caps2': v[28], 'caps3': v[29], 'caps4': v[30], 'reserved2': v[31]}
    misfits = []
    if head['magic'] != 'DDS ':
        misfits.append('magic is not DDS')
    fmt = FOURCC_FORMAT.get(blob[84:88])
    if fmt is None:
        raise ValueError('unknown fourCC %r' % blob[84:88])
    head['pixel_format'] = fmt
    head['format_name'] = FORMAT_NAME[fmt]
    head['gl_format'] = FORMAT_GL[fmt]
    head['levels'] = max(1, head['mipmaps_field'])
    lengths = level_lengths(head['width'], head['height'], head['gl_format'], head['levels'])
    head['level_lengths'] = lengths
    head['expected_file_length'] = 128 + sum(lengths)
    head['file_length'] = len(blob)
    if head['file_length'] != head['expected_file_length']:
        misfits.append('file length %d, header + levels = %d' % (len(blob), head['expected_file_length']))
    if bool(head['flags'] & 0x20000) != (head['mipmaps_field'] > 1):
        misfits.append('mipmap flag and mipmap count disagree')
    for side in ('width', 'height'):
        n = head[side]
        if n < 8 or n & (n - 1):
            misfits.append('%s %d is not a power of two of at least 8' % (side, n))
    if head['pf_flags'] != 4:
        misfits.append('pixel-format flags %#x, not 4 (fourCC)' % head['pf_flags'])
    head['misfits'] = misfits
    return head


def read_meta(archive, member):
    """The .meta beside a picture: {tag: value}. Tag 6 = target PixelFormat (Texture::load, libsdr.so 0x9c3960)."""
    name = member.rsplit('.', 1)[0] + '.meta'
    try:
        blob = archive.read(name)
    except KeyError:
        return {}
    if len(blob) < 2 or len(blob) != 2 + 2 * blob[1]:
        return {'unreadable': blob.hex()}
    return {blob[2 + 2 * i]: blob[3 + 2 * i] for i in range(blob[1])}


def sources(archive, which='device640'):
    """The .ddspvr and .png members of a set, sorted, with header facts."""
    prefix = SETS[which]
    out = []
    for name in sorted(archive.namelist()):
        if not name.startswith(prefix) or not (name.endswith('.ddspvr') or name.endswith('.png')):
            continue
        blob = archive.read(name)
        item = {'member': name, 'short': name[len(prefix):], 'bytes': len(blob)}
        if name.endswith('.ddspvr'):
            item['kind'] = 'pvrtc'
            item['header'] = parse_ddspvr(blob)
            item['width'], item['height'] = item['header']['width'], item['header']['height']
        else:
            item['kind'] = 'png'
            if blob[:8] != b'\x89PNG\r\n\x1a\n':
                raise ValueError(name + ' is not a PNG')
            w, h = struct.unpack('>II', blob[16:24])
            item.update(width=w, height=h, depth=blob[24], colour_type=blob[25], interlace=blob[28])
            item['meta'] = {str(k): v for k, v in read_meta(archive, name).items()}
        out.append(item)
    return out


def sheet_name(short):
    """File-name-safe name of a sheet inside the pack: '-lang_ru/levelup_title.png' -> 'lang_ru__levelup_title_png'."""
    return short.replace('/', '__').replace('.', '_').lstrip('-')


# ---------------------------------------------------------------- pictures and keys

def _q_tables():
    single = lambda value: struct.unpack('<f', struct.pack('<f', value))[0]  # noqa: E731
    quantize = [int(single(single(v / 255.0) * 15.0)) for v in range(256)]
    return quantize, [q << 4 for q in quantize]


QUANTIZE, QUANTIZE_HIGH = _q_tables()


def rgba4444(rgba_bytes, width, height):
    """The game's RGBA8888 -> RGBA4444 (GL_UNSIGNED_SHORT_4_4_4_4, little-endian: byte 0 = B<<4|A, byte 1 = R<<4|G).

    Same tables and byte layout as the reference model (desktop bitmap_conversion.py, copied into tests/art), done
    with Pillow channel operations so a 1024x1024 sheet takes milliseconds instead of seconds."""
    image = Image.frombytes('RGBA', (width, height), bytes(rgba_bytes))
    r, g, b, a = image.split()
    low = ImageChops.add(b.point(QUANTIZE_HIGH), a.point(QUANTIZE))
    high = ImageChops.add(r.point(QUANTIZE_HIGH), g.point(QUANTIZE))
    return Image.merge('LA', (low, high)).tobytes()


def expand4444(data, width, height):
    """RGBA4444 bytes back to an RGBA picture (each 4-bit value v -> v * 17); for matching dumps."""
    pair = Image.frombytes('LA', (width, height), bytes(data))
    low, high = pair.split()
    hi = [(v >> 4) * 17 for v in range(256)]
    lo = [(v & 15) * 17 for v in range(256)]
    return Image.merge('RGBA', (high.point(hi), high.point(lo), low.point(hi), low.point(lo)))


def alpha_convention(image, tolerance=8, share=0.005):
    """'opaque' (no pixel below 255), 'premultiplied' (on pixels with alpha < 255, at most `share` of them have a
    colour channel above alpha + tolerance) or 'straight'."""
    if image.mode != 'RGBA':
        return 'opaque'
    alpha = image.getchannel('A')
    if alpha.getextrema()[0] == 255:
        return 'opaque'
    r, g, b, _ = image.split()
    brightest = ImageChops.lighter(ImageChops.lighter(r, g), b)
    over = ImageChops.subtract(brightest, alpha, 1.0, -tolerance)          # max(R,G,B) - A - tolerance, clipped at 0
    see_through = alpha.point(lambda v: 255 if v < 255 else 0)
    inside = ImageChops.multiply(over.point(lambda v: 255 if v else 0), see_through).histogram()[255]
    total = see_through.histogram()[255]
    return 'premultiplied' if inside <= share * total else 'straight'


def load_sheet(archive, item):
    """The picture the game uploads at level 0 (RGBA, or RGB for sheets without alpha), and its candidate keys.

    Keys: list of (key, variant text, expected?)."""
    blob = archive.read(item['member'])
    w, h = item['width'], item['height']
    keys = []
    if item['kind'] == 'pvrtc':
        head = item['header']
        payload = blob[128:128 + head['level_lengths'][0]]
        rgba = Image.frombytes('RGBA', (w, h), pvrtc_view.decode_rgba(payload, w, h))
        picture = rgba.convert('RGB') if head['pixel_format'] in (3, 4) else rgba
        keys.append((fingerprint.pvrtc_key(payload, w, h, head['gl_format']),
                     'PVRTC level-0 payload from the APK (%s)' % head['format_name'], True))
        return picture, keys
    picture = Image.open(io.BytesIO(blob))
    picture.load()
    mode = picture.mode
    target = item.get('meta', {}).get('6')
    if mode not in ('RGBA', 'RGB', 'L', 'LA'):
        raise ValueError('%s: PNG mode %s not handled' % (item['member'], mode))
    for data, gl_format, gl_type, variant, likely in png_candidates(picture, target):
        size = 2 if gl_type in (0x8033, 0x8363) else len(data) // (w * h)
        keys.append((fingerprint.raw_key(data, w, h, gl_format, gl_type), variant, likely))
        if (w * size) % 4:      # never true for the 640 sets; kept for other sizes
            keys.append((fingerprint.raw_key(pad_rows(data, w, h, size), w, h, gl_format, gl_type),
                         variant + ', rows padded to 4 bytes', False))
    if mode in ('L', 'LA'):
        picture = picture.convert('RGBA' if mode == 'LA' else 'RGB')
    return picture, keys


GL_NAMES = {(0x1908, 0x1401): 'RGBA8888', (0x1907, 0x1401): 'RGB888', (0x1908, 0x8033): 'RGBA4444',
            (0x190a, 0x1401): 'LUMINANCE_ALPHA 8-bit', (0x1909, 0x1401): 'LUMINANCE 8-bit',
            (0x1907, 0x8363): 'RGB565'}


def png_candidates(picture, target):
    """Candidate bytes of the game's glTexImage2D for a PNG sheet: (bytes, gl_format, gl_type, text, most likely?).

    Every PNG candidate is a GUESS until a dump run confirms it (CONTRACT.md section 4, match_dumps.py). The reading
    behind 'most likely' (libsdr.so listings in diagnosis/2026-12-07_art/pack/static): Bitmap(path, fmt) maps PNG
    colour type 6/2/4/0 to engine format 2 RGBA8888 / 1 RGB888 / 10 LA / 9 L, and converts only when the .meta tag 6
    asks for another format; the desktop layer replaces only the 2 -> 7 (RGBA4444) conversion with Python
    (reference graphics_platform.py accelerate_bitmap, bitmap_conversion.rgba4444)."""
    mode = picture.mode
    native = picture.tobytes()
    gl_native = {'RGBA': 0x1908, 'RGB': 0x1907, 'L': 0x1909, 'LA': 0x190a}[mode]
    rgba = picture.convert('RGBA').tobytes() if mode != 'RGBA' else native
    w, h = picture.size
    out = []
    def add(data, gl_format, gl_type, why, likely):
        name = GL_NAMES[(gl_format, gl_type)]
        out.append((data, gl_format, gl_type, 'GUESS%s: raw %s (%#06x/%#06x), %s' % (
            ' (most likely)' if likely else '', name, gl_format, gl_type, why), likely))
    if target == 7 and mode == 'RGBA':
        add(rgba4444(native, w, h), 0x1908, 0x8033, '.meta asks for format 7; the 2->7 conversion of the game, '
            'byte for byte', True)
        add(native, 0x1908, 0x1401, 'as libpng decodes it, if the .meta conversion were not applied', False)
    elif target == 7:
        add(rgba4444(rgba, w, h), 0x1908, 0x8033, '.meta asks for format 7; %s widened to RGBA then the 2->7 '
            'table (the game converts this one with its own code: NOT ESTABLISHED)' % mode, False)
        add(native, gl_native, 0x1401, 'as libpng decodes it, if the conversion were not applied', False)
        add(rgba, 0x1908, 0x1401, '%s widened to RGBA' % mode, False)
    elif target is None:
        add(native, gl_native, 0x1401, 'as libpng decodes it (no .meta format)', True)
        if mode != 'RGBA':
            add(rgba, 0x1908, 0x1401, '%s widened to RGBA' % mode, False)
    else:
        raise ValueError('.meta target format %s not handled' % target)
    return out


def pad_rows(data, width, height, pixel_size, alignment=4):
    """The bytes the game's glTexImage2D path reads with GL_UNPACK_ALIGNMENT `alignment` (reference
    graphics_platform.py 362-378: stride * (height - 1) + row, so the last row is not padded)."""
    row = width * pixel_size
    stride = (row + alignment - 1) & ~(alignment - 1)
    if stride == row:
        return bytes(data)
    out = bytearray()
    for y in range(height):
        out += data[y * row:(y + 1) * row]
        if y < height - 1:
            out += bytes(stride - row)
    return bytes(out)


# ---------------------------------------------------------------- enlargement steps

def bleed(image):
    """Straight-alpha sheet: give every fully transparent pixel the colour of the nearest visible ones (push-pull
    pyramid). Visible pixels are untouched. Returns an RGB picture."""
    rgb = image.convert('RGB')
    mask = image.getchannel('A').point(lambda v: 255 if v else 0)
    if mask.getextrema()[0] == 255 or mask.getextrema()[1] == 0:
        return rgb
    levels = [Image.merge('RGBA', rgb.split() + (mask,))]
    while levels[-1].getchannel('A').getextrema()[0] == 0 and max(levels[-1].size) > 1:
        w, h = levels[-1].size
        levels.append(levels[-1].resize((max(1, w // 2), max(1, h // 2)), Image.BOX))   # premultiplied inside Pillow
    filled = levels[-1].convert('RGB')
    for level in reversed(levels[:-1]):
        up = filled.resize(level.size, Image.BILINEAR)
        known = level.getchannel('A').point(lambda v: 255 if v else 0)
        filled = Image.composite(level.convert('RGB'), up, known)
    return Image.composite(rgb, filled, mask)


def wrap_pad(image, pad=PAD):
    w, h = image.size
    if pad > min(w, h):
        raise ValueError('padding larger than the picture')
    out = Image.new(image.mode, (w + 2 * pad, h + 2 * pad))
    for dy in (-h, 0, h):
        for dx in (-w, 0, w):
            out.paste(image, (pad + dx, pad + dy))
    return out


def upscale_batch(jobs, work, timeout=470):
    """jobs: {stem: RGB picture}. One upscaler run over a folder; returns {stem: 4x RGB picture} and the seconds.

    Never trusts the exit code alone: the text must not say 'failed' and every output must exist at 4x size."""
    inputs, outputs = work + '/in', work + '/out'
    for folder in (inputs, outputs):
        os.makedirs(folder, exist_ok=True)
        for old in os.listdir(folder):
            os.remove(os.path.join(folder, old))
    for stem, picture in jobs.items():
        picture.save('%s/%s.png' % (inputs, stem), compress_level=1)
    started = time.perf_counter()
    done = subprocess.run([UPSCALER, '-i', inputs, '-o', outputs, '-n', MODEL, '-s', '4', '-m', MODELS, '-g', '0',
                           '-j', '1:1:1', '-f', 'png'], capture_output=True, timeout=timeout,
                          creationflags=BELOW_NORMAL if os.name == 'nt' else 0)
    seconds = time.perf_counter() - started
    text = (done.stdout + done.stderr).decode('utf-8', 'replace')
    if done.returncode != 0 or 'failed' in text.lower():
        raise RuntimeError('upscaler exit %d: %s' % (done.returncode, text[-800:]))
    results = {}
    for stem, picture in jobs.items():
        path = '%s/%s.png' % (outputs, stem)
        if not os.path.isfile(path):
            raise RuntimeError('upscaler wrote no %s.png: %s' % (stem, text[-800:]))
        big = Image.open(path)
        big.load()
        if big.size != (picture.width * 4, picture.height * 4):
            raise RuntimeError('upscaler output %s is %r, not 4x of %r' % (stem, big.size, picture.size))
        results[stem] = big.convert('RGB')
    for folder in (inputs, outputs):
        for old in os.listdir(folder):
            os.remove(os.path.join(folder, old))
    return results, seconds, text


def unpad_reduce(big, size, pad=PAD):
    """Crop the 4x wrap padding away and reduce to 2x with Lanczos."""
    w, h = size
    core = big.crop((4 * pad, 4 * pad, 4 * pad + 4 * w, 4 * pad + 4 * h))
    return core.resize((2 * w, 2 * h), Image.LANCZOS)


def prepare(picture, convention):
    """The upscaler inputs of one sheet: {'rgb': ..., 'alpha': ...} (alpha as a grey picture in RGB form)."""
    if convention == 'opaque':
        return {'rgb': wrap_pad(picture.convert('RGB'))}
    if convention == 'straight':
        rgb = bleed(picture)
    else:
        rgb = picture.convert('RGB')
    alpha = picture.getchannel('A')
    return {'rgb': wrap_pad(rgb), 'alpha': wrap_pad(Image.merge('RGB', (alpha, alpha, alpha)))}


def combine(picture, convention, enlarged):
    """The finished 2x picture from the enlarged parts: RGB (3 channels) for sheets without alpha, else RGBA."""
    size = picture.size
    rgb = unpad_reduce(enlarged['rgb'], size)
    if 'alpha' not in enlarged:
        if picture.mode == 'RGBA':      # an RGBA source with every pixel opaque stays 4 channels
            return Image.merge('RGBA', rgb.split() + (Image.new('L', rgb.size, 255),))
        return rgb
    alpha = unpad_reduce(enlarged['alpha'], size).convert('L')
    if convention == 'premultiplied':   # keep colour <= alpha
        rgb = Image.merge('RGB', [ImageChops.darker(c, alpha) for c in rgb.split()])
    return Image.merge('RGBA', rgb.split() + (alpha,))


# ---------------------------------------------------------------- damage check

LIMITS = {'mean': 6.0, 'worst_tile': 40.0, 'alpha_mean': 6.0, 'coverage_change': 0.03, 'visible_rgb_mean': 12.0}


def _on_sea(image):
    if image.mode == 'RGB':
        return image
    rgba = image if image.mode == 'RGBA' else image.convert('RGBA')
    return Image.alpha_composite(Image.new('RGBA', image.size, SEA + (255,)), rgba).convert('RGB')


def damage(source, result, limits=LIMITS):
    """Reduce the 2x result back to 1x (box average) and compare with the source as seen on sea water.

    mean: mean absolute difference (0-255) of the composite, all channels; worst_tile: the largest mean over 32x32
    tiles; alpha_mean: mean absolute alpha difference; coverage_change: relative change of the summed alpha."""
    size = source.size
    if result.mode == 'RGBA':
        back = Image.merge('RGBA', result.convert('RGB').resize(size, Image.BOX).split()
                           + (result.getchannel('A').resize(size, Image.BOX),))
    else:
        back = result.resize(size, Image.BOX)
    difference = ImageChops.difference(_on_sea(source), _on_sea(back))
    r, g, b = difference.split()
    mean_grey = ImageChops.add(ImageChops.add(r.point(lambda v: v / 3), g.point(lambda v: v / 3)),
                               b.point(lambda v: v / 3))
    pixels = size[0] * size[1]
    mean = sum((i % 256) * n for i, n in enumerate(difference.histogram())) / (3 * pixels)
    tiles = (max(1, size[0] // 32), max(1, size[1] // 32))
    worst = max(mean_grey.resize(tiles, Image.BOX).tobytes()) if pixels else 0
    out = {'mean': round(mean, 2), 'worst_tile': float(worst)}
    if source.mode == 'RGBA' and back.mode == 'RGBA':
        a_src, a_back = source.getchannel('A'), back.getchannel('A')
        hist = ImageChops.difference(a_src, a_back).histogram()
        out['alpha_mean'] = round(sum(i * n for i, n in enumerate(hist)) / pixels, 2)
        total_src = sum(i * n for i, n in enumerate(a_src.histogram()))
        total_back = sum(i * n for i, n in enumerate(a_back.histogram()))
        out['coverage_change'] = round((total_back - total_src) / max(total_src, 1), 4)
        # colour where alpha is a data channel (fish _lm sheets): unweighted, on every pixel the source shows at all
        seen = a_src.point(lambda v: 255 if v else 0)
        grey = ImageChops.difference(source.convert('RGB'), back.convert('RGB')).convert('L')
        count = seen.histogram()[255]
        hist = ImageChops.multiply(grey, seen).histogram()
        out['visible_rgb_mean'] = round(sum(i * n for i, n in enumerate(hist)) / max(count, 1), 2)
    failed = [name for name, limit in limits.items() if abs(out.get(name, 0)) > limit]
    out['over_limit'] = failed
    return out


# ---------------------------------------------------------------- pack files

MAGIC = b'NRART\x00\x01\x00'
ART_HEADER = struct.Struct('<8sIIBBHQ32s')


def write_art(path, picture, compression=0, level=6):
    raw = picture.tobytes()
    channels = {'RGB': 3, 'RGBA': 4}[picture.mode]
    if len(raw) != picture.width * picture.height * channels:
        raise ValueError('unexpected raw length')
    payload = zlib.compress(raw, level) if compression == 1 else raw
    digest = hashlib.sha256(raw).digest()
    header = ART_HEADER.pack(MAGIC, picture.width, picture.height, channels, compression, 0, len(raw), digest)
    temporary = path + '.part'
    with open(temporary, 'wb') as handle:
        handle.write(header)
        handle.write(payload)
    os.replace(temporary, path)
    return {'bytes': ART_HEADER.size + len(payload), 'sha256': digest.hex(), 'raw': len(raw)}


def read_art(path, verify=True):
    """(width, height, channels, raw pixels); raises ValueError on any mismatch."""
    with open(path, 'rb') as handle:
        blob = handle.read()
    magic, w, h, channels, compression, reserved, raw_length, digest = ART_HEADER.unpack_from(blob, 0)
    if magic != MAGIC or channels not in (3, 4) or compression not in (0, 1) or reserved:
        raise ValueError('%s: bad header' % path)
    payload = blob[ART_HEADER.size:]
    raw = zlib.decompress(payload) if compression == 1 else payload
    if len(raw) != raw_length or raw_length != w * h * channels:
        raise ValueError('%s: length %d, header says %d' % (path, len(raw), raw_length))
    if verify and hashlib.sha256(raw).digest() != digest:
        raise ValueError('%s: SHA-256 differs' % path)
    return w, h, channels, raw


def art_picture(path):
    w, h, channels, raw = read_art(path)
    return Image.frombytes('RGBA' if channels == 4 else 'RGB', (w, h), raw)


def atomic_json(path, value):
    temporary = path + '.part'
    with open(temporary, 'w', encoding='utf-8', newline='\n') as handle:
        json.dump(value, handle, indent=1, sort_keys=True)
        handle.write('\n')
    os.replace(temporary, path)


def load_json(path, default):
    if not os.path.isfile(path):
        return default
    with open(path, encoding='utf-8') as handle:
        return json.load(handle)


def write_manifest(pack):
    """manifest.json from build/records.json (finished sheets that passed), build/extra-entries.json (keys added
    later by match_dumps.py), build/confirmed-keys.json (keys a dump run saw: their text says so) and
    build/excluded-keys.json (keys never to replace, e.g. textures the game later changes with glTexSubImage2D)."""
    records = load_json(pack + '/build/records.json', {})
    extra = load_json(pack + '/build/extra-entries.json', {})
    confirmed = load_json(pack + '/build/confirmed-keys.json', {})
    excluded = load_json(pack + '/build/excluded-keys.json', {})
    entries = {}
    for record in records.values():
        if record.get('status') != 'done':
            continue
        for key, variant, _expected in record['keys']:
            if key.startswith('unhandled'):
                continue
            entries[key] = {'file': record['file'], 'source': record['member'], 'orig': record['orig'],
                            'size': record['size'], 'channels': record['channels'], 'alpha': record['alpha'],
                            'variant': variant}
    for key, entry in extra.items():
        entries.setdefault(key, entry)
    for key, label in confirmed.items():
        if key in entries and not entries[key]['variant'].startswith('CONFIRMED'):
            entries[key] = dict(entries[key], variant='CONFIRMED by dump %s; %s' % (label, entries[key]['variant']))
    for key in excluded:
        entries.pop(key, None)
    manifest = {'contract': fingerprint.CONTRACT, 'pack': '2x-anime', 'scale': 2, 'model': MODEL,
                'made': time.strftime('%Y-%m-%dT%H:%M:%S'), 'entries': entries}
    atomic_json(pack + '/manifest.json', manifest)
    return manifest
