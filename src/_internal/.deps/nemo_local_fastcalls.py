"""Cheaper malloc and free calls under the fast engine - part of KL's local package for Nemo's Reef Revival (2026-12-06).

OPT-IN: this file does something only when the environment has NEMO_FIX_CALLS=1 (exactly "1").
Without it apply() returns False and nothing at all is changed, not even a note is written.

What it is for
    Opening the Nursery makes the game ask for memory, and give it back, a very large number of times
    inside one frame. Under the fast engine every such call takes this road:
        engine (C) -> bridge (C) -> all 50 CPU registers copied into Unicorn -> Unicorn's Python
        wrapper -> experimental_jit.observed -> NativePlatform.import_call ->
        GraphicsPlatform.bind_import -> CooperativePlatform.bind_import -> NativePlatform.bind_import
        -> malloc_import -> the allocator, back through three return_value layers, and all 50
        registers copied back into the engine.
    Only the allocator does the work. With the switch on, the engine calls a function of this file
    directly for the two stub addresses of malloc and free. That function does what the road above
    does for these two names, in the same order, and nothing else. Every other call keeps its road.

How (data only: no function of the game is replaced)
    The fast engine keeps one row for the whole stub area (0x06000000-0x060fffff) that leads to the
    bridge. That row is split around the two stub addresses, and two rows of this file are added for
    them: backend.hooks gets the rows, machine._callbacks gets the functions, backend.traps gets the
    ranges (so the engine does not announce them to the JIT core a second time; the area is a trap
    already). The engine then gives these two rows 8 registers instead of 50 (jit_dispatch.c, scratch:
    "All normal platform contracts use R0-R3, SP, LR, PC and CPSR").

When it switches on
    apply() only wraps frame_pacing.wait_for_frame. At the end of each frame the wrapper looks at
    runtime._experimental_jit; the fast engine's dispatcher exists once that object has the attribute
    "dispatcher" (the game creates it at frame 60, run_client.py:110-118). Then everything this file
    relies on is examined ONCE. If one thing is not exactly as expected the file stays off and says
    what differed. See _examine for the list.

What one call does, compared with the game's own text
    count the call (import_call), read R0 and LR (imported_args / return_value), bring the bridge's
    queued client state up to date if there is any (GraphicsPlatform.bind_import), call
    runtime.heap.malloc or .free as found at that moment (malloc_import / free_import; the string
    mirror and any other wrapper on the heap run as before), set errno on a failed malloc, remember the
    name in bindings_called, write R0, write PC from LR with the same Unicorn call (so the Thumb bit is
    treated the same), and stop the engine if the time slice is over (CooperativePlatform.return_value).

Errors
    * Before the allocator is called nothing has happened yet: any error there switches this file off
      and gives the call to the old road, which does it from the start.
    * From the allocator on, an error is the game's own (a double free, for example). It is handed to
      the engine exactly as Unicorn's wrapper hands it on: the first error is kept in
      machine._hook_exception and the engine is stopped. Doing the call a second time on the old road
      would allocate twice. After that this file switches itself off as well.
    * The first 256 fast calls are cross-checked, because the engine's short register exchange is the
      one thing that could not be tried without the real game. On the way in: Unicorn's R0 and LR and
      the address are compared with the engine's own registers; a disagreement switches this file off
      before anything is touched and the call goes the old road with a full register copy around it.
      On the way out: if the next fast call finds that the engine took exactly one interpreter step
      at an import stub and made no other stop in between, the result of the call before never
      reached the engine. This file then switches off and hands that same result over once more with
      the engine's own full register copy; the call is NOT run a second time (no second allocation,
      no double free).
    Switching off calls uninstall(), which puts the tables back exactly as they were.

What is different on purpose (reporting only)
    * The bridge's own counter of calls that went to Python ("fallbacks" in the session report) no
      longer counts the fast calls; summary() gives their number.
    * While the allocator runs, Unicorn holds current values only for R0-R3, SP, LR, PC and CPSR.
      A future tool that hooks the allocator and reads other registers must know that.

Undo: start the game without NEMO_FIX_CALLS=1. Runs on Python 3.12 to 3.14, standard library only.
"""
import ctypes
import os
import sys
import time

VERSION = "KL local package 2026-12-06 / fast calls 1"
SWITCH = "NEMO_FIX_CALLS"
BASE = 0x06000000          # first import stub (smoke_original.py:28)
END = 0x060fffff           # last byte of the stub area (experimental_jit.py:69)
NAMES = ("malloc", "free")
PROVE_CALLS = 256          # fast calls that are cross-checked with the engine's own registers
SEARCH_FRAMES = 300        # frame ends during which the game's runtime object is looked for
WAIT_FRAMES = 600          # frame ends waited for the fast engine (the game starts it at frame 60)
KEY_BASE = -0x4E460000     # keys of this file's rows: negative, which a real hook handle never is
MAX_NOTES = 400
HOOK_FIELDS = ["begin", "end", "callback", "data", "full"]
DISPATCHER_FIELDS = ["engine", "cpu", "read", "write", "ids", "values", "pointers", "hits", "stopped",
                     "saved_api", "bridge", "saved_fallback", "native_callback", "fetch", "hooks_changed"]
DISPATCH_LIBRARIES = ("jit_dispatch_v7.dll", "libjit_dispatch_v7.so")
OWN_METHODS = ("import_call", "bind_import", "return_value", "imported_args")
ENGINE_METHODS = ("dispatch_inner", "update_hooks", "start_dispatch", "hooks_changed", "stop", "into_jit",
                  "into_unicorn")
