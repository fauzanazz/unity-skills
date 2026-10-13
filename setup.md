# Setup

Unity-only standalone setup for the unity-skills source repo. You need a
machine with a Unity Editor installed and a standalone `unity` CLI; everything
else is resolved at run time and recorded in an environment receipt.

## What you need

- macOS (arm64 exercised; `UNITY_EDITOR_ARCH=arm64` in the exercised run) with
  a Unity Editor installed via Unity Hub.
- The standalone `unity` CLI (exercised: `/Users/fauzan/.unity/bin/unity`,
  Editor `6000.4.3f1`). All automation passes `--no-banner --non-interactive`.
- `ffmpeg` and `ffprobe` for the capture encode and duration probe (exercised:
  `/opt/homebrew/bin/ffmpeg`, `/opt/homebrew/bin/ffprobe`).
- The disposable proof project is created from the URP blank template
  (exercised: `com.unity.template.urp-blank`) for build target
  `StandaloneOSX`.
- Python 3 (stdlib only) for `scripts/proof_loop.py`.

Nothing in the repository hard-codes a machine path or an Editor version.
Those are **bindings** resolved by `BIND-ENV` and written to
`$RUN_ROOT/environment.txt` before any publish, package, install, import,
generation, build, or player validation.

## 1. Environment binding (BIND-ENV)

Set the four core bindings, then run the bounded discovery block from
`engines/unity.md` (Resolve `BIND-ENV`). The exercised run resolved and
recorded:

| Key | Exercised value |
|-----|-----------------|
| `UNITY_CLI` | `/Users/fauzan/.unity/bin/unity` |
| `UNITY_EDITOR_VERSION` | `6000.4.3f1` |
| `UNITY_EDITOR_ARCH` | `arm64` |
| `UNITY_BUILD_TARGET` | `StandaloneOSX` |
| `UNITY_PROJECT_TEMPLATE` | `com.unity.template.urp-blank` |
| `GLTFAST_PACKAGE` | `6.19.0` |
| `NEWTONSOFT_PACKAGE` | `3.2.2` |
| `PIPELINE_PACKAGE` | `0.7.0-exp.1` |
| `FFMPEG` / `FFPROBE` | `/opt/homebrew/bin/ffmpeg` / `/opt/homebrew/bin/ffprobe` |
| `INSPECTOR` | `fauzan` (named human) |
| `UNITY_PROJECT` | `$RUN_ROOT/UnitySkillsProof` (a `$RUN_ROOT` descendant) |

The exercised project-creation invocation:

```bash
"$UNITY_CLI" --no-banner --non-interactive projects new UnitySkillsProof \
  --path "$RUN_ROOT" --template com.unity.template.urp-blank \
  --editor-version 6000.4.3f1 -a arm64
```

`init` rejects an empty/root/source/consumer path and any `UNITY_PROJECT`
outside the marked run root. Missing license, Editor, target module, package
candidate, importer, compiler, or executable is blocking.

## 2. Four host destinations

`./publish.sh --agent <host> --out <target>` publishes the payload into a
consumer Unity project. Four fixed host mappings, no engine selector. The
publisher is non-destructive: it replaces only the selected host's managed
`asset-gen` skill directory, stages UNI-200 C# under `.unity-skills/source/`
(never `Assets/`), compares every managed path against its prior hash in
`.unity-skills-publish.json`, and refuses unrecorded or hash-changed paths
before any write.

| Host | Manifest | asset-gen skill install location | Extra |
|------|----------|----------------------------------|-------|
| `claude` | `CLAUDE.md` | `<target>/.claude/skills/asset-gen/` | — |
| `codex` | `AGENTS.md` | `<target>/.agents/skills/asset-gen/` | Codex metadata (`.codex/`) generated |
| `opencode` | `AGENTS.md` | `<target>/.opencode/skills/asset-gen/` | — |
| `omp` | `AGENTS.md` | `<target>/.omp/skills/asset-gen/` | — |

Every host also receives `unity.md` (the engine guide), the staged C# source
under `<target>/.unity-skills/source/{Runtime,Editor}/`, and the
`.unity-skills-publish.json` receipt. The four-host smoke
(`publish-smoke`) publishes to all four hosts twice and requires
byte-identical managed inventory, sentinel, and sibling bytes on the second
pass. In the exercised run the pre- and post-proof smokes were both byte-
identical across all four hosts (`unity.md` hash `d05dac0d…`).

### Layers

`--layers proof-loop,harness` (default; an explicit choice is persisted in
`<target>/unity-harness.json` under `"layers"`). The table above is the
`proof-loop` layer. The `harness` layer adds the agent harness:

