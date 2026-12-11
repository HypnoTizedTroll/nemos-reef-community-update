"""Bundle-list save speed-up - part of KL's local package for Nemo's Reef Revival (2026-12-09).

OPT-IN: it runs only when the environment has NEMO_FIX_BUNDLES exactly '1'. Otherwise apply() returns False and
changes nothing.

The cost (diagnosis/2026-12-09_perf2-study): at every start ResourceManager::saveCachedBundles writes the bundle list
(bundles.cache, 237,120 bytes) twice. Every string goes through CommonLittleEndianOutputStream::writeUTF8 (libsdr.so
0xa5a8f0), which hands the file ONE BYTE per call: writeByte -> write<signed char> -> LittleEndianFileOutputStream::
write -> fwrite(p, 1, 1, FILE*) -> the game's Python import road -> NativePlatform.stdio -> BufferedWriter.write.
About 456,000 such trips per start at ~10.7 us each: ~4.9 s of loading (letter L run 20261209-193234, frame 9).

What it does: one code hook on writeUTF8's first instruction. When r0 is a LittleEndianFileOutputStream whose FILE*
the runtime knows, backed by a plain io.BufferedWriter with nothing pushed back, the hook encodes the String exactly
as the game's code does (the UTF-8 length & 0xffff as 2 little-endian bytes; then 1, 2 or 3 bytes per UTF-16 unit,
0 as C0 80, surrogates one by one) and makes the SAME host calls the game's fwrites would make, in the same order:
one stream.file.write of the 2 length bytes, then one of each byte. Then it returns to the caller with r0 as the
game's last call leaves it (1, or 2 for an empty String). No guest memory is written; r1-r3, r12, LR and the flags
are not restored (scratch across a call); r4-r11 and SP are untouched.
A write that raises OSError/ValueError or comes back short: stdio's own error branch is repeated (errno word,
stream.error and the FILE flags, with the runtime's own word() and sync_file_flags()), and the game is placed where
its own fwrite would have left it: the frames of writeUTF8, writeByte/writeShort, write<T> and LittleEndian-
FileOutputStream::write as the game's code writes them, every register, and the PC on write<T>'s 'cmp r0, #count'.
The game's own code then throws its own IOException.
Anything else (another stream, an unknown FILE*, another kind of file, pushed-back bytes, an unreadable String or one
of more than 1M units): that call is left to the game's own code and counted by reason.

How it gets on: as nemo_local_questarrow.py (a frame_pacing.wait_for_frame wrapper finds the runtime at a frame end),
after checking the game's code (CODE_RANGES), the stream's vtable words and the fwrite import slot, the Python between
the guest's fwrite and the file (EXPECTED shapes, which classes define each method, nothing replaced on the runtime,
fwrite on no short road), and with the fast engine its hook code. Any difference: it stays off and says why. An error
inside the hook before anything is written: it switches itself off and the game's own code runs that call and every
later one. An error after the file was written is not hidden: it is raised as the game's own fwrite would raise it.
Counters for the session report: summary() (report key "bundles"). Undo: start without NEMO_FIX_BUNDLES=1 (nothing
is saved). uninstall() takes the hook and the frame wrapper off.
Runs on Python 3.12 to 3.14; standard library only.
"""
import collections
import io
import os
import struct
import sys
import time

VERSION = "KL local package 2026-12-09 / bundles 1 (writeUTF8 to a file: one Python step per string)"
SWITCH = "NEMO_FIX_BUNDLES"
BASE = 0x01000000                 # load address of libsdr.so in the guest (reference smoke_original.py:25)
ENTRY = BASE + 0xa5a8f0           # CommonLittleEndianOutputStream::writeUTF8(String const&), push {r3-r7,lr}
FILE_VPTR = BASE + 0xc29330       # vtable:LittleEndianFileOutputStream + 8, as its constructor stores it
# (vtable offset, word): write(p,off,n), writeByte, writeShort, writeUTF8 - the only slots writeUTF8's road uses
SLOTS = ((0x0c, BASE + 0xa5aecd), (0x14, BASE + 0x19084d), (0x20, BASE + 0x190945), (0x48, BASE + 0xa5a8f1))
FWRITE_GOT = BASE + 0xc30cd4      # the GOT word the fwrite PLT entry jumps through (also r12 after it)
MAX_UNITS = 0x100000
COST_US = 10.7                    # measured cost of one of the game's 1-byte fwrites, all in (L 20261209-193234, frame 9)
FILE_TYPES = (io.BufferedWriter,)  # what GuestFiles.open makes for "wb" and "ab"

