"""Sound panel and music player - part of KL's local package for Nemo's Reef Revival (2026-12-10).

OPT-IN: it runs only when the environment has NEMO_FIX_SOUND exactly '1'. Otherwise apply() returns False and changes
nothing.

What the player gets (KL 2026-12-10: "Yes build it, make sure it matches the ui and vibe and feel of the original game"):
  - a Settings panel drawn inside the game's own picture, in the look of the game's own Settings window (its frame,
    paper, header, back button, ON/OFF buttons and fonts, all read at run time from the player's own nemo.apk; nothing
    of Disney's is shipped). It opens and closes with F8 and with a small cog button under the level badge;
  - MUSIC and SOUNDS volume, 0-100 each (0 = silent); the game's own Music/Sound switches still win;
  - a music player: song name, previous, play/pause, next, shuffle; it plays every .ogg/.mp3/.flac/.wav in the game's
    music folder (its four tracks and any the player adds) and, with EXPERIMENTAL SOUNDTRACKS on, the player's own
    files in music\\extra (we create only the empty folder and a READ ME);
  - QUIETER IN BACKGROUND (music and sounds at 20% while the game window is not in front), HIDE SMALL FISH WHEN ZOOMED OUT
    (only the switch; NEMO_FIX_SMALLFISH, another module, reads key "hide_small_fish" of the settings file).
Settings live in <game data folder>/nemo_settings.json (the folder that holds reports/); a damaged file means defaults.

How (02cc458): desktop_audio.MediaPlayer.create/render are wrapped at class level (gain per kind of sound; the game's
music player is fed from our streaming player); glfw.swap_buffers is wrapped so the panel is drawn into the finished game
frame just before it is shown; glfw.set_mouse_button_callback / set_cursor_pos_callback / set_scroll_callback are wrapped
INSIDE the mouse fix (apply() must run before nemo_local_mouse.apply()); DesktopGL.key gets F8. glfw.set_key_callback
is wrapped too, so the panel sees keys before the game and every DesktopGL.key wrapper (qol's Escape and F12): while the
panel is open Escape steps back / closes it, and while "Name your reef" is open no key reaches the game (fix round
2026-12-11: GAME section with reef names, Delete and Deleted reefs, nemo_local_saves API.md of 12-11). Anything that fails
switches that part off with a note; the game itself is never stopped by this file.
Report key "sound" (summary()). Runs on Python 3.12 to 3.14; standard library only, plus the game's own glfw,
miniaudio, desktop_audio, desktop_gl, display_layout and desktop_paths.
"""
import json
import math
import os
import random
import struct
import sys
import threading
import time
import zlib
from array import array

VERSION = "KL local package 2026-12-11 / sound 3"
SWITCH = "NEMO_FIX_SOUND"
MAX_NOTES = 20
SETTINGS_NAME = "nemo_settings.json"
SETTINGS_MAX_BYTES = 65536
DEFAULTS = {"music_volume": 80, "sounds_volume": 100, "shuffle": True, "quiet_in_background": True,
            "experimental_soundtracks": False, "hide_small_fish": False}
BACKGROUND_FACTOR = 0.2
AUDIO_EXTENSIONS = (".ogg", ".mp3", ".flac", ".wav")
EXTRA_FOLDER = "extra"
EXTRA_README = ("Experimental soundtracks (Nemo's Reef local package)\r\n\r\n"
                "Put music files you own here (.ogg, .mp3, .flac or .wav). With EXPERIMENTAL SOUNDTRACKS switched on\r\n"
                "in the Settings panel (F8 in the game), the music player plays them along with the game's own songs.\r\n"
                "Nothing is downloaded or shipped: this folder holds only what you put in it.\r\n")
PREVIOUS_RESTARTS_AFTER = 3.0      # seconds into a song: "previous" starts it again instead
SHARED_OPENING_SECONDS = 10        # the four game songs start with the same ~10 s, so a skip to one starts after it
MAX_TRACK_FAILURES = 3             # songs in a row that cannot be played -> back to the game's own music
STING = "sfx46.ogg"                # the game's "music change" sound, timed for its own songs
SAVE_DELAY = 1.0                   # seconds a changed setting waits before it is written
LOGICAL_DEFAULT = (960, 540)

# Atlas names used (assets/-device_640/Game_UI.xic) and the font numbers (FontMan_N of assets/-fonts_640/fonts.la).
SPRITES = ("table_bg", "bg_table", "dark_bg", "table_stripe", "UI_closebutton_menu", "button_small_green", "UI_book",
           "stripe_horizontal_down", "build_bar", "greenbar", "UI_currency_pearl", "button_small_yellow",
           "button_dark_blue", "button_alpha_layer", "button_small_pushed", "UI_currency_blob", "UI_currency_coin",
           "bg_textfield")
FONT_TITLE, FONT_BUTTON, FONT_LABEL = 7, 10, 13
TEXT_KEYS = {"title": ("STR_SETTINGS", "Settings"), "music": ("STR_MUSIC", "MUSIC"), "sounds": ("STR_SOUNDS", "SOUNDS"),
             "on": ("STR_ON", "ON"), "off": ("STR_OFF", "OFF"), "yes": ("STR_YES", "Yes"), "no": ("STR_NO", "No"),
             "ok": ("STR_OK", "OK"), "back": ("STR_BACK", "Back")}
FONT_LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"

# GL numbers
_GL_TEXTURE_2D, _GL_RGBA, _GL_UNSIGNED_BYTE = 0x0DE1, 0x1908, 0x1401
_GL_QUADS, _GL_COMPILE = 0x0007, 0x1300
_GL_ALL_ATTRIB_BITS, _GL_CLIENT_ALL = 0x000FFFFF, 0xFFFFFFFF
_GL_PROJECTION, _GL_MODELVIEW, _GL_TEXTURE = 0x1701, 0x1700, 0x1702
_GL_CURRENT_PROGRAM, _GL_MAX_TEXTURE_UNITS = 0x8B8D, 0x84E2


class _State:
    def __init__(self):
        self.notes = None
        self.noted = 0
        self.applied = False
        self.state = "off"           # off / switched off / waiting / on / failed
        self.reason = None
        self.glfw = None
        self.desktop_gl = None
        self.logical = LOGICAL_DEFAULT
        self.settings = dict(DEFAULTS)
        self.settings_extra = {}
        self.settings_path = None
        self.settings_file = "not read"
        self.settings_dirty_at = None
        self.saves = 0
        self.save_errors = 0
        self.focused = True
        self.focus_hooked = False
        self.key_hooked = False
        self.focus_polled_at = 0.0
        self.music_gain = self.sounds_gain = 1.0
        self.wrapped = {}
        self.errors = 0
        self.scaled_blocks = self.silent_blocks = self.passed_blocks = 0
        self.lock = threading.RLock()


S = _State()


def _note(text):
    try:
        if S.notes is not None and S.noted < MAX_NOTES and len(S.notes) < 400:
            S.notes.append("sound: " + str(text))
            S.noted += 1
    except Exception:
        pass


# ======================================================================== settings

def load_settings(path):
    """(values, how): values always complete and in range; how = 'found' / 'missing' / 'damaged' / 'unreadable'."""
    values = dict(DEFAULTS)
    try:
        with open(path, "rb") as source:
            raw = source.read(SETTINGS_MAX_BYTES + 1)
    except FileNotFoundError:
        return values, {}, "missing"
    except Exception:
        return values, {}, "unreadable"
    try:
        if len(raw) > SETTINGS_MAX_BYTES:
            raise ValueError("too big")
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("not an object")
    except Exception:
        return values, {}, "damaged"
    damaged = False
    for key, default in DEFAULTS.items():
        if key not in data:
            continue
        value = data[key]
        if isinstance(default, bool):
            if isinstance(value, bool):
                values[key] = value
            else:
                damaged = True
        elif isinstance(value, (int, float)) and not isinstance(value, bool) and value == value \
                and abs(value) != float("inf"):
            values[key] = max(0, min(100, int(round(value))))      # out of range: the nearest limit
            damaged = damaged or not 0 <= value <= 100
        else:
            damaged = True
    return values, _others(data), ("partly damaged" if damaged else "found")


def _others(data):
    """Keys of other modules (any JSON value, lists and objects too), kept as they are."""
    return {key: value for key, value in data.items()
            if key not in DEFAULTS and key != "written_by" and isinstance(key, str) and len(key) < 64}


def _read_others(path):
    """Other modules' keys as the file holds them NOW, read just before every write (presence review 12-11: a copy
    from the game's start would undo their later changes). {} when the file is missing or damaged (nothing to keep).
    A file that is there but cannot be read now raises: the write is skipped and tried again a second later."""
    try:
        with open(path, "rb") as source:
            raw = source.read(SETTINGS_MAX_BYTES + 1)
    except FileNotFoundError:
        return {}
    try:
        data = json.loads(raw.decode("utf-8")) if len(raw) <= SETTINGS_MAX_BYTES else None
    except Exception:
        return {}
    return _others(data) if isinstance(data, dict) else {}


def save_settings(path, values, extra=None):
    """Write safely: other modules' keys exactly as the file holds them now (never an older copy: `extra` is not
    written), ours on top, into a temporary file that is flushed to disk and then replaces the file in one step.
    Returns the other keys written. Raises on failure (callers count it); the old file is then left as it was."""
    data = _read_others(path)
    kept = dict(data)
    data.update({key: values[key] for key in DEFAULTS})
    data["written_by"] = VERSION
    text = json.dumps(data, indent=1, sort_keys=True)
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    temporary = "%s.%d.tmp" % (path, os.getpid())
    try:
        with open(temporary, "w", encoding="utf-8") as output:
            output.write(text)
            output.flush()
            os.fsync(output.fileno())
        for attempt in range(5):
            try:
                os.replace(temporary, path)
                break
            except PermissionError:              # Windows: someone is reading the file this very moment
                if attempt == 4:
                    raise
                time.sleep(0.01)
    finally:
        if os.path.exists(temporary):
            try:
                os.remove(temporary)
            except OSError:
                pass
    return kept


def _settings_path():
    import desktop_paths
    return os.path.join(os.fspath(desktop_paths.desktop_directory()), SETTINGS_NAME)


def set_setting(key, value):
    if key not in DEFAULTS:
        raise KeyError(key)
    if isinstance(DEFAULTS[key], bool):
        value = bool(value)
    else:
        value = max(0, min(100, int(round(value))))
    if S.settings.get(key) == value:
        return False
    S.settings[key] = value
    # switches are written at the next frame (NEMO_FIX_SMALLFISH reads hide_small_fish); slider moves wait a second
    S.settings_dirty_at = time.monotonic() - (SAVE_DELAY if isinstance(value, bool) else 0.0)
    _update_gains()
    if key == "shuffle":
        MUSIC.set_shuffle(value)
    elif key == "experimental_soundtracks":
        if value:
            ensure_extra_folder()
        MUSIC.rescan()
    PANEL.dirty = True
    return True


def flush_settings(force=False):
    """Write the settings when they changed at least SAVE_DELAY ago (or at once with force)."""
    if S.settings_dirty_at is None or S.settings_path is None:
        return False
    if not force and time.monotonic() - S.settings_dirty_at < SAVE_DELAY:
        return False
    S.settings_dirty_at = None
    try:
        S.settings_extra = save_settings(S.settings_path, S.settings, S.settings_extra)
        S.saves += 1
        S.settings_file = "found"
        return True
    except Exception as error:
        S.save_errors += 1
        if S.save_errors < 5:
            S.settings_dirty_at = time.monotonic()   # tried again a second later (a reader may have held it)
        if S.save_errors <= 3:
            _note("the settings file could not be written: %s" % type(error).__name__)
        return False


# ======================================================================== gains

def volume_gain(volume):
    volume = max(0, min(100, int(volume)))
    return (volume / 100.0) ** 2


_FLIP = bytes(value ^ 0x80 for value in range(256))
_LANES = {}


def _lanes_constant(count, factor):
    """count 32-bit lanes each holding 2**31 + 32768 - 32768 * factor, as one integer (cached)."""
    key = (count, factor)
    value = _LANES.get(key)
    if value is None:
        ones = _LANES.get(count)
        if ones is None:
            ones = _LANES[count] = int.from_bytes(b"\x01\x00\x00\x00" * count, "little")
        value = ones * (32768 + 32768 * (65536 - factor))
        if len(_LANES) > 64:
            _LANES.clear()
        _LANES[key] = value
    return value


def scale(block, gain):
    """16-bit stereo PCM bytes times gain, each sample (s * F + 32768) >> 16 with F = round(gain * 65536).

    1.0 = the same object back, 0 = silence. Done on whole blocks in C (one big integer, one 32-bit lane per sample,
    no carry between lanes): about 5x faster than a Python loop over the samples."""
    if gain >= 0.9995 or not block:
        S.passed_blocks += 1
        return block
    if gain <= 0.0005:
        S.silent_blocks += 1
        return bytes(len(block))
    count = len(block) >> 1
    factor = int(gain * 65536 + 0.5)
    if sys.byteorder != "little":
        samples = array("h")
        samples.frombytes(bytes(block[:2 * count]))
        out = array("h", [(value * factor + 32768) >> 16 for value in samples]).tobytes()
    else:
        lanes = bytearray(count * 4)
        lanes[0::4] = block[0:2 * count:2]
        lanes[1::4] = block[1:2 * count:2].translate(_FLIP)          # signed -> offset (s + 32768)
        value = int.from_bytes(lanes, "little") * factor + _lanes_constant(count, factor)
        result = value.to_bytes(count * 4, "little")
        joined = bytearray(2 * count)
        joined[0::2] = result[2::4]
        joined[1::2] = result[3::4].translate(_FLIP)                 # offset -> signed
        out = bytes(joined)
    S.scaled_blocks += 1
    return out + bytes(len(block) & 1)


def _update_gains():
    factor = BACKGROUND_FACTOR if (S.settings["quiet_in_background"] and not S.focused) else 1.0
    S.music_gain = volume_gain(S.settings["music_volume"]) * factor
    S.sounds_gain = volume_gain(S.settings["sounds_volume"]) * factor


def set_focused(focused):
    focused = bool(focused)
    if focused != S.focused:
        S.focused = focused
        _update_gains()


def classify(name):
    """'music' / 'sting' / 'sounds' for the name the game gives createMediaPlayer."""
    name = str(name or "")
    if name.startswith("music/") or "/music/" in name:
        return "music"
    if name.replace("\\", "/").rsplit("/", 1)[-1] == STING:
        return "sting"
    return "sounds"


# ======================================================================== music player

def music_folder():
    import desktop_paths
    return os.path.join(os.fspath(desktop_paths.project_root()), "music")


def ensure_extra_folder(folder=None):
    """Create music\\extra and its READ ME when missing. True when the folder exists afterwards."""
    try:
        extra = os.path.join(folder or music_folder(), EXTRA_FOLDER)
        os.makedirs(extra, exist_ok=True)
        readme = os.path.join(extra, "READ ME.txt")
        if not os.path.exists(readme):
            with open(readme, "w", encoding="utf-8", newline="") as output:
                output.write(EXTRA_README)
        return True
    except Exception as error:
        _note("music\\extra could not be made: %s" % type(error).__name__)
        return False


def _natural(text):
    parts, number = [], ""
    for character in text.lower():
        if character.isdigit():
            number += character
            continue
        if number:
            parts.append((0, int(number), ""))
            number = ""
        parts.append((1, 0, character))
    if number:
        parts.append((0, int(number), ""))
    return parts


def display_name(path):
    stem = os.path.splitext(os.path.basename(path))[0]
    if stem.lower().startswith("music") and stem[5:].isdigit() and len(stem) <= 7:
        return "Reef music %d" % (int(stem[5:]) + 1)
    return " ".join(stem.replace("_", " ").split()) or "Song"


