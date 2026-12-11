"""Layout-file cache for the collection book and the shop - part of KL's local package for Nemo's Reef Revival
(2026-12-07).

OPT-IN: it runs only when the environment has NEMO_FIX_UICACHE exactly '1'. Otherwise apply() leaves one note and
returns False: no hook, no wrapper, no file, nothing mapped, and nothing is imported beyond os and sys.

Why: opening the collection book builds every sticker from the same small layout file (album_stickers_item.bin,
1,985 bytes); the shop does the same per card. Each time, the game's UiLoader::load (libsdr.so 0x996a84) opens
the file inside the APK again and its parser reads it a few bytes at a time. Every one of those tiny reads
(Zip::File::read 0xa67c5c) takes the zip mutex (pthread_mutex_lock + unlock: two slow emulated system calls),
runs zip_fread -> inflate in the emulated CPU, and calls crc32, which the game answers with a Python hook
(reference desktop/checksum_acceleration.py). Hundreds of reads per sticker, hundreds of stickers per opening.

What it changes (and nothing else):
  At one code hook - the instruction right after UiLoader::load's call to Resolver::openFileBE (0x996ab8), where
  [sp] holds the new stream and r6 the file name - a stream of the plain kind (BigEndianZipInputStream over the
  game's one APK Zip, position 0, size up to 64 KiB, libzip state untouched) gets its vtable pointer set to a COPY
  of the game's own vtable in this module's memory region. The copy differs in one slot, read (+0xc):
    WATCH  calls the game's own read (unchanged result for the game), checks that it returned
           min(length, size - position) and moved the File's position by that much, and copies the bytes it
           returned into a scratch buffer. Used to LEARN a file (first full read) and to COMPARE later openings.
    SERVE  copies the bytes from the learned copy and moves the File's position exactly as Zip::File::read does,
           and returns the same count. No mutex, no zip_fread, no inflate, no crc32 for that stream.
  Every other slot (destructor, eof, size, seek, readInt ...) is the game's own, so the stream is destroyed by the
  game as usual (its destructor writes the real vtable back; zip_fclose frees the untouched libzip state).
  Files are keyed by (name, size, CRC-32 and method from the zip directory, which Zip object): only files inside
  the read-only APK; anything from the data or cache folders (another stream kind) is never touched.

Self-check and audits: a file is learned from the game's own reads; it is served only after it was COMPARED equal
(every byte, every count) on ENTRY_CHECKS later openings, and nothing is served before SELF_CHECK_OPENINGS equal
openings with SELF_CHECK_READS reads in total. After that, one in AUDIT_EVERY openings is compared again.
ANY difference, unexpected count or position, or internal error switches it off for the session: no new stream is
touched (streams already being served finish from the same verified bytes), the hook comes off at the next frame
boundary, one note is left and a numbers-only file is written:
    %LOCALAPPDATA%/NemosReef/reports/uicache_diff_<date-time>.json
Different on purpose: a served stream's libzip state stays at the start, so inflate never allocates its 32 KiB
window for it and the zip buffer is not refilled: the game's heap sees fewer malloc/free pairs. The guest never
reads that state again (seek is not implemented in the game; close/destructor only free it).

The region (1 MiB at the first free of REGIONS) is mapped once and never unmapped: a live stream may point at it.
Counters for the session report: summary(). Undo: start the game without NEMO_FIX_UICACHE=1.
Runs on Python 3.12 to 3.14; standard library only (os, sys, struct, time; when on: hashlib, json, unicorn).
"""
import os
import sys

VERSION = "KL local package 2026-12-07 / layout-file cache 1"
SWITCH = "NEMO_FIX_UICACHE"