| Payload | `omp` | `claude` | `codex` | `opencode` |
|---|---|---|---|---|
| roster (7 agents) | `.omp/agents/*.md` | — | — | — |
| rules | `.omp/rules/unity-{harness,coordinator}.md` | section of seeded `CLAUDE.md` | section of seeded `AGENTS.md` | section of seeded `AGENTS.md` |
| harness skills | `.omp/skills/<name>/` | `.claude/skills/<name>/` | `.agents/skills/<name>/` | `.opencode/skills/<name>/` |
| tools (`proof.sh`, `unity-watchdog.sh`, `proof/`, `docs/`, `atlas/` prefab atlas) | `tools/unity-harness/` | same | same | same |
| ProofRecorder C# | `.unity-skills/source/Editor/Harness/` (installed by `install-source`) | same | same | same |
| seeded once, user-owned | `<unityProject>/PROJECT_MAP.md`, `docs/learnings.yaml`, `docs/wiki/{index,AGENTS}.md`; a "Project facts" section (`harness/templates/AGENTS.md`) in the seeded manifest | same | same | same |

Managed paths are tracked in the receipt like the rest; seeded files are copied
only when absent and never overwritten. `<unityProject>` is `unityProject` in
`unity-harness.json` (default `.`). After publishing, run
`uv run --script tools/unity-harness/docs/wiki.py gen` to fill the
`PROJECT_MAP.md` counts; see `tools/unity-harness/docs/README.md`.

The opt-in `scenario` layer (`--with-scenario`, or `scenario` in `--layers`; needs `harness`) adds the
`scenario-video-proof` and `unity-blender-environment-pipeline` skills (per-host skills dir) and
`tools/unity-harness/scenario/` on every host: `kimodo/` (text-to-motion batch, fetch, loop trim, GIF/posture
checks; `KIMODO_HOST` required), `voice/gen_voice.py` (placeholder voices from `unity-harness.json`
`scenario.voices`: speaker -> `say`, `locale`, `pitch`, `tempo`; `"default"` fills the rest), and
`proof/mux_audio.py` (mixes a spec's audio cues onto a proof MP4). `--with-scenario` persists like `--layers`.

## 3. Connected bootstrap order (package-first)

`unity-skill [--agent omp] <name>` runs this whole order for a new project
(install it once: `ln -s "$PWD/unity-skill" ~/.local/bin/unity-skill`). It
creates `<name>` from `com.unity.template.urp-blank`, copies
`harness/templates/unity-harness.json` to `<name>/unity-harness.json`, runs
steps 1–3, then installs the Unity CLI skill (`unity skill install codex
--local` → `.agents/skills/unity-cli`; `claude-code` → `.claude/skills/` for
`--agent claude`), writes `.omp/config.yml` (`ignoredSkills: ponytail*`,
`includeSkills: unity-*, asset-gen`) for omp, runs `git init -b main` + `git lfs track '*.fbx' '*.wav'
'*.png' '*.psd'` + `wiki.py gen`, commits once (refusing a tracked `Library/`),
and opens the Editor (`UNITY_SKILL_OPEN=0` skips it).

C# never enters `Assets/` before the package lock exists:

1. **Publish one host** (exercised: `--agent claude`):
   `./publish.sh --agent claude --out "$UNITY_PROJECT"`.
2. **Lock packages** — `packages` atomically updates the manifest and requires
   a written `packages-lock.json` (exercised:
   `com.unity.cloud.gltfast@6.19.0`,
   `com.unity.nuget.newtonsoft-json@3.2.2`, and
   `com.unity.pipeline@0.7.0-exp.1`).
3. **Install source** — `install-source` refuses a missing/drifted lock, an
   extra staged file, a destination collision, or C# already placed before the
   lock, then installs `Assets/UnitySkills/{Runtime,Editor}` and runs
   import/compile.
4. **Generate / validate / build** — `SceneBuilder.Generate` adds the
   development-only Pipeline runtime bootstrap; `SceneBuilder.Validate` checks
   imported assets; Development and release players are built for
   `StandaloneOSX`.
5. **Prove / watch / interact** — `verify` drives the Development Player with
   bounded `unity command` calls, captures 450 frames + 15 s video, then
   `release-session` checks that the release Player has no Pipeline runtime.

## 4. Paid asset approval (G-COST) and the exercised deviation

`asset-gen` calls paid APIs (Gemini/Grok images, Tripo3D GLB, video) — every
call costs real money, so a human must approve before the first paid
generation. The skill documents the price list; the roadmap gates any paid
generation behind explicit approval (G-COST).

**Exercised deviation (recorded in the proof run):** the user first approved a
single 2-cent xAI Grok image, then issued a new decision: **skip the paid
asset entirely** and use a procedural placeholder. No paid API call was
executed (0 paid calls; the GLB route was never approved). The placeholder was
a stdlib-only PNG writer (`procedural_coin.py`) that generated
`Assets/Game/GameAssets/proof.png` — 256x256 RGBA (color type 6) golden coin on
a transparent background, which satisfies the `SceneBuilder.Validate` alpha
gate (`DoesSourceTextureHaveAlpha`). Do not claim paid generation worked: the
shipped proof used the procedural placeholder.

The optional GLB route (`asset_gen.py glb`, Tripo3D 30¢/60¢) and video route
require separate approval; a timed-out paid job must not be resubmitted.

## 5. Verification scope

Setup verification is the `publish-smoke` + `packages` + `install-source` +
`import/compile` chain inside `scripts/proof_loop.py` (see
[`docs/PROJECT.md`](docs/PROJECT.md)). No formatters, linters, or project-wide
suites are part of the loop; correctness is proven by receipts and the human
watch-back.
