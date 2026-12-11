"""Shared, read-mostly helpers for the screenshot key and the Escape key - part of KL's local package (2026-12-10).

Not a fix and no switch of its own: nemo_local_screenshot.py and nemo_local_esc.py import it. It only READS the game's
memory, except call(), which runs one of the game's own functions between two frames (the way the Revival's own
camera_zoom.py and DesktopInput.touch do).

Everything it relies on was read from libsdr.so of the installed nemo.apk (diagnosis/2026-12-10_qol-build/study,
fingerprints.json): the addresses of the game functions and objects below, and the SHA-256 of each function's code
bytes. check() compares both with the running game once; on any difference the callers stay off.
  ScreenManager::m_Instance -> +0x1c the current screen (ScreenManager::keyUp 0x5b53ec)
  DialogManager::m_Instance -> a dialog is open when +0x24 != +0x28 and +0x3c != 0 (DialogManager::isSomeDialog)
  sdrx::internal::Root::_app -> +0x28 must be 0, else the game itself routes no key to a screen (Application::keyUp)
  GameScreen (the reef): +0xa5 = its HUD is shown (GameScreen::setHudVisible stores it), +0x40 its panel
  IsoMap::m_Instance -> +0xc4 the map mode: 0 plain reef, 1 move mode, 2 build mode (IsoMap::startMoveMode /
    startBuildMode); setHudVisible's show path reads it too (0x5a4314)
  vtables of GameScreen and ShopScreen (the Nursery / shop screen) tell the screens apart.
Standard library only (struct, hashlib, sys). Never raises out of check(); the readers raise on unreadable memory.
"""
import hashlib
import struct
import sys

VERSION = "KL local package 2026-12-11 / game-ui helpers 2"
LIBSDR_SHA256 = "1bc7c66b9937d0eec6ea1fcd4c9e89e03291dcd7abdba563224ab43085192ee1"

# name: (address in libsdr.so with the Thumb bit, size, SHA-256 of the code bytes)
FUNCTIONS = {
    "set_hud_visible": ("_ZN10GameScreen13setHudVisibleEb", 0x5a42ed, 356,
                        "3d511d5dc2afddf4e7fc612410017299c7ca5419fe0dfcf58df44e9243e603fa"),
    "game_key_up": ("_ZN10GameScreen5keyUpERKN4sdrx8KeyEventE", 0x5a3395, 144,
                    "6bbcc0ced8284b5261a0caa9412f6eeaf22ae85245317f7fd53bc37591922d61"),
    "screens_key_up": ("_ZN13ScreenManager5keyUpERKN4sdrx8KeyEventE", 0x5b53ed, 50,
                       "60f6b535375404efa41318996fba8dd56a8cdbd48c616760e5df3d96c54d7074"),
    "is_some_dialog": ("_ZN13DialogManager12isSomeDialogEv", 0x48f945, 20,
                       "bf3e108144d46711a201853c18634e9b115ce2c648c47ac608c851c115e4e16f"),
    "dialog_key_up": ("_ZN13DialogManager5keyUpERKN4sdrx8KeyEventE", 0x48f96d, 20,
                      "ef7a69d9163504afb2295130af87af19f46c2a7dff1ae534a5c33fdc74903867"),
    "shop_key_up": ("_ZN10ShopScreen5keyUpERKN4sdrx8KeyEventE", 0x5bccd9, 12,
                    "f1b3eb1136ef7874186b455c9c0c123de9f3c7ba2d539dbc7770af77594b56b5"),
    "component_key_up": ("_ZN4sdrx2ui9Component5keyUpERKNS_8KeyEventE", 0x98ad1d, 98,
                         "fd96e56ad914b56533015fc9eed1b553f1b44cdfdad7655a7caced9151150439"),
    "panel_key_up": ("_ZN4sdrx2ui5Panel5keyUpERKNS_8KeyEventE", 0x98c869, 72,
                     "e7f49c498a446a552c4ccc703b0b090c6a73bc7081b04a33f970e25cde284a84"),
    "app_key_up": ("_ZN11Application5keyUpERKN4sdrx8KeyEventE", 0x5d6fb1, 204,
                   "dd4013e47dd0abcf4d74f8cb61d0088fd2acb480644b57f5cb7a9496e0242b07"),
}
OBJECTS = {
    "screen_manager": ("_ZN13ScreenManager10m_InstanceE", 0xe0e1bc),
    "dialog_manager": ("_ZN13DialogManager10m_InstanceE", 0xd912e0),
    "slide_menu": ("_ZN9SlideMenu10m_InstanceE", 0xd66fa0),
    "app": ("_ZN4sdrx8internal4Root4_appE", 0xfc9abc),
    "iso_map": ("_ZN6IsoMap10m_InstanceE", 0xc49c9c),
    "game_screen_vtable": ("_ZTV10GameScreen", 0xc1fcd0),
    "shop_screen_vtable": ("_ZTV10ShopScreen", 0xc1ff08),
}
KEY_BACK = 4                 # Android KEYCODE_BACK: what the phone's Back button sends (KeyEventCommand::perform)
CALL_LIMIT = 2_000_000_000   # the same instruction limit the game's own frame call uses (run_client.launch)
CALL_TIMEOUT_US = 120_000_000


