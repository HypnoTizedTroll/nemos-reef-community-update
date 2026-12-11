"""Optional run-time patches for KL's own copy of the Nemo's Reef desktop build (three, then four more).

LOCAL (KL 2026-12-06). Nothing here is part of the game as shipped.

    import nemo_local_switches
    active = nemo_local_switches.apply(notes)   # {'NEMO_FIX_TEXT': bool, ...}
    nemo_local_switches.STATE                   # plain integer counters

Each patch is OFF unless its environment variable is exactly '1' (no spaces):

    NEMO_FIX_TEXT      bitmap_conversion.rgba4444 -> same bytes, about 20 times faster
    NEMO_FIX_TEXCACHE  pvrtc_texture.decode       -> same bytes, repeats served from memory
    NEMO_FIX_PROBE     DesktopNetwork.connected   -> a good answer is trusted for 30 s

With a switch off its game module is not even imported and no object is replaced.

Four later switches (second build, 2026-12-06), each again OFF unless exactly '1':

    NEMO_FIX_PACE      frame_pacing.wait_for_frame   -> pictures handed to the display on an even beat
                       (NOT result-identical: timing changes; see the section's own comment)
    NEMO_FIX_SKIN      Palette.transform_indexed     -> same floats, less call overhead
    NEMO_FIX_JIT       WarmJit.dispatch_inner        -> same hook table, kept instead of rebuilt
    NEMO_FIX_CLEAR     DesktopGL.checked (glClear), display_layout.content_rect / viewport_rect
                                                     -> same pixels and answers, fewer driver calls
    NEMO_PACE_REFRESHES=<whole number>  optional, only with NEMO_FIX_PACE: fixes the rhythm

These four are reported by apply() (a key in its result, a line in notes) only in a run where at
least one of the four variables is present in the environment; see apply() and REPORT_MORE_ALWAYS.

One more (2026-12-07), OFF unless exactly '1', reported only in a run where its variable is present:

    NEMO_FIX_DISNEY    NativePlatform.jni_call, slot 142 -> the Disney button's Java call
                       ReferralStoreProxy.showReferralStore(activity) returns 0 instead of stopping the game
apply() never raises: each switch is tried on its own, a failure is rolled back and
reported as one plain line in notes.

ORDER MATTERS FOR A MEASURING MODULE: call apply() first and wrap your timers around
whatever is in place afterwards. A timer installed underneath these patches would not
see calls answered by the fast path, the cache or the trust.

Why patching the module attribute is enough (source at commit 02cc458, which matches
the installed bundle): the only caller of rgba4444 imports it inside the function on
every call (graphics_platform.py:142), the only caller of decode does the same
(graphics_platform.py:325), and connected() is looked up on the instance
(native_platform.py:444). As a second line of defence apply() also rebinds any other
module-level name that still holds the old function.

Runs on Python 3.12 to 3.14; standard library only.
"""
import os
import sys
from collections import OrderedDict, deque

SWITCHES = ("NEMO_FIX_TEXT", "NEMO_FIX_TEXCACHE", "NEMO_FIX_PROBE")
MORE_SWITCHES = ("NEMO_FIX_PACE", "NEMO_FIX_SKIN", "NEMO_FIX_JIT", "NEMO_FIX_CLEAR")
ALL_SWITCHES = SWITCHES + MORE_SWITCHES
# False: the four later switches are reported only in a run where at least one of their variables is
# present (so a run without them reports exactly what it did before they existed). True: always.
REPORT_MORE_ALWAYS = False

PROBE_TRUST_SECONDS = 30.0
TEXCACHE_LIMIT_BYTES = 192 * 1024 * 1024         # decoded RGBA plus the compressed keys
TEXCACHE_ENTRY_LIMIT_BYTES = TEXCACHE_LIMIT_BYTES // 4

_COUNTERS = (
    # NEMO_FIX_TEXT
    "text_fast_calls",        # conversions done by the fast function
    "text_fast_pixels",       # pixels converted by the fast function
    "text_original_calls",    # calls handed to the original (unusual input type or length)
    "text_rebound",           # other module-level names that held the old function
    # NEMO_FIX_TEXCACHE
    "tex_hits",               # decodes answered from memory
    "tex_hit_bytes",          # decoded bytes those hits did not have to rebuild
    "tex_misses",             # decodes done by the original and then remembered
    "tex_uncached",           # calls handed straight to the original (unusual argument types)
    "tex_too_big",            # results over the per-entry limit, not remembered
    "tex_evictions",          # entries dropped to stay under the memory bound
    "tex_entries",            # gauge: entries held now
    "tex_bytes",              # gauge: bytes held now (decoded + compressed key)
    "tex_bytes_peak",         # gauge: most bytes ever held
    "tex_rebound",            # other module-level names that held the old function
    # NEMO_FIX_PROBE
    "probe_trusted_answers",  # connected() calls answered from the 30 s trust
    "probe_checks_avoided",   # real TCP checks the original would have made in that time
    "probe_passed_on",        # connected() calls handed to the original
    "probe_real_checks",      # of those, the ones that really opened a TCP connection
    "probe_real_failures",    # real checks that answered "not connected"
    "probe_ended_by_error",   # trust ended at once by a socket error
    "probe_ended_by_silence", # trust ended at once by a request that got no answer
    "probe_watch_errors",     # internal: bookkeeping failed (the game call itself was not affected)
    # NEMO_FIX_PACE (times are whole microseconds; a "refresh" is one refresh of the display)
    "pace_hooked",            # 1 once the game's hand-over of pictures is held back for the pacer
    "pace_hook_tries",        # gauge: attempts at finding the frame loop's module
    "pace_passed_on",         # waits handed to the original untouched (no picture was held back)
    "pace_frames",            # pictures handed over by the pacer on the display's beat
    "pace_unpaced_frames",    # pictures shown and paced the original way (no display timing, or an error)
    "pace_display_millihertz",  # gauge: display refresh rate as last read, in thousandths of a hertz
    "pace_refreshes_base",    # gauge: refreshes a picture that keep the game's own cap (6 at 180 Hz = 30 a second)
    "pace_refreshes_now",     # gauge: THE RHYTHM in use now, in refreshes a picture (7 at 180 Hz = 25.7 a second)
    "pace_refreshes_forced",  # NEMO_PACE_REFRESHES when it fixed the rhythm, else 0
    "pace_rhythm_changes",    # how often the rhythm changed after the first choice
    "pace_frames_base",       # pictures shown at the base rhythm
    "pace_frames_slower_1",   # pictures shown one refresh slower than base
    "pace_frames_slower_2",   # two refreshes slower
    "pace_frames_slower_3_up",  # three or more refreshes slower
    "pace_frames_faster",     # faster than base (only when NEMO_PACE_REFRESHES asks for it)
    "pace_even_gaps",         # pictures that followed the one before by exactly the rhythm
    "pace_uneven_gaps",       # pictures that did not (late, a restart of the beat, a change of rhythm)
    "pace_late_frames",       # work finished after its beat: shown at the next refresh instead
    "pace_restarts",          # the beat was picked up afresh (start, after a dialog or a long frame)
    "pace_long_frames",       # frames whose work took over 100 ms (left out of the choice of rhythm)
    "pace_work_p90_us",       # gauge: work a picture, 90th percentile of the last 90, as last looked at
    "pace_sleep_us",          # total time asleep waiting for beats
    "pace_spin_us",           # total time watching the clock just before beats (bounded per picture)
    "pace_swap_us",           # total time inside the real hand-over call
    "pace_timing_reads",      # readings of the display timing (about one a second)
    "pace_timing_failures",   # readings Windows did not answer
    "pace_flushed_swaps",     # pictures handed over at once because a second one arrived with no wait between
    "pace_errors",            # internal errors (that frame was shown and paced the original way)
    "pace_gave_up",           # 1 when the pacer stepped aside for the rest of the session
    "pace_rebound",           # other module-level names that held the old function
    # NEMO_FIX_SKIN
    "skin_fast_draws",        # draws skinned by the fast function
    "skin_fast_vertices",     # vertices it transformed (reused ones not counted)
    "skin_original_draws",    # draws handed straight to the original (reuse off, unusual argument types)
    "skin_reruns",            # draws the fast function gave up on; the original ran them from the start
    "skin_rebound",           # other module-level names that held the old function
    # NEMO_FIX_JIT
    "jit_dispatch_iterations",  # turns of the fast engine's dispatch loop
    "jit_table_builds",       # hook tables built because something had changed
    "jit_table_reuses",       # turns that used the kept table
    "jit_audits",             # times the kept table was compared with a fresh build
    "jit_audit_mismatches",   # audits that found a difference (must stay 0)
    "jit_table_touched",      # the kept table's bytes were found changed (must stay 0)
    "jit_caching_stopped",    # 1 when keeping was stopped for the rest of the session
    # NEMO_FIX_CLEAR
    "clear_fast",             # screen clears done without the scissor book-keeping
    "clear_original",         # screen clears on the window done the original way (bars beside the picture)
    "clear_checks_failed",    # the look at the window size failed; the original handled that clear
    "clear_content_hits",     # content_rect answers handed back from memory
    "clear_content_misses",   # content_rect answers worked out by the original and remembered
    "clear_viewport_hits",    # viewport_rect answers handed back from memory
    "clear_viewport_misses",  # viewport_rect answers worked out by the original and remembered
    "clear_uncached",         # rectangle calls with unusual arguments, handed straight to the original
)
STATE = dict.fromkeys(_COUNTERS, 0)

