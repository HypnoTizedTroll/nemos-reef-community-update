# Nemo's Reef Community Update

**A free, unofficial update for the [Nemo's Reef Revival](https://github.com/lozza/nemos-reef-revival) Windows beta.**
It fixes freezes and crashes, makes the game smoother, and adds back much of the original game.

**[⬇️ Download (ready to play)](https://github.com/HypnoTizedTroll/nemos-reef-community-update/releases/latest)** · **[💬 Join our Discord](https://discord.gg/2ptqtJ2R59)**

---

## Install in 3 steps (Windows)

**New player? Use the ready-to-play download.** It is the Revival's Windows game, unchanged, with our update already installed.

1. Download **NemosReef-Revival-with-Community-Update-1.1.1-Windows.zip** from the [latest release](https://github.com/HypnoTizedTroll/nemos-reef-community-update/releases/latest). Right-click it, choose **Extract All**.
2. Put your own copy of the original Android game (version 1.8.1) into the new **NemosReef** folder, next to **NemosReef.exe**, and name it **nemo.apk**.
3. Double-click **NemosReef.exe**. The first load can take a few minutes.
   - If Windows says "Windows protected your PC": click **More info**, then **Run anyway**. (The files are not signed.)

**Music (optional):** the game's 4 music files are not in our download. The [Revival's Discord](https://discord.gg/2J3TqJn4jk) shares them. Put `music0.mp3` to `music3.mp3` into the game's **music** folder.

**Already play the Revival on PC?** Back up your reef first: close the game and copy the folder `%LOCALAPPDATA%\NemosReef\work\play` somewhere safe. Then either use the ready-to-play download above (your reef is kept, it lives in that folder, not in the game folder), or add only the update to your own game folder:

1. Close the game.
2. Download **NemosReef-Community-Update-1.1.1-Windows.zip** from the [latest release](https://github.com/HypnoTizedTroll/nemos-reef-community-update/releases/latest).
3. Right-click the zip and choose **Extract All**.
4. Move the folder **NemosReef-Community-Update** into your game folder (the folder with **NemosReef.exe** in it).
5. Open it and double-click **Install Update.cmd**.
6. Wait for **DONE**. Then start the game as usual.

No Python or other programs needed. The installer backs up your reef first, to `%LOCALAPPDATA%\NemosReef\backups\`.

**If the game won't start:** double-click **Update Menu.cmd** in the game folder and press **3** (safety start). Then tell us on Discord.

**To remove it:** close the game and double-click **Uninstall Update.cmd** (in the ready-to-play download it is in the **NemosReef-Community-Update** folder).
Note: once your reef has one of the update's new items, the plain Revival may not load it. The uninstaller tells you where your old reef backup is.

## What's new

**🐛 Crashes and freezes fixed**
- The Nursery no longer freezes every 10 seconds.
- No more error while the game says "Loading".
- The Disney button and the quest arrow for rare plants no longer stop the game.
- The game's background server closes with the game, also after a forced close.

**✅ Things that work properly now**
- Quest counters update straight away, and "The Patch Power" fan-coral quest counts.
- Nemo's anemone has its tentacles back, also on reefs started before the update; white corals have their colours back.
- Friend visits no longer show your own messages. The eye button hides the buttons again.
- Nursery cards keep their card frame after a level-up.
- The Tank Gang houses (Dory's Tiki Heads and the others) are in the Nursery from their quest's level; a house you own shows "Already placed".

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

## Sharper art (optional)

The **Sharper Art Maker** makes the game's pictures twice as sharp, **on your own PC, from your own nemo.apk** (the art belongs to Disney, so we never share it). It uses a free AI picture enlarger (Real-ESRGAN).

1. Download **NemosReef-Sharper-Art-Maker-1.1.1-Windows.zip** from the [latest release](https://github.com/HypnoTizedTroll/nemos-reef-community-update/releases/latest), right-click it and choose **Extract All**.
2. Close the game. Move the folder **NemosReef-Sharper-Art-Maker** into your game folder and double-click **Make Sharper Art.cmd**.
3. Wait for **DONE** (about 2 minutes on a fast graphics card; longer on a slow one). Start the game as usual.

It needs a graphics card with a Vulkan driver and about 1 GB of free disk space. It never changes the game folder or your saves; the pictures go to `%LOCALAPPDATA%\NemosReef\art-pack\2x-anime`. Delete that folder to go back to the normal pictures.

## Not included, and why

| What | Why | What you can do |
|---|---|---|
| Disney's game files | The ready-to-play download has the Revival's Windows program only (unchanged, shared with the Revival maker's OK). It has no Disney art, music or APK. | The game reads them from your own **nemo.apk**. |
| The APK | It is Disney's game. Sharing it is not allowed. | Use your own copy of the original Android game. |
| Music | It is Disney's soundtrack. | The [Revival's Discord](https://discord.gg/2J3TqJn4jk) shares the 4 music files: put them in the game's **music** folder. |
| Sharper art | It is made from the game's own pictures, so we can't share it. | Make it yourself with the **Sharper Art Maker** (see "Sharper art" above). |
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
The ready-to-play download also carries the Revival's Windows program, unchanged, under its own notices (`THIRD-PARTY-NOTICES.txt` and the `licenses` folder inside it). It includes Unicorn (GPL-2.0); its source code is attached to each release as `unicorn-2.1.4-source.tar.gz`.

## For developers

- `src/_internal/.deps/`: the PC-side modules. The game loads them before its own and then runs its own, unchanged code.
- `src/server/nemo_server.py`: wraps the game's local server.
- `src/native-source/`: the C source of `nemo_native_alloc.dll` and its build script.
- `installer/`: the double-click installer (PowerShell, nothing else needed).
- `art-maker/`: the Sharper Art Maker: its code (`app/`), its start file and the notes on the third-party parts its download carries (a small Python 3.12 with Pillow, and Real-ESRGAN ncnn Vulkan).

Most fixes check the game's own code before they switch on. If it differs, that fix stays off and the game runs as normal.
