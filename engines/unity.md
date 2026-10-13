# Unity engine guide

Stack: **Unity (installed Editor, `-batchmode` automation)**, **C#**. All automation runs through the standalone `unity` CLI with `--no-banner --non-interactive`; the proof loop is driven by `scripts/proof_loop.py`, which uses only the Python standard library (finite-time subprocess + loopback sockets) and never kills a child it did not record.

The user watches by running the captured proof at 1x (a named inspector) and by driving a live release player with visible controls. Keep the loop buildable and the proof usable so each run reflects current state.

## Project shape (consumer proof project)

The source repo publishes thin payloads; the disposable proof project is environment-bound at `$UNITY_PROJECT` and must be a descendant of the marked run root `$RUN_ROOT`. The published C# lands only after the package lock exists:

```text
<consumer>/                               # = $UNITY_PROJECT
├── unity.md                               # published guide
├── .unity-skills-publish.json             # previous managed-path hashes
├── .unity-skills/source/                  # staged until packages lock
│   ├── Runtime/{UnityBridge.cs,UnityBridge.asmdef,ProofGame.cs}
│   └── Editor/{SceneBuilder.cs,UnitySkills.Editor.asmdef}
├── Packages/{manifest.json,packages-lock.json}
├── Assets/UnitySkills/Runtime|Editor/     # installed only after the lock
└── Assets/Game/{GameAssets,Generated.__staging__,Generated,Generated.__backup__}
```

- `Assets/Game/GameAssets/` — paid or user-approved PNG/GLB proof output (run-owned).
- `Assets/Game/Generated.__staging__/` — `SceneBuilder.Generate` writes ONLY here.
- `Assets/Game/Generated/` — promoted final prefabs/scenes plus an owner marker.
- `Assets/Game/Generated.__backup__/` — last-good rollback, used only during promotion.
- `Library/`, `Temp/`, `Obj/`, `Logs/`, `Builds/`, `Captures/` stay out of the source repo.

Never hard-code a machine path or an Editor version in repository content. The `unity` CLI, installed Editor, architecture, build target, package versions, player executables, `ffmpeg`/`ffprobe`, and project-creation template are execution-environment **bindings** resolved by `BIND-ENV` and recorded in `$RUN_ROOT/environment.txt`.

## Scenes are generated at build time, not by hand

Write scenes and prefabs through the Editor-only `SceneBuilder` static methods; never hand-edit Unity YAML (`*.unity`, `*.prefab`, `*.meta`). Two separate Editor calls, matching the UNI-300 chain exactly:

- `UnitySkills.Editor.SceneBuilder.Generate` — validates imports, builds prefabs (`PrefabUtility`) and a scene (`EditorSceneManager`) into `Assets/Game/Generated.__staging__`, then promotes staging → `Assets/Game/Generated` with an owner marker, a last-good backup, and rollback on failure. It then registers the playable scene in `EditorBuildSettings`.
- `UnitySkills.Editor.SceneBuilder.Validate` — a SEPARATE Editor call. It validates imported PNG (alpha channel + dimensions) and GLB (mesh, material, scale, animation clips). Missing or failed imports block generation (nonzero exit).

`BuildDevelopment` / `BuildRelease` are the player-build entry points the bounded build command invokes (`--execute-method UnitySkills.Editor.SceneBuilder.BuildDevelopment` / `.BuildRelease`).

### Silent failures (each fails with no error)

Unity batch mode exits **0 even when the method wrote nothing** — a bad import, an empty asset dir, a skipped GLB, or a scene that never saved still logs a clean-looking exit. Never trust the process exit code alone; verify the artifacts you asked for:

- `Generate` produces `Assets/Game/Generated/Generated.unity` and prefabs. Confirm the files exist and are non-empty, and that `EditorBuildSettings` points at the live scene. `SceneBuilder.Validate` is your before/after import gate — run it and read the log line `[SceneBuilder] Validate: N PNG, M GLB imports checked`. Absence of that line means generation silently produced nothing.
- `PrefabUtility.SaveAsPrefabAsset` can drop silently if a prefab reference cycle or an unsupported component is present — instantiate the saved prefab and count nodes, like the Godot pack gate.
- `Shader.Find` returns `null` in `-batchmode` for unloaded shaders; the code back-falls to `Standard`/`Sprites/Default` and warns. A magenta quad is a sign the fallback also failed — route a FIX before trusting the proof.
- GLB import can produce a GameObject with no mesh or no material (a rig/scale quirk). `Validate` rejects those; a warning that the GLB is static (no clips) is fine.
- `GameObject.CreatePrimitive` and `AddComponent` run in the Editor; in `-batchmode` there is no visible window, so a "working" run that never opens the camera or places the cube still exits 0. Inspect the saved scene, not the log.
- The owner marker `.unity-skills-owner` decides what may be overwritten. `PromoteStagedToLive` refuses an unmarked `Generated/` or `Generated.__backup__/` root and rolls back to the last good state on any promotion failure. If a run leaves `Generated/` missing or `Generated.__backup__/` present, generation did not complete — restore and re-run.

