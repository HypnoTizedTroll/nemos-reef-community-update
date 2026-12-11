"""Fish and animal skinning on the graphics card - part of KL's local package for Nemo's Reef Revival (2026-12-08).

OPT-IN: it runs only when the environment has NEMO_FIX_GPUSKIN exactly '1'. Otherwise apply() returns False and
changes nothing. NEMO_FIX_GPUSKIN_SET picks the parts: "all" (default), "draw" or "road".

Why (diagnosis/2026-12-08_perf-study): the compiled draw code refuses every draw while the matrix palette is on
(native_draw.c:154), so each skinned draw goes through GraphicsPlatform.draw in Python, which skins every vertex on
the CPU (palette_skinning.py) - about 210 us per skinned draw in the game, 8.9 ms a frame at ~700 draws, 15.8 ms at
~1050. The palette calls themselves (glCurrentPaletteMatrixOES, glLoadMatrixf in palette mode, glMatrixMode) all
take the full Python road, about 5 us each.

Part "draw": GraphicsPlatform.draw is wrapped. A draw with the palette on and a shape this file knows is drawn by a
GLSL 1.20 vertex-shader-only program, straight from the game's own buffers (the host's buffer ids are the game's) or
from shared-heap client arrays: eye = sum of weight x palette[index] x vertex, gl_Position = projection x eye,
texture coordinates through the texture matrices, colour as given. No fragment shader is attached, so texture
environment, fog, alpha test, blending, depth and culling stay the fixed-function ones. Everything else - palette
off, normals, point-size arrays, GL_FIXED colours, byte texture coordinates, client arrays outside the shared heap,
any error - goes to the game's own draw, unchanged. Lighting found on (sampled every AUDIT_EVERY draws; the game
never configures lights) turns the part off. Known difference: a matrix index of 32 or more stops the game in the
original; the shader clamps it to 31.

Part "road": three rows of the compiled bridge's import table are rewritten so the bridge (C) calls small ctypes
functions of this file instead of falling back to the Python road: glCurrentPaletteMatrixOES (operation 0 -> 101),
glMatrixMode (114 -> 101) and glLoadMatrixf (stays 115; its function is switched to this file's palette loader while
the guest's matrix mode is the palette, and the C matrix mode is held at MODELVIEW so C never falls back for it).
They do exactly what GraphicsPlatform.bind_import does for these calls (graphics_platform.py:460-467, 549-554).
Only on the bridge library this file was written against (BRIDGE_SHA256) and only while check_each_call is off.
glEnable/glDisable(0x8840) keep the Python road.

Game code: every game function this file wraps or copies must have the installed 02cc458 shape (EXPECTED, from
diagnosis/2026-12-08_gpuskin-build/q_shapes_gpuskin.py); any difference keeps the part off and says why.
Counters for the session report: summary(). Undo: start the game without NEMO_FIX_GPUSKIN=1. uninstall() puts
everything back. Runs on Python 3.12 to 3.14; standard library only.
"""
import ctypes as C
import hashlib
import os
import struct
import sys

VERSION = "KL local package 2026-12-08 / gpu skinning 1"
SWITCH = "NEMO_FIX_GPUSKIN"
SET_SWITCH = "NEMO_FIX_GPUSKIN_SET"
PARTS = {"all": ("draw", "road"), "draw": ("draw",), "road": ("road",)}
MAX_ERRORS = 3
AUDIT_EVERY = 256
MAX_NOTES = 20
PALETTE_SIZE = 32
MAX_TEXTURE_UNITS = 8

# Shapes read from the INSTALLED bundle's Python 3.14 code objects by q_shapes_gpuskin.py: file, first line,
# arguments, number and digest of names, number and digest of locals, digest of the set of constants (strings,
# floats, ints outside 0..255, looked for inside tuples and frozensets too). The 02cc458 source compiled by 3.12
# gives the same.
EXPECTED = {
    'compiled_bridge:NativeBridge.publish_draw_state':
        ('compiled_bridge.py', 449, 1, 40, 0x3ab00b0dce289c19, 17, 0x6231c5911e5ee77a, 0xc2523e8bc1541746),
    'compiled_bridge:NativeBridge.sync_client_state':
        ('compiled_bridge.py', 505, 1, 22, 0x30312d172c187fee, 15, 0x4908f56f68ac3751, 0x2b7675cfc56855d5),
    'compiled_bridge:NativeBridge.sync_counts':
        ('compiled_bridge.py', 558, 1, 17, 0xe554dec58128854a, 6, 0xfc4839fd49286b9c, 0xcbf29ce484222325),
    'graphics_platform:GraphicsPlatform.bind_import':
        ('graphics_platform.py', 295, 3, 89, 0x6e482c7442f977cc, 51, 0x1438b7e1ad1e401a, 0x5bb49d3f3a127a88),
    'graphics_platform:GraphicsPlatform.draw':
        ('graphics_platform.py', 176, 4, 53, 0x32d46a696ea8d0c8, 36, 0x05b221bdc53b5c3e, 0xe8058522fedf530a),
    'palette_skinning:Palette.load':
        ('palette_skinning.py', 51, 2, 5, 0x800fd5ecd6328624, 2, 0xca380cee18718224, 0x5a161dcc4c984a36),
    'palette_skinning:Palette.select':
        ('palette_skinning.py', 46, 2, 3, 0xb2cfd1516e3cec09, 2, 0x85d5a04203c29abd, 0x1f44986726378f01),
}
# SHA-256 of the installed _internal/native/nemo_bridge.dll (its C is native_bridge.c at 02cc458).
BRIDGE_SHA256 = "50baabc9dfc42980572d0457e0e56cd6bcf033bb0a81e899262b3b6e5a56590b"
_LABELS = ("file", "first line", "number of arguments", "number of names", "names", "number of locals", "locals",
           "constants")

