"""Decode PVRTC1 4bpp texture data from the game's .ddspvr files into viewable PNGs (pure Python).

Reads the APK as a zip (bytes only; nothing from the game is run). Follows the PowerVR SDK reference
decoder (PVRTDecompress.cpp): Morton-ordered 8-byte words (modulation word, then colour word), colour A
(RGB554 / ARGB3443) and colour B (RGB555 / ARGB3444), bilinear upscaling between word centres, and
standard or punch-through modulation.

Usage:
  python -I pvrtc_view.py <apk> <member.ddspvr> preview <out.png> [step]
  python -I pvrtc_view.py <apk> <member.ddspvr> region <out.png> x y w h [scale]
"""
import struct
import sys
import zipfile
from array import array

from PIL import Image

HEADER = 128


def morton(x, y, nx, ny):
    """Twiddled word index (PowerVR TwiddleUV): y bits in even positions, x bits in odd positions."""
    minimum = min(nx, ny)
    twiddled, src, dst, shift = 0, 1, 1, 0
    while src < minimum:
        if y & src:
            twiddled |= dst
        if x & src:
            twiddled |= dst << 1
        src <<= 1
        dst <<= 2
        shift += 1
    rest = (x if ny < nx else y) >> shift
    return twiddled | (rest << (2 * shift))


