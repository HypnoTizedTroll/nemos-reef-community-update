"""The game's memory allocator in C - part of KL's local package for Nemo's Reef Revival (2026-12-10).

OPT-IN: this file does something only when the environment has NEMO_FIX_NATIVE_ALLOC=1 (exactly "1").
Without it apply() returns False and nothing at all is changed, not even a note is written.

What it is for
    The game asks for memory and gives it back about a thousand times in every busy reef frame, hundreds of
    thousands of times when the collection book first opens and millions of times while loading (malloc and free;
    C++ new and delete reach them through the game's own operator new/delete). Each call leaves the fast engine
    for Python: about 2.9 microseconds with the fast-calls switch (F), 5.3 without. Here malloc and free are done
    in C, inside the engine's call, with no Python at all.

What is in C (nemo_native_alloc.dll, next to this file; source and build.cmd in client/native)
    The allocator of the installed game, GuestHeap (native_platform.py:112-160), step for step: requests are
    rounded up to 16 bytes, the first free block in address order that fits is cut from its start, a freed block is
    merged with its neighbours, every live allocation keeps (count, span). Same addresses, same results. The DLL
    also keeps the compiled bridge's string table (StringHeapMirror) current, as the mirror's wrappers do now.
    The DLL is checked before it is loaded: its SHA-256 must be DLL_SHA256, its ABI number and record size too.

How the engine reaches it (data only: no function of the game is replaced)
    As F does (nemo_local_fastcalls.py): the fast engine's one hook row for the import stubs (0x06000000-0x060fffff,
    the compiled bridge's) is split around the malloc and free stubs, and two rows are added for them whose callback
    is the DLL's na_hook and whose data is the DLL's heap record. The engine copies R0-R3, SP, LR, PC and CPSR into
    Unicorn before the call and back afterwards (jit_dispatch.c, scratch); na_hook reads R0 and LR, allocates or
    frees, writes R0 and PC = LR: exactly what the bridge's own C operations (memcpy, strlen ...) do
    (native_bridge.c, nemo_hook). A slice that runs out of time ends at the engine's own deadline check right
    after the call, as for those operations.

Everything else uses the same C heap
    runtime.heap stays the same object. Its malloc, free and realloc become small functions that call the DLL
    (realloc copies with machine.mem_read/mem_write as GuestHeap.realloc does); heap.live and heap.free_blocks
    become read-only views of the C state (live is a dict subclass: isinstance checks still pass). The game's
    calloc, realloc, strdup-like helpers, bitmap conversion, JNI strings and every module of this package that
    calls runtime.heap.malloc/free get the same heap. Rare cases are not done in C but handed, untouched, to the
    game's own Python hook (the "old road"): a malloc that fails (the game must set errno) and a free of a pointer
    that is not live (the game raises its own error).

When it switches on - the self-check
    1. apply() only wraps frame_pacing.wait_for_frame. When the fast engine exists (frame 1 with the early engine,
       frame 60 without), everything relied on is examined once (_examine): any difference -> it stays off and says
       what differed.
    2. "dual": a C heap is filled with a copy of the Python heap and the next DUAL_OPS heap operations run on both;
       Python stays in charge. Results and sizes are compared at every call, the whole state (free list, live
       table, string table) at every frame end while both run. After those operations (the C copy then rests, so a
       long loading frame does not pay twice) and DUAL_FRAMES frame ends, the C heap takes over at a frame end: a
       fresh C copy of the Python heap as it is then, compared whole before it takes charge. A single difference
       -> the C heap is dropped, nothing of the game changed.
    3. "on": the first PROVE_CALLS engine calls compare Unicorn's R0/LR/PC with the engine's own registers and
       notice a result that did not reach the engine (as F). Every frame end: the rows, the heap's functions and
       views, the bridge, and the C heap's own checks (free list sorted, merged, in bounds, sizes add up); every
       FULL_CHECK_FRAMES the whole heap is walked (free blocks and live spans must tile it exactly).
       Any doubt -> the heap is handed back to Python (its dict and list refilled from C), every table is put back,
       and the call in progress is finished the way the old road would finish it.
    If F (NEMO_FIX_CALLS) is on, it is taken out (its own uninstall()) at the moment of the takeover; it is not put
    back if this file switches off later (those calls then go the old road).

What is different on purpose (reporting only)
    * The engine calls answered here are added to runtime.import_counts / bindings_called at each frame end and in
      summary() (the bridge does the same per slice), not one by one.
    * runtime.boundary_preemptions is not counted up when a slice ends right after a call answered here (the
      engine's own deadline check ends it; that counter is only reported).
    * Iterating heap.live gives the allocations in address order, not in the order they were made.

Undo: start the game without NEMO_FIX_NATIVE_ALLOC=1. Runs on Python 3.12 to 3.14, standard library only.
"""
import ctypes
import hashlib
import os
import sys
import time

VERSION = "KL local package 2026-12-10 / native allocator 1"
SWITCH = "NEMO_FIX_NATIVE_ALLOC"
DLL_NAME = "nemo_native_alloc.dll"
DLL_SHA256 = "3cda9624b4b2b2ea2bd2d87764b9dfde7c26d90466ff815a75a58b98036b1865"
ABI = 3
RECORD_SIZE = 320
BASE = 0x06000000          # first import stub (smoke_original.py:28)
END = 0x060fffff           # last byte of the stub area (experimental_jit.py:69)
NAMES = ("malloc", "free")
DUAL_OPS = 20000           # heap operations run on both heaps before the C heap takes over
DUAL_FRAMES = 2            # clean frame-end comparisons before the takeover
DUAL_MAX_FRAMES = 3000     # gives up when the takeover has not happened by then
PROVE_CALLS = 256          # engine calls cross-checked with the engine's own registers
FULL_CHECK_FRAMES = 600    # whole-heap walk once per this many frames
SEARCH_FRAMES = 300
WAIT_FRAMES = 600
SEARCH_DEPTH = 24
KEY_BASE = -0x4E410000     # keys of this file's rows: negative, which a real hook handle never is
MAX_NOTES = 400
HOOK_FIELDS = ["begin", "end", "callback", "data", "full"]
DISPATCHER_FIELDS = ["engine", "cpu", "read", "write", "ids", "values", "pointers", "hits", "stopped",
                     "saved_api", "bridge", "saved_fallback", "native_callback", "fetch", "hooks_changed"]
DISPATCH_LIBRARIES = ("jit_dispatch_v7.dll", "libjit_dispatch_v7.so")
ENGINE_METHODS = ("dispatch_inner", "update_hooks", "start_dispatch", "hooks_changed", "stop", "into_jit",
                  "into_unicorn")
HEAP_NAMES = ("malloc", "free", "realloc")
CALLBACK = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint64, ctypes.c_uint32, ctypes.c_void_p)
DOUBT = ctypes.CFUNCTYPE(None, ctypes.c_int, ctypes.c_uint64, ctypes.c_uint32)
DOUBT_MISMATCH, DOUBT_LOST, DOUBT_WRITE, DOUBT_INTERNAL = 1, 2, 3, 4
DOUBT_TEXT = {DOUBT_MISMATCH: "the engine's registers differed from Unicorn's at a call",
              DOUBT_LOST: "the result of a call did not reach the engine",
              DOUBT_WRITE: "Unicorn refused a register write after a call",
              DOUBT_INTERNAL: "the C heap had no memory for its free list"}
(C_MALLOC, C_FREE, C_SLOW, C_DOUBT, C_PROVED, C_PROVE_LEFT, C_LIVE, C_BLOCKS, C_SPAN_TOTAL, C_OPS, C_LAST_RESULT,
 C_ACTIVE, C_SLOW_MALLOC, C_SLOW_FREE, C_LAST_DOUBT, C_READ_ERRORS) = range(16)
CHECK_TEXT = {1: "a free block outside the heap", 2: "a free block of a bad size", 3: "free blocks not sorted",
              4: "two free blocks not merged", 5: "free and live sizes do not add up to the heap",
              6: "free blocks and live spans do not tile the heap", 7: "the number of live allocations is off",
              8: "the string table differs from the live table"}
KEEP = []                  # callbacks and records made here are never freed: a kept hook table may point at them