CALLBACK = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint64, ctypes.c_uint32, ctypes.c_void_p)
KEEP = []                  # callbacks made here are never freed: a kept hook table may still point at them

# What every function this file depends on looked like in the INSTALLED game: file, first line, number
# of arguments, number and digest of the names it uses, number and digest of its local names. Written
# from the installed bundle's own code objects by
#   diagnosis/2026-12-06_freeze/fast-calls/scripts/make_reference_copies.py fill
# (the digest is _digest below). A function that differs in any of these makes this file stay off.
EXPECTED = {
    # BEGIN GENERATED TABLE
    'native_platform:NativePlatform.import_call':
        ('native_platform.py', 1142, 5, 28, 0x0fadcd754055aabc, 15, 0xb9e8e768c0f353f8),
    'native_platform:NativePlatform.imported_args':
        ('native_platform.py', 669, 2, 13, 0x25906571b5060999, 6, 0x2d402411dc912a92),
    'native_platform:NativePlatform.return_value':
        ('native_platform.py', 677, 2, 3, 0xae8e49782b5e09e4, 2, 0x2c378864de68defc),
    'native_platform:NativePlatform.bind_import':
        ('native_platform.py', 691, 3, 3, 0x74749ab98fa9c612, 4, 0x9bd976b7effc5ab0),
    'native_platform:malloc_import':
        ('native_platform.py', 1212, 2, 6, 0x7a4b9412081e4aa1, 3, 0xf6bc22de86206905),
    'native_platform:free_import':
        ('native_platform.py', 1219, 2, 2, 0xbf8f5109d1fe19b5, 2, 0xb010eb6b2819801a),
    'native_platform:import_register_io.<locals>.ImportRegisterIO.args':
        ('native_platform.py', 193, 2, 10, 0x8fa7f5358853a3f4, 3, 0xbaa692d2ddc93dac),
    'native_platform:import_register_io.<locals>.ImportRegisterIO.return_value':
        ('native_platform.py', 201, 2, 12, 0x02c8ae1faa739680, 3, 0x0055c2f57eaecaee),
    'cooperative_platform:CooperativePlatform.bind_import':
        ('cooperative_platform.py', 213, 3, 33, 0xd2c66351a9bb294c, 12, 0x1dccf75261dfcc65),
    'cooperative_platform:CooperativePlatform.return_value':
        ('cooperative_platform.py', 93, 2, 8, 0x81348b1f1fcf047f, 3, 0xf6b12a2a729c9bdb),
    'graphics_platform:GraphicsPlatform.bind_import':
        ('graphics_platform.py', 295, 3, 89, 0x6e482c7442f977cc, 51, 0x1438b7e1ad1e401a),
    'compiled_bridge:NativeBridge.sync_client_state':
        ('compiled_bridge.py', 505, 1, 22, 0x30312d172c187fee, 15, 0x4908f56f68ac3751),
    'compiled_bridge:NativeBridge.sync_draws':
        ('compiled_bridge.py', 489, 1, 6, 0x1962c8b1738a4558, 4, 0xfee764a852bb06ee),
    'experimental_jit:record_hooks.<locals>.add.<locals>.observed':
        ('experimental_jit.py', 20, 0, 1, 0x6f8f1a0d462b6fb0, 1, 0x21277bcf1a4d67fb),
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
    'unicorn.unicorn_py3.unicorn:uccallback.<locals>.decorate.<locals>.wrapper':
        ('unicorn.py', 360, 1, 3, 0x4474e8a0fefe12e1, 4, 0xbb6d9f4a690d1354),
    # END GENERATED TABLE
}


class _Refuse(Exception):
    """Something this file relies on is not as expected; the text says what."""


class _Contract(Exception):
    """The engine did not hand over the registers the way its source text says.
    lost = True: it is the RESULT of the fast call before this one that did not arrive."""
    lost = False


class _Plan:
    pass


class _State:
    def __init__(self):
        self.notes = None
        self.noted = set()
        self.armed = False          # apply() put the frame hook in place
        self.watching = False       # the frame hook still has something to do
        self.phase = "off"          # off / waiting / on / refused / gave up / switched off / uninstalled
        self.reason = None
        self.frames = 0
        self.on_frame = None
        self.frame_module = self.frame_hook = self.frame_original = None
        self.runtime = None
        self.active = False         # the two callbacks take the short way
        self.installed = False      # this file's rows are in the engine's tables
        self.machine = self.backend = self.bridge = self.heap = self.io = self.buffers = None
        self.platform = None        # the game's native_platform module
        self.handlers = {}          # the game's own malloc_import / free_import, to notice a replacement
        self.original = None        # the old road's entry: the Python hook as the bridge kept it
        self.code_hook = 4
        self.wide_key = self.wide = self.narrow = self.thunk = None
        self.own = {}               # key -> row of this file in backend.hooks
        self.thunks = {}            # key -> function of this file in machine._callbacks
        self.added_traps = []
        self.rows_seen = 0
        self.stubs = {}
        self.base_counts = {}
        self.final_calls = None
        self.dispatch = None
        self.prove = 0              # fast calls still to be cross-checked
        self.proved = 0             # fast calls that passed the cross-check
        self.prove_address = None   # the fast call before this one: its stub ...
        self.prove_hits = self.prove_steps = self.prove_falls = None   # ... three counters at its start ...
        self.last_result = 0        # ... and the value it put into R0
        self.redelivered = 0        # results handed over a second time because the first one was lost
        self.jit_regs = None
        self.counter = None         # the bridge's own counter function (nemo_counter)
        self.passed = 0             # calls this file's functions gave to the old road
        self.stumbles = 0           # errors before the allocator was called
        self.handed_on = 0          # errors handed to the engine the way Unicorn's wrapper does
        self.restore_problems = []


