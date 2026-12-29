# SiyaFox developer guide

[Back to the player guide](README.md)

## Build from source

```sh
git clone https://github.com/KarmSakha/mac-game-porter.git && cd mac-game-porter
brew install innoextract rust mingw-w64 dylibbundler   # dylibbundler bundles innoextract into the app
gui/build.sh && cp -R "build/SiyaFox.app" ~/Applications/
```

The build uses `xcrun` for a matching compiler and macOS SDK. If your Command Line Tools cannot
build SwiftUI, try `DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer gui/build.sh`
with full Xcode installed. A failed compile leaves the previous app in place.
Run the offline tests with `python3 -m unittest discover -s tests`. On macOS, run
`tests/test_gui.sh` to check folder changes, validation, retries and the options sent to the porter.

## Command line

```sh
./porter.sh setup                                                 # one-time: runtimes + native helpers
./porter.sh install "~/Downloads/Some Game [Repack]" --name "Some Game" --dmg
open ~/Games/"Some Game.app"
./porter.sh package "/path/to/game" --name "Some Game" --icon ~/Pictures/Game.png
open ~/Games/"Some Game.app" --args --exe Settings.exe            # with the game closed
open ~/Games/"Some Game.app" --args --choose-exe
```

**Game runtime.** `install` and `package` accept `--game-runtime gptk` (default) or
`--game-runtime staging` (the pinned Wine Staging build).

**Repack decoder runtime.** `setup`, `install` and `extract` accept `--wine-version` or
`PORTER_WINE_VERSION`. This setting only affects the repack tools.

| Selection | Behaviour |
|---|---|
| Default | Reuse or download Wine Staging 11.18. If the download is unavailable, try installed Wine. |
| `system` | Use Wine on PATH or in a Wine app under `/Applications` or `~/Applications`. Requires `wine` and `wineserver` together. |
| `latest` | Resolve the latest Gcenx release. Fall back to the pinned build if the network or release API is unavailable. |
| A release such as `11.21` | Cache the selected release separately and reuse it offline. |

Downloaded builds must match the pinned SHA-256 or the release asset's SHA-256. A missing
digest or checksum mismatch stops installation. A newer decoder may behave differently on a repack.

## What `install` does

1. **Extracts the repack natively** (`porter/extract.py`). Each archive's solid blocks are streamed
   through their decoder chain with pipes, so intermediate stages never hit the disk. The decoder for
   every method is chosen from the repack itself (`porter/repack.py`):

   | Method source | How it runs on macOS |
   |---|---|
   | `srep` | native arm64 SREP 3.93 (built from FreeArc source) |
   | FreeArc built-ins (`delta`, `dispack070`, `lzma`, `tornado`, …) | native `fa-filter` |
   | `arc.ini` external with `<stdin> <stdout>` | the repack's Windows tool under Wine, piped |
   | `arc.ini` external using temp files (`$$arcpackedfile$$`, `datafile=`) | Windows tool under Wine on temp files |
   | `xtool` / `rtool` (need a seekable input) | intermediate file in, FIFO out |
   | `cls-<name>.dll` plugins (`magic2`, `lolz`, …) | `clshost.exe` loads the plugin under Wine |
   | `4x4:…:<inner>` | blocks decoded in parallel with the inner stage, written in order |

   Every extracted file is checked against the archive's size table. The repack's own `unarc.dll`
   is never used: it deadlocks under Wine on macOS.
   When `arc.ini` lists a missing decoder, the matching bundled CLS plugin takes over if available.
   For other external commands, the extractor checks all selected archive directories before
   decoding game data. It resolves relative Windows paths, including nested version folders,
   and extracts prerequisite blocks in dependency order. Companion tools in those folders
   stay in a temporary Wine directory. Retries recreate the tools even for completed volumes.
   Missing or conflicting providers stop the port with a diagnostic before game extraction.
   In installer templates, `-j fgrplc` becomes two workers. When XTool requests all CPUs
   the porter budgets up to eight workers based on cores and RAM. The Mac app caps that
   budget at four and lowers process priority when a job starts in Low Power Mode or
   under serious thermal load. Explicit thread counts are preserved.
   FreeArc `4x4` blocks with built-in codecs stream through one parallel native helper
   when available. Other codecs retain the ordered worker pool. Nested automatic XTool
   jobs use one thread per outer worker.

   The progress bar includes the uncompressed bytes of all blocks, counting prerequisites
   once. Speed uses recent output. The unpacking estimate uses the average since this
   attempt started, excluding bytes from earlier attempts. It omits downloads and app
   packaging. The app hides estimates when progress stops updating.
   Some installers unpack intermediate pieces and build the real game files afterwards. The porter
   does not run those steps. It compares the result with the checksum list (`*.md5`) in the installer:
   if listed files are missing and the archives held batch scripts that are not on the list,
   `install` stops before building an app and `extract` prints a warning. Missing files without such
   scripts are only noted, because optional archives may have been skipped on purpose. Only file names
   are compared, not checksums.
