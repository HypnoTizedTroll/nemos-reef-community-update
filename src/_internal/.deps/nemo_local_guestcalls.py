"""Hot library calls answered inside the fast engine - part of KL's local package for Nemo's Reef Revival (2026-12-07).

OPT-IN: this file does something only when the environment has NEMO_FIX_GUEST=1 (exactly "1").
Without it apply() returns False and nothing at all is changed, not even a note is written.
NEMO_FIX_GUEST_SET picks what is taken over: "all" (default), "mutex" or "memory".

What it is for
    Opening the collection book makes the game call pthread_mutex_lock/unlock about 205,000 times each and
    memcpy about 415,000 times in one frame (KL's run 2026-12-07 02:31). Every lock/unlock leaves the JIT,
    copies all 50 registers into Unicorn and runs about ten Python functions (about 4 us). memcpy, memmove
    and memset already run in C, but still leave the JIT and go through the dispatcher and the bridge.
    With the switch on, these five calls are answered by small ARM routines on a page of guest memory, so
    the common case never leaves the JIT. Anything unusual goes to the old road unchanged.

How
    * Two pages are mapped at PAGE (code) and PAGE+0x1000 (call counters) through machine.mem_map, which the
      fast engine maps into both Unicorn and the JIT. The routines are the table CODE below; their source is
      tests/package/guestcalls/guest_asm.py (which also proves this table equals it).
    * libsdr.so calls each of the five through exactly one GOT word (one JUMP_SLOT relocation). That word
      held the import stub address; it is set to the routine. The old road stays reachable: every routine
      ends its unusual cases with a jump to that same stub, with R0 (and for the memory calls R0-R2) as the
      caller left them, so Python sees the call exactly as before.
    * memcpy/memmove (one routine, copy_import's snapshot semantics = memmove) and memset handle 0 to 256
      bytes; larger counts go to the stub (the bridge's native copy, which is faster for them; Python over 1 MiB).
    * Mutexes: Python's per-mutex record (CooperativePlatform.mutexes) keeps 'kind' and the 'waiters' list,
      but 'owner' and 'depth' live in the mutex word itself (layout in guest_asm.py), so the guest and Python
      always see one state. runtime.mutexes is replaced by a table whose records read and write that word;
      no method of the game is replaced. The guest only turns FREE into locked-once-by-me and back; it knows
      "me" from the stack pointer (main thread: smoke_original.STACK; worker n: THREAD_BASE + n*THREAD_SLOT).
      Recursion depth 2+, waiters, other owners, error-check relocks, unknown stacks: all go to Python.
    * The JIT only stops between blocks; the load and the store of the mutex word are in one block with no
      branch and no condition, so no other guest thread can run between them (the game's own LDREX/STREX
      code relies on the same rule: jit_core's exclusive stores always succeed).

When it switches on
    apply() only wraps frame_pacing.wait_for_frame. At a frame end after the fast engine's dispatcher exists,
    everything is examined once (_examine), the routines are run in a private Unicorn against the game's own
    rules (_private_check) and then once in the live JIT (_live_check), and only then is anything changed.
    Every frame end afterwards: health check (GOT words, code bytes, table, engine), counters added to
    runtime.import_counts.

Off again
    uninstall() or any problem: the GOT words get the stub addresses back, every mutex word this file wrote is
    turned back into the plain Bionic value and its state kept in Python. The pages stay mapped (a preempted
    thread may still be inside a routine). The table stays as runtime.mutexes, passive, so a copied mutex
    word can never reach the game's own reader. Full undo: start the game without NEMO_FIX_GUEST=1.

Different on purpose
    * The bridge's own counters no longer see these calls; summary()["guest_calls"] has them and they are
      added to runtime.import_counts at each frame end (the deep probe may book them one frame late).
    * Python's memcpy invalidated JIT code for the bytes it wrote; the bridge's C copy (the current default)
      and these routines do not. Neither does the game's own store instruction.
    * R1-R3, R12 and the flags are changed on return (the ARM calling convention allows it; Python left them).

Runs on Python 3.12 to 3.14, standard library only (plus the game's own unicorn module for the private check).
"""
import ctypes
import os
import random
import struct
import sys

VERSION = "KL local package 2026-12-07 / guest calls 1"
SWITCH = "NEMO_FIX_GUEST"
SET_SWITCH = "NEMO_FIX_GUEST_SET"
SETS = {"all": ("memcpy", "memmove", "memset", "pthread_mutex_lock", "pthread_mutex_unlock"),
        "mutex": ("pthread_mutex_lock", "pthread_mutex_unlock"),
        "memory": ("memcpy", "memmove", "memset")}
PAGES = (0x0C000000, 0x0C100000, 0x0D000000, 0x0E000000)   # first free one is used: code page + data page
IMPORTS, IMPORTS_END = 0x06000000, 0x060fffff
STACK, STACK_SIZE = 0x04000000, 0x100000
THREAD_BASE, THREAD_SLOT, MAX_THREADS = 0x20000000, 0x100000, 32
STUB_WORD = 0xeafffffe                                    # 'feffffea': B . (smoke_original.py:49)
TAG, KIND_MASK, CONTENDED, DEPTH_MASK = 0x4E000000, 0xC000, 0x2000, 0x1FFF
MAX_COPY = 256          # measured: above ~400 bytes the bridge's native copy beats the routine
SEARCH_FRAMES, WAIT_FRAMES, MAX_NOTES = 300, 600, 400
COUNTER_NAMES = ("memcpy", "memmove", "memset", "pthread_mutex_lock", "pthread_mutex_unlock")