S = _State()
_MISSING = object()


def _note(text):
    try:
        notes = S.notes
        if notes is not None and len(notes) < MAX_NOTES:
            notes.append("fast calls: " + str(text))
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
    """A pointer as a plain number, whether ctypes gave a number, None or a c_void_p."""
    if value is None:
        return 0
    inner = getattr(value, "value", value)
    return 0 if inner is None else int(inner)


def _need(condition, reason):
    if not condition:
        raise _Refuse(reason)


def _inner_code(function, path):
    """The code of a function defined inside another one: record_hooks -> add -> observed."""
    code = getattr(function, "__code__", None)
    for name in path:
        if code is None:
            return None
        code = next((const for const in code.co_consts
                     if hasattr(const, "co_names") and const.co_name == name), None)
    return code


def _shape_problem(key, thing):
    """None when the function is the one this file was written for, otherwise a sentence."""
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


def _definers(cls, name):
    return [klass for klass in cls.__mro__ if name in klass.__dict__]


class _Buffers:
    """Fixed places for the register exchange, so that a call allocates nothing."""

    def __init__(self, r0, lr):
        self.ids = (ctypes.c_int * 2)(r0, lr)
        self.values = (ctypes.c_uint32 * 2)()
        start = ctypes.addressof(self.values)
        self.pointers = (ctypes.c_void_p * 2)(start, start + 4)
        self.two = ctypes.c_int(2)
        self.link_pointer = ctypes.byref(self.values, 4)    # PC is written from the place LR was read into
        self.out = ctypes.c_uint32()
        self.out_pointer = ctypes.byref(self.out)