# What every function this file relies on looked like in the INSTALLED game (read from the bundle's own code
# objects by diagnosis/2026-12-10_alloc-build/scripts/make_shapes.py fill): file, first line, number of arguments,
# number and digest of the names it uses, number and digest of its plain locals. Any difference: it stays off.
EXPECTED = {
    # BEGIN GENERATED TABLE
    'native_platform:GuestHeap.__init__':
        ('native_platform.py', 52, 5, 13, 0x46a8f476627872e9, 6, 0x99a44d80a4aef745),
    'native_platform:GuestHeap.malloc':
        ('native_platform.py', 112, 2, 4, 0x2f064f7c4b50c616, 6, 0xe3308ad6410eacbe),
    'native_platform:GuestHeap.free':
        ('native_platform.py', 127, 2, 8, 0x51efaf389a73a645, 6, 0x7504ab73165bd001),
    'native_platform:GuestHeap.realloc':
        ('native_platform.py', 146, 3, 9, 0x68f2ce5ed368a10a, 6, 0x562b7c93a7abefcc),
    'native_platform:malloc_import':
        ('native_platform.py', 1212, 2, 6, 0x7a4b9412081e4aa1, 3, 0xf6bc22de86206905),
    'native_platform:free_import':
        ('native_platform.py', 1219, 2, 2, 0xbf8f5109d1fe19b5, 2, 0xb010eb6b2819801a),
    'native_platform:NativePlatform.import_call':
        ('native_platform.py', 1142, 5, 28, 0x0fadcd754055aabc, 15, 0xb9e8e768c0f353f8),
    'compiled_bridge:StringHeapMirror.__init__':
        ('compiled_bridge.py', 178, 3, 25, 0x2867b3cc688d56fa, 10, 0xa1a209c106f6e087),
    'compiled_bridge:StringHeapMirror.__init__.<locals>.sync':
        ('compiled_bridge.py', 190, 1, 2, 0xbd15f02379e0574d, 3, 0x90d44aaa140dfaf3),
    'compiled_bridge:StringHeapMirror.__init__.<locals>.malloc_mirror':
        ('compiled_bridge.py', 197, 1, 0, 0xcbf29ce484222325, 2, 0xe6b41af7847c6c9b),
    'compiled_bridge:StringHeapMirror.__init__.<locals>.free_mirror':
        ('compiled_bridge.py', 203, 1, 0, 0xcbf29ce484222325, 1, 0x5b52bb07b5d9498a),
    'compiled_bridge:StringHeapMirror.__init__.<locals>.realloc_mirror':
        ('compiled_bridge.py', 210, 2, 0, 0xcbf29ce484222325, 3, 0xa0359138fd95788a),
    'compiled_bridge:StringHeapMirror.close':
        ('compiled_bridge.py', 229, 1, 14, 0x4bae75c664ef3163, 3, 0xc751ecf0360036dd),
    'compiled_bridge:NativeBridge.install':
        ('compiled_bridge.py', 359, 1, 72, 0x6b1bf5be17f15a66, 7, 0xd2e0f6dba75ace25),
    'experimental_jit:WarmJit.dispatch_inner':
        ('experimental_jit.py', 210, 5, 47, 0xf66bb545c4a1d8d1, 23, 0x00ef2bc0dd563cb9),
    'experimental_jit:WarmJit.update_hooks':
        ('experimental_jit.py', 119, 1, 14, 0x9ab3fa758462268b, 7, 0x4f7dec615254142a),
    'experimental_jit:WarmJit.start_dispatch':
        ('experimental_jit.py', 203, 5, 2, 0x39cf2e9c3f59c4b6, 5, 0x68e39ce64a16822e),
    'experimental_jit:WarmJit.hooks_changed':
        ('experimental_jit.py', 199, 1, 6, 0xa0fffa0f70c76f08, 1, 0x2d19e518d40792b7),
    'experimental_jit:WarmJit.stop':
        ('experimental_jit.py', 150, 1, 11, 0x83f0f95ea1812083, 1, 0x2d19e518d40792b7),
    'experimental_jit:WarmJit.into_jit':
        ('experimental_jit.py', 130, 1, 19, 0xf53838e54a239d80, 3, 0x30ccc900cfc3cd14),
    'experimental_jit:WarmJit.into_unicorn':
        ('experimental_jit.py', 138, 1, 22, 0x5be87c6dc157514f, 5, 0x4f82cea6674c20d9),
    'experimental_jit:WarmJit.enable_dispatch':
        ('experimental_jit.py', 157, 1, 42, 0x385d03e87524328a, 5, 0x0a3482af885b4285),
    'experimental_jit:record_hooks.<locals>.add.<locals>.observed':
        ('experimental_jit.py', 20, 0, 1, 0x6f8f1a0d462b6fb0, 1, 0x21277bcf1a4d67fb),
    'cooperative_platform:CooperativePlatform.return_value':
        ('cooperative_platform.py', 93, 2, 8, 0x81348b1f1fcf047f, 3, 0xf6b12a2a729c9bdb),
    'cooperative_platform:CooperativePlatform._emulate_slice':
        ('cooperative_platform.py', 67, 5, 10, 0x0e60ddc12940c88d, 7, 0x817a1edc67c1c1e9),
    'unicorn.unicorn_py3.unicorn:uccallback.<locals>.decorate.<locals>.wrapper':
        ('unicorn.py', 360, 1, 3, 0x4474e8a0fefe12e1, 4, 0xbb6d9f4a690d1354),
    # END GENERATED TABLE
}

_U32 = ctypes.c_uint32
_P = ctypes.c_void_p


# ---------------------------------------------------------------------------------------------- the library

_LIBRARIES = {}


def dll_path():
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), DLL_NAME)


def load_library(path=None):
    """(library, None) or (None, why not). The file must have the expected SHA-256 before it is loaded."""
    path = os.path.abspath(path or dll_path())
    if path in _LIBRARIES:
        return _LIBRARIES[path], None
    try:
        with open(path, "rb") as handle:
            data = handle.read()
    except OSError as error:
        return None, "the DLL could not be read (%s)" % _describe(error)
    digest = hashlib.sha256(data).hexdigest()
    if digest != DLL_SHA256:
        return None, "the DLL's SHA-256 is %s, not the expected %s" % (digest, DLL_SHA256)
    try:
        lib = ctypes.CDLL(path)
        for name, result, arguments in (
                ("na_abi", _U32, ()), ("na_record_size", _U32, ()),
                ("na_create", _P, (_U32, _U32)), ("na_destroy", None, (_P,)),
                ("na_malloc", _U32, (_P, _U32)), ("na_free", ctypes.c_int, (_P, _U32)),
                ("na_set_count", ctypes.c_int, (_P, _U32, _U32)),
                ("na_live_get", ctypes.c_int, (_P, _U32, ctypes.POINTER(_U32), ctypes.POINTER(_U32))),
                ("na_count_table", _P, (_P,)), ("na_span_table", _P, (_P,)),
                ("na_free_list", _U32, (_P, _P, _U32)), ("na_live_list", _U32, (_P, _P, _U32)),
                ("na_check", ctypes.c_int, (_P, ctypes.c_int)),
                ("na_seed", ctypes.c_int, (_P, _P, _U32, _P, _U32)),
                ("na_compare_table", ctypes.c_uint64, (_P, _P)), ("na_set_strings", None, (_P, _P)),
                ("na_bind", ctypes.c_int, (_P, _P, _P, ctypes.c_int, ctypes.c_int, ctypes.c_int, _U32, _U32, _P, _P)),
                ("na_prove", ctypes.c_int, (_P, ctypes.c_long, _P, _P, _P, _P, _P)),
                ("na_set_active", None, (_P, ctypes.c_int)), ("na_counter", ctypes.c_uint64, (_P, ctypes.c_uint))):
            function = getattr(lib, name)
            function.restype, function.argtypes = result, arguments
        if lib.na_abi() != ABI or lib.na_record_size() != RECORD_SIZE:
            return None, "the DLL's ABI %d / record %d is not %d / %d" % (lib.na_abi(), lib.na_record_size(), ABI,
                                                                          RECORD_SIZE)
        lib.hook_address = ctypes.cast(lib.na_hook, ctypes.c_void_p).value
    except Exception as error:
        return None, "the DLL could not be loaded (%s)" % _describe(error)
    _LIBRARIES[path] = lib
    return lib, None


def _as_pointer(value):
    """An int as GuestHeap.live would match it (a float equal to an int matches it), or None."""
    if type(value) is int:
        return value
    if isinstance(value, int):
        return int(value)
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return None