# BEGIN GENERATED ROUTINES
CODE = (
    0xe3520c01,  # 000  cmp   r2, #256
    0x8a00008f,  # 004  bhi   slow_memcpy
    0xe59f3260,  # 008  ldr   r3, cnt_memcpy
    0xea000002,  # 00c  b     copy_body
    0xe3520c01,  # 010  cmp   r2, #256
    0x8a00008d,  # 014  bhi   slow_memmove
    0xe59f3254,  # 018  ldr   r3, cnt_memmove
    0xe593c000,  # 01c  ldr   r12, [r3]
    0xe28cc001,  # 020  add   r12, r12, #1
    0xe583c000,  # 024  str   r12, [r3]
    0xe1a0c000,  # 028  mov   r12, r0
    0xe0403001,  # 02c  sub   r3, r0, r1
    0xe1530002,  # 030  cmp   r3, r2
    0x3a00001a,  # 034  blo   copy_backward
    0xe18c3001,  # 038  orr   r3, r12, r1
    0xe3130003,  # 03c  tst   r3, #3
    0x1a000011,  # 040  bne   copy_fwd_bytes
    0xe3520010,  # 044  cmp   r2, #16
    0x3a000009,  # 048  blo   copy_fwd_words
    0xe4913004,  # 04c  ldr   r3, [r1], #4
    0xe48c3004,  # 050  str   r3, [r12], #4
    0xe4913004,  # 054  ldr   r3, [r1], #4
    0xe48c3004,  # 058  str   r3, [r12], #4
    0xe4913004,  # 05c  ldr   r3, [r1], #4
    0xe48c3004,  # 060  str   r3, [r12], #4
    0xe4913004,  # 064  ldr   r3, [r1], #4
    0xe48c3004,  # 068  str   r3, [r12], #4
    0xe2422010,  # 06c  sub   r2, r2, #16
    0xeafffff3,  # 070  b     copy_fwd_16
    0xe3520004,  # 074  cmp   r2, #4
    0x3a000003,  # 078  blo   copy_fwd_bytes
    0xe4913004,  # 07c  ldr   r3, [r1], #4
    0xe48c3004,  # 080  str   r3, [r12], #4
    0xe2422004,  # 084  sub   r2, r2, #4
    0xeafffff9,  # 088  b     copy_fwd_words
    0xe3520000,  # 08c  cmp   r2, #0
    0x012fff1e,  # 090  bxeq  lr
    0xe4d13001,  # 094  ldrb  r3, [r1], #1
    0xe4cc3001,  # 098  strb  r3, [r12], #1
    0xe2422001,  # 09c  sub   r2, r2, #1
    0xeafffff9,  # 0a0  b     copy_fwd_bytes
    0xe0811002,  # 0a4  add   r1, r1, r2
    0xe08cc002,  # 0a8  add   r12, r12, r2
    0xe18c3001,  # 0ac  orr   r3, r12, r1
    0xe3130003,  # 0b0  tst   r3, #3
    0x1a000005,  # 0b4  bne   copy_bwd_bytes
    0xe3520004,  # 0b8  cmp   r2, #4
    0x3a000003,  # 0bc  blo   copy_bwd_bytes
    0xe5313004,  # 0c0  ldr   r3, [r1, #-4]!
    0xe52c3004,  # 0c4  str   r3, [r12, #-4]!
    0xe2422004,  # 0c8  sub   r2, r2, #4
    0xeafffff9,  # 0cc  b     copy_bwd_words
    0xe3520000,  # 0d0  cmp   r2, #0
    0x012fff1e,  # 0d4  bxeq  lr
    0xe5713001,  # 0d8  ldrb  r3, [r1, #-1]!
    0xe56c3001,  # 0dc  strb  r3, [r12, #-1]!
    0xe2422001,  # 0e0  sub   r2, r2, #1
    0xeafffff9,  # 0e4  b     copy_bwd_bytes
    0xe3520c01,  # 0e8  cmp   r2, #256
    0x8a000059,  # 0ec  bhi   slow_memset
    0xe59f3180,  # 0f0  ldr   r3, cnt_memset
    0xe593c000,  # 0f4  ldr   r12, [r3]
    0xe28cc001,  # 0f8  add   r12, r12, #1
    0xe583c000,  # 0fc  str   r12, [r3]
    0xe1a0c000,  # 100  mov   r12, r0
    0xe20110ff,  # 104  and   r1, r1, #255
    0xe1811401,  # 108  orr   r1, r1, r1, lsl #8
    0xe1811801,  # 10c  orr   r1, r1, r1, lsl #16
    0xe31c0003,  # 110  tst   r12, #3
    0x0a000004,  # 114  beq   set_words
    0xe3520000,  # 118  cmp   r2, #0
    0x012fff1e,  # 11c  bxeq  lr
    0xe4cc1001,  # 120  strb  r1, [r12], #1
    0xe2422001,  # 124  sub   r2, r2, #1
    0xeafffff8,  # 128  b     set_align
    0xe3520004,  # 12c  cmp   r2, #4
    0x3a000002,  # 130  blo   set_bytes
    0xe48c1004,  # 134  str   r1, [r12], #4
    0xe2422004,  # 138  sub   r2, r2, #4
    0xeafffffa,  # 13c  b     set_words
    0xe3520000,  # 140  cmp   r2, #0
    0x012fff1e,  # 144  bxeq  lr
    0xe4cc1001,  # 148  strb  r1, [r12], #1
    0xe2422001,  # 14c  sub   r2, r2, #1
    0xeafffffa,  # 150  b     set_bytes
    0xe3500000,  # 154  cmp   r0, #0
    0x0a000040,  # 158  beq   slow_lock
    0xe24d1301,  # 15c  sub   r1, sp, #0x04000000
    0xe3510601,  # 160  cmp   r1, #0x100000
    0x33a02001,  # 164  movlo r2, #1
    0x3a000005,  # 168  blo   lock_have
    0xe24d1202,  # 16c  sub   r1, sp, #0x20000000
    0xe1a02a21,  # 170  mov   r2, r1, lsr #20
    0xe2423001,  # 174  sub   r3, r2, #1
    0xe3530020,  # 178  cmp   r3, #32
    0x2a000037,  # 17c  bhs   slow_lock
    0xe2822001,  # 180  add   r2, r2, #1
    0xe1a0c802,  # 184  mov   r12, r2, lsl #16
    0xe38cc001,  # 188  orr   r12, r12, #1
    0xe5901000,  # 18c  ldr   r1, [r0]
    0xe221344e,  # 190  eor   r3, r1, #0x4E000000
    0xe3c33903,  # 194  bic   r3, r3, #0xC000
    0xe16f3f13,  # 198  clz   r3, r3
    0xe1a032a3,  # 19c  mov   r3, r3, lsr #5
    0xe002039c,  # 1a0  mul   r2, r12, r3
    0xe0812002,  # 1a4  add   r2, r1, r2
    0xe5802000,  # 1a8  str   r2, [r0]
    0xe3530000,  # 1ac  cmp   r3, #0
    0x0a00002a,  # 1b0  beq   slow_lock
    0xe59f30c0,  # 1b4  ldr   r3, cnt_lock
    0xe593c000,  # 1b8  ldr   r12, [r3]
    0xe28cc001,  # 1bc  add   r12, r12, #1
    0xe583c000,  # 1c0  str   r12, [r3]
    0xe3a00000,  # 1c4  mov   r0, #0
    0xe12fff1e,  # 1c8  bx    lr
    0xe3500000,  # 1cc  cmp   r0, #0
    0x0a000024,  # 1d0  beq   slow_unlock
    0xe24d1301,  # 1d4  sub   r1, sp, #0x04000000
    0xe3510601,  # 1d8  cmp   r1, #0x100000
    0x33a02001,  # 1dc  movlo r2, #1
    0x3a000005,  # 1e0  blo   unlock_have
    0xe24d1202,  # 1e4  sub   r1, sp, #0x20000000
    0xe1a02a21,  # 1e8  mov   r2, r1, lsr #20
    0xe2423001,  # 1ec  sub   r3, r2, #1
    0xe3530020,  # 1f0  cmp   r3, #32
    0x2a00001b,  # 1f4  bhs   slow_unlock
    0xe2822001,  # 1f8  add   r2, r2, #1
    0xe1a0c802,  # 1fc  mov   r12, r2, lsl #16
    0xe38cc001,  # 200  orr   r12, r12, #1
    0xe5901000,  # 204  ldr   r1, [r0]
    0xe3c13903,  # 208  bic   r3, r1, #0xC000
    0xe023300c,  # 20c  eor   r3, r3, r12
    0xe223344e,  # 210  eor   r3, r3, #0x4E000000
    0xe16f3f13,  # 214  clz   r3, r3
    0xe1a032a3,  # 218  mov   r3, r3, lsr #5
    0xe002039c,  # 21c  mul   r2, r12, r3
    0xe0412002,  # 220  sub   r2, r1, r2
    0xe5802000,  # 224  str   r2, [r0]
    0xe3530000,  # 228  cmp   r3, #0
    0x0a00000d,  # 22c  beq   slow_unlock
    0xe59f3048,  # 230  ldr   r3, cnt_unlock
    0xe593c000,  # 234  ldr   r12, [r3]
    0xe28cc001,  # 238  add   r12, r12, #1
    0xe583c000,  # 23c  str   r12, [r3]
    0xe3a00000,  # 240  mov   r0, #0
    0xe12fff1e,  # 244  bx    lr
    0xe51ff004,  # 248  ldr   pc, [pc, #-4]
    0x00000000,  # 24c  .word STUB_memcpy
    0xe51ff004,  # 250  ldr   pc, [pc, #-4]
    0x00000000,  # 254  .word STUB_memmove
    0xe51ff004,  # 258  ldr   pc, [pc, #-4]
    0x00000000,  # 25c  .word STUB_memset
    0xe51ff004,  # 260  ldr   pc, [pc, #-4]
    0x00000000,  # 264  .word STUB_pthread_mutex_lock
    0xe51ff004,  # 268  ldr   pc, [pc, #-4]
    0x00000000,  # 26c  .word STUB_pthread_mutex_unlock
    0x00000000,  # 270  .word COUNT_memcpy
    0x00000000,  # 274  .word COUNT_memmove
    0x00000000,  # 278  .word COUNT_memset
    0x00000000,  # 27c  .word COUNT_pthread_mutex_lock
    0x00000000,  # 280  .word COUNT_pthread_mutex_unlock
)
ENTRY = {'memcpy': 0, 'memmove': 16, 'memset': 232, 'pthread_mutex_lock': 340, 'pthread_mutex_unlock': 460}
LITERALS = {'STUB_memcpy': 588, 'STUB_memmove': 596, 'STUB_memset': 604, 'STUB_pthread_mutex_lock': 612, 'STUB_pthread_mutex_unlock': 620, 'COUNT_memcpy': 624, 'COUNT_memmove': 628, 'COUNT_memset': 632, 'COUNT_pthread_mutex_lock': 636, 'COUNT_pthread_mutex_unlock': 640}
CRITICAL = {'mutex_lock': (396, 424), 'mutex_unlock': (516, 548)}
# END GENERATED ROUTINES