def _examine(runtime, backend):
    """Look at everything this file relies on. Returns a plan, or raises _Refuse saying what differed."""
    modules = {}
    for name in ("experimental_jit", "native_platform", "cooperative_platform", "graphics_platform",
                 "compiled_bridge", "smoke_original", "unicorn", "unicorn.arm_const",
                 "unicorn.unicorn_py3.unicorn"):
        modules[name] = sys.modules.get(name)
        _need(modules[name] is not None, "the game module %s is not loaded" % name)
    engine_module, platform = modules["experimental_jit"], modules["native_platform"]
    cooperative, graphics = modules["cooperative_platform"], modules["graphics_platform"]
    bridge_module, unicorn = modules["compiled_bridge"], modules["unicorn"]
    arm, unicorn_py = modules["unicorn.arm_const"], modules["unicorn.unicorn_py3.unicorn"]
    machine = runtime.machine
    code_hook = unicorn.UC_HOOK_CODE
    callbacks = machine._callbacks
    _need(modules["smoke_original"].IMPORTS == BASE, "the stub area does not start at %#x" % BASE)

    # The fast engine and its dispatcher.
    WarmJit = engine_module.WarmJit
    _need(type(backend) is WarmJit, "the engine object is a %s, not experimental_jit.WarmJit" % type(backend).__name__)
    _need(backend.runtime is runtime and backend.machine is machine, "the engine belongs to another runtime")
    _need(getattr(machine, "_jit_backend", None) is backend, "machine._jit_backend is not this engine")
    _need(bool(backend.handle), "the engine is closed")
    _need(not backend.inside, "the engine was still running when the frame ended")
    for name in ("dispatcher", "dispatch_lib", "Hook", "hooks", "traps", "lib", "fallbacks"):
        _need(hasattr(backend, name), "the engine has no %s" % name)
    _need(type(backend.hooks) is dict and type(backend.traps) is set, "the engine's tables are of another kind")
    _need([field[0] for field in backend.Hook._fields_] == HOOK_FIELDS, "the engine's hook row has other fields")
    _need([field[0] for field in type(backend.dispatcher)._fields_] == DISPATCHER_FIELDS,
          "the dispatcher record has other fields")
    library = os.path.basename(str(getattr(backend.dispatch_lib, "_name", "")).replace("\\", "/")).lower()
    _need(library in DISPATCH_LIBRARIES, "the dispatcher library is %r, not jit_dispatch_v7" % library)
    _need(not any(name in vars(backend) for name in ENGINE_METHODS), "a method of the engine object was replaced")
    for name in ENGINE_METHODS[1:]:
        _need_shape("experimental_jit:WarmJit." + name, WarmJit.__dict__.get(name))
    inner = WarmJit.__dict__.get("dispatch_inner")
    dispatch = "the game's own"
    if getattr(inner, "__nemo_switch__", None) == "NEMO_FIX_JIT":
        dispatch = "the kept-table version (NEMO_FIX_JIT)"
        inner = getattr(inner, "__wrapped__", None)
    _need_shape("experimental_jit:WarmJit.dispatch_inner", inner)
    start, stop = machine.emu_start, machine.emu_stop
    _need(getattr(start, "__self__", None) is backend
          and getattr(start, "__func__", None) is WarmJit.__dict__.get("start_dispatch"),
          "machine.emu_start is not the engine's start_dispatch")
    _need(getattr(stop, "__self__", None) is backend and getattr(stop, "__func__", None) is WarmJit.__dict__.get("stop"),
          "machine.emu_stop is not the engine's stop")
    _need(callable(getattr(backend.lib, "dp_get_regs", None)), "the JIT core has no dp_get_regs")

    # The bridge, its hook and the one wide row.
    bridge = getattr(runtime, "_native_bridge", None)
    _need(bridge is not None and type(bridge) is bridge_module.NativeBridge, "no compiled bridge is installed")
    _need(bool(bridge.installed) and bridge.runtime is runtime and bool(bridge.context), "the bridge is not in use")
    _need(not any(name in vars(bridge) for name in ("sync_client_state", "sync_draws")),
          "a method of the bridge object was replaced")
    counter = getattr(bridge.library, "nemo_counter", None)
    _need(callable(counter) and isinstance(counter(bridge.context, 2), int), "the bridge has no counter of its fallbacks")
    _need(isinstance(backend.dispatcher.hits, int) and isinstance(backend.fallbacks, int),
          "the engine's counters are of another kind")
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
    _need(wide[0] == code_hook and wide[1] == BASE and wide[2] == END,
          "the bridge's row is not one code hook over %#x-%#x" % (BASE, END))
    _need(wide[3] is thunk and _address(wide[4]) == _address(bridge.context), "the bridge's row leads somewhere else")
    records = getattr(machine, "_jit_hook_records", {})
    _need(import_hook not in records, "the import hook is also a recorded Python hook")
    for table in (backend.hooks, records):
        for key, record in table.items():
            if key != import_hook and record[0] & code_hook and key in callbacks \
                    and record[1] <= END and record[2] >= BASE:
                raise _Refuse("another code hook covers import stubs (%#x-%#x)" % (record[1], record[2]))
    _need((BASE, END) in backend.traps, "the stub area is not a trap of the engine")

    # The two stubs.
    stubs, handlers = {}, {}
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
        handlers[name] = getattr(platform, name + "_import", None)
        _need(handlers[name] is not None and platform.COMMON_IMPORTS.get(name) is handlers[name],
              "the game's handler for %s is not native_platform.%s_import" % (name, name))
        _need_shape("native_platform:%s_import" % name, handlers[name])
        stubs[name] = address
    _need(stubs["malloc"] != stubs["free"], "malloc and free share one stub")

    # The road these calls take in Python: every layer must be the one this file was written against.
    kind = type(runtime)
    _need(not any(name in vars(runtime) for name in OWN_METHODS), "a call method was replaced on the runtime object")
    NativePlatform = platform.NativePlatform
    _need(_definers(kind, "bind_import") == [graphics.GraphicsPlatform, cooperative.CooperativePlatform, NativePlatform],
          "bind_import is defined by other classes than expected")
    _need(_definers(kind, "return_value")[:2] == [cooperative.CooperativePlatform, NativePlatform],
          "return_value is defined by other classes than expected")
    _need(_definers(kind, "import_call")[:1] == [NativePlatform] and _definers(kind, "imported_args")[:1] == [NativePlatform],
          "import_call or imported_args is defined by another class than expected")
    for name in OWN_METHODS:
        _need_shape("native_platform:NativePlatform." + name, NativePlatform.__dict__.get(name))
    for name in ("bind_import", "return_value"):
        _need_shape("cooperative_platform:CooperativePlatform." + name, cooperative.CooperativePlatform.__dict__.get(name))
    _need_shape("graphics_platform:GraphicsPlatform.bind_import", graphics.GraphicsPlatform.__dict__.get("bind_import"))
    for name in ("sync_client_state", "sync_draws"):
        _need_shape("compiled_bridge:NativeBridge." + name, bridge_module.NativeBridge.__dict__.get(name))
    _need_shape("experimental_jit:record_hooks.<locals>.add.<locals>.observed",
                _inner_code(getattr(engine_module, "record_hooks", None), ("add", "observed")))
    _need_shape("unicorn.unicorn_py3.unicorn:uccallback.<locals>.decorate.<locals>.wrapper",
                _inner_code(getattr(unicorn_py, "uccallback", None), ("decorate", "wrapper")))
    _need(getattr(cooperative, "time", None) is time, "cooperative_platform uses another clock module")
    _need(isinstance(getattr(getattr(platform, "errno", None), "ENOMEM", None), int), "the game's errno table has no ENOMEM")
    _need(hasattr(machine, "_hook_exception"), "the machine has no place for a hook error")

    # The things a call reads and writes.
    heap = runtime.heap
    _need(callable(getattr(heap, "malloc", None)) and callable(getattr(heap, "free", None)), "the allocator has no malloc/free")
    _need(isinstance(runtime.import_counts, dict) and isinstance(runtime.bindings_called, set),
          "the call counters are of another kind")
    _need(isinstance(runtime._slice_deadline, (int, float)) and isinstance(runtime.boundary_preemptions, int)
          and isinstance(runtime.errno_address, int) and callable(runtime.word), "the runtime lacks a field a call needs")
    io = runtime.register_io
    _need(io is not None and type(io).__name__ == "ImportRegisterIO", "the register reader is not ImportRegisterIO")
    for name in ("args", "return_value"):
        _need_shape("native_platform:import_register_io.<locals>.ImportRegisterIO." + name, type(io).__dict__.get(name))
    for name in ("read_batch", "read", "write"):
        _need(isinstance(getattr(io, name, None), ctypes._CFuncPtr), "the register reader has no %s" % name)
    _need(_address(io.handle) == _address(machine._uch) != 0, "the register reader talks to another Unicorn")
    for field, register in (("r0", arm.UC_ARM_REG_R0), ("lr", arm.UC_ARM_REG_LR), ("pc", arm.UC_ARM_REG_PC)):
        value = getattr(io, field, None)
        _need(isinstance(value, ctypes.c_int) and value.value == register, "the register reader's %s is not %s" % (field, field.upper()))

    # The register calls, tried once with this file's own buffers. R0 is written back unchanged.
    buffers = _Buffers(arm.UC_ARM_REG_R0, arm.UC_ARM_REG_LR)
    status = io.read_batch(io.handle, buffers.ids, buffers.pointers, buffers.two)
    _need(status == 0, "reading R0 and LR in one call failed (status %s)" % status)
    first, link = buffers.values[0], buffers.values[1]
    _need(first == machine.reg_read(arm.UC_ARM_REG_R0) and link == machine.reg_read(arm.UC_ARM_REG_LR),
          "reading R0 and LR in one call gave other values than machine.reg_read")
    buffers.out.value = first
    status = io.write(io.handle, io.r0, buffers.out_pointer)
    _need(status == 0 and machine.reg_read(arm.UC_ARM_REG_R0) == first, "writing R0 back unchanged failed (status %s)" % status)
    jit_regs = (ctypes.c_uint32 * 16)()
    backend.lib.dp_get_regs(backend.handle, jit_regs)

    plan = _Plan()
    plan.runtime, plan.machine, plan.backend, plan.bridge, plan.heap, plan.io = runtime, machine, backend, bridge, heap, io
    plan.platform, plan.handlers, plan.original, plan.UcError = platform, handlers, original, unicorn.UcError
    plan.code_hook, plan.import_hook, plan.wide, plan.thunk = code_hook, import_hook, wide, thunk
    plan.stubs, plan.buffers, plan.jit_regs, plan.dispatch = stubs, buffers, jit_regs, dispatch
    plan.counter = counter
    return plan


