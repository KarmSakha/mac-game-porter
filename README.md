<p align="center">
  <a href="https://karmsakha.github.io/mac-game-porter/"><img src="docs/og.png" alt="SiyaFox, formerly Mac Game Porter • Play Windows games on Mac" width="100%"></a>
</p>

<h1 align="center">SiyaFox (Mac Game Porter)</h1>

<p align="center">
  Play compatible Windows games on your Apple silicon Mac. Turn a game folder into an app you can open from the Dock.
</p>

<p align="center">
  <a href="https://github.com/KarmSakha/mac-game-porter/releases/latest/download/SiyaFox.dmg"><img src="docs/download.png" width="200" alt="Download for Mac (DMG)"></a>
  <a href="https://karmsakha.github.io/mac-game-porter/#quick-start"><img src="docs/guide.png" width="150" alt="Open the illustrated quick guide"></a>
</p>

<p align="center">
  <strong>Apple silicon (M1 or newer) · macOS 14 Sonoma or later</strong><br>
  <a href="https://github.com/KarmSakha/mac-game-porter/releases/latest/download/SiyaFox.zip">Download ZIP</a> ·
  <a href="https://github.com/KarmSakha/mac-game-porter/releases/latest">What’s new</a> ·
  <a href="#will-my-game-work">Game compatibility</a> ·
  <a href="#help">Get help</a>
</p>

**Mac Game Porter is now SiyaFox.** Your existing game apps, library and saves stay in place. If you’re upgrading, let any port finish and quit the old app before installing SiyaFox.

## How to play

1. **Install the app.** Open [SiyaFox.dmg](https://github.com/KarmSakha/mac-game-porter/releases/latest/download/SiyaFox.dmg), drag **SiyaFox** into **Applications**, then open it there.
2. **Choose a folder.** Drop the full Windows game folder onto the window, or click **Choose Folder…**. Include the game’s **.exe** and its data files.
3. **Port and play.** Check the game name and click **Port Game**. Stay online during the first setup. When the game appears under **Your games**, click **Play**. You can also find it in **Finder → Go → Home → Games**.

SiyaFox 1.4.2 and its disk image are signed with Developer ID and notarized by Apple. [Release notes and checksums](https://github.com/KarmSakha/mac-game-porter/releases/tag/v1.4.2)

<p align="center">
  <a href="docs/setup.png"><img src="docs/setup.png" width="660" alt="Setup example with the game name, automatic icon, Choose Image, More Options and Port Game controls"></a><br>
  <sub>Example with a sample PES 2018 folder · <a href="docs/screenshot.png">Start screen</a> · <a href="docs/ready.png">Game library</a></sub>
</p>

## Will my game work?

Start with a **single-player game** that runs without a separate launcher. You can use an installed game folder from a PC, or a supported FreeArc installer folder with **setup.exe** and its **.bin** archives. Use only games you own and files you trust.

| Game | What players can expect |
| --- | --- |
| PES 2018 | A player reports smooth play on a MacBook Pro M1. |
| Cave Story (freeware) | Launches and plays from an installed folder. |
| LEGO Batman: Legacy of the Dark Knight | Playable on a MacBook Air M5. |

Games that require Steam running, always-online authentication or anti-cheat are unsupported. Results vary by Mac and game version.

## Help

<details>
<summary><strong>Do I need to install Windows?</strong></summary>

No. SiyaFox sets up the tools to run compatible Windows games on macOS. You supply the game files. The first setup downloads the runtime, so stay connected until it finishes.

</details>

<details>
<summary><strong>How long does unpacking take?</strong></summary>

Large installers can take a while. SiyaFox shows the percentage, speed and estimated time left as it unpacks your game. The estimate changes as it works through different archives. If you already have the installed game folder, choose that folder to skip unpacking.

</details>

<details>
<summary><strong>How do I map my controller or open Settings.exe?</strong></summary>

Quit the game. Choose **Your games → Tools → Settings.exe** if the game includes it. Save the settings and close the utility before pressing **Play**. You can also hold **Option** while opening the game app to choose a companion program.

For a PS5 DualSense controller, use a USB-C cable for the best support. Games with native support can use adaptive triggers. Other games may see an Xbox controller.

</details>

<details>
<summary><strong>How do I change the game icon?</strong></summary>

SiyaFox looks for an icon in the game and its artwork automatically. For a custom icon, click **Choose Image…** before porting and pick a PNG, JPEG, ICO or ICNS file.

</details>

<details>
<summary><strong>How do I quit a game?</strong></summary>

Save first. Press **⌘Q** with the game active or choose **Quit** from the game’s Dock icon. If it’s still open after eight seconds, check for a save prompt. **Force Quit** can lose unsaved progress.

</details>

<details>
<summary><strong>How do I update a game I already ported?</strong></summary>

SiyaFox uses the same library and saves as Mac Game Porter. You can keep your existing game apps.

Quit the game. In **Your games**, click **Update App…** if available, then **Port Game**. Otherwise choose the original game folder. Keep the same name and runtime to reuse your saves. Choose a different name when adding a different game.

To move a game to another compatible Mac, select **More Options → Also create a disk image** before porting. The disk image includes the game files.

</details>

<details>
<summary><strong>What if Unity says “Failed to load IL2CPP”?</strong></summary>

Check for the full game folder, including its **GameAssembly.dll**, **UnityPlayer.dll** and matching **_Data** folder. Try **More Options → Game runtime → Wine Staging · Compatibility** and port again. This uses separate saves and disables D3DMetal graphics. Choose the original name and Game Porting Toolkit to switch back. The [Data Center report](https://github.com/KarmSakha/mac-game-porter/issues/2) is still awaiting a retest. [More troubleshooting steps](DEVELOPMENT.md#unity-says-failed-to-load-il2cpp).

</details>

[Ask for help or share a game result](https://github.com/KarmSakha/mac-game-porter/issues/new) · [Visit the guide](https://karmsakha.github.io/mac-game-porter/#faq)

## For developers

[Build instructions, command line, graphics, controllers and troubleshooting](DEVELOPMENT.md) · [MIT license](LICENSE)