_TEXCACHE = OrderedDict()   # (format, width, height, compressed bytes) -> decoded bytes
_PATCHED = {}               # switch name -> undo list
_PROBE_TRACK = [None, 0.0]  # [cache tuple being trusted, time of the original's last would-be check]
_MARK = "__nemo_switch__"
_MODULE_TYPE = type(sys)


def _note(notes, line):
    try:
        notes.append(line)
    except Exception:
        pass


def _zero(prefix):
    for name in STATE:
        if name.startswith(prefix):
            STATE[name] = 0


def _set_attr(undo, owner, name, new):
    old = owner.__dict__[name]
    setattr(owner, name, new)
    undo.append(("attr", owner, name, old))


def _rebind_everywhere(undo, old, new):
    """Point every other module-level name that still holds `old` at `new`.

    Our own nemo_local* modules and private names (leading underscore) are left alone,
    so a helper that deliberately kept the original keeps it.
    """
    count = 0
    for module_name, module in list(sys.modules.items()):
        # Plain modules only: reading a lazy or home-made module object could run its code.
        if type(module) is not _MODULE_TYPE or module_name.startswith("nemo_local"):
            continue
        namespace = module.__dict__
        for key, value in list(namespace.items()):
            if value is old and isinstance(key, str) and not key.startswith("_"):
                namespace[key] = new
                undo.append(("item", namespace, key, old))
                count += 1
    return count


def _undo(undo):
    for kind, target, key, old in reversed(undo):
        try:
            if kind == "attr":
                setattr(target, key, old)
            else:
                target[key] = old
        except Exception:
            pass
    del undo[:]


# --------------------------------------------------------------------------------------
# NEMO_FIX_TEXT: bitmap_conversion.rgba4444
# --------------------------------------------------------------------------------------

def _make_fast_rgba4444(original, table):
    """Same bytes as the original per-pixel loop, built from the original's own table.

    Original (bitmap_conversion.py:17-26): for each pixel r,g,b,a
        out[2i]   = (table[b] << 4) | table[a]
        out[2i+1] = (table[r] << 4) | table[g]
    Here each channel is translated in one C call and the two halves of every output
    byte are joined with one big-integer OR.
    """
    high = bytes(value << 4 for value in table)
    low = bytes(table)
    state = STATE
    from_bytes = int.from_bytes

    def rgba4444(source):
        kind = type(source)
        if (kind is not bytes and kind is not bytearray) or len(source) % 4:
            # Anything the game does not send (it sends bytes, graphics_platform.py:151),
            # and the incomplete-pixel error, stay with the original code.
            state["text_original_calls"] += 1
            return original(source)
        count = len(source) // 4
        state["text_fast_calls"] += 1
        state["text_fast_pixels"] += count
        if not count:
            return b""
        first = (from_bytes(source[2::4].translate(high), "little")
                 | from_bytes(source[3::4].translate(low), "little")).to_bytes(count, "little")
        second = (from_bytes(source[0::4].translate(high), "little")
                  | from_bytes(source[1::4].translate(low), "little")).to_bytes(count, "little")
        output = bytearray(count * 2)
        output[0::2] = first
        output[1::2] = second
        return bytes(output)

    setattr(rgba4444, _MARK, "NEMO_FIX_TEXT")
    rgba4444.__wrapped__ = original
    return rgba4444


def _text_samples():
    # Every value 0..255 appears in every channel position, against varied neighbours.
    sweep = bytearray()
    for value in range(256):
        sweep += bytes((value, (value * 7 + 3) & 255, (value * 13 + 5) & 255, 255 - value))
    return (bytes(sweep), b"", b"\x00\x00\x00\x00", b"\xff\xff\xff\xff", bytes(sweep[:12]))


def _install_text(undo):
    import bitmap_conversion as module
    original = module.__dict__["rgba4444"]
    if getattr(original, _MARK, None):
        raise RuntimeError("bitmap_conversion.rgba4444 is already patched")
    table = module.__dict__["QUANTIZE"]
    if len(table) != 256 or any(type(value) is not int or not 0 <= value <= 15 for value in table):
        raise RuntimeError("the conversion table is not 256 values of 0..15")
    fast = _make_fast_rgba4444(original, tuple(table))
    pixels = 0
    for sample in _text_samples():
        expected = original(sample)
        got = fast(sample)
        if type(expected) is not bytes or type(got) is not bytes or expected != got:
            raise RuntimeError("self-check: fast result differs from the original")
        pixels += len(sample) // 4
    _zero("text_")
    _set_attr(undo, module, "rgba4444", fast)
    STATE["text_rebound"] = _rebind_everywhere(undo, original, fast)
    return ("faster text conversion installed; self-check equal to the original on %d pixels; "
            "%d other holder(s) of the old function rebound" % (pixels, STATE["text_rebound"]))


# --------------------------------------------------------------------------------------
# NEMO_FIX_TEXCACHE: pvrtc_texture.decode
# --------------------------------------------------------------------------------------

def _make_cached_decode(original):
    """Remember what the original decode returned for exactly the same arguments.

    The key is the complete input: (format, width, height, the compressed bytes
    themselves). No digest is used, so two different textures can never share an entry.
    The original runs, unchanged, on every miss; its errors pass through and are never
    remembered. The decoded value is immutable bytes, so handing the same object out
    again is safe (the caller copies it, graphics_platform.py:346).
    """
    cache = _TEXCACHE
    state = STATE

    def decode(data, width, height, pixel_format):
        if (type(data) is not bytes or type(width) is not int or type(height) is not int
                or type(pixel_format) is not int):
            state["tex_uncached"] += 1
            return original(data, width, height, pixel_format)
        key = (pixel_format, width, height, data)
        cached = cache.get(key)
        if cached is not None:
            cache.move_to_end(key)
            state["tex_hits"] += 1
            state["tex_hit_bytes"] += len(cached)
            return cached
        result = original(data, width, height, pixel_format)
        state["tex_misses"] += 1
        if type(result) is not bytes:
            state["tex_uncached"] += 1
            return result
        cost = len(result) + len(data)
        if cost > TEXCACHE_ENTRY_LIMIT_BYTES:
            state["tex_too_big"] += 1
            return result
        cache[key] = result
        total = state["tex_bytes"] + cost
        while total > TEXCACHE_LIMIT_BYTES and cache:
            dropped_key, dropped = cache.popitem(last=False)
            total -= len(dropped) + len(dropped_key[3])
            state["tex_evictions"] += 1
        state["tex_bytes"] = total
        state["tex_entries"] = len(cache)
        if total > state["tex_bytes_peak"]:
            state["tex_bytes_peak"] = total
        return result

    setattr(decode, _MARK, "NEMO_FIX_TEXCACHE")
    decode.__wrapped__ = original
    return decode