# Shapes of the game functions this file relies on, read from the INSTALLED bundle (Python 3.14 code objects)
# by diagnosis/2026-12-07_guestcalls/scripts/bundle_shapes.py: file, first line, arguments, number and digest
# of names, number and digest of locals. Any difference keeps this file off.
# BEGIN GENERATED SHAPES
EXPECTED = {
    'cooperative_platform:CooperativePlatform.bind_import':
        ('cooperative_platform.py', 213, 3, 33, 0xd2c66351a9bb294c, 12, 0x1dccf75261dfcc65),
    'cooperative_platform:CooperativePlatform.create_thread':
        ('cooperative_platform.py', 137, 5, 27, 0xb9195ab652ac4f2a, 11, 0x7e956259603a6837),
    'cooperative_platform:CooperativePlatform.get_mutex':
        ('cooperative_platform.py', 164, 2, 3, 0x7d5a19582306b52c, 3, 0x6f364d58db9be341),
    'cooperative_platform:CooperativePlatform.pump_workers':
        ('cooperative_platform.py', 358, 2, 36, 0x749742cc699b4f81, 13, 0x8641b3b526941029),
    'cooperative_platform:CooperativePlatform.release_mutex':
        ('cooperative_platform.py', 180, 2, 7, 0x4fd5d1f911e47333, 4, 0x98cb5fcb9cd15afd),
    'cooperative_platform:CooperativePlatform.suspend':
        ('cooperative_platform.py', 172, 2, 9, 0x828c70391498d014, 3, 0xbde23809ae48ea8f),
    'cooperative_platform:CooperativePlatform.wake_condition':
        ('cooperative_platform.py', 200, 3, 9, 0x9dacaba8abd6c676, 7, 0x6b27a4eaa33c6c16),
    'experimental_jit:WarmJit.dispatch_inner':
        ('experimental_jit.py', 210, 5, 47, 0xf66bb545c4a1d8d1, 23, 0x00ef2bc0dd563cb9),
    'experimental_jit:WarmJit.map':
        ('experimental_jit.py', 93, 4, 9, 0xd6fcce9d7a986427, 5, 0x34093f9ce91c45ce),
    'experimental_jit:WarmJit.start_dispatch':
        ('experimental_jit.py', 203, 5, 2, 0x39cf2e9c3f59c4b6, 5, 0x68e39ce64a16822e),
    'experimental_jit:WarmJit.unmap':
        ('experimental_jit.py', 108, 3, 5, 0x041ed2bec17d81d4, 3, 0xf0c6351943bae044),
    'experimental_jit:WarmJit.update_hooks':
        ('experimental_jit.py', 119, 1, 14, 0x9ab3fa758462268b, 7, 0x4f7dec615254142a),
    'experimental_jit:WarmJit.write':
        ('experimental_jit.py', 254, 3, 5, 0x55bf5bd4c2e851a6, 3, 0x23dff64aaa551f05),
    'native_platform:NativePlatform.import_call':
        ('native_platform.py', 1142, 5, 28, 0x0fadcd754055aabc, 15, 0xb9e8e768c0f353f8),
    'native_platform:copy_import':
        ('native_platform.py', 1194, 3, 6, 0xe2253e6dba4af608, 6, 0xdb139bbfc5f7ee61),
    'native_platform:move_import':
        ('native_platform.py', 1228, 2, 1, 0x48a1cc1e398a8198, 2, 0xb010eb6b2819801a),
    'native_platform:set_import':
        ('native_platform.py', 1204, 2, 5, 0xc8f190708592ce16, 5, 0xedf0d675c9999a5a),
    'smoke_original:OriginalCodeProbe.prepare_call':
        ('smoke_original.py', 112, 1, 16, 0x9c03e60315237437, 6, 0x223155f250daaa46),
    'smoke_original:OriginalCodeProbe.relocate':
        ('smoke_original.py', 54, 1, 16, 0xc5237d0bd8ffcb51, 13, 0x6905ffc407b5e4d9),
}
# END GENERATED SHAPES


class _Refuse(Exception):
    pass


class _State:
    def __init__(self):
        self.notes = None
        self.noted = set()
        self.armed = self.watching = False
        self.phase = "off"            # off / waiting / on / refused / gave up / switched off / uninstalled
        self.reason = None
        self.frames = 0
        self.on_frame = None
        self.frame_module = self.frame_hook = self.frame_original = None
        self.runtime = self.machine = self.backend = None
        self.names = ()
        self.page = self.data = None
        self.code = b""
        self.got = {}                 # name -> GOT word address
        self.stubs = {}               # name -> stub address
        self.routines = {}            # name -> routine address
        self.table = None
        self.seen = [0] * len(COUNTER_NAMES)
        self.totals = dict((name, 0) for name in COUNTER_NAMES)
        self.python_mutex_calls = 0   # Python reads of a record while on (rare after the first use)
        self.unknown_stack = 0
        self.private_cases = self.live_cases = 0
        self.restore_problems = []


S = _State()


def _note(text):
    try:
        if S.notes is not None and len(S.notes) < MAX_NOTES:
            S.notes.append("guest calls: " + str(text))
    except Exception:
        pass


def _describe(error):
    try:
        return "%s: %s" % (type(error).__name__, error)
    except Exception:
        return "an error that could not be described"