def _prove(address, argument, link):
    """The first fast calls only: the one thing that could not be tried without the real game.
    Raises _Contract when the engine did not exchange the registers the way its source text says.

    On the way out (jit_dispatch.c, scratch(d,0)): had the result of the fast call before this one not
    reached the engine, the engine would still stand on that stub, report "no progress" (128), let
    Unicorn make one step there (which runs the bridge's own hook once: its fallback counter goes up
    by one) and stop on the same stub again. So: one more stop of the dispatcher, one more interpreter
    step and one more bridge fallback since the fast call before, and nothing else, means exactly that.
    (R0 is not compared: if only R0 came back and PC did not, this is the same lost result.)
    A healthy engine cannot show this: another stop between two fast calls adds to the dispatcher's
    count, and an interpreter step anywhere but on an import stub does not reach the bridge.

    On the way in (scratch(d,1)): Unicorn's R0 and LR must be the engine's own, and the engine must
    stand on this stub."""
    st = S
    backend = st.backend
    hits, steps, falls = backend.dispatcher.hits, backend.fallbacks, st.counter(st.bridge.context, 2)
    if st.prove_hits is not None and address == st.prove_address and hits == st.prove_hits + 1 \
            and steps == st.prove_steps + 1 and falls == st.prove_falls + 1:
        problem = _Contract("the result of the fast call before this one (stub %#x) did not reach the engine: it "
                            "stood on the stub again after one interpreter step" % address)
        problem.lost = True
        raise problem
    regs = st.jit_regs
    backend.lib.dp_get_regs(backend.handle, regs)
    if regs[0] != argument or regs[14] != link or (regs[15] & 0xfffffffe) != address:
        raise _Contract("at stub %#x Unicorn reported R0=%#x LR=%#x, the engine itself holds R0=%#x LR=%#x PC=%#x"
                        % (address, argument, link, regs[0], regs[14], regs[15]))
    st.prove_address, st.prove_hits, st.prove_steps, st.prove_falls = address, hits, steps, falls
    st.prove -= 1
    st.proved += 1