class Pvrtc4:
    def __init__(self, data, width, height):
        self.w, self.h = width, height
        self.nx, self.ny = width // 4, height // 4
        self.data = data
        self.cache = {}

    def word(self, bx, by):
        bx %= self.nx
        by %= self.ny
        key = (bx, by)
        hit = self.cache.get(key)
        if hit is None:
            i = morton(bx, by, self.nx, self.ny) * 8
            mod, col = struct.unpack_from('<II', self.data, i)
            hit = (mod, col, colour_a(col), colour_b(col))
            self.cache[key] = hit
        return hit

    def pixel(self, px, py):
        qx, i = divmod(px - 2, 4)
        qy, j = divmod(py - 2, 4)
        p, q, r, s = (self.word(qx, qy), self.word(qx + 1, qy), self.word(qx, qy + 1), self.word(qx + 1, qy + 1))
        a = [blend(p[2][c], q[2][c], r[2][c], s[2][c], i, j) for c in range(4)]
        b = [blend(p[3][c], q[3][c], r[3][c], s[3][c], i, j) for c in range(4)]
        a = [(v >> 6) + (v >> 1) for v in a[:3]] + [(a[3] >> 4) + a[3]]
        b = [(v >> 6) + (v >> 1) for v in b[:3]] + [(b[3] >> 4) + b[3]]
        mod, col = self.word(px // 4, py // 4)[:2]
        m = (mod >> (2 * ((py % 4) * 4 + (px % 4)))) & 3
        punch = False
        if col & 1:
            m = (0, 4, 4, 8)[m]
            punch = (mod >> (2 * ((py % 4) * 4 + (px % 4)))) & 3 == 2
        else:
            m = (0, 3, 5, 8)[m]
        out = [(a[c] * (8 - m) + b[c] * m) // 8 for c in range(4)]
        if punch:
            out[3] = 0
        return tuple(min(255, max(0, v)) for v in out)


def colour_a(c):
    if c & 0x8000:
        return ((c & 0x7c00) >> 10, (c & 0x3e0) >> 5, (c & 0x1e) | ((c & 0x1e) >> 4), 0xf)
    return (((c & 0xf00) >> 7) | ((c & 0xf00) >> 11), ((c & 0xf0) >> 3) | ((c & 0xf0) >> 7),
            ((c & 0xe) << 1) | ((c & 0xe) >> 2), (c & 0x7000) >> 11)


def colour_b(c):
    if c & 0x80000000:
        return ((c & 0x7c000000) >> 26, (c & 0x3e00000) >> 21, (c & 0x1f0000) >> 16, 0xf)
    return (((c & 0xf000000) >> 23) | ((c & 0xf000000) >> 27), ((c & 0xf00000) >> 19) | ((c & 0xf00000) >> 23),
            ((c & 0xf0000) >> 15) | ((c & 0xf0000) >> 19), (c & 0x70000000) >> 27)


def blend(p, q, r, s, i, j):
    """16x the bilinear mix of four word colours at offset (i, j) inside their 4x4 quad."""
    return (4 - j) * (p * (4 - i) + q * i) + j * (r * (4 - i) + s * i)


# Added 2026-12-07 for the sharper-art pack (tools/art/build_art_pack.py): the whole picture at once.
# Four colour channels travel together in one integer, 16 bits each (red, green, blue, alpha from the low end);
# no channel ever exceeds 16 bits in any step below, so the channels never mix.
_RGB_LOW6 = 0x000003ff03ff03ff     # keeps v >> 6 of red, green, blue (v <= 496), drops what spilled over
_RGB_LOW1 = 0x00007fff7fff7fff     # keeps v >> 1 of red, green, blue
_LANES8 = 0x00ff00ff00ff00ff       # keeps (A * (8 - m) + B * m) >> 3 of every channel (at most 255)


def _packed(colour):
    r, g, b, a = colour
    return r | g << 16 | b << 32 | a << 48


def _to8(v):
    """The same 5-bit and 4-bit to 8-bit step as Pvrtc4.pixel(), on a packed 16x bilinear mix."""
    alpha = v >> 48
    return ((v >> 6) & _RGB_LOW6) + ((v >> 1) & _RGB_LOW1) | ((alpha >> 4) + alpha) << 48


def decode_rgba(data, width, height):
    """Decode a whole PVRTC1 4bpp level to RGBA bytes (4 a pixel, rows top to bottom, row 0 first).

    The arithmetic is exactly that of Pvrtc4.pixel() (tests/art compares the two pixel by pixel), arranged by
    rows: the two word rows a pixel row needs are mixed once per row, so each pixel costs two multiplications
    per colour instead of four. Width and height: powers of two, at least 8."""
    nx, ny = width // 4, height // 4
    if nx < 2 or ny < 2 or nx * 4 != width or ny * 4 != height:
        raise ValueError('PVRTC 4bpp needs a size of at least 8x8 in steps of 4, not %dx%d' % (width, height))
    count = nx * ny
    if len(data) < 8 * count:
        raise ValueError('payload %d bytes is too short for %dx%d PVRTC 4bpp' % (len(data), width, height))
    words = struct.unpack_from('<%dI' % (2 * count), data, 0)
    mods, modes, col_a, col_b = [0] * count, [0] * count, [0] * count, [0] * count
    for by in range(ny):
        for bx in range(nx):
            index = morton(bx, by, nx, ny)
            mod, col = words[2 * index], words[2 * index + 1]
            k = by * nx + bx
            mods[k], modes[k] = mod, col & 1
            col_a[k], col_b[k] = _packed(colour_a(col)), _packed(colour_b(col))
    # per pixel column: left word column, right word column, offset inside the quad
    columns = [(((px - 2) >> 2) % nx, (((px - 2) >> 2) + 1) % nx, (px - 2) & 3) for px in range(width)]
    standard, punch_through = (0, 3, 5, 8), (0, 4, 4, 8)
    out = array('I', bytes(4 * width * height))
    at = 0
    for py in range(height):
        top = ((py - 2) >> 2) % ny
        bottom = (top + 1) % ny
        j = (py - 2) & 3
        a_rows = [(4 - j) * col_a[top * nx + bx] + j * col_a[bottom * nx + bx] for bx in range(nx)]
        b_rows = [(4 - j) * col_b[top * nx + bx] + j * col_b[bottom * nx + bx] for bx in range(nx)]
        own_row = (py >> 2) * nx
        shift_row = 8 * (py & 3)
        for px in range(width):
            left, right, i = columns[px]
            colour_one = _to8((4 - i) * a_rows[left] + i * a_rows[right])
            colour_two = _to8((4 - i) * b_rows[left] + i * b_rows[right])
            k = own_row + (px >> 2)
            m = (mods[k] >> (shift_row + 2 * (px & 3))) & 3
            if modes[k]:
                weight = punch_through[m]
                mixed = ((colour_one * (8 - weight) + colour_two * weight) >> 3) & _LANES8
                if m == 2:
                    mixed &= 0x0000ffffffffffff
            else:
                weight = standard[m]
                mixed = ((colour_one * (8 - weight) + colour_two * weight) >> 3) & _LANES8
            out[at] = (mixed & 0xff) | ((mixed >> 8) & 0xff00) | ((mixed >> 16) & 0xff0000) | ((mixed >> 24) & 0xff000000)
            at += 1
    if sys.byteorder != 'little':
        out.byteswap()
    return out.tobytes()


def load(apk, member):
    blob = zipfile.ZipFile(apk).read(member)
    if blob[:4] != b'DDS ':
        raise SystemExit('not the expected DDS-style container')
    height, width = struct.unpack_from('<II', blob, 12)
    body = blob[HEADER:]
    if len(body) < width * height // 2:
        raise SystemExit(f'payload {len(body)} too short for {width}x{height} PVRTC 4bpp')
    return Pvrtc4(body, width, height)


def over_checker(img):
    """Composite onto a grey checkerboard so transparent areas are visible."""
    bg = Image.new('RGBA', img.size)
    px = bg.load()
    for y in range(img.size[1]):
        for x in range(img.size[0]):
            px[x, y] = (200, 200, 200, 255) if ((x // 8) + (y // 8)) % 2 else (150, 150, 150, 255)
    return Image.alpha_composite(bg, img)


def main():
    apk, member, mode, out = sys.argv[1:5]
    tex = load(apk, member)
    print(f'{member}: {tex.w}x{tex.h} PVRTC 4bpp')
    if mode == 'preview':
        step = int(sys.argv[5]) if len(sys.argv) > 5 else 4
        w, h = tex.w // step, tex.h // step
        img = Image.new('RGBA', (w, h))
        pix = img.load()
        for y in range(h):
            for x in range(w):
                pix[x, y] = tex.pixel(x * step + step // 2, y * step + step // 2)
    else:
        x0, y0, w, h = (int(v) for v in sys.argv[5:9])
        scale = int(sys.argv[9]) if len(sys.argv) > 9 else 1
        img = Image.new('RGBA', (w, h))
        pix = img.load()
        for y in range(h):
            for x in range(w):
                pix[x, y] = tex.pixel(x0 + x, y0 + y)
        if scale > 1:
            img = img.resize((w * scale, h * scale), Image.NEAREST)
    over_checker(img).convert('RGB').save(out)
    alpha = [p[3] for p in img.getdata()]
    print(f'wrote {out} {img.size}; transparent pixels {sum(a == 0 for a in alpha) / len(alpha):.0%}')


if __name__ == '__main__':
    main()