2. **Picks the executable**: Unreal (`*/Binaries/Win64/*-Shipping.exe`, skipping the bootstrap exe that
   hangs under Wine), Unity (`X.exe` next to `X_Data/`), otherwise the largest non-installer exe.
   Override with `--exe`.
3. **Builds `~/Games/<Name>.app`** with GPTK Wine and a tuned prefix template. The game data stays in
   `~/Library/Application Support/MacGamePorter/games/<name>`, outside the bundle: macOS's first-launch
   security scan of a 40 GB bundle blocks the launch for minutes. `--dmg` builds a self-contained app
   (game embedded) in a compressed DMG for another Mac.

## What the generated app does on launch

- Copies the prefix to `~/Library/Application Support/<Name>/prefix` on first run, so the app can run
  from a read-only DMG. Saves live there too.
- **Display**: Wine Retina mode off and borderless fullscreen at the exact screen size in points.
  This avoids the "window overflows the screen" problem and exclusive-mode switches macOS can't do.
  Unreal `GameUserSettings.ini` is corrected on every launch; Unity gets `-window-mode borderless`.
- **Performance**: `D3DM_ENABLE_METALFX=1` (DLSS upscaling requests go to MetalFX, where the game offers
  DLSS), esync, and the Unreal first-run Epic preset is lowered to High. Rosetta advertises AVX.
- **Controllers**: Apple's GPTK Wine normally hides a PS5 DualSense behind its XInput converter (a generic
  15-byte pad with no feature or output reports), so games with native DualSense support can't detect it.
  For games that drive Sony pads themselves (detected from the executable, or `--controller raw`) the
  launcher removes that converter from the game's prefix. The game then sees the real DualSense: 64-byte
  reports, calibration features, and output reports for **adaptive triggers**, lightbar and rumble. Other games
  keep XInput mode, where every pad looks like an Xbox controller. Override in `launch.conf` with
  `CONTROLLER=raw` or `CONTROLLER=xinput`. Use a USB-C cable; haptics use the controller's 4-channel USB audio.

Per-user tweaks go in `~/Library/Application Support/<Name>/launch.conf`, for example:

```sh
MTL_HUD_ENABLED=1        # Metal FPS overlay
CONTROLLER=raw           # raw DualSense/DualShock HID (native support, adaptive triggers) or xinput
EXTRA_ARGS="-dx12"       # extra game arguments
```

Logs are written to `~/Library/Application Support/<Name>/last-run.log`.

## Unity says “Failed to load il2cpp”

Check that the full game folder includes `GameAssembly.dll`, `UnityPlayer.dll` and the matching
`_Data` folder. For Unity games with `GameAssembly.dll`, check `last-run.log` and, if Unity got
far enough to create it, `unity-player.log` under `~/Library/Application Support/<Game>/`.
For a detailed trace, add `WINEDEBUG=+loaddll,+module,+imports` to `launch.conf` there and remove
it after reproducing the error.

If GPTK cannot load the game, try **Wine Staging · Compatibility** when porting. It uses newer
Wine libraries, has no D3DMetal, and keeps its settings and saves in a separate `prefix-staging`
folder. Port again with the original name and GPTK to return to the original prefix. Results
depend on the game's DLLs and graphics requirements.

## Releasing

Use Xcode on the signing Mac. The GitHub workflow verifies tagged builds without
publishing ad hoc binaries. Use the existing bundle identifier and data folders so that
existing players keep the same library. Always build in a new directory.
The release must include all native helpers and a self-contained innoextract.