class NativeHeap:
    """One C heap. The functions have GuestHeap's meaning; realloc needs the machine for its copy."""

    def __init__(self, lib, base, size):
        self.lib, self.base, self.size = lib, base, size
        self.record = lib.na_create(base, size)
        if not self.record:
            raise MemoryError("the C heap could not be made")
        slots = size >> 4
        self.counts = memoryview((_U32 * slots).from_address(lib.na_count_table(self.record))).cast("B").cast("I")
        self.spans = memoryview((_U32 * slots).from_address(lib.na_span_table(self.record))).cast("B").cast("I")

    def malloc(self, count):
        if not 0 <= count <= 0xffffffff:
            return 0
        return self.lib.na_malloc(self.record, count)

    def free_code(self, pointer):
        """0 done, -1 not a live allocation (nothing changed), -2 no memory for the free list. Never raises."""
        if not pointer:
            return 0
        pointer = _as_pointer(pointer)
        if pointer is None or not 0 <= pointer <= 0xffffffff:
            return -1
        return self.lib.na_free(self.record, pointer)

    def free(self, pointer):
        if not pointer:
            return None
        code = self.free_code(pointer)
        if code == -1:
            raise RuntimeError(f"invalid or double guest free at {pointer:#x}")
        if code:
            raise MemoryError("the native heap has no memory for its free list")
        return None

    def get(self, pointer):
        pointer = _as_pointer(pointer)
        if pointer is None:
            return None
        offset = pointer - self.base
        if 0 <= offset < self.size and not offset & 15:
            count = self.counts[offset >> 4]
            if count:
                return (count - 1, self.spans[offset >> 4])
        return None

    def set_count(self, pointer, count):
        if not 0 < count <= 0xffffffff:
            raise ValueError("a realloc size the C heap cannot keep: %r" % (count,))
        if self.lib.na_set_count(self.record, pointer, count):
            raise RuntimeError("the C heap refused to keep %r for %#x" % (count, pointer))

    def realloc(self, pointer, count, machine):
        return _realloc(self, pointer, count, machine, self.malloc, self.free)

    def blocks(self):
        return self.lib.na_counter(self.record, C_BLOCKS)

    def live_count(self):
        return self.lib.na_counter(self.record, C_LIVE)

    def free_list(self):
        for _ in range(8):                  # another thread may change the list between the two calls
            n = self.lib.na_free_list(self.record, None, 0)
            out = (_U32 * (2 * n + 2))()
            if self.lib.na_free_list(self.record, out, n + 1) == n:
                return [(out[2 * i], out[2 * i + 1]) for i in range(n)]
        raise RuntimeError("the C heap's free list could not be read")

    def live_triples(self):
        for _ in range(8):
            n = self.live_count()
            out = (_U32 * (3 * n + 3))()
            found = self.lib.na_live_list(self.record, out, n + 1)
            if found == 0xffffffff:
                raise RuntimeError("the C heap is not tiled exactly")
            if found == n:
                return [(out[3 * i], out[3 * i + 1], out[3 * i + 2]) for i in range(n)]
        raise RuntimeError("the C heap's live allocations do not add up to its count")

    def live_items(self):
        return [(p, (c, s)) for p, c, s in self.live_triples()]

    def check(self, full=0):
        return self.lib.na_check(self.record, full)

    def seed_from(self, blocks, live):
        blocks = list(blocks)
        items = list(live.items())
        pairs = (_U32 * (2 * len(blocks) + 2))()
        triples = (_U32 * (3 * len(items) + 3))()
        try:
            for i, (start, size) in enumerate(blocks):
                pairs[2 * i], pairs[2 * i + 1] = start, size
            for i, (pointer, (count, span)) in enumerate(items):
                triples[3 * i], triples[3 * i + 1], triples[3 * i + 2] = pointer, count, span
        except (TypeError, ValueError, OverflowError):
            return -1
        return self.lib.na_seed(self.record, pairs, len(blocks), triples, len(items))

    def counter(self, which):
        return self.lib.na_counter(self.record, which)

    def close(self):
        """Tests only: the record must not be in any hook row."""
        if self.record:
            self.counts.release()
            self.spans.release()
            self.lib.na_destroy(self.record)
            self.record = None


def _realloc(heap, pointer, count, machine, malloc, free):
    """GuestHeap.realloc (native_platform.py:146-160) on a C heap; malloc and free as the instance has them."""
    if not pointer:
        return malloc(count)
    entry = heap.get(pointer)
    if entry is None:
        raise RuntimeError(f"invalid guest realloc at {pointer:#x}")
    old_count, span = entry
    if not count:
        free(pointer)
        return 0
    if count <= span:
        heap.set_count(pointer, count)
        return pointer
    replacement = malloc(count)
    if replacement:
        machine.mem_write(replacement, bytes(machine.mem_read(pointer, min(old_count, count))))
        free(pointer)
    return replacement


# ---------------------------------------------------------------------------------------------- the views

class _LiveView(dict):
    """heap.live while the C heap is in charge: read-only, read from the C tables. A dict subclass so that
    isinstance(heap.live, dict) still holds; its own storage stays empty."""
    __slots__ = ()
    native = None

    def _refuse(self, *args, **kwargs):
        raise TypeError("heap.live is read-only while the native allocator is in charge (NEMO_FIX_NATIVE_ALLOC)")

    __setitem__ = __delitem__ = pop = popitem = clear = update = setdefault = __ior__ = _refuse

    def __getitem__(self, pointer):
        entry = self.native.get(pointer)
        if entry is None:
            raise KeyError(pointer)
        return entry

    def get(self, pointer, default=None):
        entry = self.native.get(pointer)
        return default if entry is None else entry

    def __contains__(self, pointer):
        return self.native.get(pointer) is not None

    def __len__(self):
        return self.native.live_count()

    def __bool__(self):
        return self.native.live_count() > 0

    def keys(self):
        return [p for p, _, _ in self.native.live_triples()]

    def __iter__(self):
        return iter(self.keys())

    def values(self):
        return [(c, s) for _, c, s in self.native.live_triples()]

    def items(self):
        return self.native.live_items()

    def copy(self):
        return dict(self.native.live_items())

    def __eq__(self, other):
        return dict(self.native.live_items()) == other

    def __ne__(self, other):
        return not self.__eq__(other)

    __hash__ = None

    def __repr__(self):
        return "<native heap live view: %d allocations>" % len(self)

    def __reduce__(self):
        return (dict, (self.copy(),))


class _FreeView(list):
    """heap.free_blocks while the C heap is in charge: read-only, read from C."""
    __slots__ = ()
    native = None

    def _refuse(self, *args, **kwargs):
        raise TypeError("heap.free_blocks is read-only while the native allocator is in charge "
                        "(NEMO_FIX_NATIVE_ALLOC)")

    __setitem__ = __delitem__ = append = insert = extend = pop = remove = clear = sort = reverse = _refuse
    __iadd__ = __imul__ = _refuse

    def _now(self):
        return self.native.free_list()

    def __len__(self):
        return self.native.blocks()

    def __bool__(self):
        return self.native.blocks() > 0

    def __iter__(self):
        return iter(self._now())

    def __getitem__(self, index):
        return self._now()[index]

    def __contains__(self, value):
        return value in self._now()

    def copy(self):
        return self._now()

    def __eq__(self, other):
        return self._now() == other

    def __ne__(self, other):
        return not self.__eq__(other)

    __hash__ = None

    def __repr__(self):
        return "<native heap free list: %d blocks>" % len(self)

    def __reduce__(self):
        return (list, (self._now(),))


def _views(native):
    live = type("NativeLiveView", (_LiveView,), {"__slots__": (), "native": native})()
    blocks = type("NativeFreeView", (_FreeView,), {"__slots__": (), "native": native})()
    return live, blocks


# ---------------------------------------------------------------------------------------------- bookkeeping

class _Refuse(Exception):
    """Something this file relies on is not as expected; the text says what."""


class _Plan:
    pass


