---
name: unity-video-proof
description: "After a user-requested scene/animation/prop/gameplay change in a Unity project, record an MP4 + GIF proof (POV + overview camera) from real Play Mode and hand the user the paths with a second-by-second timeline."
---

# Unity video proof

Every requested change ships with an MP4 + GIF the user can watch, recorded from real Play Mode. Stills the agent looked
at are not enough. If the project's `AGENTS.md` names its own proof procedure (recorder, cameras, start action, output
dir, fps, audio), that wins; this skill is the default.

## Tools (published by unity-skills)

- `tools/unity-harness/proof.sh <slug> <seconds> [cams]`: enters Play, asserts Play Mode and the expected scene, records,
  waits for `done.txt` (Play-state check every 5 s, 10-min cap), stops Play, encodes `<slug>.mp4` (cameras side by side)
  and `<slug>.gif`, then runs the motion check. Exits non-zero at the first failed step, one progress line per step.
  Project hooks in `unity-harness.json`: `proofCommand` (an adapter command replacing `proof_record`, same args),
  `prePlayEval` (C# run before Play); env `PROOF_ARGS` passes extra adapter args (e.g. `--start 50`).
- Underneath it: the Editor command `unity command proof_record --out <dir> --seconds <s> --cameras Main,OverviewCam`
  (`UnitySkills.Harness.Editor.ProofRecorder`, Play Mode only). It writes `<dir>/<cam>/%04d.png`, `done.txt`
  (`ok frames=N late=L held=H`), `motion.csv`, and `motion_meshes.json`. `Main` = `Camera.main`; `OverviewCam` is created
  when missing, posed from Main.
- Neither `proof.sh` nor `proof_record` (check `unity command`) exists → stop and report `blocked: no proof recorder`.
  Don't improvise a recorder.

Defaults: cameras `Main,OverviewCam`, 24 fps, output `${UNITY_PROJECT}/Proof/<slug>/` (outside `Assets/`, untracked).

## Steps

1. Recompile if scripts changed; run the project's rebuild/import step if source data changed (see `AGENTS.md` /
   `PROJECT_MAP.md`).
2. Note the active scene; open the scene to prove if it isn't active.
3. Test-render the overview camera once and confirm it frames every object the coordinator named (keep it inside walls;
   check the first frame is inside the set). Reposition until it does.
4. Run `tools/unity-harness/proof.sh <slug> <seconds>` as one background job and wait for its completion notice.
   Non-zero exit → report the failing step; don't retry blind. Done when `done.txt` reads `ok frames=N late=0`.
   Without `proof.sh`, do the same steps by hand: `editor_play` → confirm `isPlaying` and the scene → set
   `UnityEngine.Time.timeScale = 1f;` → `proof_record` → wait for `done.txt` (≤10 min, Play checked every 5 s) →
   `editor_stop` → encode (this ffmpeg may lack `drawtext`):
   - `ffmpeg -y -framerate 24 -i Main/%04d.png -framerate 24 -i OverviewCam/%04d.png -filter_complex "[0][1]hstack" -c:v libx264 -pix_fmt yuv420p <slug>.mp4`
   - `ffmpeg -y -i <slug>.mp4 -vf "scale=960:-1:flags=lanczos,split[s0][s1];[s0]palettegen=max_colors=128[p];[s1][p]paletteuse=dither=bayer" <slug>.gif`
5. After stopping, reopen the noted scene if it isn't active.
6. Motion check: `python3 tools/unity-harness/proof/motion_check.py ${UNITY_PROJECT}/Proof/<slug>/motion.csv`
   (exit 1 = events). For every event, read the frames at that time (a few either side) and classify it real / false
   positive. Snaps under ~950 deg/s are often fast gestures.
7. Extract 3-5 stills at key times (`ffmpeg -ss <t> -i <slug>.mp4 -frames:v 1 <png>`), read them yourself, delete them.
8. Report absolute MP4/GIF paths, what happens at which second (GIF time 0 = recording start), and the motion-check
   events with your real/false-positive verdicts.

## Gotchas

- Delete old PNGs in `Proof/<slug>/<cam>/` before reusing a slug; a shorter rerun leaves the previous run's tail frames.
- `proof.sh` stops the Play Mode it entered on any normal exit, but a SIGKILL (e.g. an outer timeout) skips that, and
  the next run refuses with `Editor already in Play Mode; stop it first`. Run `unity command editor_stop` (only for
  Play Mode your own killed run started), then retry.
- `done.txt` may carry extra fields (`held=N`); parse it by prefix (`ok frames=N late=0`), not exact match.
- `capture_game_view --save_path` must be inside the project and lands under `Assets/`; use the recorder instead.
- Need audio or lip sync in step with frames? Record in real-time mode (stepped capture runs faster than real time).
- Visual review comes first: read the frames yourself. The motion check only adds timestamps to look at; its numbers
  never replace looking.
