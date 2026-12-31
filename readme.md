# The Sims 2 for Android

An unofficial Android port of **The Sims 2 Legacy Collection**, **The Sims Castaway
Stories**, **The Sims Pet Stories** and **The Sims Life Stories**. The original x86
code is statically recompiled to C and built for ARM64 and ARMv7, with a Win32
compatibility runtime, native OpenGL ES and Vulkan renderers, touch controls,
gamepad input and an Android launcher. One APK can contain all four editions and
both `arm64-v8a` and `armeabi-v7a`.

Current version: **1.0-release**, version code **29**
(`android/app/AndroidManifest.xml`).

Repository: [phys-winner/pc_decomp_ts2](https://github.com/phys-winner/pc_decomp_ts2).

## Game versions and files

Use your own installed PC games. Each edition needs its own data; a Legacy
Collection installation does not include the Stories games. Select the root
containing the directories shown below, preserving their contents.

| Edition | Pinned version / input | Game data root on Android | Writable profile on Android |
| --- | --- | --- | --- |
| Legacy Collection | Steam build 18015495, `EP9/TSBin/Sims2EP9.exe` | `/sdcard/Sims2/game` (`Base`, `EP1`–`EP9`, stuff-pack folders) | `/sdcard/Sims2/userdata` |
| Castaway Stories | 2008 edition, `TSBin/SimsCS.exe` | `/sdcard/Sims2/castaway` (`TSData`) | `/sdcard/Sims2/castaway-userdata` |
| Pet Stories | 2007 edition, `TSBin/SimsPS.exe` | `/sdcard/Sims2/petstories` (`TSData`) | `/sdcard/Sims2/petstories-userdata` |
| Life Stories | 2007 edition, `TSBin/SimsLS.exe` | `/sdcard/Sims2/lifestories` (`TSData`) | `/sdcard/Sims2/lifestories-userdata` |

These are default locations; the launcher can select another game folder or ZIP.
The year labels do not establish compatibility with every executable revision.
Source builds verify the following SHA-256 hashes against `port.example.json`
and the edition configurations in `config/`:

| Build input in `original/` | SHA-256 |
| --- | --- |
| `Sims2EP9.exe` | `7b65c2e8cb3100368d3e10db422768d99ef07169a7cee3aa30e6908aefd0ea88` |
| `ijl15.dll` | `41d37bfb0a39017497e0aa373dc01f71ac9c5046c75f7cd269bee52112a5f3a1` |
| `SimsCS.exe` | `cf3a34df999fc50e73ca9b67ae1269702b903ab0cff3b5a9b64486c9adc10081` |
| `SimsPS.exe` (UPX 4.2.4 decompressed) | `d222cf42ac224c15d5f8b0996b180feb506ea52188008693a507c51e8c72551b` |
| `SimsLS.exe` | `279ec7aff8858ae1eccb637bff9f757f2a0de4021c7262d09f81647f348e56f5` |

`config/PetStories.json` also records the packed Pet Stories executable hash:
`d515b7a32258f795d2f2ef99b5f3f9125eb63560309245cd2c2129599b4dadc1`.
Do not substitute that packed file for the decompressed lift input.

The APK packages the selected editions' runtime files and port overlays in
`assets/runtime.zip`; they are installed into private app storage. Playing needs
the data packages, rather than a second copy of the EXE/DLL on shared storage.
The repository excludes original game binaries, packages, generated game code,
saves, signing keys and personal settings. Other Legacy executable revisions,
disc releases, Ultimate Collection and arbitrary mods are not verified here.

## Install and play

The manifest requires **Android 8.0 / API 26 or later** and **OpenGL ES 3.1**.
These are declared minimum requirements, not a guarantee for every device.
ARMv7 builds use Thumb-2 and NEON. Allow room for the original game data, saves,
the extracted native engine and optional texture caches; sizes vary by edition
and build. Engines are packed under `assets/native` and extracted for the app's ABI.

1. Install the APK. For an update, keep the same signing certificate and use
   `adb -s DEVICE_SERIAL install -r build/android-game/sims2.apk` if installing by ADB.
2. Open **The Sims 2**, grant storage access, and select the edition.
   Android 11 and later use All files access.
3. In **Game files**, select the installed game folder or import its ZIP.
   Legacy's root contains `Base` and `EP9`; each Stories root contains `TSData`.
4. For a suitable ZIP stored without compression, choose **Play from the archive**.
   Keep that ZIP where it was selected. Compressed entries may require extraction;
   a fully compressed installation should be unpacked instead.
5. Choose the game language and renderer, then press **Play** when the files are ready.

Mounted SD cards can hold the folder or ZIP. On FAT32 use a folder if the ZIP
would reach the filesystem's 4 GiB file-size limit. Mounted archives remain
read-only: installation changes and converted textures go into a separate sidecar.
Profile templates are copied into the writable profile on first use.

The launcher's **Textures** card can convert unsupported DXT textures to ETC2
or ASTC 4x4; ASTC encoding is available in the 64-bit app. Without a usable
converted level, unsupported DXT is decoded while loading. Conversion supports
folders and mounted ZIPs, runs with progress and cancellation, and needs extra
storage. GPUs that sample DXT directly do not need this conversion.

Save through the game's own menu. Back up the entire edition profile before
replacing the app or experimenting with mods. The launcher offers save import
and export for each edition. Its mods-folder cards show each edition's Downloads
directory; Legacy's is
`/sdcard/Sims2/userdata/Documents/EA Games/The Sims 2 Legacy/Downloads`.

## Controls

### Touch, mouse and pen

- Tap to interact. In Live Mode the nearby-target chooser can distinguish objects
  around a tap; a lone target opens its actions directly.
- Drag one finger to pan the town or lot camera. Pinch to zoom, twist to rotate,
  and move two fingers vertically together to tilt.
- Drag a Buy/Build catalog object onto the lot to preview it. Use the on-screen
  rotate, place and cancel buttons; releasing the drag does not buy it.
  A short simultaneous two-finger tap cancels a placement or building tool.
- Hold an interface control for a right click; hold a catalog thumbnail for its
  description. Swipe lists, text and catalogs to scroll.
- Building tools apply on release. The contextual **Remove** and area buttons
  expose the original tool's modifier actions. Hold and release flooring or
  wallpaper to fill an area; a second finger or Back cancels preparation.
- Hold **...** for grouped cheats and an editable command console. **?** in the
  original Options screen opens port interface settings and gesture help.
  Interface scale is in the game's Graphics Options.
- A mouse or hovering pen moves the pointer; pen contact clicks. The pen side
  button provides right click, and a pen drag pans where a finger drag pans.

### Town decorations

Legacy and Castaway have a town-decoration mode; Pet and Life Stories do not.
Open the decorations panel and use the Hand to tap an existing decoration.
The held decoration has left/right turn buttons, place, cancel and **Remove**.
For a new catalog decoration, a tap or drag only moves the preview: turn it, then
place it with the check mark, or drop it with cancel. The next copy stays in the
hand and needs a new place first. Remove is not shown for a new decoration.

With an empty Hand, **Remove** toggles removal by tapping decorations. Press it
again or use Back to leave that mode; dragging still pans the camera.
The original game decides which overlapping decoration is selected. Some visible
elements are not pickable. Use the game's undo/redo controls for decoration edits.
Cancel or Back cancels a held placement but can retain a changed angle, as in
the original game.

### Gamepad

Left stick moves the pointer; press it for precision. A selects or places,
B cancels/goes Back, X right-clicks and Y pauses. Right stick pans; hold it
pressed to tilt. Triggers zoom, and shoulders rotate the camera or held object.
The D-pad scrolls a list under the pointer. Start opens interface settings;
Select shows controller help. These bindings are implemented in
`android/app/src/org/sims2/port/GamepadLayer.java`; device coverage is limited.

## Settings

### Interface and graphics

**Interface image filter** offers Off, FSR 1 and **SGSR 1 (default)**. An existing
explicit Off or FSR 1 choice is retained. The interface image filter is separate
from scene upscaling and text rendering, and has GLES and Vulkan implementations.

| Renderer | Selection |
| --- | --- |
| OpenGL ES | Native renderer; default. |
| Vulkan | Native renderer with the system driver; offered after the launcher probe succeeds. |
| Vulkan (Turnip / PanVK) | Native Vulkan with a compatible app-local Mesa driver, subject to the launcher's checks. Bundled drivers are ARM64. |

Both native renderers implement the game's Direct3D 9 boundary in `android/render`.
DXVK is not used. Shaders missing from the optional precompiled library are
translated on the device when first used. A successful renderer probe checks
startup capability, not every game scene; select OpenGL ES if Vulkan is unstable.

Scene options include render resolution, bilinear or FSR 1 upscaling, FXAA and
2x/4x MSAA. FXAA and MSAA default to off; scene upscaling defaults to bilinear.
Render resolution defaults to 100%; the frame-limit choice defaults to the
game's setting, with a native fallback of 60 FPS. Lower scene resolution can
reduce GPU work. Language choices depend on the selected installation's resources;
the launcher configuration includes 21 interface languages.

**Adaptive interface** defaults to on. It adjusts layouts and limits the effective
UI scale when needed to fit windows. The launcher and in-game port settings save
the choice. **Regular UI layouts for mods** selects the layouts commonly targeted
by UI mods on the next launch. Feature availability follows the selected edition.

### Backups

**Back up neighborhoods** defaults to on. Each edition uses its own profile and
Documents directory. The launcher retains two neighborhood backup generations
under the profile's `Backups` directory and offers restoration while the game is
stopped. A session that did not end cleanly prevents the next startup from
replacing the preceding backup. These are neighborhood backups, not a complete
replacement for copying the profile yourself.

### TS2 Extender (Legacy)

The launcher's **TS2 Extender** switch defaults to off. This is the port's
adaptation of LazyDuchess's TS2 Extender 1.0.0 LC hooks, not a Windows DLL loader.
Its INI editor and LC ZIP import store `TS2Extender.ini` and `TS2Extender.zip`
in the Legacy profile. The profile INI takes precedence over the imported copy.
The OFB uniforms package requires custom content enabled in the original game.
ExtendedLua exposes additional libraries in the existing Lua VM; mods requiring
the Windows extender's additional functions or script loader are not supported
by that switch alone. The adapted hooks are in
`android/host/sims2_extender.c`.

## Limitations

These problems are known in this release. It was tested on a limited number of
phones, and the test coverage differs between the editions.

**Speed, sound and picture**

- Loading, first-use shader compilation and new portraits can cause stalls. Busy
  lots stay slow on weak phones, Pet Stories most of all.
- On some phones with Mali-G51 graphics, Pet Stories can stop after a few
  minutes on Vulkan, even while paused. Keep the default OpenGL ES renderer there.
- The interface image filter is off by default on Mali-T830 because of its cost.
  It also makes the menus slower on Mali-G51.
- Writing a character file during a save can interrupt the sound for 0.2 to
  0.3 seconds.
- Lowering the render resolution in a loaded town can leave the old shoreline
  visible until the town is loaded again.
- Pressing Home during a cold start can end in Android's "not responding" dialog
  or a blank picture for a moment.

**Legacy**

- The witch clothing catalogue can pause the game for about ten seconds, once
  per launch.
- The mod-conflict report does not name the winning mod, because the loading
  order of the original game is not established.

**Castaway, Pet and Life Stories**

- The town and family editors of Pet and Life Stories keep the original 800x600
  layout. Their family editor window cannot be dragged with the camera gesture.
- Changing the interface scale restarts the graphics device and can pause the
  game for about a second.
- The first Building a Home lesson in Pet Stories can load for a long time while
  the game creates missing residents.
- Back does not close the seven-step introduction of Life Stories.
- A room near the edge of a lot once failed to build in Life Stories; the cause
  is unknown.

**Touch and windows**

- Android limits the area in which a game can block the Back gesture, so a swipe
  from the edge can open the port settings.
- In split screen, pinch zoom, the picture borders, starting in a small pane and
  the controls near the Wants panel have known problems.
- Some water, terrain, roof and floor-level tools apply their change when the
  finger is lifted and cannot be cancelled.

The normal manifest disables debugging. Tools using `run-as`, including
`--push-lib`, need a separate debuggable development APK. Keep QA profiles
separate from player saves.

## Build

Run the Windows tools from the repository root with Python 3.13+, Git, the
packages in `requirements.txt`, JDK 24, Android build-tools **37.0.0**, platform
**android-37.2**, platform-tools and NDK **27.2.12479018**. Set `ANDROID_SDK`,
`ANDROID_NDK` and `JAVA_HOME` for your installation. Keep the signing key at
`build/android/debug.keystore`; replacing it prevents in-place updates of APKs
signed with the previous key.

```powershell
git submodule update --init --recursive
python -m pip install -r requirements.txt
python -X utf8 -B tools/prepare_dependencies.py
Copy-Item port.example.json port.json
```

Edit the local `port.json` and place the matching inputs listed above in
`original/`. Dependency revisions and hashes are pinned in
[`dependencies.json`](dependencies.json); port patches live in `patches/`.
`tools/prepare_dependencies.py` rejects unexpected edits rather than overwriting
them. Keep generated sources out of Git and do not hand-edit them.

Overlay inputs use `S2_GAME_DATA` (default `C:/Games/The Sims 2 Legacy`) and
`S2_CASTAWAY_DATA` (default `C:/Games/The Sims 2/Castaway Stories`). Stories
material overlays also read `S2_PETSTORIES_DATA` and `S2_LIFESTORIES_DATA`, defaulting
to `C:/Games/The Sims 2/Pet Stories` and `C:/Games/The Sims 2/Life Stories`.
These variables select installed PC data, not Android profiles.

The analysis inputs live in `research/ida`. With the original images and IDA's
`idapro` module installed, `tools/prepare_research.py` exports missing research;
`--check` validates it and `--pack`/`--restore` save or restore an analysis archive.
Keep the tracked Castaway resolver graph; it is not recreated by an IDA export.

Generate and build Legacy plus Castaway, then the separate Pet Stories module:

```powershell
python -X utf8 -B tools/lift_sims2.py --jobs 6
python -X utf8 -B tools/lift_sims2.py --module SimsPS --jobs 6
foreach ($abi in 'arm64', 'arm32') {
    python -X utf8 -B tools/build_android.py --abi $abi --shared --jobs 6 --no-pgo
    python -X utf8 -B tools/build_petstories_module.py --abi $abi --jobs 6
    python -X utf8 -B tools/build_petstories_engine.py --abi $abi --shared --jobs 6
}
```

Life Stories currently also requires the local `build/gen101/ls3/ls_common.py`
and its lift setup; that helper is outside Git. Its module/engine tools are
`tools/build_lifestories_module.py` (`--lift-only`, then module compilation for
each `--abi`) and `tools/build_lifestories_engine.py` (`--shared`, `--abi`,
`--jobs`, `--output-dir`). This is a reproducibility limitation for a fresh clone.
Rebuild its lifted modules and both engines before packaging. The example below
uses the engine builders' existing default output locations.

Package all four editions explicitly; merely passing `--abi both` includes
Legacy and Castaway, but does not opt in Pet or Life Stories:

```powershell
$env:PORT_LAUNCHER = 'android/launcher'
python -X utf8 -B tools/build_game_apk.py --abi both --skip-native --low-memory `
    --petstories-engine-arm64 build/arm64-shared-petstories/libsimsps.so `
    --petstories-engine-arm32 build/arm32-shared-petstories/libsimsps.so `
    --lifestories-engine-arm64 build/gen101/ls3/native/shared/libsimsls.so `
    --lifestories-engine-arm32 build/gen102/ls6/native/arm32/shared/libsimsls.so
```

Only use `--skip-native` after rebuilding every selected engine for both ABIs
from the current sources. The packager validates ELF architectures and Stories
edition contracts. It builds overlays, texture-conversion support, the Vulkan
probe and the optional shader library, and writes `build/android-game/sims2.apk`.
It replaces its APK work directory on each run. `--work-dir` selects an isolated
directory under `build/`; `--library-arm64` and `--library-arm32` select explicit
Legacy/combined engine paths. `--low-memory` limits packaging work and uses
sequential XZ compression with a dictionary capped at 16 MiB.

Single-ABI APKs (`--abi arm64` or `--abi arm32`) are development artifacts.
Deliverables must have both native library directories and both ABIs' packed
engine assets. `pub/`, local build/release scripts, PGO profiles, originals,
generated code and machine-specific `port.json` are outside Git. Packaging is
not publishing a release.

### Desktop diagnostics

Linux x86-64/WSL can run the Legacy or Castaway diagnostic engine with Mesa GLES
and silent audio. It needs generated sources, original game data, a matching
`runtime.zip`, clang, EGL/GLES development headers, glslang and zlib development
packages, plus the Python dependencies.

```sh
python3 tools/build_desktop.py --jobs 4
python3 tools/run_desktop.py --edition castaway --game '/mnt/c/Games/The Sims 2/Castaway Stories' --runtime build/android-game/assets/runtime.zip --capture
```

The default Castaway QA profile is `build/desktop/userdata-qa-desktop-castaway`.
With `--capture`, a `frame.request` there requests `frame.ppm` on the next present.
`--host-only` on the builder reuses generated objects only after receipt/hash
validation. An uncovered guest target stops with a diagnostic; desktop execution
does not extend control-flow coverage or certify Android behavior.

## Checks

There is no universal test command. Focused `tools/check_*.py` checks may need
original files, generated modules, a compiler or an explicitly selected device.
Examples for the relevant areas:

```powershell
python -X utf8 -B tools/check_dependencies.py
python -X utf8 -B tools/check_game_assets.py
python -X utf8 -B tools/check_game_preferences.py
python -X utf8 -B tools/check_renderer_defaults.py
python -X utf8 -B tools/check_port_options.py
python -X utf8 -B tools/check_ui_image_filter.py
python -X utf8 -B tools/check_town_decoration.py
python -X utf8 -B tools/check_neighborhood_backup.py
```

Inspect the final APK ZIP for `lib/arm64-v8a/`, `lib/armeabi-v7a/` and
`assets/native/`, including every selected edition's engines for both ABIs.
Host checks and APK inspection do not replace device tests.
For a separate Legacy QA profile:

```powershell
adb -s DEVICE_SERIAL shell am start -n org.sims2.port/.GameActivity --es userdata userdata-qa-touch --es renderer gles
```

QA profiles skip startup movies. Game logs are `<profile>/sims2.log`;
`sims2.audio.log` records audio stream events. Keep tests away from player saves.

## License

Original source code written for this port and owned by the project authors is
licensed under the [GNU General Public License, version 3 only](LICENSE)
(`GPL-3.0-only`). Third-party components and game content retain their respective
rights holders' terms. Their licenses do not grant redistribution rights to
original game content or generated game code.

## Credits and third-party code

This independent project is not affiliated with or endorsed by Electronic Arts,
Maxis or Valve. The Sims and related content belong to their respective owners.
Dependency origins, retained licenses and port adaptations are listed in
[`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) and
[`dependencies.json`](dependencies.json).

Native S Pen/stylus hover and camera dragging were contributed by jpmorpixels
(commits 6248bf6 and 2592ae2).