class _State:
    def __init__(self):
        self.notes = None
        self.noted = set()
        self.armed = False
        self.watching = False
        self.phase = "off"          # off/waiting/dual/on/refused/gave up/switched off/uninstalled
        self.reason = None
        self.frames = 0
        self.on_frame = self.dual_frame = None
        self.frame_module = self.frame_hook = self.frame_original = None
        self.runtime = None
        self.plan = None
        self.lib = self.native = None
        self.heap = self.machine = self.backend = self.bridge = self.mirror = None
        self.mirror_export = None
        self.prev = {}              # heap.__dict__ entries before this file (name -> function, or absent)
        self.py_live = self.py_blocks = None
        self.dual = False
        self.shadow = False         # heap operations still run on the C copy too (the first DUAL_OPS of the dual check)
        self.dual_ops = 0
        self.dual_frames = 0
        self.compared_frames = 0
        self.all_ops = 0            # every heap call through the dual check's wrappers
        self.dual_problem = None
        self.drop = []              # C records to destroy at the next frame end (never referenced by a row)
        self.installed = False
        self.wide_key = self.wide = self.narrow = self.thunk = None
        self.own = {}
        self.thunks = {}
        self.added_traps = []
        self.rows_seen = 0
        self.stubs = {}
        self.code_hook = 4
        self.folded = {"malloc": 0, "free": 0}
        self.fastcalls = None       # F's module when it was taken out at the takeover
        self.doubt_function = None
        self.handed_back = 0
        self.redelivered = 0
        self.full_checks = 0
        self.restore_problems = []
        self.final = None


S = _State()
_MISSING = object()


def _note(text):
    try:
        notes = S.notes
        if notes is not None and len(notes) < MAX_NOTES:
            notes.append("native allocator: " + str(text))
    except Exception:
        pass


def _note_once(key, text):
    try:
        if key not in S.noted:
            S.noted.add(key)
            _note(text)
    except Exception:
        pass


def _describe(error):
    try:
        return "%s: %s" % (type(error).__name__, error)
    except Exception:
        return "an error that could not be described"


def _digest(names):
    """FNV-1a, 64 bit, over the sorted names joined by line breaks."""
    value = 0xcbf29ce484222325
    for byte in "\n".join(sorted(names)).encode("utf-8"):
        value = ((value ^ byte) * 0x100000001b3) & 0xffffffffffffffff
    return value


def _address(value):
    if value is None:
        return 0
    inner = getattr(value, "value", value)
    return 0 if inner is None else int(inner)


def _need(condition, reason):
    if not condition:
        raise _Refuse(reason)


def _inner_code(code, path):
    code = getattr(code, "__code__", code)
    for name in path:
        if code is None:
            return None
        code = next((const for const in code.co_consts if hasattr(const, "co_names") and const.co_name == name), None)
    return code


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
    different = [label for label, here, wanted in zip(labels, found, expected) if here != wanted]
    return "%s is not the version this file was written for (differs in: %s)" % (key, ", ".join(different))


def _need_shape(key, thing):
    problem = _shape_problem(key, thing)
    if problem:
        raise _Refuse(problem)


def _fastcalls_modules():
    """Every loaded copy of nemo_local_fastcalls.py (F)."""
    found = []
    for module in list(sys.modules.values()):
        if getattr(module, "SWITCH", None) == "NEMO_FIX_CALLS" and callable(getattr(module, "uninstall", None)) \
                and getattr(module, "S", None) is not None and module not in found:
            found.append(module)
    return found


# ---------------------------------------------------------------------------------------------- examination

def _examine(runtime, backend, heap_functions=None, rows=True):
    """Everything this file relies on. Returns a plan, or raises _Refuse saying what differed.
    heap_functions: what heap.malloc/free/realloc were before this file's dual check (at the takeover).
    rows=False (start of the dual check): the engine's import rows are not looked at yet, because F may hold them;
    they are examined at the takeover, after F has been taken out."""
    modules = {}
    for name in ("experimental_jit", "native_platform", "cooperative_platform", "compiled_bridge",
                 "smoke_original", "unicorn", "unicorn.arm_const", "unicorn.unicorn_py3.unicorn"):
        modules[name] = sys.modules.get(name)
        _need(modules[name] is not None, "the game module %s is not loaded" % name)
    engine_module, platform = modules["experimental_jit"], modules["native_platform"]
    bridge_module, unicorn = modules["compiled_bridge"], modules["unicorn"]
    arm, unicorn_py = modules["unicorn.arm_const"], modules["unicorn.unicorn_py3.unicorn"]
    cooperative = modules["cooperative_platform"]
    machine = runtime.machine
    callbacks = machine._callbacks
    code_hook = unicorn.UC_HOOK_CODE
    _need(modules["smoke_original"].IMPORTS == BASE, "the stub area does not start at %#x" % BASE)

    # The heap.
    heap = runtime.heap
    GuestHeap = getattr(platform, "GuestHeap", None)
    _need(type(heap) is GuestHeap, "the heap is a %s, not native_platform.GuestHeap" % type(heap).__name__)
    for name in ("__init__", "malloc", "free", "realloc"):
        _need_shape("native_platform:GuestHeap." + name, GuestHeap.__dict__.get(name))
    _need(type(heap.base) is int and type(heap.size) is int and heap.base and not heap.base & 15
          and 0 < heap.size and not heap.size & 15 and heap.base + heap.size <= 1 << 32, "the heap's place is unusual")
    _need(type(heap.live) is dict and type(heap.free_blocks) is list, "the heap's tables are of another kind")
    for name in ("malloc_import", "free_import"):
        handler = getattr(platform, name, None)
        _need(handler is not None and platform.COMMON_IMPORTS.get(name[:-7]) is handler,
              "the game's handler for %s is not native_platform.%s" % (name[:-7], name))
        _need_shape("native_platform:" + name, handler)
    _need_shape("native_platform:NativePlatform.import_call", platform.NativePlatform.__dict__.get("import_call"))
    _need(not any(name in vars(runtime) for name in ("import_call", "bind_import", "return_value")),
          "a call method was replaced on the runtime object")

    # The bridge and its string table.
    bridge = getattr(runtime, "_native_bridge", None)
    _need(bridge is not None and type(bridge) is bridge_module.NativeBridge, "no compiled bridge is installed")
    _need(bool(bridge.installed) and bridge.runtime is runtime and bool(bridge.context), "the bridge is not in use")
    _need_shape("compiled_bridge:NativeBridge.install", bridge_module.NativeBridge.__dict__.get("install"))
    counter = getattr(bridge.library, "nemo_counter", None)
    _need(callable(counter) and isinstance(counter(bridge.context, 2), int), "the bridge has no counter of its fallbacks")
    Mirror = getattr(bridge_module, "StringHeapMirror", None)
    _need(Mirror is not None, "the game has no StringHeapMirror")
    _need_shape("compiled_bridge:StringHeapMirror.__init__", Mirror.__dict__.get("__init__"))
    _need_shape("compiled_bridge:StringHeapMirror.close", Mirror.__dict__.get("close"))
    mirror = getattr(bridge, "string_mirror", None)
    own = dict((name, heap.__dict__.get(name, _MISSING)) for name in HEAP_NAMES) if heap_functions is None \
        else dict(heap_functions)
    if mirror is not None:
        _need(type(mirror) is Mirror and mirror.heap is heap and bool(mirror.registered),
              "the bridge's string table is not registered for this heap")
        _need(mirror.base == heap.base and mirror.size == heap.size and len(mirror.counts) == heap.size >> 4,
              "the bridge's string table has another shape")
        for name in HEAP_NAMES:
            _need(own[name] is mirror.wrappers.get(name), "heap.%s is not the string table's wrapper" % name)
            _need_shape("compiled_bridge:StringHeapMirror.__init__.<locals>.%s_mirror" % name, own[name])
        _need_shape("compiled_bridge:StringHeapMirror.__init__.<locals>.sync",
                    _inner_code(Mirror.__dict__.get("__init__"), ("sync",)))
    else:
        _need(all(own[name] is _MISSING for name in HEAP_NAMES), "something else wraps the heap's functions")

    # The fast engine and its dispatcher (as nemo_local_fastcalls.py examines it).
    WarmJit = engine_module.WarmJit
    _need(type(backend) is WarmJit, "the engine object is a %s, not experimental_jit.WarmJit" % type(backend).__name__)
    _need(backend.runtime is runtime and backend.machine is machine, "the engine belongs to another runtime")
    _need(getattr(machine, "_jit_backend", None) is backend, "machine._jit_backend is not this engine")
    _need(bool(backend.handle), "the engine is closed")
    _need(not backend.inside, "the engine was still running when the frame ended")
    for name in ("dispatcher", "dispatch_lib", "Hook", "hooks", "traps", "lib"):
        _need(hasattr(backend, name), "the engine has no %s" % name)
    _need(type(backend.hooks) is dict and type(backend.traps) is set, "the engine's tables are of another kind")
    _need([field[0] for field in backend.Hook._fields_] == HOOK_FIELDS, "the engine's hook row has other fields")
    _need([field[0] for field in type(backend.dispatcher)._fields_] == DISPATCHER_FIELDS,
          "the dispatcher record has other fields")
    library = os.path.basename(str(getattr(backend.dispatch_lib, "_name", "")).replace("\\", "/")).lower()
    _need(library in DISPATCH_LIBRARIES, "the dispatcher library is %r, not jit_dispatch_v7" % library)
    _need(not any(name in vars(backend) for name in ENGINE_METHODS), "a method of the engine object was replaced")
    for name in ENGINE_METHODS[1:] + ("enable_dispatch",):
        _need_shape("experimental_jit:WarmJit." + name, WarmJit.__dict__.get(name))
    inner = WarmJit.__dict__.get("dispatch_inner")
    dispatch = "the game's own"
    if getattr(inner, "__nemo_switch__", None) == "NEMO_FIX_JIT":
        dispatch = "the kept-table version (NEMO_FIX_JIT)"
        inner = getattr(inner, "__wrapped__", None)
    _need_shape("experimental_jit:WarmJit.dispatch_inner", inner)
    _need_shape("experimental_jit:record_hooks.<locals>.add.<locals>.observed",
                _inner_code(getattr(engine_module, "record_hooks", None), ("add", "observed")))
    _need_shape("unicorn.unicorn_py3.unicorn:uccallback.<locals>.decorate.<locals>.wrapper",
                _inner_code(getattr(unicorn_py, "uccallback", None), ("decorate", "wrapper")))
    for name in ("return_value", "_emulate_slice"):
        _need_shape("cooperative_platform:CooperativePlatform." + name,
                    cooperative.CooperativePlatform.__dict__.get(name))
    start, stop = machine.emu_start, machine.emu_stop
    _need(getattr(start, "__self__", None) is backend
          and getattr(start, "__func__", None) is WarmJit.__dict__.get("start_dispatch"),
          "machine.emu_start is not the engine's start_dispatch")
    _need(getattr(stop, "__self__", None) is backend and getattr(stop, "__func__", None) is WarmJit.__dict__.get("stop"),
          "machine.emu_stop is not the engine's stop")
    get_regs = getattr(backend.lib, "dp_get_regs", None)
    _need(get_regs is not None, "the JIT core has no dp_get_regs")
    _need(hasattr(machine, "_hook_exception"), "the machine has no place for a hook error")

    # The bridge's one wide row.
    import_hook = runtime.import_hook
    _need(bridge.native_handle == import_hook, "the import hook is not the bridge's")
    original = bridge.original_callback
    _need(isinstance(original, ctypes._CFuncPtr), "the bridge kept no Python hook to fall back on")
    thunk = callbacks.get(import_hook)
    _need(isinstance(thunk, ctypes._CFuncPtr), "the bridge's hook is not in machine._callbacks")
    dispatcher = backend.dispatcher
    _need(_address(dispatcher.engine) == _address(machine._uch), "the dispatcher drives another Unicorn")
    _need(_address(dispatcher.bridge) == _address(bridge.context) != 0, "the dispatcher is not bound to the bridge")
    _need(_address(dispatcher.native_callback) == _address(ctypes.cast(thunk, ctypes.c_void_p)) != 0,
          "the dispatcher's native callback is not the bridge's hook")
    wide = backend.hooks.get(import_hook)
    _need(type(wide) is tuple and len(wide) == 5, "the engine has no row for the import hook")
    _need(not rows or wide[0] == code_hook and wide[1] == BASE and wide[2] == END,
          "the bridge's row is not one code hook over %#x-%#x" % (BASE, END))
    _need(wide[3] is thunk and _address(wide[4]) == _address(bridge.context), "the bridge's row leads somewhere else")
    records = getattr(machine, "_jit_hook_records", {})
    _need(import_hook not in records, "the import hook is also a recorded Python hook")
    for table in (backend.hooks, records) if rows else ():
        for key, record in table.items():
            if key != import_hook and record[0] & code_hook and key in callbacks \
                    and record[1] <= END and record[2] >= BASE:
                raise _Refuse("another code hook covers import stubs (%#x-%#x)" % (record[1], record[2]))
    _need((BASE, END) in backend.traps, "the stub area is not a trap of the engine")

    # The two stubs.
    stubs = {}
    for name in NAMES:
        found = [address for address, known in runtime.import_names.items() if known == name]
        _need(len(found) == 1, "%d import stubs are called %s" % (len(found), name))
        address = found[0]
        _need(type(address) is int and BASE <= address <= END - 3 and not address & 3,
              "the stub of %s is at an unexpected place (%r)" % (name, address))
        slot = (address - BASE) >> 2
        _need(bridge.names.get(slot) == name, "the bridge knows the stub of %s under another name" % name)
        entry = bridge.entries[slot]
        _need(entry.operation == 0 and entry.flags == 0,
              "the bridge treats %s specially (operation %d, flags %d)" % (name, entry.operation, entry.flags))
        stubs[name] = address
    _need(isinstance(runtime.import_counts, dict) and isinstance(runtime.bindings_called, set),
          "the call counters are of another kind")

    plan = _Plan()
    plan.runtime, plan.machine, plan.backend, plan.bridge, plan.heap, plan.mirror = (
        runtime, machine, backend, bridge, heap, mirror)
    plan.own, plan.original, plan.thunk, plan.wide, plan.import_hook = own, original, thunk, wide, import_hook
    plan.stubs, plan.code_hook, plan.dispatch, plan.counter, plan.get_regs = stubs, code_hook, dispatch, counter, get_regs
    plan.arm, plan.unicorn, plan.uclib = arm, unicorn, unicorn_py.uclib
    return plan


