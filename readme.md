# The Sims 2 Legacy for Android

Development build: **0.5-dev**.

An unofficial Android port of the PC version of **The Sims 2 Legacy Collection**.
The original x86 executable is statically recompiled to C and built for ARM64 and ARMv7,
with a Win32 compatibility runtime, native OpenGL ES and Vulkan renderers,
touch controls, gamepad input and an Android launcher.

Project repository: [phys-winner/pc_decomp_ts2](https://github.com/phys-winner/pc_decomp_ts2).

## Compatible game version

This project is compatible with **The Sims 2 Legacy Collection, Steam build
18015495**, released on **10 April 2025**:
[The Sims 2 Legacy Patch Notes #8 on SteamDB](https://steamdb.info/patchnotes/18015495/).
The APK bundles the matching original executable and DLL in `assets/runtime.zip`. Compatibility with
other executable revisions, older disc releases, Ultimate Collection and mods
has not been established.

| Original PC file used by the build | SHA-256 |
| --- | --- |
| `EP9/TSBin/Sims2EP9.exe` | `7b65c2e8cb3100368d3e10db422768d99ef07169a7cee3aa30e6908aefd0ea88` |
| `EP9/TSBin/ijl15.dll` | `41d37bfb0a39017497e0aa373dc01f71ac9c5046c75f7cd269bee52112a5f3a1` |

Use your own installed copy of the game. The source repository excludes original
EXE/DLL files, game packages, generated game code, saves and personal settings.
The APK requires the data packages from your game installation.
Port resource overlays are generated from the user's original files during the build
and embedded in the APK.

### Castaway Stories (work in progress)

The `0.5-dev` APK includes Legacy Collection and the experimental Castaway Stories
module. Build it with both ABIs and the bundled launcher:

```powershell
$env:PORT_LAUNCHER = 'android/launcher'
python tools/build_game_apk.py --abi both
```

The optional Castaway Stories module is under development. The private R19
dual-ABI APK passed N002 gameplay, Buy mode, native saving and normal game-menu
exit on both ARM64 and ARMv7 on a Redmi Note 8 Pro with OpenGL ES. Both exits
returned code 0 and marked the Android session clean. A distinctive bar stool
bought on ARM64 survived a cold ARMv7 load with its 1727 household balance; the
Sim then used that stool. A fresh ARM64 run restored the seated Sim saved on
ARMv7, and the stool could be vacated and used again. The N002 startup backups
matched all 108 saved package hashes in both directions.
The private R20 APK also passed native system Vulkan on both ABIs on that phone:
N002 gameplay, original Save, HOME and return to the same process, and the
unsaved-input guard. ARMv7 additionally passed Buy category/item information and
native Quit with exit 0. The startup backup on ARMv7 matched all 108 packages
saved by R20 ARM64 before a clean background restart. Castaway now shares the
Base port's durable-save/background handling with the correct edition paths.
Both engines used SND with native AAudio at 48 kHz and nonzero PCM; their guest
DirectSound buffer pointers stayed zero.
Earlier builds also loaded N001 on ARM64 and retained an N001 purchase after a
cold reload. The full campaign and advanced touch controls still require
acceptance. See `STATE.md`
for exact tested builds and remaining issues.

The supported analysis input is `TSBin/SimsCS.exe`, SHA-256
`cf3a34df999fc50e73ca9b67ae1269702b903ab0cff3b5a9b64486c9adc10081`.
Keep an unchanged copy at `original/SimsCS.exe` when generating the optional
module. Its original x86 resolver is compiled to static C from a retained,
byte-verified observation graph; uncovered control-flow targets stop with a
diagnostic. The graph has bounded coverage and requires further device testing.

Castaway uses a flat `TSData` directory under `/sdcard/Sims2/castaway`, and a
separate profile under `/sdcard/Sims2/castaway-userdata`. Its texture converter
supports this layout in both folders and ZIPs. Legacy Collection data archives
do not contain the Castaway installation. Source builds use `S2_GAME_DATA` for
the Legacy overlay inputs and `S2_CASTAWAY_DATA` for the Castaway installation
(default `C:\Games\The Sims 2\Castaway Stories`). Both live-game and CAS
configuration overlays enable native EVENT queries and disable camera drift
and edge scrolling. Test/release APKs must still be built with `--abi both`.

The Android launcher shares neighborhood backup and restore with Legacy,
using each edition's separate Documents path. Two backup generations and the
clean-session guard keep a failed session from replacing the preceding backup.

Native builds can use separate output directories. Rebuild both engines before
packaging their explicit paths; the APK builder checks the ELF architecture:

```powershell
python tools/build_android.py --abi arm64 --shared --output build/castaway/native-arm64 --jobs 1
python tools/build_android.py --abi arm32 --shared --output build/castaway/native-arm32 --jobs 1
$env:PORT_LAUNCHER = 'android/launcher'
python tools/build_game_apk.py --abi both --skip-native --low-memory --library-arm64 build/castaway/native-arm64/libsims2.so --library-arm32 build/castaway/native-arm32/libsims2.so
```

`--jobs 1` also limits the native linker to one thread. The APK builder's
`--low-memory` mode hashes and compresses engines with bounded buffers, one
XZ stream at a time and a dictionary capped at 16 MiB. It keeps the same
unpacked engine bytes and independent chunk format; the APK size can differ.

### Running the development engine without a phone

Linux x86-64 (including WSL) can run the same statically recompiled functions
and compatibility runtime with native OpenGL ES in a Mesa pbuffer. This is a
diagnostic build with a silent audio sink. It needs the generated game sources,
the original installed game data and a current APK's `assets/runtime.zip`.
On Ubuntu, install `clang`, `libegl1-mesa-dev`, `libgles2-mesa-dev`,
`glslang-dev`, `zlib1g-dev`, `python3-capstone` and `python3-pefile`, then run:

```sh
python3 tools/build_desktop.py --jobs 4
python3 tools/run_desktop.py --game '/mnt/c/Games/The Sims 2/Castaway Stories' --runtime path/to/runtime.zip --screen 2340x1080 --language russian --capture
```

The runner creates a separate `build/desktop/userdata-qa-desktop-castaway`
profile. To reproduce a save, copy its `Documents` directory into that profile
before starting. The engine prints the logical game resolution and a new live
command file for each run. Append `click x y 0` at logical game coordinates,
`key 1B` to press Escape (key codes are hexadecimal), or `quit` to exit.
With `--capture`, creating `frame.request` in the QA profile captures the next
presented frame as `frame.ppm`. `tools/check_desktop_capture.py` checks the
capture helper against a real EGL context. No ADB connection is required.

After a normal build, `tools/build_desktop.py --host-only` can reuse generated
objects only when the source, common-function, compiler and object hashes still
match. An uncovered guest target produces the same diagnostic used on Android;
this mode does not add coverage or certify other chapters by itself.

The scheduler, real suspend counts, render waits and Castaway service lifetimes
can also be checked without a device. These probes compile the production C
implementations with controlled guest/GL boundaries and run real pthreads:

```sh
python3 tools/check_machine_yield.py --host
python3 tools/check_thread_suspend.py
python3 tools/check_render_sync_yield.py --host
python3 tools/check_render_wait.py --host
python3 tools/check_castaway_lifetime.py --host
```

The render-queue probe includes spurious wakeups, ring wrap, inline execution
and negative controls that deliberately lose a wakeup. An old PGO host snapshot
is optional and only provides a historical comparison binary.

## Requirements

- Android **10 / API 29 or later** on ARM64 or an experimental ARMv7 device with Thumb-2, NEON and 4 KiB pages.
- **OpenGL ES 3.2**. The app targets API 37 and includes `arm64-v8a` and `armeabi-v7a` libraries.
- The data from a compatible Legacy Collection installation, including `Base`
  and the expansion and stuff-pack folders.
- Enough storage for the original game, saves, optional converted textures and
  the app's native libraries. The APK carries both builds of the engine as XZ
  in `assets/native`. On first use it unpacks the selected engine into the app's
  files (about 191 MB for ARM64 or 154 MB for ARMv7). Texture conversion requires extra space.
- Storage access granted through the launcher; Android 11+ uses All files access.

The APK is aligned for 16 KiB pages. ARM64 native libraries use 16 KiB alignment,
and ARMv7 native libraries use 4 KiB alignment. Renderer requirements are additional
to the minimum Android version.

## Install and play

1. Install the APK from `pub` on the Android device.
2. Copy the installed PC game folder to the device, for example
   `/sdcard/Sims2/game`, preserving the `Base`, `EP1` through `EP9` and `SP`
   directory structure. The launcher can also import a ZIP of that folder.
3. Open **The Sims 2** and grant the requested storage access.
4. Select the installed game folder or its ZIP in the launcher's Game files section.
   Select the folder containing `Base` and `EP9`, rather than either subfolder.
5. For a ZIP stored without compression, choose **Play from the archive** in the
   import dialog. Keep the ZIP in its selected location. The launcher creates a
   small file index; the engine reads game files directly from the archive. A
   few compressed entries may be unpacked into a separate sidecar (up to 256 MiB);
   a fully compressed archive must be unpacked instead.
6. Choose the language and renderer and press **Play** when the launcher reports
   that the files are ready. Texture conversion works with folders and mounted ZIP archives. The launcher
   checks only one texture package; full discovery runs only when conversion starts,
   in the background with progress and cancellation. For ZIP installations the
   converted cache stays in the separate sidecar; the original ZIP is never changed.

The launcher accepts game files on a mounted SD card. Select the installed
folder or ZIP from the card in **Game files**. For FAT32 cards, copy the game
folder because FAT32 cannot hold a single ZIP of 4 GiB or more.

The engine reads its bundled EXE and DLL from private app storage, where it also
installs the port overlays. A game folder or ZIP containing the data packages
is sufficient.

The ZIP is read-only. New or modified installation files are stored separately
in the app's sidecar; original data is copied there only when actually written.
User-profile templates are copied into the writable profile on first launch,
just as for an unpacked installation. Reads, profile copies and their flushes
release guest execution so that the audio decoder can refill its stream.

The default writable profile is `/sdcard/Sims2/userdata`. Back up this directory
before replacing the app or experimenting with game modifications. Preserve the
APK signing key when building updates; a different certificate cannot update
an existing installation in place.

## Controls and settings

- Tap to interact. In Live Mode a tap checks a small area for nearby targets.
  A single object opens its actions immediately. With several objects, choose
  one from the list, which also includes the ground if the tap area hits it.
  A tap on the ground alone opens its actions directly.
- Drag one finger to pan the town or lot camera. Pinch to zoom, twist to rotate,
  and move two fingers vertically to tilt.
- Drag a Buy/Build catalog object onto the lot to preview it. The on-screen
  rotate, confirm and cancel buttons control placement; releasing a drag does
  not purchase the object. A brief two-finger world tap cancels selection.
- Hold an ordinary interface element for a right click. Hold a catalog thumbnail
  to show its description. Swipe lists, text, catalogs and category strips.
- Hold the **...** control to open grouped cheats and the editable command console.
- The **?** control in the original Options screen opens interface settings and
  gesture help. Interface scale is available in the game's Graphics Options.
- Android gamepad support includes a left-stick cursor, right-stick camera,
  trigger zoom, shoulder rotation and selection/placement buttons.
- The launcher selects game language, resolution, frame limit and supported
  renderer options. The game supports 21 language choices; the launcher UI
  supports English, Russian, German and Polish.

- Loading does not wait for the loading screens' animations: on PC the town and
  lot screens hold every loading step until their progress animation ends (about
  320 ms a step). The animations still play; on the Redmi Note 8 Pro Veronaville
  loads in 6.4-6.9 s instead of 10.2-10.6 s and a lot in 28.9 s instead of
  31.0-31.4 s. The startup screen is bound by its real work and is unchanged.
- The launcher's **Mods folder** card shows where The Sims 2 reads `.package`
  mods: `Sims2/userdata/Documents/EA Games/The Sims 2 Legacy/Downloads` in shared
  storage (subfolders work too); the launcher creates it.

**Adaptive interface is on by default.** Its checkbox in the launcher and in-game
port settings saves the choice for the next launch. **Regular UI layouts for mods**
selects the layouts targeted by most UI mods on the next launch, including when
the current UI scale would otherwise choose the compact layouts.

Family and lot thumbnails appear as their slots are filled between frames.
An individual uncached family portrait can still stall a frame.

## TS2 Extender

Enable **TS2 Extender** in the launcher's options to use the ARM64 adaptation of
[TS2 Extender 1.0.0 for Legacy Collection](https://github.com/LazyDuchess/TS2-Extender/releases/tag/1.0.0).
The switch defaults to off. The game reads the switch and the INI at startup.

- **TS2Extender.ini** opens the editor. It saves to `Sims2/userdata/TS2Extender.ini`
  in shared storage. The editor starts with the imported INI, or with the
  [upstream field names and defaults](https://github.com/LazyDuchess/TS2-Extender/blob/1.0.0/files_lc/TSBin/TS2Extender.ini).
  A saved profile INI takes precedence over the copy in the ZIP.
- **Import LC ZIP** accepts the original Legacy Collection archive and stores it
  as `Sims2/userdata/TS2Extender.zip`. While enabled, the game reads the date,
  timing and wall cutaway packages from it. The OFB uniforms fix uses its
  companion package when `FixOFBUniform` is enabled and the game loads custom
  content. Choose **Enable Custom Content** in the game's startup dialog and
  restart if the game reports that custom content is disabled.
  The port uses a file of the same name in the ordinary Downloads folder
  if the player has installed their own copy.
- On Android, `Console` enables verbose logging in `sims2.log`.
  `UIScaleResolution` sets the reference height for the port's UI scale
  when `UIScale` is enabled. The two **Sims 3 Camera** sensitivity values
  apply to the rotation and tilt gestures. **Splash** uses the image from the
  imported archive while the game starts.
- `ExtendedLua` enables additional libraries in the game's existing Lua VM.
  Mods that require the extender's additional Lua functions and script loader
  still require the Windows version. The port uses its own graphics settings
  interface and its statically compiled game code.

QA profiles keep their own INI and ZIP. The launcher switch also applies to
QA runs unless the test specifies `--es qa_ts2_extender 0` or
`--es qa_ts2_extender 1`. QA launches always skip both intro movies.

## Renderers

| Mode | Requirements and behavior |
| --- | --- |
| OpenGL ES | The port's native OpenGL ES renderer; the default. |
| Vulkan | The port's native Vulkan renderer with the system driver, offered when the launcher's probe succeeds. |
| Vulkan (Turnip / PanVK) | The same native Vulkan renderer with a compatible app-local Mesa driver; availability is checked by the launcher. |

Both renderers (`android/render`) draw the game's Direct3D 9 calls directly: the
fixed-function pipeline runs as two port shaders driven by constants. The game's
shaders come from a shader library built with the APK (`tools/build_shaderlib.py`,
from shader bytecode captured on a device); a shader the library lacks, such as a
mod's, is translated on the device when first used (Vulkan keeps the compiled
SPIR-V in the app's cache, OpenGL ES the linked program binaries). DXVK is not
used. Turnip and PanVK are optional drivers for the port's native Vulkan backend.
The original game's Direct3D 9 interface remains the compatibility boundary;
GPU operations run through the selected native OpenGL ES or Vulkan backend.

The launcher's render options apply to both renderers: game resolution (the
render scale), render upscaling (bilinear or FSR 1), FXAA, scene MSAA (2x or 4x)
and FSR 1 for interface textures. FSR 3.1 was removed because it was too slow on
phones; a profile that chose it now uses FSR 1. `ProcessVertices` and multiple
render targets work in both renderers.

Where the GPU cannot sample the game's DXT textures (Mali, and OpenGL ES on
Adreno), both renderers decode them to RGBA8 while loading unless the launcher's
**Textures** card has converted them to ETC2 or ASTC 4x4: the converted levels then
go to the GPU as they are, 4-8 times smaller. On a Redmi Note 8 Pro lot the
textures took 121 MB (ETC2) or 127 MB (ASTC) instead of 201 MB, and the process
85-88 MB (OpenGL ES) or 126-167 MB (Vulkan) less memory. ASTC keeps more detail;
ETC2 converts faster and takes less storage. Where the GPU samples DXT (BC), the
textures stay DXT and the card offers no conversion. Both Legacy and Castaway
use the native renderer selection. The retired `legacy` selection now means
native OpenGL ES, and `debug.s2.renderer=legacy` leaves the selected native
backend in place. A native renderer initialization failure stops the session
and lets the launcher offer another choice.

## Audio

The game's own mixer, EA SND inside the original executable, renders straight
into an AAudio stream in the low-latency performance mode. DirectSound is not
emulated: SND's PC output driver is replaced natively (`android/host/sims2_audio.c`),
and the stream's data callback drains a FIFO that SND fills on demand
(`android/host/audio.c`). SND mixes at the device's output rate when it lies in
SND's 11025–48000 Hz range (normally 48 kHz), so the port does not resample.
The FIFO's reserve adapts: an underrun widens it at once by how late the mixer
was, and quiet periods narrow it again. A 10 Hz high-pass at the FIFO removes
the constant offset SND leaves while the game is paused (it holds paused voices
at their last sample), so stopping or starting the stream does not click.

SND's service thread is urgent for the guest machine: the holder hands over at
its next loop back-edge, and the owner of SND's lock is served first while the
mixer waits for it. A D3D call waiting for the render thread (a
`GetRenderTargetData` screen grab, `ProcessVertices`) lends the machine to the
mixer, wherever the mixer waits in the queue, or to the owner of the lock the
mixer waits for until that owner releases it; the borrower parks its ticket,
runs, hands the machine back, and the other threads keep waiting for the
lender. A waiter sleeps on its own condition, and a release wakes only the
owner of the next ticket. Slow host work does not keep the machine: cache
write-back and truncation in `SetEndOfFile`/`FlushFileBuffers`, the unlink in
`DeleteFile`, registry writes (a writer thread, flushed before a pause or an
exit), and the memory report's `mincore`; the native QFS decoder and window
search offer the machine like the loops they replace. An urgent wait over 20 ms
logs a `[machine]` line with the holder's function, its last import or method,
the threads ahead of the mixer, the loans so far and the holder's host program
counter and return addresses (sampled with a signal); a `[machine] last 10 s`
line counts slow handoffs.

The stream closes in the background and reopens on return; the game's sounds
stay paused meanwhile. A changed output route (headphones, Bluetooth, an output
capture) reopens the stream, and a failed open is retried after 20 ms, doubling
up to 2 s. A new stream's first 200 ms (its prefill) do not count as underruns
and do not grow the device buffer. A low-latency stream whose callback stops
twice is reopened in Android's normal mode until the route changes. Each
session log has a 10-second `[audio]` summary with the latency, underruns, the
offset per channel and the mixer's response time, and a `[latency]` line with
the age of the mix when it is heard (from SND's commit to the stream's
presentation timestamp); `sims2.audio.log` in the profile records stream
events.

## Development status

Representative development checks cover startup, town and household loading,
CAS, Buy/Build/Live navigation, saving/loading, touch input, audio and app resume
on selected Mali, Adreno and PowerVR devices. These checks do not establish
whole-game completion or compatibility with every phone, GPU, locale or mod.
First-use shader compilation, original UI callbacks and asset loading can still
stall. This is a development release; the APK has debugging disabled
(`android:debuggable="false"`). Developer tools that use `run-as`, including
`--push-lib`, require a separate debuggable APK.

## Build requirements

The current build scripts target **Windows with PowerShell** and require:

- Python 3.13 or later, Git, and the packages in `requirements.txt`.
- Android SDK build-tools **37.0.0**, platform **android-37.2**, platform-tools,
  and Android NDK **27.2.12479018**.
- JDK 24; set `JAVA_HOME` to its installation directory.
- The compatible original game installed at `C:/Games/The Sims 2 Legacy`.
  `tools/build_overlay.py` currently uses this fixed path. If you keep the game
  elsewhere, update its `GAME` constant and `port.json` consistently.
- A signing keystore at `build/android/debug.keystore`. Keep the existing key
  for updates. A new development installation may use its own key with alias
  `androiddebugkey` and the Android development passwords expected by the packager.
  Keys are never tracked by Git.

The shared launcher source is included in `android/launcher`. Set `PORT_LAUNCHER`
to use a separate compatible launcher tree. Third-party source dependencies
are pinned Git submodules under `reference`: pcrecomp, MojoShader, ASTC encoder,
etcpak and dlmalloc. The small port changes for pcrecomp,
MojoShader and the retained dlmalloc notice live in `patches/`.
Dependency origins, revisions and binary hashes are recorded in
[`dependencies.json`](dependencies.json).

The native Vulkan renderer compiles its shaders with glslang, built from the
pinned NDK's shaderc sources (`tools/build_android.py`); no other GPU runtime
is imported.

Initialize dependencies after cloning (or clone with `--recurse-submodules`):

```powershell
git submodule update --init --recursive
python -X utf8 -B tools/prepare_dependencies.py
```

The preparation tool verifies every submodule commit, applies each port patch
once and checks its resulting source hash. Repeating it is safe; unexpected
local edits or a different revision are rejected without overwriting them.
The native, lifter and texture-converter builders also prepare the dependencies
they use. `reference/dlmalloc/doc/dlalloc-2.8.6/malloc.c` retains exactly the
allocator implementation used by this port; ASTC library sources are under
`reference/astcenc/Source`.

See [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) before distributing artifacts.

### Local analysis files

The lifter reads the function and switch lists in `research/ida/`. Git holds only the files that cannot
be recreated exactly (Castaway Stories and `Sims2EP9`); the rest of `research/` is local.
With the original executables in `original/` and IDA (idalib, `import idapro`) installed:

```powershell
python -X utf8 tools/prepare_research.py          # export the missing files from IDA
python -X utf8 tools/prepare_research.py --check
python -X utf8 tools/prepare_research.py --pack research-backup.zip
python -X utf8 tools/prepare_research.py --restore research-backup.zip
```

`SimsCS.resolver.json` (Castaway Stories) is an accumulated trace and control-flow graph, not an IDA
export: keep the tracked copy or restore it from a pack. A pack also restores the exact inputs of an earlier build; a new
analysis can find a different set of functions.

## Generate and build

Run from the repository root:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt

$env:ANDROID_SDK = Join-Path $env:LOCALAPPDATA "Android\Sdk"
$env:ANDROID_NDK = Join-Path $env:ANDROID_SDK "ndk\27.2.12479018"
$env:JAVA_HOME = Read-Host "JDK 24 installation directory"

Copy-Item port.example.json port.json
New-Item -ItemType Directory -Force original | Out-Null
Copy-Item "C:/Games/The Sims 2 Legacy/EP9/TSBin/Sims2EP9.exe" original/
Copy-Item "C:/Games/The Sims 2 Legacy/EP9/TSBin/ijl15.dll" original/

python -X utf8 -B tools/lift_sims2.py --jobs 12
python -X utf8 -B tools/build_android.py --shared --jobs 12 --no-pgo
python -X utf8 -B tools/build_android.py --abi arm32 --shared --jobs 12
python -X utf8 -B tools/build_game_apk.py --skip-native
```

Create or restore `build/android/debug.keystore` before packaging. For a new
independent development key only:

```powershell
New-Item -ItemType Directory -Force build/android | Out-Null
& "$env:JAVA_HOME/bin/keytool.exe" -genkeypair -keystore build/android/debug.keystore `
    -alias androiddebugkey -storepass android -keypass android `
    -keyalg RSA -keysize 2048 -validity 10000 -dname "CN=Android Debug"
```

The lifter verifies the original PE hashes and uses the committed function and
switch catalogs. Generated C and checked PE images are local outputs under
`generated/`. The APK is written to **`build/android-game/sims2.apk`**.
The APK packager also builds resource overlays, texture conversion and the Vulkan
probe.

Existing workspaces can retain their selected PGO profile and symbol order:
`tools/build_android.py --shared --jobs 12` uses
`build/pgo/legacy.profdata` and `build/pgo/order.txt` when present.
These local optimization inputs are excluded from Git. A fresh checkout can
build with the explicit `--no-pgo` command above.

The native renderers' shader library is optional: without it they translate every
game shader on the device when first used. The game builds its shaders from its
own material text at run time, so the library is made from bytecode a device saw:
run the game once with `adb shell setprop debug.s2.shaderdump 1` (it writes the
shaders the library lacks into the profile's `shaderdump` folder), then

```powershell
python -X utf8 -B tools/build_shaderlib.py capture DEVICE_SERIAL userdata
python -X utf8 -B tools/build_shaderlib.py build
```

The capture is kept in `generated/shaders/capture` (private, like the lifted
code); `tools/build_game_apk.py` rebuilds the library when its inputs change and
packs it into the APK. Shaders it lacks, such as a mod's, are still translated on
the device. The host translator needs Visual Studio's C tools (for `clang-cl` of
the NDK); the SPIR-V comes from the NDK's `glslc`.

Installation is optional and requires an explicit target:

```powershell
python -X utf8 -B tools/build_game_apk.py --skip-native --install --serial DEVICE_SERIAL
```

Use a separate QA profile for device tests. The game skips both startup movies
when launched with a `userdata-qa-*` profile.

```powershell
adb -s DEVICE_SERIAL shell am start -n org.sims2.port/.GameActivity --es userdata userdata-qa-touch --es renderer gles
```

## Local release artifacts

Version `0.7-dev` and version code `27` are stored in
`android/app/AndroidManifest.xml`. Increase the code for subsequent published updates.

A published release is built by the full chain in `build/gen145/full` (outside
Git, like everything under `build/`): `pwsh -File build/gen145/full/start.ps1`
runs `full.sh` (stages: precheck, host checks, source freeze, dry run, snapshot
release, gates, APK check, publish). It captures the tree into a snapshot root
without `.git`, so the APK's `assets/launcher/build.json` commit comes from
`build/capture-commit.json`, which the capture stage writes from the captured
HEAD, marked `-dirty` when tracked files differ; a plain build in a Git checkout
still reads the commit with `git rev-parse`. The final stage copies the APK to
**`pub/sims2-0.6.1-dev-COMMIT.apk`** (`COMMIT` = first eight characters of HEAD,
`-dirty` appended for a tree with uncommitted changes) with a matching
`.apk.sha256`, and never overwrites.

Publishing to GitHub is a separate manual step, `build/gen145/rel/publish.py`
(outside Git as well): `plan`, `draft` and `finish` walk a draft release
(`pub/sims2-0.6.1-dev-COMMIT.apk`, the `.sha256` and the changes note), attach a
checked `update.json`, and nothing is public before that.

For a quick local artifact, package directly and name it the same way:

```powershell
$env:PORT_LAUNCHER = (Resolve-Path android/launcher).Path
python -X utf8 -B tools/build_game_apk.py --abi both --skip-native
$sims2Commit = git rev-parse --short=8 HEAD
if (git status --porcelain) { $sims2Commit += "-dirty" }
$sims2ApkName = "sims2-0.7-dev-$sims2Commit.apk"
New-Item -ItemType Directory -Force pub | Out-Null
Copy-Item build/android-game/sims2.apk (Join-Path pub $sims2ApkName)
$sims2Hash = (Get-FileHash (Join-Path pub $sims2ApkName) -Algorithm SHA256).Hash.ToLowerInvariant()
Set-Content -Encoding ascii (Join-Path pub "$sims2ApkName.sha256") "$sims2Hash  $sims2ApkName"
```

The release APK includes both ABIs. Android selects the app process ABI, and
the app unpacks that ABI's engine on first use. The ARM32 variant encodes
textures to ETC2. The bundled Vulkan drivers are for ARM64. Pass `--abi arm32`
or `--abi arm64` to `tools/build_game_apk.py` for a single-ABI development build.

`pub`, build outputs, originals, signing keys and machine-specific `port.json`
remain outside Git. These procedures create local artifacts only; publishing
happens only through the reviewed `publish.py` steps.

## Focused host checks

```powershell
python -X utf8 -B tools/check_dependencies.py
python -X utf8 -B tools/check_game_assets.py
python -X utf8 -B tools/check_game_preferences.py
python -X utf8 -B tools/check_renderer_defaults.py
python -X utf8 -B tools/check_port_options.py
python -X utf8 -B tools/check_option_warning.py
python -X utf8 -B tools/check_overlay.py
python -X utf8 -B tools/check_apk_profile.py
```

The integrated native ZIP check can be built with
`python -X utf8 -B tools/build_host_test.py tools/test_zip_game.c --output build/test/zip-game/check-zip-game --wrap void_module_exe_base --wrap fsync`
and run on a selected ARM64 device. It covers offsets above 4 GiB, bounded and
overlapped reads, independent seeks, directory metadata, mappings, profile
copies, copy-on-write and guest audio progress during a slow flush.

Additional `tools/check_*.py` scripts cover native runtime, rendering and input
contracts. Some require generated modules, original game files or a selected
physical device; they are development tools rather than a universal test suite.
`tools/check_audio_streaming.py` runs the actual audio output and SND driver C
against a simulated AAudio device (MSVC and the NDK's `clang-cl`);
`tools/check_machine_yield.py` builds an ARM64 binary for the machine hand-over,
including the audio producer's urgency and the loans to it, to run on a device;
`tools/check_file_audio_yield.py` does the same for file calls that release
the machine.

## License

Original source code written for this port and owned by the project authors is
licensed under the [GNU General Public License, version 3 only](LICENSE)
(`GPL-3.0-only`). Third-party components and game content are subject to their
respective rights holders' terms.

## Credits and third-party code

This is an independent project and is not affiliated with or endorsed by
Electronic Arts, Maxis or Valve. The Sims and related game content belong to
their respective owners. Third-party notices and retained license locations are
listed in [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md). Those licenses do
not grant redistribution rights to the original game or generated game code.

Native S Pen / stylus hover support and stylus camera dragging were contributed
by jpmorpixels (commits 6248bf6 and 2592ae2).