def _make_call(name, plan):
    """The function the engine calls for one stub. Everything it touches per call is a local name here."""
    st = S
    is_malloc = name == "malloc"
    rt, machine, io, buffers = plan.runtime, plan.machine, plan.io, plan.buffers
    read_batch, write, handle = io.read_batch, io.write, io.handle
    reg_r0, reg_pc = io.r0, io.pc
    ids, pointers, two, values = buffers.ids, buffers.pointers, buffers.two, buffers.values
    out, out_pointer, link_pointer = buffers.out, buffers.out_pointer, buffers.link_pointer
    original, UcError, platform, clock = plan.original, plan.UcError, plan.platform, time.monotonic

    def call(engine, address, size, data):
        if st.active:
            counted = False
            try:
                # Part 1: this file's own mechanics. Nothing here changes the guest.
                if getattr(machine, "_jit_skip_hooks", False):         # experimental_jit.py:21
                    return None
                status = read_batch(handle, ids, pointers, two)        # R0 and LR, as Unicorn has them now
                if status:
                    raise UcError(status)
                argument = values[0]
                proving = st.prove
                if proving:
                    _prove(address, argument, values[1])
                rt.import_counts[name] += 1                            # native_platform.py:1146
                counted = True
                bridge = getattr(rt, "_native_bridge", None)           # graphics_platform.py:296-298
                sync = False
                if bridge is not None and getattr(bridge, "client_state_supported", False):
                    counters, pending = bridge.draw_counters, bridge.client_pending
                    # sync_client_state does something exactly when one of these two says so
                    # (compiled_bridge.py:489-510); asking first saves two Python calls.
                    sync = ((counters is not None and counters[0] != bridge.seen_draws)
                            or (pending is not None and bool(pending[0])))
            except Exception as error:
                contract = isinstance(error, _Contract)
                lost = contract and error.lost
                _stumble(name, error, counted)
                if lost:
                    _redeliver(name)                                   # finish the call before; do not run it twice
                    return None
                if contract:
                    _hand_over_synced(engine, address, size)
                    return None
            except BaseException as error:                             # Ctrl+C and the like: as the old road
                _hand_on(name, error)
                return None
            else:
                try:
                    # Part 2: the game's own steps, in the game's order.
                    if sync:
                        bridge.sync_client_state()
                    if is_malloc:
                        result = rt.heap.malloc(argument)              # native_platform.py:1213
                        if not result:
                            rt.word(rt.errno_address, platform.errno.ENOMEM)
                    else:
                        rt.heap.free(argument)                         # native_platform.py:1220
                        result = 0
                    rt.bindings_called.add(name)                       # native_platform.py:1174
                    out.value = result & 0xffffffff                    # native_platform.py:1175, 207
                    if proving:
                        st.last_result = out.value
                    status = write(handle, reg_r0, out_pointer)
                    if status:
                        raise UcError(status)
                    status = write(handle, reg_pc, link_pointer)       # native_platform.py:211
                    if status:
                        raise UcError(status)
                    deadline = rt._slice_deadline                      # cooperative_platform.py:95-99
                    if deadline and clock() >= deadline:
                        rt.boundary_preemptions += 1
                        machine.emu_stop()
                except BaseException as error:
                    _hand_on(name, error)
                return None
        try:
            st.passed += 1
            original(engine, address, size, None)                      # the old road, from its first step
        except BaseException as error:
            _lost(name, error)
        return None
    return call


def _stumble(name, error, counted):
    """An error before the allocator was called: take back the count, switch off. Never raises."""
    try:
        st = S
        st.active = False
        st.stumbles += 1
        if counted:
            st.runtime.import_counts[name] -= 1      # the old road counts this call itself
        if getattr(error, "lost", False):
            _switch_off("%s; that result is handed over again with a full register copy" % _describe(error))
        else:
            _switch_off("%s before the %s call was started; that call went the old road" % (_describe(error), name))
    except BaseException:
        pass


def _hand_on(name, error):
    """An error from the game's own steps: keep the first one and stop the engine, exactly as Unicorn's
    wrapper does for the old road (unicorn.py, uccallback). Then switch off. Never raises."""
    st = S
    try:
        machine = st.machine
        if machine._hook_exception is None:
            machine._hook_exception = error
        machine.emu_stop()
    except BaseException:
        pass
    try:
        st.handed_on += 1
        _switch_off("%s during a %s call; it was handed to the engine as the old road would" % (_describe(error), name))
    except BaseException:
        pass


def _lost(name, error):
    try:
        _switch_off("the old road could not be entered for a %s call: %s" % (name, _describe(error)))
    except BaseException:
        pass


def _others_cover(address):
    st = S
    callbacks = st.machine._callbacks
    for key, record in list(st.backend.hooks.items()):
        if key == st.wide_key or key in st.own:
            continue
        if record[0] & st.code_hook and key in callbacks and record[1] <= address <= record[2]:
            return True
    return False


def _hand_over_synced(engine, address, size):
    """The engine did not behave as its source says. Give this call to the old road the way the engine's own
    fallback does: all registers into Unicorn first, back afterwards (jit_dispatch.c, proxy_fallback), using
    the engine's own helpers. If another hook shares this address the engine has copied them already."""
    st = S
    backend = st.backend
    synced = False
    try:
        if not _others_cover(address):
            backend.into_unicorn()
            synced = True
    except BaseException as error:
        _note_once("sync out", "copying the registers into Unicorn failed: %s" % _describe(error))
    try:
        st.passed += 1
        st.original(engine, address, size, None)
    except BaseException as error:
        _note_once("old road", "the old road could not be entered: %s" % _describe(error))
    if synced:
        try:
            backend.into_jit()
        except BaseException as error:
            _note_once("sync in", "copying the registers back failed: %s" % _describe(error))


def _redeliver(name):
    """The result of the fast call before this one did not reach the engine, which therefore stands on the
    stub again exactly as it stood before that call. Finish THAT call instead of running it a second
    time: the engine's whole state into Unicorn, the kept result into R0, PC from LR, and the whole state
    back into the engine, with the engine's own two helpers (experimental_jit.py:130-148). Never raises."""
    st = S
    try:
        backend, io, buffers = st.backend, st.io, st.buffers
        backend.into_unicorn()
        status = io.read_batch(io.handle, buffers.ids, buffers.pointers, buffers.two)   # LR as it is now
        if status:
            raise RuntimeError("Unicorn refused to give R0 and LR (status %s)" % status)
        buffers.out.value = st.last_result
        status = io.write(io.handle, io.r0, buffers.out_pointer)
        if not status:
            status = io.write(io.handle, io.pc, buffers.link_pointer)
        if status:
            raise RuntimeError("Unicorn refused to take R0 or PC (status %s)" % status)
        backend.into_jit()
        st.redelivered += 1
        _note_once("handed over again", "the lost result of a %s call (%#x) was handed to the engine again with a "
                   "full register copy; the call was not run twice" % (name, st.last_result))
    except BaseException as error:
        _note_once("not handed over", "the lost result of a %s call could not be handed over again (%s); the old "
                   "road will run that call once more" % (name, _describe(error)))


