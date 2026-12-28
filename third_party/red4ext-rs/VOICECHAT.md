# red4ext-rs, patched for game patch 2.51

Cyberpunk 2077 2.51 dropped several engine functions that red4ext-rs 0.11/0.12 resolve by address
hash, so a plugin built with them stops the game at startup ("Failed to find the address for the
hash 4201325776", `CGlobalFunction_ctor`). This is a temporary copy until red4ext-rs releases
2.51 support.

Where it comes from:

- red4ext-rs: the branch of the upstream pull request for 2.51,
  https://github.com/jac3km4/red4ext-rs/pull/112, at commit
  `c67a5f9ba232e57f425bb0069fa18fa3bf84637a` (MIT, see `LICENSE`).
- `deps/RED4ext.SDK` is a git submodule of the official RED4ext.SDK at
  `f9b8e142ef2c151025190fa0ab8210f3d94429bc` (master after "Add support for game version 2.51",
  wopss/RED4ext.SDK#241). The pull request still pointed at an earlier work-in-progress commit of
  that change.

What differs from that commit:

- `src/types/rtti.rs`: the static handler registration uses the final SDK names,
  `CScriptNativeFunctionMap_NextFunctionIndex` and `CScriptNativeFunctionMap_NativeGlobals`
  (same hashes as the WIP names `CBaseFunction_RegisteredHandlerCount` and
  `CBaseFunction_StaticHandlers`).
- `Cargo.toml`: the `[workspace]` table and release metadata are removed (they only served the
  upstream tests, which are not copied).
- Not copied: `tests/`, CI files, `Cargo.lock`, agent notes.

Clone this repository with `--recursive` (or run `git submodule update --init`) to get the SDK.

Remove this folder when red4ext-rs publishes a release with 2.51 support: point
`crates/plugin/Cargo.toml` back at the upstream git tag, drop the submodule
(`git rm third_party/red4ext-rs/deps/RED4ext.SDK`) and the `exclude` in the root `Cargo.toml`.