# Where writeUTF8 calls (Thumb return addresses) and what the callees push; see dis_le_outstream.txt.
RET_EMPTY, RET_LENGTH, RET_ONE = BASE + 0xa5aa0f, BASE + 0xa5a94f, BASE + 0xa5a9b1
RET_TWO = (BASE + 0xa5a97b, BASE + 0xa5a98f)
RET_THREE = (BASE + 0xa5a9d5, BASE + 0xa5a9f1, BASE + 0xa5aa05)
WRITE_BYTE, WRITE_SHORT = BASE + 0x19084d, BASE + 0x190945        # r3 that writeByte / writeShort push
AFTER_BYTE, AFTER_SHORT = BASE + 0x190853, BASE + 0x19094b        # LR that write<a> / write<short> push
RESUME_BYTE, RESUME_SHORT = BASE + 0x1907f3, BASE + 0x1908eb      # 'cmp r0, #count' after LittleEndianFileOutputStream::write
FILE_WRITE = BASE + 0xa5aecd      # r4 of write<T>: LittleEndianFileOutputStream::write from the vtable
AFTER_FWRITE = BASE + 0xa5aedf    # LR left by LittleEndianFileOutputStream::write's blx to fwrite
SEARCH_FRAMES = 600
SEARCH_DEPTH = 24
MAX_NOTES = 20
MAX_KINDS = 8

# (library address, length, SHA-256 of the bytes in nemo.apk lib/armeabi/libsdr.so); no relocation falls inside any
# of them. Made by diagnosis/2026-12-08_questarrow-build/q_ranges.py.
CODE_RANGES = (
    (0xa5a8f0, 0x124, "ecc83c23a70ea03d2b9bad8757a982dbff189894975b5982b899eabaab0a9b51"),  # writeUTF8
    (0x19084c, 0x08, "7f15a8bb927d75998bd10765948d5026c544e40c6db451df74253d1e5cace7ad"),  # writeByte
    (0x1907dc, 0x70, "14d46d8bf8ec3b5d8ca60d63d98323ff530c4db5c3082520124906a2a397ba20"),  # write<signed char>
    (0x190944, 0x08, "7f15a8bb927d75998bd10765948d5026c544e40c6db451df74253d1e5cace7ad"),  # writeShort
    (0x1908d4, 0x70, "9b27f2498078d991943b8ea30b1ce3db3b89b9dad50d47e9a2e8b7297d505661"),  # write<short>
    (0xa5aecc, 0x14, "dc0544e2cf6dbd2724dc6ae19e973b64dc1ffbe0ba014524752372ebdc4d6e60"),  # LittleEndianFileOutputStream::write
    (0xa5aee0, 0x14, "9b7d8eafce22c17532439091e88d9d9a81feccebe0abf33f02d7bf32a70ffc91"),  # its close
    (0xa5af48, 0x104, "1bc42419c10f037b881959e3fbe74e3a40f10a10f719c20b9985b358c5d2a17b"),  # its constructor
    (0xb47c80, 0x0c, "4eb8be70076838eda7ce593965dcb953a7f0c9ffbb045ce23ca276d253d511aa"),  # veneer to fwrite's PLT entry
    (0x1752f0, 0x0c, "da231ba01ac727b0ee5e4c977d83869eb2e917bc4ebf83e6d05fa758969cf68e"),  # fwrite's PLT entry
)

