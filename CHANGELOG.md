# Changelog

All notable changes to unity-skills, newest first. Commits are listed with
their full subjects from the repository history; the UNI-400 entry is the
documentation release this file is part of.

## Agent harness (harness-port P0)

- New `harness/` payload: the 7-agent omp roster (`agents/`, model pins Opus 5.5 for
  Engineer/Director/SetBuilder/Staging, Sonnet 5.5 for Props/CameraLights/Proof), shared rules
  (`rules/unity-harness.md` for every agent, `rules/unity-coordinator.md` for the main session),
  six skills (`unity-video-proof` plus the scene-capture, stale-bake, C# tool-selection,
  architecture, and design-system skills), and `tools/` (`unity-watchdog.sh`, `proof/motion_check.py`).
- `publish.sh --layers proof-loop,harness` (default both). An explicit `--layers` is saved in the
  consumer's `unity-harness.json`, which also supplies `unityProject`. omp gets `.omp/agents/` and
  `.omp/rules/`. Other hosts get the skills and tools, and the shared rules are appended to the seeded manifest.
- Every receipt path that is no longer published is deleted (hash-guarded), not only the
  asset-gen and source prefixes.
- `AGENTS.md`/`CLAUDE.md` is seeded only when absent and is no longer managed, so user edits survive.
  The publisher no longer gitignores `.omp`, `.claude`, `.agents`, `.opencode`, or the manifest;
  consumers commit the payload and the receipt.
- `publish-smoke` now checks harness files by layer and that a user-edited manifest is unchanged after a republish.

## Unity Pipeline runner transport

- `proof_loop.py verify` now launches the Development Player with
  `--frames-dir` and drives readiness, state, and action through bounded
  `unity --json command --runtime-path ...` calls.
- `probe --expect-refused` can validate the absence of a Pipeline runtime
  descriptor in a release Player.
- Added `ProofPipelineBootstrap`, `ProofPipelineCommands`, and the isolated
  `Runtime/Pipeline/UnitySkills.Pipeline.asmdef`; the generated proof scene
  exposes `runtime_status`, `proof_state`, and `proof_action`.
- The Unity Pipeline package (`com.unity.pipeline@0.5.0-exp.1`) is now a
  proof-loop package dependency. The fixed-port TCP UnityBridge remains an
  optional transport.

## UnityBridge connection cleanup

- `UnityBridge.ProcessPendingClients` now detects an orderly peer EOF with
  `Socket.Poll(0, SelectMode.SelectRead)` plus zero available bytes. A client
  that connects and closes without sending a command releases the single-client
  slot on the next main-thread pump instead of waiting for the five-second
  request deadline. Silent connected clients still use that deadline.

## UNI-400 — documentation and release record (feature/uni-400-docs)

- Added the repository documentation set on top of `feature/uni-300-runner`
  (tip `206ead6`): `README.md`, `setup.md`, `CONTRIBUTING.md`, `CHANGELOG.md`,
  and `docs/PROJECT.md`; extended `.gitignore` with Python bytecode residue
  rules (`__pycache__/`, `*.pyc`).
- Documents the accepted proof run: BIND-ENV receipt (Editor `6000.4.3f1`,
  template `com.unity.template.urp-blank`, target `StandaloneOSX`, glTFast
  `6.19.0` + Newtonsoft.Json `3.2.2`, `ffmpeg`/`ffprobe`), four-host
  publish-smoke (pre- and post-proof byte-identical), Development bridge
  proof (`proof_action` false→true with position delta), 450-frame capture,
  15.000 s H.264/YUV420p video (sha256 `d5ee8a88…`), release session PID
  `76476` with refused bridge and overlapping pid-only stop, human watch-back
  ACCEPT and release interaction PASS (inspector: fauzan).
- Records the G-COST deviation: paid asset skipped by user decision; 0 paid
  calls; procedural stdlib placeholder PNG used instead.
- Documentation only — no source changes. The cleanup phase runs separately
  after docs acceptance.

## UNI-300 — finite-time proof-loop runner (`scripts/proof_loop.py`)

- `206ead6` fix(uni-300): add macOS fullscreen flags to verify/release player
  launch (`-screen-fullscreen 1 -screen-width 1280 -screen-height 720` on
  darwin, after the frames-dir arg / after player args; non-darwin argv
  unchanged). Fixes the macOS 26 occlusion stall where a covered windowed
  player blocks `CaptureScreenshotAsTexture` on the main thread.
- `8879a91` fix(uni-300): use ping round-trip for bridge readiness (avoid
  poisoning the single-client slot with connect-then-close probes).
- `9314cf4` fix(uni-300): bounded bridge readiness wait before verify probes.
- `a2d6450` fix(uni-300): place `install-source --refresh` backup outside the
  Unity project root (sibling of the project; a backup under the project root
  would be imported and duplicate the assemblies).
- `43a9b4a` fix(uni-300): move `install-source --refresh` backup outside
  `Assets/` during the import gate.
- `d1dbb96` fix(uni-300): stop forwarding reserved `-batchmode`/`-quit` to
  `unity run`.
- `5d28cae` fix(uni-300): ignore shell-guard `${VAR:?...}` and `${...}` prose
  in the unresolved-token scan (12 shell guards + 1 prose mention in the
  published guide are literal, not unresolved tokens).
- `7aaca7c` fix(uni-300): full BIND-ENV init receipt, orphan live-player
  cleanup, coverage to 95%+.
- `28fb90e` feat(uni-300): add `proof_loop.py` finite-time runner — 9
  subcommands (`init`, `command`, `publish-smoke`, `packages`,
  `install-source`, `probe`, `verify`, `release-session`, `cleanup`), Python
  stdlib only, never kills a child it did not record.

## UNI-200 — bridge, proof game, and Editor build scripts (`engines/`)

- `a838f19` feat(uni-200): Development capture — 450 frames at
  1280x720@30fps in ProofGame (per verify contract), self-quit after capture.
- `4c1aff9` fix(uni-200): SceneBuilder alpha check via
  `AssetImporter.GetAtPath` → `TextureImporter.DoesSourceTextureHaveAlpha`
  (0-arg).
- `40acac5` fix(uni-200): use `ImageConversion.DoesSourceTextureHaveAlpha`
  (superseded by `4c1aff9`; CS1501 in 6000.4.3f1).
- `ee82b09` UNI-200: state capture resolution/fps explicitly in guide.
- `236a6bf` UNI-200: hoist bridge driver to a top-level MonoBehaviour.
- `362733d` UNI-200: Unity guide, Development bridge, proof game, and Editor
  SceneBuilder.

## UNI-100 — host publisher and asset skill

- `80b4489` UNI-100: stop on hash-changed before deleting superseded managed
  files.
- `e068a89` UNI-100: host publisher (`publish.sh`, four fixed host mappings)
  + asset skill for Unity (`asset-gen/`, `prompts/runtime.md`,
  `engines/unity.md`).