def _fresh_key(number, *tables):
    key = KEY_BASE - number
    while any(key in table for table in tables):
        key -= 0x10000
    return key


def _install(plan):
    """Split the bridge's row around the two stubs and add this file's two rows. All or nothing."""
    st = S
    backend, machine = plan.backend, plan.machine
    hooks, callbacks, traps = backend.hooks, machine._callbacks, backend.traps
    wide, thunk = plan.wide, plan.thunk
    kind, context = wide[0], wide[4]
    low, high = sorted(plan.stubs.values())
    spans = [span for span in ((BASE, low - 1), (low + 1, high - 1), (high + 1, END)) if span[0] <= span[1]]
    narrow = (kind, spans[0][0], spans[0][1], thunk, context)   # keeps the bridge's key and place in the table
    own, thunks = {}, {}
    for span in spans[1:]:
        key = _fresh_key(len(own) + 1, hooks, callbacks, own)
        own[key] = (kind, span[0], span[1], thunk, context)
        thunks[key] = thunk
    for name in NAMES:
        function = CALLBACK(_make_call(name, plan))
        KEEP.append(function)
        key = _fresh_key(len(own) + 1, hooks, callbacks, own)
        own[key] = (kind, plan.stubs[name], plan.stubs[name], function, None)
        thunks[key] = function

    st.runtime, st.machine, st.backend, st.bridge, st.heap, st.io = (
        plan.runtime, machine, backend, plan.bridge, plan.heap, plan.io)
    st.platform, st.handlers, st.original, st.code_hook = plan.platform, plan.handlers, plan.original, plan.code_hook
    st.wide_key, st.wide, st.narrow, st.thunk = plan.import_hook, wide, narrow, thunk
    st.own, st.thunks, st.added_traps, st.stubs = own, thunks, [], dict(plan.stubs)
    st.jit_regs, st.dispatch, st.buffers, st.counter = plan.jit_regs, plan.dispatch, plan.buffers, plan.counter
    st.prove, st.proved, st.prove_address, st.last_result, st.redelivered = PROVE_CALLS, 0, None, 0, 0
    st.prove_hits = st.prove_steps = st.prove_falls = None
    counts = plan.runtime.import_counts
    st.base_counts = dict((name, counts.get(name, 0)) for name in NAMES)
    st.final_calls = None
    try:
        for record in [narrow] + list(own.values()):
            pair = (record[1], record[2])
            if pair not in traps:               # the wide trap covers them: no word to the JIT core is needed
                traps.add(pair)
                st.added_traps.append(pair)
        for key, function in thunks.items():
            callbacks[key] = function
        for key, record in own.items():
            hooks[key] = record
        hooks[st.wide_key] = narrow             # last: until here the wide row still served every stub
        st.installed = True
    except BaseException:
        st.installed = True
        _remove_rows()
        raise
    st.rows_seen = len(hooks)
    st.active = True
    st.phase, st.on_frame = "on", st.frames
    _note("on from frame %d: malloc at %#x and free at %#x are answered here; engine loop: %s; the first %d calls "
          "are cross-checked" % (st.frames, st.stubs["malloc"], st.stubs["free"], st.dispatch, PROVE_CALLS))


def _remove_rows():
    """Put the engine's tables back. Returns what could not be put back (nothing, normally). Never raises."""
    st = S
    problems = []
    try:
        st.active = False
        if not st.installed:
            return problems
        backend, machine = st.backend, st.machine
        hooks, callbacks, traps = backend.hooks, machine._callbacks, backend.traps
        current = hooks.get(st.wide_key, _MISSING)
        if current is not st.narrow and current is not st.wide:
            # Someone else changed the bridge's row. Taking this file's rows away could leave the two
            # stubs without any row, so they stay; their functions now only pass calls to the old road.
            problems.append("the bridge's row is no longer the one put there; this file's rows were left in place "
                            "and pass every call to the old road")
            return problems
        hooks[st.wide_key] = st.wide            # first: the two stubs are never without a row
        st.installed = False
        for key, record in st.own.items():
            if hooks.get(key, _MISSING) is record:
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
            backend.hooks_changed()             # the engine rebuilds its table before the next call
    except BaseException as error:
        problems.append(_describe(error))
    finally:
        if problems:
            st.restore_problems.extend(problems)
    return problems


def _calls_now():
    counts = S.runtime.import_counts
    return dict((name, counts.get(name, 0) - S.base_counts.get(name, 0)) for name in NAMES)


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
    """Common end of every way of going off: remember the numbers, restore the tables, say it once."""
    st = S
    st.active = False
    if st.installed and st.final_calls is None:
        try:
            st.final_calls = _calls_now()
        except Exception:
            st.final_calls = None
    problems = _remove_rows()
    st.phase, st.reason = phase, reason
    _unhook_frame()
    _note("%s: %s%s" % (phase, reason, ("; not restored: " + "; ".join(problems)) if problems else ""))


