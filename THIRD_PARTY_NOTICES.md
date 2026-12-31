# Third-party notices

The port retains the existing notices in submodule source files and port patches and packages
component licenses in `assets/licenses` inside the APK. Dependency hashes and
origins are recorded in [dependencies.json](dependencies.json).

| Component | License / notice location |
| --- | --- |
| pcrecomp tools and runtime | MIT; `reference/pcrecomp/LICENSE`. The submodule plus `patches/pcrecomp.patch` preserves local lifter changes on base revision `904ac3129d0c9d05efbeec19a1dce6abbe7f5d26`. |
| MojoShader | Zlib; `reference/mojoshader/LICENSE.txt`. |
| glslang (Khronos Group) | BSD-3-Clause, with some files under other permissive licenses. Compiled from the pinned Android NDK's shaderc sources into `libsims2.so` for the native Vulkan renderer's run-time shader translations; the license headers of the compiled files are collected into the APK's `assets/licenses/glslang.txt`. |
| dlmalloc | MIT-0; notice at the beginning of `reference/dlmalloc/doc/dlalloc-2.8.6/malloc.c`. |
| ASTC encoder | Apache-2.0; `reference/astcenc/LICENSE.txt`. |
| etcpak | BSD-3-Clause; `reference/etcpak/LICENSE.txt`. Its bundled `bcdec.h` is MIT OR Unlicense. |
| FidelityFX FSR 1 | MIT; retained in `android/host/fsr1.h`. |
| Snapdragon Game Super Resolution 1 | BSD-3-Clause, copyright (c) 2025, Qualcomm Innovation Center, Inc. All rights reserved. [Upstream](https://github.com/SnapdragonGameStudios/snapdragon-gsr) revision `d926f074bcb9d714e179f1ce0fcb9ee2eeb5074e`. The edge vote, the 12-tap weights and the limits of the mobile RGBA shader (`sgsr1.frag`) are used for single lookups of magnified interface textures; the changes and the license text are in `android/render/sgsr1.h`, packaged as `assets/licenses/sgsr1.txt`. |
| XZ Embedded | 0BSD; `reference/xz-embedded/COPYING`, copied into the APK as `assets/licenses/xz-embedded.txt`. Compiled unmodified into `libs2xz.so`, which unpacks the xz-packed engine library on the first start of a build (`android/unpack/unpack.c`). |
| Android NDK libc++ | Apache-2.0 WITH LLVM-exception; linked statically into `libsims2.so` (glslang is C++). The LLVM exception covers object code embedded this way. `libc++_shared.so` (the adrenotools libraries' runtime) is packaged with the NDK `NOTICE` as `assets/licenses/libcxx-ndk.txt`. |
| adrenotools and linkernsbypass | BSD-2-Clause; the pinned runtime licenses are copied into the APK (`assets/licenses/adrenotools.txt`, `linkernsbypass.txt`). They load the app-local Vulkan drivers of the native Vulkan renderer. |
| Mesa Turnip community binary | See the distribution limitation below and the APK's `assets/licenses/turnip-mesa.txt`. |
| Mesa PanVK (mali-panvk 58f2c55854 with the ports' patch; the shared reference `launcher/drivers/panvk`, SHA-256 `04bde80d…`) | Mesa MIT and the notices of the components compiled in: the reference's `NOTICE.txt`, copied into the APK as `assets/licenses/PanVK-NOTICE.txt`. Source, patch and recipe: `launcher/drivers/panvk/MANIFEST.json`. |

The bundled launcher is a source snapshot of the common launcher used by this
family of ports. Its source is retained in `android/launcher`; no separate
license grant is inferred for code without an explicit license notice.

## Known distribution limitation

The pinned Mesa Turnip 26.0.0 R8 community asset does not contain a complete
component license manifest. The packaged `turnip-mesa.txt` records that
limitation; it is not a replacement for all applicable component licenses. A
complete notice manifest and the corresponding third-party runtime
sources/build instructions must be resolved before public binary distribution.

## Game content

Original game files are excluded from the source repository. Recompiled game
code and resource overlays are derived from the original game; the licenses of
the tools and runtime do not relicense that content.

## Original hardware tool cursors (idea attribution)

Original game cursor presentation for active Android mouse and gamepad
input was implemented after reviewing the cursor idea in
[samuelcaldas/pc_decomp_ts2](https://github.com/samuelcaldas/pc_decomp_ts2),
commit `0a388f703a758c798cd5e4f9dd438b9460ea491d` (GPL-3.0), specifically
`switch/host/cursor_image.c`, cursor registry/visibility and its GLES overlay.
The Android implementation supplies its own bounded CUR/ANI parser,
registry, input-source gating and Canvas presentation for either renderer.
Cursor artwork is read from the user's installed game and is not included
in the port sources. Direct finger and pen input hide the overlay; a
separate original-cursor preference is not currently exposed. Unsupported
cursor variants use the existing fallback, and monochrome invert pixels
are approximated with white ink and a black rim.

## Performance and pressure CSV export (idea attribution)

The optional offline performance/resource export was inspired by
[Wahadinho/The-Sims-2-iOS-The-Sims-2-Legacy-Collection-for-iPad-OS](https://github.com/Wahadinho/The-Sims-2-iOS-The-Sims-2-Legacy-Collection-for-iPad-OS),
commit `715199fcf9683fd12f25a9db43f9753807af34e4` (GPL-3.0), specifically
`ios/ios_platform.m::start_perf_logger` and its five-second performance CSV.
The independently implemented `tools/summarize_frame_log.py --export-csv`
exports existing Android FPS, CPU and memory log records; no iOS logger
code, Mach APIs or runtime polling was imported. Android RSS and guest/GPU
bookkeeping are not the iOS physical-footprint metric. Available-memory
and thermal samples are not exported. Current iostat and memory records
carry reporter elapsed time, including suppressed idle ticks; memory joins
require matching times. Legacy records without elapsed time retain unknown
times and separate memory rows. Frame rows lack timestamps, so the export
must not be treated as a synchronized FPS/resource time series.

## File-descriptor accounting, root validation, PCM analysis, NDK default

Small diagnostics and tool changes followed review of
[samuelcaldas/pc_decomp_ts2](https://github.com/samuelcaldas/pc_decomp_ts2),
commit `0a388f703a758c798cd5e4f9dd438b9460ea491d` (GPL-3.0), a Switch fork.
Our live/peak atomic descriptor-counter helpers are adapted from the
algorithm and interface of its `android/host/files.c::fs_fd_opened`,
`fs_fd_closed` and `void_fs_handle_stats`; ownership instrumentation,
including retained read-cache duplicates, is integrated into the Android
file layer. This attribution includes the closely matching helper structure.
Counts cover runtime-owned file descriptors, not audio/driver/log/launcher
mount descriptors or a process-wide census; FD-only changes do not force
an iostat line.

The same review supplied the ideas for validating the game root before
directory creation (`void_files_init`), analyzing raw PCM captures
(`tools/analyze_pcm.py`), and a non-raising `LOCALAPPDATA` NDK default
(`tools/build_android.py`). The Android implementations retain mounted-archive
and edition semantics; root validation checks path availability, not a
complete game installation. The PCM analyzer preserves sample timing,
detects either channel, bounds PCM and spectral buffers, rejects incomplete
trailing frames, and stores the first 1024 burst positions with exact total
and omitted counts. It does not measure video skew. The NDK resolver retains
the Windows toolchain route. These changes remain under this repository's
GPL-3.0 license. No Switch descriptor cap/reopen or rename-replacement policy
was adopted.

## Mapped-view VirtualFree rejection (idea attribution)

The mapped-view rejection idea in `memory.c::void_vm_free` / `void_vm_map_file`
of [samuelcaldas/pc_decomp_ts2](https://github.com/samuelcaldas/pc_decomp_ts2),
commit `0a388f703a758c798cd5e4f9dd438b9460ea491d` (GPL-3.0), inspired a narrow,
independent Android implementation. It uses our existing file-backing metadata
to reject VirtualFree decommit/release of mapped views on both 4 KiB and
16 KiB hosts, retaining the separate UnmapViewOfFile release path. Windows API
behavior was checked directly. No fork code or Switch memory abstraction was copied.

## GLES linker validation and presentation status

Adapted the startup shader-source sharing probe idea from
[samuelcaldas/pc_decomp_ts2](https://github.com/samuelcaldas/pc_decomp_ts2),
commit `0a388f703a758c798cd5e4f9dd438b9460ea491d` (GPL-3.0),
`android/render/s2r_gles.c::linker_publish_probe`, `linkers_share_objects`.
Our Android implementation checks every pbuffer linker in both directions,
uses a bounded monotonic startup wait and keeps shader cleanup with its creator.
The same fork's GLES/core presentation-success propagation inspired the
independent GLES/Vulkan status return and displayed-frame callback gating.
Vulkan retains its full frame epilogue, including on rejected presentations;
the fork's Switch-specific early return was not adopted.