def _install_texcache(undo):
    import pvrtc_texture as module
    original = module.__dict__["decode"]
    if getattr(original, _MARK, None):
        raise RuntimeError("pvrtc_texture.decode is already patched")
    if not callable(original):
        raise RuntimeError("pvrtc_texture.decode is not callable")
    cached = _make_cached_decode(original)
    _TEXCACHE.clear()
    _zero("tex_")
    # Live self-check on the smallest valid texture (8x8, 4 bits a pixel, 32 bytes).
    check = "self-check not run"
    try:
        sample = bytes(32)
        expected = original(sample, 8, 8, 0x8c02)
    except Exception as error:
        check = "self-check skipped (the original raised %s)" % type(error).__name__
    else:
        first = cached(bytes(32), 8, 8, 0x8c02)
        second = cached(bytes(32), 8, 8, 0x8c02)
        if (type(expected) is not bytes or first != expected or second != expected
                or STATE["tex_hits"] != 1 or STATE["tex_misses"] != 1):
            _TEXCACHE.clear()
            _zero("tex_")
            raise RuntimeError("self-check: cached result differs from the original")
        check = "self-check equal to the original"
    _TEXCACHE.clear()
    _zero("tex_")
    _set_attr(undo, module, "decode", cached)
    STATE["tex_rebound"] = _rebind_everywhere(undo, original, cached)
    return ("texture cache installed (limit %d MB); %s; %d other holder(s) of the old function rebound"
            % (TEXCACHE_LIMIT_BYTES // (1024 * 1024), check, STATE["tex_rebound"]))


# --------------------------------------------------------------------------------------
# NEMO_FIX_PROBE: desktop_network.DesktopNetwork.connected
# --------------------------------------------------------------------------------------

def _end_trust(network, counter):
    if network.connected_cache is not None:
        network.connected_cache = None
        STATE[counter] += 1


def _make_probe_patches(module, original_connected, original_invalidate, original_call):
    state = STATE
    track = _PROBE_TRACK
    codes = module.errno
    # "Not ready yet" answers of a non-blocking socket are not failures (the original's own
    # rule, desktop_network.py:29-30). Every other error number ends the trust.
    waiting = frozenset(getattr(codes, name) for name in
                        ("EAGAIN", "EINPROGRESS", "EALREADY", "ENOTCONN", "EINTR", "EISCONN")
                        if hasattr(codes, name))
    watched = frozenset(("connect", "send", "recv", "close"))

    def connected(self):
        cache = self.connected_cache
        if cache:
            try:
                checked_at, result = cache
                trusted = result is True
            except Exception:
                trusted = False
            if trusted:
                now = self.clock()
                if 0 <= now - checked_at < PROBE_TRUST_SECONDS:
                    state["probe_trusted_answers"] += 1
                    # Counter only: how many checks would the original have made by now?
                    if track[0] is not cache:
                        track[0] = cache
                        track[1] = checked_at
                    if now - track[1] >= module.CONNECTED_CACHE_SECONDS:
                        track[1] = now
                        state["probe_checks_avoided"] += 1
                    return result
        state["probe_passed_on"] += 1
        result = original_connected(self)
        after = self.connected_cache
        if after is not None and after is not cache:
            state["probe_real_checks"] += 1
            if not result:
                state["probe_real_failures"] += 1
        return result

    def invalidate_connected(self, mapped=None):
        before = self.connected_cache
        original_invalidate(self, mapped)
        if mapped and mapped not in waiting:
            self.connected_cache = None
        if before is not None and self.connected_cache is None:
            state["probe_ended_by_error"] += 1

    def watch(self, name, args, result):
        descriptor = args[0]
        unanswered = self.__dict__.get("_nemo_unanswered")
        if unanswered is None:
            unanswered = self._nemo_unanswered = set()
        if name == "recv":
            if result > 0:
                unanswered.discard(descriptor)
            elif result == 0 and args[2] > 0 and descriptor in unanswered:
                # The server closed the connection without sending one byte back.
                unanswered.discard(descriptor)
                _end_trust(self, "probe_ended_by_silence")
        elif name == "close":
            if result == 0 and descriptor in unanswered:
                # The game gave up on a connection that never answered.
                unanswered.discard(descriptor)
                _end_trust(self, "probe_ended_by_silence")
        elif descriptor in self.sockets and (name == "connect" or result > 0):
            unanswered.add(descriptor)    # a connect was started or a request was sent

    def call(self, runtime, name, args):
        result = original_call(self, runtime, name, args)
        if name in watched:
            try:
                watch(self, name, args, result)
            except Exception:
                state["probe_watch_errors"] += 1
        return result

    for function in (connected, invalidate_connected, call):
        setattr(function, _MARK, "NEMO_FIX_PROBE")
    connected.__wrapped__ = original_connected
    invalidate_connected.__wrapped__ = original_invalidate
    call.__wrapped__ = original_call
    return connected, invalidate_connected, call


def _install_probe(undo):
    import desktop_network as module
    owner = module.DesktopNetwork
    names = ("connected", "invalidate_connected", "call")
    originals = []
    for name in names:
        function = owner.__dict__.get(name)
        if function is None or not callable(function):
            raise RuntimeError("DesktopNetwork.%s is missing; trust is not safe without it" % name)
        if getattr(function, _MARK, None):
            raise RuntimeError("DesktopNetwork.%s is already patched" % name)
        originals.append(function)
    window = module.CONNECTED_CACHE_SECONDS
    if not isinstance(window, (int, float)) or not 0 < window <= PROBE_TRUST_SECONDS:
        raise RuntimeError("unexpected CONNECTED_CACHE_SECONDS %r" % (window,))
    if not hasattr(module, "errno"):
        raise RuntimeError("desktop_network has no errno table")
    _zero("probe_")
    _PROBE_TRACK[0] = None
    for name, new in zip(names, _make_probe_patches(module, *originals)):
        _set_attr(undo, owner, name, new)
    return ("a good server check is trusted for %g s instead of %g s; any socket error or "
            "unanswered request ends the trust at once" % (PROBE_TRUST_SECONDS, window))


# --------------------------------------------------------------------------------------
# The four later switches (added 2026-12-06, second build). Same rules as the three above.
# --------------------------------------------------------------------------------------

class _NotNeeded(Exception):
    """Raised by an installer when its patch has nothing to act on in this run (reported as 'off')."""


def _fingerprint(function, locals_wanted, names_wanted, label):
    """Refuse to touch a function whose local-variable and name sets are not the ones of the source this
    patch was written against (commit 02cc458). The sets do not depend on the Python version's bytecode."""
    code = getattr(function, "__code__", None)
    if code is None:
        raise RuntimeError("%s is not a plain Python function" % label)
    for kind, found, wanted in (("local names", frozenset(code.co_varnames), locals_wanted),
                                ("names used", frozenset(code.co_names), names_wanted)):
        if found != wanted:
            raise RuntimeError("%s is not the function this patch was written for (%s differ: missing %s, extra %s)"
                               % (label, kind, sorted(wanted - found) or "none", sorted(found - wanted) or "none"))


# --------------------------------------------------------------------------------------
# NEMO_FIX_PACE: frame_pacing.wait_for_frame
# --------------------------------------------------------------------------------------
#
# The game as shipped (run_client.py:158-164): hand the finished picture to the display at once
# (glfw.swap_buffers), then sleep until 1/30 s after THIS frame's start. A picture therefore goes up
# whenever its work happened to finish, and on a 180 Hz display it stays up for 5, 6 or 7 refreshes.
#
# With the switch on: run_client's swap is held back and issued here, on a fixed beat of whole display
# refreshes read from the Windows compositor, half a refresh away from the refresh moments, so every
# picture stays up for the same number of refreshes.
#   - base rhythm N = the fewest refreshes that keep the game's own cap (6 at 180 Hz = 30 a second);
#   - when the work for a picture does not fit N refreshes (90th percentile of the last 90 pictures,
#     measured from one beat to "picture ready"), the rhythm moves to the next that fits: N+1 (25.7 a
#     second at 180 Hz), N+2, ... never slower than PACE_SLOWEST_PERIOD; it moves back when the work
#     fits again with PACE_DOWN_MARGIN to spare; at most one move every PACE_DWELL seconds;
#   - a picture that still misses its beat is shown at the next refresh (uneven, counted as late);
#   - NEMO_PACE_REFRESHES=<whole number> fixes the rhythm instead (6 = always aim for 30 at 180 Hz).
# If Windows gives no display timing, or anything in here fails, that frame is shown and paced the
# original way; after PACE_MAX_ERRORS failures the pacer steps aside for the rest of the session.
# One sleep is at most PACE_MAX_WAIT; clock-watching is at most PACE_SPIN_CAP per picture.
#
# ORDER: this replaces wait_for_frame BEFORE the measuring core wraps it, so the chain is
# deep probe -> measuring core -> pacer. The core's "before the wait" time is then the work alone and
# its frame total includes the paced wait and the hand-over to the display.

PACE_MIN_LEAD = 0.0002          # a beat closer than this cannot be met any more
PACE_SPIN_SECONDS = 0.0007      # sleep until this close to the beat, then watch the clock
PACE_SPIN_CAP = 0.002           # never watch the clock longer than this for one picture
PACE_SPIN_READS = 200000        # nor read it more often than this (a clock that stands still cannot hang us)
PACE_MAX_WAIT = 0.25            # never sleep longer than this for one picture
PACE_SLOWEST_PERIOD = 0.050     # never choose an even rhythm slower than 20 pictures a second
PACE_RESYNC_SECONDS = 1.0       # read the display timing again this often
PACE_WINDOW = 90                # pictures whose work is remembered for the choice of rhythm
PACE_MIN_SAMPLES = 30
PACE_DECIDE_EVERY = 10          # pictures between two looks at the choice
PACE_UP_MARGIN = 0.0010         # work must fit the rhythm with this much to spare, or the rhythm slows
PACE_DOWN_MARGIN = 0.0025       # and with this much to spare in the faster rhythm before it speeds up
PACE_DWELL = 3.0                # seconds between two changes of rhythm
PACE_GAP = 0.100                # work longer than this is a pause or a hitch, not a sample
PACE_JOIN = 0.040               # a frame that starts this long after the last beat follows it directly
PACE_HOOK_TRIES = 300
PACE_MAX_ERRORS = 3
PACE_TIMING_FAILURES = 5        # failed readings in a row before the old display timing is dropped
_DWM_TIMING_BYTES = 292         # sizeof(DWM_TIMING_INFO), declared with 1-byte packing in dwmapi.h

_PACE_SOURCES = {"clock": None, "sleep": None, "timing": None}   # the offline tests put fakes here
_NOTHING = object()


def _make_compositor_timing():
    """A function(clock) -> (seconds per refresh, one refresh moment on clock's scale) or None.

    Reads DwmGetCompositionTimingInfo into a plain byte buffer (no ctypes Structure, so no dependence on
    how a Python version lays structures out): qpcRefreshPeriod is the 8 bytes at offset 12, qpcVBlank
    the 8 bytes at offset 28. Uses its own library handles, so nothing shared with the game is altered.
    """
    import ctypes
    import struct
    dwm = ctypes.WinDLL("dwmapi")
    kernel = ctypes.WinDLL("kernel32")
    read = dwm.DwmGetCompositionTimingInfo
    read.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    read.restype = ctypes.c_long
    counter = kernel.QueryPerformanceCounter
    counter.argtypes = [ctypes.c_void_p]
    counter.restype = ctypes.c_int
    frequency = kernel.QueryPerformanceFrequency
    frequency.argtypes = [ctypes.c_void_p]
    frequency.restype = ctypes.c_int
    buffer = ctypes.create_string_buffer(_DWM_TIMING_BYTES)
    ticks = ctypes.c_int64(0)
    rate = ctypes.c_int64(0)
    frequency(ctypes.byref(rate))
    per_second = rate.value
    if per_second <= 0:
        raise RuntimeError("Windows gave no performance-counter frequency")
    pack_into, unpack_from, byref = struct.pack_into, struct.unpack_from, ctypes.byref

    def timing(clock):
        pack_into("<I", buffer, 0, _DWM_TIMING_BYTES)
        if read(None, buffer) != 0:
            return None
        before = clock()
        counter(byref(ticks))
        after = clock()
        fields = unpack_from("<IIIQIIQ", buffer, 0)
        period_ticks, vblank_ticks = fields[3], fields[6]
        if not period_ticks:
            return None
        period = period_ticks / per_second
        if not 0.002 <= period <= 0.05:           # 20 to 500 Hz, anything else is not believed
            return None
        offset = ticks.value / per_second - (before + after) / 2.0    # counter scale -> clock scale
        return period, vblank_ticks / per_second - offset

    return timing


class _GlfwProxy(object):
    """Stands where run_client keeps the glfw module. Every name is passed straight on to the real
    module and looked up afresh each time; only swap_buffers is held back for the pacer."""

    def __init__(self, real, pacer):
        object.__setattr__(self, "_nemo_real", real)
        object.__setattr__(self, "_nemo_pacer", pacer)

    def __getattr__(self, name):
        return getattr(object.__getattribute__(self, "_nemo_real"), name)

    def __setattr__(self, name, value):
        setattr(object.__getattribute__(self, "_nemo_real"), name, value)

    def __delattr__(self, name):
        delattr(object.__getattribute__(self, "_nemo_real"), name)

    def __dir__(self):
        return dir(object.__getattribute__(self, "_nemo_real"))

    def swap_buffers(self, window):
        return object.__getattribute__(self, "_nemo_pacer").defer(window)


class _Pacer(object):
    def __init__(self):
        self.reset()

    def reset(self):
        self.original = None
        self.clock = None
        self.sleep = None
        self.timing = None
        self.ceil = None
        self.undo = None
        self.real = None            # the real glfw module
        self.proxy = None
        self.passive = False        # True: stepped aside, everything goes the original way
        self.hook_tries = 0
        self.errors = 0
        self.pending = _NOTHING     # the window whose finished picture is waiting for its beat
        self.refresh = None         # seconds per display refresh
        self.vblank = None          # one refresh moment
        self.synced_at = None
        self.failures = 0
        self.deadline = None        # the beat of the last picture shown
        self.last_called = None     # when the last picture was really handed over
        self.refreshes = None       # the rhythm in use
        self.base = None
        self.forced = None
        self.costs = deque(maxlen=PACE_WINDOW)
        self.since_decision = 0
        self.changed_at = None

    # -- the hand-over is held back
    def hook(self):
        """Put the proxy where the frame loop's module keeps glfw. True when it is in place."""
        state = STATE
        self.hook_tries += 1
        state["pace_hook_tries"] = self.hook_tries
        for name in ("run_client", "__main__"):
            module = sys.modules.get(name)
            if module is None or type(module) is not _MODULE_TYPE:
                continue
            namespace = module.__dict__
            real = namespace.get("glfw")
            if real is None or type(real) is _GlfwProxy or not callable(namespace.get("launch")):
                continue
            if not callable(getattr(real, "swap_buffers", None)):
                continue
            proxy = _GlfwProxy(real, self)
            namespace["glfw"] = proxy
            if self.undo is not None:
                self.undo.append(("item", namespace, "glfw", real))
            self.real, self.proxy = real, proxy
            state["pace_hooked"] = 1
            return True
        if self.hook_tries >= PACE_HOOK_TRIES:
            self.step_aside()
        return False

    def step_aside(self):
        self.passive = True
        STATE["pace_gave_up"] = 1

    def trouble(self):
        self.errors += 1
        STATE["pace_errors"] += 1
        self.deadline = None
        self.last_called = None
        if self.errors >= PACE_MAX_ERRORS:
            self.step_aside()

    def defer(self, window):
        if self.passive or self.real is None:
            return self.real.swap_buffers(window)
        if self.pending is not _NOTHING:
            # Two pictures finished with no wait between them: the older one goes up now.
            older, self.pending = self.pending, _NOTHING
            STATE["pace_flushed_swaps"] += 1
            self.real.swap_buffers(older)
        self.pending = window
        return None

    # -- the display's beat
    def sync(self, now):
        state = STATE
        self.synced_at = now
        state["pace_timing_reads"] += 1
        try:
            timing = self.timing(self.clock)
        except Exception:
            timing = None
        if timing is None:
            state["pace_timing_failures"] += 1
            self.failures += 1
            if self.failures >= PACE_TIMING_FAILURES:
                self.refresh = None
            return
        self.failures = 0
        self.refresh, self.vblank = timing
        state["pace_display_millihertz"] = int(round(1000.0 / self.refresh))

    def fit(self, work, margin, base, top):
        count = base
        while count < top and work > count * self.refresh - margin:
            count += 1
        return count

    def choose(self, now, base, top):
        state = STATE
        current = self.refreshes
        if self.forced is not None:
            wanted = self.forced
        elif current is None:
            wanted = base
        else:
            wanted = min(max(current, base), top)       # the display's rate may have changed
            costs = self.costs
            if len(costs) >= PACE_MIN_SAMPLES and self.since_decision >= PACE_DECIDE_EVERY:
                self.since_decision = 0
                work = sorted(costs)[int(0.9 * len(costs))]
                state["pace_work_p90_us"] = int(work * 1000000.0)
                changed = self.changed_at
                if changed is None or now < changed or now - changed >= PACE_DWELL:
                    slower = self.fit(work, PACE_UP_MARGIN, base, top)
                    faster = self.fit(work, PACE_DOWN_MARGIN, base, top)
                    if slower > wanted:
                        wanted = slower
                    elif faster < wanted:
                        wanted = faster
        if wanted != current:
            self.refreshes = wanted
            state["pace_refreshes_now"] = wanted
            if current is not None:
                state["pace_rhythm_changes"] += 1
                self.changed_at = now
        if base != self.base:
            self.base = base
            state["pace_refreshes_base"] = base

    def plan(self, started, fps):
        """The moment at which the waiting picture should be handed over, or None for 'the original way'."""
        if (type(started) not in (int, float) or type(fps) not in (int, float)
                or not 1 <= fps <= 1000):
            return None
        state = STATE
        now = self.clock()
        synced = self.synced_at
        if synced is None or now < synced or now - synced >= PACE_RESYNC_SECONDS:
            self.sync(now)
        refresh = self.refresh
        if refresh is None:
            return None
        ceil = self.ceil
        base = max(1, ceil(1.0 / (fps * refresh) - 0.05))
        top = max(base, int(PACE_SLOWEST_PERIOD / refresh + 0.05))
        previous = self.deadline
        follows = previous is not None and -0.001 <= started - previous <= PACE_JOIN
        work = now - previous if follows else now - started
        if 0 <= work <= PACE_GAP:
            self.costs.append(work)
            self.since_decision += 1
        else:
            state["pace_long_frames"] += 1
        self.choose(now, base, top)
        origin = self.vblank + 0.5 * refresh
        earliest = now + PACE_MIN_LEAD
        target = None
        if follows:
            target = origin + round((previous + self.refreshes * refresh - origin) / refresh) * refresh
            if target < earliest:
                state["pace_late_frames"] += 1
                target = None
        else:
            state["pace_restarts"] += 1
        if target is None:
            target = origin + ceil((earliest - origin) / refresh) * refresh
        if not 0 <= target - now <= PACE_MAX_WAIT:
            return None
        return target

    def hold(self, target):
        """Wait for the beat: one bounded sleep, then at most PACE_SPIN_CAP of clock-watching."""
        state = STATE
        clock = self.clock
        now = clock()
        remaining = target - now
        if remaining > PACE_SPIN_SECONDS:
            self.sleep(min(remaining - PACE_SPIN_SECONDS, PACE_MAX_WAIT))
            after = clock()
            state["pace_sleep_us"] += int((after - now) * 1000000.0)
            now = after
        began = now
        end = min(target, now + PACE_SPIN_CAP)
        reads = PACE_SPIN_READS
        while now < end:
            reads -= 1
            if reads < 0:
                raise RuntimeError("the clock is not moving")       # counted as an error by the caller
            now = clock()
        state["pace_spin_us"] += int((now - began) * 1000000.0)
        return now

    def shown(self, target, called, returned):
        state = STATE
        state["pace_frames"] += 1
        state["pace_swap_us"] += int((returned - called) * 1000000.0)
        rhythm = self.refreshes
        step = rhythm - self.base
        state["pace_frames_base" if step == 0 else "pace_frames_slower_1" if step == 1
              else "pace_frames_slower_2" if step == 2 else "pace_frames_slower_3_up" if step > 2
              else "pace_frames_faster"] += 1
        if self.last_called is not None:
            held = int(round((called - self.last_called) / self.refresh))
            state["pace_even_gaps" if held == rhythm else "pace_uneven_gaps"] += 1
        self.last_called = called
        self.deadline = target


_PACER = _Pacer()


def _make_paced_wait(pacer, original):
    state = STATE

    def wait_for_frame(started, fps=30):
        window = pacer.pending
        if window is _NOTHING:
            # No picture was held back (the first frame, or the pacer has stepped aside): the original.
            if pacer.proxy is None and not pacer.passive:
                try:
                    pacer.hook()
                except Exception:
                    pacer.trouble()
            state["pace_passed_on"] += 1
            return original(started, fps)
        pacer.pending = _NOTHING
        target = None
        try:
            target = pacer.plan(started, fps)
            if target is not None:
                pacer.hold(target)
        except Exception:
            target = None
            pacer.trouble()
        if target is None:
            # No beat to be had: hand the picture over now and wait as the game always did.
            state["pace_unpaced_frames"] += 1
            pacer.deadline = None
            pacer.last_called = None
            pacer.real.swap_buffers(window)
            return original(started, fps)
        called = pacer.clock()
        pacer.real.swap_buffers(window)
        try:
            pacer.shown(target, called, pacer.clock())
        except Exception:
            pacer.trouble()
        return None

    setattr(wait_for_frame, _MARK, "NEMO_FIX_PACE")
    wait_for_frame.__wrapped__ = original
    return wait_for_frame


def _install_pace(undo):
    import math
    import time
    import frame_pacing as module
    original = module.__dict__["wait_for_frame"]
    if getattr(original, _MARK, None):
        raise RuntimeError("frame_pacing.wait_for_frame is already patched")
    if getattr(original, "_nemo_measure", None) or getattr(original, "_nemo_probe", None):
        raise RuntimeError("the measuring hooks are already on wait_for_frame; the pacer has to go in first")
    if not callable(original):
        raise RuntimeError("frame_pacing.wait_for_frame is not callable")
    pacer = _PACER
    pacer.reset()
    _zero("pace_")
    pacer.original = original
    pacer.undo = undo
    pacer.ceil = math.ceil
    pacer.clock = _PACE_SOURCES["clock"] or time.perf_counter
    pacer.sleep = _PACE_SOURCES["sleep"] or time.sleep
    pacer.timing = _PACE_SOURCES["timing"] or _make_compositor_timing()
    wanted = os.environ.get("NEMO_PACE_REFRESHES")
    extra = ""
    if wanted is not None:
        if wanted.isdigit() and wanted.isascii() and 1 <= int(wanted) <= 60:
            pacer.forced = int(wanted)
            STATE["pace_refreshes_forced"] = pacer.forced
            extra = "; rhythm fixed at %d refreshes a picture by NEMO_PACE_REFRESHES" % pacer.forced
        else:
            extra = "; NEMO_PACE_REFRESHES=%r ignored (not a whole number from 1 to 60)" % (wanted,)
    pacer.sync(pacer.clock())
    if pacer.refresh is None:
        pacer.reset()
        _zero("pace_")
        raise RuntimeError("Windows gave no display timing, so there is no beat to keep")
    refresh = pacer.refresh
    base = max(1, math.ceil(1.0 / (30 * refresh) - 0.05))
    top = max(base, int(PACE_SLOWEST_PERIOD / refresh + 0.05))
    paced = _make_paced_wait(pacer, original)
    _set_attr(undo, module, "wait_for_frame", paced)
    STATE["pace_rebound"] = _rebind_everywhere(undo, original, paced)
    return ("even pacing installed; display %.3f Hz; a picture every %d refreshes (%.1f a second) while the work "
            "fits, otherwise the next even rhythm that fits, down to every %d refreshes (%.1f a second)%s"
            % (1.0 / refresh, base, 1.0 / (base * refresh), top, 1.0 / (top * refresh), extra))


# --------------------------------------------------------------------------------------
# NEMO_FIX_SKIN: palette_skinning.Palette.transform_indexed
# --------------------------------------------------------------------------------------

_SKIN_LOCALS = frozenset(('cache', 'indices', 'normals', 'offset', 'result', 'reuse', 'self', 'value',
                          'vertex_id', 'vertex_ids', 'vertices', 'weights'))
_SKIN_NAMES = frozenset(('append', 'enumerate', 'last_transform_count', 'transform'))


class _Unusual(Exception):
    """Input the fast path does not take; the whole draw goes to the original instead."""


def _make_fast_transform_indexed(module, owner, original):
    """Same floats, same list-and-tuple shapes, same sharing of reused vertices, same errors.

    The arithmetic is the original's, expression for expression (palette_skinning.py:10-33 and 53-71):
    the same products go through the same sum() calls in the same order and are added to the same 0.0
    starts. What is saved is the call overhead: no transform()/position()/normal() call per vertex and
    weight, the vertex is unpacked once per vertex, and each matrix's normal terms are worked out once
    per draw. Anything unusual - reuse off, argument types the game does not send, a replaced helper,
    or ANY error inside the fast path - is handed to the untouched original, which then returns or
    raises exactly what it always did (it has no side effect besides last_transform_count, which it
    resets itself).
    """
    state = STATE
    namespace = module.__dict__
    members = owner.__dict__
    helper_transform = members["transform"]
    helper_position = namespace["position"]
    helper_normal = namespace["normal"]
    rows_ok = (list, tuple)
    ids_ok = (list, tuple, range)

    def transform_indexed(self, vertex_ids, vertices, indices, weights, normals=None, reuse=True):
        if (not reuse or type(self) is not owner
                or type(vertex_ids) not in ids_ok or type(vertices) not in rows_ok
                or type(indices) not in rows_ok or type(weights) not in rows_ok
                or (normals is not None and type(normals) not in rows_ok)
                or members.get("transform") is not helper_transform
                or namespace.get("position") is not helper_position
                or namespace.get("normal") is not helper_normal
                or "transform" in self.__dict__):
            state["skin_original_draws"] += 1
            return original(self, vertex_ids, vertices, indices, weights, normals, reuse)
        try:
            matrices = self.matrices
            capacity = self.capacity
            units = self.vertex_units
            cache = {}
            lookup = cache.get
            terms_of = {}
            result = []
            append = result.append
            transformed = 0
            for offset, vertex_id in enumerate(vertex_ids):
                value = lookup(vertex_id)
                if value is None:
                    vertex = vertices[offset]
                    matrix_ids = indices[offset]
                    vertex_weights = weights[offset]
                    vertex_normal = normals[offset] if normals is not None else None
                    if not 1 <= len(matrix_ids) <= units or len(matrix_ids) != len(vertex_weights):
                        raise ValueError("invalid matrix-palette vertex units")
                    if type(vertex) is not tuple:
                        raise _Unusual
                    length = len(vertex)
                    if length == 3:
                        x, y, z = vertex
                        w = 1.0
                    elif length > 3:
                        x, y, z, w = vertex[0], vertex[1], vertex[2], vertex[3]
                    else:
                        x, y, z = vertex + (0.0,) * (3 - length)
                        w = 1.0
                    t0 = t1 = t2 = t3 = 0.0
                    n0 = n1 = n2 = 0.0
                    for index, weight in zip(matrix_ids, vertex_weights):
                        if not 0 <= index < capacity:
                            raise ValueError("vertex references invalid palette matrix")
                        m = matrices[index]
                        t0 += weight * sum((m[0]*x, m[4]*y, m[8]*z, m[12]*w))
                        t1 += weight * sum((m[1]*x, m[5]*y, m[9]*z, m[13]*w))
                        t2 += weight * sum((m[2]*x, m[6]*y, m[10]*z, m[14]*w))
                        t3 += weight * sum((m[3]*x, m[7]*y, m[11]*z, m[15]*w))
                        if vertex_normal is not None:
                            terms = terms_of.get(index)
                            if terms is None or terms[0] is not m:
                                a, b, c = m[0], m[4], m[8]
                                d, e, f = m[1], m[5], m[9]
                                g, h, i = m[2], m[6], m[10]
                                cofactors = ((e*i-f*h, f*g-d*i, d*h-e*g),
                                             (c*h-b*i, a*i-c*g, b*g-a*h),
                                             (b*f-c*e, c*d-a*f, a*e-b*d))
                                determinant = a * cofactors[0][0] + b * cofactors[0][1] + c * cofactors[0][2]
                                terms = terms_of[index] = (m, cofactors, determinant)
                            determinant = terms[2]
                            if abs(determinant) < 1e-20:
                                raise ValueError("singular matrix in palette normal transformation")
                            first, second, third = terms[1]
                            v0, v1, v2 = vertex_normal[0], vertex_normal[1], vertex_normal[2]
                            n0 += weight * (sum((first[0] * v0, first[1] * v1, first[2] * v2)) / determinant)
                            n1 += weight * (sum((second[0] * v0, second[1] * v1, second[2] * v2)) / determinant)
                            n2 += weight * (sum((third[0] * v0, third[1] * v1, third[2] * v2)) / determinant)
                    value = cache[vertex_id] = ([t0, t1, t2, t3],
                                                [n0, n1, n2] if vertex_normal is not None else None)
                    transformed += 1
                append(value)
        except Exception:
            # Whatever went wrong, the original decides what the game sees.
            state["skin_reruns"] += 1
            return original(self, vertex_ids, vertices, indices, weights, normals, reuse)
        self.last_transform_count = transformed
        state["skin_fast_draws"] += 1
        state["skin_fast_vertices"] += transformed
        return result

    setattr(transform_indexed, _MARK, "NEMO_FIX_SKIN")
    transform_indexed.__wrapped__ = original
    return transform_indexed


def _skin_picture(result):
    """Everything about a result that the game could tell apart: every float (repr keeps -0.0 and nan),
    every container type, and which entries are one and the same object."""
    seen = {}
    shape = []
    for value in result:
        shape.append(seen.setdefault(id(value), len(seen)))
    return (type(result).__name__, repr(result), tuple(shape),
            tuple((type(value).__name__, type(value[0]).__name__, type(value[1]).__name__) for value in result))


def _skin_samples():
    """Small draws in the shapes the game sends: 3-float positions, 1 to 3 weights, with and without normals."""
    seed = [20261206]

    def number(low, high):
        seed[0] = (seed[0] * 1103515245 + 12345) & 0x7fffffff
        return low + (high - low) * (seed[0] / 2147483647.0)

    matrices = [tuple(number(-2.0, 2.0) for _ in range(16)) for _ in range(9)]
    draws = []
    for units, with_normals, width in ((2, False, 3), (1, False, 3), (2, True, 3), (3, True, 3), (2, False, 4),
                                       (2, False, 2)):
        count = 24
        positions = [tuple(number(-30.0, 30.0) for _ in range(width)) for _ in range(count)]
        ids = [tuple(int(number(0.0, 8.999)) for _ in range(units)) for _ in range(count)]
        weights = [tuple(number(0.0, 1.0) for _ in range(units)) for _ in range(count)]
        normals = [tuple(number(-1.0, 1.0) for _ in range(3)) for _ in range(count)] if with_normals else None
        order = [int(number(0.0, count - 0.001)) for _ in range(60)]
        draws.append((order, [positions[i] for i in order], [ids[i] for i in order],
                      [weights[i] for i in order], [normals[i] for i in order] if with_normals else None))
    return matrices, draws


def _install_skin(undo):
    import palette_skinning as module
    owner = module.__dict__["Palette"]
    original = owner.__dict__["transform_indexed"]
    if getattr(original, _MARK, None):
        raise RuntimeError("Palette.transform_indexed is already patched")
    _fingerprint(original, _SKIN_LOCALS, _SKIN_NAMES, "Palette.transform_indexed")
    for name in ("position", "normal"):
        if not callable(module.__dict__.get(name)):
            raise RuntimeError("palette_skinning.%s is missing" % name)
    if not callable(owner.__dict__.get("transform")):
        raise RuntimeError("Palette.transform is missing")
    fast = _make_fast_transform_indexed(module, owner, original)
    # Live self-check, on this Python and against the game's own function: every float, shape and count.
    matrices, draws = _skin_samples()
    _zero("skin_")
    vertices = 0
    for draw in draws:
        first, second = owner(), owner()
        for index, matrix in enumerate(matrices):
            first.matrices[index] = matrix
            second.matrices[index] = matrix
        expected = original(first, *draw)
        got = fast(second, *draw)
        if (_skin_picture(expected) != _skin_picture(got)
                or first.last_transform_count != second.last_transform_count):
            _zero("skin_")
            raise RuntimeError("self-check: fast result differs from the original")
        vertices += len(draw[0])
    if STATE["skin_fast_draws"] != len(draws):
        _zero("skin_")
        raise RuntimeError("self-check: the fast path did not take the sample draws")
    _zero("skin_")
    _set_attr(undo, owner, "transform_indexed", fast)
    STATE["skin_rebound"] = _rebind_everywhere(undo, original, fast)
    return ("faster fish skinning installed; self-check equal to the original on %d vertices in %d draws; "
            "%d other holder(s) of the old function rebound" % (vertices, len(draws), STATE["skin_rebound"]))


# --------------------------------------------------------------------------------------
# NEMO_FIX_JIT: experimental_jit.WarmJit.dispatch_inner
# --------------------------------------------------------------------------------------

_JIT_LOCALS = frozenset((
    'address', 'begin', 'callback', 'count', 'data', 'deadline', 'end', 'hooks', 'kind', 'name', 'pc', 'reason',
    'remaining', 'rows', 'self', 'start', 'stop', 'thumb', 'thunk', 'timeout', 'token', 'until', 'userdata'))
_JIT_NAMES = frozenset((
    'A', 'C', 'Hook', 'RuntimeError', 'STOP_HALT', 'STOP_UNSUPPORTED', 'Stop', 'UC_ARM_REG_CPSR', 'UC_ARM_REG_PC',
    'UC_HOOK_CODE', '_CFuncPtr', '_callbacks', '_hook_exception', '_jit_skip_hooks', 'add', 'append', 'bool',
    'byref', 'c_void_p', 'cast', 'detail', 'dispatch_lib', 'dispatcher', 'dp_add_trap', 'fallbacks', 'fault_addr',
    'float', 'handle', 'hooks', 'import_names', 'int', 'isinstance', 'items', 'jd_run', 'len', 'lib', 'machine',
    'max', 'monotonic', 'original_start', 'reg_read', 'runtime', 'stopped', 'time', 'traps', 'uc', 'update_hooks'))
_JIT_CALLER_LOCALS = frozenset(('begin', 'count', 'self', 'timeout', 'until'))
_JIT_CALLER_NAMES = frozenset(('dispatch_inner', 'inside'))
JIT_AUDIT_EVERY = 256        # every so many reuses the table is built afresh and compared with the kept one
_JIT_SLOT = [None, None, False, 0]   # [the engine object, kept table, keeping stopped, reuses since the last audit]


def _make_cached_dispatch(module, original):
    """WarmJit.dispatch_inner with one change: the table of hooks handed to the native dispatcher is
    kept between loop turns instead of being rebuilt from scratch on every turn.

    Everything else below is the game's own text (experimental_jit.py:210-252 at commit 02cc458). The
    kept table is used again only when all of this holds: the same engine object, the same row type,
    the same import-name dictionary with the same length, the same hook tokens in the same order, the
    very same hook records and the very same callback objects (compared by identity), and the table's
    bytes are still exactly as built. Otherwise, and every JIT_AUDIT_EVERY-th time regardless, it is
    built by the original statements; an audit that finds a difference stops the keeping for good.
    """
    import operator
    uc = module.uc
    C = module.C
    A = module.A
    time = module.time
    Stop = module.Stop
    STOP_HALT = module.STOP_HALT
    STOP_UNSUPPORTED = module.STOP_UNSUPPORTED
    state = STATE
    slot = _JIT_SLOT
    is_not = operator.is_not
    missing = object()

    def build(self):
        # The original statements (experimental_jit.py:220-231), unchanged.
        rows = []
        for token, (kind, start, end, callback, data) in self.hooks.items():
            if kind & uc.UC_HOOK_CODE and token in self.machine._callbacks:
                thunk = self.machine._callbacks[token]
                userdata = data if isinstance(callback,C._CFuncPtr) else None
                # Imports share a broad hook. Split out context-capturing
                # pthread_create so the C dispatcher can synchronize FP state.
                rows.append(self.Hook(start,end,C.cast(thunk,C.c_void_p),userdata,int(not isinstance(callback,C._CFuncPtr))))
        for address,name in self.runtime.import_names.items():
            if name == 'pthread_create':
                rows.append(self.Hook(address,address,None,None,1))
        hooks = (self.Hook*len(rows))(*rows)
        return hooks, rows

    def hook_table(self):
        state["jit_dispatch_iterations"] += 1
        if slot[2]:
            return build(self)
        try:
            hook_map = self.hooks
            callbacks = self.machine._callbacks
            names = self.runtime.import_names
            row_type = self.Hook
            tokens = list(hook_map)
            records = list(hook_map.values())
            thunks = [callbacks.get(token, missing) for token in tokens]
            count = len(names)
            kept = slot[1] if slot[0] is self else None
            if (kept is not None and kept[0] is row_type and kept[1] is names and kept[2] == count
                    and kept[3] == tokens and len(kept[4]) == len(records)
                    and not any(map(is_not, kept[4], records))
                    and not any(map(is_not, kept[5], thunks))):
                if bytes(kept[6]) != kept[8]:
                    # Something wrote into the kept table. Never use a kept table again.
                    state["jit_table_touched"] += 1
                    state["jit_caching_stopped"] = 1
                    slot[2] = True
                    slot[1] = None
                    return build(self)
                if slot[3] < JIT_AUDIT_EVERY:
                    slot[3] += 1
                    state["jit_table_reuses"] += 1
                    return kept[6], kept[7]
                slot[3] = 0
                state["jit_audits"] += 1
                fresh = build(self)
                if len(fresh[1]) != len(kept[7]) or bytes(fresh[0]) != kept[8]:
                    state["jit_audit_mismatches"] += 1
                    state["jit_caching_stopped"] = 1
                    slot[2] = True
                    slot[1] = None
                return fresh
        except Exception:
            # The original statements decide what happens (they raise whatever they always raised).
            return build(self)
        hooks, rows = build(self)
        state["jit_table_builds"] += 1
        slot[0] = self
        slot[1] = (row_type, names, count, tokens, records, thunks, hooks, rows, bytes(hooks))
        slot[3] = 0
        return hooks, rows

    def dispatch_inner(self, begin, until, timeout=0, count=0):
        self.stopped = False
        self.machine._hook_exception = None
        deadline = time.monotonic()+timeout/1e6 if timeout else float('inf')
        if (until, until) not in self.traps:
            self.lib.dp_add_trap(self.handle, until, 1)
            self.traps.add((until, until))
        pc = begin
        while not self.stopped and time.monotonic() < deadline:
            self.update_hooks()
            hooks, rows = hook_table(self)
            stop = Stop()
            remaining = max(0,deadline-time.monotonic()) if timeout else -1
            reason = self.dispatch_lib.jd_run(C.byref(self.dispatcher),pc,until,count or 1<<50,hooks,len(rows),C.byref(stop),remaining)
            if self.machine._hook_exception:
                raise self.machine._hook_exception
            pc = self.machine.reg_read(A.UC_ARM_REG_PC)
            if self.stopped or pc == until or reason in (0,STOP_HALT):
                return
            if reason == 512:
                pc |= int(bool(self.machine.reg_read(A.UC_ARM_REG_CPSR)&32))
                continue
            if reason not in (128,STOP_UNSUPPORTED):
                raise RuntimeError(f'Private JIT dispatch stopped: reason={reason} pc={pc:#x} detail={stop.detail} fault={stop.fault_addr:#x}')
            self.fallbacks += 1
            thumb = bool(self.machine.reg_read(A.UC_ARM_REG_CPSR) & 32)
            self.machine._jit_skip_hooks = reason == 128
            try:
                self.original_start(pc | int(thumb),until,timeout=0,count=1)
            finally:
                self.machine._jit_skip_hooks = False
            pc = self.machine.reg_read(A.UC_ARM_REG_PC) | int(bool(self.machine.reg_read(A.UC_ARM_REG_CPSR)&32))

    setattr(dispatch_inner, _MARK, "NEMO_FIX_JIT")
    dispatch_inner.__wrapped__ = original
    return dispatch_inner


def _install_jit(undo):
    engine = os.environ.get("NEMO_CPU_BACKEND", "unicorn")
    if engine != "dynarmic":
        raise _NotNeeded("the fast engine is not in use in this run (NEMO_CPU_BACKEND is %r), "
                         "so there is no hook table to keep" % (engine,))
    import experimental_jit as module
    owner = module.__dict__["WarmJit"]
    original = owner.__dict__["dispatch_inner"]
    if getattr(original, _MARK, None):
        raise RuntimeError("WarmJit.dispatch_inner is already patched")
    _fingerprint(original, _JIT_LOCALS, _JIT_NAMES, "WarmJit.dispatch_inner")
    _fingerprint(owner.__dict__["start_dispatch"], _JIT_CALLER_LOCALS, _JIT_CALLER_NAMES, "WarmJit.start_dispatch")
    for name in ("uc", "C", "A", "time", "Stop", "STOP_HALT", "STOP_UNSUPPORTED"):
        if name not in module.__dict__:
            raise RuntimeError("experimental_jit.%s is missing" % name)
    cached = _make_cached_dispatch(module, original)
    _zero("jit_")
    _JIT_SLOT[:] = [None, None, False, 0]
    _set_attr(undo, owner, "dispatch_inner", cached)
    return ("the fast engine's hook table is kept between loop turns instead of rebuilt on each; "
            "checked against a fresh build every %d uses" % JIT_AUDIT_EVERY)


# --------------------------------------------------------------------------------------
# NEMO_FIX_CLEAR: desktop_gl.DesktopGL.checked (glClear) and display_layout's two rectangle functions
# --------------------------------------------------------------------------------------

_CLEAR_LOCALS = frozenset((
    'a', 'b', 'bar', 'bottom', 'c', 'color', 'content_rect', 'd', 'destination', 'enabled', 'fh', 'fw', 'h',
    'index', 'item', 'left', 'mask', 'name', 'previous', 'rectangle', 'result', 'self', 'types', 'value', 'values',
    'viewport_rect', 'w', 'x', 'y'))
_CLEAR_NAMES = frozenset((
    'B', 'C', 'F', 'I', 'P', 'POINTER', 'U', '_apply_rectangles', '_framebuffer', '_scissor', '_viewport', 'cast',
    'check_each_call', 'check_error', 'content_rect', 'display_layout', 'enumerate', 'function',
    'get_framebuffer_size', 'glfw', 'height', 'max', 'min', 'setattr', 'tuple', 'viewport_rect', 'width', 'window'))
CLEAR_CACHE_ENTRIES = 1024
_CLEAR_CACHES = ({}, {})     # content_rect answers, viewport_rect answers


def _make_layout_caches(original_content, original_viewport):
    """content_rect and viewport_rect are pure functions; for whole-number arguments (all the game sends)
    an answer already worked out is handed back instead of redoing the fraction arithmetic. Anything
    else, and every error, goes through the original."""
    state = STATE
    content_answers, viewport_answers = _CLEAR_CACHES

    def content_rect(width, height, logical_width, logical_height):
        if (type(width) is int and type(height) is int
                and type(logical_width) is int and type(logical_height) is int):
            key = (width, height, logical_width, logical_height)
            answer = content_answers.get(key)
            if answer is not None:
                state["clear_content_hits"] += 1
                return answer
            answer = original_content(width, height, logical_width, logical_height)
            state["clear_content_misses"] += 1
            if type(answer) is tuple:
                if len(content_answers) >= CLEAR_CACHE_ENTRIES:
                    content_answers.clear()
                content_answers[key] = answer
            return answer
        state["clear_uncached"] += 1
        return original_content(width, height, logical_width, logical_height)

    def viewport_rect(rect, framebuffer_width, framebuffer_height, logical_width, logical_height):
        if (type(rect) is tuple and len(rect) == 4
                and type(rect[0]) is int and type(rect[1]) is int and type(rect[2]) is int and type(rect[3]) is int
                and type(framebuffer_width) is int and type(framebuffer_height) is int
                and type(logical_width) is int and type(logical_height) is int):
            key = (rect, framebuffer_width, framebuffer_height, logical_width, logical_height)
            answer = viewport_answers.get(key)
            if answer is not None:
                state["clear_viewport_hits"] += 1
                return answer
            answer = original_viewport(rect, framebuffer_width, framebuffer_height, logical_width, logical_height)
            state["clear_viewport_misses"] += 1
            if type(answer) is tuple:
                if len(viewport_answers) >= CLEAR_CACHE_ENTRIES:
                    viewport_answers.clear()
                viewport_answers[key] = answer
            return answer
        state["clear_uncached"] += 1
        return original_viewport(rect, framebuffer_width, framebuffer_height, logical_width, logical_height)

    for function, wrapped in ((content_rect, original_content), (viewport_rect, original_viewport)):
        setattr(function, _MARK, "NEMO_FIX_CLEAR")
        function.__wrapped__ = wrapped
    return content_rect, viewport_rect


def _make_fast_clear(module, layout, original):
    """A glClear on the window itself whose picture area is the whole window needs none of the original's
    scissor book-keeping (desktop_gl.py:70-100): with the scissor test off the original clears through a
    scissor box equal to the whole window and then switches it off again; with it on, it clears through
    the game's own box cut to the window, which is what the driver does with that box anyway, and puts
    the box back. Same pixels, same state afterwards, and the same call returns the value. Every other
    case (bars beside the picture, a framebuffer object, any doubt) is the original."""
    state = STATE
    namespace = module.__dict__
    layout_namespace = layout.__dict__

    def checked(self, name, result, types, values):
        if name == 'glClear' and not self._framebuffer:
            whole = False
            try:
                size = namespace["glfw"].get_framebuffer_size(self.window)
                if type(size) is tuple and len(size) == 2:
                    whole = (layout_namespace["content_rect"](size[0], size[1], self.width, self.height)
                             == (0, 0, size[0], size[1]))
            except Exception:
                state["clear_checks_failed"] += 1
                whole = False
            if whole:
                state["clear_fast"] += 1
                return self.function(name, result, *types)(*values)
            state["clear_original"] += 1
        return original(self, name, result, types, values)

    setattr(checked, _MARK, "NEMO_FIX_CLEAR")
    checked.__wrapped__ = original
    return checked


def _install_clear(undo):
    import desktop_gl as module
    import display_layout as layout
    owner = module.__dict__["DesktopGL"]
    original = owner.__dict__["checked"]
    if getattr(original, _MARK, None):
        raise RuntimeError("DesktopGL.checked is already patched")
    _fingerprint(original, _CLEAR_LOCALS, _CLEAR_NAMES, "DesktopGL.checked")
    if not callable(owner.__dict__.get("function")):
        raise RuntimeError("DesktopGL.function is missing")
    if not callable(getattr(module.__dict__.get("glfw"), "get_framebuffer_size", None)):
        raise RuntimeError("desktop_gl.glfw.get_framebuffer_size is missing")
    original_content = layout.__dict__["content_rect"]
    original_viewport = layout.__dict__["viewport_rect"]
    for function in (original_content, original_viewport):
        if getattr(function, _MARK, None) or not callable(function):
            raise RuntimeError("display_layout is already patched or incomplete")
    content, viewport = _make_layout_caches(original_content, original_viewport)
    _CLEAR_CACHES[0].clear()
    _CLEAR_CACHES[1].clear()
    _zero("clear_")
    # Live self-check of the two rectangle functions on window sizes the game can have.
    checked_count = 0
    for size in ((960, 540), (1920, 1080), (2560, 1440), (2560, 1080), (1000, 1000), (1, 1), (961, 541)):
        for rect in ((0, 0, 960, 540), (10, 20, 300, 200), (0, 0, 0, 0), (-5, -5, 970, 550), (479, 269, 1, 1)):
            for _ in range(2):      # the second round is answered from memory
                if (content(size[0], size[1], 960, 540) != original_content(size[0], size[1], 960, 540)
                        or viewport(rect, size[0], size[1], 960, 540)
                        != original_viewport(rect, size[0], size[1], 960, 540)):
                    _CLEAR_CACHES[0].clear()
                    _CLEAR_CACHES[1].clear()
                    _zero("clear_")
                    raise RuntimeError("self-check: a remembered rectangle differs from the original")
                checked_count += 2
    _CLEAR_CACHES[0].clear()
    _CLEAR_CACHES[1].clear()
    _zero("clear_")
    _set_attr(undo, layout, "content_rect", content)
    _set_attr(undo, layout, "viewport_rect", viewport)
    rebound = _rebind_everywhere(undo, original_content, content)
    rebound += _rebind_everywhere(undo, original_viewport, viewport)
    _set_attr(undo, owner, "checked", _make_fast_clear(module, layout, original))
    return ("plain screen clears skip the scissor book-keeping when the picture fills the window, and the "
            "two layout rectangles are remembered; self-check equal to the original on %d rectangles; "
            "%d other holder(s) of the old functions rebound" % (checked_count, rebound))


# --------------------------------------------------------------------------------------
# NEMO_FIX_DISNEY: native_platform.NativePlatform.jni_call, slot 142 (CallStaticVoidMethodV) only
#
# The Disney button asks the phone's Java side to open Disney's "more games" store. The game's jni_call answers a
# fixed list of static calls and raises for any other (native_platform.py:606 at 02cc458), which stops the game.
# This answers exactly that one call the way the game answers NemoLocalNotification.cancelAll (lines 593-598).
# Every other call goes to the game's own jni_call: before deciding, the wrapper only reads registers, guest memory
# and the reference tables, so the game reads the same arguments again. CooperativePlatform.jni_call reaches it
# through super(), which is looked up at call time, so a runtime built before apply() is covered too.

DISNEY_SLOT = 142
DISNEY_CLASS = "net/livingmobile/referralstore/ReferralStoreProxy"
DISNEY_METHOD = "showReferralStore"
DISNEY_DESCRIPTOR = "(Landroid/app/Activity;)V"
DISNEY_ACTIVITY = "net/livingmobile/sdr/app/SdrActivity"
DISNEY_EVENT = {"operation": "ShowReferralStore", "backend": "desktop: nothing to show"}
_DISNEY_COUNTER = "disney_store_answered"


def _make_disney_call(original, slot_address, read_va_list):
    def jni_call(self, machine, address, size, context):
        if address != slot_address:
            return original(self, machine, address, size, context)
        method = None
        try:
            env, class_handle, method_id, va_list = self.imported_args()
            method = self.methods.get(method_id)
            if not (env == self.env_pointer() and method is not None and method.get("static")
                    and method.get("class") == DISNEY_CLASS and method.get("method") == DISNEY_METHOD
                    and method.get("descriptor") == DISNEY_DESCRIPTOR
                    and self.ref(class_handle)["class"] == DISNEY_CLASS):
                method = None
            else:
                arguments = read_va_list(machine, va_list, DISNEY_DESCRIPTOR)
                if len(arguments) != 1 or self.ref(arguments[0]).get("class") != DISNEY_ACTIVITY:
                    method = None
        except Exception:       # whatever is wrong, the game's own code meets it again and answers as it always did
            method = None
        if method is None:
            return original(self, machine, address, size, context)
        self.events.append({"operation": "CallStaticMethodV", **method})
        self.events.append(dict(DISNEY_EVENT))
        STATE[_DISNEY_COUNTER] = STATE.get(_DISNEY_COUNTER, 0) + 1
        return self.return_value(0)

    setattr(jni_call, _MARK, "NEMO_FIX_DISNEY")
    return jni_call


def _install_disney(undo):
    import native_platform as module
    owner = module.__dict__["NativePlatform"]
    original = owner.__dict__["jni_call"]
    if getattr(original, _MARK, None):
        raise RuntimeError("NativePlatform.jni_call is already patched")
    constants = getattr(getattr(original, "__code__", None), "co_consts", None)
    if constants is None:
        raise RuntimeError("NativePlatform.jni_call is not a plain Python function")
    if DISNEY_CLASS in constants:
        raise _NotNeeded("the game answers the Disney store call itself")
    if "unimplemented static Java contract: " not in constants:
        raise RuntimeError("NativePlatform.jni_call is not the function this patch was written for")
    slot_address = module.__dict__["ENV_CALLS"] + DISNEY_SLOT * 4
    read_va_list = module.__dict__["read_va_list"]
    if not callable(read_va_list):
        raise RuntimeError("native_platform.read_va_list is missing")
    _set_attr(undo, owner, "jni_call", _make_disney_call(original, slot_address, read_va_list))
    STATE[_DISNEY_COUNTER] = 0
    return ("the Disney button's call %s.%s%s on JNI slot %d returns 0 with nothing to show; every other call "
            "goes to the game's own code" % (DISNEY_CLASS, DISNEY_METHOD, DISNEY_DESCRIPTOR, DISNEY_SLOT))


# --------------------------------------------------------------------------------------

_INSTALLERS = (("NEMO_FIX_TEXT", _install_text),
               ("NEMO_FIX_TEXCACHE", _install_texcache),
               ("NEMO_FIX_PROBE", _install_probe))
_MORE_INSTALLERS = (("NEMO_FIX_PACE", _install_pace),
                    ("NEMO_FIX_SKIN", _install_skin),
                    ("NEMO_FIX_JIT", _install_jit),
                    ("NEMO_FIX_CLEAR", _install_clear))
_DISNEY_INSTALLERS = (("NEMO_FIX_DISNEY", _install_disney),)


def _apply_one(name, installer, notes):
    try:
        value = os.environ.get(name)
        if value != "1":
            if value is None:
                _note(notes, "%s: off (not set)" % name)
            else:
                _note(notes, "%s: off (set to %r, which is not exactly '1')" % (name, value))
            return False
        if name in _PATCHED:
            _note(notes, "%s: on (already installed by an earlier call)" % name)
            return True
        undo = []
        try:
            detail = installer(undo)
        except _NotNeeded as reason:
            _undo(undo)
            _note(notes, "%s: off (%s)" % (name, reason))
            return False
        except Exception as error:
            _undo(undo)
            _note(notes, "%s: failed, original left in place (%s: %s)"
                  % (name, type(error).__name__, error))
            return False
        _PATCHED[name] = undo
        _note(notes, "%s: on (%s)" % (name, detail))
        return True
    except Exception as error:     # belt and braces: apply() must never raise
        _note(notes, "%s: failed, original left in place (%s)" % (name, type(error).__name__))
        return False


def _more_wanted():
    if REPORT_MORE_ALWAYS:
        return True
    try:
        return any(name in os.environ for name in MORE_SWITCHES)
    except Exception:
        return False


def apply(notes=None):
    """Install the switched-on patches. Returns {switch name: True if installed}.

    The first three switches are always in the result and always get one line in notes. The four later
    ones are in the result, with one line each, in any run where at least one of their variables is
    present in the environment (see REPORT_MORE_ALWAYS); in a run where none is present this function
    does and reports exactly what it did before they existed. NEMO_FIX_DISNEY likewise: only in a run
    where its variable is present.
    """
    result = {}
    for name, installer in _INSTALLERS:
        result[name] = _apply_one(name, installer, notes)
    if _more_wanted():
        for name, installer in _MORE_INSTALLERS:
            result[name] = _apply_one(name, installer, notes)
    try:
        disney_wanted = "NEMO_FIX_DISNEY" in os.environ
    except Exception:
        disney_wanted = False
    if disney_wanted:
        for name, installer in _DISNEY_INSTALLERS:
            result[name] = _apply_one(name, installer, notes)
    return result


def restore():
    """Put every original object back and empty the caches (used by the offline tests)."""
    for name in list(_PATCHED):
        _undo(_PATCHED.pop(name))
    _TEXCACHE.clear()
    _PROBE_TRACK[0] = None
    _PACER.reset()
    _JIT_SLOT[:] = [None, None, False, 0]
    _CLEAR_CACHES[0].clear()
    _CLEAR_CACHES[1].clear()
    STATE.pop(_DISNEY_COUNTER, None)
    for name in STATE:
        STATE[name] = 0