def scan_tracks(folder, include_extra, listdir=os.listdir, isfile=os.path.isfile):
    """[(path, name, is_extra)] game-folder songs first (natural order), then music\\extra when asked."""
    found = []
    for sub, extra in ((None, False), (EXTRA_FOLDER, True)):
        if extra and not include_extra:
            continue
        where = folder if sub is None else os.path.join(folder, sub)
        try:
            names = listdir(where)
        except Exception:
            continue
        for name in sorted(names, key=_natural):
            path = os.path.join(where, name)
            if name.lower().endswith(AUDIO_EXTENSIONS) and isfile(path):
                found.append((path, display_name(path), extra))
    return found


def _open_stream(path, seek_frame=0):
    """A generator of 16-bit stereo 44.1 kHz sample arrays (miniaudio's own streaming decoder)."""
    import miniaudio
    kind = miniaudio.SampleFormat.SIGNED16
    opener = getattr(miniaudio, "stream_file", None)
    if opener is None:
        raise RuntimeError("this miniaudio has no stream_file")
    if seek_frame:
        try:
            return opener(path, output_format=kind, nchannels=2, sample_rate=44100, seek_frame=seek_frame)
        except TypeError:
            pass                                          # a miniaudio without seeking: the song plays whole
    try:
        return opener(path, output_format=kind, nchannels=2, sample_rate=44100)
    except Exception:
        memory = getattr(miniaudio, "stream_memory", None)
        if memory is None:
            raise
        with open(path, "rb") as source:
            data = source.read()
        return memory(data, output_format=kind, nchannels=2, sample_rate=44100)


def streaming_available():
    try:
        import miniaudio
        return callable(getattr(miniaudio, "stream_file", None))
    except Exception:
        return False


class Music:
    """Our playlist and streaming decoder. render() runs on miniaudio's sound thread; the panel calls the rest."""

    def __init__(self, opener=None, scanner=None):
        self.lock = threading.RLock()
        self.opener = opener or _open_stream
        self.scanner = scanner
        self.reset()

    def reset(self):
        with self.lock:
            self.tracks = []
            self.index = -1
            self.queue = []
            self.history = []
            self.stream = None
            self.buffer = b""
            self.frames = 0                 # frames of the current song played so far
            self.skip_opening = False       # the next song opened was chosen by the player (Next / Previous)
            self.paused = False
            self.shuffle = True
            self.failures = 0
            self.disabled = None            # reason, when we gave the music back to the game
            self.players = []               # weak references to the game players we feed
            self.owner = None               # the newest of them: only it is heard
            self.taken_over = 0
            self.songs_started = 0
            self.songs_failed = 0
            self.ended_with_error = 0
            self.decoded = False
            self.version = 0                # bumps when the shown song or state changes
            self.game_tracks = []           # the game's own songs from its cache, when the folder is empty
            self.scanned = False

    # ---- playlist
    def rescan(self):
        with self.lock:
            current = self.tracks[self.index][0] if 0 <= self.index < len(self.tracks) else None
            include = bool(S.settings.get("experimental_soundtracks"))
            if self.scanner is not None:
                tracks = self.scanner(include)
            else:
                tracks = scan_tracks(music_folder(), include)
            if not tracks:
                tracks = list(self.game_tracks)
            self.tracks = tracks
            self.scanned = True
            paths = [track[0] for track in tracks]
            if current in paths:
                self.index = paths.index(current)
            elif tracks:
                if current is not None:
                    self._close()
                self.index = min(max(self.index, 0), len(tracks) - 1)
            else:
                self._close()
                self.index = -1
            self.history = [index for index in self.history if index < len(tracks)]
            self._refill()
            self.version += 1
            return len(tracks)

    def _refill(self):
        others = [index for index in range(len(self.tracks)) if index != self.index]
        random.shuffle(others)
        self.queue = others

    def set_shuffle(self, value):
        with self.lock:
            self.shuffle = bool(value)
            self._refill()
            self.version += 1

    def _pick_next(self):
        count = len(self.tracks)
        if count == 0:
            return -1
        if not self.shuffle:
            return (self.index + 1) % count
        if not self.queue:
            self._refill()
        return self.queue.pop() if self.queue else self.index

    def _go(self, index, remember=True, skipped=False):
        if remember and 0 <= self.index < len(self.tracks) and index != self.index:
            self.history.append(self.index)
            del self.history[:-50]
        if index in self.queue:
            self.queue.remove(index)
        self._close()
        self.skip_opening = skipped and index != self.index
        self.index = index
        self.version += 1

    def next(self):
        with self.lock:
            if not self.tracks:
                return False
            self._go(self._pick_next(), skipped=True)
            return True

    def previous(self):
        with self.lock:
            if not self.tracks:
                return False
            if self.frames / 44100.0 > PREVIOUS_RESTARTS_AFTER or not self.history:
                self._close()
                self.version += 1
                return True
            self._go(self.history.pop(), remember=False, skipped=True)
            return True

    def toggle_pause(self):
        with self.lock:
            self.paused = not self.paused
            self.version += 1
            return self.paused

    def current_name(self):
        with self.lock:
            if 0 <= self.index < len(self.tracks):
                return self.tracks[self.index][1]
            return None

    # ---- the game's players
    def can_take_over(self, player, name):
        with self.lock:
            if self.disabled is not None:
                return False
            if not self.scanned:
                self._learn_game_tracks(player, name)
                self.rescan()
            elif not self.tracks:
                self._learn_game_tracks(player, name)
                self.rescan()
            if not self.tracks:
                return False
            if self.index < 0:
                self.index = 0
            if self.taken_over == 0:
                wanted = os.path.basename(str(name)).rsplit(".", 1)[0].lower()
                for position, track in enumerate(self.tracks):
                    if os.path.splitext(os.path.basename(track[0]))[0].lower() == wanted:
                        self.index = position
                        break
                else:
                    if self.shuffle:
                        self.index = random.randrange(len(self.tracks))
                self._refill()
            self.taken_over += 1
            import weakref
            self.players = [reference for reference in self.players if reference() is not None]
            self.owner = weakref.ref(player)
            self.players.append(self.owner)
            self.version += 1
            return True

    def _learn_game_tracks(self, player, name):
        """The game's own songs (its downloaded cache), used only when the music folder has none."""
        if self.game_tracks:
            return
        files = getattr(player, "files", None)
        text = str(name)
        position = text.rfind("music")
        if files is None or position < 0 or not text[position + 5:position + 6].isdigit():
            return
        found = []
        for number in range(4):
            candidate = text[:position + 5] + str(number) + text[position + 6:]
            try:
                path = files.resolve(candidate)
                if os.path.isfile(path):
                    found.append((os.fspath(path), "Reef music %d" % (number + 1), False))
            except Exception:
                continue
        self.game_tracks = found

    def game_music_on(self):
        """True while one of the game's (taken-over) music players is playing."""
        for reference in list(self.players):
            player = reference()
            if player is not None and getattr(player, "prepared", False) and getattr(player, "playing", False):
                return True
        return False

    def active(self):
        return self.disabled is None and self.taken_over > 0

    # ---- decoding (sound thread)
    def _close(self):
        stream, self.stream = self.stream, None
        self.buffer = b""
        self.frames = 0
        self.decoded = False
        if stream is not None:
            try:
                stream.close()
            except Exception:
                pass

    def _open(self):
        path, _, extra = self.tracks[self.index]
        stem = os.path.splitext(os.path.basename(path))[0].lower()
        skip = self.skip_opening and not extra and stem in ("music0", "music1", "music2", "music3")
        self.skip_opening = False
        try:
            self.stream = self.opener(path, SHARED_OPENING_SECONDS * 44100) if skip else self.opener(path)
            self.songs_started += 1
            return True
        except Exception as error:
            self.stream = None
            self._failed("could not be opened: %s" % type(error).__name__)
            return False

    def _failed(self, why):
        self.songs_failed += 1
        self.failures += 1
        if self.songs_failed <= 3:
            _note("a song %s" % why)
        if self.failures >= MAX_TRACK_FAILURES:
            self.disabled = "%d songs in a row could not be played" % self.failures
            _note("the music goes back to the game's own songs: " + self.disabled)

    def render(self, frames, gain):
        need = frames * 4
        with self.lock:
            if self.paused or self.disabled is not None or not self.tracks or self.index < 0:
                return bytes(need)
            parts, have, spins = [], 0, 0
            while have < need and spins < 8:
                if self.stream is None and not self._open():
                    if self.disabled is not None:
                        break
                    self._go(self._pick_next())
                    spins += 1
                    continue
                if not self.buffer:
                    try:
                        chunk = next(self.stream)
                        self.buffer = chunk.tobytes() if hasattr(chunk, "tobytes") else bytes(chunk)
                        if self.buffer:
                            self.failures = 0
                            self.decoded = True
                    except StopIteration:
                        self._go(self._pick_next())
                        spins += 1
                        continue
                    except Exception as error:
                        if self.decoded:                 # some decoders end a song with an error: just the end
                            self.ended_with_error += 1
                            self._go(self._pick_next())
                            spins += 1
                            continue
                        self._failed("stopped: %s" % type(error).__name__)
                        if self.disabled is not None:
                            break
                        self._go(self._pick_next())
                        spins += 1
                        continue
                    if not self.buffer:
                        spins += 1
                        continue
                take = self.buffer[:need - have]
                self.buffer = self.buffer[len(take):]
                parts.append(take)
                have += len(take)
            self.frames += have // 4
        block = b"".join(parts) + bytes(need - have)
        return scale(block, gain)


MUSIC = Music()


# ======================================================================== the MediaPlayer hooks

def _make_create(original):
    def create(self, name, loop, from_assets):
        kind = classify(name)
        try:
            if kind == "music" and MUSIC.can_take_over(self, name):
                self.release()                       # what the original does first
                self.name = name
                self.loop = bool(loop)
                self.pcm = b""
                self.position = 0
                self.prepared = True
                self.error = None
                self._nemo_sound = "ours"
                return None
        except Exception as error:
            S.errors += 1
            _note("taking over the music failed, the game's own music plays: %s: %s" % (type(error).__name__, error))
        self._nemo_sound = kind
        return original(self, name, loop, from_assets)

    create.__wrapped__ = original
    create._nemo_sound = "create"
    return create


def _make_render(original):
    def render(self, frames, generation=None):
        kind = getattr(self, "_nemo_sound", None)
        if kind == "ours":
            with self.state_lock:
                if MUSIC.disabled is not None:
                    self.playing = False         # the song "ends": the game's JukeBox asks for its next one itself
                quiet = (generation is not None and generation != self.generation) or not self.playing
            owner = MUSIC.owner
            quiet = quiet or (owner is not None and owner() is not self)
            if quiet:
                return bytes(frames * 4)
            try:
                return MUSIC.render(frames, S.music_gain)
            except Exception as error:
                S.errors += 1
                if S.errors <= 3:
                    _note("music block failed: %s: %s" % (type(error).__name__, error))
                return bytes(frames * 4)
        block = original(self, frames, generation)
        try:
            if kind == "music":
                gain = S.music_gain
            elif kind == "sting":
                gain = 0.0 if MUSIC.active() else S.sounds_gain
            else:
                gain = S.sounds_gain
            return scale(block, gain)
        except Exception:
            S.errors += 1
            return block

    render.__wrapped__ = original
    render._nemo_sound = "render"
    return render


# ======================================================================== reading the player's own art (nemo.apk)

def parse_xic(data):
    """{name: (page file, x, y, w, h)} from a .xic atlas index (big-endian)."""
    count = struct.unpack_from(">H", data, 0)[0]
    position, out = 2, {}
    for _ in range(count):
        size = data[position]
        name = data[position + 1:position + 1 + size].decode("latin-1")
        position += 1 + size
        size = data[position]
        page = data[position + 1:position + 1 + size].decode("latin-1")
        position += 1 + size
        out[name] = (page,) + struct.unpack_from(">4H", data, position)
        position += 8
    if position != len(data):
        raise ValueError("atlas index has %d bytes left over" % (len(data) - position))
    return out