## Runtime control (Unity Pipeline)

The proof loop controls a Development Player through Unity Pipeline's
authenticated runtime server. `SceneBuilder` turns on the project's
`RuntimePipelineConfig.enableInBuilds` and `ProofPipelineBootstrap` starts the
server through `RuntimePipelineBootstrap`. It is inert in release builds.

- Install `com.unity.pipeline@0.7.0-exp.1` before importing the source.
- The runtime server binds IPv4 loopback, writes
  `.unity-pipeline-runtime-port` beside the Player, and requires its bearer
  token. The CLI discovers the descriptor with `--runtime-path`.
- The proof commands are `runtime_status`, `proof_state`, and `proof_action`.
  State/actions run on Unity's main thread.
- The runner calls:

```bash
unity --json command --runtime-path "$DEV_PLAYER_RUNTIME_PATH" runtime_status
```

- A release Player has no active runtime server. The release gate expects
  `unity command --runtime-path ... runtime_status` to report no Pipeline
  runtime instance.

`engines/Runtime/UnityBridge.cs` remains an optional loopback JSON bridge for
consumers that need its fixed `ping`/`state`/`action` contract. `proof_loop.py`
does not depend on it.

## Resolve `BIND-ENV`

`BIND-ENV` resolves only after the source payload and the timeout runner exist. Before any publish, package, C# install, import, generation, build, or player validation it writes `$RUN_ROOT/environment.txt` with the resolved `UNITY_CLI`, Editor version/architecture, `UNITY_PROJECT` (a `$RUN_ROOT` descendant), the project-creation template, `UNITY_BUILD_TARGET`, compatible glTFast and Newtonsoft.Json package versions, and `ffmpeg`/`ffprobe`. Exact bounded discovery and creation:

```bash
: "${UNITY_CLI:?set UNITY_CLI to the standalone unity CLI executable}"
: "${UNITY_PROJECT:?set UNITY_PROJECT to a disposable proof-project path}"
: "${UNITY_BUILD_TARGET:?set UNITY_BUILD_TARGET for this workstation}"
: "${RUN_ROOT:?set RUN_ROOT to a disposable run directory}"

python3 scripts/proof_loop.py init --timeout 10 \
  --run-root "$RUN_ROOT" --project "$UNITY_PROJECT"

python3 scripts/proof_loop.py command --timeout 60 \
  --log "$RUN_ROOT/editors.json" -- \
  "$UNITY_CLI" --no-banner --non-interactive --json editors -i

python3 scripts/proof_loop.py command --timeout 30 \
  --log "$RUN_ROOT/projects-new-help.txt" -- \
  "$UNITY_CLI" --no-banner --non-interactive projects new --help

python3 scripts/proof_loop.py command --timeout 300 \
  --cwd "$(dirname "$UNITY_PROJECT")" \
  --log "$RUN_ROOT/project-create.log" -- \
  "$UNITY_CLI" --no-banner --non-interactive projects new \
  "$(basename "$UNITY_PROJECT")"

python3 scripts/proof_loop.py command --timeout 60 \
  --log "$RUN_ROOT/project-info.json" -- \
  "$UNITY_CLI" --no-banner --non-interactive --json \
  projects info "$UNITY_PROJECT"
```

`init` rejects an empty/root/source/consumer path and any `UNITY_PROJECT` outside the run root. Missing license, Editor, target module, package candidate, importer, compiler, or executable is blocking. The package lock and produced player paths are appended later; no dependent source enters `Assets/` before that lock exists.

## The feedback loop

Discover → create → publish-selected-host → lock packages (including Unity
Pipeline) → install source → import/compile → generate one approved asset →
generate/validate → build Development & release → probe Development through
`unity command` → capture 450 frames → encode/watch → release interaction +
Pipeline refusal → iterate. Every executable command below enters a finite-time
`proof_loop.py` subcommand.