```sh
out="$PWD/build/release-$(date +%Y%m%d-%H%M%S)"
gui/build.sh "$out"
# Set SIGN_IDENTITY to the Developer ID Application certificate name or SHA-1.
gui/archive.sh "$out"
xcodebuild -exportArchive -archivePath "$out/SiyaFox.xcarchive" \
  -exportPath "$out/Export" -exportOptionsPlist "$out/Notarize.plist" -allowProvisioningUpdates
```

The archive step signs the native tools, Python modules and app with a timestamp and
the hardened runtime. The export uses the team signed in to Xcode for direct distribution.
Wait for acceptance before exporting and checking the app.

```sh
xcodebuild -exportNotarizedApp -archivePath "$out/SiyaFox.xcarchive" -exportPath "$out/Accepted"
xcrun stapler validate "$out/Accepted/SiyaFox.app"
codesign --verify --strict --deep "$out/Accepted/SiyaFox.app"
spctl --assess --type execute --verbose=4 "$out/Accepted/SiyaFox.app"
```

Package the accepted app with `ditto -c -k --keepParent`. For a disk image, also sign
the final image with Developer ID, submit it with `xcrun notarytool submit` using
a local Keychain profile, then staple and validate its ticket. Verify the app again
from each final download. Keep signing keys and distribution logs out of the repository.
The signature covers SiyaFox and its bundled components. User-created game apps and
third-party Windows binaries are separate from this distribution.

Publish the verified files as `SiyaFox.dmg` and `SiyaFox.zip`. Include byte-identical
copies named `MacGamePorter.dmg` and `MacGamePorter.zip` in each release so existing
`releases/latest/download/` links keep working. Include all four names in `checksums.txt`.

## Maintaining the player guide

The static website is served from `docs/` on the default branch. The Mac app also bundles
`docs/valley.webp`. The guide’s screenshots use a sample folder to illustrate the interface.
Keep the labels in `docs/guide.js` and the website in sync with `gui/MacGamePorter.swift`.
When releasing, update the version in `gui/build.sh`, `README.md` and both the visible text
and software metadata in `docs/index.html`. Keep the canonical URL and original project name
in the guide to help players find SiyaFox through older links.

To refresh the GitHub banner and button images, start a local preview from the repository root.

```sh
python3 -m http.server 8752 -d docs --bind 127.0.0.1
```

In a second terminal, render the assets with the local website’s styles.

```sh
npm install --prefix build/docs playwright
build/docs/node_modules/.bin/playwright install chromium
NODE_PATH="$PWD/build/docs/node_modules" node gui/make_social.cjs
```

## Requirements

Apple Silicon Mac on macOS 14 or later. To build from source use Xcode or recent Command Line Tools plus Homebrew
packages `innoextract rust mingw-w64 dylibbundler` (`native/build.sh` checks for them). Runtimes are
downloaded on first use and verified by SHA-256:
[Wine Staging 11.18](https://github.com/Gcenx/macOS_Wine_builds) for the decoders and
[Game Porting Toolkit 3.0](https://github.com/Gcenx/game-porting-toolkit) for games.
Data and caches live in `~/Library/Application Support/MacGamePorter`.

## Layout

```
porter.sh              entry point
gui/                   SwiftUI app (MacGamePorter.swift), its build script and icon renderer
porter/cli.py          setup / install / extract / package commands
porter/repack.py       repack detection, payload extraction (innoextract), arc.ini → decoder plan
porter/extract.py      streaming extractor and verification
porter/stagerun.py     header / temp-file / 4x4 stage runner
porter/game.py         engine and executable detection
porter/icons.py        Windows icon extraction and macOS icon conversion
porter/package.py      prefix template, .app and DMG
templates/GameLauncher.swift  native executable picker and quit handling
templates/launcher.sh  per-game Wine environment and launch actions
native/padtest.c       what a Windows game sees of your controllers (raw HID + XInput), run under Wine
native/dstrigger.c     sends a DualSense adaptive-trigger/lightbar output report to test the output path
native/audiotest.c     lists audio endpoints as Windows games see them (DualSense haptics endpoint)
native/                fa-filter, SREP patch, CLS host, FreeArc archive mapper (vendored, MIT)
```

## Notes

- Nothing proprietary is stored in this repo: Apple's D3DMetal comes with the GPTK download, and
  repack decoders are taken from the repack being installed.
- Only install games you are entitled to.
- The repack's stored checksums use a non-standard format, so verification checks sizes and
  structure, not CRC32.