BASE = 0x01000000                  # load address of libsdr.so in the guest (reference smoke_original.py:25)
HOOK = BASE + 0x996ab8             # UiLoader::load: instruction after 'bl Resolver::openFileBE'; [sp] = stream, r6 = &name
BEZIS_VTABLE = BASE + 0xc29500     # vtable for sdr::io::BigEndianZipInputStream (vptr = this + 8)
BEZIS_VTABLE_GOT = BASE + 0xc3054c
FILE_VTABLE = BASE + 0xc29390      # vtable for sdr::io::Zip::File
FILE_VTABLE_GOT = BASE + 0xc3052c
ZIP_POINTER_GOT = BASE + 0xc30510  # GOT word holding &Resolver::_zip
ZIP_POINTER = BASE + 0xfcca1c      # Resolver::_zip (the APK's sdr::io::Zip*)
READ_SLOT = 0xc                    # vtable slot of read(void*, unsigned, unsigned)

# The 24 words of the BigEndianZipInputStream vtable in libsdr.so (each relocated by BASE in the guest; 0 stays 0).
VTABLE_WORDS = (0x0, 0xc294f0, 0xa67b85, 0xa67be1, 0xa67bc9, 0xa67ca1, 0xa67d15, 0xa6765d, 0xa676b1, 0xa67709,
                0xa67761, 0xa677c5, 0xa67829, 0xa6789d, 0xa67911, 0xa67985, 0xa679f9, 0xa67a61, 0xa67ac9, 0xa67b3d,
                0xa5a72d, 0xa5a681, 0xa67bf5, 0xa67ded)

# (library address, length, SHA-256 of the bytes in nemo.apk lib/armeabi/libsdr.so); no relocation falls inside any
# of them, so guest memory must hold the same bytes. Made by diagnosis/2026-12-07_uicache/q_fingerprint.py.
CODE_RANGES = (
    (0x996a84, 0x150, "a9dc46fec9d46b6b6f0632cacd36d2ff2b9333ab966cbe08e016eecd9dfcbbfd"),  # UiLoader::load (the hook site)
    (0xa5d040, 0x180, "7742843a5470cb9ad846d664532a8f1b99b7ac736b608209506a780f90fdd6ea"),  # Resolver::openFileBE
    (0xa5d7c0, 0x114, "18834545b2266a1fdd041ceca2ca3ea66e913df22f200fcb658673a599aa09c9"),  # Zip::openFile (File layout)
    (0xa67b84, 0x270, "2e43f5bd9bc1bab1a6beb3b4ece1bd98ae2226813d186f8edbd833492db34b85"),  # BEZIS + Zip::File::read
    (0xa68108, 0x16c, "f1d9666d1787441fe63a90d13fc9d4de3620dc86402e99e71fa0bcce9d8e65a9"),  # zip_fread
    (0xa5d5fc, 0x050, "79838e1f552728c6396d291167f8d695908db7780c560b917438a086d7a6a789"),  # Zip::File destructors
)

REGIONS = (0x0F000000, 0x0F400000, 0x15000000, 0x16000000)   # first free one is used (guestcalls: 0x0C-0x0E000000)
REGION_SIZE = 0x100000
SLOTS_AT, SLOT_SIZE, SLOT_COUNT = 0x1000, 0x80, 64
VTABLE_BYTES = 0x60                # 8 bytes of header + 22 slots; vptr = slot + 8; record = vptr + 0x58 = slot + 0x60
SCRATCH_AT, SCRATCH_SIZE, SCRATCH_COUNT = 0x4000, 0x10000, 4
CONTENT_AT = SCRATCH_AT + SCRATCH_SIZE * SCRATCH_COUNT
MAX_FILE = SCRATCH_SIZE            # larger files are handed over
MAX_NAME_UNITS = 260
MAX_ENTRIES = 512
SELF_CHECK_OPENINGS = 12           # equal compared openings needed before anything is served
SELF_CHECK_READS = 1000            # ... with at least this many compared reads in total
ENTRY_CHECKS = 2                   # equal compared openings of a file before that file is served
AUDIT_EVERY = 50                   # after that, every so many servable openings are compared instead
LEARN_TRIES = 3                    # openings that stop before the file's end, after which a file is left alone
SEARCH_TRIES = 600
SEARCH_DEPTH = 8
TOP_FRAMES = 10
TOP_FILES = 12
MAX_NOTES = 40
FLAG_SERVE, FLAG_WATCH = 1, 2

