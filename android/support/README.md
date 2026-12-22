`--shared-support` is opt-in. The normal builders and APK format retain their
monolithic path when no shared inputs are supplied.

Build the Legacy/Castaway, Pet Stories and Life Stories roots with
`--shared --shared-support --support-dir build/native-support`, for each of
`--abi arm64` and `--abi arm32`. All three builders use `tools/shader_support.py`.
Each root gets a `<root>.dependencies.json` receipt which binds its bytes to the
support library. One `libsimssupport.so` is built per ABI and reused by every root.
The C facade is versioned `SIMS_SUPPORT_1`; all C++ symbols remain hidden.
The header documents allocator ownership. The CPU state remains in each root.

Package all four editions through `tools/build_game_apk.py --abi both` with
`PORT_LAUNCHER=android/launcher` and the existing per-ABI engine arguments.
Matching dependency receipts select the graph path automatically; adding
`--shared-support` makes support mandatory for every selected root. Supply
`--skip-native` only after rebuilding both ABIs. The gen114 build lock still applies.
Historical four-edition wrapper scripts, including the test8 route, call this
same packager; their pinned historical input checks are preserved.

For other shared libraries, `--native-graph-arm64` and `--native-graph-arm32`
accept JSON of this shape (paths are relative to the spec):

```json
{"format":1,"modules":[
  {"name":"libcommon0.so","path":"arm64/libcommon0.so","contract":"example-v1"},
  {"name":"libcommon1.so","path":"arm64/libcommon1.so","contract":"example-v1"},
  {"name":"libstories.so","path":"arm64/libstories.so","contract":"example-v1",
   "editions":["castaway","petstories","lifestories"]}
]}
```

Dependencies come from actual `DT_NEEDED`. A module with project dependencies
requires `$ORIGIN`/`${ORIGIN}` RUNPATH. Edition lists are optional restrictions,
checked against actual closure; merged Legacy/Castaway roots share one closure.
Unused modules are omitted. N3a's `RECOMP_SHARE_MANIFEST` is translated into this
same graph after its existing source/hash/ELF checks; it does not add another loader.
Its source-manifest digest becomes the lifted-module contract fingerprint.

Each ABI has a canonical, versioned `graph.properties` plus the existing five-field
XZ index. The manifest binds roots, dependencies, SONAMEs, contract identifiers,
stripped hashes/sizes and stream geometry. Its SHA-256 names the generation.
NativeLibrary prepares a complete immutable dependency bundle before loading the
root's `DT_NEEDED` group; it does not preload state-importing libraries separately.
Stories NativeActivity uses the bundle directory in its classloader.

Newer `files/lib<root>.so` development overrides still work. They are checked for
ELF ABI and the exact packaged project dependency set, then copied into a separate
immutable bundle with the packaged dependencies. An old monolith cannot shadow
a graph root. Changed dependency sets require rebuilding/repackaging the graph.
Keep the graph APK installed for development overrides; a `--java-only` APK lacks
the required graph assets and cannot replace it. A loaded generation is pinned
until the process exits.

Host checks: `tools/check_native_graph.py`; actual cache, real NativeLibrary
adapter, concurrent processes, update/interruption/corruption and generation leases.
Release and Stories APK checks validate every graph payload and actual ELF closure.
Device cases are in `build/gen114/hostshare/DEVICE_PLAN.md`.

The production N3a switch RECOMP_SHARE_LIFTED=1 now publishes per-root dependency
receipts directly; the graph reads them without a separate sharing manifest.
Its publisher retains the support row. An explicit RECOMP_SHARE_MANIFEST is a
compatibility input and still passes the pinned-source checks before conversion.
Both paths select NativeGraph and refuse --java-only. Differing shader source
overlays are refused in shared-support mode; identical overlay copies are safe.

The four shader callers (d3d9_shader, d3dx9, s2r_shaderlib, s2r_vulkan) receive
the shader import flags. Core, Threads and root state_storage receive only the
same opt-in S2_SHARED_SUPPORT define for the root-owned binding below. Mojo
visibility uses DECLSPEC; glslang declarations are annotated at their normal
locations. No system header precedes a TU's _GNU_SOURCE definitions. OFF retains
the original source/flag selection and excludes state_storage.c.

The same default-OFF --shared-support switch now includes the additive
SIMS_HOST_STATE_1 C ABI: s2_host_bind_v1 and s2_host_state_v1. The original eight
SIMS_SUPPORT_1 functions are unchanged. The support module only copies a validated
process-lifetime descriptor; root CPU/x87/MMX/trace storage, machine lock and TLS
remain root-owned. The root binds once before dispatch. Common algorithms can
borrow root addresses/callbacks later; no getter or edition test enters current
MEM/dispatch/draw loops. A conflicting owner/layout is refused before guest work.
No allocator, C++ object or first-thread TLS pointer crosses this interface.
Root/Core OFF definitions stay in the original TU via state_storage.inc.

Use shader_support.audit(..., require_state=True) for new ON roots: ten exported
C functions are required. The generic graph remains backward compatible with
older shader-only support, but that eight-function binary cannot satisfy a new
root's SIMS_HOST_STATE_1 import. Include all new support/host headers and .inc in
a frozen build snapshot. Reject old differing Core/Threads overlays ON; use the
canonical runtime. Native/host fixtures and release gates are documented in
build/gen114/hostshare/STEP2.md and FOR_RELEASE.md; device gates remain separate.