def _need(condition, reason):
    if not condition:
        raise _Refuse(reason)


def _digest(names):
    """FNV-1a, 64 bit, over the sorted names joined by line breaks (same as nemo_local_fastcalls.py)."""
    value = 0xcbf29ce484222325
    for byte in "\n".join(sorted(names)).encode("utf-8"):
        value = ((value ^ byte) * 0x100000001b3) & 0xffffffffffffffff
    return value


def _shape_problem(key, thing):
    expected = EXPECTED.get(key)
    if expected is None:
        return "no expected shape is recorded for %s" % key
    code = getattr(thing, "__code__", thing)
    if not hasattr(code, "co_names"):
        return "%s was not found or is not a plain Python function" % key
    found = (os.path.basename(code.co_filename.replace("\\", "/")), code.co_firstlineno, code.co_argcount,
             len(code.co_names), _digest(code.co_names), len(code.co_varnames), _digest(code.co_varnames))
    if found == tuple(expected):
        return None
    labels = ("file", "first line", "number of arguments", "number of names", "names", "number of locals", "locals")
    return "%s is not the version this file was written for (differs in: %s)" % (
        key, ", ".join(label for label, here, wanted in zip(labels, found, expected) if here != wanted))


def _need_shape(key, thing):
    problem = _shape_problem(key, thing)
    if problem:
        raise _Refuse(problem)


# ---------------------------------------------------------------- mutex words

def encode_word(kind, owner, depth, contended):
    """The mutex word for this state, or None when it does not fit (then Python keeps the state alone)."""
    if kind not in (0, 1, 2) or not isinstance(depth, int) or not 0 <= depth <= DEPTH_MASK:
        return None
    if owner is None:
        if depth:
            return None
        field = 0
    elif isinstance(owner, int) and 0 <= owner <= 254:
        field = owner + 1
    else:
        return None
    return TAG | field << 16 | kind << 14 | (CONTENDED if contended else 0) | depth


def is_tagged(word):
    return word & 0xFF000000 == TAG and (word >> 14) & 3 != 3


def decode_word(word):
    """(kind, owner, depth, contended) of a word this file or the routines wrote, else None."""
    if not is_tagged(word):
        return None
    field = (word >> 16) & 0xFF
    return (word >> 14) & 3, (None if field == 0 else field - 1), word & DEPTH_MASK, bool(word & CONTENDED)


def stack_thread(sp):
    """The guest thread whose stack holds this SP (the routines' rule), or None."""
    if STACK <= sp < STACK + STACK_SIZE:
        return 0
    number = (sp - THREAD_BASE) >> 20 if sp >= THREAD_BASE else 0
    return number if 1 <= number <= MAX_THREADS else None


class _Waiters(list):
    """The waiters list of one record; every change rewrites the word's CONTENDED bit."""
    __slots__ = ("view",)

    def _changed(self):
        view = getattr(self, "view", None)
        if view is not None:
            view._store()


def _waiters_method(name):
    method = getattr(list, name)

    def changed(self, *args):
        view = getattr(self, "view", None)
        if view is not None:
            view._load()
        result = method(self, *args)
        self._changed()
        return result
    changed.__name__ = name
    return changed


for _name in ("append", "pop", "remove", "insert", "extend", "clear", "__setitem__", "__delitem__", "__iadd__"):
    setattr(_Waiters, _name, _waiters_method(_name))
del _name


class MutexView(dict):
    """One mutex record. 'kind' and 'waiters' are kept here; 'owner' and 'depth' are the mutex word's while
    attached. Detached (state does not fit the word, or this file is off): a plain record."""
    __slots__ = ("table", "pointer", "attached")

    def __init__(self, table, pointer, kind, owner, depth, waiters):
        waiting = _Waiters(waiters)
        dict.__init__(self, kind=kind, owner=owner, depth=depth, waiters=waiting)
        self.table, self.pointer, self.attached = table, pointer, False
        waiting.view = self

    def _load(self):
        if not self.attached:
            return
        decoded = decode_word(self.table.read(self.pointer))
        if decoded is None:
            # The game overwrote the word (static initializer after reuse): an unlocked mutex.
            owner, depth = None, 0
        else:
            owner, depth = decoded[1], decoded[2]
        dict.__setitem__(self, "owner", owner)
        dict.__setitem__(self, "depth", depth)

    def _store(self):
        table = self.table
        word = encode_word(dict.__getitem__(self, "kind"), dict.__getitem__(self, "owner"),
                           dict.__getitem__(self, "depth"), bool(dict.__getitem__(self, "waiters")))
        if word is None or not table.active:
            self.detach(reload=False)      # the record already holds the newest state; the word is older
            return
        table.write(self.pointer, word)
        self.attached = True

    def detach(self, reload=True):
        """Python keeps the state alone; a word this file wrote goes back to the plain Bionic value."""
        if not self.attached:
            return
        if reload:
            self._load()
        self.attached = False
        try:
            if is_tagged(self.table.read(self.pointer)):
                self.table.write(self.pointer, dict.__getitem__(self, "kind") << 14)
        except Exception as error:
            self.table.problem("a mutex word could not be put back: %s" % _describe(error))

    def __getitem__(self, key):
        if key in ("owner", "depth"):
            self._load()
        return dict.__getitem__(self, key)

    def get(self, key, default=None):
        return self[key] if key in self else default

    def __setitem__(self, key, value):
        self._load()
        dict.__setitem__(self, key, value)
        if key in ("owner", "depth", "waiters", "kind"):
            if key == "waiters" and not isinstance(value, _Waiters):
                value = _Waiters(value)
                value.view = self
                dict.__setitem__(self, key, value)
            self._store()

    def update(self, *args, **kwargs):
        self._load()
        for key, value in dict(*args, **kwargs).items():
            dict.__setitem__(self, key, value)
        self._store()

    def setdefault(self, key, default=None):
        if key not in self:
            self[key] = default
        return self[key]

    def plain(self):
        self._load()
        return {"kind": dict.__getitem__(self, "kind"), "depth": dict.__getitem__(self, "depth"),
                "owner": dict.__getitem__(self, "owner"), "waiters": list(dict.__getitem__(self, "waiters"))}