# ---------------------------------------------------------------------------------------------- dual phase

def _start_dual(plan):
    """Fill a C heap with a copy of the Python heap and run every operation on both from now on."""
    st = S
    lib, problem = load_library()
    if lib is None:
        raise _Refuse(problem)
    heap = plan.heap
    native = NativeHeap(lib, heap.base, heap.size)
    code = native.seed_from(heap.free_blocks, heap.live)
    if code:
        st.drop.append(native)
        raise _Refuse("the Python heap could not be copied into C (code %d)" % code)
    st.lib, st.native, st.plan = lib, native, plan
    st.heap, st.machine, st.backend, st.bridge, st.mirror = plan.heap, plan.machine, plan.backend, plan.bridge, plan.mirror
    st.prev = dict(plan.own)
    prev = dict((name, getattr(heap, name)) for name in HEAP_NAMES)
    st.dual_ops, st.dual_frames, st.dual_problem = 0, 0, None
    wrappers = _dual_wrappers(heap, native, prev)
    st.dual = st.shadow = True
    for name, function in wrappers.items():
        setattr(heap, name, function)
    st.dual_wrappers = wrappers
    st.phase, st.dual_frame = "dual", st.frames
    _note("dual check from frame %d: the next %d heap operations run on the Python and the C heap (%d live "
          "allocations, %d free blocks copied); engine loop: %s" % (st.frames, DUAL_OPS, len(heap.live),
                                                                    len(heap.free_blocks), plan.dispatch))


def _dual_wrappers(heap, native, prev):
    st = S
    py_malloc, py_free, py_realloc = prev["malloc"], prev["free"], prev["realloc"]

    def differ(text):
        st.shadow = False
        if st.dual:
            st.dual = False
            st.dual_problem = text

    def counted():
        st.dual_ops += 1
        if st.dual_ops >= DUAL_OPS:
            st.shadow = False                    # enough checked: the C copy is made again at the takeover

    def sizes_agree(label):
        if native.blocks() != len(heap.free_blocks) or native.live_count() != len(heap.live):
            differ("%s: the heaps hold %d/%d free blocks and %d/%d live allocations" % (
                label, len(heap.free_blocks), native.blocks(), len(heap.live), native.live_count()))

    def malloc(count):
        st.all_ops += 1
        result = py_malloc(count)
        if st.shadow:
            try:
                other = native.malloc(count)
            except Exception as error:
                other = _describe(error)
            counted()
            if other != result:
                differ("malloc(%r) gave %r in Python and %r in C" % (count, result, other))
            else:
                sizes_agree("malloc(%r)" % (count,))
        return result

    def free(pointer):
        st.all_ops += 1
        try:
            py_free(pointer)
        except RuntimeError:
            if st.shadow:
                code = native.free_code(pointer)
                counted()
                if code != -1:
                    differ("free(%r) failed in Python but gave %d in C" % (pointer, code))
            raise
        except BaseException:
            differ("free(%r) stopped with an unexpected error" % (pointer,))
            raise
        if st.shadow:
            code = native.free_code(pointer)
            counted()
            if code:
                differ("free(%r) worked in Python but gave %d in C" % (pointer, code))
            else:
                sizes_agree("free(%r)" % (pointer,))

    def realloc(pointer, count):
        st.all_ops += 1
        in_place = False
        if st.shadow and pointer:
            entry = heap.live.get(pointer)
            in_place = entry is not None and bool(count) and count <= entry[1]
        result = py_realloc(pointer, count)      # its inner malloc/free come back through the two above
        if in_place and st.shadow:
            try:
                native.set_count(pointer, count)
                counted()
                if native.get(pointer) != heap.live.get(pointer):
                    differ("realloc(%#x, %r) in place: %r in Python, %r in C" % (
                        pointer, count, heap.live.get(pointer), native.get(pointer)))
            except Exception as error:
                differ("realloc(%#x, %r) in place failed in C: %s" % (pointer, count, _describe(error)))
        return result
    return {"malloc": malloc, "free": free, "realloc": realloc}