BYTE, UBYTE, SHORT, USHORT, INT, FLOAT, FIXED = 0x1400, 0x1401, 0x1402, 0x1403, 0x1404, 0x1406, 0x140c
SIZES = {BYTE: 1, UBYTE: 1, SHORT: 2, USHORT: 2, FLOAT: 4, FIXED: 4}
INDEX_KINDS = (UBYTE, USHORT)
COLOR_KINDS = (BYTE, UBYTE, SHORT, USHORT, FLOAT)       # desktop glColorPointer takes these as the game gives them
TEXCOORD_KINDS = (SHORT, FLOAT, FIXED)                 # desktop glTexCoordPointer has no byte types
ELEMENT_SIZES = {UBYTE: 1, USHORT: 2}
VERTEX_ARRAY, NORMAL_ARRAY, COLOR_ARRAY, TEXCOORD_ARRAY = 0x8074, 0x8075, 0x8076, 0x8078
INDEX_ARRAY, WEIGHT_ARRAY, POINT_SIZE_ARRAY = 0x8844, 0x86ad, 0x8b9c
ARRAY_BUFFER, ELEMENT_BUFFER = 0x8892, 0x8893
PALETTE_MODE, MODELVIEW, TEXTURE0, LIGHTING, FOG = 0x8840, 0x1700, 0x84c0, 0x0B50, 0x0B60
LOCATIONS = {"position": 0, "index": 6, "weight": 7}   # 6 and 7 alias no fixed-function array on NVIDIA
FIXED_SCALE = 1.0 / 65536.0
SCALES = tuple(tuple(FIXED_SCALE if component < count else 1.0 for component in range(4)) for count in range(5))
ONES = SCALES[0]

U, I, F, B, P = C.c_uint, C.c_int, C.c_float, C.c_ubyte, C.c_void_p
CALL = getattr(C, "WINFUNCTYPE", C.CFUNCTYPE)
_GL = {  # attribute: (GL name, result, argument types)
    "create_shader": ("glCreateShader", U, (U,)), "shader_source": ("glShaderSource", None, (U, I, P, P)),
    "compile_shader": ("glCompileShader", None, (U,)), "shader_iv": ("glGetShaderiv", None, (U, U, P)),
    "shader_log": ("glGetShaderInfoLog", None, (U, I, P, P)), "create_program": ("glCreateProgram", U, ()),
    "attach_shader": ("glAttachShader", None, (U, U)),
    "bind_attrib": ("glBindAttribLocation", None, (U, U, C.c_char_p)),
    "link_program": ("glLinkProgram", None, (U,)), "program_iv": ("glGetProgramiv", None, (U, U, P)),
    "program_log": ("glGetProgramInfoLog", None, (U, I, P, P)),
    "uniform_location": ("glGetUniformLocation", I, (U, C.c_char_p)),
    "integer": ("glGetIntegerv", None, (U, P)), "is_enabled": ("glIsEnabled", B, (U,)),
    "use_program": ("glUseProgram", None, (U,)), "uniform_matrices": ("glUniformMatrix4fv", None, (I, I, B, P)),
    "uniform1i": ("glUniform1i", None, (I, I)), "uniform4f": ("glUniform4f", None, (I, F, F, F, F)),
    "attrib_pointer": ("glVertexAttribPointer", None, (U, I, U, B, I, P)),
    "enable_attrib": ("glEnableVertexAttribArray", None, (U,)),
    "disable_attrib": ("glDisableVertexAttribArray", None, (U,)),
    "enable_client": ("glEnableClientState", None, (U,)), "disable_client": ("glDisableClientState", None, (U,)),
    "bind_buffer": ("glBindBuffer", None, (U, U)), "client_texture": ("glClientActiveTexture", None, (U,)),
    "color_pointer": ("glColorPointer", None, (I, U, I, P)),
    "texcoord_pointer": ("glTexCoordPointer", None, (I, U, I, P)),
    "draw_arrays": ("glDrawArrays", None, (U, I, I)), "draw_elements": ("glDrawElements", None, (U, I, U, P)),
}
_MATRIX = struct.Struct("<16f")