# BEGIN GENERATED ROUTINES (tests/package/uicache/uicache_asm.py --write; do not edit by hand)
CODE = (
    0xe92d4070, 0xe590c000, 0xe28cc058, 0xe5904004, 0xe5945010, 0xe5946014,
    0xe3560000, 0x1a000017, 0xe59c6004, 0xe1550006, 0x8a000014, 0xe0466005,
    0xe1530006, 0x31a06003, 0xe59ce000, 0xe08ee005, 0xe0811002, 0xe0855006,
    0xe5845010, 0xe59c2014, 0xe2822001, 0xe58c2014, 0xe59c2018, 0xe0822006,
    0xe58c2018, 0xe1b00006, 0x0a000003, 0xe4de2001, 0xe4c12001, 0xe2566001,
    0x1afffffb, 0xe8bd8070, 0xe59c2010, 0xe3822001, 0xe58c2010, 0xe3a00000,
    0xe8bd8070, 0xe92d47f0, 0xe0815002, 0xe1a06003, 0xe5907000, 0xe2877058,
    0xe5908004, 0xe5989010, 0xe598a014, 0xe597c00c, 0xe12fff3c, 0xe5971014,
    0xe2811001, 0xe5871014, 0xe35a0000, 0x1a000020, 0xe5981014, 0xe3510000,
    0x1a00001d, 0xe5972004, 0xe1590002, 0x8a00001a, 0xe0422009, 0xe1560002,
    0x31a02006, 0xe1500002, 0x1a000015, 0xe0893000, 0xe5981010, 0xe1510003,
    0x1a000011, 0xe5972008, 0xe1530002, 0x8a00000e, 0xe597201c, 0xe1530002,
    0x8587301c, 0xe5972018, 0xe0822000, 0xe5872018, 0xe5971000, 0xe0811009,
    0xe1b02000, 0x0a000003, 0xe4d53001, 0xe4c13001, 0xe2522001, 0x1afffffb,
    0xe8bd87f0, 0xe5971010, 0xe3811002, 0xe5871010, 0xe8bd87f0,
)
ENTRY = {"serve": 0x0, "watch": 0x94}
# END GENERATED ROUTINES


class _Doubt(Exception):
    """Something does not look as the static reading says: switch off for the session."""


class _Slot:
    __slots__ = ("index", "address", "vptr", "record", "busy", "stream", "mode", "entry", "scratch", "audit",
                 "frames")

    def __init__(self, index, address):
        self.index, self.address = index, address
        self.vptr, self.record = address + 8, address + VTABLE_BYTES
        self.busy, self.stream, self.mode, self.entry, self.scratch, self.audit, self.frames = (
            False, 0, None, None, None, False, 0)


class _Entry:
    __slots__ = ("name", "size", "crc", "method", "zip", "state", "content", "address", "equal", "served",
                 "openings", "tries", "learning")

    def __init__(self, name, size, crc, method, zip_):
        self.name, self.size, self.crc, self.method, self.zip = name, size, crc, method, zip_
        self.state = "new"          # new | partial | ready | full
        self.content = self.address = None
        self.equal = self.served = self.openings = self.tries = 0
        self.learning = False


COUNTERS = (
    "calls",                  # UiLoader::load openings seen while installed
    "learned",                # files learned completely from the game's own reads
    "learned_partial",        # learning openings that stopped before the file's end (nothing kept)
    "compared",               # openings watched and compared with the learned copy
    "equal",                  # of them equal (every byte and count)
    "different",              # of them not (the first one switches it off)
    "served",                 # openings answered from the learned copy
    "audits",                 # compared openings after serving had started
    "handed_over",            # openings left to the game untouched (reasons in handed_over_reasons)
    "passed_while_off",       # openings seen after a switch-off
    "served_reads",           # read calls answered from the learned copy
    "served_bytes",
    "watched_reads",          # read calls of the game watched (learning and comparing)
    "compared_reads",
    "entries",                # files in the cache
    "cache_bytes",
    "slots_busy_max",
    "anomalies",              # a routine flagged a count or position it did not expect (switches it off)
    "errors",                 # internal errors (each switches it off)
    "time_us",                # microseconds spent in this module's hook and frame-boundary work
    "frames",
    "frames_with_openings",
    "openings_per_frame_max",
    "mutex_calls_avoided_est",  # 2 per served read (pthread_mutex_lock + unlock in Zip::File::read)
    "crc_hooks_avoided_est",    # 1 per served read with bytes (crc32 in zip_fread)
)


