# Plan: port the VR_Dyslexia agent harness into unity-skills

Status: plan only (2026-10-12). Nothing in this file is implemented yet.
Source: `~/github/gamedev/unity/VR_Dyslexia_monorepo` (shortened to `VRM/`; nested Unity repo `VRM/VR_Dyslexia/` = `VRU/`).
Target: this repo (`unity-skills/`, `US/`). Reference pattern: `~/github/gamedev/godot/godot-template`.

## 0. Findings that change the draft

1. **A generic roster already exists, outside version control.** `~/.omp/agent/rosters/unity/*.md` (7 agents) plus
   `~/.omp/agent/rules/coordinator.md` (copies the roster into `<repo>/.omp/agents/`, step 2). Every generic agent
   already says "read `<repo>/AGENTS.md` first; it overrides this file". Its Proof agent stops with
   "blocked: no proof recorder" when a project has no recorder (`rosters/unity/proof.md:12`). **The missing piece is a
   generic recorder, not the prompts.**
2. **The generic roster is behind the VR copy.** Rules learned in VR never came back: "No blind waits" (`VRM/.omp/agents/engineer.md`,
   `proof.md`), Director's `VERDICT:` first line that the docs pipeline parses, Director's motion_check step,
   the cost-discipline block. The port harvests these rules from the VR copy, then removes the VR terms.
3. **`US/unity-skill` already does what `new-game.sh` does**, but it is untracked (`git status`: `?? unity-skill`). It
   creates the project from Unity's built-in template (`unity-skill:38`, `com.unity.template.urp-blank`), publishes,
   locks packages, installs C#, and imports. The bootstrap extends it; it does not add a second script.
4. **The publisher conflicts with project-owned context.** For omp/codex/opencode it records `AGENTS.md` as a managed
   file (`publish.sh:63,126`) and gitignores `.omp` and `AGENTS.md` (`publish.sh:282`). VRM tracks both, so the first
   publish into VRM would fail with `present but no receipt` (`publish.sh:201`). Section 3 fixes this.
5. **Both repos have a video proof, and they do different jobs.** US records a **player build**: `ProofGame` captures
   450 frames at 30 fps (`engines/Runtime/ProofGame.cs:33,61`), and `proof_loop.py verify` checks them
   (`scripts/proof_loop.py:1115,1232`). VR records **Editor Play Mode** from several cameras on a fixed time step and
   writes `motion.csv` (`ScenarioProofRecorder.cs:125-232`). Section 2 keeps both.
6. **Pipeline version skew.** US pins `com.unity.pipeline@0.5.0-exp.1` (`unity-skill:42`). VRU uses `0.7.0-exp.1`
   (`VRU/Packages/manifest.json:14`).

## 1. Inventory

Legend: L1 = generic Unity harness, L2 = story/cinematic pipeline (opt-in), L3 = VR_Dyslexia only.
Action: **as-is** / **param** (port + parameterize) / **leave**. Target paths are relative to `US/`.

### 1.1 Agents, rules, skills, top-level docs