class MutexTable(dict):
    """runtime.mutexes while this file is installed (and, passive, after it went off)."""

    def __init__(self, records, read, write, current=None, problem=None):
        dict.__init__(self, records)
        self.read, self.write = read, write          # word access: read(pointer) -> int, write(pointer, int)
        self.current = current                        # () -> problem text or None, run on each record read
        self.problem = problem or (lambda text: None)
        self.active = True

    def _record_from_word(self, pointer):
        """A tagged word Python has no record for (the game copied a mutex): adopt its state."""
        try:
            decoded = decode_word(self.read(pointer))
        except Exception:
            return None
        if decoded is None:
            return None
        kind, owner, depth, _ = decoded
        view = MutexView(self, pointer, kind, owner, depth, [])
        view.attached = True
        if not self.active:
            view.detach()
        dict.__setitem__(self, pointer, view)
        return view

    def __contains__(self, pointer):
        if self.active and self.current is not None:
            self.current()
        if dict.__contains__(self, pointer):
            return True
        return self._record_from_word(pointer) is not None

    def __getitem__(self, pointer):
        record = dict.__getitem__(self, pointer)
        if type(record) is dict:
            record = self._adopt(pointer, record)
        return record

    def get(self, pointer, default=None):
        return self[pointer] if pointer in self else default

    def _adopt(self, pointer, record):
        view = MutexView(self, pointer, record["kind"], record["owner"], record["depth"], record["waiters"])
        dict.__setitem__(self, pointer, view)
        if self.active:
            view._store()
        return view

    def __setitem__(self, pointer, record):
        if type(record) is dict and set(record) == {"kind", "depth", "owner", "waiters"}:
            self._adopt(pointer, record)
        else:
            dict.__setitem__(self, pointer, record)

    def __delitem__(self, pointer):
        record = dict.pop(self, pointer)
        if isinstance(record, MutexView):
            record.attached = False      # the game's destroy writes 0xdead next

    def pop(self, pointer, *default):
        if dict.__contains__(self, pointer):
            record = self[pointer]
            del self[pointer]
            return record
        if default:
            return default[0]
        raise KeyError(pointer)

    def deactivate(self):
        """Python keeps every state alone from now on; words this file wrote become plain again."""
        self.active = False
        for record in list(dict.values(self)):
            if isinstance(record, MutexView):
                record.detach()

    def attached_count(self):
        return sum(1 for record in dict.values(self) if isinstance(record, MutexView) and record.attached)


# ---------------------------------------------------------------- the routines