# Shapes of the game's Python this file relies on, read from the INSTALLED bundle (Python 3.14) by
# diagnosis/2026-12-08_questarrow-build/q_shapes_any.py: file, first line, arguments, number and digest of names, number
# and digest of plain locals, digest of the constants. Where the reference compiled by 3.12 folds constants another
# way, the second digest is that one (names and locals are the same).
EXPECTED = {
    "native_platform:NativePlatform.import_call":
        ("native_platform.py", 1142, 5, 28, 0x0fadcd754055aabc, 15, 0xb9e8e768c0f353f8, (0x96945b3fb404c806, 0x90a60e9948726f6a)),
    "native_platform:NativePlatform.bind_import":
        ("native_platform.py", 691, 3, 3, 0x74749ab98fa9c612, 4, 0x9bd976b7effc5ab0, 0xcbf29ce484222325),
    "native_platform:NativePlatform.bind_import_chain":
        ("native_platform.py", 699, 3, 132, 0x7c9d15516724bb6d, 54, 0xba71c8c2338e1aea, (0x02b58619a91bdfbd, 0x5b5e749fb61c8b1c)),
    "native_platform:NativePlatform.stdio":
        ("native_platform.py", 1019, 3, 56, 0x1e412ae8603d4675, 20, 0x02490b0fda87b1e5, (0x82836485b72d6aca, 0xc5d1aa1f7051f2ed)),
    "native_platform:NativePlatform.sync_file_flags":
        ("native_platform.py", 1133, 3, 9, 0x7de6eb81a04710db, 6, 0x84dad8cacc8824a9, 0x04f9a05b98c5b40f),
    "native_platform:NativePlatform.return_value":
        ("native_platform.py", 677, 2, 3, 0xae8e49782b5e09e4, 2, 0x2c378864de68defc, 0xcbf29ce484222325),
    "native_platform:import_register_io.<locals>.ImportRegisterIO.return_value":
        ("native_platform.py", 201, 2, 12, 0x02c8ae1faa739680, 3, 0x0055c2f57eaecaee, 0x2d48362b84de7a22),
    "cooperative_platform:CooperativePlatform.bind_import":
        ("cooperative_platform.py", 213, 3, 33, 0xd2c66351a9bb294c, 12, 0x1dccf75261dfcc65, (0x0c3083cad9ac59da, 0x3a5e9c154278cdf4)),
    "cooperative_platform:CooperativePlatform.return_value":
        ("cooperative_platform.py", 93, 2, 8, 0x81348b1f1fcf047f, 3, 0xf6b12a2a729c9bdb, 0xcbf29ce484222325),
    "graphics_platform:GraphicsPlatform.bind_import":
        ("graphics_platform.py", 295, 3, 89, 0x6e482c7442f977cc, 51, 0x1438b7e1ad1e401a, (0x0981f50c80b71395, 0xd66f95760a3fa6e9)),
    "trace_startup:StartupProbe.word":
        ("trace_startup.py", 89, 3, 6, 0x68628af76124bbd9, 3, 0xdc8bf1a3228477f2, 0x04fd005b98c88d06),
    "guest_errno:from_host":
        ("guest_errno.py", 49, 1, 7, 0x2b60ae3aea4915d9, 3, 0xf403be011353bd49, 0xc4de1977b79db3ce),
    "guest_files:GuestFiles.stream":
        ("guest_files.py", 74, 2, 4, 0xf2830f39f5dc0628, 2, 0x7d1ed01c1c46c435, 0x01f26edd07678a2a),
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
_TWO = struct.Struct("<2I")
_UNIT = struct.Struct("<H")
_ONE = tuple(bytes((value,)) for value in range(256))
_ENTRY_NAMES = ("r3", "r4", "r5", "r6", "r7", "r8", "r9", "r10", "r11", "lr", "sp")
_clock = time.perf_counter

Plan = collections.namedtuple("Plan", "registers ret short stored")


class _State:
    def __init__(self):
        self.notes = None
        self.noted = 0
        self.applied = False
        self.state = "off"            # off / switched off / waiting / on / refused / gave up / failed / uninstalled
        self.why = None
        self.watching = False
        self.frames = 0
        self.frame_module = self.frame_original = self.frame_hook = None
        self.machine = self.handle = self.runtime = self.errno = None
        self.ids = self.entry_ids = None
        self.calls = self.strings = self.bytes = self.host_writes = 0
        self.write_errors = self.short_writes = self.errors = 0
        self.seconds = 0.0
        self.handed_over = {}


S = _State()


def _note(text):
    try:
        if S.notes is not None and S.noted < MAX_NOTES and len(S.notes) < 400:
            S.notes.append("bundles: " + str(text))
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
    """None when 'thing' has the shape recorded for 'key', else why not."""
    expected = EXPECTED.get(key)
    if expected is None:
        return "no expected shape is recorded for %s" % key
    code = getattr(thing, "__code__", thing)
    if not hasattr(code, "co_names"):
        return "%s was not found or is not a plain Python function" % key
    found = _shape(code)
    differs = [label for label, here, wanted in zip(_LABELS, found, expected)
               if not (here in wanted if type(wanted) is tuple else here == wanted)]
    if not differs:
        return None
    return "%s is not the version this file was written for (differs in: %s)" % (key, ", ".join(differs))


def _count(table, key):
    if key in table or len(table) < MAX_KINDS:
        table[key] = table.get(key, 0) + 1


# ---------------------------------------------------------------- what the game's code writes

def encode(raw):
    """(the 2-byte length field, the body) that writeUTF8 writes for the UTF-16LE code units 'raw'."""
    if not raw:
        return b"\0\0", b""
    low, high = raw[0::2], raw[1::2]
    if high.count(0) == len(high) and low.isascii() and 0 not in low:
        body = low
    else:
        out = bytearray()
        for (c,) in _UNIT.iter_unpack(raw):
            if 0 < c < 0x80:
                out.append(c)
            elif c < 0x800:
                out += bytes((0xc0 | (c >> 6), 0x80 | (c & 0x3f)))
            else:
                out += bytes((0xe0 | (c >> 12), 0x80 | ((c >> 6) & 0x3f), 0x80 | (c & 0x3f)))
        body = bytes(out)
    return _UNIT.pack(len(body) & 0xffff), body


def plan(raw, index, this, string, data, entry):
    """writeUTF8's state when it makes its call number 'index' (0 = the length): r4-r11, the return address its
    callee pushes, whether that callee is writeShort, and the 2 bytes write<T> leaves at its sp+6."""
    e = entry
    if not raw:
        return Plan({4: e["r8"], 5: this, 6: string, 7: e["r11"], 8: e["r8"], 9: e["r9"], 10: e["r10"],
                     11: e["r11"]}, RET_EMPTY, True, b"\0\0")
    length, _body = encode(raw)
    size = len(raw)
    if index == 0:
        return Plan({4: data, 5: this, 6: string, 7: 0x77f, 8: size, 9: e["r9"], 10: e["r10"], 11: e["r11"]},
                    RET_LENGTH, True, length)
    r9, r10, done = e["r9"], e["r10"], 0
    for offset in range(0, size, 2):
        c = raw[offset] | raw[offset + 1] << 8
        if 0 < c < 0x80:
            parts = ((c << 24, offset + 2, RET_ONE, c),)
        elif c < 0x800:
            parts = ((c, offset, RET_TWO[0], 0xc0 | (c >> 6)), (c & 0x3f, offset, RET_TWO[1], 0x80 | (c & 0x3f)))
        else:
            parts = ((c, offset, RET_THREE[0], 0xe0 | (c >> 12)),
                     (c, offset, RET_THREE[1], 0x80 | ((c >> 6) & 0x3f)),
                     ((c & 0x3f) | 0xffffff80, offset, RET_THREE[2], 0x80 | (c & 0x3f)))
        for part, (r4, r7, ret, byte) in enumerate(parts):
            if part and len(parts) == 3:
                r9, r10 = 0x3f, 0xffffff80
            done += 1
            if done == index:
                return Plan({4: r4, 5: this, 6: string, 7: r7, 8: size, 9: r9, 10: r10, 11: 0x77f}, ret, False,
                            bytes((length[0], byte)))
    raise ValueError("writeUTF8 makes no call number %d for this string" % index)


# ---------------------------------------------------------------- the hook

def _read(machine, address, size):
    try:
        return bytes(machine.mem_read(address, size))
    except Exception:
        return None


def _prepare(machine):
    """The job for this call, or why the game's own code should do it. Changes nothing."""
    st = S
    r0, r1 = st.ids[0], st.ids[1]
    this, string = machine.reg_read(r0), machine.reg_read(r1)
    head = _read(machine, this, 8)
    if head is None:
        return "unreadable"
    vptr, file_pointer = _TWO.unpack(head)
    if vptr != FILE_VPTR:
        return "another stream"
    runtime = st.runtime
    stream = runtime.files.streams.get(runtime.file_pointers.get(file_pointer))
    if stream is None:
        return "unknown FILE"
    if type(stream.file) not in FILE_TYPES:
        return "another file kind"
    pushback = getattr(stream, "pushback", None)
    if type(pushback) is not bytearray or pushback:
        return "pushback"
    header = _read(machine, string + 4, 8)
    if header is None:
        return "unreadable"
    data, length = _TWO.unpack(header)
    if length == 0 or length & 0x80000000:
        raw = b""
    elif length > MAX_UNITS:
        return "too long"
    else:
        raw = _read(machine, data, 2 * length)
        if raw is None:
            return "unreadable"
    length, body = encode(raw)
    return (runtime, this, string, data, file_pointer, stream, raw, length, body)


def _write(machine, job):
    """The game's fwrites of this String as the same host calls. Raises only what the game's own fwrite raises."""
    st = S
    runtime, this, string, data, file_pointer, stream, raw, length, body = job
    write = stream.file.write
    index = 0
    try:
        written = write(length)
        if written != 2:
            return _replay(machine, job, index, written, None)
        one = _ONE
        for index, byte in enumerate(body, 1):
            written = write(one[byte])
            if written != 1:
                return _replay(machine, job, index, written, None)
    except (OSError, ValueError) as error:
        return _replay(machine, job, index, 0, error)
    st.strings += 1
    st.bytes += 2 + len(body)
    st.host_writes += 1 + len(body)
    runtime.return_value(1 if raw else 2)


def _replay(machine, job, index, written, error):
    """Leave the game where its own fwrite number 'index' would: stdio's error branch, then the frames and registers
    of writeUTF8 -> writeByte/writeShort -> write<T> -> LittleEndianFileOutputStream::write returning 'written'."""
    st = S
    runtime, this, string, data, file_pointer, stream, raw = job[:7]
    st.host_writes += index + 1
    if error is not None:
        code = st.errno.from_host(error)
        runtime.word(runtime.errno_address, code)
        stream.error = code
        runtime.sync_file_flags(file_pointer, stream)
        st.write_errors += 1
    else:
        st.short_writes += 1
    result = (written // 1) & 0xffffffff
    try:
        ids = st.ids
        entry = dict(zip(_ENTRY_NAMES, (machine.reg_read(register) for register in st.entry_ids)))
        p = plan(raw, index, this, string, data, entry)
        if p.short:
            callee, after, resume, count = WRITE_SHORT, AFTER_SHORT, RESUME_SHORT, 2
        else:
            callee, after, resume, count = WRITE_BYTE, AFTER_BYTE, RESUME_BYTE, 1
        e, sp = entry, entry["sp"]
        machine.mem_write(sp - 56, struct.pack("<14I", p.registers[4], after, callee, p.ret, e["r8"], e["r9"],
                                               e["r10"], e["r11"], e["r3"], e["r4"], e["r5"], e["r6"], e["r7"],
                                               e["lr"]))
        machine.mem_write(sp - 74, p.stored)
        machine.mem_write(sp - 96, struct.pack("<4I", count, FILE_WRITE, this, resume))
        values = [1, count, count, FILE_WRITE] + [p.registers[n] for n in range(5, 12)] + [FWRITE_GOT, sp - 80]
        for register, value in zip(ids[1:14], values):
            machine.reg_write(register, value)
        machine.reg_write(ids[14], resume)
        runtime.return_value(result)
        machine.reg_write(ids[14], AFTER_FWRITE)
    except Exception as error:
        _fail("could not place the game after a failed write: %s" % _describe(error))
        raise


def _on_entry(machine, address, size, data):
    """Code hook on writeUTF8's first instruction."""
    st = S
    if st.state != "on":
        return
    st.calls += 1
    started = _clock()
    try:
        try:
            job = _prepare(machine)
        except Exception as error:
            _fail("internal error in the hook: %s" % _describe(error))
            return
        if type(job) is str:
            _count(st.handed_over, job)
            return
        _write(machine, job)
    finally:
        st.seconds += _clock() - started


def _fail(why):
    """Off for the rest of the session; the hook comes off at the next frame boundary (not inside itself)."""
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
    """None when the game's code in guest memory is the code this file was written for, else why not."""
    import hashlib
    for start, length, digest in CODE_RANGES:
        try:
            if hashlib.sha256(bytes(machine.mem_read(BASE + start, length))).hexdigest() != digest:
                return "the game's code at %#x is not the code this file was written for" % start
        except Exception as error:
            return "the game's code at %#x could not be read (%s)" % (start, _describe(error))
    return None


def _check_words(runtime):
    """None when the file stream's vtable and the fwrite slot hold what this file was written for, else why not."""
    machine = runtime.machine
    for offset, value in SLOTS:
        word = _read(machine, FILE_VPTR + offset, 4)
        if word is None or _WORD.unpack(word)[0] != value:
            return "the file stream's vtable word +%#x is not %#x" % (offset, value)
    word = _read(machine, FWRITE_GOT, 4)
    name = None if word is None else runtime.import_names.get(_WORD.unpack(word)[0])
    if name != "fwrite":
        return "the fwrite slot leads to %r, not to fwrite" % (name,)
    return None


def _definers(kind, name):
    return [klass for klass in kind.__mro__ if name in klass.__dict__]


def _plain(function):
    # The core frame timer measures stdio through a wrapper that calls the original with the same arguments.
    while getattr(function, "_nemo_measure", None) and getattr(function, "__wrapped__", None) is not None:
        function = function.__wrapped__
    return function


def _check_python(runtime):
    """None when the game's Python between the guest's fwrite and the file is the road this file repeats."""
    modules = sys.modules
    platform, cooperative = modules.get("native_platform"), modules.get("cooperative_platform")
    graphics, startup = modules.get("graphics_platform"), modules.get("trace_startup")
    if None in (platform, cooperative, graphics, startup):
        return "the game's platform modules are not loaded"
    native, coop, gfx = platform.NativePlatform, cooperative.CooperativePlatform, graphics.GraphicsPlatform
    kind = type(runtime)
    if _definers(kind, "bind_import") != [gfx, coop, native]:
        return "bind_import is defined by other classes than expected"
    if _definers(kind, "return_value")[:2] != [coop, native]:
        return "return_value is defined by other classes than expected"
    if _definers(kind, "import_call")[:1] != [native]:
        return "import_call is defined by another class than expected"
    for name in ("bind_import_chain", "stdio", "sync_file_flags"):
        if _definers(kind, name) != [native]:
            return "%s is defined by other classes than expected" % name
    if _definers(kind, "word")[:1] != [startup.StartupProbe]:
        return "word is defined by another class than expected"
    own = vars(runtime)
    for name in ("import_call", "bind_import_chain", "stdio", "sync_file_flags", "return_value", "word"):
        if name in own:
            return "%s was replaced on the runtime object" % name
    if "bind_import" in own and not getattr(own["bind_import"], "_nemo_callers", False):
        return "bind_import was replaced on the runtime object"
    checks = [("native_platform:NativePlatform." + name, native.__dict__[name])
              for name in ("import_call", "bind_import", "bind_import_chain", "sync_file_flags", "return_value")]
    checks += [("native_platform:NativePlatform.stdio", _plain(native.__dict__["stdio"])),
               ("cooperative_platform:CooperativePlatform.bind_import", coop.__dict__["bind_import"]),
               ("cooperative_platform:CooperativePlatform.return_value", coop.__dict__["return_value"]),
               ("graphics_platform:GraphicsPlatform.bind_import", gfx.__dict__["bind_import"]),
               ("trace_startup:StartupProbe.word", startup.StartupProbe.__dict__["word"]),
               ("guest_errno:from_host", getattr(getattr(platform, "errno", None), "from_host", None)),
               ("guest_files:GuestFiles.stream", getattr(type(getattr(runtime, "files", None)), "stream", None))]
    register_io = getattr(runtime, "register_io", None)
    if type(register_io).__name__ != "ImportRegisterIO":
        return "the register reader is not ImportRegisterIO"
    checks.append(("native_platform:import_register_io.<locals>.ImportRegisterIO.return_value",
                   type(register_io).__dict__.get("return_value")))
    for key, function in checks:
        problem = shape_problem(key, function)
        if problem:
            return problem
    if "fwrite" in getattr(platform, "COMMON_IMPORTS", {}):
        return "fwrite takes the short road of common imports"
    bridge = modules.get("compiled_bridge")
    if bridge is not None:
        for name, table in vars(bridge).items():
            if name.endswith("_OPERATIONS") and isinstance(table, dict) and "fwrite" in table:
                return "the compiled bridge handles fwrite itself (%s)" % name
    if not (isinstance(getattr(runtime, "file_pointers", None), dict) and isinstance(runtime.files.streams, dict)
            and isinstance(runtime.errno_address, int)):
        return "the runtime lacks a field the file calls need"
    return None


def _check_engine(machine):
    """None when no fast engine is chosen, or when its hook code is the version this file was written for."""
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
    """Add the hook. Returns None when on, else why it stays off. Called between frames only."""
    machine = runtime.machine
    for name in ("hook_add", "hook_del", "mem_read", "mem_write", "reg_read", "reg_write"):
        if not callable(getattr(machine, name, None)):
            return "the game's machine has no %s" % name
    if not callable(getattr(runtime, "return_value", None)):
        return "the runtime has no return_value"
    problem = _check_code(machine) or _check_words(runtime) or _check_python(runtime) or _check_engine(machine)
    if problem:
        return problem
    errno_table = getattr(sys.modules.get("native_platform"), "errno", None)
    if not callable(getattr(errno_table, "from_host", None)):
        return "the game's errno table is not loaded"
    unicorn = sys.modules.get("unicorn")
    if unicorn is None:
        import unicorn
    from unicorn import arm_const as a
    S.ids = tuple(getattr(a, "UC_ARM_REG_R%d" % n) for n in range(13)) + (a.UC_ARM_REG_SP, a.UC_ARM_REG_LR)
    S.entry_ids = S.ids[3:12] + (a.UC_ARM_REG_LR, a.UC_ARM_REG_SP)
    S.machine, S.runtime, S.errno = machine, runtime, errno_table
    S.handle = machine.hook_add(unicorn.UC_HOOK_CODE, _on_entry, begin=ENTRY, end=ENTRY)
    if _fast_engine() and S.handle not in getattr(machine, "_jit_hook_records", {}):
        _unhook()
        return "the fast engine would not see the hook (its hook recorder is not in place)"
    flush = getattr(machine, "ctl_flush_tb", None)
    if callable(flush):
        flush()   # code translated before the hook existed is translated again with it
    return None


def _unhook():
    machine, handle = S.machine, S.handle
    S.handle = None
    if machine is not None and handle is not None:
        try:
            machine.hook_del(handle)
        except Exception as error:
            _note("the hook could not be taken off: %s" % _describe(error))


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
    _note("on (%s): strings written to a file stream go to the file in one Python step each" % VERSION)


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
    wait_for_frame._nemo_bundles = True
    return wait_for_frame


# ---------------------------------------------------------------- apply / uninstall / summary

def apply(notes=None):
    """Arm the speed-up if NEMO_FIX_BUNDLES is exactly '1'. True when waiting or on. Never raises."""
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
        if getattr(current, "_nemo_bundles", False):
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
    """Take the hook and the frame wrapper off. Never raises."""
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
    """The 'bundles' entry of the session report: plain JSON values only. Never raises."""
    try:
        spent = S.seconds * 1000.0
        return {"version": VERSION, "switch": SWITCH, "state": S.state, "why": S.why, "frames_waited": S.frames,
                "hook_on": S.handle is not None, "calls": S.calls, "strings": S.strings, "bytes": S.bytes,
                "host_writes": S.host_writes, "handed_over": dict(S.handed_over), "write_errors": S.write_errors,
                "short_writes": S.short_writes, "errors": S.errors, "time_ms": round(spent, 3),
                "est_saved_ms": round(S.host_writes * COST_US / 1000.0 - spent, 3)}
    except Exception as error:
        return {"version": VERSION, "error": _describe(error)}