class _State:
    def __init__(self):
        self.reset()

    def reset(self):
        self.applied = False
        self.phase = "off"            # off | wait (no runtime yet) | check | on | stopped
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
        self.scratch_free = []
        self.content_next = 0
        self.entries = {}
        self.zip_seen = None
        self.bezis_vptr = self.file_vptr = None
        self.code_words_original_read = 0
        self.regs = None
        self.equal_openings = 0
        self.since_audit = 0
        self.diff_written = None
        self.reports_folder = None    # tests put a folder here
        self.clock = None
        self.c = dict.fromkeys(COUNTERS, 0)
        self.hand_reasons = {}
        self.frames = []              # (openings, frame number, served reads, microseconds)
        self.frame_openings = self.frame_served = self.frame_us = 0


S = _State()


def _note(text, force=False):
    try:
        notes = S.notes
        if notes is not None and (force or S.noted < MAX_NOTES) and len(notes) < 400:
            notes.append("layout-file cache: " + str(text))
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


def _words(machine, address, count):
    import struct
    if not 0 <= address <= 0x100000000 - 4 * count:
        raise _Doubt("address out of range")
    return struct.unpack("<%dI" % count, bytes(machine.mem_read(address, 4 * count)))


def _pack(*values):
    import struct
    return struct.pack("<%dI" % len(values), *[value & 0xffffffff for value in values])


# ---------------------------------------------------------------- the hook

def _on_open(machine, address, size, data):
    """Code hook after Resolver::openFileBE inside UiLoader::load. Never raises; on any doubt the game's way runs."""
    started = _clock_us()
    try:
        _open(machine)
    except _Doubt as reason:
        _switch_off("doubt at a file opening: %s" % reason)
    except Exception as error:
        S.c["errors"] += 1
        _switch_off("error at a file opening: %s" % _describe(error))
    finally:
        spent = int(_clock_us() - started)
        S.c["time_us"] += spent
        S.frame_us += spent


def _hand(reason):
    S.c["handed_over"] += 1
    S.hand_reasons[reason] = S.hand_reasons.get(reason, 0) + 1


def _registers(machine):
    try:
        return machine.reg_read_batch(S.regs)
    except AttributeError:
        return [machine.reg_read(register) for register in S.regs]