class _Failed(Exception):
    """The GL program could not be made; the text says why."""


class _GLCalls:
    def __init__(self, graphics):
        for attribute, (name, result, arguments) in _GL.items():
            setattr(self, attribute, graphics.function(name, result, *arguments))


class _State:
    def __init__(self):
        self.notes = None
        self.noted = 0
        self.applied = False
        self.state, self.why = "off", None
        self.parts = ()
        self.owner = self.original = self.wrapper = None
        # draw part
        self.draw_state, self.draw_why = "off", None
        self.graphics = self.gl = None
        self.program = 0
        self.texture_units = 0
        self.locations = {}
        self.cache = {}
        self.palette_buffer = (C.c_float * (16 * PALETTE_SIZE))()
        self.uploaded = None
        self.audit_countdown = 1
        self.palette_draws = self.gpu_draws = self.draw_errors = self.palette_uploads = 0
        self.audits = self.fog_seen = 0
        self.fallbacks = {}
        self.last_error = None
        # road part
        self.road_pending = False
        self.road_state, self.road_why = "off", None
        self.runtime = self.bridge = None
        self.saved_rows = []
        self.added_slot = None
        self.load_entry = None
        self.real_mode = self.real_load = None
        self.real_load_address = self.load_address = None
        self.select_calls = self.mode_calls = self.palette_loads = self.forwarded_loads = 0
        self.out_of_range = self.road_errors = 0


S = _State()


def _note(text):
    try:
        if S.notes is not None and S.noted < MAX_NOTES and len(S.notes) < 400:
            S.notes.append("gpu skinning: " + str(text))
            S.noted += 1
    except Exception:
        pass


def _describe(error):
    try:
        return "%s: %s" % (type(error).__name__, error)
    except Exception:
        return "an error that could not be described"


def _digest(names):
    """FNV-1a, 64 bit, over the sorted names joined by line breaks (as nemo_local_zoom.py)."""
    value = 0xcbf29ce484222325
    for byte in "\n".join(sorted(names)).encode("utf-8"):
        value = ((value ^ byte) * 0x100000001b3) & 0xffffffffffffffff
    return value


def _constants(values):
    kept = set()
    pending = list(values)
    while pending:
        value = pending.pop()
        if type(value) in (tuple, frozenset):
            pending.extend(value)
        elif type(value) in (str, float) or (type(value) is int and not 0 <= value <= 255):
            kept.add(repr(value))
    return _digest(kept)


def shape_problem(key, thing):
    """None when 'thing' has the installed shape recorded for 'key', else why not."""
    expected = EXPECTED.get(key)
    if expected is None:
        return "no expected shape is recorded for %s" % key
    code = getattr(thing, "__code__", thing)
    if not hasattr(code, "co_names"):
        return "%s was not found or is not a plain Python function" % key
    found = (os.path.basename(code.co_filename.replace("\\", "/")), code.co_firstlineno, code.co_argcount,
             len(code.co_names), _digest(code.co_names), len(code.co_varnames), _digest(code.co_varnames),
             _constants(code.co_consts))
    if found == tuple(expected):
        return None
    return "%s is not the version this file was written for (differs in: %s)" % (
        key, ", ".join(label for label, here, wanted in zip(_LABELS, found, expected) if here != wanted))


def _method_problem(module, owner_name, name):
    owner = getattr(module, owner_name, None)
    return shape_problem("%s:%s.%s" % (module.__name__, owner_name, name), getattr(owner, "__dict__", {}).get(name))


# ---------------------------------------------------------------- the GL program

