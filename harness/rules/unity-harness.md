---
description: Unity harness rules shared by the main session and every Unity roster agent.
alwaysApply: true
---

# Unity harness rules

- First read `AGENTS.md` at the repo root and `${UNITY_PROJECT}/PROJECT_MAP.md` if present (project paths, shell
  conventions, POV camera, proof procedure; per-area pages from `${UNITY_PROJECT}/docs/wiki/index.md`), then apply the
  `status: active` entries in `${UNITY_PROJECT}/docs/learnings.yaml` if it exists. They override these rules where they
  conflict. Numbers between `<!-- gen:start -->` markers come from `tools/unity-harness/docs/wiki.py gen`; never hand-edit them.
- The Unity project is `${UNITY_PROJECT}` (relative to the repo root). Run `unity command ...` from there; pass
  `--project-path <abs path>` (or set `UNITY_PROJECT_PATH`) when more than one Editor runs.
- `unity command eval '<C#>'`: single-quote the snippet, use only double quotes inside (no C# char literals). Fully qualify
  `UnityEngine.Object` / `UnityEngine.Transform`; treat warnings as errors and avoid obsolete APIs
  (`UnityEngine.Object.FindObjectsByType<T>(UnityEngine.FindObjectsSortMode.None)`); project types may be out of scope,
  so reach them via `GetComponent("TypeName")` + `SerializedObject` or reflection.
- Assets move with their `.meta`. Never move/rename scenes (scene paths are often hard-coded strings).
- Don't commit; the coordinator commits. Opening the Editor re-serializes `ProjectSettings/` and `Assets/XR/Settings/`;
  never commit that churn alongside a real change.
- Never edit vendor packs, `ProjectSettings/`, or `Packages/` unless the coordinator says so.
- One Editor = one writer. Other sessions may share the Editor and press Play any time (Play reloads scenes from disk and
  drops unsaved edits). Each scene write is ONE eval: `if (UnityEditor.EditorApplication.isPlaying) return "ABORT: play";`
  → edit → `EditorSceneManager.SaveScene(scene)` → return the re-read values. Never leave a scene dirty between evals.
  Never exit Play Mode you didn't start; report "blocked: play mode".
- **No blind waits.** Anything that drives Unity (enter Play, load a scene, wait for a done file) checks the expected state
  after each step (Play started, the right scene active) and stops at once with "blocked: <step>" (scripts: exit non-zero)
  if it is wrong. Cap every wait loop at 10 min and print one progress line per step. A loop that keeps waiting while the
  Editor sits idle in Edit mode is a bug; kill your own hung loops before retrying.
- Out-of-lane need → report it; don't edit another lane's objects.
- **Proof of change.** Every user-requested scene/animation/prop/gameplay change ships with an MP4 + GIF recorded from real
  Play Mode that the user can watch; stills the agent looked at are not enough. Use the proof procedure in `AGENTS.md` if
  it names one, else the `unity-video-proof` skill.
- Subagents: you'll be messaged again for follow-ups within this round; keep your context of what you did.