class Game:
    """The checked addresses of one running game (one runtime)."""

    def __init__(self, runtime, base):
        self.runtime = runtime
        self.base = base
        self.machine = runtime.machine
        self.fn = {key: base + value[1] for key, value in FUNCTIONS.items()}
        self.obj = {key: base + value[1] for key, value in OBJECTS.items()}

    # ---- memory
    def u32(self, address):
        return struct.unpack("<I", bytes(self.machine.mem_read(address, 4)))[0]

    def u8(self, address):
        return bytes(self.machine.mem_read(address, 1))[0]

    def instance(self, key):
        return self.u32(self.obj[key])

    # ---- state the game itself would look at
    def idle(self):
        """The guest is between two frames (the condition of DesktopInput.require_idle)."""
        try:
            smoke = sys.modules.get("smoke_original")
            r = self.runtime
            arm = getattr(smoke, "arm", None)
            return (r.current_thread == 0 and r.threads[0]["state"] == "main"
                    and r.machine.reg_read(arm.UC_ARM_REG_PC) == smoke.RETURN)
        except Exception:
            return False

    def app_takes_keys(self):
        app = self.instance("app")
        return bool(app) and self.u32(app + 0x28) == 0

    def dialog_manager_with_dialog(self):
        """The DialogManager when a dialog is open, else 0 (DialogManager::isSomeDialog, read only)."""
        manager = self.instance("dialog_manager")
        if not manager:
            return 0
        if self.u32(manager + 0x24) != self.u32(manager + 0x28) and self.u32(manager + 0x3c):
            return manager
        return 0

    def current_screen(self):
        """('reef' | 'shop' | 'other' | None, screen pointer)."""
        manager = self.instance("screen_manager")
        if not manager:
            return None, 0
        screen = self.u32(manager + 0x1c)
        if not screen:
            return None, 0
        vtable = self.u32(screen)
        if vtable == self.obj["game_screen_vtable"] + 8:
            return "reef", screen
        if vtable == self.obj["shop_screen_vtable"] + 8:
            return "shop", screen
        return "other", screen

    def hud_shown(self, game_screen):
        return self.u8(game_screen + 0xa5) != 0

    def map_mode(self):
        """IsoMap+0xc4: 0 plain reef, 1 move mode, 2 build mode; None when there is no map yet."""
        iso_map = self.instance("iso_map")
        return self.u32(iso_map + 0xc4) if iso_map else None

    def text_field_open(self):
        entry = getattr(self.runtime, "text_input", None)
        return bool(entry is not None and getattr(entry, "active", False))

    def message_box_open(self):
        box = getattr(self.runtime, "message_box", None)
        return bool(box is not None and not getattr(box, "resolved", True))

    # ---- calls
    def call(self, address, *args):
        """Run one game function to its end (between frames only); returns r0."""
        return self.runtime.call_address(address, *args, instruction_limit=CALL_LIMIT, timeout_us=CALL_TIMEOUT_US)

    def virtual(self, obj, slot):
        """The function in vtable slot `slot` (byte offset) of `obj`, or 0."""
        vtable = self.u32(obj)
        return self.u32(vtable + slot) if vtable else 0

    def key_event(self, keycode=KEY_BACK):
        """A sdrx::KeyEvent in the game's heap ({int keycode}, padded): the caller frees it with free()."""
        return self.runtime.allocate_bytes(struct.pack("<iiii", keycode, 0, 0, 0))

    def free(self, address):
        self.runtime.heap.free(address)


def check(runtime):
    """(Game, None) when every address and code fingerprint matches the running game, else (None, why)."""
    try:
        smoke = sys.modules.get("smoke_original")
        if smoke is None:
            import smoke_original as smoke
        base = smoke.BASE
        elf = runtime.elf
        for key, (name, address, size, digest) in FUNCTIONS.items():
            found = elf.symbol(name)["address"]
            if found != address:
                return None, "%s is at %#x, not %#x (another game version?)" % (name, found, address)
            code = bytes(runtime.machine.mem_read(base + (address & ~1), size))
            if hashlib.sha256(code).hexdigest() != digest:
                return None, "the code of %s differs from the checked game" % name
        for key, (name, address) in OBJECTS.items():
            found = elf.symbol(name)["address"]
            if found != address:
                return None, "%s is at %#x, not %#x (another game version?)" % (name, found, address)
        return Game(runtime, base), None
    except Exception as error:
        return None, "the check failed: %s: %s" % (type(error).__name__, error)