def _shader_source(units):
    top = PALETTE_SIZE - 1
    lines = ["#version 120",
             "attribute vec4 a_position;", "attribute vec4 a_index;", "attribute vec4 a_weight;",
             "uniform mat4 u_palette[%d];" % PALETTE_SIZE, "uniform int u_units;",
             "uniform vec4 u_position_scale;", "uniform vec4 u_weight_scale;",
             "uniform vec4 u_tex_scale[%d];" % units,
             "void main() {",
             "    vec4 v = a_position * u_position_scale;",
             "    vec4 w = a_weight * u_weight_scale;",
             "    vec4 eye = w.x * (u_palette[int(min(a_index.x, %d.0))] * v);" % top,
             "    if (u_units > 1) eye += w.y * (u_palette[int(min(a_index.y, %d.0))] * v);" % top,
             "    if (u_units > 2) eye += w.z * (u_palette[int(min(a_index.z, %d.0))] * v);" % top,
             "    gl_Position = gl_ProjectionMatrix * eye;",
             "    gl_ClipVertex = eye;",
             "    gl_FogFragCoord = abs(eye.z / eye.w);",
             "    gl_FrontColor = gl_Color;",
             "    gl_FrontSecondaryColor = gl_SecondaryColor;"]
    lines += ["    gl_TexCoord[%d] = gl_TextureMatrix[%d] * (gl_MultiTexCoord%d * u_tex_scale[%d]);" % (u, u, u, u)
              for u in range(units)]
    return "\n".join(lines + ["}", ""])


def _log(gl, getter, handle):
    text = C.create_string_buffer(512)
    getter(handle, 512, None, text)
    return text.value.decode("utf-8", "replace").strip()[:200]


def _build_program(graphics):
    gl = _GLCalls(graphics)
    limits = []
    for token in (0x84E2, 0x8871):                # fixed-function texture units, texture coordinate sets
        value = C.c_int(0)
        gl.integer(token, C.byref(value))
        limits.append(value.value)
    units = max(1, min(limits[0], limits[1], MAX_TEXTURE_UNITS))
    source = _shader_source(units).encode("ascii")
    shader = gl.create_shader(0x8B31)
    gl.shader_source(shader, 1, (C.c_char_p * 1)(source), None)
    gl.compile_shader(shader)
    status = C.c_int(0)
    gl.shader_iv(shader, 0x8B81, C.byref(status))
    if not status.value:
        raise _Failed("the vertex shader did not compile: " + _log(gl, gl.shader_log, shader))
    program = gl.create_program()
    gl.attach_shader(program, shader)
    for name, location in LOCATIONS.items():
        gl.bind_attrib(program, location, ("a_" + name).encode("ascii"))
    gl.link_program(program)
    status = C.c_int(0)
    gl.program_iv(program, 0x8B82, C.byref(status))
    if not status.value:
        raise _Failed("the program did not link: " + _log(gl, gl.program_log, program))
    names = ["u_palette", "u_units", "u_position_scale", "u_weight_scale"] + ["u_tex_scale[%d]" % u for u in range(units)]
    locations = {name: gl.uniform_location(program, name.encode("ascii")) for name in names}
    missing = [name for name, location in locations.items() if location < 0]
    if missing:
        raise _Failed("the program has no uniform %s" % ", ".join(missing))
    S.graphics, S.gl, S.program, S.texture_units, S.locations = graphics, gl, program, units, locations
    S.cache = {}
    S.uploaded = None


# ---------------------------------------------------------------- the draw

def _set(gl, name, value):
    if S.cache.get(name) != value:
        if name == "u_units":
            gl.uniform1i(S.locations[name], value)
        else:
            gl.uniform4f(S.locations[name], *value)
        S.cache[name] = value