### 1. Complete the four-host publisher smoke

```bash
python3 scripts/proof_loop.py publish-smoke --timeout 300 \
  --per-publish-timeout 60 \
  --publisher ./publish.sh \
  --root "$RUN_ROOT/publish-smoke"
```

For each host (Claude `CLAUDE.md`/`.claude/skills/asset-gen/SKILL.md`; Codex
`AGENTS.md`/`.agents/...`; OpenCode `AGENTS.md`/`.opencode/...`; OMP
`AGENTS.md`/`.omp/...`) the target must also contain `unity.md`, staged
`.unity-skills/source/Runtime/{UnityBridge.cs,ProofGame.cs,UnityBridge.asmdef}`,
`Runtime/Pipeline/{ProofPipelineBootstrap.cs,ProofPipelineCommands.cs,UnitySkills.Pipeline.asmdef}`,
`SceneBuilder.cs`, the Editor asmdef, and `.unity-skills-publish.json`.
Search every managed text file for unresolved `${...}` tokens; verify every
receipt path/hash; publish a second time and require byte-identical managed
inventory, sentinel, and sibling bytes.

### 2. Publish one host, lock packages, install source, and compile

```bash
PROOF_AGENT="${PROOF_AGENT:?set one of claude, codex, opencode, omp}"
GLTFAST_PACKAGE="${GLTFAST_PACKAGE:?set the bound compatible glTFast version}"
NEWTONSOFT_PACKAGE="${NEWTONSOFT_PACKAGE:?set the bound compatible Newtonsoft.Json package version}"
PIPELINE_PACKAGE="${PIPELINE_PACKAGE:?set the bound Unity Pipeline package version}"

python3 scripts/proof_loop.py command --timeout 60 \
  --log "$RUN_ROOT/proof-publish.log" -- \
  ./publish.sh --agent "$PROOF_AGENT" --out "$UNITY_PROJECT"

python3 scripts/proof_loop.py packages --timeout 300 \
  --unity-cli "$UNITY_CLI" \
  --project "$UNITY_PROJECT" \
  --package "com.unity.cloud.gltfast@$GLTFAST_PACKAGE" \
  --package "com.unity.nuget.newtonsoft-json@$NEWTONSOFT_PACKAGE" \
  --package "com.unity.pipeline@$PIPELINE_PACKAGE" \
  --receipt "$RUN_ROOT/package-lock.json"

python3 scripts/proof_loop.py install-source --timeout 30 \
  --staged "$UNITY_PROJECT/.unity-skills/source" \
  --project "$UNITY_PROJECT" \
  --require-lock "$UNITY_PROJECT/Packages/packages-lock.json" \
  --receipt "$RUN_ROOT/source-install.json"

python3 scripts/proof_loop.py command --timeout 300 \
  --log "$RUN_ROOT/import-compile.log" -- \
  "$UNITY_CLI" --no-banner --non-interactive run "$UNITY_PROJECT"
```

Receipts must prove this exact order: selected-host publish, atomic manifest update, successful package resolution and lock, declared Runtime/Editor source install into `Assets/UnitySkills`, then import/compile with zero importer/compiler errors. Initial `install-source` refuses a missing/drifted lock, extra staged file, destination collision, or C# already placed before the lock.

After a `UNI-200` FIX, refresh only the prior managed source:

```bash
python3 scripts/proof_loop.py install-source --timeout 300 \
  --refresh \
  --unity-cli "$UNITY_CLI" \
  --staged "$UNITY_PROJECT/.unity-skills/source" \
  --project "$UNITY_PROJECT" \
  --require-lock "$UNITY_PROJECT/Packages/packages-lock.json" \
  --prior-receipt "$RUN_ROOT/source-install.json" \
  --receipt "$RUN_ROOT/source-install.json" \
  --audit "$RUN_ROOT/source-refresh.json"
```

`--refresh` reads the prior canonical receipt before staging, verifies the managed marker/path hashes and unchanged user/unmanaged inventory, stages and atomically backs up/promotes only `Assets/UnitySkills/**`, and runs import/compile before commit. Success atomically replaces the canonical receipt; failure restores the exact prior tree+receipt.

### 3. Generate one approved asset