def _compare_whole():
    """None when the C heap equals the Python heap entirely (and the string table), else what differs."""
    st = S
    heap, native = st.heap, st.native
    if native.free_list() != list(heap.free_blocks):
        return "the free lists differ"
    if native.live_count() != len(heap.live):
        return "the numbers of live allocations differ"
    counts, spans, base = native.counts, native.spans, native.base
    for pointer, (count, span) in heap.live.items():
        slot = (pointer - base) >> 4
        if counts[slot] != count + 1 or spans[slot] != span:
            return "the live allocation at %#x differs" % pointer
    code = native.check(1)
    if code:
        return "the C heap's own check failed: %s" % CHECK_TEXT.get(code, code)
    mirror = st.mirror
    if mirror is not None:
        if not mirror.registered:
            return "the string table is no longer registered"
        table = ctypes.c_char.from_buffer(mirror.memory)
        differs = st.lib.na_compare_table(native.record, ctypes.addressof(table))
        del table
        if differs:
            return "the string table differs from the live table at slot %d" % (differs - 1)
    return None


def _restore_heap_functions():
    st = S
    heap = st.heap
    for name in HEAP_NAMES:
        before = st.prev.get(name, _MISSING)
        if before is _MISSING:
            heap.__dict__.pop(name, None)
        else:
            heap.__dict__[name] = before


def _end_dual(phase, reason):
    st = S
    if st.installed:                        # rows use the C record: never free it, hand the heap back instead
        _hand_back(reason, phase=phase)
        return
    st.dual = st.shadow = False
    if st.heap is not None and all(st.heap.__dict__.get(name) is function for name, function in
                                   getattr(st, "dual_wrappers", {}).items()):
        _restore_heap_functions()
    elif st.heap is not None:
        st.restore_problems.append("the heap's functions were changed by something else during the dual check; "
                                   "this file's checking wrappers were left (they only pass calls on)")
    if st.native is not None:
        st.drop.append(st.native)
        st.native = None
    _stop(phase, reason)


# ---------------------------------------------------------------------------------------------- takeover

def _native_functions(heap, native):
    lib, record = native.lib, native.record
    na_malloc = lib.na_malloc

    def malloc(count):
        if not 0 <= count <= 0xffffffff:
            return 0
        return na_malloc(record, count)

    def free(pointer):
        return native.free(pointer)

    def realloc(pointer, count):
        return _realloc(native, pointer, count, heap.machine, heap.malloc, heap.free)
    malloc._nemo_nativealloc = free._nemo_nativealloc = realloc._nemo_nativealloc = True
    return {"malloc": malloc, "free": free, "realloc": realloc}


def _fresh_key(number, *tables):
    key = KEY_BASE - number
    while any(key in table for table in tables):
        key -= 0x10000
    return key


def _take_over():
    """At a frame end after a clean dual check: the C heap takes charge and the engine calls it directly."""
    st = S
    plan = st.plan
    if st.shadow:
        problem = _compare_whole()
        if problem:
            _end_dual("switched off", "the dual check found a difference at the takeover: " + problem)
            return
    st.shadow = False
    # The C heap that takes charge is a fresh copy of the Python heap as it is now, checked whole (string table too).
    ops_at_copy = st.all_ops
    copy = NativeHeap(st.lib, st.heap.base, st.heap.size)
    st.drop.append(st.native)
    st.native = copy
    code = copy.seed_from(st.heap.free_blocks, st.heap.live)
    problem = ("the Python heap could not be copied into C (code %d)" % code) if code else _compare_whole()
    if problem:
        _end_dual("switched off", "at the takeover: " + problem)
        return
    for fast in _fastcalls_modules():
        if getattr(fast.S, "installed", False) and getattr(fast.S, "backend", None) is st.backend:
            problems = fast.uninstall()
            if problems:
                _end_dual("refused", "fast calls (F) could not be taken out: " + "; ".join(problems))
                return
            st.fastcalls = fast
            _note("fast calls (F) taken out: malloc and free are answered here from now on")
    try:
        fresh = _examine(plan.runtime, plan.backend, st.prev)
    except _Refuse as refusal:
        _end_dual("refused", "at the takeover: %s" % refusal)
        return
    heap, native, machine, backend = st.heap, st.native, st.machine, st.backend
    for name, function in st.dual_wrappers.items():
        if heap.__dict__.get(name) is not function:
            _end_dual("refused", "heap.%s was replaced during the dual check" % name)
            return
    lib, record = st.lib, native.record
    uclib, arm = plan.uclib, plan.arm
    doubt = DOUBT(_on_doubt)
    KEEP.append(doubt)
    KEEP.append(native)
    if lib.na_bind(record, ctypes.cast(uclib.uc_reg_read_batch, ctypes.c_void_p),
                   ctypes.cast(uclib.uc_reg_write, ctypes.c_void_p), arm.UC_ARM_REG_R0, arm.UC_ARM_REG_LR,
                   arm.UC_ARM_REG_PC, fresh.stubs["malloc"], fresh.stubs["free"],
                   ctypes.cast(fresh.original, ctypes.c_void_p), ctypes.cast(doubt, ctypes.c_void_p)):
        _end_dual("refused", "the DLL refused the engine's functions")
        return
    dispatcher = backend.dispatcher
    hits = ctypes.addressof(dispatcher) + type(dispatcher).hits.offset
    if lib.na_prove(record, PROVE_CALLS, ctypes.cast(fresh.get_regs, ctypes.c_void_p), _address(backend.handle), hits,
                    ctypes.cast(fresh.counter, ctypes.c_void_p), _address(fresh.bridge.context)):
        _end_dual("refused", "the DLL refused the cross-check set-up")
        return
    st.plan = fresh
    st.doubt_function = doubt
    # The rows: the bridge's wide row split around the two stubs, two rows of the DLL for them.
    hooks, callbacks, traps = backend.hooks, machine._callbacks, backend.traps
    wide, thunk = fresh.wide, fresh.thunk
    kind, context = wide[0], wide[4]
    low, high = sorted(fresh.stubs.values())
    spans = [span for span in ((BASE, low - 1), (low + 1, high - 1), (high + 1, END)) if span[0] <= span[1]]
    narrow = (kind, spans[0][0], spans[0][1], thunk, context)
    own, thunks = {}, {}
    for span in spans[1:]:
        key = _fresh_key(len(own) + 1, hooks, callbacks, own)
        own[key] = (kind, span[0], span[1], thunk, context)
        thunks[key] = thunk
    hook = CALLBACK(lib.hook_address)
    KEEP.append(hook)
    for name in NAMES:
        key = _fresh_key(len(own) + 1, hooks, callbacks, own)
        own[key] = (kind, fresh.stubs[name], fresh.stubs[name], hook, record)
        thunks[key] = hook
    st.wide_key, st.wide, st.narrow, st.thunk, st.own, st.thunks = fresh.import_hook, wide, narrow, thunk, own, thunks
    st.stubs, st.code_hook, st.added_traps = dict(fresh.stubs), fresh.code_hook, []
    # Commit: the heap first (Python callers), then the rows (the engine).
    st.py_live, st.py_blocks = heap.live, heap.free_blocks
    functions = _native_functions(heap, native)
    live_view, free_view = _views(native)
    if st.mirror is not None:
        st.mirror_export = ctypes.c_char.from_buffer(st.mirror.memory)   # keeps the table's memory mapped
        lib.na_set_strings(record, ctypes.addressof(st.mirror_export))
    st.dual = st.shadow = False
    if st.all_ops != ops_at_copy:          # the game has one heap user at a time; this guards that belief
        lib.na_set_strings(record, None)
        _end_dual("switched off", "a heap operation ran during the takeover (from another thread?)")
        return
    try:
        heap.__dict__["live"], heap.__dict__["free_blocks"] = live_view, free_view
        for name, function in functions.items():
            heap.__dict__[name] = function
        st.native_functions = functions
        st.views = (live_view, free_view)
        for record_ in [narrow] + list(own.values()):
            pair = (record_[1], record_[2])
            if pair not in traps:
                traps.add(pair)
                st.added_traps.append(pair)
        for key, function in thunks.items():
            callbacks[key] = function
        for key, row in own.items():
            hooks[key] = row
        hooks[st.wide_key] = narrow             # last: until here the wide row still served every stub
        st.installed = True
        st.phase, st.on_frame = "on", st.frames  # from here on only _hand_back may undo it
    except BaseException as error:
        st.installed = True
        _hand_back("the takeover failed half-way: %s" % _describe(error), phase="refused")
        return
    lib.na_set_active(record, 1)
    st.rows_seen = (len(hooks), len(getattr(machine, "_jit_hook_records", {})))
    st.folded = {"malloc": native.counter(C_MALLOC), "free": native.counter(C_FREE)}
    _note("on from frame %d after %d checked operations: malloc at %#x and free at %#x are answered in C; the "
          "first %d engine calls are cross-checked" % (st.frames, st.dual_ops, st.stubs["malloc"], st.stubs["free"],
                                                        PROVE_CALLS))