def _gpu_draw(rt, mode, indices, elements):
    """None when the draw was done here; otherwise the reason the game's own draw does it."""
    bridge = getattr(rt, '_native_bridge', None)
    if bridge is not None and getattr(bridge, 'client_state_supported', False):
        bridge.sync_client_state()                 # as GraphicsPlatform.draw begins (graphics_platform.py:177-182)
        if getattr(bridge, 'draw_enabled', False) and bridge.draw_valid is not None and not bridge.draw_valid[0]:
            bridge.publish_draw_state()
    count = len(indices)
    if not count:
        return "empty"
    if count > 1_000_000:
        return "size"
    enabled = rt.enabled_attributes
    if (VERTEX_ARRAY, 0) not in enabled:
        return "no_vertex_array"
    if not 0 <= mode <= 6:
        return "mode"
    graphics = rt.graphics
    if graphics.check_each_call:
        return "checked_mode"
    if S.gl is None:
        try:
            _build_program(graphics)
        except _Failed as reason:
            S.draw_state, S.draw_why = "failed", str(reason)
            _note("draw part off, the game's own draw runs: " + S.draw_why)
            return "program"
    elif graphics is not S.graphics:
        return "other_context"
    attributes = rt.attributes
    position = index = weight = color = None
    texcoords = []
    for key in enabled:
        attribute = attributes.get(key)
        if attribute is None:
            return "no_pointer"
        token = key[0]
        if token == VERTEX_ARRAY:
            position = attribute
        elif token == INDEX_ARRAY:
            index = attribute
        elif token == WEIGHT_ARRAY:
            weight = attribute
        elif token == COLOR_ARRAY:
            color = attribute
        elif token == TEXCOORD_ARRAY:
            texcoords.append((key[1], attribute))
        elif token == NORMAL_ARRAY:
            return "normals"
        elif token == POINT_SIZE_ARRAY:
            return "point_size"
        else:
            return "attribute"
    if index is None or weight is None:
        return "no_index_or_weight"
    units = index[0]
    if not 1 <= units <= 3 or weight[0] != units:
        return "units"
    if index[1] not in INDEX_KINDS:
        return "index_type"
    if weight[1] not in SIZES:
        return "weight_type"
    if position[1] not in SIZES or not 1 <= position[0] <= 4:
        return "position_type"
    if color is not None and (color[1] not in COLOR_KINDS or color[0] not in (3, 4)):
        return "color_type"
    for unit, attribute in texcoords:
        if not 0 <= unit - TEXTURE0 < S.texture_units:
            return "texture_unit"
        if attribute[1] not in TEXCOORD_KINDS or not 1 <= attribute[0] <= 4:
            return "texcoord_type"
    consecutive = type(indices) is range and indices.step == 1
    first, last = (indices[0], indices[-1]) if consecutive else (min(indices), max(indices))
    heap_pointer = getattr(getattr(rt, 'heap', None), 'host_pointer', None)
    roles = [("position", 0, position), ("index", 0, index), ("weight", 0, weight)]
    if color is not None:
        roles.append(("color", 0, color))
    roles += [("texcoord", unit, attribute) for unit, attribute in texcoords]
    resolved = []
    for role, unit, (size_count, kind, stride, pointer, buffer) in roles:
        size = size_count * SIZES[kind]
        step = stride or size
        if buffer:
            data = rt.buffers.get(buffer)
            if data is None:
                return "unknown_buffer"
            if pointer + first * step < 0 or pointer + last * step + size > len(data):
                return "bounds"
            address = pointer
        else:
            start = pointer + first * step
            host = heap_pointer(start, (last - first) * step + size) if heap_pointer is not None and start >= 0 else None
            if host is None or host < first * step:
                return "client_memory"
            address = host - first * step          # the driver reads rows first..last only
        resolved.append((role, unit, size_count, kind, stride, address, buffer))
    element = backing = None
    if not consecutive:
        if elements is not None and elements[2]:
            if elements[0] not in ELEMENT_SIZES:
                return "element_type"
            element = (elements[0], elements[1], elements[2])
        else:
            host = None
            if elements is not None and elements[0] in ELEMENT_SIZES and heap_pointer is not None:
                host = heap_pointer(elements[1], count * ELEMENT_SIZES[elements[0]])
            if host is None:
                backing = (C.c_ushort * count)(*indices)
                element = (USHORT, C.addressof(backing), 0)
            else:
                element = (elements[0], host, 0)
    gl = S.gl
    S.audit_countdown -= 1
    if S.audit_countdown <= 0:
        S.audit_countdown = AUDIT_EVERY
        S.audits += 1
        if gl.is_enabled(LIGHTING):
            S.draw_state, S.draw_why = "refused", "lighting was on during a palette draw (the shader does not light)"
            _note("draw part off, the game's own draw runs: " + S.draw_why)
            return "lighting"
        if gl.is_enabled(FOG):
            S.fog_seen += 1
    position_scale = SCALES[position[0]] if position[1] == FIXED else ONES
    weight_scale = SCALES[units] if weight[1] == FIXED else ONES
    texture_scales = [ONES] * S.texture_units
    for unit, attribute in texcoords:
        if attribute[1] == FIXED:
            texture_scales[unit - TEXTURE0] = SCALES[attribute[0]]
    current = rt.buffer_bindings[ARRAY_BUFFER]
    element_binding = rt.buffer_bindings[ELEMENT_BUFFER]
    texture = rt.client_texture
    enabled_locations = []
    gl.use_program(S.program)
    try:
        matrices = rt.palette.matrices
        if matrices != S.uploaded:
            if len(matrices) != PALETTE_SIZE:
                raise ValueError("the palette does not hold %d matrices" % PALETTE_SIZE)
            old, pack, target = S.uploaded, _MATRIX.pack_into, S.palette_buffer
            for slot, matrix in enumerate(matrices):
                if old is None or old[slot] is not matrix:
                    pack(target, 64 * slot, *matrix)
            S.uploaded = None                     # stays unknown if the upload below fails
            gl.uniform_matrices(S.locations["u_palette"], PALETTE_SIZE, 0, target)
            S.uploaded = list(matrices)
            S.palette_uploads += 1
        _set(gl, "u_units", units)
        _set(gl, "u_position_scale", position_scale)
        _set(gl, "u_weight_scale", weight_scale)
        for unit in range(S.texture_units):
            _set(gl, "u_tex_scale[%d]" % unit, texture_scales[unit])
        gl.disable_client(VERTEX_ARRAY)           # generic array 0 gives the position; no stale pointer is read
        for role, unit, size_count, kind, stride, address, buffer in resolved:
            if buffer != current:
                gl.bind_buffer(ARRAY_BUFFER, buffer)
                current = buffer
            gl_kind = INT if kind == FIXED else kind
            if role == "color":
                gl.color_pointer(size_count, kind, stride, P(address))
            elif role == "texcoord":
                if unit != texture:
                    gl.client_texture(unit)
                    texture = unit
                gl.texcoord_pointer(size_count, gl_kind, stride, P(address))
            else:
                location = LOCATIONS[role]
                gl.attrib_pointer(location, size_count, gl_kind, 0, stride, P(address))
                gl.enable_attrib(location)
                enabled_locations.append(location)
        if consecutive:
            gl.draw_arrays(mode, indices[0], count)
        else:
            kind, pointer, buffer = element
            if element_binding != buffer:
                gl.bind_buffer(ELEMENT_BUFFER, buffer)
                element_binding = buffer
            gl.draw_elements(mode, count, kind, P(pointer))
    finally:
        for location in enabled_locations:
            gl.disable_attrib(location)
        gl.enable_client(VERTEX_ARRAY)
        gl.use_program(0)
        if current != rt.buffer_bindings[ARRAY_BUFFER]:
            gl.bind_buffer(ARRAY_BUFFER, rt.buffer_bindings[ARRAY_BUFFER])
        if element_binding != rt.buffer_bindings[ELEMENT_BUFFER]:
            gl.bind_buffer(ELEMENT_BUFFER, rt.buffer_bindings[ELEMENT_BUFFER])
        if texture != rt.client_texture:
            gl.client_texture(rt.client_texture)
    del backing
    rt.draws += 1
    S.gpu_draws += 1
    return None


