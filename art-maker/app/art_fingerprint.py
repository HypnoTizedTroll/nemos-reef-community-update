"""Fingerprint contract for the sharper-art pack, version 1 (decided 2026-12-06 23:50 by the coordinating chat).

Both sides use exactly these functions: the pack builder (tools/art/build_art_pack.py) to name each replacement
sheet in the pack's manifest, and the in-game hook (nemo_local_art.py) to recognise an upload as one of them.
Standard library only; runs on Python 3.12 to 3.14. CONTRACT.md beside this file explains the rest (pack layout,
replacement file format, dump format).

1. Compressed uploads (PVRTC). In the game every glCompressedTexImage2D passes through
   pvrtc_texture.decode(data, width, height, pixel_format) (reference desktop/graphics_platform.py lines 324-345):
   `data` is exactly the bytes the game handed over, of the length pvrtc_texture.layout() gives.
       key = pvrtc_key(data, width, height, pixel_format)
   RGB and RGBA of the same bit depth share one key, because the payload alone cannot tell them apart.
   OFFLINE, from the APK, the same bytes are EXPECTED to be the level-0 payload of the .ddspvr file right after its
   header, of the length pvrtc_payload_length() gives. The pack builder checks that against every file's header;
   the dump mode checks it in the real game.

2. Plain uploads: glTexImage2D(target, level 0, internal, width, height, border, gl_format, gl_type, pixels) as the
   game hands it to DesktopGL.checked (reference graphics_platform.py lines 362-380). `pixels` is exactly what the
   game read from its memory: the ctypes buffer's contents WITHOUT the single zero byte that
   ctypes.create_string_buffer appends.
       key = raw_key(pixels, width, height, gl_format, gl_type)

3. A key is a plain str, compared for equality only.
"""
try:
    from hashlib import sha256 as _sha256
except ImportError:  # a packaged program may lack hashlib.py; the interpreter's built-in module is enough
    from _sha2 import sha256 as _sha256

CONTRACT = 'nemo-art-fingerprint/1'
# GL_COMPRESSED_{RGB,RGBA}_PVRTC_{4,2}BPPV1_IMG -> (bits per pixel, has alpha)
PVRTC_FORMATS = {0x8c00: (4, False), 0x8c01: (2, False), 0x8c02: (4, True), 0x8c03: (2, True)}


def pvrtc_payload_length(width, height, pixel_format):
    """Bytes of one PVRTC level: the same arithmetic as reference desktop/pvrtc_texture.py layout()."""
    bpp = PVRTC_FORMATS[pixel_format][0]
    padded_width = max(width, 16 if bpp == 2 else 8)
    padded_height = max(height, 8)
    return padded_width * padded_height * bpp // 8


def pvrtc_key(data, width, height, pixel_format):
    """Key of a compressed upload; `data` is bytes, bytearray or memoryview."""
    bpp = PVRTC_FORMATS[pixel_format][0]
    return 'pvrtc%d:%dx%d:%s' % (bpp, width, height, _sha256(data).hexdigest())


def raw_key(pixels, width, height, gl_format, gl_type):
    """Key of a plain upload; `pixels` is bytes, bytearray or memoryview (no trailing zero byte)."""
    return 'raw:%04x:%04x:%dx%d:%s' % (gl_format, gl_type, width, height, _sha256(pixels).hexdigest())


def self_test():
    """Fixed answers both sides must reproduce (python -I art_fingerprint.py prints them)."""
    return {
        'pvrtc_length_8x8_4bpp': pvrtc_payload_length(8, 8, 0x8c02),
        'pvrtc_length_8x8_2bpp': pvrtc_payload_length(8, 8, 0x8c03),
        'pvrtc_key_zero32': pvrtc_key(bytes(32), 8, 8, 0x8c02),
        'raw_key_rgba_2x1': raw_key(bytes([1, 2, 3, 4, 5, 6, 7, 8]), 2, 1, 0x1908, 0x1401),
    }


if __name__ == '__main__':
    for name, value in self_test().items():
        print(name, value)