```bash
: "${ASSET_SKILL_DIR:?set to the selected published asset-gen skill}"

# Run only after G-COST approval.
python3 scripts/proof_loop.py command --timeout 1800 \
  --log "$RUN_ROOT/asset-image.log" -- \
  python3 "$ASSET_SKILL_DIR/tools/asset_gen.py" image \
  --prompt "approved proof-game asset prompt" \
  -o "$UNITY_PROJECT/Assets/Game/GameAssets/proof.png"
```

```bash
# Optional GLB route; requires separate G-COST approval.
python3 scripts/proof_loop.py command --timeout 1800 \
  --log "$RUN_ROOT/asset-glb.log" -- \
  python3 "$ASSET_SKILL_DIR/tools/asset_gen.py" glb \
  --image "$UNITY_PROJECT/Assets/Game/GameAssets/proof.png" \
  -o "$UNITY_PROJECT/Assets/Game/GameAssets/proof.glb"
```

If the paid GLB job times out, do not resubmit:

```bash
python3 scripts/proof_loop.py command --timeout 1800 \
  --log "$RUN_ROOT/asset-resume.log" -- \
  python3 "$ASSET_SKILL_DIR/tools/asset_gen.py" resume \
  -o "$UNITY_PROJECT/Assets/Game/GameAssets/proof.glb"
```

### 4. Import, generate, validate, and build

```bash
python3 scripts/proof_loop.py command --timeout 300 \
  --log "$RUN_ROOT/generate.log" -- \
  "$UNITY_CLI" --no-banner --non-interactive run "$UNITY_PROJECT" \
  --log-file "$RUN_ROOT/generate.editor.log" \
  -- -executeMethod UnitySkills.Editor.SceneBuilder.Generate

python3 scripts/proof_loop.py command --timeout 300 \
  --log "$RUN_ROOT/validate.log" -- \
  "$UNITY_CLI" --no-banner --non-interactive run "$UNITY_PROJECT" \
  --log-file "$RUN_ROOT/validate.editor.log" \
  -- -executeMethod UnitySkills.Editor.SceneBuilder.Validate

python3 scripts/proof_loop.py command --timeout 900 \
  --log "$RUN_ROOT/build-development.log" -- \
  "$UNITY_CLI" --no-banner --non-interactive build "$UNITY_PROJECT" \
  --target "$UNITY_BUILD_TARGET" \
  --execute-method UnitySkills.Editor.SceneBuilder.BuildDevelopment \
  -o "$RUN_ROOT/build-development"

python3 scripts/proof_loop.py command --timeout 900 \
  --log "$RUN_ROOT/build-release.log" -- \
  "$UNITY_CLI" --no-banner --non-interactive build "$UNITY_PROJECT" \
  --target "$UNITY_BUILD_TARGET" \
  --execute-method UnitySkills.Editor.SceneBuilder.BuildRelease \
  -o "$RUN_ROOT/build-release"
```

Resolve and append the produced executable and runtime paths to the
environment receipt:

```bash
DEV_PLAYER_EXECUTABLE="${DEV_PLAYER_EXECUTABLE:?set from the Development build result}"
RELEASE_PLAYER_EXECUTABLE="${RELEASE_PLAYER_EXECUTABLE:?set from the release build result}"
DEV_PLAYER_RUNTIME_PATH="${DEV_PLAYER_RUNTIME_PATH:?set to the Development .app/runtime descriptor root}"
RELEASE_PLAYER_RUNTIME_PATH="${RELEASE_PLAYER_RUNTIME_PATH:?set to the release .app/runtime descriptor root}"
INSPECTOR="${INSPECTOR:?set the named human inspector}"
```

### 5. Probe Development and create deterministic proof

```bash
python3 scripts/proof_loop.py verify --timeout 120 \
  --probe-timeout 5 \
  --unity-cli "$UNITY_CLI" \
  --development-player "$DEV_PLAYER_EXECUTABLE" \
  --pipeline-runtime-path "$DEV_PLAYER_RUNTIME_PATH" \
  --frames "$RUN_ROOT/captures/frames" \
  --output "$RUN_ROOT/captures/proof.mp4" \
  --receipt "$RUN_ROOT/development-proof.json"

python3 scripts/proof_loop.py command --timeout 60 \
  --log "$RUN_ROOT/ffmpeg.log" -- \
  ffmpeg -y -framerate 30 -start_number 0 \
  -i "$RUN_ROOT/captures/frames/frame%06d.png" \
  -c:v libx264 -pix_fmt yuv420p \
  "$RUN_ROOT/captures/proof-manual.mp4"

python3 scripts/proof_loop.py command --timeout 30 \
  --log "$RUN_ROOT/ffprobe.log" -- \
  ffprobe -v error -show_entries format=duration \
  -of default=noprint_wrappers=1:nokey=1 \
  "$RUN_ROOT/captures/proof-manual.mp4"
```