def _draw_error(error):
    S.draw_errors += 1
    S.last_error = _describe(error)
    if S.draw_errors >= MAX_ERRORS and S.draw_state == "on":
        S.draw_state, S.draw_why = "failed", "%d errors, the last: %s" % (S.draw_errors, S.last_error)
        _note("draw part off, the game's own draw runs: " + S.draw_why)


def _make_draw(original):
    fallbacks = S.fallbacks

    def draw(self, mode, indices, elements=None):
        if S.road_pending or S.road_state == "on":
            _road_check(self)
        if S.draw_state == "on" and self.palette.enabled:
            S.palette_draws += 1
            try:
                reason = _gpu_draw(self, mode, indices, elements)
            except Exception as error:
                reason = "error"
                _draw_error(error)
            if reason is None:
                return None
            fallbacks[reason] = fallbacks.get(reason, 0) + 1
        return original(self, mode, indices, elements)

    draw.__wrapped__ = original
    draw._nemo_gpuskin = True
    return draw


# ---------------------------------------------------------------- the road

def _select(index):
    try:
        S.select_calls += 1
        palette = S.runtime.palette
        if index < palette.capacity:                # uint32: never below 0
            palette.current = index
        else:
            S.out_of_range += 1
    except Exception as error:
        _road_error(error)


def _mode(mode):
    try:
        S.mode_calls += 1
        runtime = S.runtime
        runtime.palette.matrix_mode = mode
        if mode == PALETTE_MODE:
            S.load_entry.function = S.load_address
        else:
            S.load_entry.function = S.real_load_address
            runtime.host_matrix_mode = mode
            S.real_mode(mode)
    except Exception as error:
        _road_error(error)


def _load(pointer):
    try:
        palette = S.runtime.palette
        if palette.matrix_mode == PALETTE_MODE:
            S.palette_loads += 1
            palette.matrices[palette.current] = _MATRIX.unpack(C.string_at(pointer, 64))
        else:
            S.forwarded_loads += 1                 # only after a matrix mode the road did not see
            S.real_load(pointer)
    except Exception as error:
        _road_error(error)


# Kept for the whole run: a bridge row may still point at them.
_CALLBACKS = (CALL(None, C.c_uint32)(_select), CALL(None, C.c_uint32)(_mode), CALL(None, C.c_void_p)(_load))
ROAD_NAMES = ("glCurrentPaletteMatrixOES", "glMatrixMode", "glLoadMatrixf")
ROAD_ROWS = {"glCurrentPaletteMatrixOES": (0, False), "glMatrixMode": (114, True), "glLoadMatrixf": (115, True)}


