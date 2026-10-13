---
name: scenario-video-proof
description: "Video proof for a scripted scenario (JSON spec with beats, dialogue and audio cues played by a scenario runtime): record a window of scenario time from real Play Mode, mux the spec's voice/sfx cues onto it, and report lip sync and script drift. Extends unity-video-proof."
---

# Scenario video proof

Read `unity-video-proof` first; its tools, steps 1-8 and gotchas all apply. This skill adds what a scenario changes:
the recording is pinned to **scenario time**, the MP4 gets the spec's audio, and the review checks the script.
The project's `AGENTS.md` names the specifics (spec folder, scene per scenario, recorder adapter, POV camera,
overview poses); it wins over the defaults here.

## Project hooks

- `unity-harness.json` `proofCommand`: the project's scenario recorder adapter (same args as `proof_record`, plus
  `--start <t0>`). It restarts the scenario from 0, fast-forwards to `<t0>`, and records `[t0, t0 + seconds]` on scenario
  time; `<seconds>` = 0 records the whole scenario. No adapter → `proof.sh` records wall time from Play start: say so in
  the report, and pass `<t0>` = the scenario time at the first frame to the mux step anyway.
- `prePlayEval`: C# that makes Play start the scenario under test (e.g. a play-config refresh).
- `scenario.voiceDir` (default `tools/voice-staging`): placeholder voice WAVs + `manifest.tsv`, written by
  `tools/unity-harness/scenario/voice/gen_voice.py` with the `scenario.voices` map (speaker -> `say` voice, locale,
  pitch, tempo). Regenerate them when dialogue text changes, before recording.

## Steps

1. Open the scenario's scene in Edit mode (`AGENTS.md` maps scenario -> scene).
2. `PROOF_ARGS="--start <t0>" tools/unity-harness/proof.sh <slug> <seconds>` from the repo root, one background job.
   Lip sync or audio review: add `PROOF_REALTIME=1` (stepped capture runs faster than real time and drifts from audio).
3. The recording is silent. Before reporting, from the repo root:
   `python3 tools/unity-harness/scenario/proof/mux_audio.py <spec.json> ${UNITY_PROJECT}/Proof/<slug>/<slug>.mp4 <t0>`.
   It adds every voice/sfx/loop cue in place (cue clips from `ScenarioAudioLibrary.asset` entries, else the staged
   placeholder). Report every `no clip for:` line. `--types voice` mixes voices only, handy for onset checks with
   `ffmpeg -af silencedetect`. Scene-driven end fades: `--loop-fade-at <T> --loop-fade-seconds <S>`.
4. Motion check and stills as in `unity-video-proof` steps 6-7. Read stills at each dialogue line's time: the speaker's
   mouth moves while their line plays, and nobody else's does.
5. Script drift: for every numbered step the window covers, check that the actor the spec names does the action (the
   spec's per-action actor field) and that dialogue text matches the spec. An actor/action swap or missing step is
   `script drift`; report it with the spec time, don't patch it in the proof.
6. Report as in `unity-video-proof` step 8, with times given both as GIF seconds and as scenario time (`t0 + s`), plus
   the mux summary (`N one-shots, M loops, K missing`).

## Gotchas

- `<t0>` must be the scenario time at the MP4's first frame; a wrong `<t0>` shifts every cue and reads as bad lip sync.
- Placeholder voices are `say` output: judge timing and loudness against the mouth, not the acting.
- A voice that reads the lines in the wrong language means the `scenario.voices` locale/voice is wrong for that speaker;
  `gen_voice.py` prints `speaker: voice <id> (<locale>)` per speaker so check that line first.
