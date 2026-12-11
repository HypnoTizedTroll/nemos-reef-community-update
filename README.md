# Nemo's Reef Community Update

**A free, unofficial update for the [Nemo's Reef Revival](https://github.com/lozza/nemos-reef-revival) Windows beta.**
It fixes freezes and crashes, makes the game smoother, and adds back much of the original game.

**[⬇️ Download the update](https://github.com/HypnoTizedTroll/nemos-reef-community-update/releases/latest)** · **[💬 Join our Discord](https://discord.gg/2ptqtJ2R59)**

---

## Install in 5 minutes (Windows)

**1. Get the game working first** (skip this if you already play the Revival on PC)
1. Download **NemosReef-Windows-x64.zip** from the [Revival's release page](https://github.com/lozza/nemos-reef-revival/releases/tag/windows-v0.1.0-beta.1).
2. Follow their steps: **Extract All**, add your own copy of the original Android game as **nemo.apk**, and start **NemosReef.exe** once.
3. When you see your reef, close the game.

**2. Add our update**
1. Close the game.
2. Download **NemosReef-Community-Update-1.0.0-Windows.zip** from the [latest release](https://github.com/HypnoTizedTroll/nemos-reef-community-update/releases/latest).
3. Right-click the zip and choose **Extract All**.
4. Move the folder **NemosReef-Community-Update** into your game folder (the folder with **NemosReef.exe** in it).
5. Open it and double-click **Install Update.cmd**.
   - If Windows says "Windows protected your PC": click **More info**, then **Run anyway**. (Our files are not signed. All our code is on this page.)
6. Wait for **DONE**. Then start the game as usual.

No Python or other programs needed. **Your reef is backed up first**, to `%LOCALAPPDATA%\NemosReef\backups\`.

**If the game won't start:** double-click **Update Menu.cmd** in the game folder and press **3** (safety start). Then tell us on Discord.

**To remove it:** close the game and double-click **Uninstall Update.cmd**.
Note: once your reef has one of the update's new items, the plain Revival may not load it. The uninstaller tells you where your old reef backup is.

## What's new

**🐛 Crashes and freezes fixed**
- The Nursery no longer freezes every 10 seconds.
- No more error while the game says "Loading".
- The Disney button and the quest arrow for rare plants no longer stop the game.

**✅ Things that work properly now**
- Quest counters update straight away, and "The Patch Power" fan-coral quest counts.
- Nemo's anemone has its tentacles back; white corals have their colours back.
- Friend visits no longer show your own messages. The eye button hides the buttons again.
- Nursery cards keep their card frame after a level-up.

**🐠 More of the original game**
- The original, slower pace: XP, unlocks, quest rewards and map expansions.
- 27 missing Nursery items and 6 missing rare plants (with their fish) are back.
- Visitors and guest fish arrive at the original levels, and the collection book can be finished.
- Volcano bubbles on Bloat's Ring of Fire. Christmas extras (8-31 December).
- A free daily pack in the Treasures Cave: sand dollars, algae or pearls. No money, no ads.

**⚙️ New Settings panel** (press **F8**, or the cogwheel button)
- Separate music and sound volume, a music player with the song name, quieter when in the background.
- Three reef slots: name, save, load, delete and restore your reefs.
- Hide the small fish when zoomed out, like the original.

**⚡ Faster and smoother**
- Faster loading, shop, Nursery and album. Fish drawn on the graphics card. No slow-down over long sessions.

**🖱️ PC comforts**
- Left mouse moves the camera, right mouse taps without moving it. Zoom out further.
- Place the same item again without going back to the shop.
- Escape = Back, F12 = screenshot, the window remembers its size and place, an automatic save backup.
- Discord shows "Playing Reef Revival (fan update)". Turn it off in F8 if you like.

## Not included, and why

| What | Why | What you can do |
|---|---|---|
| The game itself | It belongs to the Revival team and to Disney. We only share our own code. | Get it from the [Revival's page](https://github.com/lozza/nemos-reef-revival/releases). |
| The APK | It is Disney's game. Sharing it is not allowed. | Use your own copy of the original Android game. |
| Sharper art | It is made from the game's own pictures, so we can't share it. | Nothing for now. |
| Linux and Mac | Only tested on Windows. | Linux: coming later, if someone can test it. |
| Android | Our update changes the PC game. Android runs the game on the phone. | See our Discord: the PC version is the way to get every fix. |

## Found a bug?

Tell us in **#bug-reports** on [our Discord](https://discord.gg/2ptqtJ2R59), or open an [issue here](https://github.com/HypnoTizedTroll/nemos-reef-community-update/issues).
Say what you did, what happened, your Windows version and your graphics card.
**Please do not report update bugs to the Revival team** unless the bug also happens without our update.

**Keep your details private:** don't post files from `%LOCALAPPDATA%\NemosReef` in public. They contain your player name and id.

## Thanks and credits

- **The Nemo's Reef Revival team** brought the game back to life. All credit for the game running on PC goes to them: [github.com/lozza/nemos-reef-revival](https://github.com/lozza/nemos-reef-revival). One speed fix adapts a small piece of their code, with their OK.
- Nemo's Reef, Finding Nemo and all related names, characters and artwork belong to **Disney and Pixar**. This is a free fan project. It is not made, approved or supported by Disney, Pixar or the Revival team.

## Licence

Our own code is free to use under the [MIT licence](LICENSE). It covers only our code (see [NOTICE.md](NOTICE.md)).

## For developers

- `src/_internal/.deps/`: the PC-side modules. The game loads them before its own and then runs its own, unchanged code.
- `src/server/nemo_server.py`: wraps the game's local server.
- `src/native-source/`: the C source of `nemo_native_alloc.dll` and its build script.
- `installer/`: the double-click installer (PowerShell, nothing else needed).

Most fixes check the game's own code before they switch on. If it differs, that fix stays off and the game runs as normal.