def _road_problem(rt):
    """(state, why) when the road cannot go on, else None."""
    bridge = getattr(rt, "_native_bridge", None)
    if bridge is None:
        return "off", "no compiled bridge in this run"
    module = sys.modules.get("compiled_bridge")
    if module is None or not isinstance(bridge, getattr(module, "NativeBridge", ())):
        return "refused", "the bridge is not a compiled_bridge.NativeBridge"
    for name in ("sync_counts", "sync_client_state", "publish_draw_state"):
        problem = _method_problem(module, "NativeBridge", name)
        if problem:
            return "refused", problem
    if rt.graphics.check_each_call:
        return "refused", "check_each_call is on (the bridge then hands GL calls to Python)"
    if not (getattr(bridge, "installed", False) and getattr(bridge, "context", None)):
        return "refused", "the compiled bridge is not installed"
    operations = getattr(module, "GL_OPERATIONS", {})
    if operations.get("glMatrixMode") != 114 or operations.get("glLoadMatrixf") != 115 or any(
            ROAD_NAMES[0] in table for table in (operations, getattr(module, "CLIENT_OPERATIONS", {}))):
        return "refused", "compiled_bridge's operation numbers are not the 02cc458 ones"
    palette = rt.palette
    if getattr(palette, "capacity", None) != PALETTE_SIZE or len(palette.matrices) != PALETTE_SIZE:
        return "refused", "the palette does not hold %d matrices" % PALETTE_SIZE
    for name in ROAD_NAMES:
        slot = bridge.slots.get(name)
        if slot is None:
            return "refused", "the game imports no %s" % name
        entry = bridge.entries[slot]
        operation, has_function = ROAD_ROWS[name]
        if entry.operation != operation or entry.flags != 1 or bool(entry.function) != has_function:
            return "refused", "the bridge row of %s is not the expected one (operation %d, flags %d)" % (
                name, entry.operation, entry.flags)
    path = getattr(bridge.library, "_name", None)
    try:
        with open(path, "rb") as source:
            digest = hashlib.sha256(source.read()).hexdigest()
    except (OSError, TypeError) as error:
        return "refused", "nemo_bridge library could not be read: %s" % _describe(error)
    if digest != BRIDGE_SHA256:
        return "refused", "nemo_bridge library is not the one this file was written for (sha256 %s)" % digest[:16]
    return None


def _install_road(rt):
    try:
        problem = _road_problem(rt)
        if problem:
            S.road_state, S.road_why = problem
            if problem[0] == "refused":
                _note("road stays off; palette calls keep the Python road: " + problem[1])
            return
        bridge = rt._native_bridge
        rows = {name: bridge.entries[bridge.slots[name]] for name in ROAD_NAMES}
        S.runtime, S.bridge = rt, bridge
        S.saved_rows = [(entry, entry.operation, entry.flags, entry.function) for entry in rows.values()]
        S.load_entry = rows["glLoadMatrixf"]
        S.real_load_address = rows["glLoadMatrixf"].function
        S.real_load = CALL(None, C.c_void_p)(S.real_load_address)
        S.real_mode = CALL(None, C.c_uint32)(rows["glMatrixMode"].function)
        select, mode, load = (C.cast(callback, C.c_void_p).value for callback in _CALLBACKS)
        S.load_address = load
        bridge.library.nemo_matrix_mode(bridge.context, MODELVIEW)  # C then hands every load to the row's function
        S.load_entry.function = load if rt.palette.matrix_mode == PALETTE_MODE else S.real_load_address
        rows["glMatrixMode"].function, rows["glMatrixMode"].operation = mode, 101
        rows["glCurrentPaletteMatrixOES"].function, rows["glCurrentPaletteMatrixOES"].operation = select, 101
        slot = bridge.slots["glCurrentPaletteMatrixOES"]
        if slot not in bridge.fast_slots:
            bridge.fast_slots.append(slot)      # so sync_counts books the calls C now answers
            S.added_slot = slot
        S.road_state, S.road_why = "on", None
    except Exception as error:
        _remove_road("failed", "could not be started: %s" % _describe(error))


def _remove_road(state, why):
    try:
        for entry, operation, flags, function in reversed(S.saved_rows):
            entry.operation, entry.flags, entry.function = operation, flags, function
        S.saved_rows = []
        bridge = S.bridge
        if bridge is not None:
            if S.added_slot is not None and S.added_slot in bridge.fast_slots:
                bridge.fast_slots.remove(S.added_slot)
            S.added_slot = None
            if bridge.context:                  # NativeBridge.close() freed it; C would write through NULL
                bridge.library.nemo_matrix_mode(bridge.context, S.runtime.palette.matrix_mode)
    except Exception as error:
        why += "; putting back failed: %s" % _describe(error)
    S.road_state, S.road_why = state, why
    if state != "uninstalled":
        _note("road off, palette calls take the Python road again: " + why)