def _remove_rows():
    """Put the engine's tables back. Returns what could not be put back (nothing, normally). Never raises."""
    st = S
    problems = []
    try:
        if not st.installed:
            return problems
        backend, machine = st.backend, st.machine
        hooks, callbacks, traps = backend.hooks, machine._callbacks, backend.traps
        current = hooks.get(st.wide_key, _MISSING)
        if current is not st.narrow and current is not st.wide:
            problems.append("the bridge's row is no longer the one put there; this file's rows were left in place "
                            "and pass every call to the old road")
            return problems
        hooks[st.wide_key] = st.wide
        st.installed = False
        for key, row in st.own.items():
            if hooks.get(key, _MISSING) is row:
                del hooks[key]
            elif key in hooks:
                problems.append("row %d was changed by something else and was left" % key)
        for key, function in st.thunks.items():
            if callbacks.get(key, _MISSING) is function:
                del callbacks[key]
            elif key in callbacks:
                problems.append("callback %d was changed by something else and was left" % key)
        for pair in st.added_traps:
            traps.discard(pair)
        st.added_traps = []
        if backend.inside:
            backend.hooks_changed()
    except BaseException as error:
        problems.append(_describe(error))
    return problems


def _fold():
    """Add the engine calls answered in C to the game's own counters. Never raises."""
    try:
        st = S
        native, runtime = st.native, st.runtime
        if native is None or runtime is None or not native.record:
            return
        for name, which in (("malloc", C_MALLOC), ("free", C_FREE)):
            now = native.counter(which)
            change = now - st.folded[name]
            if change:
                runtime.import_counts[name] += change
                runtime.bindings_called.add(name)
                st.folded[name] = now
    except Exception as error:
        _note_once("fold", "the call counters could not be brought up to date: %s" % _describe(error))


def _hand_back(reason, phase="switched off"):
    """The heap goes back to Python with C's state, every table is put back. Never raises."""
    st = S
    problems = []
    try:
        native = st.native
        if native is not None and native.record:
            st.lib.na_set_active(native.record, 0)
        _fold()
        problems.extend(_remove_rows())
        heap = st.heap
        if native is not None and heap is not None and st.py_live is not None:
            try:
                live = native.live_items()
                blocks = native.free_list()
                st.py_live.clear()
                st.py_live.update(live)
                st.py_blocks[:] = blocks
                heap.__dict__["live"], heap.__dict__["free_blocks"] = st.py_live, st.py_blocks
                mine = getattr(st, "native_functions", {})
                if all(heap.__dict__.get(name) is function for name, function in mine.items()):
                    _restore_heap_functions()
                else:
                    problems.append("the heap's functions were changed by something else; left as they are")
                st.lib.na_set_strings(native.record, None)
                st.handed_back += 1
            except BaseException as error:
                problems.append("the heap could not be handed back: %s" % _describe(error))
    except BaseException as error:
        problems.append(_describe(error))
    st.restore_problems.extend(problems)
    _stop(phase, reason)


def _hand_over_synced(engine, address, size):
    """Finish the call in progress on the old road the way the engine's own fallback does: every register into
    Unicorn first, back afterwards (jit_dispatch.c, proxy_fallback)."""
    st = S
    backend = st.backend
    synced = False
    try:
        backend.into_unicorn()
        synced = True
    except BaseException as error:
        _note_once("sync out", "copying the registers into Unicorn failed: %s" % _describe(error))
    try:
        st.plan.original(engine, address, size, None)
    except BaseException as error:
        _note_once("old road", "the old road could not be entered: %s" % _describe(error))
    if synced:
        try:
            backend.into_jit()
        except BaseException as error:
            _note_once("sync in", "copying the registers back failed: %s" % _describe(error))


def _redeliver():
    """The result of the call before did not reach the engine, which stands on the stub again as before that call.
    Finish THAT call (the kept result into R0, PC from LR) with full register copies; do not run it twice."""
    st = S
    try:
        backend, machine, arm = st.backend, st.machine, st.plan.arm
        backend.into_unicorn()
        link = machine.reg_read(arm.UC_ARM_REG_LR)
        machine.reg_write(arm.UC_ARM_REG_R0, st.native.counter(C_LAST_RESULT))
        machine.reg_write(arm.UC_ARM_REG_PC, link)
        backend.into_jit()
        st.redelivered += 1
    except BaseException as error:
        _note_once("not handed over", "a lost result could not be handed over again (%s)" % _describe(error))


def _on_doubt(code, address, size):
    """Called by the DLL (which has already stopped answering) when it doubts the engine. Never raises."""
    st = S
    try:
        engine = st.machine._uch
        reason = "%s (stub %#x)" % (DOUBT_TEXT.get(code, "doubt %d" % code), address)
        if code == DOUBT_LOST:
            _redeliver()
            _hand_back(reason + "; that result was handed over again, the call was not run twice")
        elif code == DOUBT_WRITE:
            _hand_back(reason + "; handed to the engine as the old road would")
            try:
                if st.machine._hook_exception is None:
                    st.machine._hook_exception = RuntimeError("native allocator: Unicorn refused a register write")
                st.machine.emu_stop()
            except BaseException:
                pass
        else:
            _hand_back(reason + "; that call went the old road")
            _hand_over_synced(engine, address, size)
    except BaseException as error:
        _note_once("doubt", "handling a doubt failed: %s" % _describe(error))


# ---------------------------------------------------------------------------------------------- frames

def _health():
    st = S
    rt, machine, backend, bridge, heap = st.runtime, st.machine, st.backend, st.bridge, st.heap
    if getattr(rt, "_experimental_jit", None) is not backend or not backend.handle:
        return "the game closed or replaced the fast engine"
    if getattr(rt, "_native_bridge", None) is not bridge or not bridge.installed:
        return "the game closed or replaced the bridge"
    if getattr(bridge, "string_mirror", None) is not st.mirror:
        return "the bridge's string table was replaced"
    if rt.import_hook != st.wide_key:
        return "the import hook changed"
    if rt.heap is not heap:
        return "the game replaced its heap"
    hooks, callbacks = backend.hooks, machine._callbacks
    if hooks.get(st.wide_key) is not st.narrow or callbacks.get(st.wide_key) is not st.thunk:
        return "the bridge's row or hook was changed"
    for key, row in st.own.items():
        if hooks.get(key) is not row or callbacks.get(key) is not st.thunks[key]:
            return "one of this file's rows or callbacks was changed"
    if heap.__dict__.get("live") is not st.views[0] or heap.__dict__.get("free_blocks") is not st.views[1]:
        return "heap.live or heap.free_blocks was replaced"
    for name, function in st.native_functions.items():
        if heap.__dict__.get(name) is not function:
            return "heap.%s was replaced" % name
    for name, address in st.stubs.items():
        if rt.import_names.get(address) != name:
            return "the stub of %s changed" % name
    records = getattr(machine, "_jit_hook_records", {})
    if (len(hooks), len(records)) != st.rows_seen:
        st.rows_seen = (len(hooks), len(records))
        for table in (hooks, records):          # records: hooks added since the engine last merged them
            for key, row in table.items():
                if key != st.wide_key and key not in st.own and row[0] & st.code_hook and key in callbacks \
                        and row[1] <= END and row[2] >= BASE:
                    return "another code hook now covers import stubs (%#x-%#x)" % (row[1], row[2])
    native = st.native
    if not native.counter(C_ACTIVE):
        return "the DLL stopped answering"
    full = 1 if st.frames % FULL_CHECK_FRAMES == 0 else 0
    code = native.check(full)
    if full:
        st.full_checks += 1
    if code:
        return "the C heap's own check failed: %s" % CHECK_TEXT.get(code, code)
    mirror = st.mirror
    if mirror is not None:                  # the compiled bridge's string table must follow the C heap
        if not mirror.registered:
            return "the bridge's string table is no longer registered"
        last = native.counter(C_LAST_RESULT)
        slot = (last - native.base) >> 4
        if last and 0 <= slot < len(mirror.counts) and mirror.counts[slot] != native.counts[slot]:
            return "the bridge's string table does not follow the C heap (spot check at %#x)" % last
        if full:
            table = ctypes.c_char.from_buffer(mirror.memory)
            differs = st.lib.na_compare_table(native.record, ctypes.addressof(table))
            del table
            if differs:
                return "the bridge's string table differs from the C heap at slot %d" % (differs - 1)
    return None