| Source | L | Action | Target in US | Hard-coded values → where they go |
|---|---|---|---|---|
| `VRM/.omp/agents/{director,engineer,proof,props,set-builder,staging,camera-lights}.md` | 1 (+3 content) | param: start from `~/.omp/agent/rosters/unity/*.md` and merge the generic VR gains (§4) | `harness/agents/*.md` | "Ari", "Ep1 pose (-2.70,1.07,13.42)", `VR_Dyslexia/Proof/<slug>`, `Assets/VRDyslexia/Prefabs/`, `Greybox/`, `PREFAB_ATLAS.md`, `docs/dyslexlens-empathy/`, `Scenario Character - <Name>`, `rtk`, absolute path `/Users/fauzan/...` (`proof.md:16-17`) → consumer `AGENTS.md` (§4) |
| `~/.omp/agent/rosters/unity/*.md` | 1 | as-is base, then removed (replaced by a symlink to `US/harness/agents`) | `harness/agents/*.md` | model pins differ from VR (`camera-lights`, `props`: `claude-sonnet-5`, VR uses `-5-5`; `proof`: generic opus, VR sonnet) → open question Q3 |
| `~/.omp/agent/rules/coordinator.md` | 1 | leave at user level (it serves every engine); point step 2 at the published roster | — | none |
| `VRM/AGENTS.md:95-126` (coordinator mode, roster table, watchdog, one Editor = one writer) | 1 | param | `harness/rules/unity-coordinator.md` (omp project rule, `agents: main`) | "$206 / 2,410 turns" anecdote (`:114`) dropped; `rtk` prefix dropped |
| `VRM/AGENTS.md:1-10` (PROJECT_MAP first, wiki, learnings) | 1 | param | `harness/rules/unity-harness.md` (`alwaysApply`) | `VR_Dyslexia/` prefix → "the Unity project" (`unityProject` in config) |
| `VRM/AGENTS.md:11-16` (Ari POV), `:17-26` (proof: Ari "Main" + overview) | 3 / 1 | split: the rule "every change ships GIF+MP4" is L1 → `unity-harness.md`; Ari/episodes stay | VR AGENTS.md | — |
| `VRM/AGENTS.md:27-50` (gotchas: `.ignore`, nested repo, `.meta`, ProjectSettings churn, two Editors) | 1 except nested-repo / WebUI | param | `harness/rules/unity-harness.md` | `VR_Dyslexia_B` worktree example, WebUI → leave |
| `VRM/AGENTS.md:51-94` (Windows remote access) | — (machine) | leave; belongs in `~/.agents/AGENTS.md` (user's call) | — | — |
| `VRM/.omp/config.yml` | 1 | param | write by bootstrap: `includeSkills: [unity-*, csharp-*]` | `vr-dyslexia-*` dropped |
| skill `vr-dyslexia-scenario-video-proof` (`~/.omp/agent/managed-skills/…/SKILL.md`) | 1 core + 3 steps | param: split | `harness/skills/unity-video-proof/SKILL.md` (L1); scenario steps → `scenario/skills/scenario-video-proof/` (L2); episode-button and Ep1 overview pose → VR AGENTS.md | `Episode N` button click, `cam.CopyFrom` Ep1 numbers, `VRDyslexia.Editor.ScenarioProofRecorder`, menu `VR Dyslexia/Scenario Authoring/...` |
| skill `unity-editor-scene-capture` (managed) | 1 | as-is | `harness/skills/unity-editor-scene-capture/` | none found (grep for VR/Ari/episode: none) |
| skills `unity-lighting-stale-bake-diagnosis`, `unity-csharp-tool-selection`, `unity-architecture` (managed) | 1 | as-is | `harness/skills/<name>/` | none found |
| `VRM/.agents/skills/unity-design-system/` | 1 | as-is | `harness/skills/unity-design-system/` | none |
| `VRM/.agents/skills/unity-cli/` | 1 | **leave**: Unity ships it. Bootstrap runs `unity skill install codex --local` (writes `.agents/skills/unity-cli`) | — | managed copy has a "This monorepo (VR_Dyslexia)" section (`managed-skills/unity-cli/SKILL.md:111-114`) → VR AGENTS.md |
| `VRM/.omp/skills/unity-blender-environment-pipeline/` | 2 | param later (P5); "episode scenes" wording | `scenario/skills/…` | episode wording |
| `VRU/PROJECT_MAP.md` | 1 template | param: the gen-block skeleton becomes a template; its content stays VR | `harness/templates/PROJECT_MAP.md` (seeded once, user-owned) | every `Assets/VRDyslexia/*` glob |
| `VRU/docs/learnings.yaml` | 1 format / 3 entries | param: empty file plus a header comment | `harness/templates/learnings.yaml` | entries L001-… are VR |
| `VRU/docs/wiki/**` | 3 content | leave; bootstrap creates `docs/wiki/{index,AGENTS}.md` stubs via `wiki.py bootstrap` | — | — |
| `VRU/AGENTS.md` (nested) | 3 | leave | — | — |

### 1.2 Tools

| Source | L | Action | Target (published to consumer `tools/unity-harness/…`) | Hard-coded → config/arg |
|---|---|---|---|---|
| `VRM/tools/unity-watchdog.sh` | 1 | param | `harness/tools/unity-watchdog.sh` | `$ROOT/VR_Dyslexia` (`:9`) → `unityProject`; session dir `-github-gamedev-unity-VR_Dyslexia_monorepo` (`:10`) → derived: `-` + `$PWD` relative to `$HOME` with `/`→`-` (matches `~/.omp/agent/sessions/-github-gamedev-unity-skills/`); `stat -f %m` is macOS-only → note it |
| `VRM/tools/proof/motion_check.py` | 1 | param | `harness/tools/proof/motion_check.py` | thresholds tuned on Ep1 (`:34`, keep with comment); self-test actor `"Ibu"` (`:396-402`) → `"ActorA"` |
| `VRM/tools/proof/mux_audio.py` | 2 | param | `scenario/tools/proof/mux_audio.py` | `PROJECT = REPO/"VR_Dyslexia"` (`:40`) → `unityProject`; reads spec JSON cues (scenario format) |
| `VRM/tools/docs-pipeline/wiki.py` (1037 lines) | 1 core + 3 kinds | param: split | `harness/tools/docs/wiki.py` | `VR = ROOT/"VR_Dyslexia"` (`:25-26`) → `unityProject`; `GEN_DOCS` (`:39`) → `docs.genDocs`; `MODEL` (`:31`) → `docs.model`; gen kinds `episode`/`cast`/`proof`/`proof-table` (`:211-339`, `Assets/VRDyslexia/ScriptableObjects/Scenarios`, `../docs/dyslexlens-empathy`) → project extension `tools/wiki_ext.py` (VR keeps them) |
| `VRM/tools/docs-pipeline/learn.py` | 1 | param | `harness/tools/docs/learn.py` | `SESSIONS` (`:28`) → derived like the watchdog; seed rules (`:72-80`) → dropped (VR keeps its entries in its yaml) |
| `VRM/tools/docs-pipeline/install-hook.sh`, `test_pipeline.py`, `README.md` | 1 | param | `harness/tools/docs/` | `../../VR_Dyslexia` (`install-hook.sh:10`) → `unityProject` |
| `VRM/tools/{atlas_dump.cs,build_prefab_atlas.py,run_atlas_dump.sh,atlas_overrides.json}` | 1 | param, P5 (the Props lane uses it, but projects can work without it) | `harness/tools/atlas/` | 16 path refs in `build_prefab_atlas.py` → prefab roots from config |
| `VRM/tools/episode-qa/` (`episode_qa.py`, `thresholds.json`, `voice-provenance.tsv`) | 2 checks / 3 data | leave until L2 C# ports (it drives `ScenarioSceneAudit.BeginPlaybackQa`) | later `scenario/tools/qa/` | `U = ROOT/'VR_Dyslexia'` (`:26`), `Ep(\d)` scene regex (`:41`), transcript format (`parse_transcript :84`), `VRDyslexiaPresentationSettings.asset` (`:202`), `id_ID`/Damayanti |
| `VRM/tools/kimodo/*.py,*.sh` (loop_trim, check_posture, check_pointing, contact_sheet, make_gif, gif_grid, run_batch, fetch, build_gif_index, remote/) | 2 | param (P5) | `scenario/tools/kimodo/` | `KIMODO_HOST` default `riftuser@66.172.10.142` (`fetch.sh:65`) → required env, no default; destination `Assets/VRDyslexia/Animations/...` → arg |
| `VRM/tools/kimodo/*.tsv` (clip lists, picks) | 3 | leave | — | — |
| `VRM/tools/voice-staging/gen_voice.py` | 2 | param (P5) | `scenario/tools/voice/gen_voice.py` | `say -v Damayanti` (`:48`), per-speaker pitch table `'Guru'…` (`:29`) → voice and pitch map in config `scenario.voices` |
| `VRM/tools/voice-staging/{manifest.tsv,*/}` | 3 | leave | — | — |
| `VRM/tools/audio/beds.sh` | 3 | leave (paths `Proof/enganim3/_sfx`, `ScenarioPreview` are VR) | — | — |
| `VRM/tools/rig/*` (23 files: `ibu_*`, `guru_*`, `ayah`, faceit, tripo) | 3 (a few are L2-shaped: `mixamo_to_unity.py`, `add_fingers.py`, `split_feet.py`, `tripo_autorig.py`) | leave; promote one at a time when a second project needs it | — | character names in most files |

### 1.3 Unity C# (`VRU/Assets/VRDyslexia/Scripts/`)

| Source | L | Action | Target | Hard-coded → param |
|---|---|---|---|---|
| `Editor/Preview/ScenarioProofRecorder.cs` (374 lines) | 1 core + 2 clock + 3 bits | param: split. Generic `Record(clock,…)`, stepped capture, multi-camera, `done.txt`, humanoid motion log → `ProofRecorder`. VR file becomes a thin adapter | `engines/Editor/Harness/ProofRecorder.cs` (namespace `UnitySkills.Harness.Editor`) | `ScenarioPreviewPlayer` clock (`:100-119`) → adapter (L2); `QuestPerformanceTuner.TargetFrameRate` (`:157`) → `stepRate` param, default `Application.targetFrameRate > 0 ? it : 60`; `ScreenFader.OverlayLayer` (`:139`) → `spectatorCullMask` param; `OverviewPoses["Ep2"]` (`:55-61`) → VR adapter; `"Scenario Character - "` (`:263-264`) → track every `Animator.isHuman` root (actor = root name), prefix optional; `PropPresentController`/`BookHingeController` (`:278-279`) → `motionProps` name list; URP MSAA (`:90-91`) → asmdef `versionDefines` `com.unity.render-pipelines.universal` → `UNITY_SKILLS_URP`, else `QualitySettings.antiAliasing`; `TrackedPoseDriver` lock (`:146`) is generic (found by type name), keep it |
| — (new) | 1 | new, about 40 lines | `engines/Editor/Harness/ProofCommands.cs` | `[CliCommand("proof_record")]` (same pattern as `engines/Runtime/Pipeline/ProofPipelineCommands.cs:14`) so agents run `unity command proof_record --out … --seconds 5 --cameras Main,OverviewCam` instead of `eval` strings |
| `Editor/BootstrapPlayMode.cs` | 3 | leave (`Assets/Scenes/Bootstrap.unity` `:34`, `ScenarioAutoPlay`, Waiting Room). Generic need = one line `EditorSceneManager.playModeStartScene`; no port | — | — |
| `Editor/Preview/ScenarioSceneAudit.cs`, `.Playback.cs` | 2 | leave until the L2 runtime ports | later `scenario/Editor/` | `SceneFolder "Assets/Scenes/Scenarios"` (`:30`), `CatalogPath` (`:31`) |
| `Editor/KimodoClipImporter.cs` (47K) | 2 | param (P5) | `scenario/Editor/KimodoClipImporter.cs` | `SourceFolder` (`:30`), `ReferenceModel` (`:33`) → command args |
| `Editor/ScenarioPlayblast.cs`, `Editor/Authoring/*` (9 files), `Editor/Audio/ScenarioMixerBuilder.cs`, `Editor/Preview/{ScenarioPreviewMenu,ScenarioTimeline*,ScenarioAssetCatalog*,ScenarioLipSyncSetup,ScenarioEdit*,ScenarioEvaluatorRigEditor,ScenarioPropHandoverRecorder,ScenarioReferenceClipAsset}.cs` | 2 | leave (deferred, Q7) | later `scenario/Editor/` | 24 `MenuItem("VR Dyslexia/…")` paths; namespace `VRDyslexia.Editor`; asmdef `VRDyslexia.Editor` references XR Hands, XRI, uLipSync, RootMotion (`VRDyslexia.Editor.asmdef`) |
| `Runtime/Preview/*` (49 files, 13.5k lines: `ScenarioPreviewPlayer`, evaluator, drivers) | 2 (+3: `ScenarioIbuEmotionSwitcher`, reading drivers) | leave (deferred, Q7) | later `scenario/Runtime/` | namespace `VRDyslexia.*`, asmdef `VRDyslexia.Runtime` |
| `Editor/Preview/{Ep2ProofRunner,Ep3ProofRunner,IbuTripoFaceitPreview,ScenarioIbuEmotionPrototypeMenu}.cs`, `Editor/{SimHandModeHelper,SessionDebugWindow,PresentationSettingsMenu,VRDyslexiaProjectValidator,SceneContentValidator,ContentValidationBuildStep,TripoHairPostprocessor}.cs`, `Authoring/ScenarioReadingSurfaceSetup.cs`, `Runtime/{Scene,Services,Data,Logic,Events,Interfaces}/**`, `Interaction/**` | 3 | leave | — | — |

## 2. Overlap with what unity-skills already has

| Overlap | Keep | Why (evidence) |
|---|---|---|
| Player proof (`ProofGame` 450 frames @30 fps, `proof_loop.py verify`, `--frames-dir`) vs Editor proof (`ScenarioProofRecorder`) | **Both, different jobs.** Player proof = build/release gate for a new game (`engines/unity.md:117`, `ProofGame.cs:33,61,120,163`). Editor `ProofRecorder` = proof for each change during iteration | The player path needs a Development build for every proof and records one camera through `ScreenCapture` (`ProofGame.cs:163`). The Editor path renders any named camera to an RT on a fixed step (`ScenarioProofRecorder.cs:211-224`), writes `motion.csv`, and needs no build. The roster's Proof lane needs the Editor path. Merging them would mean a runtime MonoBehaviour that owns `EditorApplication.update`; that is a bad fit, so no merge |
| Delivery rule: `prompts/runtime.md:11` ("15–20s video… watch it back") vs VR "every change ships GIF+MP4" (`VRM/AGENTS.md:17-26`) | **Keep `runtime.md`'s rule; the harness rule refines it.** For iteration, use `tools/unity-harness/proof.sh` (GIF+MP4 from Play Mode). For the shipped player, use the existing `verify` | Both rules require a watchable video. The harness only adds the tool and the GIF |
| `UnityBridge.cs` TCP loopback vs Pipeline `unity command` | **Pipeline.** The harness adds no bridge | US already demoted UnityBridge to optional (`CONTRIBUTING.md`, "Development runtime control contract"; `CHANGELOG.md` "Unity Pipeline runner transport"). VR drives everything through `unity command eval` (`engineer.md` rules). The new `proof_record` is a `[CliCommand]` (`ProofPipelineCommands.cs:14` pattern) |
| `SceneBuilder.Generate/Validate/Build*` (`engines/Editor/SceneBuilder.cs:45,52,67,72`) vs VR scene audit/validators | **SceneBuilder for the new-game proof scene; the audits stay L2/L3** | SceneBuilder writes `Assets/Game/Generated` and edits `EditorBuildSettings`. It must not run in an existing game such as VRM, so it moves into an opt-in layer, `proof-loop` (§3.3) |
| Agent manifest: `prompts/runtime.md` published as `AGENTS.md`/`CLAUDE.md` (`publish.sh:45,63,106`) vs project-owned `AGENTS.md` | **Project owns `AGENTS.md`.** The manifest is written only when none exists, and is never recorded as managed. Generic harness rules ship as managed `.omp/rules/unity-*.md` | The managed `AGENTS.md` blocks VRM (`publish.sh:201`). Coordinator rule step 3 and every roster agent already treat `<repo>/AGENTS.md` as the place for project facts |
| `asset-gen` skill vs VR Tripo/Meshy/Kimodo tooling | **asset-gen stays the paid-asset path.** The VR rig/tripo scripts stay L3 | asset-gen is per-host already (`publish.sh:94-103`) and has the G-COST approval flow. The VR scripts are character-specific |
| Receipt and hash guard (`publish.sh:141-255`) | **Reuse for every harness file** | It already protects managed paths and refuses edits. Change: delete **any** stale receipt path instead of only the two prefixes (`publish.sh:214`). Every receipt path is managed by definition, and the prefix arguments go away |
| `scripts/proof_loop.py install-source` (C# → `Assets/UnitySkills`, collision guard `:820`) | **Reuse** for `Editor/Harness` | Same staging, receipt, and rollback. Only the source subtree selection changes per layer |

## 3. Payload design

### 3.1 Source layout in US (new dirs only)

```text
harness/                     # L1, always published
  agents/*.md                # omp roster (7)
  rules/unity-harness.md     # alwaysApply: PROJECT_MAP first, learnings, one-writer, eval quoting, fail-fast, proof rule
  rules/unity-coordinator.md # agents: main: roster table, dispatch, watchdog cadence
  skills/{unity-video-proof,unity-editor-scene-capture,unity-lighting-stale-bake-diagnosis,
          unity-csharp-tool-selection,unity-architecture,unity-design-system}/
  tools/{unity-watchdog.sh,proof.sh,proof/motion_check.py,docs/{wiki.py,learn.py,install-hook.sh,test_pipeline.py}}
  templates/{AGENTS.md,PROJECT_MAP.md,learnings.yaml,unity-harness.json}
engines/Editor/Harness/      # L1 C#: ProofRecorder.cs, ProofCommands.cs, UnitySkills.Harness.Editor.asmdef
scenario/                    # L2, opt-in (P5)
  skills/, tools/{kimodo,voice,proof/mux_audio.py}, Editor/ (later)
```

### 3.2 Consumer destinations

| Payload | omp | claude | codex | opencode |
|---|---|---|---|---|
| roster | `.omp/agents/*.md` | skip in P0-P4 (Claude subagent frontmatter differs; add `.claude/agents/` only on request) | skip | skip |
| rules | `.omp/rules/unity-*.md` | appended section in seeded `CLAUDE.md` | seeded `AGENTS.md` | seeded `AGENTS.md` |
| skills | `.omp/skills/<name>/` | `.claude/skills/<name>/` | `.agents/skills/<name>/` | `.opencode/skills/<name>/` |
| tools | `tools/unity-harness/` (all hosts) | same | same | same |
| C# | `<unityProject>/Assets/UnitySkills/Editor/Harness/` through `install-source` | same | same | same |

Skills reuse the asset-gen loop (`publish.sh:94-103,128-131`), one directory per skill. `render_dir.py` substitutes
the host tokens. Rules and the roster render `${UNITY_PROJECT}` (from config) so prompts show the real path.
Project rules are loaded from `<cwd>/.omp/rules/*.md` (omp docs `rulebook-matching-pipeline.md:76`).

### 3.3 Layers and opt-in

- Layers: `proof-loop` (today's payload: `engines/Runtime`, `SceneBuilder`, Pipeline proof commands, `asset-gen`),
  `harness` (L1), `scenario` (L2).
- `publish.sh --layers harness,scenario` or `--with-scenario`. The chosen set is **persisted in `unity-harness.json`**
  so that a later plain `publish.sh` does not delete the scenario files as stale (stale deletion is §2, last rows).
- Defaults: `unity-skill <name>` creates with `proof-loop,harness`; adopting an existing project (VRM) uses `harness[,scenario]`.
  Reason: `SceneBuilder.Generate` writes `Assets/Game/Generated` and edits `EditorBuildSettings`, which is wrong for an existing game.

### 3.4 C# home

- asmdef `UnitySkills.Harness.Editor`, Editor-only, namespace `UnitySkills.Harness.Editor`, references `Unity.Pipeline` (for
  `CliCommand`) only. No Newtonsoft and no glTFast, so it compiles in any project that has Pipeline.
  `versionDefines`: `com.unity.render-pipelines.universal` → `UNITY_SKILLS_URP`.
- Kept apart from `UnitySkills.Editor` (`engines/Editor/UnitySkills.Editor.asmdef`), which depends on `UnitySkills.Runtime` + Newtonsoft.
- Public API (Editor, Play Mode only):
  `ProofRecorder.Record(Func<float> clock, string outDir, float start, float end, float fps, int w, int h, bool realtime, string[] cameras, int stepRate = 0, int spectatorCullMask = ~0, string[] motionProps = null)`
  and `ProofRecorder.BeginRealtime(outDir, seconds, fps, w, h, cameras)` (clock = `Time.time` from start).
  Output contract is unchanged from VR: `<outDir>/<cam>/%04d.png`, `done.txt` (`ok frames=N late=L held=H`), `motion.csv`, `motion_meshes.json`.
  `"Main"` means `Camera.main`. `"OverviewCam"` is auto-created when missing, posed from Main (the generic version of the skill's step 3 formula).
- `tools/unity-harness/proof.sh <slug> <seconds> [cams]`: `editor_play`, assert `isPlaying` and the expected scene,
  `proof_record`, wait for `done.txt` with a Play-state check every 5 s and a 10-min cap, then `editor_stop`,
  `ffmpeg hstack` → `<slug>.mp4`, palette GIF, and `motion_check.py`. Exits non-zero at the first failed step, with one progress line per step.
  This turns the VR "no blind waits" rule into code instead of prompt text.

### 3.5 Per-project config: `unity-harness.json` (repo root, user-owned, committed, never managed)

```json
{
  "unityProject": ".",
  "layers": ["proof-loop", "harness"],
  "docs": {
    "genDocs": ["PROJECT_MAP.md", "AGENTS.md"],
    "model": "opencode-go/deepseek-v4.1-flash"
  },
  "scenario": { "voices": { "default": { "say": "Samantha", "pitch": 0 } } }
}
```

VRM values: `"unityProject": "VR_Dyslexia"`, `layers ["harness","scenario"]`, `genDocs` = `wiki.py:39`'s list,
voices = `say -v Damayanti` + the `gen_voice.py:29` pitch table. Readers: `publish.sh`, `unity-skill`, and the Python/bash
tools (one `python3 -c json.load` helper in bash). C# reads nothing: values come in as command args.
Skipped on purpose: POV camera name, proof dir, fps. They are recorder args, and their defaults (`Main`, `Proof/<slug>`, 24) go in the skill.
The receipt `.unity-skills-publish.json` stays the managed-path ledger (`publish.sh:236-243`) and gains `"layers"`.

## 4. Agent prompt genericization

The shared "Repo rules" block is copied into all 7 VR agents. In the port it becomes `harness/rules/unity-harness.md`,
plus one line per agent: "read `<repo>/AGENTS.md` and PROJECT_MAP first". omp rules reach subagents
([INFERENCE]: rules are global context; check in P0 by asking a spawned Engineer to quote a rule).

| Agent | Generic (goes to `harness/agents/` or `harness/rules/`) | Project context → consumer `AGENTS.md` (VRM) |
|---|---|---|
| director | briefs per craft; read-only; frames at 2 fps, read every frame; motion_check events; adversarial defect seeds (minus VR items); `VERDICT: PASS/FAIL (n open)` first line; defect table `id \| t(s) \| class \| object \| description \| lane`; re-check prior ids; "off-frame is not a defect for free-look projects" | Ari = `Camera.main`, Ep1 pose and FOV numbers, `AimTarget_Player`; "script is truth" `docs/dyslexlens-empathy/episode-NN-*.md` vs `structuredActions`; `episode` column; "VR is 360°" paragraph; `VR_Dyslexia/Proof/<slug>` path |
| engineer | root cause in shared code; compile clean then Play Mode check; cost discipline; no blind waits (10-min cap, fail fast); per-round report | `Assets/VRDyslexia/Scripts`, `tools/`, warnings-as-errors (project setting), SCRIPT_REFERENCE.md grep |
| proof | follow `unity-video-proof`; `proof.sh`; test-render the overview first; note and restore the active scene; `timeScale = 1`; second-by-second timeline tied to stills; name objects by scene name | Ari POV naming, `Scenario Character - <Name>` cast, `mux_audio.py` with spec + t0, absolute output path, episode-button start, 24 fps default |
| staging | follow the project's animation pipeline from AGENTS.md in order; judge visually first; motion_check is supplementary | `PROJECT_MAP §6a` scenario order (import specs → graphs → rig → audit), conversational distance to participant |
| props | real sizes (bounds or prefab atlas) before placing; still from POV + close-up per prop | `Assets/VRDyslexia/Prefabs/{Props,Book_Interactive}`, `docs/PREFAB_ATLAS.md` |
| set-builder | own environment geometry; playable space valid; report needs | `Assets/VRDyslexia/Greybox/`, participant spawn |
| camera-lights | diagnose stale/black bakes before rebaking; render POV at the default yaw plus one other; no ProjectSettings/XR churn commits | "Ari's POV at the beat's default yaw" |

VR content that is generic but missing from `~/.omp/agent/rosters/unity` (back-port in P0): engineer/proof "No blind waits",
director `VERDICT:` line + motion_check step, coordinator "fresh agents per round" + watchdog cadence (`VRM/AGENTS.md:112-124`).
Removed from generic files: `rtk` (machine tooling; VR AGENTS.md keeps it) and absolute `/Users/fauzan/...` paths.

## 5. Bootstrap flow

Decision: **delete `unity_template_bootstrap` from the flow.** It is a stock URP project (`6000.4.3f1`, `SampleScene`,
PC/Mobile RP assets, 552K, no git). It adds nothing over `com.unity.template.urp-blank`, which `unity-skill:38` already
uses, and a copied template pins an Editor version (US rule: never hard-code one; `CONTRIBUTING.md` "Exact-command rule").
Keep the folder only if Q5 says so.

`unity-skill <name> [--with-scenario] [--agent omp]` (commit the untracked script, then add to it; mirrors `godot-template/new-game.sh`):

1. Existing steps: `projects new` from the built-in template (`unity-skill:65-70`), `publish.sh` (`:72`),
   `packages` (+ Pipeline, default bumped to the VR-tested `0.7.0-exp.1`), `install-source`, import/compile (`:75-92`).
2. New: write `unity-harness.json` from the template; seed `AGENTS.md` (only if absent), `PROJECT_MAP.md`, and `docs/learnings.yaml`;
   run `wiki.py gen` to fill the counts.
3. New: `unity skill install codex --local --yes` → `.agents/skills/unity-cli` (omp reads `.agents/skills`).
4. New: `git init -b main`, Unity `.gitignore` (as in `new-game.sh`, `git -C "$TARGET" init`), `git lfs track` for
   `*.fbx *.wav *.png *.psd`, first commit. Check `git ls-files | grep -c '^Library/'` = 0.
5. Existing: `unity open` (`:98-100`). Print `next: omp in <project>; ask for a change; Proof records it`.
6. Install on PATH like godot: `ln -s ~/github/gamedev/unity/unity-skills/unity-skill ~/.local/bin/unity-new`
   (the script already resolves symlinks, `unity-skill:5-15`).

`~/.omp/agent/rosters/unity` becomes a symlink to `US/harness/agents`, so coordinator-rule step 2 copies the same files
into repos that `unity-skill` did not create.

## 6. Back-migration (VRM consumes the published harness)

Run it in a separate round that the coordinator owns (it commits in two repos). Do it in this order so VRM never breaks:

1. **Context first.** Move the VR-only lines from §4 into `VRM/AGENTS.md`: a new "Roster project facts" section,
   with sub-sections per lane. Move the `unity-cli` "This monorepo" section there too. Diff check: each VR-only line
   listed by `diff VRM/.omp/agents/<f> US/harness/agents/<f>` appears once in AGENTS.md.
2. **Config.** Add `VRM/unity-harness.json` (`unityProject: VR_Dyslexia`, layers `harness,scenario`).
3. **Hand over the roster.** `git rm .omp/agents/*.md` and `tools/unity-watchdog.sh` (same commit), then run
   `publish.sh --agent omp --out VRM`. The publisher writes them again, now recorded (no "unrecorded" conflict).
   `.omp/config.yml` drops `vr-dyslexia-*`.
4. **C# side-by-side.** `install-source` puts `UnitySkills.Harness.Editor` in `VRU/Assets/UnitySkills/` (no collision; VRU has none).
   Add the asmdef reference in `VRDyslexia.Editor.asmdef`. Change `ScenarioProofRecorder.Begin` into an adapter:
   player Stop/Play + clock + `OverviewPoses` + actor prefix + prop types → `ProofRecorder.Record`.
   Gate: record Ep1 0-10 s before and after the change. `done.txt` frame count must match, the `motion.csv` header and
   tracked rows must match, and stills at 2/5/8 s must look the same.
5. **Docs pipeline.** VR episode/cast/proof gen kinds move to `VRM/tools/wiki_ext.py` (subclass of the generic `Gen`).
   The hook moves to `tools/unity-harness/docs/install-hook.sh`. Gate: `wiki.py gen` on VRM gives a **zero diff**, and
   `test_pipeline.py` passes. Then delete `VRM/tools/docs-pipeline/{wiki,learn}.py`.
6. **Skill.** Retire `vr-dyslexia-scenario-video-proof`. Its VR steps are now in AGENTS.md "Proof of change"; the generic
   steps are `unity-video-proof` (+ `scenario-video-proof` once L2 ships).
7. Repo-local paths that still refer to `tools/unity-watchdog.sh` or `tools/docs-pipeline` get updated in the same commit
   (`rg -n 'unity-watchdog|docs-pipeline' VRM --glob '!**/Library/**'`).

Rollback per step = `git revert` of that step's commit. Every step leaves VRM working.

## 7. Phases and acceptance

| Phase | Work (US only unless noted) | Acceptance (observable) |
|---|---|---|
| **P0 publisher + prompts** | `harness/` tree (agents merged per §4, rules, skills, tools minus C#); `publish.sh`: layers, config read, delete any stale receipt path, manifest seed-only, harness destinations; update `tests/test_proof_loop.py` publish expectations | `publish-smoke` passes for all 4 hosts and is byte-identical on the second pass; publishing into an empty dir lists exactly the expected tree; editing `.omp/agents/proof.md` and publishing again → `CONFLICT … hash changed`, exit 1, no writes; an existing user `AGENTS.md` is unchanged; `rg -n 'Ari\|VRDyslexia\|VR_Dyslexia\|Ep[0-9]\|Ibu\|/Users/' harness` is empty |
| **P1 recorder + proof.sh + watchdog** | `engines/Editor/Harness/*`, `proof.sh`, generic `motion_check.py`, `unity-watchdog.sh` | In a fresh `unity-skill demo` (URP blank `SampleScene`, no XR): `proof.sh smoke 5` → `Proof/smoke/done.txt` = `ok frames=120 late=0`, `smoke.mp4` 1280x360 (Main+OverviewCam hstack), `ffprobe` duration 5.0±0.1 s, `smoke.gif` exists, `motion.csv` has a header (0 humanoids is fine). With the Editor closed, `proof.sh` exits non-zero in under 30 s. `unity-watchdog.sh X` prints `unity: edit …` and exits 0; with the Editor closed it exits 1. Compiles without warnings in the demo project and in a project without URP (built-in RP) |
| **P2 docs + learnings** | generic `wiki.py`/`learn.py`/hook, templates | in demo: `wiki.py gen` fills the PROJECT_MAP counts; `wiki.py drift` shows 0 dead globs; `test_pipeline.py` passes; `learn.py list` on the empty yaml exits 0 |
| **P3 bootstrap** | `unity-skill` additions (§5); commit it; README/setup/CHANGELOG rows | `unity-skill demo2` from an empty parent → git repo with 1 commit, `Library/` untracked, `.omp/agents/` has 7 files, `.agents/skills/unity-cli` exists; an omp session in demo2 dispatches `task agent: "Proof"` (agent resolves) and Proof produces the P1 artifacts unaided |
| **P4 VRM back-migration** | §6, run in VRM by the coordinator's Engineer | §6 gates: Ep1 proof parity, `wiki.py gen` zero diff, `episode_qa.py --static` result unchanged, the new watchdog path works during a real Unity-writing dispatch |
| **P5 layer 2 (tools first)** | `scenario/` kimodo tools, `gen_voice.py` with the voices map, `mux_audio.py`, `scenario-video-proof` skill, prefab atlas (L1) | `publish.sh --with-scenario` into demo adds `tools/unity-harness/scenario/**`; a plain republish keeps it (layers persisted); `gen_voice.py` on a 2-line sample spec writes 2 WAVs using the configured voice; `loop_trim.py --selftest` passes. The C# scenario runtime is out of scope until Q7 |

## 8. Risks and open questions

Risks
- **Pipeline API skew** (0.5 vs 0.7, finding 6): `CliCommand` signature or editor-command discovery may differ. P1 pins 0.7.0-exp.1 and re-runs US's `verify` loop once.
- **Managed roster is not hand-editable**, because the receipt refuses edited files. All project tuning must go through AGENTS.md. If a project forks an agent, publish conflicts until that file leaves the receipt.
- **Rules reaching subagents** is [INFERENCE]; P0 verifies it. Fallback: render the shared block into each agent file at publish time (`render_dir.py` token).
- `unity-watchdog.sh` is macOS-only (`stat -f %m`, `ps etime` parsing). This is acceptable for this user; mark it with `# ponytail:`.
- The docs pipeline needs `uv`, omp, and the `opencode-go` provider login on any machine that pushes.
- A refactored `ScenarioProofRecorder` can change frame timing subtly, so P4 gate 4 compares against the old output.

Open questions for the user
1. **Commit or ignore the harness payload in consumers?** Today `publish.sh:282` ignores `.omp` and `AGENTS.md`, but
   `Assets/UnitySkills` C# is committed. The plan says: commit everything plus the receipt, so teammates get the harness
   on clone and republishing stays safe. Agree?
2. **Can project agents be tuned only through AGENTS.md** (the roster stays managed)? Or should publish support `--keep <agent>`?
3. **Model pins:** generic roster `sonnet-5` vs VR `sonnet-5-5`; Proof is Opus in the generic roster and Sonnet 5.5 "on trial" in VR (`VRM/AGENTS.md:106`). Which one ships?
4. **User-level duplicates:** after P0, remove `~/.omp/agent/managed-skills/{unity-editor-scene-capture,unity-lighting-stale-bake-diagnosis,unity-csharp-tool-selection,unity-architecture,vr-dyslexia-scenario-video-proof}` and symlink `~/.omp/agent/rosters/unity` to US, so skills are not listed twice?
5. **Delete `unity_template_bootstrap`**, or keep it for something not visible here (pre-pinned packages)?
6. **Other hosts:** is omp-only for the roster OK? Claude Code `.claude/agents/` is cheap to add later.
7. **Layer 2 C#** (scenario runtime about 25k lines plus Editor about 8k, namespace `VRDyslexia.*`, XR/uLipSync refs): port it now as `UnitySkills.Scenario.*`, or wait for a second story project to show what is really shared? The plan waits; only the tools ship in P5.
8. `episode-qa` checks (script/grip/lips/voice) depend on the DyslexLens transcript format and Indonesian provenance. Is a generic "scenario QA" wanted, or does it stay in VR?

### Decisions (user, 2026-10-12)
1. Commit everything (harness payload, `AGENTS.md`, receipt) in consumer repos.
2. Roster stays managed; project tuning goes through `AGENTS.md` only. No `--keep` for now.
3. Ship VR_Dyslexia pins: Opus 5.5 for Engineer/Director/SetBuilder/Staging, Sonnet 5.5 for Props/CameraLights/Proof.
4. Dedupe after P0: remove the listed user-level managed skills and symlink `~/.omp/agent/rosters/unity` to US.
5. Delete `unity_template_bootstrap` in P3 (after the new bootstrap passes its check).
6. omp-only roster for now; add Claude Code `.claude/agents/` later.
7. Wait on the layer-2 C# runtime; P5 ships tools only.
8. `episode-qa` stays in VR_Dyslexia until a second story project exists.