def _open(machine):
    c = S.c
    c["calls"] += 1
    S.frame_openings += 1
    if S.phase != "check" and S.phase != "on":
        c["passed_while_off"] += 1
        return
    _collect(machine)
    if S.phase != "check" and S.phase != "on":
        c["passed_while_off"] += 1
        return
    sp, name_pointer = _registers(machine)
    stream = _words(machine, sp, 1)[0]
    if not stream:
        _hand("no stream")
        return
    vptr, file_ = _words(machine, stream, 2)
    if vptr != S.bezis_vptr:
        _hand("not a plain stream from the APK")
        return
    if not file_:
        _hand("stream without a file")
        return
    file_vptr, zip_, zip_file, _, position_low, position_high, size, size_high = _words(machine, file_, 8)
    if file_vptr != S.file_vptr:
        _hand("stream without a zip file")
        return
    if zip_ != _words(machine, ZIP_POINTER, 1)[0] or not zip_:
        _hand("not the game's APK")
        return
    if zip_ != S.zip_seen:
        if S.zip_seen is not None and S.entries:
            _note("the game's APK object changed; the %d learned files are forgotten" % len(S.entries))
            S.entries = {}
        S.zip_seen = zip_
    if position_low or position_high:
        _hand("already read")
        return
    if size_high or not size:
        _hand("empty")
        return
    if size > MAX_FILE:
        _hand("larger than %d bytes" % MAX_FILE)
        return
    if not zip_file:
        _hand("no zip state")
        return
    zip_error, _, _, flags, method, _, bytes_left, _, _, crc = _words(machine, zip_file + 4, 10)
    if zip_error or flags & 1 or bytes_left != size:
        _hand("zip state not fresh")
        return
    name = _read_name(machine, name_pointer)
    if name is None:
        _hand("name not readable")
        return
    key = (name, size, crc, method, zip_)
    entry = S.entries.get(key)
    if entry is None:
        if len(S.entries) >= MAX_ENTRIES or CONTENT_AT + S.content_next + size > REGION_SIZE:
            _hand("cache full")
            return
        entry = _Entry(name, size, crc, method, zip_)
        S.entries[key] = entry
        c["entries"] = len(S.entries)
    entry.openings += 1
    slot = _free_slot()
    if slot is None:
        _hand("no free slot")
        return
    audit = False
    if entry.state != "ready":
        if entry.state == "full":
            _hand("cache full")
            return
        if entry.learning:
            _hand("being learned")
            return
        if entry.tries >= LEARN_TRIES:
            _hand("not read to its end")
            return
        mode = "learn"
    elif S.phase == "check" or entry.equal < ENTRY_CHECKS:
        mode = "compare"
    else:
        S.since_audit += 1
        if S.since_audit >= AUDIT_EVERY:
            S.since_audit = 0
            mode, audit = "compare", True
        else:
            mode = "serve"
    scratch = None
    if mode != "serve":
        if not S.scratch_free:
            _hand("no free scratch buffer")
            return
        scratch = S.scratch_free.pop()
    _assign(machine, slot, stream, entry, mode, scratch, audit, size)


def _read_name(machine, pointer):
    """The UTF-16 units of the sdr::String at pointer (data +4, length +8), as bytes; None when out of limits."""
    if not pointer:
        return None
    data, length = _words(machine, pointer + 4, 2)
    if length > MAX_NAME_UNITS or (length and not data):
        return None
    return bytes(machine.mem_read(data, 2 * length)) if length else b""


def _free_slot():
    for slot in S.slots:
        if not slot.busy:
            return slot
    return None


def _assign(machine, slot, stream, entry, mode, scratch, audit, size):
    region = S.region
    if mode == "serve":
        data, routine = entry.address, region + ENTRY["serve"]
    else:
        data, routine = scratch, region + ENTRY["watch"]
    original = S.code_words_original_read
    # record first, then the read slot, and the stream's vptr last (the guest is stopped in this hook anyway)
    machine.mem_write(slot.record, _pack(data, size, SCRATCH_SIZE, original, 0, 0, 0, 0))
    machine.mem_write(slot.vptr + READ_SLOT, _pack(routine))
    machine.mem_write(stream, _pack(slot.vptr))
    slot.busy, slot.stream, slot.mode, slot.entry, slot.scratch, slot.audit, slot.frames = (
        True, stream, mode, entry, scratch, audit, 0)
    if mode == "learn":
        entry.learning = True
    elif mode == "compare" and audit:
        S.c["audits"] += 1
    busy = sum(1 for each in S.slots if each.busy)
    if busy > S.c["slots_busy_max"]:
        S.c["slots_busy_max"] = busy


# ---------------------------------------------------------------- evaluating finished streams

def _collect(machine):
    """Evaluate every slot whose stream no longer points at it (the game destroyed it); free those slots."""
    for slot in S.slots:
        if not slot.busy:
            continue
        if _words(machine, slot.stream, 1)[0] == slot.vptr:
            continue                                  # still alive (parse not finished yet)
        _evaluate(machine, slot)


def _release(slot):
    if slot.scratch is not None:
        S.scratch_free.append(slot.scratch)
    if slot.mode == "learn" and slot.entry is not None:
        slot.entry.learning = False
    slot.busy, slot.stream, slot.mode, slot.entry, slot.scratch, slot.audit = False, 0, None, None, None, False


