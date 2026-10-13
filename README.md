# unity-skills

Standalone Unity source repository for a description-to-running-game workflow:
an agentic skill that creates a disposable Unity project, publishes the runtime
payload into it, locks packages, installs C#, imports and compiles, generates
an approved asset, builds a Development and a release player, proves the game
runs through a loopback bridge, captures a deterministic video proof, and lets
a named human inspector watch it back at 1x.

This repository is the Unity sibling of the Godot skills repo. It is a **source
repo**: it publishes thin payloads (agent manifests, the `asset-gen` skill, the
engine guide, the Development bridge and Editor build scripts) into a **consumer
Unity project** that lives outside this repo. It is not itself a Unity project
root, and it contains no `ProjectSettings/` or `Assets/` tree of its own.

## What is in here

| Path | Contents |
|------|----------|
| `engines/unity.md` | Canonical engine guide: project shape, BIND-ENV, the Development loopback bridge, Generate/Validate, the full feedback loop |
| `engines/Runtime/` | Development-only loopback bridge (`UnityBridge.cs`) and proof game (`ProofGame.cs`), with `UnityBridge.asmdef` |
| `engines/Editor/` | Batch-mode scene/prefab generator and player builders (`SceneBuilder.cs`), with `UnitySkills.Editor.asmdef` |
| `unity-skill` | New-project bootstrap (`unity-skill [--agent omp] <name>`, like godot-template's `new-game.sh`): URP blank project, `unity-harness.json`, publish, packages, source install, `.agents/skills/unity-cli`, first git commit with LFS. Steps in [`setup.md`](setup.md#3-connected-bootstrap-order-package-first) |
| `publish.sh` | Non-destructive four-host publisher (`--agent claude\|codex\|opencode\|omp`, `--layers proof-loop,harness`; host/layer destinations in [`setup.md`](setup.md#layers)) |
| `prompts/runtime.md` | Rendered per-host agent manifest (published as `CLAUDE.md` / `AGENTS.md`) |
| `asset-gen/` | Paid image/GLB/video asset-generation skill (published per host under `.claude/skills/`, `.agents/skills/`, `.opencode/skills/`, `.omp/skills/`) |
| `harness/` | Agent-harness layer: omp roster (`agents/`, `.omp/agents/` on omp only), rules (`.omp/rules/` on omp, a section of the seeded manifest elsewhere), skills (per-host skills dir), tools (`tools/unity-harness/` on every host: `proof.sh`, `unity-watchdog.sh`, docs pipeline), user-owned seeds (`templates/project/`: `PROJECT_MAP.md`, `docs/learnings.yaml`, wiki index; `templates/AGENTS.md`: the manifest's "Project facts" section), and the `unity-skill` config template (`templates/unity-harness.json`) |
| `engines/Editor/Harness/` | ProofRecorder + Pipeline proof commands (harness layer, staged under `.unity-skills/source/Editor/Harness/`) |
| `scenario/` | Opt-in scenario layer (`--with-scenario`): `skills/` (`scenario-video-proof`, `unity-blender-environment-pipeline`) and `tools/` published to `tools/unity-harness/scenario/` (`kimodo/`, `voice/gen_voice.py`, `proof/mux_audio.py`) |
| `scripts/proof_loop.py` | Finite-time runner: `init`, `command`, `publish-smoke`, `packages`, `install-source`, `probe`, `verify`, `release-session`, `cleanup` (Python stdlib only) |
| `scripts/render_dir.py`, `scripts/generate_codex_metadata.py` | Publisher render helpers |
| `tests/test_proof_loop.py`, `tests/test_scenario.py` | Focused stdlib tests for the runner and the scenario layer |

## Feature summary

- **Unity-only.** No engine matrix, no Godot migration paths. Everything runs
  through the standalone `unity` CLI with `--no-banner --non-interactive`.
- **Environment binding, not hard-coding.** The `unity` CLI, installed Editor
  version/architecture, disposable project path, project template, build target,
  package versions, player executables, and `ffmpeg`/`ffprobe` are resolved by
  `BIND-ENV` into `$RUN_ROOT/environment.txt` — never baked into repository
  content.
- **Connected bootstrap order.** Publish one host → lock packages, including
  Unity Pipeline → install source into `Assets/UnitySkills` → import/compile →
  generate/validate → build Development + release → drive Development with
  `unity command` → capture 450 frames → encode → human watch-back → release
  interaction and Pipeline refusal → iterate.
- **Package-first.** C# lands in `Assets/` only after the package lock exists.
- **Proven, not claimed.** Every step records receipts under `$RUN_ROOT`; the
  proof must show a visible state change and a readable 15-second video before
  a human inspector accepts it.
- **Quirk tolerance.** Non-blocking visual/gameplay quirks may ship when the
  player stays usable and the watch-back loop makes them visible. Setup
  failures, unapproved paid generation, runtime exposure, data loss, and
  unusable proofs remain blocking.

## Getting started

- [`setup.md`](setup.md) — Unity-only standalone setup: four host destinations,
  environment binding, connected bootstrap order, and the paid-asset approval
  flow (including the exercised G-COST deviation).
- [`docs/PROJECT.md`](docs/PROJECT.md) — the feedback loop end to end, receipt
  layout, and the release record of the accepted proof run.
- [`CONTRIBUTING.md`](CONTRIBUTING.md) — contributor rules: exact commands,
  silent-failure handling, the Unity Pipeline runtime contract, optional TCP
  bridge behavior, Generate/Validate + rollback, and quirk policy.
- [`CHANGELOG.md`](CHANGELOG.md) — per-lane change history (UNI-100, UNI-200,
  UNI-300, UNI-400).

## Quick reference

The whole loop is driven by `scripts/proof_loop.py`; every command is bounded
by a finite timeout and never kills a child it did not record:

```text
init              mark a run root and resolve the environment
command           run a command with a finite timeout
publish-smoke     run the four-host publisher smoke
packages          atomically add packages and require the lock
install-source    install staged source into Assets/UnitySkills
probe             probe a Unity Pipeline runtime and expect/refuse
verify            drive Development proof through unity command and require
                  450 frames and a ~15s video
release-session   recorded live release player session
cleanup           bounded run-owned cleanup
```

The proof loop uses Unity Pipeline's authenticated runtime server in a
Development Player. `probe` and `verify` call `unity --json command
--runtime-path ...`; release builds must have no runtime descriptor. The
optional `UnityBridge.cs` TCP transport remains available for consumers that
need the older fixed JSON contract.