def _road_error(error):
    try:
        S.road_errors += 1
        if S.road_state == "on":
            _remove_road("failed", _describe(error))
    except Exception:
        pass


def _road_check(rt):
    if S.road_pending:
        S.road_pending = False
        _install_road(rt)
    elif rt.graphics.check_each_call:
        _remove_road("refused", "check_each_call was switched on")
    elif getattr(rt, "_native_bridge", None) is not S.bridge:
        _remove_road("off", "the compiled bridge was closed or replaced")


# ---------------------------------------------------------------- apply / uninstall / summary

def _examine(graphics_platform, palette_skinning):
    owner = getattr(graphics_platform, "GraphicsPlatform", None)
    current = getattr(owner, "__dict__", {}).get("draw")
    if getattr(current, "_nemo_gpuskin", False):
        return "GraphicsPlatform.draw is already wrapped by another copy of this file"
    for module, owner_name, name in ((graphics_platform, "GraphicsPlatform", "draw"),
                                     (graphics_platform, "GraphicsPlatform", "bind_import"),
                                     (palette_skinning, "Palette", "select"),
                                     (palette_skinning, "Palette", "load")):
        problem = _method_problem(module, owner_name, name)
        if problem:
            return problem
    return None


def apply(notes=None):
    """Wrap GraphicsPlatform.draw if NEMO_FIX_GPUSKIN is exactly '1'. True when on. Never raises."""
    try:
        if notes is not None:
            S.notes = notes
        value = os.environ.get(SWITCH)
        if value != "1":
            if value is not None and not S.applied:
                _note("off (%s is %r, not exactly '1')" % (SWITCH, value))
            return False
        if S.applied:
            return S.state == "on"
        S.applied = True
        wanted = os.environ.get(SET_SWITCH, "all")
        if wanted not in PARTS:
            S.state, S.why = "refused", "%s=%r is not all, draw or road" % (SET_SWITCH, wanted)
            _note("stays off: " + S.why)
            return False
        import graphics_platform
        import palette_skinning
        problem = _examine(graphics_platform, palette_skinning)
        if problem:
            S.state, S.why = "refused", problem
            _note("stays off; the game's own draw runs unchanged: " + problem)
            return False
        S.parts = PARTS[wanted]
        S.owner = graphics_platform.GraphicsPlatform
        S.original = S.owner.__dict__["draw"]
        S.wrapper = _make_draw(S.original)
        if "draw" in S.parts:
            S.draw_state = "on"
        else:
            S.draw_why = "not in %s" % SET_SWITCH
        if "road" in S.parts:
            S.road_pending, S.road_state = True, "waiting"
        else:
            S.road_why = "not in %s" % SET_SWITCH
        S.owner.draw = S.wrapper
        S.state = "on"
        return True
    except Exception as error:
        S.state, S.why = "failed", "could not be started: %s" % _describe(error)
        _restore_draw()
        _note(S.why)
        return False


def _restore_draw():
    try:
        if S.owner is not None and S.owner.__dict__.get("draw") is S.wrapper:
            S.owner.draw = S.original
    except Exception as error:
        _note("could not put the game's draw back: %s" % _describe(error))


def uninstall():
    """Put the game's draw and the bridge rows back. Never raises."""
    try:
        if S.road_state == "on":
            _remove_road("uninstalled", "uninstall() was called")
        S.road_pending = False
        _restore_draw()
        if S.state == "on":
            S.state, S.why = "uninstalled", "uninstall() was called"
            if S.draw_state == "on":
                S.draw_state = "uninstalled"
    except Exception as error:
        _note("uninstall: %s" % _describe(error))


def summary():
    """The 'gpu_skinning' entry of the session report: plain JSON values only. Never raises."""
    try:
        return {"version": VERSION, "switch": SWITCH, "parts": list(S.parts), "state": S.state, "why": S.why,
                "draw": {"state": S.draw_state, "why": S.draw_why, "palette_draws": S.palette_draws,
                         "gpu_draws": S.gpu_draws, "fallbacks": dict(S.fallbacks), "errors": S.draw_errors,
                         "last_error": S.last_error, "palette_uploads": S.palette_uploads, "audits": S.audits,
                         "fog_seen": S.fog_seen, "texture_units": S.texture_units, "program": bool(S.program)},
                "road": {"state": S.road_state, "why": S.road_why, "select_calls": S.select_calls,
                         "mode_calls": S.mode_calls, "palette_loads": S.palette_loads,
                         "forwarded_loads": S.forwarded_loads, "out_of_range": S.out_of_range,
                         "errors": S.road_errors}}
    except Exception as error:
        return {"version": VERSION, "error": _describe(error)}