def _evaluate(machine, slot):
    c = S.c
    data, size, _, _, flags, reads, total, extent = _words(machine, slot.record, 8)
    entry, mode = slot.entry, slot.mode
    try:
        if mode == "serve":
            c["served"] += 1
            c["served_reads"] += reads
            c["served_bytes"] += total
            c["mutex_calls_avoided_est"] += 2 * reads
            c["crc_hooks_avoided_est"] += reads
            entry.served += 1
            S.frame_served += reads
            if flags:
                c["anomalies"] += 1
                _write_difference("served stream met a position it cannot answer", slot, flags, reads, total,
                                  extent, None)
                _switch_off("a served stream met a position it cannot answer (flags %d)" % flags)
            return
        c["watched_reads"] += reads
        if flags:
            c["anomalies"] += 1
            _write_difference("the game's own read did not return what was expected", slot, flags, reads, total,
                              extent, None)
            _switch_off("the game's own read did not return min(length, bytes left) or did not move the position "
                        "by it (flags %d)" % flags)
            return
        if total != extent or extent > size:
            raise _Doubt("watched bytes %d do not match the highest position %d" % (total, extent))
        seen = bytes(machine.mem_read(slot.scratch, extent)) if extent else b""
        if mode == "learn":
            if extent == entry.size == size and CONTENT_AT + S.content_next + extent > REGION_SIZE:
                entry.state = "full"            # made while there was room; others filled the area since
            elif extent == entry.size == size:
                address = S.region + CONTENT_AT + S.content_next
                machine.mem_write(address, seen)
                if bytes(machine.mem_read(address, extent)) != seen:
                    raise _Doubt("the learned copy did not read back equal")
                S.content_next += (extent + 15) & ~15
                entry.content, entry.address, entry.state = seen, address, "ready"
                c["learned"] += 1
                c["cache_bytes"] = S.content_next
            else:
                entry.state = "partial"
                entry.tries += 1
                c["learned_partial"] += 1
            return
        c["compared"] += 1
        c["compared_reads"] += reads
        if seen != entry.content[:extent]:
            c["different"] += 1
            _write_difference("the game's bytes differ from the learned copy", slot, flags, reads, total, extent,
                              seen)
            _switch_off("the game's bytes differed from the learned copy")
            return
        c["equal"] += 1
        entry.equal += 1
        S.equal_openings += 1
        if (S.phase == "check" and S.equal_openings >= SELF_CHECK_OPENINGS
                and c["compared_reads"] >= SELF_CHECK_READS):
            S.phase = "on"
            S.since_audit = 0
            _note("serving after %d equal openings (%d compared reads)" % (S.equal_openings, c["compared_reads"]))
    finally:
        _release(slot)


def _write_difference(problem, slot, flags, reads, total, extent, seen):
    """One file per session: sizes, offsets and counts only (no bytes, no names)."""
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
        path = os.path.join(folder, "uicache_diff_%s.json" % stamp)
        entry = slot.entry
        first = differing = None
        if seen is not None and entry is not None and entry.content is not None:
            known = entry.content[:len(seen)]
            positions = [index for index in range(len(seen)) if seen[index] != known[index]]
            differing = len(positions)
            first = positions[0] if positions else None
        record = {"version": VERSION, "time": time.strftime("%Y-%m-%d %H:%M:%S"), "problem": problem,
                  "mode": slot.mode, "audit": slot.audit, "flags": flags, "reads": reads, "bytes": total,
                  "extent": extent, "file_size": None if entry is None else entry.size,
                  "name_units": None if entry is None else len(entry.name) // 2,
                  "first_differing_offset": first, "differing_bytes": differing,
                  "entry_equal_before": None if entry is None else entry.equal,
                  "entry_served_before": None if entry is None else entry.served,
                  "counters": dict(S.c)}
        with open(path, "w", encoding="utf-8") as output:
            output.write(json.dumps(record, indent=1) + "\n")
        S.diff_written = path
    except Exception as error:
        _note("the difference file could not be written: %s" % _describe(error))


def _switch_off(reason):
    """No new stream is touched for the rest of the session. The hook comes off at the next frame boundary."""
    try:
        if S.phase in ("off", "stopped"):
            return
        S.phase = "stopped"
        S.stop_reason = str(reason)[:300]
        S.unhook_pending = True
        _note("switched off for this session, the game's own reads run from now on: %s" % S.stop_reason,
              force=True)
    except Exception:
        pass