def parse_fonts(data):
    """[{chars, glyphs: {char: (x, y, w, h, top)}, props: {key: value}}] from fonts.la."""
    position = 0

    def string():
        nonlocal position
        size = struct.unpack_from(">H", data, position)[0]
        value = data[position + 2:position + 2 + size]
        position += 2 + size
        return value
    string(), string(), string()                      # accented letters, their base letters, accent kinds
    _, count = struct.unpack_from(">HH", data, position)
    position += 4
    fonts = []
    for _ in range(count):
        chars = string().decode("utf-8", "replace")
        position += 7
        start = position
        while not all(data[position + 2 * step] == key for step, key in enumerate(range(2, 10))):
            position += 10
            if position + 16 > len(data):
                raise ValueError("font table ends inside a font")
        records = [struct.unpack_from(">5H", data, start + 10 * index) for index in range((position - start) // 10)]
        props = {data[position + 2 * step]: struct.unpack_from("b", data, position + 2 * step + 1)[0]
                 for step in range(8)}
        position += 16
        glyphs = dict(zip(FONT_LETTERS + chars, records))
        fonts.append({"chars": chars, "glyphs": glyphs, "props": props})
    return fonts


def parse_text(data):
    """{key: text} from new__text__<lang>.bin."""
    count = struct.unpack_from(">H", data, 0)[0]
    position, out = 2, {}
    for _ in range(count):
        size = struct.unpack_from(">H", data, position)[0]
        key = data[position + 2:position + 2 + size].decode("utf-8", "replace")
        position += 2 + size
        size = struct.unpack_from(">H", data, position)[0]
        out[key] = data[position + 2:position + 2 + size].decode("utf-8", "replace")
        position += 2 + size
    return out


def _paeth(a, b, c):
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    return b if pb <= pc else c


def decode_png(data):
    """(width, height, RGBA bytes, top row first) for 8-bit, non-interlaced grey/RGB/grey+alpha/RGBA PNGs."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG")
    position, idat, header = 8, [], None
    while position + 8 <= len(data):
        size, kind = struct.unpack_from(">I4s", data, position)
        body = data[position + 8:position + 8 + size]
        position += 12 + size
        if kind == b"IHDR":
            header = struct.unpack(">IIBBBBB", body)
        elif kind == b"IDAT":
            idat.append(body)
        elif kind == b"IEND":
            break
    if header is None:
        raise ValueError("PNG without a header")
    width, height, depth, colour, _, _, interlace = header
    channels = {0: 1, 2: 3, 4: 2, 6: 4}.get(colour)
    if depth != 8 or channels is None or interlace:
        raise ValueError("unsupported PNG (depth %d, colour %d, interlace %d)" % (depth, colour, interlace))
    raw = zlib.decompress(b"".join(idat))
    stride = width * channels
    if len(raw) < (stride + 1) * height:
        raise ValueError("PNG data too short")
    if all(raw[row * (stride + 1)] == 0 for row in range(height)):
        pixels = b"".join(raw[row * (stride + 1) + 1:(row + 1) * (stride + 1)] for row in range(height))
    else:
        out, previous = bytearray(), bytearray(stride)
        for row in range(height):
            kind = raw[row * (stride + 1)]
            line = bytearray(raw[row * (stride + 1) + 1:(row + 1) * (stride + 1)])
            for index in range(stride):
                left = line[index - channels] if index >= channels else 0
                up = previous[index]
                corner = previous[index - channels] if index >= channels else 0
                if kind == 1:
                    line[index] = (line[index] + left) & 255
                elif kind == 2:
                    line[index] = (line[index] + up) & 255
                elif kind == 3:
                    line[index] = (line[index] + ((left + up) >> 1)) & 255
                elif kind == 4:
                    line[index] = (line[index] + _paeth(left, up, corner)) & 255
                elif kind != 0:
                    raise ValueError("bad PNG filter %d" % kind)
            out += line
            previous = line
        pixels = bytes(out)
    if channels == 4:
        return width, height, pixels
    rgba = bytearray(width * height * 4)
    if channels == 2:
        grey, alpha = pixels[0::2], pixels[1::2]
        rgba[0::4] = rgba[1::4] = rgba[2::4] = grey
        rgba[3::4] = alpha
    elif channels == 1:
        rgba[0::4] = rgba[1::4] = rgba[2::4] = pixels
        rgba[3::4] = b"\xff" * (width * height)
    else:
        rgba[0::4], rgba[1::4], rgba[2::4] = pixels[0::3], pixels[1::3], pixels[2::3]
        rgba[3::4] = b"\xff" * (width * height)
    return width, height, bytes(rgba)


def apk_path():
    for name in ("run_client", "audit_apk"):
        root = getattr(sys.modules.get(name), "ROOT", None)
        if root is not None:
            return os.path.join(os.fspath(root), "nemo.apk")
    import desktop_paths
    return os.path.join(os.fspath(desktop_paths.project_root()), "nemo.apk")


class Art:
    """The pieces of the player's own nemo.apk the panel is made of (read only, kept in memory, never written)."""

    def __init__(self, path):
        import zipfile
        with zipfile.ZipFile(path) as apk:
            index = parse_xic(apk.read("assets/-device_640/Game_UI.xic"))
            missing = [name for name in SPRITES if name not in index]
            if missing:
                raise LookupError("the atlas has no %s" % ", ".join(missing))
            self.sprites = {name: index[name] for name in SPRITES}
            self.pages = {}
            for page in sorted({entry[0] for entry in self.sprites.values()}):
                self.pages[page] = decode_png(apk.read("assets/-device_640/" + page))
            fonts = parse_fonts(apk.read("assets/-fonts_640/fonts.la"))
            self.fonts, self.font_pages = {}, {}
            for number in (FONT_TITLE, FONT_BUTTON, FONT_LABEL):
                font = fonts[number]
                if "A" not in font["glyphs"] or "0" not in font["glyphs"]:
                    raise LookupError("font %d has no letters or digits" % number)
                self.fonts[number] = font
                self.font_pages[number] = decode_png(apk.read("assets/-fonts_640/font%d.png" % number))
            try:
                table = parse_text(apk.read("assets/new__text__en.bin"))
            except Exception:
                table = {}
        self.text = {key: (table.get(name) or fallback) for key, (name, fallback) in TEXT_KEYS.items()}


# ======================================================================== our own white symbols (not game art)

ICON_CELL = 64
ICONS = ("note", "play", "pause", "shuffle", "white", "cog")


def _box(px, py, cx, cy, hx, hy, radius=0.0):
    dx, dy = abs(px - cx) - hx + radius, abs(py - cy) - hy + radius
    outside = (max(dx, 0.0) ** 2 + max(dy, 0.0) ** 2) ** 0.5
    return outside + min(max(dx, dy), 0.0) - radius


def _segment(px, py, ax, ay, bx, by, radius):
    vx, vy, wx, wy = bx - ax, by - ay, px - ax, py - ay
    t = max(0.0, min(1.0, (wx * vx + wy * vy) / (vx * vx + vy * vy or 1.0)))
    return ((wx - t * vx) ** 2 + (wy - t * vy) ** 2) ** 0.5 - radius


def _triangle(px, py, points):
    signs, best = set(), 1e9
    for index in range(3):
        ax, ay = points[index]
        bx, by = points[(index + 1) % 3]
        best = min(best, _segment(px, py, ax, ay, bx, by, 0.0))
        signs.add((bx - ax) * (py - ay) - (by - ay) * (px - ax) >= 0)
    return -best if len(signs) == 1 else best


def _shape(name, x, y):
    if name == "note":
        head = ((((x - 24) / 10.5) ** 2 + ((y - 46) / 8.0) ** 2) ** 0.5 - 1.0) * 8.0
        stem = _box(x, y, 32.5, 28, 2.6, 19)
        flag = _segment(x, y, 33, 11, 45, 23, 3.0)
        return min(head, stem, flag)
    if name == "play":
        return _triangle(x, y, ((20, 12), (20, 52), (50, 32))) - 1.5
    if name == "pause":
        return min(_box(x, y, 23, 32, 6, 19, 2), _box(x, y, 41, 32, 6, 19, 2))
    if name == "cog":
        dx, dy = x - 32, y - 32
        radius = (dx * dx + dy * dy) ** 0.5
        turn = math.atan2(dy, dx) % (math.pi / 4) - math.pi / 8        # 8 teeth: fold into one tooth's sector
        tooth = _box(radius * math.cos(turn), radius * math.sin(turn), 21, 0, 6, 5, 1.5)
        return max(min(radius - 18.5, tooth), 7.5 - radius)
    if name == "shuffle":
        return min(_segment(x, y, 9, 44, 20, 44, 3.2), _segment(x, y, 20, 44, 38, 20, 3.2),
                   _segment(x, y, 38, 20, 46, 20, 3.2), _triangle(x, y, ((44, 11), (44, 29), (56, 20))),
                   _segment(x, y, 9, 20, 20, 20, 3.2), _segment(x, y, 20, 20, 38, 44, 3.2),
                   _segment(x, y, 38, 44, 46, 44, 3.2), _triangle(x, y, ((44, 35), (44, 53), (56, 44))))
    return -10.0


def make_icons():
    """(width, height, RGBA bytes): one 64 px cell per symbol: white with a soft dark shadow, plus a white block."""
    cell, count = ICON_CELL, len(ICONS)
    width, height = cell * count, cell
    rgba = bytearray(width * height * 4)
    for slot, name in enumerate(ICONS):
        for y in range(cell):
            for x in range(cell):
                at = (y * width + slot * cell + x) * 4
                if name == "white":
                    rgba[at:at + 4] = b"\xff\xff\xff\xff"
                    continue
                inner = max(0.0, min(1.0, 0.5 - _shape(name, x + 0.5, y + 0.5)))
                shadow = max(0.0, min(1.0, (2.8 - _shape(name, x - 1.0, y - 2.0)) / 3.0)) * 0.55
                alpha = inner + shadow * (1.0 - inner)
                if alpha <= 0.0:
                    continue
                white = inner / alpha
                value = int(round(255 * white))
                rgba[at:at + 4] = bytes((value, value, value, int(round(255 * alpha))))
    return width, height, bytes(rgba)


# ======================================================================== panel layout and input

BUTTON_RECT = (10, 86, 40, 40)
ROW_HEIGHT = 52
PANEL_X, PANEL_WIDTH = 160, 640
SAVES_MODULE = "nemo_local_saves"            # another builder's module (diagnosis/2026-12-10_saves-build, API.md)
PRESENCE_MODULE = "nemo_local_presence"      # the Discord status (diagnosis/2026-12-11_presence-build): its switches
DISCORD_KEYS = ("discord_presence", "discord_show_reef_name")
DISCORD_DEFAULTS = {"discord_presence": True, "discord_show_reef_name": False}
# (control, words, sprite, width); "reefs" only when the saves module has list_slots, play_slot and new_game
GAME_BUTTONS = (("reefs", "Choose a Reef", "button_small_pushed", 142), ("save_now", "Save now", "button_small_green", 102),
                ("load_list", "Load a save...", "button_small_pushed", 134), ("restart", "Restart", "UI_book", 86))
REEF_CALLS = ("list_slots", "play_slot", "new_game")
NAME_CALLS = ("rename_slot",)                         # API 12-11: also new_game(n, name)
DELETE_CALLS = ("delete_slot", "list_deleted", "restore_deleted")
LIST_CALLS = ("list_slots", "list_saves", "list_deleted")
NAME_MAX = 24                                         # the saves module's clean_name() rules (API.md "Reef names")
NAME_PUNCTUATION = " -'!."
START_FRAMES = 3                                      # frames the panel has drawn before the game-start checks
FEW_SECONDS = "This takes a few seconds."           # measured 0.05-1.4 s (2026-12-11_sound-saves-review)
LONG_WAIT = {action: FEW_SECONDS for action in ("save_now", "load_save", "play_slot", "new_game", "delete_slot",
                                                "restore_deleted")}
AFTER_OK = {"rename_slot": "list_slots", "delete_slot": "list_slots", "restore_deleted": "list_slots",
            "list_deleted": "reefs"}               # where OK on the answer goes (default: the main view)
# fix round 2 (joint review G): the name in quotes, short text; straight quotes, the game's font has no curly ones
DELETE_TITLE = "Delete reef"
DELETE_TEXT = 'Delete "%s"? It moves to Deleted reefs.'
DELETE_STYLE = ("Delete", "UI_book", "Cancel", "button_small_green", "no")         # red Delete, green Cancel = default
RESTORE_STYLE = ("Restore", "button_small_green", "Cancel", "button_alpha_layer", None)
NO_EMPTY_SLOT = "Every slot holds a reef. Delete one first, then restore this one."


def _inside(point, rect):
    if point is None:
        return False
    x, y = point
    return rect[0] <= x < rect[0] + rect[2] and rect[1] <= y < rect[1] + rect[3]


def saves_module():
    """The saves module when it is there and says it can work now (available()); else None. Never raises."""
    module = sys.modules.get(SAVES_MODULE)
    if module is None:
        try:
            module = __import__(SAVES_MODULE)
        except Exception:
            return None
    try:
        answer = module.available()
    except Exception:
        return None
    ok = answer[0] if isinstance(answer, (tuple, list)) and answer else answer
    return module if ok else None


def call_saves(module, action, *args):
    """(ok, message, extra) from one saves call; any exception or odd answer becomes a plain (False, message)."""
    try:
        answer = getattr(module, action)(*args)
    except Exception as error:
        return False, "That did not work (%s)." % type(error).__name__, None
    if isinstance(answer, dict):
        listed = next((answer[key] for key in ("slots", "saves", "items") if key in answer), None)
        answer = (answer.get("ok", True), answer.get("message"), listed)
    elif isinstance(answer, list):
        answer = (True, "", list(answer))                 # a plain list of entries
    elif not isinstance(answer, tuple):
        answer = (bool(answer),)
    ok = bool(answer[0]) if answer else False
    message = answer[1] if len(answer) > 1 and answer[1] not in (None, "") else ("Done." if ok else "That did not work.")
    return ok, str(message), (answer[2] if len(answer) > 2 else None)


def _has(module, names):
    return module is not None and all(callable(getattr(module, name, None)) for name in names)


def _stamp_seconds(value):
    """Seconds since 1970 from a number or a stamp text (2026-12-10_21-40-07[_n] or 2026-12-10T21:40:07); else None."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value) if value > 0 else None
    if isinstance(value, str):
        for form in ("%Y-%m-%d_%H-%M-%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S"):
            try:
                return time.mktime(time.strptime(value[:19], form))
            except (ValueError, OverflowError):
                pass
    return None


def _when(value):
    if isinstance(value, str) and _stamp_seconds(value) is not None:
        value = _stamp_seconds(value)
    if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0:
        try:
            return time.strftime("%d %b %Y %H:%M", time.localtime(value)).lstrip("0")
        except Exception:
            return ""
    if hasattr(value, "strftime"):
        try:
            return value.strftime("%d %b %Y %H:%M").lstrip("0")
        except Exception:
            return ""
    return str(value) if value is not None else ""


def _int(value):
    return value if isinstance(value, int) and not isinstance(value, bool) else None


class _Row(tuple):
    """(name, when text, kind text) as before, plus .slot: the reef slot the save belongs to (None = any)."""
    slot = None


def save_entries(raw):
    """[(name, when text, kind text)] newest first, from list_saves()'s list of dicts, tuples or names. With the saves
    API's keys the texts are the module's own words: time_text, then kind_text - label - Level n."""
    entries = []
    for position, item in enumerate(list(raw or [])[:500]):
        slot = None
        if isinstance(item, dict):
            name = next((item[key] for key in ("name", "id", "file") if item.get(key) is not None), None)
            stamp = next((item[key] for key in ("time", "when", "created", "mtime", "timestamp", "stamp")
                          if key in item), None)
            when = item.get("time_text") if isinstance(item.get("time_text"), str) else None
            parts = [item.get("kind_text") or item.get("kind") or item.get("type"), item.get("label"),
                     item.get("reason")]
            parts = [str(part) for part in parts if part]
            if _int(item.get("level")) is not None:
                parts.append("Level %d" % item["level"])
            kind = " - ".join(parts)
            slot = _int(item.get("slot"))
        elif isinstance(item, (tuple, list)) and item:
            name, stamp, kind = (list(item) + [None, ""])[:3]
            when = None
        else:
            name, stamp, kind, when = item, None, "", None
        if name is None:
            continue
        number = _stamp_seconds(stamp)
        entries.append((number, position, name, when or _when(stamp) or str(name), str(kind or ""), slot))
    if entries and all(entry[0] is not None for entry in entries):
        entries.sort(key=lambda entry: (-entry[0], entry[1]))
    rows = []
    for _, _, name, when, kind, slot in entries:
        row = _Row((name, when, kind))
        row.slot = slot
        rows.append(row)
    return rows


def deleted_entries(raw):
    """[{id, name, slot, line}] from list_deleted() (newest first, as the module gives them)."""
    rows = []
    for item in list(raw or [])[:200]:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str):
            continue
        slot = _int(item.get("slot"))
        parts = ["Slot %d" % slot] if slot else []
        when = item.get("time_text") if isinstance(item.get("time_text"), str) else _when(item.get("time"))
        if when:
            parts.append(when)
        if _int(item.get("level")) is not None:
            parts.append("Level %d" % item["level"])
        rows.append({"id": item["id"], "slot": slot, "line": " - ".join(parts),
                     "name": str(item.get("name") or ("Reef %d" % slot if slot else "A reef"))})
    return rows


def presence_module():
    """The Discord status module when it is loaded and has its panel calls; else None. Never raises."""
    module = sys.modules.get(PRESENCE_MODULE)
    return module if _has(module, ("get_settings", "set_setting")) else None


def presence_settings(module):
    """{discord_presence, discord_show_reef_name} as the status module obeys them now; its defaults on any trouble."""
    values = dict(DISCORD_DEFAULTS)
    try:
        answer = module.get_settings()
        for key in DISCORD_KEYS:
            if isinstance(answer.get(key), bool):
                values[key] = answer[key]
    except Exception:
        pass
    return values


def reefs_available(module):
    return _has(module, REEF_CALLS)


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return str(value) if value not in (None, "") else ""
    return format(int(value), ",")


def _played(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return str(value) if value not in (None, "") else ""
    minutes = int(value) // 60
    return "%dm" % minutes if minutes < 60 else "%dh %02dm" % (minutes // 60, minutes % 60)


def _first(item, keys):
    return next((item[key] for key in keys if item.get(key) not in (None, "")), None)


def _text_of(item, key):
    """The saves module's own words for a value (API.md *_text keys), when it gives them."""
    value = item.get(key)
    return value.strip() if isinstance(value, str) and value.strip() else ""


def slot_entries(raw):
    """Up to 3 reef cards from list_slots(): dicts (or None for an empty slot), as display texts."""
    slots = []
    for position, item in enumerate(list(raw or [])[:3]):
        item = item if isinstance(item, dict) else {}
        number = _first(item, ("slot", "number", "index"))
        number = number if isinstance(number, int) and not isinstance(number, bool) else position + 1
        empty = not item or bool(item.get("empty")) or item.get("used") is False
        slots.append({
            "slot": number, "empty": empty, "current": bool(_first(item, ("current", "active", "playing"))),
            "name": str(_first(item, ("name", "reef", "title")) or "Reef %d" % number),
            "level": _number(_first(item, ("level",))), "xp": _number(_first(item, ("xp", "experience"))),
            "algae": _number(_first(item, ("algae", "blobs", "blob"))),
            "sand_dollars": _number(_first(item, ("sand_dollars", "sanddollars", "dollars", "coins"))),
            "pearls": _number(_first(item, ("pearls",))),
            "tracked": _text_of(item, "play_text") or _played(_first(item, ("tracked", "tracked_seconds",
                                                                                "play_seconds", "played"))),
            "saved": _text_of(item, "saved_text") or _when(_first(item, ("saved", "saved_at", "time", "mtime"))),
            "created": _text_of(item, "created_text") or _when(_first(item, ("created", "created_at")))})
    return slots


def name_char_ok(character):
    """A character the reef-name box takes: the saves module's rules (letters of the Latin alphabets, digits, space and
    - ' ! .) and one the panel's font can show."""
    if len(character) != 1:
        return False
    if not ((character.isalpha() and ord(character) < 0x250) or "0" <= character <= "9"
            or character in NAME_PUNCTUATION):
        return False
    painter = G.painter
    art = getattr(painter, "art", None)
    fonts = getattr(art, "fonts", None)
    return character == " " or not fonts or character in fonts[FONT_LABEL]["glyphs"]


def _take_message(module):
    """The saves module's one-time result text (after a load, reef switch, restart or delete), or None."""
    take = getattr(module, "take_message", None)
    if not callable(take):
        return None
    try:
        text = take()
    except Exception:
        return None
    return text.strip() if isinstance(text, str) and text.strip() else None


class Panel:
    def __init__(self):
        self.open = False
        self.dirty = True
        self.revision = 0
        self.pressed = None            # control name taken by the current press
        self.dragging = None           # slider being dragged
        self.strip = None              # the now-playing strip (main view): its rect
        self.strip_hover = None        # when the mouse came onto it (a long name slides while it stays)
        self.strip_now = None          # this frame's strip_state (None: no strip to draw)
        self.captured = set()          # mouse buttons whose press we took
        self.opened = 0
        self.clicks = 0
        self.view = "main"             # main / saves / reefs / deleted / name / pick / confirm / message / wait
        self.saves = None              # the saves module while the panel is open and it can work
        self.presence = None           # the Discord status module while the panel is open (its two switches)
        self.discord = dict(DISCORD_DEFAULTS)
        self.discord_errors = 0
        self.reefs = False             # it also has list_slots / play_slot / new_game
        self.names = False             # ... and names reefs (new_game(n, name), rename_slot) - and keys can be typed
        self.deleting = False          # ... and deletes / restores them
        self.slots = []
        self.save_list = []
        self.active_slot = None        # the slot being played, for greying other slots' saves
        self.deleted = []
        self.page = 0
        self.confirm = None            # (title, text, action, args, view to go back to)
        self.confirm_style = None      # (yes words, yes sprite, no words, no sprite, Enter's button) or None = Yes/No
        self.message = None            # (title, text)
        self.after_ok = None           # where OK on the message goes: None = main, a view, or "list_slots"
        self.queued = None             # {"action", "args", "title", "drawn"}: run at the next frame
        self.entry = None              # the "Name your reef" box: text, selected, slot, purpose, back, refused
        self.pick = None               # Restore: (deleted row, [empty slot numbers]) while asking which slot
        self.from_start = False        # Choose a Reef opened by itself at game start: Back closes the panel
        self.caret_on = True
        self.blink_from = 0.0
        self.keys_taken = 0
        self.held = set()              # keys whose press the panel took (their release is ours too)
        self.start = {"message": False, "slots": False}
        self.game_calls = {}
        self.layout()

    # ---- layout
    def rows_shown(self):
        return 6 + (self.presence is not None) + (self.saves is not None)

    def per_page(self):
        return self.rows_shown() - 1

    def listed(self):
        return self.deleted if self.view == "deleted" else self.save_list

    def layout(self):
        count = self.rows_shown()
        height = 108 + count * ROW_HEIGHT
        x, width = PANEL_X, PANEL_WIDTH
        y = (540 - height) // 2
        self.rect = (x, y, width, height)
        self.rows = [y + 88 + ROW_HEIGHT * index for index in range(count)]
        x0, rows = x + 34, self.rows
        controls = {} if self.view == "wait" else {"close": (x + 14, y + 12, 64, 56)}
        self.track = {}
        self.strip = (x0 - 6, rows[2] + 7, 330, 38) if self.view == "main" else None
        last = rows[-1]
        if self.view == "main":
            controls.update({
                "music_volume": (x0 + 150, rows[0] + 6, 330, 40),
                "sounds_volume": (x0 + 150, rows[1] + 6, 330, 40),
                "previous": (x0 + 334, rows[2] + 4, 44, 44),
                "play": (x0 + 388, rows[2] + 4, 44, 44),
                "next": (x0 + 442, rows[2] + 4, 44, 44),
                "shuffle": (x0 + 516, rows[2] + 4, 52, 44),
                "quiet_in_background": (x0 + 474, rows[3] + 5, 96, 42),
                "experimental_soundtracks": (x0 + 474, rows[4] + 5, 96, 42),
                "hide_small_fish": (x0 + 474, rows[5] + 5, 96, 42)})
            self.track = {"music_volume": (x0 + 165, x0 + 465), "sounds_volume": (x0 + 165, x0 + 465)}
            if self.presence is not None:
                controls["discord_presence"] = (x0 + 168, rows[6] + 5, 86, 42)
                controls["discord_show_reef_name"] = (x0 + 474, rows[6] + 5, 96, 42)
            if self.saves is not None:
                left = x0 + 76
                for name, _, _, width in GAME_BUTTONS:
                    if name != "reefs" or self.reefs:
                        controls[name] = (left, last + 5, width, 42)
                        left += width + 6
        elif self.view == "reefs":
            for index, slot in enumerate(self.slots):
                card = self.card(index)
                if not slot["current"]:
                    controls["reef:%d" % index] = (card[0] + (card[2] - 132) // 2, card[1] + card[3] - 48, 132, 40)
                if not slot["empty"]:
                    if self.names:
                        controls["rename:%d" % index] = (card[0] + 6, card[1] + card[3] - 88, 85, 32)
                    if self.deleting and not slot["current"]:
                        controls["delete:%d" % index] = self.delete_rect(index)
            if self.deleting:
                controls["back"] = (x + width // 2 - 150, last + 5, 140, 42)
                controls["deleted"] = (x + width // 2 + 10, last + 5, 160, 42)
            else:
                controls["back"] = (x + (width - 140) // 2, last + 5, 140, 42)
        elif self.view in ("saves", "deleted"):
            first = self.page * self.per_page()
            kind = "load:%d" if self.view == "saves" else "restore:%d"
            for index in range(min(self.per_page(), max(0, len(self.listed()) - first))):
                controls[kind % (first + index)] = (x0 + 448, rows[index] + 5, 120, 42)
            if len(self.listed()) > self.per_page():
                controls["page_back"] = (x0 + 170, last + 4, 44, 44)
                controls["page_next"] = (x0 + 358, last + 4, 44, 44)
        elif self.view == "name":
            controls["field"] = (x0 + 66, rows[1] + 2, 440, 50)
            controls["ok"] = (x0 + 116, last + 5, 160, 42)
            controls["cancel"] = (x0 + 296, last + 5, 160, 42)
        elif self.view == "pick" and self.pick is not None:
            empties = self.pick[1]
            left = x + (width - (150 * len(empties) + 160)) // 2
            for number in empties:
                controls["pick:%d" % number] = (left, last + 5, 140, 42)
                left += 150
            controls["no"] = (left, last + 5, 160, 42)
        elif self.view == "confirm":
            controls["yes"] = (x0 + 116, last + 5, 160, 42)
            controls["no"] = (x0 + 296, last + 5, 160, 42)
        elif self.view == "message":
            controls["ok"] = (x0 + 206, last + 5, 160, 42)
        self.controls = controls
        self.dirty = True

    def card(self, index):
        x, y, width, height = self.rect
        return (x + 30 + 196 * index, self.rows[0] + 2, 188, self.rows[-1] - self.rows[0] - 8)

    def delete_rect(self, index):
        card = self.card(index)
        return (card[0] + card[2] - 91, card[1] + card[3] - 88, 85, 32)

    def set_view(self, view):
        self.view = view
        self.pressed = self.dragging = None
        self.layout()

    def show_message(self, title, text, after=None):
        self.message = (title, text)
        self.after_ok = after
        self.set_view("message")

    def ask(self, title, text, action, args, back, style=None):
        self.confirm = (title, text, action, args, back)
        self.confirm_style = style
        self.set_view("confirm")

    def control_at(self, point):
        for name, rect in self.controls.items():
            if _inside(point, rect):
                return name
        return None

    def toggle(self):
        self.open = not self.open
        self.pressed = self.dragging = None
        self.queued = None                      # a saves call not started yet is dropped
        self.view = "main"
        self.entry = self.pick = self.after_ok = None
        self.from_start = False
        if self.open:
            self.opened += 1
            try:
                MUSIC.rescan()
            except Exception:
                pass
            self.saves = saves_module()
            self.presence = presence_module()
            if self.presence is not None:
                self.discord = presence_settings(self.presence)
            self.reefs = reefs_available(self.saves)
            self.names = self.reefs and _has(self.saves, NAME_CALLS) and G.keys_ready()
            self.deleting = self.reefs and _has(self.saves, DELETE_CALLS)
        else:
            flush_settings(force=True)
        self.layout()

    def slide(self, name, point):
        if point is None:
            return
        low, high = self.track[name]
        set_setting(name, (point[0] - low) * 100.0 / (high - low))

    # one event each; True = taken (the game does not get it)
    def press(self, button, point, left_or_right):
        if not self.open:
            if left_or_right and _inside(point, BUTTON_RECT):
                self.captured.add(button)
                self.pressed = "note"
                return True
            return False
        self.captured.add(button)
        if not left_or_right:
            return True
        if not _inside(point, self.rect):
            if self.view not in ("wait", "name"):      # a stray click must not throw a typed name away
                self.toggle()
            return True
        name = self.control_at(point)
        self.pressed = name
        if name in self.track:
            self.dragging = name
            self.slide(name, point)
        return True

    def release(self, button, point):
        if button not in self.captured:
            return False
        self.captured.discard(button)
        name, self.pressed = self.pressed, None
        if self.dragging is not None:
            self.dragging = None
            S.settings_dirty_at = time.monotonic() - SAVE_DELAY
            return True
        if name == "note":
            if _inside(point, BUTTON_RECT):
                self.clicks += 1
                self.toggle()
            return True
        if name is None or self.control_at(point) != name:
            return True
        self.clicks += 1
        self.act(name)
        return True

    # ---- keys (taken before the game and every other module sees them; see _on_key)
    def key(self, key, action, mods=0):
        """True = taken. A key whose press was taken has its repeats and release taken too (the view may have
        changed in between, e.g. Enter in the name box opens the confirm)."""
        taken = self.key_now(key, action, mods)
        press, release = getattr(S.glfw, "PRESS", 1), getattr(S.glfw, "RELEASE", 0)
        if action == press:
            if taken:
                self.held.add(key)
        elif key in self.held:
            if action == release:
                self.held.discard(key)
            taken = True
        return taken

    def key_now(self, key, action, mods=0):
        """Closed panel: nothing. Name box: every key. Otherwise Escape (one step back, the panel closes from its
        first view) and Enter on a confirm that has a default button."""
        if not self.open:
            return False
        glfw = S.glfw
        press, repeat = getattr(glfw, "PRESS", 1), getattr(glfw, "REPEAT", 2)
        escape = getattr(glfw, "KEY_ESCAPE", 256)
        enters = (getattr(glfw, "KEY_ENTER", 257), getattr(glfw, "KEY_KP_ENTER", 335))
        if self.view == "name":
            self.keys_taken += 1
            if action in (press, repeat) and key == getattr(glfw, "KEY_BACKSPACE", 259):
                self.backspace()
            elif action == press and key in enters:
                self.act("ok")
            elif action == press and key == escape:
                self.act("cancel")
            return True
        if key == escape:
            self.keys_taken += 1
            if action == press:
                self.escape()
            return True
        if (key in enters and self.view == "confirm" and self.confirm_style and self.confirm_style[4]
                and not mods & getattr(glfw, "MOD_ALT", 4)):
            self.keys_taken += 1
            if action == press:
                self.act(self.confirm_style[4])
            return True
        return False

    def escape(self):
        if self.view == "wait":
            return
        self.act({"message": "ok", "confirm": "no", "name": "cancel", "pick": "no"}.get(self.view, "close"))

    def type_text(self, text):
        entry = self.entry
        if self.view != "name" or entry is None:
            return False
        for character in text:
            if not name_char_ok(character) or (len(entry["text"]) >= NAME_MAX and not entry["selected"]):
                entry["refused"] += 1
                continue
            if entry["selected"]:
                entry["text"], entry["selected"] = "", False
            entry["text"] += character
        self.blink_from = time.monotonic()
        self.dirty = True
        return True

    def backspace(self):
        entry = self.entry
        if entry is not None:
            entry["text"] = "" if entry["selected"] else entry["text"][:-1]
            entry["selected"] = False
            self.blink_from = time.monotonic()
            self.dirty = True

    def open_name(self, slot, purpose, text, back):
        self.entry = {"text": str(text)[:NAME_MAX], "selected": True, "slot": slot, "purpose": purpose, "back": back,
                      "refused": 0}
        self.blink_from = time.monotonic()
        self.set_view("name")

    def commit_name(self):
        entry = self.entry
        name = entry["text"].strip() or "Reef %d" % entry["slot"]
        if entry["purpose"] == "new":
            self.ask("Choose a Reef", 'Start a new reef "%s" in Slot %d?\nYour current reef is saved first.'
                     % (name, entry["slot"]), "new_game", (entry["slot"], name), "reefs")
        else:
            self.queue("rename_slot", (entry["slot"], name), "Rename reef")

    def queue(self, action, args, title):
        self.queued = {"action": action, "args": args, "title": title, "drawn": False}
        self.message = (title, "Please wait..." + ("\n" + LONG_WAIT[action] if action in LONG_WAIT else ""))
        self.set_view("wait")

    def act(self, name):
        if name == "close":
            if self.view == "main" or (self.view == "reefs" and self.from_start):
                self.toggle()
            elif self.view == "confirm" and self.confirm is not None:
                self.set_view(self.confirm[4])
            elif self.view == "name" and self.entry is not None:
                self.set_view(self.entry["back"])
            elif self.view == "message":
                self.act("ok")
            elif self.view == "deleted":
                self.set_view("reefs")
            elif self.view == "pick":
                self.set_view("deleted")
            else:
                self.set_view("main")
        elif name == "previous":
            MUSIC.previous()
        elif name == "next":
            MUSIC.next()
        elif name == "play":
            MUSIC.toggle_pause()
        elif name == "shuffle":
            set_setting("shuffle", not S.settings["shuffle"])
        elif name in ("quiet_in_background", "experimental_soundtracks", "hide_small_fish"):
            set_setting(name, not S.settings[name])
        elif name in DISCORD_KEYS and self.presence is not None:
            if name == "discord_presence" or self.reef_name_usable():           # reef name: greyed, nothing
                value = not self.discord[name]
                try:
                    written = self.presence.set_setting(name, value) is True
                except Exception:
                    written = False
                if not written:
                    self.discord_errors += 1      # it still holds the choice for this session (its set_setting)
                self.discord[name] = value
        elif name == "save_now":
            self.queue("save_now", (), "Save game now")
        elif name == "load_list":
            self.queue("list_saves", (), "Load a save")
        elif name == "reefs":
            self.queue("list_slots", (), "Choose a Reef")
        elif name.startswith("reef:"):
            index = int(name[5:])
            if 0 <= index < len(self.slots) and not self.slots[index]["current"]:
                slot = self.slots[index]
                if slot["empty"] and self.names:
                    self.open_name(slot["slot"], "new", "Reef %d" % slot["slot"], "reefs")
                else:
                    if slot["empty"]:
                        text, action = "Start a new reef in Slot %d?" % slot["slot"], "new_game"
                    else:
                        text, action = "Play Slot %d (%s)?" % (slot["slot"], slot["name"]), "play_slot"
                    self.ask("Choose a Reef", text + "\nYour current reef is saved first.", action, (slot["slot"],),
                             "reefs")
        elif name.startswith("rename:"):
            index = int(name[7:])
            if self.names and 0 <= index < len(self.slots) and not self.slots[index]["empty"]:
                slot = self.slots[index]
                self.open_name(slot["slot"], "rename", slot["name"], "reefs")
        elif name.startswith("delete:"):
            index = int(name[7:])
            if (self.deleting and 0 <= index < len(self.slots) and not self.slots[index]["empty"]
                    and not self.slots[index]["current"]):
                slot = self.slots[index]
                self.ask(DELETE_TITLE, DELETE_TEXT % slot["name"], "delete_slot", (slot["slot"],), "reefs",
                         DELETE_STYLE)
        elif name == "deleted":
            self.queue("list_deleted", (), "Deleted reefs")
        elif name.startswith("restore:"):
            index = int(name[8:])
            if 0 <= index < len(self.deleted):
                row = self.deleted[index]
                empties = [slot["slot"] for slot in self.slots if slot["empty"]]
                if row["slot"] in empties:
                    empties = [row["slot"]]                    # its own slot is free: that one
                if not empties:
                    self.show_message("Restore reef", NO_EMPTY_SLOT, "deleted")
                elif len(empties) == 1:
                    self.ask("Restore reef", "Restore %s into Slot %d?" % (row["name"], empties[0]),
                             "restore_deleted", (row["id"], empties[0]), "deleted", RESTORE_STYLE)
                else:
                    self.pick = (row, empties)
                    self.set_view("pick")
        elif name.startswith("pick:") and self.pick is not None:
            number = int(name[5:])
            if number in self.pick[1]:
                self.queue("restore_deleted", (self.pick[0]["id"], number), "Restore reef")
        elif name == "back":
            if self.from_start:
                self.toggle()
            else:
                self.set_view("main")
        elif name == "restart":
            self.ask("Restart game", "Restart the game now?", "restart_game", (), "main")
        elif name.startswith("load:"):
            index = int(name[5:])
            if 0 <= index < len(self.save_list):
                save, when, kind = self.save_list[index]
                what = when + (" (%s)" % kind if kind else "")
                self.ask("Load a save", "Load the save of %s?\nYour current game is copied first, so you can "
                         "go back." % what, "load_save", (save,), "saves")
        elif name in ("page_back", "page_next"):
            pages = max(1, -(-len(self.listed()) // self.per_page()))
            self.page = (self.page + (1 if name == "page_next" else -1)) % pages
            self.layout()
        elif name == "field" and self.entry is not None:
            self.entry["selected"] = False
        elif name == "ok" and self.view == "name" and self.entry is not None:
            self.commit_name()
        elif name == "cancel" and self.entry is not None:
            self.set_view(self.entry["back"])
        elif name == "yes" and self.confirm is not None:
            title, _, action, args, _ = self.confirm
            self.queue(action, args, title)
        elif name == "no" and self.view == "pick":
            self.set_view("deleted")
        elif name == "no" and self.confirm is not None:
            self.set_view(self.confirm[4])
        elif name == "ok":
            after, self.after_ok = self.after_ok, None
            if after == "list_slots":
                self.queue("list_slots", (), "Choose a Reef")
            elif after in ("reefs", "deleted", "saves"):
                self.set_view(after)
            else:
                self.set_view("main")
        self.dirty = True

    def reef_name_usable(self):
        """SHOW REEF NAME means something only while SHOW ON DISCORD is on and the saves module (where the name
        comes from) is loaded (presence review 12-11)."""
        return bool(self.discord["discord_presence"]) and sys.modules.get(SAVES_MODULE) is not None

    def take_message(self):
        return _take_message(self.saves)

    def at_start(self):
        """Once, a few frames after the panel can draw: the saves module's result of the last load / reef switch /
        restart (take_message), and Choose a Reef by itself when it asks for it (show_slots_at_start). Never raises."""
        try:
            module = saves_module()
            if module is None:
                return False
            text = _take_message(module)
            show = False
            if reefs_available(module) and callable(getattr(module, "show_slots_at_start", None)):
                try:
                    show = module.show_slots_at_start() is True
                except Exception:
                    show = False
            self.start = {"message": bool(text), "slots": show}
            if not text and not show:
                return False
            if not self.open:
                self.toggle()
            if self.saves is None:
                self.saves, self.reefs = module, reefs_available(module)
                self.layout()
            if text:
                self.show_message("Your reef", text, "list_slots" if show else None)
            else:
                self.queue("list_slots", (), "Choose a Reef")
            self.from_start = show
            return True
        except Exception as error:
            _note("game-start check failed: %s" % type(error).__name__)
            return False

    def run_queued(self):
        """At the frame after "Please wait..." was shown: one call to the saves module. Never raises."""
        job = self.queued
        if job is None or not job["drawn"] or not self.open:
            return False
        self.queued = None
        action = job["action"]
        self.game_calls[action] = self.game_calls.get(action, 0) + 1
        try:
            if self.saves is None:
                self.show_message(job["title"], "Saves are not available now.")
                return True
            ok, message, extra = call_saves(self.saves, action, *job["args"])
            if action == "list_slots" and ok:
                self.slots = slot_entries(extra)
                if self.slots:
                    self.set_view("reefs")
                else:
                    self.show_message(job["title"], message if message not in ("", "Done.") else "No reef slots found.")
            elif action == "list_saves" and ok:
                self.save_list = save_entries(extra)
                self.page = 0
                self.active_slot = None
                if self.reefs and any(row.slot is not None for row in self.save_list):
                    found, _, cards = call_saves(self.saves, "list_slots")
                    current = [card["slot"] for card in slot_entries(cards) if card["current"]] if found else []
                    self.active_slot = current[0] if current else None
                if self.save_list:
                    self.set_view("saves")
                else:
                    self.show_message(job["title"], message if message not in ("", "Done.") else "No saves found.")
            elif action == "list_deleted" and ok:
                self.deleted = deleted_entries(extra)
                self.page = 0
                if self.deleted:
                    self.set_view("deleted")
                else:
                    self.show_message(job["title"], message if message not in ("", "Done.") else "No deleted reefs.",
                                      "reefs")
            else:
                note = None if action in LIST_CALLS else self.take_message()
                self.show_message(job["title"], message + ("\n" + note if note and note != message else ""),
                                  AFTER_OK.get(action))
        except Exception as error:
            self.show_message(job["title"], "That did not work (%s)." % type(error).__name__)
        return True

    def strip_state(self, now, window):
        """(name, status, counter, seconds the mouse has been on the strip or None) for the now-playing strip."""
        try:
            point = _logical_point(window)
        except Exception:
            point = None
        if point is None or not _inside(point, self.strip):
            self.strip_hover = None
        elif self.strip_hover is None:
            self.strip_hover = now
        return strip_texts() + (None if self.strip_hover is None else now - self.strip_hover,)

    def move(self, point):
        if self.dragging is None:
            return False
        self.slide(self.dragging, point)
        return True

    def wheel(self, point, steps):
        if not self.open:
            return False
        name = self.control_at(point)
        if name in self.track:
            set_setting(name, S.settings[name] + (5 if steps > 0 else -5))
        elif self.view in ("saves", "deleted") and len(self.listed()) > self.per_page():
            self.act("page_next" if steps < 0 else "page_back")
        return True


PANEL = Panel()


# ======================================================================== drawing (inside the game's GL frame)

class Painter:
    """Textures and display lists in the game's own GL context. Every frame: save state, call lists, restore."""

    def __init__(self, loader):
        self.loader = loader                      # name, restype, *argtypes -> callable
        self.art = None
        self.textures = {}
        self.lists = None
        self.view = None
        self.built_version = None
        self.built_strip = None
        self.strip_rebuilds = 0
        self.frames = 0
        self.frame_seconds_closed = self.frame_seconds_open = 0.0
        self.frames_closed = self.frames_open = 0
        self.worst = 0.0
        self.build_seconds = 0.0
        self.rebuilds = 0
        self.gl_errors = 0
        self.units = 2
        self.sync_wait = 0.0
        self.build_frames = 0
        from collections import deque
        self.recent_open, self.recent_closed = deque(maxlen=600), deque(maxlen=600)
        self.game_errors = 0

    def f(self, name, restype, *argtypes):
        return self.loader(name, restype, *argtypes)

    # ---- set-up, once
    def game_error(self):
        """True when the game's frame left an OpenGL error; it is left in place (same kind) for the game's own check."""
        import ctypes as C
        self.C = C
        code = self.f("glGetError", C.c_uint)()
        if code:
            self.game_errors += 1
            self._error_again(code)
        return bool(code)

    def prepare(self, art, icons):
        """Textures and lists, once. False = not now (the game left an error pending); raises on our own error."""
        import ctypes as C
        U, I, F, P = C.c_uint, C.c_int, C.c_float, C.c_void_p
        if self.game_error():
            return False
        self.art = art
        f = self.f
        value = (I * 1)()
        f("glGetIntegerv", None, U, P)(_GL_MAX_TEXTURE_UNITS, value)
        self.units = max(1, min(8, value[0] or 1))
        f("glPushAttrib", None, U)(_GL_ALL_ATTRIB_BITS)
        f("glPushClientAttrib", None, U)(_GL_CLIENT_ALL)
        try:
            f("glActiveTexture", None, U)(0x84C0)
            f("glPixelStorei", None, U, I)(0x0CF5, 4)     # UNPACK_ALIGNMENT
            f("glPixelStorei", None, U, I)(0x0CF2, 0)     # UNPACK_ROW_LENGTH
            f("glPixelStorei", None, U, I)(0x0CF4, 0)     # UNPACK_SKIP_ROWS
            f("glPixelStorei", None, U, I)(0x0CF3, 0)     # UNPACK_SKIP_PIXELS
            images = dict(("page:" + name, image) for name, image in art.pages.items())
            images.update(("font:%d" % number, image) for number, image in art.font_pages.items())
            images["icons"] = icons
            names = (U * len(images))()
            f("glGenTextures", None, I, P)(len(images), names)
            for slot, (key, (width, height, rgba)) in enumerate(sorted(images.items())):
                texture = names[slot]
                f("glBindTexture", None, U, U)(_GL_TEXTURE_2D, texture)
                for parameter, setting in ((0x2801, 0x2601), (0x2800, 0x2601), (0x2802, 0x812F), (0x2803, 0x812F)):
                    f("glTexParameteri", None, U, U, I)(_GL_TEXTURE_2D, parameter, setting)
                f("glTexImage2D", None, U, I, I, I, I, I, U, U, P)(_GL_TEXTURE_2D, 0, _GL_RGBA, width, height, 0,
                                                                  _GL_RGBA, _GL_UNSIGNED_BYTE, rgba)
                self.textures[key] = (texture, width, height)
        finally:
            f("glPopClientAttrib", None)()
            f("glPopAttrib", None)()
        self.lists = f("glGenLists", U, I)(4)            # 0 set-up, 1 closed, 2 open picture, 3 the song name
        if not self.lists:
            raise RuntimeError("glGenLists gave nothing")
        self._bind()
        error = self.get_error()
        if error:
            self.gl_errors += 1
            for _ in range(8):
                if not self.get_error():
                    break
            raise RuntimeError("setting up the panel produced OpenGL error %#x" % error)
        return True

    # ---- geometry
    def _begin_list(self, number):
        self.f("glNewList", None, self.C.c_uint, self.C.c_uint)(self.lists + number, _GL_COMPILE)

    def _quads(self, batches):
        C = self.C
        f = self.f
        bind = f("glBindTexture", None, C.c_uint, C.c_uint)
        begin, end = f("glBegin", None, C.c_uint), f("glEnd", None)
        color = f("glColor4f", None, C.c_float, C.c_float, C.c_float, C.c_float)
        coord = f("glTexCoord2f", None, C.c_float, C.c_float)
        vertex = f("glVertex2f", None, C.c_float, C.c_float)
        for texture, quads in batches:
            bind(_GL_TEXTURE_2D, texture)
            begin(_GL_QUADS)
            for x0, y0, x1, y1, u0, v0, u1, v1, rgba in quads:
                color(*rgba)
                coord(u0, v0)
                vertex(x0, y0)
                coord(u1, v0)
                vertex(x1, y0)
                coord(u1, v1)
                vertex(x1, y1)
                coord(u0, v1)
                vertex(x0, y1)
            end()

    def build_setup(self, view, logical):
        C, f = self.C, self.f
        U, I, D = C.c_uint, C.c_int, C.c_double
        self._begin_list(0)
        f("glViewport", None, I, I, I, I)(*view)
        for mode in (_GL_TEXTURE, _GL_MODELVIEW, _GL_PROJECTION):         # unit 0 is active (frame())
            f("glMatrixMode", None, U)(mode)
            f("glLoadIdentity", None)()
        f("glOrtho", None, D, D, D, D, D, D)(0.0, float(logical[0]), float(logical[1]), 0.0, -1.0, 1.0)
        for capability in (0x0C11, 0x0B71, 0x0B44, 0x0B50, 0x0BC0, 0x0B60, 0x0B90, 0x0BF2, 0x0B57, 0x0C60, 0x0C61,
                           0x8037, 0x0B20, 0x0B41, 0x8513):
            f("glDisable", None, U)(capability)
        for unit in range(1, self.units):
            f("glActiveTexture", None, U)(0x84C0 + unit)
            f("glDisable", None, U)(_GL_TEXTURE_2D)
        f("glActiveTexture", None, U)(0x84C0)
        f("glEnable", None, U)(_GL_TEXTURE_2D)
        f("glTexEnvi", None, U, U, I)(0x2300, 0x2200, 0x2100)          # MODULATE
        f("glEnable", None, U)(0x0BE2)
        f("glBlendFunc", None, U, U)(0x0302, 0x0303)
        f("glColorMask", None, C.c_ubyte, C.c_ubyte, C.c_ubyte, C.c_ubyte)(1, 1, 1, 1)
        f("glDepthMask", None, C.c_ubyte)(0)
        f("glPolygonMode", None, U, U)(0x0408, 0x1B02)
        f("glEndList", None)()

    def _bind(self):
        """The functions used every frame, looked up once."""
        C, f = self.C, self.f
        U, P = C.c_uint, C.c_void_p
        self.get_error = f("glGetError", U)
        self.get_integer = f("glGetIntegerv", None, U, P)
        self.get_float = f("glGetFloatv", None, U, P)
        self.use_program = f("glUseProgram", None, U)
        self.push_attrib = f("glPushAttrib", None, U)
        self.pop_attrib = f("glPopAttrib", None)
        self.active_texture = f("glActiveTexture", None, U)
        self.matrix_mode = f("glMatrixMode", None, U)
        self.load_matrix = f("glLoadMatrixf", None, P)
        self.call_list = f("glCallList", None, U)
        self.saved = (C.c_float * 48)()
        self.slots = [C.byref(self.saved, slot * 64) for slot in range(3)]
        self.program = (C.c_int * 1)()

    def _save_matrices(self):
        """The three matrices our lists overwrite (no matrix stack is used: the game may have filled one)."""
        get, slots = self.get_float, self.slots
        get(0x0BA7, slots[0])                     # PROJECTION_MATRIX
        get(0x0BA6, slots[1])                     # MODELVIEW_MATRIX
        get(0x0BA8, slots[2])                     # TEXTURE_MATRIX (unit 0)

    def _restore_matrices(self):
        mode, load, slots = self.matrix_mode, self.load_matrix, self.slots
        mode(_GL_PROJECTION)
        load(slots[0])
        mode(_GL_MODELVIEW)
        load(slots[1])
        mode(_GL_TEXTURE)
        load(slots[2])

    def _error_again(self, code):
        f, C = self.f, self.C
        if code == 0x0500:
            f("glEnable", None, C.c_uint)(0)                       # INVALID_ENUM
        elif code == 0x0501:
            f("glLineWidth", None, C.c_float)(-1.0)                # INVALID_VALUE
        elif code == 0x0504:
            f("glPopClientAttrib", None)()                         # STACK_UNDERFLOW (empty client stack)
        else:
            f("glEnd", None)()                                     # INVALID_OPERATION (no glBegin)

    def build_pictures(self):
        start = time.perf_counter()
        closed, opened = picture(self.art, self.textures, False), picture(self.art, self.textures, True)
        for number, batches in ((1, closed), (2, opened)):
            self._begin_list(number)
            self._quads(batches)
            self.f("glEndList", None)()
        self.build_seconds += time.perf_counter() - start
        self.rebuilds += 1

    def build_strip(self, key):
        self._begin_list(3)
        self._quads(strip_picture(self.art, self.textures, key))
        self.f("glEndList", None)()
        self.strip_rebuilds += 1

    # ---- each frame
    def frame(self, view, logical, version):
        start = time.perf_counter()
        pending = self.get_error()              # also waits until the driver has taken the game's frame
        began = time.perf_counter()
        if pending:
            # The game's own error: draw nothing and leave the same kind of error for its check after the swap.
            self.game_errors += 1
            self._error_again(pending)
            return False
        built = False
        if view != self.view:
            self.build_setup(view, logical)
            self.view = view
            built = True
        if version != self.built_version:
            self.build_pictures()
            self.built_version = version
            built = True
        strip = PANEL.strip_now
        key = strip_key(self.art, strip) if strip is not None and PANEL.open and PANEL.strip else None
        if key is not None and key != self.built_strip:
            self.build_strip(key)
            self.built_strip = key
        program = self.program
        self.get_integer(_GL_CURRENT_PROGRAM, program)
        current = program[0]
        if current:
            self.use_program(0)
        self.push_attrib(_GL_ALL_ATTRIB_BITS)
        try:
            self.active_texture(0x84C0)
            self._save_matrices()
            try:
                self.call_list(self.lists)
                self.call_list(self.lists + (2 if PANEL.open else 1))
                if key is not None:
                    self.call_list(self.lists + 3)
            finally:
                self._restore_matrices()
        finally:
            self.pop_attrib()
            if current:
                self.use_program(current)
        error = self.get_error()
        if error:
            self.gl_errors += 1
            for _ in range(8):
                if not self.get_error():
                    break
            raise RuntimeError("drawing produced OpenGL error %#x" % error)
        end = time.perf_counter()
        spent = end - began
        self.frames += 1
        self.sync_wait += began - start
        if built:
            self.build_frames += 1
        elif PANEL.open:
            self.frames_open += 1
            self.frame_seconds_open += spent
            self.recent_open.append(spent)
        else:
            self.frames_closed += 1
            self.frame_seconds_closed += spent
            self.recent_closed.append(spent)
        self.worst = max(self.worst, spent)
        return True


def _sprite_quad(art, textures, name, rect, colour=(1, 1, 1, 1), flip=False, source=None):
    page, sx, sy, sw, sh = art.sprites[name]
    texture, width, height = textures["page:" + page]
    if source is not None:
        sx, sy, sw, sh = sx + source[0], sy + source[1], source[2], source[3]
    u0, v0, u1, v1 = sx / width, sy / height, (sx + sw) / width, (sy + sh) / height
    if flip:
        u0, u1 = u1, u0
    x, y, w, h = rect
    return texture, (x, y, x + w, y + h, u0, v0, u1, v1, colour)


def _nine(art, textures, name, rect, border, scale, colour=(1, 1, 1, 1)):
    """A sprite stretched into rect keeping its corners (border px of the source, drawn at scale)."""
    page, sx, sy, sw, sh = art.sprites[name]
    b = min(border, sw // 2 - 1, sh // 2 - 1)
    d = b * scale
    x, y, w, h = rect
    xs = ((0, b, x, d), (b, sw - 2 * b, x + d, w - 2 * d), (sw - b, b, x + w - d, d))
    ys = ((0, b, y, d), (b, sh - 2 * b, y + d, h - 2 * d), (sh - b, b, y + h - d, d))
    out = []
    for sx0, sw0, dx, dw in xs:
        for sy0, sh0, dy, dh in ys:
            if dw > 0 and dh > 0:
                out.append(_sprite_quad(art, textures, name, (dx, dy, dw, dh), colour, source=(sx0, sy0, sw0, sh0)))
    return out


def _three(art, textures, name, rect, cap, scale, colour=(1, 1, 1, 1)):
    """A sprite stretched sideways keeping its two ends."""
    page, sx, sy, sw, sh = art.sprites[name]
    c = min(cap, sw // 2 - 1)
    d = c * scale
    x, y, w, h = rect
    return [_sprite_quad(art, textures, name, (dx, y, dw, h), colour, source=(s0, 0, s1, sh))
            for s0, s1, dx, dw in ((0, c, x, d), (c, sw - 2 * c, x + d, w - 2 * d), (sw - c, c, x + w - d, d))
            if dw > 0]


def _icon(textures, name, rect, colour=(1, 1, 1, 1)):
    texture, width, height = textures["icons"]
    slot = ICONS.index(name)
    u0, u1 = slot * ICON_CELL / width, (slot + 1) * ICON_CELL / width
    if name == "white":
        u0, u1 = (slot * ICON_CELL + 8) / width, (slot * ICON_CELL + 56) / width
    x, y, w, h = rect
    return texture, (x, y, x + w, y + h, u0, 0.0, u1, 1.0, colour)


def _supported(font, text):
    return "".join(character if (character in font["glyphs"] or character == " ") else "" for character in text)


def text_width(art, number, text, scale):
    font = art.fonts[number]
    width = 0.0
    for character in _supported(font, text):
        if character == " ":
            width += max(4, font["props"].get(8, 8)) * scale
        else:
            width += (font["glyphs"][character][2] + font["props"].get(2, 0)) * scale
    return width


def fit_text(art, number, text, scale, room):
    text = _supported(art.fonts[number], text)
    if text_width(art, number, text, scale) <= room:
        return text
    while text and text_width(art, number, text + "...", scale) > room:
        text = text[:-1]
    return text.rstrip() + "..."


def _text(art, textures, number, text, x, y, scale, align="left", colour=(1, 1, 1, 1)):
    """Glyph quads; y is the vertical middle of the line."""
    font = art.fonts[number]
    texture, width, height = textures["font:%d" % number]
    text = _supported(font, text)
    total = text_width(art, number, text, scale)
    if align == "center":
        x -= total / 2.0
    elif align == "right":
        x -= total
    top = y - font["props"].get(4, 20) * scale / 2.0
    out = []
    for character in text:
        if character == " ":
            x += max(4, font["props"].get(8, 8)) * scale
            continue
        gx, gy, gw, gh, offset = font["glyphs"][character]
        out.append((texture, (x, top + offset * scale, x + gw * scale, top + (offset + gh) * scale,
                              gx / width, gy / height, (gx + gw) / width, (gy + gh) / height, colour)))
        x += (gw + font["props"].get(2, 0)) * scale
    return out


BROWN = (0.42, 0.22, 0.06, 1.0)
LIGHT_BROWN = (0.55, 0.35, 0.15, 1.0)


def wrap_text(art, number, text, scale, room, most=8):
    """Lines of text that fit room (words kept whole; a word too long is cut with '...'; a newline starts a line)."""
    lines = []
    for paragraph in str(text).split("\n"):
        line = ""
        for word in paragraph.split():
            trial = (line + " " + word).strip()
            if line and text_width(art, number, trial, scale) > room:
                lines.append(line)
                line = word
            else:
                line = trial
        if line:
            lines.append(line)
    if len(lines) > most:
        lines = lines[:most]
        lines[-1] += " ..."
    return [fit_text(art, number, line, scale, room) for line in lines]


def _button(art, textures, sprite, rect, words, scale=0.6, colour=(1, 1, 1, 1)):
    """One of the game's glossy buttons, stretched sideways only, with white text."""
    x, y, w, h = rect
    page, sx, sy, sw, sh = art.sprites[sprite]
    out = _three(art, textures, sprite, rect, int(sw * 0.36), h / float(sh), colour)
    size = min(scale, (w - 22) / max(1.0, text_width(art, FONT_BUTTON, words, 1.0)))
    out.extend(_text(art, textures, FONT_BUTTON, words, x + w / 2.0, y + h / 2.0 - 1, size, "center", colour))
    return out


def _ring(art, textures, rect):
    """A yellow glossy ring round a button: the default one (drawn under it)."""
    x, y, w, h = rect
    page, sx, sy, sw, sh = art.sprites["button_alpha_layer"]
    ring = (x - 6, y - 6, w + 12, h + 12)
    return _three(art, textures, "button_alpha_layer", ring, int(sw * 0.36), ring[3] / float(sh), YELLOW)


TITLES = {"saves": "Load a save", "reefs": "Choose a Reef", "deleted": "Deleted reefs", "name": "Name your reef"}


def picture(art, textures, opened):
    """[(texture, [quad, ...]), ...] in drawing order, for the closed (button only) or open picture."""
    items = []
    add, extend = items.append, items.extend
    # the cog button (also under the dimmed screen when open)
    add(_sprite_quad(art, textures, "button_dark_blue", BUTTON_RECT))
    add(_icon(textures, "cog", (BUTTON_RECT[0] + 6, BUTTON_RECT[1] + 5, 28, 28)))
    if opened:
        add(_icon(textures, "white", (0, 0, 960, 540), (0, 0, 0, 0.5)))
        px, py, pw, ph = PANEL.rect
        extend(_nine(art, textures, "table_bg", PANEL.rect, 26, 0.8))
        extend(_nine(art, textures, "dark_bg", (px + 10, py + 9, pw - 20, 62), 22, 0.6))
        add(_sprite_quad(art, textures, "table_stripe", (px + 12, py + 69, pw - 24, 8), source=(0, 6, 24, 8)))
        extend(_nine(art, textures, "bg_table", (px + 18, py + 79, pw - 36, ph - 96), 20, 0.8))
        controls = PANEL.controls
        if "close" in controls:
            add(_sprite_quad(art, textures, "UI_closebutton_menu", controls["close"]))
        view = PANEL.view
        if view == "main":
            title = art.text["title"]
        elif view in TITLES:
            title = TITLES[view]
        elif view == "confirm" and PANEL.confirm is not None:
            title = PANEL.confirm[0]
        elif view == "pick":
            title = "Restore reef"
        else:
            title = PANEL.message[0] if PANEL.message else art.text["title"]
        extend(_text(art, textures, FONT_TITLE, fit_text(art, FONT_TITLE, title, 0.66, pw - 200), px + pw / 2.0,
                     py + 40, 0.66, "center"))
        if view == "main":
            _main_rows(art, textures, items)
        elif view in ("saves", "deleted"):
            _save_rows(art, textures, items)
        elif view == "reefs":
            _reef_cards(art, textures, items)
        elif view == "name":
            _name_box(art, textures, items)
        else:
            rows = PANEL.rows
            if view == "confirm" and PANEL.confirm:
                text = PANEL.confirm[1]
            elif view == "pick" and PANEL.pick:
                text = "Restore %s into which empty slot?" % PANEL.pick[0]["name"]
            else:
                text = PANEL.message[1] if PANEL.message else ""
            lines = wrap_text(art, FONT_LABEL, text, 0.66, pw - 90)
            top, bottom = rows[0], rows[-1] if view != "wait" else rows[-1] + ROW_HEIGHT
            step = 30
            first = (top + bottom) / 2.0 - step * (len(lines) - 1) / 2.0
            for index, line in enumerate(lines):
                extend(_text(art, textures, FONT_LABEL, line, px + pw / 2.0, first + step * index, 0.66, "center",
                             BROWN))
            if view == "confirm":
                yes, yes_sprite, no, no_sprite, default = PANEL.confirm_style or (
                    art.text["yes"], "button_small_green", art.text["no"], "UI_book", None)
                if default in controls:            # the button Enter means: a yellow ring and a hint above
                    extend(_ring(art, textures, controls[default]))
                    words = "Enter or Escape = " + (no if default == "no" else yes)
                    extend(_text(art, textures, FONT_LABEL, words, px + pw / 2.0, rows[-1] - 12, 0.5, "center",
                                 LIGHT_BROWN))
                extend(_button(art, textures, yes_sprite, controls["yes"], yes))
                extend(_button(art, textures, no_sprite, controls["no"], no))
            elif view == "pick":
                for name, rect in controls.items():
                    if name.startswith("pick:"):
                        extend(_button(art, textures, "button_small_green", rect, "Slot " + name[5:]))
                extend(_button(art, textures, "button_alpha_layer", controls["no"], "Cancel"))
            elif view == "message":
                extend(_button(art, textures, "button_small_green", controls["ok"], art.text["ok"]))
    # one batch per run of the same texture, order kept
    batches = []
    for texture, quad in items:
        if batches and batches[-1][0] == texture:
            batches[-1][1].append(quad)
        else:
            batches.append((texture, [quad]))
    return batches


def _separators(art, textures, items, count):
    px, py, pw, ph = PANEL.rect
    for index in range(1, count):
        items.append(_sprite_quad(art, textures, "stripe_horizontal_down", (px + 28, PANEL.rows[index] - 1, pw - 56, 3)))


def _main_rows(art, textures, items):
    add, extend = items.append, items.extend
    px, py, pw, ph = PANEL.rect
    x0, rows, controls = px + 34, PANEL.rows, PANEL.controls
    _separators(art, textures, items, len(rows))
    label = 0.68
    # MUSIC / SOUNDS sliders
    for row, key, word in ((0, "music_volume", art.text["music"]), (1, "sounds_volume", art.text["sounds"])):
        middle = rows[row] + ROW_HEIGHT / 2.0
        extend(_text(art, textures, FONT_LABEL, word, x0, middle, label, colour=BROWN))
        low, high = PANEL.track[key]
        value = S.settings[key]
        extend(_three(art, textures, "build_bar", (low - 15, middle - 15, high - low + 30, 30), 20, 0.75))
        knob = low + (high - low) * value / 100.0
        if knob - low > 1:
            add(_sprite_quad(art, textures, "greenbar", (low - 8, middle - 10, knob - low + 8, 20),
                             source=(3, 4, 25, 31)))
        add(_sprite_quad(art, textures, "UI_currency_pearl", (knob - 16, middle - 19, 32, 37)))
        extend(_text(art, textures, FONT_LABEL, str(value), x0 + 570, middle, label, "right", BROWN))
    # the music player: the now-playing strip (its song name is list 3, see strip_picture) and the buttons
    sx, sy, sw, sh = PANEL.strip
    extend(_nine(art, textures, "dark_bg", PANEL.strip, 22, 0.5))
    add(_icon(textures, "note", (sx + 5, sy + (sh - 26) / 2.0, 26, 26)))
    counter = strip_texts()[2]
    if counter:
        extend(_text(art, textures, FONT_BUTTON, counter, sx + sw - 10, sy + sh / 2.0, STRIP_SMALL, "right", PALE))
    add(_sprite_quad(art, textures, "button_small_yellow", controls["previous"], flip=True))
    add(_sprite_quad(art, textures, "button_small_green", controls["play"]))
    cx, cy, cw, ch = controls["play"]
    add(_icon(textures, "play" if MUSIC.paused else "pause", (cx + 8, cy + 7, cw - 16, ch - 16)))
    add(_sprite_quad(art, textures, "button_small_yellow", controls["next"]))
    shuffle = S.settings["shuffle"]
    add(_sprite_quad(art, textures, "button_dark_blue" if shuffle else "button_alpha_layer", controls["shuffle"]))
    sx, sy, sw, sh = controls["shuffle"]
    add(_icon(textures, "shuffle", (sx + 9, sy + 6, sw - 18, sh - 14), (1, 1, 1, 1 if shuffle else 0.6)))
    # three switches in the game's ON / OFF style
    for row, key, words in ((3, "quiet_in_background", "QUIETER IN BACKGROUND"),
                            (4, "experimental_soundtracks", "EXPERIMENTAL SOUNDTRACKS"),
                            (5, "hide_small_fish", "HIDE SMALL FISH WHEN ZOOMED OUT")):
        middle = rows[row] + ROW_HEIGHT / 2.0
        extend(_text(art, textures, FONT_LABEL, fit_text(art, FONT_LABEL, words, 0.6, 450), x0, middle, 0.6,
                     colour=BROWN))
        on = S.settings[key]
        extend(_button(art, textures, "button_small_green" if on else "UI_book", controls[key],
                       art.text["on"] if on else art.text["off"], 0.62))
    # the Discord status's two switches (only when that module is loaded)
    if "discord_presence" in controls:
        middle = rows[6] + ROW_HEIGHT / 2.0
        shown = PANEL.discord["discord_presence"]
        usable = PANEL.reef_name_usable()
        extend(_text(art, textures, FONT_LABEL, fit_text(art, FONT_LABEL, "SHOW ON DISCORD", 0.6, 160), x0, middle, 0.6,
                     colour=BROWN))
        extend(_button(art, textures, "button_small_green" if shown else "UI_book", controls["discord_presence"],
                       art.text["on"] if shown else art.text["off"], 0.62))
        extend(_text(art, textures, FONT_LABEL, fit_text(art, FONT_LABEL, "SHOW REEF NAME", 0.6, 166), x0 + 296,
                     middle, 0.6, colour=BROWN if usable else GREYED))
        named = PANEL.discord["discord_show_reef_name"]
        if not usable:                             # greyed: Discord status off, or no saves module to name the reef
            extend(_button(art, textures, "button_alpha_layer", controls["discord_show_reef_name"],
                           art.text["on"] if named else art.text["off"], 0.62, (1, 1, 1, 0.45)))
        else:
            extend(_button(art, textures, "button_small_green" if named else "UI_book",
                           controls["discord_show_reef_name"], art.text["on"] if named else art.text["off"], 0.62))
    # the game: save, load, restart (only when the saves module is there and can work)
    if PANEL.saves is not None and len(rows) > 6:
        middle = rows[-1] + ROW_HEIGHT / 2.0
        extend(_text(art, textures, FONT_LABEL, "GAME", x0, middle, label, colour=BROWN))
        for name, words, sprite, _ in GAME_BUTTONS:
            if name in controls:
                extend(_button(art, textures, sprite, controls[name], words, 0.56))


WHITE, YELLOW, PALE = (1, 1, 1, 1), (1.0, 0.86, 0.25, 1.0), (0.78, 0.9, 1.0, 1.0)
STRIP_NAME, STRIP_SMALL = 0.5, 0.4   # text sizes in the now-playing strip
STRIP_WAIT, STRIP_SPEED, STRIP_GAP = 0.6, 30.0, 48.0   # a long name: still for 0.6 s, then slides 30 px/s, 48 px gap


def strip_texts():
    """(song name, status or None, "2/4" or "") shown in the now-playing strip."""
    name = MUSIC.current_name() or "No songs found"
    status = None
    if MUSIC.disabled is not None:
        status = "game's own songs"
    elif MUSIC.paused:
        status = "paused"
    elif MUSIC.taken_over and not MUSIC.game_music_on():
        status = "music is OFF in the game"
    count, index = len(MUSIC.tracks), MUSIC.index
    return name, status, ("%d/%d" % (index + 1, count) if 0 <= index < count else "")


def _strip_scale(status):
    return STRIP_NAME - (0.06 if status else 0.0)


def _strip_room(art, counter):
    """(left, right) of the song name inside the strip."""
    sx, sy, sw, sh = PANEL.strip
    right = sx + sw - 12
    if counter:
        right -= text_width(art, FONT_BUTTON, counter, STRIP_SMALL) + 8
    return sx + 36, right


def strip_key(art, state):
    """What list 3 shows: name, status, counter, slide offset in whole px (None = still, a long name ends in ...)."""
    name, status, counter, seconds = state
    left, right = _strip_room(art, counter)
    offset = None
    if seconds is not None and seconds >= STRIP_WAIT:
        width = text_width(art, FONT_BUTTON, _supported(art.fonts[FONT_BUTTON], name), _strip_scale(status))
        if width > right - left:
            offset = int(((seconds - STRIP_WAIT) * STRIP_SPEED) % (width + STRIP_GAP))
    return name, status, counter, offset, PANEL.strip


def _clip(items, left, right):
    """Glyph quads cut to left..right (texture coordinates cut in step)."""
    out = []
    for texture, (x0, y0, x1, y1, u0, v0, u1, v1, colour) in items:
        if x1 <= left or x0 >= right:
            continue
        a, b = max(x0, left), min(x1, right)
        span = (x1 - x0) or 1.0
        out.append((texture, (a, y0, b, y1, u0 + (u1 - u0) * (a - x0) / span, v0, u0 + (u1 - u0) * (b - x0) / span,
                              v1, colour)))
    return out


def strip_picture(art, textures, key):
    """Batches of the song name (and a status line) in the strip: short names whole, a long one ending in ... or,
    while the mouse is on it, sliding round inside the strip."""
    name, status, counter, offset, rect = key
    sx, sy, sw, sh = rect
    left, right = _strip_room(art, counter)
    middle = sy + sh / 2.0 - (7 if status else 0)
    scale = _strip_scale(status)
    if offset is None:
        items = _text(art, textures, FONT_BUTTON, fit_text(art, FONT_BUTTON, name, scale, right - left), left, middle,
                      scale, colour=WHITE)
    else:
        width = text_width(art, FONT_BUTTON, _supported(art.fonts[FONT_BUTTON], name), scale)
        items = _clip(_text(art, textures, FONT_BUTTON, name, left - offset, middle, scale, colour=WHITE) +
                      _text(art, textures, FONT_BUTTON, name, left - offset + width + STRIP_GAP, middle, scale,
                            colour=WHITE), left, right)
    if status:
        items += _text(art, textures, FONT_BUTTON, fit_text(art, FONT_BUTTON, status, STRIP_SMALL, right - left), left,
                       middle + 16, STRIP_SMALL, colour=PALE)
    batches = []
    for texture, quad in items:
        if batches and batches[-1][0] == texture:
            batches[-1][1].append(quad)
        else:
            batches.append((texture, [quad]))
    return batches
GREYED, LIGHT_GREYED = (0.45, 0.42, 0.38, 0.75), (0.5, 0.47, 0.43, 0.6)
INK, SELECTED = (0.25, 0.12, 0.03, 1.0), (0.45, 0.68, 1.0, 0.55)


def _reef_cards(art, textures, items):
    """Choose a Reef: one blue card per slot, the game's currency icons, green Play / New Game, Rename and Delete."""
    add, extend = items.append, items.extend
    controls = PANEL.controls
    for index, slot in enumerate(PANEL.slots):
        x, y, w, h = PANEL.card(index)
        extend(_nine(art, textures, "dark_bg", (x, y, w, h), 22, 0.6))
        middle, room = x + w / 2.0, w - 14
        extend(_text(art, textures, FONT_BUTTON, "Slot %d" % slot["slot"], middle, y + 16, 0.4, "center", PALE))
        if slot["empty"]:
            extend(_text(art, textures, FONT_TITLE, "Empty Slot", middle, y + 96, 0.42, "center"))
            extend(_text(art, textures, FONT_BUTTON, "Start a new reef", middle, y + 128, 0.44, "center"))
        else:
            extend(_text(art, textures, FONT_TITLE, fit_text(art, FONT_TITLE, slot["name"], 0.4, room), middle, y + 40,
                         0.4, "center"))
            line = "  ".join(part for part in ("Level " + slot["level"] if slot["level"] else "",
                                               "XP " + slot["xp"] if slot["xp"] else "") if part)
            extend(_text(art, textures, FONT_BUTTON, fit_text(art, FONT_BUTTON, line, 0.42, room), middle, y + 64,
                         0.42, "center"))
            for row, (key, icon, words) in enumerate((("algae", "UI_currency_blob", "Algae"),
                                                       ("sand_dollars", "UI_currency_coin", "Sand Dollars"),
                                                       ("pearls", "UI_currency_pearl", "Pearls"))):
                top = y + 78 + 24 * row
                add(_sprite_quad(art, textures, icon, (x + 12, top, 20, 22)))
                extend(_text(art, textures, FONT_BUTTON, words, x + 38, top + 11, 0.38, colour=PALE))
                extend(_text(art, textures, FONT_BUTTON, slot[key] or "-", x + w - 12, top + 11, 0.4, "right"))
            for row, (label, key) in enumerate((("Tracked", "tracked"), ("Saved", "saved"), ("Created", "created"))):
                if slot[key]:
                    extend(_text(art, textures, FONT_BUTTON,
                                 fit_text(art, FONT_BUTTON, "%s: %s" % (label, slot[key]), 0.34, room),
                                 middle, y + 160 + 17 * row, 0.34, "center", PALE))
        name = "reef:%d" % index
        if name in controls:
            extend(_button(art, textures, "button_small_green", controls[name],
                           "New Game" if slot["empty"] else "Play", 0.6))
        elif slot["current"]:
            extend(_text(art, textures, FONT_BUTTON, "Playing now", middle, y + h - 36, 0.46, "center", YELLOW))
            if PANEL.deleting:
                extend(_text(art, textures, FONT_BUTTON, "Switch reefs to delete it", middle, y + h - 15, 0.32,
                             "center", PALE))
        if "rename:%d" % index in controls:
            extend(_button(art, textures, "button_small_pushed", controls["rename:%d" % index], "Rename", 0.46))
        if "delete:%d" % index in controls:
            extend(_button(art, textures, "UI_book", controls["delete:%d" % index], "Delete", 0.46))
        elif PANEL.deleting and slot["current"] and not slot["empty"]:
            extend(_button(art, textures, "button_alpha_layer", PANEL.delete_rect(index), "Delete", 0.46,
                           (1, 1, 1, 0.45)))                       # shown, not clickable: the reef being played
    extend(_button(art, textures, "button_small_green", controls["back"], art.text["back"], 0.6))
    if "deleted" in controls:
        extend(_button(art, textures, "button_small_pushed", controls["deleted"], "Deleted reefs", 0.56))


def _save_rows(art, textures, items):
    """Load a save (rows of list_saves) or Deleted reefs (rows of list_deleted): two lines and a green button each."""
    add, extend = items.append, items.extend
    px, py, pw, ph = PANEL.rect
    x0, rows, controls = px + 34, PANEL.rows, PANEL.controls
    per_page = PANEL.per_page()
    first = PANEL.page * per_page
    listed = PANEL.listed()
    shown = listed[first:first + per_page]
    deleted = PANEL.view == "deleted"
    _separators(art, textures, items, len(shown) + 1 if len(shown) < len(rows) else len(rows))
    for index, row in enumerate(shown):
        middle = rows[index] + ROW_HEIGHT / 2.0
        if deleted:
            top, second, other = row["name"], row["line"], False
        else:
            _, top, second = row
            other = PANEL.active_slot is not None and row.slot is not None and row.slot != PANEL.active_slot
        colour, light = (GREYED, LIGHT_GREYED) if other else (BROWN, LIGHT_BROWN)
        if second:
            extend(_text(art, textures, FONT_LABEL, fit_text(art, FONT_LABEL, top, 0.62, 430), x0, middle - 9, 0.62,
                         colour=colour))
            extend(_text(art, textures, FONT_LABEL, fit_text(art, FONT_LABEL, second, 0.5, 430), x0, middle + 13, 0.5,
                         colour=light))
        else:
            extend(_text(art, textures, FONT_LABEL, fit_text(art, FONT_LABEL, top, 0.66, 430), x0, middle, 0.66,
                         colour=colour))
        name = ("restore:%d" if deleted else "load:%d") % (first + index)
        extend(_button(art, textures, "button_alpha_layer" if other else "button_small_green", controls[name],
                       "Restore" if deleted else "Load", 0.6))
    if "page_back" in controls:
        middle = rows[-1] + ROW_HEIGHT / 2.0
        pages = max(1, -(-len(listed) // per_page))
        add(_sprite_quad(art, textures, "button_small_yellow", controls["page_back"], flip=True))
        add(_sprite_quad(art, textures, "button_small_yellow", controls["page_next"]))
        extend(_text(art, textures, FONT_LABEL, "Page %d of %d" % (PANEL.page + 1, pages), x0 + 286, middle, 0.6,
                     "center", BROWN))


def _name_box(art, textures, items):
    """Name your reef: the game's text field, the typed name, a blinking caret, green OK and grey Cancel."""
    add, extend = items.append, items.extend
    entry = PANEL.entry or {"text": "", "selected": False, "slot": 0, "purpose": "new"}
    px, py, pw, ph = PANEL.rect
    rows, controls = PANEL.rows, PANEL.controls
    lead = ("A name for your new reef in Slot %d:" if entry["purpose"] == "new" else
            "A new name for the reef in Slot %d:") % entry["slot"]
    extend(_text(art, textures, FONT_LABEL, lead, px + pw / 2.0, rows[0] + 24, 0.64, "center", BROWN))
    fx, fy, fw, fh = controls["field"]
    extend(_nine(art, textures, "bg_textfield", controls["field"], 12, 1.0))
    scale = 0.72
    shown = entry["text"]
    while shown and text_width(art, FONT_LABEL, shown, scale) > fw - 34:
        shown = shown[1:]                           # a long name scrolls: its end stays in view
    width = text_width(art, FONT_LABEL, shown, scale)
    left, middle = fx + 14, fy + fh / 2.0
    if entry["selected"] and shown:
        add(_icon(textures, "white", (left - 3, fy + 9, width + 6, fh - 18), SELECTED))
    extend(_text(art, textures, FONT_LABEL, shown, left, middle, scale, colour=INK))
    if PANEL.caret_on and not entry["selected"]:
        add(_icon(textures, "white", (left + width + 2, fy + 10, 2.5, fh - 20), INK))
    extend(_text(art, textures, FONT_LABEL, "Up to %d letters, numbers, spaces and  - ' ! ." % NAME_MAX,
                 px + pw / 2.0, rows[2] + 22, 0.5, "center", LIGHT_BROWN))
    extend(_text(art, textures, FONT_LABEL, 'Empty means "Reef %d".  Enter = OK, Escape = Cancel.' % entry["slot"],
                 px + pw / 2.0, rows[3] + 4, 0.5, "center", LIGHT_BROWN))
    extend(_button(art, textures, "button_small_green", controls["ok"], art.text["ok"]))
    extend(_button(art, textures, "button_alpha_layer", controls["cancel"], "Cancel"))


# ======================================================================== glue: frame, input, keys

class _Glue:
    def __init__(self):
        self.painter = None
        self.art_problem = None
        self.draw_ok = True
        self.window = None
        self.loader_cache = {}
        self.callback_errors = 0
        self.seen_version = None
        self.focus_attr = None
        self.focus_previous = None
        self.reader = None
        self.view_size = self.view = None
        self.ready = None
        self.read_seconds = None
        self.char_previous = self.char_callback = None
        self.char_hooked = False
        self.start_frames = 0
        self.start_done = False

    def keys_ready(self):
        """Typed text can reach the name box: the key guard sits on the window's key callback and we have its chars."""
        return bool(S.key_hooked and self.char_hooked)


G = _Glue()


def _read_art(path):
    """Off the game's thread: the atlas pages, fonts and text of the player's nemo.apk, and our symbols."""
    try:
        start = time.perf_counter()
        ready = (Art(path), make_icons())
        G.read_seconds = time.perf_counter() - start
        G.ready = ready
    except BaseException as error:
        G.ready = error


def _gl_loader(name, restype, *argtypes):
    import ctypes
    key = (name, restype, argtypes)
    function = G.loader_cache.get(key)
    if function is None:
        address = S.glfw.get_proc_address(name)
        if not address:
            raise RuntimeError("OpenGL entry point unavailable: %s" % name)
        maker = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)
        function = maker(restype, *argtypes)(address)
        G.loader_cache[key] = function
    return function


def _logical_point(window):
    import display_layout
    glfw = S.glfw
    x, y = glfw.get_cursor_pos(window)
    return display_layout.pointer_position(x, y, *glfw.get_window_size(window), *glfw.get_framebuffer_size(window),
                                           S.logical[0], S.logical[1], clamp=False)


def _view(window):
    size = tuple(S.glfw.get_framebuffer_size(window))
    if size != G.view_size:
        import display_layout
        G.view = tuple(display_layout.content_rect(size[0], size[1], S.logical[0], S.logical[1]))
        G.view_size = size
    return G.view


def _hook_focus(window):
    G.window = window
    glfw = S.glfw
    setter = getattr(glfw, "set_window_focus_callback", None)
    if callable(setter):
        def focus(win, focused):
            try:
                set_focused(focused)
            except Exception:
                pass
            if callable(G.focus_previous):
                return G.focus_previous(win, focused)      # a callback someone set before us keeps working
        G.focus_callback = focus
        G.focus_previous = setter(window, focus)
        S.focus_hooked = True
    else:
        G.focus_attr = getattr(glfw, "FOCUSED", None)


def _hook_char(window):
    """Typed characters for the name box (the game itself sets no char callback; one set before us keeps working)."""
    setter = getattr(S.glfw, "set_char_callback", None)
    if not callable(setter):
        return

    def char(win, codepoint):
        try:
            if PANEL.open and PANEL.view == "name":
                PANEL.type_text(chr(codepoint))
                return None
        except Exception as error:
            G.callback_errors += 1
            if G.callback_errors <= 3:
                _note("typing failed: %s: %s" % (type(error).__name__, error))
        if callable(G.char_previous):
            return G.char_previous(win, codepoint)
    G.char_callback = char
    G.char_previous = setter(window, char)
    G.char_hooked = True


def _poll_focus(window, now):
    if S.focus_hooked or G.focus_attr is None or now - S.focus_polled_at < 0.5:
        return
    S.focus_polled_at = now
    try:
        set_focused(S.glfw.get_window_attrib(window, G.focus_attr))
    except Exception:
        G.focus_attr = None


def draw_frame(window):
    """Called just before the game's picture is shown. Never raises."""
    if not G.draw_ok:
        return
    try:
        now = time.monotonic()
        if G.window is None:
            _hook_focus(window)
            try:
                _hook_char(window)
            except Exception as error:
                _note("no typing in the panel: %s: %s" % (type(error).__name__, error))
        _poll_focus(window, now)
        flush_settings()
        if G.painter is None:
            if G.reader is None:
                G.reader = threading.Thread(target=_read_art, args=(apk_path(),), name="Nemo sound panel art",
                                            daemon=True)
                G.reader.start()
            if G.ready is None:
                return                       # the art is still being read (a fraction of a second, once)
            if isinstance(G.ready, BaseException):
                raise G.ready
            start = time.perf_counter()
            painter = Painter(_gl_loader)
            if not painter.prepare(*G.ready):
                return                       # the game left an OpenGL error this frame: set up at a later one
            painter.build_seconds += time.perf_counter() - start
            G.painter = painter
        if not G.start_done:
            G.start_frames += 1
            if G.start_frames > START_FRAMES:
                G.start_done = True
                PANEL.at_start()
        if PANEL.queued is not None:
            PANEL.run_queued()
        if PANEL.open and PANEL.view == "name":
            caret = int((now - PANEL.blink_from) * 2) % 2 == 0
            if caret != PANEL.caret_on:
                PANEL.caret_on = caret
                PANEL.dirty = True
        if PANEL.dirty:
            PANEL.revision += 1
            PANEL.dirty = False
        version = (("open", MUSIC.version, PANEL.revision, MUSIC.game_music_on(), tuple(sorted(S.settings.items())))
                   if PANEL.open else ("closed",))
        PANEL.strip_now = PANEL.strip_state(now, window) if PANEL.open and PANEL.strip is not None else None
        if G.painter.frame(_view(window), S.logical, version) and PANEL.queued is not None:
            PANEL.queued["drawn"] = True           # "Please wait..." is on screen after this swap
        if S.state == "waiting":
            S.state = "on"
            _note("on: Settings panel (F8 or the cog button), volumes, music player (%s)" % VERSION)
    except Exception as error:
        G.draw_ok = False
        PANEL.open = False
        PANEL.captured.clear()
        G.art_problem = "%s: %s" % (type(error).__name__, error)
        S.state = "panel off"
        S.reason = "the panel switched itself off: " + G.art_problem
        _note(S.reason + " (volumes and music keep working with the saved settings)")


def _make_swap(real):
    def swap_buffers(window, *args, **kwargs):
        draw_frame(window)
        return real(window, *args, **kwargs)

    swap_buffers.__wrapped__ = real
    swap_buffers._nemo_sound = "swap_buffers"
    return swap_buffers


def _left_or_right(button):
    glfw = S.glfw
    return button in (getattr(glfw, "MOUSE_BUTTON_LEFT", 0), getattr(glfw, "MOUSE_BUTTON_RIGHT", 1))


def _on_button(window, button, action, modifiers):
    if not G.draw_ok or G.painter is None:
        return False
    glfw = S.glfw
    if action == getattr(glfw, "PRESS", 1):
        return PANEL.press(button, _logical_point(window), _left_or_right(button))
    if action == getattr(glfw, "RELEASE", 0):
        return PANEL.release(button, _logical_point(window) if button in PANEL.captured else None)
    return False


def _on_motion(window, x, y):
    if PANEL.dragging is None:
        return False
    return PANEL.move(_logical_point(window))


def _on_scroll(window, xoffset, yoffset):
    if not PANEL.open:
        return False
    return PANEL.wheel(_logical_point(window), yoffset)


def _on_key(window, key, scancode, action, modifiers):
    """The window's key callback, outside every module's DesktopGL.key wrapper (qol's Escape and F12 included)."""
    if not G.draw_ok or G.painter is None:
        return False
    return PANEL.key(key, action, modifiers)


_HANDLERS = {"button": _on_button, "motion": _on_motion, "scroll": _on_scroll, "key": _on_key}


def _make_callback(kind, original):
    def callback(window, *args):
        try:
            if G.callback_errors < 5 and _HANDLERS[kind](window, *args):
                return None
        except Exception as error:
            G.callback_errors += 1
            if G.callback_errors <= 3:
                _note("input handling failed (%s): %s: %s" % (kind, type(error).__name__, error))
            if G.callback_errors >= 5:
                PANEL.open = False
                PANEL.captured.clear()
        return original(window, *args)

    callback.__wrapped__ = original
    callback._nemo_sound = "callback:" + kind
    return callback


def _make_setter(real, kind):
    def setter(*args, **kwargs):
        if (kwargs or len(args) != 2 or args[1] is None
                or str(getattr(args[1], "_nemo_sound", "")).startswith("callback:")):
            return real(*args, **kwargs)
        return real(args[0], _make_callback(kind, args[1]))

    setter.__wrapped__ = real
    setter._nemo_sound = "set_" + kind
    return setter


def _make_key(original):
    def key(self, window, key, scancode, action, modifiers):
        try:
            glfw = S.glfw
            if key == getattr(glfw, "KEY_F8", 297) and action == getattr(glfw, "PRESS", 1) and G.draw_ok:
                PANEL.toggle()
        except Exception as error:
            G.callback_errors += 1
            _note("F8 failed: %s: %s" % (type(error).__name__, error))
        return original(self, window, key, scancode, action, modifiers)

    key.__wrapped__ = original
    key._nemo_sound = "key"
    return key


# ======================================================================== apply / summary

def _wrap(owner, name, maker, *extra):
    current = owner.__dict__.get(name) if isinstance(owner, type) else getattr(owner, name, None)
    if current is None or not callable(current):
        raise LookupError("%s has no %s" % (getattr(owner, "__name__", owner), name))
    if getattr(current, "_nemo_sound", None):
        raise RuntimeError("%s is already wrapped by this module" % name)
    setattr(owner, name, maker(current, *extra))
    S.wrapped[name] = (owner, current)


def apply(notes=None):
    """Install the hooks if NEMO_FIX_SOUND is exactly '1'. Must run before nemo_local_mouse.apply(). Never raises."""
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
        try:
            S.settings_path = _settings_path()
            S.settings, S.settings_extra, S.settings_file = load_settings(S.settings_path)
            if S.settings_file not in ("found", "missing"):
                _note("settings file %s: defaults used where needed" % S.settings_file)
        except Exception as error:
            S.settings, S.settings_extra, S.settings_file = dict(DEFAULTS), {}, "unreadable"
            _note("settings: %s" % type(error).__name__)
        _update_gains()
        MUSIC.set_shuffle(S.settings["shuffle"])
        desktop_audio = sys.modules.get("desktop_audio")
        if desktop_audio is None:
            import desktop_audio
        player = desktop_audio.MediaPlayer
        for name in ("create", "render", "release", "start"):
            if not callable(player.__dict__.get(name)):
                raise LookupError("desktop_audio.MediaPlayer has no %s" % name)
        _wrap(player, "create", _make_create)
        _wrap(player, "render", _make_render)
        if not streaming_available():
            MUSIC.disabled = "this game's miniaudio has no streaming decoder"
            _note("music player off (the game's own songs play, with the MUSIC volume): " + MUSIC.disabled)
        S.desktop_gl = sys.modules.get("desktop_gl")
        if S.desktop_gl is None:
            import desktop_gl as module
            S.desktop_gl = module
        glfw = getattr(S.desktop_gl, "glfw", None)
        if glfw is None:
            raise LookupError("desktop_gl has no glfw")
        S.glfw = glfw
        desktop_class = S.desktop_gl.DesktopGL
        init = desktop_class.__init__
        for _ in range(10):                          # another module may have wrapped it (it keeps __wrapped__)
            init = getattr(init, "__wrapped__", init)
        defaults = getattr(init, "__defaults__", None) or ()
        if len(defaults) >= 2 and all(isinstance(value, int) and value > 0 for value in defaults[:2]):
            S.logical = (defaults[0], defaults[1])
        else:
            raise LookupError("DesktopGL's logical screen size is not (width, height) any more")
        for name in ("set_mouse_button_callback", "set_cursor_pos_callback", "set_scroll_callback",
                     "get_cursor_pos", "get_window_size", "get_framebuffer_size", "get_proc_address", "swap_buffers"):
            if not callable(getattr(glfw, name, None)):
                raise LookupError("glfw has no %s" % name)
        if getattr(glfw.set_mouse_button_callback, "_nemo_mouse", None):
            raise RuntimeError("the mouse fix is already in place: this module must be applied before it")
        _wrap(desktop_class, "key", _make_key)
        _wrap(glfw, "set_mouse_button_callback", _make_setter, "button")
        _wrap(glfw, "set_cursor_pos_callback", _make_setter, "motion")
        _wrap(glfw, "set_scroll_callback", _make_setter, "scroll")
        if callable(getattr(glfw, "set_key_callback", None)):     # without it: no name box, no Escape (as before)
            _wrap(glfw, "set_key_callback", _make_setter, "key")
            S.key_hooked = True
        _wrap(glfw, "swap_buffers", _make_swap)
        S.state = "waiting"
        return True
    except Exception as error:
        S.state, S.reason = "failed", "%s: %s" % (type(error).__name__, error)
        _note("could not be started: " + S.reason)
        _undo()
        return False


def _undo():
    for name, (owner, original) in list(S.wrapped.items()):
        try:
            setattr(owner, name, original)
        except Exception:
            pass
    S.wrapped.clear()
    S.key_hooked = False


def summary():
    """The 'sound' entry of the session report. No song names, no paths."""
    painter = G.painter
    flush_settings(force=True)

    def mean_us(total, count):
        return round(total * 1e6 / count, 1) if count else None

    def median_us(values):
        values = sorted(values)
        return round(values[len(values) // 2] * 1e6, 1) if values else None
    return {
        "version": VERSION, "state": S.state, "reason": S.reason,
        "panel": {"drawing": G.draw_ok, "problem": G.art_problem, "opened": PANEL.opened, "clicks": PANEL.clicks,
                  "frames": painter.frames if painter else 0,
                  "frame_us_closed": mean_us(painter.frame_seconds_closed, painter.frames_closed) if painter else None,
                  "frame_us_open": mean_us(painter.frame_seconds_open, painter.frames_open) if painter else None,
                  "median_us_closed": median_us(painter.recent_closed) if painter else None,
                  "median_us_open": median_us(painter.recent_open) if painter else None,
                  "driver_wait_us": mean_us(painter.sync_wait, painter.frames) if painter else None,
                  "build_frames": painter.build_frames if painter else 0,
                  "worst_ms": round(painter.worst * 1000, 2) if painter else None,
                  "build_ms": round(painter.build_seconds * 1000, 1) if painter else None,
                  "art_read_ms": round(G.read_seconds * 1000, 1) if G.read_seconds is not None else None,
                  "rebuilds": painter.rebuilds if painter else 0, "gl_errors": painter.gl_errors if painter else 0,
                  "game_gl_errors_seen": painter.game_errors if painter else 0,
                  "input_errors": G.callback_errors},
        "volume": {"music": S.settings["music_volume"], "sounds": S.settings["sounds_volume"],
                   "focused": S.focused, "focus_hook": S.focus_hooked, "scaled_blocks": S.scaled_blocks,
                   "silent_blocks": S.silent_blocks, "untouched_blocks": S.passed_blocks},
        "music": {"state": "ours" if MUSIC.active() else ("game's own" if MUSIC.disabled else "waiting"),
                  "why_not_ours": MUSIC.disabled, "songs": len(MUSIC.tracks),
                  "extra_songs": sum(1 for track in MUSIC.tracks if track[2]),
                  "takeovers": MUSIC.taken_over, "songs_started": MUSIC.songs_started,
                  "songs_failed": MUSIC.songs_failed, "shuffle": MUSIC.shuffle, "paused": MUSIC.paused},
        "settings": {"file": S.settings_file, "saves": S.saves, "save_errors": S.save_errors,
                     "hide_small_fish": S.settings["hide_small_fish"],
                     "experimental_soundtracks": S.settings["experimental_soundtracks"],
                     "quiet_in_background": S.settings["quiet_in_background"]},
        "game_section": {"shown": PANEL.saves is not None, "reefs": PANEL.reefs, "names": PANEL.names,
                         "delete": PANEL.deleting, "calls": dict(PANEL.game_calls), "at_start": dict(PANEL.start),
                         "keys_taken": PANEL.keys_taken, "typing": G.keys_ready()},
        "discord_row": {"shown": PANEL.presence is not None, "write_errors": PANEL.discord_errors},
        "errors": S.errors,
    }