The driver launches the Development player with `--frames-dir`, waits for
`unity --json command --runtime-path ... runtime_status`, then records four
bounded Pipeline commands:

```text
runtime_status
proof_state
proof_action --hold 0.2
proof_state
```

Capture uses `Time.captureFramerate = 30` and
`ScreenCapture.CaptureScreenshotAsTexture` in the Development player. It
requires `frame000000.png` through `frame000449.png`, exactly 1280x720 at
30 fps with no gap/extra, a visible state change after `proof_action`, and a
readable 15-second video. The proof verifier checks the frame/video inventory
itself — the player exiting 0 means nothing; a missing, blank, or static proof
blocks.

### 6. Named Development watch and release interaction

**Human action — Development:** `$INSPECTOR` opens the video in a local player,
plays the complete 15 seconds at 1x, and inspects frames 0, 225, and 449.
Record start/middle/end observations, action response, motion/camera/scale/
material/animation/UI issues, playability, and `ACCEPT` or `FIX`.

```bash
python3 scripts/proof_loop.py release-session --timeout 60 start \
  --player "$RELEASE_PLAYER_EXECUTABLE" \
  --inspector "$INSPECTOR" \
  --receipt "$RUN_ROOT/release-session.json"
```

`start` returns only after it records the exact live player PID and installs a
60-second stop guard.

**Human action — release:** while that recorded PID is alive, `$INSPECTOR`
focuses the release player, uses visible controls for at least 15 seconds, and
records interaction, visible response, and playability in the session receipt.

Prove Pipeline exclusion while the same release PID remains alive:

```bash
python3 scripts/proof_loop.py release-session --timeout 5 status \
  --receipt "$RUN_ROOT/release-session.json" --expect-alive

python3 scripts/proof_loop.py probe --timeout 5 \
  --unity-cli "$UNITY_CLI" \
  --runtime-path "$RELEASE_PLAYER_RUNTIME_PATH" \
  --expect-refused \
  --require-live-receipt "$RUN_ROOT/release-session.json" \
  --receipt "$RUN_ROOT/release-pipeline-refused.json"

python3 scripts/proof_loop.py release-session --timeout 10 stop \
  --receipt "$RUN_ROOT/release-session.json" \
  --require-overlap "$RUN_ROOT/release-pipeline-refused.json"
```

The receipts must prove the requested Player path, PID alive before and after
the refusal probe, probe timestamp inside the PID lifetime, inspector
interaction, and termination of only that recorded PID.

For `FIX`, return to the owning lane — publisher/asset source to `UNI-100`; guide/bridge/proof C# to `UNI-200` through the exact managed-source refresh/rollback path; runner or run procedure to `UNI-300`; docs only to `UNI-400` — then replay every downstream edge and create a new proof.

### 7. Post-proof non-destructive re-publish

```bash
python3 scripts/proof_loop.py publish-smoke --timeout 300 \
  --per-publish-timeout 60 \
  --publisher ./publish.sh \
  --root "$RUN_ROOT/post-proof-publish"
```

Require the same complete host/manifest/skill/guide/source/token/receipt/idempotence/sibling/sentinel checks as step 1.

### 8. Cleanup

After docs finish, bounded run-owned cleanup (never outside `$RUN_ROOT`, never the source/consumer repo):

```bash
python3 scripts/proof_loop.py command --timeout 60 \
  --log "$RUN_ROOT/cleanup.log" -- \
  python3 scripts/proof_loop.py cleanup --timeout 50 \
  --run-root "$RUN_ROOT"
```

`cleanup` rejects `/`, the source repository, the consumer repository, empty/unmarked paths, and any path outside the run marker. It stops only receipt-recorded children, deletes only run-owned evidence/project/publish roots, confirms no source residue, and writes the final cleanup result before removing the marker.

## Quirks vs. blockers

- A non-blocking visual/gameplay quirk may ship when the player stays usable and the capture/watch-back loop makes it visible.
- Blocking (route `FIX`, never ship): setup/creation failure, destructive or unowned write, paid generation without approval, bridge exposure (non-loopback, release start, start without opt-in, or unbounded/malformed input), import/build failure, data-loss or failed rollback, unusable/blank/static proof, and a failed release interaction or non-overlapping refusal probe.