# ---------------------------------------------------------------- install

def _check_code(machine):
    import hashlib
    for address, length, digest in CODE_RANGES:
        if hashlib.sha256(bytes(machine.mem_read(BASE + address, length))).hexdigest() != digest:
            return "the game's code at %#x is not the code this shortcut was written for" % address
    return None


def _free_region(machine):
    regions = [(start, end) for start, end, _ in machine.mem_regions()]
    for candidate in REGIONS:
        last = candidate + REGION_SIZE - 1
        if all(end < candidate or start > last for start, end in regions):
            return candidate
    return None


def _install(runtime):
    """Map the region, write the routines and the vtable copies, put the hook on. Between frames only.
    Returns None when on, else the reason it stays off."""
    machine = runtime.machine
    for name in ("hook_add", "hook_del", "mem_read", "mem_write", "mem_map", "mem_regions", "reg_read"):
        if not callable(getattr(machine, name, None)):
            return "the game's machine has no %s" % name
    if not CODE or len(CODE) * 4 > SLOTS_AT:
        return "the routines are missing"
    problem = _check_code(machine)
    if problem:
        return problem
    if _words(machine, BEZIS_VTABLE_GOT, 1)[0] != BEZIS_VTABLE:
        return "the stream vtable is not where the static reading says"
    if _words(machine, FILE_VTABLE_GOT, 1)[0] != FILE_VTABLE:
        return "the zip file vtable is not where the static reading says"
    if _words(machine, ZIP_POINTER_GOT, 1)[0] != ZIP_POINTER:
        return "Resolver::_zip is not where the static reading says"
    vtable = _words(machine, BEZIS_VTABLE, len(VTABLE_WORDS))
    if list(vtable) != [(word + BASE) if word else 0 for word in VTABLE_WORDS]:
        return "the stream vtable does not hold the routines the static reading says"
    region = _free_region(machine)
    if region is None:
        return "no free address range for the cache"
    unicorn = sys.modules.get("unicorn")
    if unicorn is None:
        import unicorn
    from unicorn import arm_const
    machine.mem_map(region, REGION_SIZE)
    S.region = region
    code = _pack(*CODE)
    machine.mem_write(region, code)
    template = _pack(*vtable)
    S.slots = []
    for index in range(SLOT_COUNT):
        slot = _Slot(index, region + SLOTS_AT + index * SLOT_SIZE)
        machine.mem_write(slot.address, template + bytes(SLOT_SIZE - VTABLE_BYTES))
        S.slots.append(slot)
    if bytes(machine.mem_read(region, len(code))) != code:
        return "the routines did not read back equal"
    S.scratch_free = [region + SCRATCH_AT + index * SCRATCH_SIZE for index in range(SCRATCH_COUNT)]
    S.content_next = 0
    S.bezis_vptr, S.file_vptr = BEZIS_VTABLE + 8, FILE_VTABLE + 8
    S.code_words_original_read = vtable[2 + READ_SLOT // 4]
    S.regs = [arm_const.UC_ARM_REG_SP, arm_const.UC_ARM_REG_R6]
    S.runtime, S.machine = runtime, machine
    S.handles = [machine.hook_add(unicorn.UC_HOOK_CODE, _on_open, begin=HOOK, end=HOOK)]
    if os.environ.get("NEMO_CPU_BACKEND", "unicorn") == "dynarmic":
        records = getattr(machine, "_jit_hook_records", None)
        if not isinstance(records, dict) or any(handle not in records for handle in S.handles):
            _unhook()
            return "the fast engine would not see the hook (its hook recorder is not in place)"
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
    """At each frame boundary (outside the game's code): install once; evaluate finished streams; counters."""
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
            _note("hook on at %#x, region %#x; learning and comparing before serving" % (HOOK, S.region),
                  force=True)
        return
    started = _clock_us()
    try:
        if S.slots and S.machine is not None:
            try:
                _collect(S.machine)
            except _Doubt as reason:
                _switch_off("doubt at a frame boundary: %s" % reason)
            for slot in S.slots:
                if slot.busy:
                    slot.frames += 1
        if S.handles or S.slots:
            c["frames"] += 1
            if S.frame_openings:
                c["frames_with_openings"] += 1
                if S.frame_openings > c["openings_per_frame_max"]:
                    c["openings_per_frame_max"] = S.frame_openings
                frames = S.frames
                frames.append((S.frame_openings, c["frames"], S.frame_served, S.frame_us))
                if len(frames) > TOP_FRAMES:
                    frames.sort(reverse=True)
                    del frames[TOP_FRAMES:]
        S.frame_openings = S.frame_served = S.frame_us = 0
        if S.unhook_pending:
            S.unhook_pending = False
            _unhook()
    finally:
        c["time_us"] += int(_clock_us() - started)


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
    wait_for_frame._nemo_uicache = True
    return wait_for_frame


# ---------------------------------------------------------------- public

def summary():
    """The cache's entry for the session report."""
    try:
        c = dict(S.c)
        files = sorted(S.entries.values(), key=lambda entry: (-entry.served, -entry.openings))[:TOP_FILES]
        return {
            "version": VERSION, "applied": S.applied, "phase": S.phase, "stopped_because": S.stop_reason,
            "region": None if S.region is None else "%#x" % S.region,
            "counters": c,
            "self_check": {"equal_openings": S.equal_openings, "needed": SELF_CHECK_OPENINGS,
                           "compared_reads": c["compared_reads"], "reads_needed": SELF_CHECK_READS,
                           "per_file": ENTRY_CHECKS, "audit_every": AUDIT_EVERY},
            "handed_over_reasons": dict(S.hand_reasons),
            "files": [{"name": entry.name.decode("utf-16-le", "replace"), "size": entry.size, "state": entry.state,
                       "openings": entry.openings, "equal": entry.equal, "served": entry.served}
                      for entry in files],
            "busy_slots": sum(1 for slot in S.slots if slot.busy),
            "busiest_frames": [{"frame": frame, "openings": openings, "served_reads": served,
                                "ms_in_cache": round(us / 1000.0, 1)}
                               for openings, frame, served, us in sorted(S.frames, reverse=True)],
            "difference_file": S.diff_written,
        }
    except Exception as error:
        return {"version": VERSION, "error": _describe(error)}


def uninstall():
    """Take the hook and the frame wrapper off (call between frames). The region stays mapped. Never raises."""
    try:
        if S.phase in ("check", "on", "wait"):
            S.phase = "stopped"
            S.stop_reason = S.stop_reason or "uninstall()"
        if S.handles:
            _unhook()
        module, wrapper = S.frame_module, S.frame_wrapper
        if module is not None and wrapper is not None and getattr(module, "wait_for_frame", None) is wrapper:
            module.wait_for_frame = S.frame_previous
            S.frame_wrapper = None
    except Exception as error:
        _note("uninstall: %s" % _describe(error))


def apply(notes=None):
    """Switch the cache on if NEMO_FIX_UICACHE is exactly '1'. Returns True when it is waiting or on. Never raises."""
    try:
        if notes is not None:
            S.notes = notes
        if S.applied:
            return S.phase in ("wait", "check", "on")
        if os.environ.get(SWITCH) != "1":
            _note("off (%s is not 1)" % SWITCH, force=True)
            return False
        import frame_pacing
        current = frame_pacing.wait_for_frame
        if getattr(current, "_nemo_uicache", False):
            return False
        wrapper = _make_frame_hook(current)
        S.frame_module, S.frame_previous, S.frame_wrapper = frame_pacing, current, wrapper
        S.phase = "wait"
        frame_pacing.wait_for_frame = wrapper
        S.applied = True
        _note("on, %s; serves a layout file only after %d equal openings" % (VERSION, SELF_CHECK_OPENINGS),
              force=True)
        return True
    except Exception as error:
        S.phase = "off"
        _note("could not be switched on: %s" % _describe(error), force=True)
        return False
