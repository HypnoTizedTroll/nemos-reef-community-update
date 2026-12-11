"""The full update: the switches every start of the game gets (KL's local package for Nemo's Reef Revival).

KL 2026-12-10: "from now on ill only play the newest ones". A reef that owns one of the new items cannot load with
the server part switched off, so a normal start (the game's own shortcut, NemosReef.exe) must run the same update as
test-mode.cmd choice 1. The loader beside this file (initialize_client.py) calls apply() before anything of the game
reads its switches: run_client imports initialize_client before play.py starts the local server (so the server
inherits these values) and before launch() picks the engine.

apply() only ADDS names that are not set at all, so the menu's own choices (and a player's own setting) win. It adds
nothing when NEMO_FULL_UPDATE=0 (the menu's safety start, which sets the server part itself) or NEMO_LOCAL_FIXES=0.
NEMO_LOCAL_FIXES=0 also switches the server part off: a reef that owns a new item then does NOT load.
The sharper art is added only when the art pack is on this PC. Standard library only. An error goes up to the loader,
which writes it down and starts the game with the server part on (it holds its own copy of SERVER).
"""
import os

VERSION = "Community Update 1.0.0"
ART_PACK = ""  # the sharper-art pack is made from the game's own art, so it is never shared

# The game's server part: the safety start (menu choice 3) keeps these, so a reef with the new items still loads.
SERVER = (
    ("NEMO_SRV_COLOURS", "1"), ("NEMO_SRV_COLOURS_TIERS", "12"), ("NEMO_SRV_HUD", "1"),
    ("NEMO_SRV_PACE", "1"), ("NEMO_SRV_NURSERY", "1"), ("NEMO_SRV_RARE", "1"),
    ("NEMO_SRV_XMAS", "1"), ("NEMO_SRV_NEWS", "1"), ("NEMO_SRV_BOOK", "1"), ("NEMO_SRV_GUESTS", "1"),
    ("NEMO_SRV_FREESHOP", "1"),
)
# The PC side: letter M's switches plus the speed fixes of 2026-12-10 and the PC comforts of 2026-12-10 evening.
CLIENT = (
    ("NEMO_FIX_BUDGET", "1"), ("NEMO_FIX_TEXT", "1"), ("NEMO_FIX_TEXCACHE", "1"), ("NEMO_FIX_PROBE", "1"),
    ("NEMO_FIX_SKIN", "1"), ("NEMO_FIX_JIT", "1"), ("NEMO_FIX_CLEAR", "1"), ("NEMO_FIX_SHOP", "1"),
    ("NEMO_FIX_DISNEY", "1"), ("NEMO_FIX_STAT", "1"), ("NEMO_FIX_GUEST", "1"), ("NEMO_FIX_GUEST_SET", "mutex"),
    ("NEMO_FIX_UICACHE", "1"), ("NEMO_FIX_MOUSE", "1"), ("NEMO_FIX_EARLYJIT", "1"), ("NEMO_FIX_ZOOM", "1"),
    ("NEMO_FIX_QUESTARROW", "1"), ("NEMO_FIX_GPUSKIN", "1"), ("NEMO_FIX_TILES", "1"), ("NEMO_FIX_CALLS", "1"),
    ("NEMO_FIX_BUBBLES", "1"), ("NEMO_FIX_BUNDLES", "1"), ("NEMO_FIX_SHOP_INDEX", "1"), ("NEMO_FIX_ATOMICS", "1"),
    ("NEMO_FIX_EXISTS", "1"), ("NEMO_FIX_NATIVE_ALLOC", "1"), ("NEMO_FIX_SMALLFISH", "1"), ("NEMO_FIX_REPLACE", "1"),
    ("NEMO_FIX_BACKUP", "1"), ("NEMO_FIX_SCREENSHOT", "1"), ("NEMO_FIX_WINDOW", "1"), ("NEMO_FIX_ESC", "1"),
    ("NEMO_FIX_SAVES", "1"),
    ("NEMO_FIX_SOUND", "1"),
    ("NEMO_FIX_PRESENCE", "1"),
    ("NEMO_FIX_CARDFRAME", "1"),
    ("NEMO_FIX_FREESHOP", "1"),
)
ART = (("NEMO_ART", "1"), ("NEMO_ART_PACK", ART_PACK))
# Menu choice 2 only: the recorder of freezes and slow frames (one diagnosis run).
RECORDER = (("NEMO_DEEP_PCSAMPLE", "1"), ("NEMO_PCSAMPLE_MID", "1"))
# Menu choice 3 only: the PC side off (nemo_local_fixes.apply() returns at once), the server part left on.
SAFETY = (("NEMO_FULL_UPDATE", "0"), ("NEMO_MEASURE", "0"))


def art_pack_here(isfile=os.path.isfile):
    if not ART_PACK:
        return False
    try:
        return bool(isfile(os.path.join(ART_PACK, "manifest.json")))
    except Exception:
        return False


def wanted(environ, isfile=os.path.isfile):
    """{name: value} the full update adds to this environment: every switch of SERVER and CLIENT (and ART when the
    pack is here) whose name is not set at all."""
    if environ.get("NEMO_LOCAL_FIXES") == "0" or environ.get("NEMO_FULL_UPDATE") == "0":
        return {}
    pairs = SERVER + CLIENT + (ART if art_pack_here(isfile) else ())
    return {name: value for name, value in pairs if name not in environ}


def apply(environ=None):
    """Add the full update's switches to os.environ (or the given mapping). Returns what was added."""
    environ = os.environ if environ is None else environ
    added = wanted(environ)
    for name, value in added.items():
        environ[name] = value
    return added
