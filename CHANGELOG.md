# Changelog

All notable changes to unity-skills, newest first. Commits are listed with
their full subjects from the repository history; the UNI-400 entry is the
documentation release this file is part of.

## Scenario layer (harness-port P5)

- New opt-in layer `scenario` (`publish.sh --with-scenario` / `--layers ...,scenario`, persisted in
  `unity-harness.json`; needs `harness`; `unity-skill --with-scenario`): skills `scenario-video-proof` and
  `unity-blender-environment-pipeline`, tools under `tools/unity-harness/scenario/` (`kimodo/` incl. `loop_trim.py
  --selftest`, `voice/gen_voice.py` with the `scenario.voices` map, `proof/mux_audio.py`). Tools only; no C# runtime.
- Prefab atlas (`tools/unity-harness/atlas/`, harness layer): groups from `unity-harness.json` `atlas.packs`,
  overrides in `<unityProject>/docs/prefab-atlas/overrides.json`.
- `publish-smoke` publishes with `--with-scenario`, then republishes plain and requires an unchanged inventory.

## Agent harness (harness-port P3)

- `unity-skill [--agent omp|claude|codex|opencode] <name>` (replaces the `PROOF_AGENT` env var) now also writes
  `unity-harness.json` from `harness/templates/unity-harness.json`, writes `.omp/config.yml` (`ignoredSkills: ponytail*`,
  `includeSkills: unity-*, asset-gen`) for omp, installs the Unity CLI skill with `unity skill install codex --local`
  (`.agents/skills/unity-cli`; `claude-code` → `.claude/skills/unity-cli` for `--agent claude`), runs
  `wiki.py gen`, and makes the first commit: `git init -b main`, Unity ignores, `git lfs track *.fbx *.wav *.png *.psd`,
  and it fails if `Library/` is tracked. Install it on PATH with `ln -s <unity-skills>/unity-skill ~/.local/bin/unity-skill`.
- The harness layer appends a "Project facts" section (`harness/templates/AGENTS.md`: POV camera, proof procedure,
  lane folders) to the seeded `AGENTS.md`/`CLAUDE.md`.
- `publish.sh` removes directories a stale-path delete leaves empty, so dropping a layer leaves no empty dirs.
- Development proof on Pipeline 0.7 (`proof_loop.py verify` passes again): `SceneBuilder.BuildPlayer` sets
  `EditorUserBuildSettings.development` for the build (Pipeline 0.7 reads that flag, not the `BuildOptions`, and
  otherwise strips its runtime server), reads `unity build`'s forwarded `-buildOutput`/`-buildTarget`, and
  `proof_loop.py` accepts the 0.7 command envelope (no nested `data.success`). `engines/unity.md` step 4 uses
  `unity run --log-file ... -- -executeMethod` (CLI 1.0 beta.12 rejects `--executeMethod`).

## Agent harness (harness-port P2)

- Docs pipeline published to `tools/unity-harness/docs/` (`wiki.py` gen/bootstrap/fill/sync/drift, `learn.py`,
  `install-hook.sh`, `test_pipeline.py`), ported from VR_Dyslexia and made project-generic: paths and model come from
  `unity-harness.json` (`unityProject`, `docs.genDocs|model|codeRoot|rootPaths`), single-repo and nested-repo layouts.
  Project gen kinds go in an optional `tools/wiki_ext.py` (subclass `wiki.Gen`, reassign `wiki.page_specs` / prompts);
  `docs/plans/harness-port-vr-wiki_ext.py` is the VR_Dyslexia draft for P4 (reproduces its gen output byte-for-byte).
  `learn.py` derives the omp session dir from the repo path and drops the VR seed rules.
- The harness layer seeds `PROJECT_MAP.md`, `docs/learnings.yaml`, and `docs/wiki/{index,AGENTS}.md` into the Unity
  project when absent (user-owned, never managed) and adds `Proof/` and `__pycache__/` to `.gitignore`.
- Docs: `setup.md` gains the per-host harness-layer table; `README.md` lists `harness/`; the video-proof skill says to
  run `unity command editor_stop` after a killed `proof.sh`.

## Agent harness (harness-port P1)

- New Editor-only asmdef `UnitySkills.Harness.Editor` (`engines/Editor/Harness/`, references `Unity.Pipeline`
  plus the URP assemblies, which Unity skips when URP is absent; `UNITY_SKILLS_URP` via `versionDefines`). `ProofRecorder` records Play Mode from
  several cameras on a stepped clock to `<out>/<cam>/%04d.png`, `done.txt`, `motion.csv`, and
  `motion_meshes.json`; `[CliCommand("proof_record")]` exposes it. The harness layer stages it under
  `.unity-skills/source/Editor/Harness/`; the proof-loop layer no longer ships it.
- `tools/unity-harness/proof.sh <slug> <seconds> [cams]`: Play → record → stop → hstack MP4 + palette GIF →
  motion check, fail-fast with wall-clock caps (600 s for `done.txt`, 60 s without a new frame). The recorder turns on
  `Application.runInBackground` while it records (restored after), since an unfocused Editor otherwise pauses Play Mode.
- Unity Pipeline `0.7.0-exp.1` is now the default (`unity-skill`); the Unity CLI 1.0.0-beta.12 refuses
  command arguments against Pipeline < 0.6. 0.7 removed `RuntimePipelineManager`, so `SceneBuilder` now turns on
  `RuntimePipelineConfig.enableInBuilds` and `ProofPipelineBootstrap` calls `RuntimePipelineBootstrap.Bootstrap()`.
- Fixed the proof-loop runtime's 6000.4 warnings (`FindFirstObjectByType` → `FindAnyObjectByType`, unused `_startReason`).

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