def _find_runtime():
    frame = sys._getframe(2)
    try:
        for _ in range(SEARCH_DEPTH):
            if frame is None:
                return None
            candidate = frame.f_locals.get("runtime")
            if candidate is not None and all(hasattr(candidate, name) for name in
                                             ("import_counts", "import_names", "heap", "machine")):
                return candidate
            frame = frame.f_back
        return None
    finally:
        frame = None


def _frame_step():
    st = S
    st.frames += 1
    while st.drop:
        native = st.drop.pop()
        try:
            native.close()
        except Exception:
            pass
    if st.phase == "on":
        _fold()
        problem = _health()
        if problem:
            _hand_back(problem)
        return
    if st.phase == "dual":
        if not st.dual:
            _end_dual("switched off", "the dual check found a difference: %s" % st.dual_problem)
            return
        if st.runtime.heap is not st.heap:
            _end_dual("switched off", "the game replaced its heap during the dual check")
            return
        if st.shadow:
            problem = _compare_whole()
            if problem:
                _end_dual("switched off", "the dual check found a difference at a frame end: %s" % problem)
                return
            st.compared_frames += 1
        st.dual_frames += 1
        if st.dual_ops >= DUAL_OPS and st.dual_frames >= DUAL_FRAMES:
            if any(getattr(fast.S, "phase", None) == "waiting" for fast in _fastcalls_modules()):
                _note_once("wait for F", "waiting for fast calls (F) to settle before the takeover")
            elif st.backend.inside:
                _note_once("inside", "the engine was running at a frame end; the takeover waits")
            else:
                _take_over()
                return
        if st.frames - st.dual_frame >= DUAL_MAX_FRAMES:
            _end_dual("gave up", "the takeover did not happen within %d frames (%d checked operations)" % (
                DUAL_MAX_FRAMES, st.dual_ops))
        return
    if st.phase != "waiting":
        st.watching = False
        return
    runtime = st.runtime
    if runtime is None:
        runtime = _find_runtime()
        if runtime is None:
            if st.frames >= SEARCH_FRAMES:
                _stop("gave up", "the game's runtime object was not found in %d frames" % st.frames)
            return
        st.runtime = runtime
    backend = getattr(runtime, "_experimental_jit", None)
    if backend is None or not hasattr(backend, "dispatcher"):
        wanted = os.environ.get("NEMO_CPU_BACKEND", "unicorn")
        if wanted != "dynarmic":
            _stop("gave up", "the fast engine is not selected (NEMO_CPU_BACKEND is %r)" % wanted)
        elif st.frames >= WAIT_FRAMES:
            _stop("gave up", "the fast engine did not start within %d frames" % st.frames)
        return
    try:
        plan = _examine(runtime, backend, rows=False)
        _start_dual(plan)
    except _Refuse as refusal:
        _stop("refused", str(refusal))
    except Exception as error:
        _stop("refused", "looking at the game failed: %s" % _describe(error))


def _unhook_frame():
    try:
        st = S
        st.watching = False
        module = st.frame_module
        if module is not None and getattr(module, "wait_for_frame", None) is st.frame_hook:
            module.wait_for_frame = st.frame_original
    except Exception:
        pass


def _stop(phase, reason):
    st = S
    st.dual = st.shadow = False
    st.phase, st.reason = phase, reason
    _unhook_frame()
    problems = st.restore_problems
    _note("%s: %s%s" % (phase, reason, ("; not restored: " + "; ".join(problems)) if problems else ""))


def _make_frame_hook(original):
    def wait_for_frame(*args, **kwargs):
        if S.watching:
            try:
                _frame_step()
            except Exception as error:
                try:
                    if S.phase == "on":
                        _hand_back("the end-of-frame step failed: %s" % _describe(error))
                    elif S.phase == "dual":
                        _end_dual("switched off", "the end-of-frame step failed: %s" % _describe(error))
                    else:
                        _stop("switched off", "the end-of-frame step failed: %s" % _describe(error))
                except Exception:
                    S.watching = False
        return original(*args, **kwargs)
    wait_for_frame._nemo_nativealloc = True
    return wait_for_frame


# ---------------------------------------------------------------------------------------------- public

def uninstall():
    """Take this file out: the heap goes back to Python (with the C heap's state) and every table is put back.
    Safe at any time and more than once; never raises. Returns what could not be put back (normally [])."""
    try:
        st = S
        before = list(st.restore_problems)
        if st.phase == "on":
            _hand_back("uninstall() was called", phase="uninstalled")
        elif st.phase == "dual":
            _end_dual("uninstalled", "uninstall() was called")
        elif st.phase == "waiting":
            _stop("uninstalled", "uninstall() was called")
        else:
            _unhook_frame()
        st.armed = False
        return st.restore_problems[len(before):]
    except BaseException as error:
        return [_describe(error)]


def summary():
    """Numbers for the session report. Never raises."""
    try:
        st = S
        if st.phase == "on":
            _fold()
        info = {"version": VERSION, "switch": SWITCH, "wanted": os.environ.get(SWITCH) == "1", "armed": st.armed,
                "state": st.phase, "reason": st.reason, "frames_seen": st.frames, "dual_from_frame": st.dual_frame,
                "on_from_frame": st.on_frame, "checked_operations": st.dual_ops, "checked_frames": st.dual_frames,
                "whole_heap_compared_at_frame_ends": st.compared_frames,
                "fast_calls_taken_out": st.fastcalls is not None, "handed_back": st.handed_back,
                "lost_results_handed_over_again": st.redelivered, "whole_heap_checks": st.full_checks,
                "not_restored": list(st.restore_problems)}
        native = st.native
        if native is not None and native.record and st.on_frame is not None:
            info.update({"calls_in_c": {"malloc": native.counter(C_MALLOC), "free": native.counter(C_FREE)},
                         "passed_to_old_road": native.counter(C_SLOW),
                         "failed_malloc_to_old_road": native.counter(C_SLOW_MALLOC),
                         "bad_free_to_old_road": native.counter(C_SLOW_FREE),
                         "doubts": native.counter(C_DOUBT), "cross_checks_passed": native.counter(C_PROVED),
                         "cross_checks_left": native.counter(C_PROVE_LEFT),
                         "live_allocations": native.counter(C_LIVE), "free_blocks": native.counter(C_BLOCKS)})
        if st.stubs:
            info["stubs"] = dict((name, "%#x" % address) for name, address in st.stubs.items())
        return info
    except Exception as error:
        return {"version": VERSION, "state": "summary failed: %s" % _describe(error)}


def apply(notes=None):
    """Arm the switch if NEMO_FIX_NATIVE_ALLOC is exactly 1. Returns True when it is armed. Never raises."""
    try:
        if os.environ.get(SWITCH) != "1":
            return False
        st = S
        if notes is not None:
            st.notes = notes
        if st.armed:
            return st.phase in ("waiting", "dual", "on")
        if st.phase not in ("off", "uninstalled"):
            return False
        import frame_pacing
        current = frame_pacing.wait_for_frame
        if getattr(current, "_nemo_nativealloc", False):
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