def _switch_off(reason):
    _stop("switched off", reason)


def uninstall():
    """Take this file out again: the engine's tables and the frame hook are put back exactly as they were.
    Safe at any time and more than once; never raises. Returns what could not be put back (normally [])."""
    try:
        st = S
        was = st.phase
        st.active = False
        if st.installed and st.final_calls is None:
            try:
                st.final_calls = _calls_now()
            except Exception:
                st.final_calls = None
        problems = _remove_rows()
        _unhook_frame()
        if was in ("waiting", "on"):
            st.phase, st.reason, st.armed = "uninstalled", "uninstall() was called", False
            _note("uninstalled%s" % (("; not restored: " + "; ".join(problems)) if problems else ""))
        return problems
    except BaseException as error:
        return [_describe(error)]


def _health():
    """While on, once a frame: is everything still as it was installed? None, or what changed."""
    st = S
    rt, machine, backend, bridge = st.runtime, st.machine, st.backend, st.bridge
    if getattr(rt, "_experimental_jit", None) is not backend or not backend.handle:
        return "the game closed or replaced the fast engine"
    if getattr(rt, "_native_bridge", None) is not bridge or not bridge.installed:
        return "the game closed or replaced the bridge"
    if rt.import_hook != st.wide_key:
        return "the import hook changed"
    hooks, callbacks = backend.hooks, machine._callbacks
    if hooks.get(st.wide_key) is not st.narrow or callbacks.get(st.wide_key) is not st.thunk:
        return "the bridge's row or hook was changed"
    for key, record in st.own.items():
        if hooks.get(key) is not record or callbacks.get(key) is not st.thunks[key]:
            return "one of this file's rows or callbacks was changed"
    if rt.heap is not st.heap or rt.register_io is not st.io:
        return "the allocator or the register reader was replaced"
    for name, address in st.stubs.items():
        if rt.import_names.get(address) != name or st.platform.COMMON_IMPORTS.get(name) is not st.handlers[name]:
            return "the stub or the game's handler of %s changed" % name
    if len(hooks) != st.rows_seen:
        st.rows_seen = len(hooks)
        for key, record in hooks.items():
            if key != st.wide_key and key not in st.own and record[0] & st.code_hook and key in callbacks \
                    and record[1] <= END and record[2] >= BASE:
                return "another code hook now covers import stubs (%#x-%#x)" % (record[1], record[2])
    return None


def _find_runtime():
    """The frame loop keeps the game's runtime in a local called 'runtime' (run_client.py:96); read it."""
    frame = sys._getframe(2)
    try:
        for _ in range(12):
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
    if st.phase == "on":
        problem = _health()
        if problem:
            _switch_off(problem)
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
        plan = _examine(runtime, backend)
    except _Refuse as refusal:
        _stop("refused", str(refusal))
        return
    except Exception as error:
        _stop("refused", "looking at the engine failed: %s" % _describe(error))
        return
    try:
        _install(plan)
    except Exception as error:
        _stop("refused", "the rows could not be put in: %s" % _describe(error))


def _make_frame_hook(original):
    def wait_for_frame(*args, **kwargs):
        if S.watching:
            try:
                _frame_step()
            except Exception as error:
                try:
                    _stop("switched off", "the end-of-frame step failed: %s" % _describe(error))
                except Exception:
                    S.watching = False
        return original(*args, **kwargs)
    wait_for_frame._nemo_fastcalls = True
    return wait_for_frame


def summary():
    """Numbers for the session report. Never raises."""
    try:
        st = S
        info = {"version": VERSION, "switch": SWITCH, "wanted": os.environ.get(SWITCH) == "1", "armed": st.armed,
                "state": st.phase, "reason": st.reason, "frames_seen": st.frames, "on_from_frame": st.on_frame,
                "engine_loop": st.dispatch, "passed_to_old_road": st.passed, "errors_before_the_call": st.stumbles,
                "errors_handed_to_engine": st.handed_on, "cross_checks_passed": st.proved,
                "cross_checks_left": st.prove, "lost_results_handed_over_again": st.redelivered,
                "not_restored": list(st.restore_problems)}
        if st.stubs:
            info["stubs"] = dict((name, "%#x" % address) for name, address in st.stubs.items())
            calls = st.final_calls
            if calls is None and st.installed:
                calls = _calls_now()
            info["fast_calls"] = calls
        return info
    except Exception as error:
        return {"version": VERSION, "state": "summary failed: %s" % _describe(error)}


def apply(notes=None):
    """Arm the switch if NEMO_FIX_CALLS is exactly 1. Returns True when it is armed. Never raises.

    Armed means: the end-of-frame hook is in place and waits for the fast engine. Whether the short way was
    really installed is in summary()["state"] and in the notes."""
    try:
        if os.environ.get(SWITCH) != "1":
            return False                  # off: nothing is imported, wrapped or noted
        st = S
        if notes is not None:
            st.notes = notes
        if st.armed:
            return st.phase in ("waiting", "on")
        if st.phase not in ("off", "uninstalled"):
            return False                  # it went off by itself in this session; it stays off
        import frame_pacing
        current = frame_pacing.wait_for_frame
        if getattr(current, "_nemo_fastcalls", False):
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