def build_code(page, data, stubs):
    """The routine page for these addresses. Literal slots: STUB_<name> and COUNT_<name>."""
    words = list(CODE)
    for symbol, offset in LITERALS.items():
        kind, _, name = symbol.partition("_")
        if kind == "STUB":
            words[offset // 4] = stubs[name]
        else:
            words[offset // 4] = data + 4 * COUNTER_NAMES.index(name)
    return struct.pack("<%dI" % len(words), *words)


def reference_copy(memory, destination, source, count):
    """native_platform.copy_import on a bytearray standing for guest memory (snapshot read, then write)."""
    if count:
        memory[destination:destination + count] = bytes(memory[source:source + count])
    return destination


def reference_set(memory, destination, value, count):
    memory[destination:destination + count] = bytes([value & 255]) * count
    return destination


def _cases(rng, base, size):
    """(name, r0, r1, r2, sp, word or None) for the private and live checks; addresses inside [base, base+size)."""
    out = []
    for count in (0, 1, 3, 4, 5, 15, 16, 17, 31, 64, 100):
        for a, b in ((0, 0), (1, 0), (0, 3), (2, 1)):
            out.append(("memcpy", base + 0x100 + a, base + 0x400 + b, count, None, None))
    for count in (1, 7, 16, 40, 200):          # overlaps both ways, and the same place
        out.append(("memmove", base + 0x210, base + 0x200, count, None, None))
        out.append(("memmove", base + 0x200, base + 0x213, count, None, None))
        out.append(("memcpy", base + 0x200, base + 0x200, count, None, None))
    for count in (0, 1, 3, 4, 9, 33, 130):
        for a in (0, 1, 2, 3):
            out.append(("memset", base + 0x600 + a, rng.choice((0, 0x5a, 0x1ff, 0xffffffff)), count, None, None))
    out.append(("memcpy", base + 0x100, base + 0x400, MAX_COPY, None, None))
    out.append(("memmove", base + 0x101, base + 0x100, MAX_COPY, None, None))
    out.append(("memset", base + 0x601, 0x7f, MAX_COPY, None, None))
    out.append(("memcpy", base, base + 0x10, MAX_COPY + 1, None, None))
    out.append(("memset", base, 1, MAX_COPY + 1, None, None))
    main_sp, worker_sp = STACK + 0xfe000, THREAD_BASE + 3 * THREAD_SLOT + 0x80000
    for kind in (0, 1, 2):
        free = TAG | kind << 14
        for sp, me in ((main_sp, 0), (worker_sp, 3)):
            other = 5 if me != 5 else 6
            out.append(("pthread_mutex_lock", base + 0x800, 0, 0, sp, free))
            out.append(("pthread_mutex_lock", base + 0x800, 0, 0, sp, encode_word(kind, other, 1, False)))
            out.append(("pthread_mutex_lock", base + 0x800, 0, 0, sp, encode_word(kind, me, 1, False)))
            out.append(("pthread_mutex_lock", base + 0x800, 0, 0, sp, free | CONTENDED))
            out.append(("pthread_mutex_lock", base + 0x800, 0, 0, sp, kind << 14))
            out.append(("pthread_mutex_unlock", base + 0x800, 0, 0, sp, encode_word(kind, me, 1, False)))
            out.append(("pthread_mutex_unlock", base + 0x800, 0, 0, sp, encode_word(kind, me, 2, False)))
            out.append(("pthread_mutex_unlock", base + 0x800, 0, 0, sp, encode_word(kind, me, 1, True)))
            out.append(("pthread_mutex_unlock", base + 0x800, 0, 0, sp, encode_word(kind, other, 1, False)))
            out.append(("pthread_mutex_unlock", base + 0x800, 0, 0, sp, free))
            out.append(("pthread_mutex_unlock", base + 0x800, 0, 0, sp, kind << 14))
    for sp in (0x30000000, THREAD_BASE + 0x80000, THREAD_BASE + 33 * THREAD_SLOT + 16, STACK - 4):
        out.append(("pthread_mutex_lock", base + 0x800, 0, 0, sp, TAG))
        out.append(("pthread_mutex_unlock", base + 0x800, 0, 0, sp, encode_word(0, 0, 1, False)))
    out.append(("pthread_mutex_lock", 0, 0, 0, main_sp, None))
    out.append(("pthread_mutex_unlock", 0, 0, 0, main_sp, None))
    return out


def expected_outcome(case, memory, base):
    """('return', r0) or ('slow', None) plus the expected memory, by the game's own rules."""
    name, r0, r1, r2, sp, word = case
    after = bytearray(memory)
    if name in ("memcpy", "memmove", "memset"):
        if r2 > MAX_COPY:
            return ("slow", None), after
        if name == "memset":
            reference_set(after, r0 - base, r1, r2)
        else:
            reference_copy(after, r0 - base, r1 - base, r2)
        return ("return", r0), after
    if not r0:
        return ("slow", None), after
    me = stack_thread(sp)
    decoded = decode_word(word)
    if me is None or decoded is None:
        return ("slow", None), after
    kind, owner, depth, contended = decoded
    if name == "pthread_mutex_lock":
        if owner is None and depth == 0 and not contended:
            struct.pack_into("<I", after, r0 - base, encode_word(kind, me, 1, False))
            return ("return", 0), after
        return ("slow", None), after
    if owner == me and depth == 1 and not contended:
        struct.pack_into("<I", after, r0 - base, encode_word(kind, None, 0, False))
        return ("return", 0), after
    return ("slow", None), after


def run_cases(execute, base, size, seed=7):
    """Run every check case through execute(case, memory) -> (outcome, memory after). Returns problems."""
    rng = random.Random(seed)
    problems, count = [], 0
    for case in _cases(rng, base, size):
        memory = bytearray(rng.getrandbits(8) for _ in range(size))
        if case[5] is not None:
            struct.pack_into("<I", memory, case[1] - base, case[5])
        wanted, wanted_memory = expected_outcome(case, memory, base)
        got, got_memory = execute(case, memory)
        count += 1
        if got != wanted or got_memory != wanted_memory:
            problems.append("%s(%#x, %#x, %#x) sp=%s word=%s: got %s, wanted %s%s" % (
                case[0], case[1], case[2], case[3], case[4] and hex(case[4]), case[5] and hex(case[5]),
                got, wanted, "" if got_memory == wanted_memory else ", memory differs"))
            if len(problems) >= 5:
                break
    return problems, count


def _private_check(unicorn, arm, code, page, data, stubs, entries):
    """The routines in a fresh Unicorn of the game's own unicorn module. Returns (problems, cases)."""
    machine = unicorn.Uc(unicorn.UC_ARCH_ARM, unicorn.UC_MODE_ARM)
    scratch, size, link = 0x30000000, 0x1000, 0x30001ff0
    machine.mem_map(page, 0x2000)
    machine.mem_map(IMPORTS, 0x100000)
    machine.mem_map(scratch, 0x2000)
    machine.mem_write(page, code)
    for stub in stubs.values():
        machine.mem_write(stub, struct.pack("<I", STUB_WORD))
    slow = dict((name, stub) for name, stub in stubs.items())

    def execute(case, memory):
        name, r0, r1, r2, sp, _ = case
        machine.mem_write(scratch, bytes(memory))
        for register, value in ((arm.UC_ARM_REG_R0, r0), (arm.UC_ARM_REG_R1, r1), (arm.UC_ARM_REG_R2, r2),
                                (arm.UC_ARM_REG_R3, 0), (arm.UC_ARM_REG_SP, sp or STACK + 0xff000),
                                (arm.UC_ARM_REG_LR, link)):
            machine.reg_write(register, value)
        machine.emu_start(page + entries[name], link, count=200000)
        pc = machine.reg_read(arm.UC_ARM_REG_PC)
        if pc == link:
            outcome = ("return", machine.reg_read(arm.UC_ARM_REG_R0))
        elif pc == slow[name] and machine.reg_read(arm.UC_ARM_REG_R0) == r0:
            outcome = ("slow", None)
        else:
            outcome = ("stopped at %#x" % pc, None)
        return outcome, bytearray(machine.mem_read(scratch, size))
    return run_cases(execute, scratch, size)


def _live_check(backend, jit_api, entries):
    """The routines once more in the live JIT (its own page tables), every register put back. Problems or []."""
    lib, handle = backend.lib, backend.handle
    regs, ext = (ctypes.c_uint32 * 16)(), (ctypes.c_uint32 * 64)()
    lib.dp_get_regs(handle, regs)
    lib.dp_get_ext_regs(handle, ext)
    cpsr, fpscr = lib.dp_get_cpsr(handle), lib.dp_get_fpscr(handle)
    machine, base, size = S.machine, S.data + 0x100, 0xe00
    stop_trap = getattr(jit_api, "STOP_TRAP", 1)

    def execute(case, memory):
        name, r0, r1, r2, sp, _ = case
        machine.mem_write(base, bytes(memory))
        values = (ctypes.c_uint32 * 16)(*regs)
        values[0], values[1], values[2], values[3] = r0, r1, r2 & 0xffffffff, 0
        values[13], values[14] = sp or STACK + 0xff000, IMPORTS
        lib.dp_set_regs(handle, values)
        lib.dp_set_cpsr(handle, cpsr & ~0x20)
        stop = jit_api.Stop()
        reason = lib.dp_run(handle, S.page + entries[name], 200000, ctypes.byref(stop))
        lib.dp_get_regs(handle, values)
        if reason & stop_trap and stop.pc == IMPORTS:
            outcome = ("return", values[0])
        elif reason & stop_trap and stop.pc == S.stubs[name] and values[0] == r0:
            outcome = ("slow", None)
        else:
            outcome = ("stopped: reason %#x at %#x" % (reason, stop.pc), None)
        return outcome, bytearray(machine.mem_read(base, size))
    try:
        return run_cases(execute, base, size, seed=11)
    finally:
        lib.dp_set_regs(handle, regs)
        lib.dp_set_ext_regs(handle, ext)
        lib.dp_set_cpsr(handle, cpsr)
        lib.dp_set_fpscr(handle, fpscr)
        machine.mem_write(S.data, bytes(0x1000))


# ---------------------------------------------------------------- examine, install, health

class _Plan:
    pass


def _got_words(runtime, names):
    """{name: GOT word address} from the ELF's JUMP_SLOT relocations (smoke_original.relocate's reading)."""
    elf = runtime.elf
    found = dict((name, []) for name in names)
    for section in elf.sections:
        if section["type"] != 9:
            continue
        for at in range(section["offset"], section["offset"] + section["size"], section["entry_size"] or 8):
            offset, info = struct.unpack_from("<II", elf.data, at)
            kind, index = info & 255, info >> 8
            if kind in (2, 21, 22) and index:
                symbol = elf.symbols[index]
                if symbol["name"] in found and not symbol["section"]:
                    found[symbol["name"]].append((kind, offset))
    return found


def _examine(runtime, backend):
    modules = {}
    for name in ("experimental_jit", "native_platform", "cooperative_platform", "smoke_original", "jit_api",
                 "unicorn", "unicorn.arm_const"):
        modules[name] = sys.modules.get(name)
        _need(modules[name] is not None, "the game module %s is not loaded" % name)
    engine, platform, cooperative = modules["experimental_jit"], modules["native_platform"], modules["cooperative_platform"]
    smoke, jit_api, unicorn, arm = modules["smoke_original"], modules["jit_api"], modules["unicorn"], modules["unicorn.arm_const"]
    machine = runtime.machine
    choice = os.environ.get(SET_SWITCH, "all") or "all"
    _need(choice in SETS, "%s=%r is not one of %s" % (SET_SWITCH, choice, ", ".join(SETS)))
    names = SETS[choice]

    # Constants the routines are built on.
    _need(smoke.IMPORTS == IMPORTS and smoke.STACK == STACK, "the stub area or the main stack moved")
    _need(cooperative.THREAD_BASE == THREAD_BASE and cooperative.THREAD_SLOT == THREAD_SLOT,
          "the worker stacks moved")
    _need(platform.HEAP_SIZE >= MAX_COPY, "the heap budget is smaller than the routines' copy limit")
    _need(ENTRY and CODE and len(CODE) * 4 <= 0x1000, "the routine table is empty or too big")

    # The engine.
    _need(type(backend) is engine.WarmJit, "the engine object is not experimental_jit.WarmJit")
    _need(backend.runtime is runtime and backend.machine is machine and bool(backend.handle), "the engine is not in use")
    _need(not backend.inside and hasattr(backend, "dispatcher"), "the engine is running or has no dispatcher")
    for name in ("map", "write", "unmap", "start_dispatch", "dispatch_inner", "update_hooks"):
        _need(name not in vars(backend), "a method of the engine object was replaced")
        method = engine.WarmJit.__dict__.get(name)
        if getattr(method, "__nemo_switch__", None) == "NEMO_FIX_JIT":    # same loop, hook table kept
            method = getattr(method, "__wrapped__", None)
        _need_shape("experimental_jit:WarmJit." + name, method)
    _need(getattr(machine.mem_map, "__func__", None) is engine.WarmJit.map and machine.mem_map.__self__ is backend,
          "machine.mem_map is not the engine's map")
    _need(getattr(machine.mem_write, "__func__", None) is engine.WarmJit.write and machine.mem_write.__self__ is backend,
          "machine.mem_write is not the engine's write")
    for name in ("dp_get_regs", "dp_set_regs", "dp_get_ext_regs", "dp_set_ext_regs", "dp_run", "dp_get_cpsr",
                 "dp_set_cpsr", "dp_get_fpscr", "dp_set_fpscr"):
        _need(callable(getattr(backend.lib, name, None)), "the JIT core has no %s" % name)
    _need(hasattr(jit_api, "Stop"), "jit_api has no Stop record")

    # The Python road the unusual cases take, and the mutex rules the routines copy.
    kind = type(runtime)
    _need(isinstance(runtime, cooperative.CooperativePlatform), "the runtime is not a CooperativePlatform")
    for name in ("get_mutex", "release_mutex", "wake_condition", "suspend", "bind_import", "create_thread",
                 "pump_workers"):
        definers = [klass for klass in kind.__mro__ if name in klass.__dict__]
        _need(cooperative.CooperativePlatform in definers, "CooperativePlatform.%s is missing" % name)
        if name != "bind_import":
            _need(definers[0] is cooperative.CooperativePlatform, "%s is defined by another class first" % name)
        _need(name not in vars(runtime), "the runtime's %s was replaced" % name)
        method = cooperative.CooperativePlatform.__dict__[name]
        if name == "pump_workers" and getattr(method, "_nemo_measure", None) == "worker_pump":
            method = getattr(method, "__wrapped__", None)    # the measuring core's timer; it calls the original
        _need_shape("cooperative_platform:CooperativePlatform." + name, method)
    _need_shape("native_platform:NativePlatform.import_call", platform.NativePlatform.__dict__.get("import_call"))
    for name in ("copy_import", "set_import", "move_import"):
        _need_shape("native_platform:" + name, getattr(platform, name, None))
    common = platform.COMMON_IMPORTS
    _need(common.get("memcpy") is platform.copy_import and common.get("memmove") is platform.move_import
          and common.get("memset") is platform.set_import, "the game's memcpy/memmove/memset handlers changed")
    _need_shape("smoke_original:OriginalCodeProbe.prepare_call", smoke.OriginalCodeProbe.__dict__.get("prepare_call"))
    _need_shape("smoke_original:OriginalCodeProbe.relocate", smoke.OriginalCodeProbe.__dict__.get("relocate"))
    _need(type(runtime.mutexes) is dict, "runtime.mutexes is not a plain dict")
    for pointer, record in runtime.mutexes.items():
        _need(type(record) is dict and set(record) == {"kind", "depth", "owner", "waiters"}
              and record["kind"] in (0, 1, 2) and type(record["waiters"]) is list,
              "the mutex record at %#x has another form" % pointer)
    _need(runtime.current_thread == 0 and not runtime.once_frames, "the frame ended inside a worker or pthread_once")
    for identifier, thread in runtime.threads.items():
        if identifier:
            _need(1 <= identifier <= MAX_THREADS and thread.get("tls") == THREAD_BASE + identifier * THREAD_SLOT,
                  "worker %r does not live in its stack slot" % identifier)

    # The five calls: one stub each, one JUMP_SLOT word each, still holding the stub.
    found = _got_words(runtime, COUNTER_NAMES)
    stubs, got = {}, {}
    for name in COUNTER_NAMES:
        addresses = [address for address, known in runtime.import_names.items() if known == name]
        _need(len(addresses) == 1, "%d import stubs are called %s" % (len(addresses), name))
        stub = addresses[0]
        _need(IMPORTS <= stub <= IMPORTS_END - 3 and not stub & 3, "the stub of %s is at an unexpected place" % name)
        _need(struct.unpack("<I", bytes(machine.mem_read(stub, 4)))[0] == STUB_WORD, "the stub of %s changed" % name)
        relocations = found[name]
        _need(len(relocations) == 1 and relocations[0][0] == 22,
              "%s has %d relocations, not one JUMP_SLOT" % (name, len(relocations)))
        word = smoke.BASE + relocations[0][1]
        _need(struct.unpack("<I", bytes(machine.mem_read(word, 4)))[0] == stub, "the GOT word of %s is not its stub" % name)
        stubs[name], got[name] = stub, word

    # A free place for the two pages, not covered by any hook or trap.
    regions = [(start, end) for start, end, _ in machine.mem_regions()]
    ranges = [(record[1], record[2]) for record in backend.hooks.values()]
    ranges += [(start, end) for start, end in backend.traps]
    page = None
    for candidate in PAGES:
        last = candidate + 0x1fff
        if any(start <= last and end >= candidate for start, end in regions + ranges):
            continue
        page = candidate
        break
    _need(page is not None, "no free place for the routine pages")

    plan = _Plan()
    plan.names, plan.stubs, plan.got, plan.page, plan.data = names, stubs, got, page, page + 0x1000
    plan.unicorn, plan.arm, plan.jit_api = unicorn, arm, jit_api
    plan.code = build_code(page, page + 0x1000, stubs)
    return plan


def _read_word(pointer):
    return struct.unpack("<I", bytes(S.machine.mem_read(pointer, 4)))[0]


def _write_word(pointer, value):
    S.machine.mem_write(pointer, struct.pack("<I", value & 0xffffffff))


def _check_thread():
    """Python touches a mutex: the routines' idea of 'me' must be Python's current thread."""
    st = S
    st.python_mutex_calls += 1
    try:
        sp = st.machine.reg_read(st.sp_register)
    except Exception as error:
        _switch_off_now("the stack pointer could not be read: %s" % _describe(error))
        return
    me = stack_thread(sp)
    if me is None:
        st.unknown_stack += 1
    elif me != st.runtime.current_thread:
        _switch_off_now("thread %r runs on the stack of thread %r" % (st.runtime.current_thread, me))


def _install(plan):
    st = S
    runtime, machine = st.runtime, st.machine
    st.names, st.stubs, st.page, st.data = plan.names, plan.stubs, plan.page, plan.data
    st.got = dict((name, plan.got[name]) for name in plan.names)
    st.code = plan.code
    st.sp_register = plan.arm.UC_ARM_REG_SP
    problems, st.private_cases = _private_check(plan.unicorn, plan.arm, plan.code, plan.page, plan.data,
                                                plan.stubs, ENTRY)
    _need(not problems, "the routines failed the private check: " + "; ".join(problems))
    machine.mem_map(plan.page, 0x2000)
    try:
        machine.mem_write(plan.page, plan.code)
        problems, st.live_cases = _live_check(st.backend, plan.jit_api, ENTRY)
        _need(not problems, "the routines failed in the live JIT: " + "; ".join(problems))
        _need(bytes(machine.mem_read(plan.page, len(plan.code))) == plan.code, "the code page reads back differently")
    except BaseException:
        try:
            machine.mem_unmap(plan.page, 0x2000)       # nothing points at it yet
        except Exception:
            pass
        raise
    if "pthread_mutex_lock" in plan.names:
        st.table = MutexTable(runtime.mutexes, _read_word, _write_word, _check_thread,
                              lambda text: _note(text))
        runtime.mutexes = st.table
    for name in plan.names:
        st.routines[name] = plan.page + ENTRY[name]
        _write_word(plan.got[name], st.routines[name])
    st.seen = [0] * len(COUNTER_NAMES)
    st.phase, st.on_frame = "on", st.frames
    _note("on from frame %d: %s at %#x (private check %d cases, live check %d cases)" % (
        st.frames, ", ".join(plan.names), plan.page, st.private_cases, st.live_cases))


def _collect():
    """Calls the routines answered since the last look, added to the game's own counters."""
    st = S
    if st.data is None or st.phase != "on":
        return
    values = struct.unpack("<%dI" % len(COUNTER_NAMES), bytes(st.machine.mem_read(st.data, 4 * len(COUNTER_NAMES))))
    for index, name in enumerate(COUNTER_NAMES):
        delta = (values[index] - st.seen[index]) & 0xffffffff
        if delta:
            st.runtime.import_counts[name] += delta
            st.runtime.bindings_called.add(name)
            st.totals[name] += delta
        st.seen[index] = values[index]


def _restore():
    """GOT words back to the stubs (only where they still hold a routine); mutex words back to plain."""
    st = S
    problems = []
    for name, word in st.got.items():
        try:
            if _read_word(word) == st.routines.get(name):
                _write_word(word, st.stubs[name])
        except Exception as error:
            problems.append("GOT word of %s: %s" % (name, _describe(error)))
    st.routines = {}
    if st.table is not None:
        try:
            st.table.deactivate()
        except Exception as error:
            problems.append("mutex words: %s" % _describe(error))
    st.restore_problems.extend(problems)
    return problems


def _stop(phase, reason):
    st = S
    if st.phase == "on":
        try:
            _collect()
        except Exception:
            pass
    problems = _restore() if st.got else []
    st.phase, st.reason = phase, reason
    _unhook_frame()
    _note("%s: %s%s" % (phase, reason, ("; not restored: " + "; ".join(problems)) if problems else ""))


def _switch_off_now(reason):
    try:
        _stop("switched off", reason)
    except Exception as error:
        S.phase, S.reason = "switched off", "%s (and: %s)" % (reason, _describe(error))


def _health():
    st = S
    rt = st.runtime
    if getattr(rt, "_experimental_jit", None) is not st.backend or not st.backend.handle:
        return "the game closed or replaced the fast engine"
    for name, word in st.got.items():
        if _read_word(word) != st.routines[name]:
            return "the GOT word of %s was changed by someone else" % name
    if bytes(st.machine.mem_read(st.page, len(st.code))) != st.code:
        return "the code page changed"
    if st.table is not None and rt.mutexes is not st.table:
        return "runtime.mutexes was replaced"
    return None


def _unhook_frame():
    st = S
    st.watching = False
    module = st.frame_module
    try:
        if module is not None and getattr(module, "wait_for_frame", None) is st.frame_hook:
            module.wait_for_frame = st.frame_original
    except Exception:
        pass


def _find_runtime():
    frame = sys._getframe(2)
    try:
        for _ in range(12):
            if frame is None:
                return None
            candidate = frame.f_locals.get("runtime")
            if candidate is not None and all(hasattr(candidate, name) for name in
                                             ("import_counts", "import_names", "mutexes", "machine", "elf")):
                return candidate
            frame = frame.f_back
        return None
    finally:
        frame = None


def _frame_step():
    st = S
    st.frames += 1
    if st.phase == "on":
        problem = _health()
        if problem:
            _switch_off_now(problem)
            return
        _collect()
        return
    if st.phase != "waiting":
        st.watching = False
        return
    if st.runtime is None:
        st.runtime = _find_runtime()
        if st.runtime is None:
            if st.frames >= SEARCH_FRAMES:
                _stop("gave up", "the game's runtime object was not found in %d frames" % st.frames)
            return
    backend = getattr(st.runtime, "_experimental_jit", None)
    if backend is None or not hasattr(backend, "dispatcher"):
        wanted = os.environ.get("NEMO_CPU_BACKEND", "unicorn")
        if wanted != "dynarmic":
            _stop("gave up", "the fast engine is not selected (NEMO_CPU_BACKEND is %r)" % wanted)
        elif st.frames >= WAIT_FRAMES:
            _stop("gave up", "the fast engine did not start within %d frames" % st.frames)
        return
    st.backend, st.machine = backend, st.runtime.machine
    try:
        plan = _examine(st.runtime, backend)
        _install(plan)
    except _Refuse as refusal:
        _stop("refused", str(refusal))
    except Exception as error:
        _stop("refused", "examining or installing failed: %s" % _describe(error))


def _make_frame_hook(original):
    def wait_for_frame(*args, **kwargs):
        if S.watching:
            try:
                _frame_step()
            except Exception as error:
                _switch_off_now("the end-of-frame step failed: %s" % _describe(error))
        return original(*args, **kwargs)
    wait_for_frame._nemo_guestcalls = True
    return wait_for_frame


def uninstall():
    """Put the GOT words and mutex words back and stop watching. Safe at any time; never raises."""
    try:
        was = S.phase
        if was == "on":
            _collect()
        problems = _restore() if S.got else []
        _unhook_frame()
        if was in ("waiting", "on"):
            S.phase, S.reason, S.armed = "uninstalled", "uninstall() was called", False
            _note("uninstalled%s" % (("; not restored: " + "; ".join(problems)) if problems else ""))
        return problems
    except BaseException as error:
        return [_describe(error)]


def summary():
    """Numbers for the session report. Never raises."""
    try:
        st = S
        info = {"version": VERSION, "switch": SWITCH, "wanted": os.environ.get(SWITCH) == "1",
                "set": os.environ.get(SET_SWITCH, "all"), "armed": st.armed, "state": st.phase, "reason": st.reason,
                "frames_seen": st.frames, "on_from_frame": st.on_frame, "names": list(st.names),
                "page": st.page and "%#x" % st.page, "private_check_cases": st.private_cases,
                "live_check_cases": st.live_cases, "guest_calls": dict(st.totals),
                "python_mutex_record_reads": st.python_mutex_calls, "unknown_stack_reads": st.unknown_stack,
                "mutex_words_attached": st.table.attached_count() if st.table is not None else None,
                "not_restored": list(st.restore_problems)}
        return info
    except Exception as error:
        return {"version": VERSION, "state": "summary failed: %s" % _describe(error)}


def apply(notes=None):
    """Arm the switch if NEMO_FIX_GUEST is exactly 1. Returns True when armed. Never raises."""
    try:
        if os.environ.get(SWITCH) != "1":
            return False
        st = S
        if notes is not None:
            st.notes = notes
        if st.armed:
            return st.phase in ("waiting", "on")
        if st.phase not in ("off", "uninstalled"):
            return False
        import frame_pacing
        current = frame_pacing.wait_for_frame
        if getattr(current, "_nemo_guestcalls", False):
            _note("another copy of this file already wraps the frame end; this one stays off")
            return False
        hook = _make_frame_hook(current)
        st.frame_module, st.frame_hook, st.frame_original = frame_pacing, hook, current
        st.frames, st.runtime, st.reason = 0, None, None
        st.phase, st.watching, st.armed = "waiting", True, True
        frame_pacing.wait_for_frame = hook
        _note("armed; waiting for the fast engine")
        return True
    except Exception as error:
        try:
            S.phase, S.watching, S.armed = "refused", False, False
            S.reason = "could not be armed: %s" % _describe(error)
            _note(S.reason)
        except Exception:
            pass
        return False
