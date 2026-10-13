# Kimodo animation pipeline

Generates humanoid character animation from text prompts with NVIDIA
[Kimodo](https://github.com/nv-tlabs/kimodo) (checkpoint
[nvidia/Kimodo-SOMA-RP-v1.1](https://huggingface.co/nvidia/Kimodo-SOMA-RP-v1.1)) on a remote GPU host, and lands
the takes in Unity as FBX. Humanoid clips store muscle values, not bone positions, so they retarget onto whatever
mesh replaces a placeholder later.

Commands run from the repo root with `K=tools/unity-harness/scenario/kimodo`. Every remote script needs
`KIMODO_HOST=user@host`; there is no default host.

## Files

| File | What it does |
|---|---|
| `remote/install.sh` | Recreates the Kimodo box on a clean Ubuntu GPU host (source in `~/kimodo`, venv, CUDA PyTorch, Blender, the helpers below). |
| `remote/kimodo_fbx.sh` | On the host: prompt → N takes (`.npz` + `.bvh`) → armature-only FBX per take. |
| `remote/kimodo_textencoder_v100.sh` | Text-encoder server in fp16 (sm_70 GPUs such as the V100 have no bf16). |
| `remote/bvh2fbx.py`, `remote/verify_rest.py` | Blender BVH → FBX with the BVH `OFFSET` T-pose keyed at frame 0; the check that FBX rest = BVH rest (exit 1 above 0.5 deg). |
| `run_batch.sh <clips.tsv>` | Uploads a clip manifest and generates every clip on the host. Resumable (clips with FBX are skipped). |
| `fetch.sh <clips.tsv> <dest>` | Pulls one take per clip into a Unity folder; `--all` stages every take; `--pick` swaps a take and records it. |
| `check_posture.py` | Hip height and travel per clip (catches standing "seated" clips); `--takes` scores every take. |
| `check_pointing.py` | Which side a pointing take actually points to. |
| `contact_sheet.py`, `make_gif.py`, `gif_grid.py`, `build_gif_index.py` | Stick-figure filmstrip, GIF per take, all takes of one clip in one PNG, an HTML page of every GIF. |
| `loop_trim.py` | Cuts a take to its best loop window, blends the seam, measures root speed and foot slide, writes the FBX locally (`--travel` for runs). `--selftest` checks it. |

A clip manifest is a TSV: `Name<TAB>samples<TAB>seconds<TAB>prompt` (`#` comments). Picks files are
`Name<TAB>NN[<TAB>reason]`; `fetch.sh` reads/writes `picks-<manifest stem>.tsv` beside the manifest.

## Run it

```bash
H=user@gpu-host
scp -r tools/unity-harness/scenario/kimodo/remote "$H:~/"
ssh "$H" 'bash ~/remote/install.sh'
ssh -t "$H" 'cd ~/kimodo && source .venv/bin/activate && hf auth login'   # gated Llama base of the text encoder
ssh "$H" 'tmux new -d -s kimodo "cd ~/kimodo && ~/kimodo_textencoder_v100.sh 2>&1 | tee ~/textencoder.log"'

KIMODO_HOST=$H $K/run_batch.sh clips.tsv
KIMODO_HOST=$H $K/fetch.sh clips.tsv --all                        # every take -> ~/kimodo-out/clips/
KIMODO_HOST=$H $K/fetch.sh clips.tsv MyGame/Assets/Animations/Kimodo
$K/fetch.sh clips.tsv MyGame/Assets/Animations/Kimodo --pick StandIdle 03 "calmest idle"
```

Then import in Unity as Humanoid (Scale Factor 1). Kimodo quirks an importer must handle: the thigh is `LeftLeg` and
the shin `LeftShin` (Unity's auto-mapper expects `LeftUpLeg`/`LeftLeg`, so map bones explicitly); motion is in
world space (bake XZ for gestures, keep root motion only for locomotion); frame 0 of every FBX is the rest-pose
sentinel, so extract clips from frame 1. Output is 30 fps; never retime it (that brings back foot sliding).
The import log is not evidence: play the clip on a known-good humanoid and look.

## Picking takes without the Editor

Pull the `.npz`/`.bvh` too (the remote venv has no matplotlib), then:

```bash
rsync -az --include='*/' --include='*.npz' --include='*.bvh' --exclude='*' "$H:~/kimodo/output/" ~/kimodo-out/src/
python3 $K/check_posture.py ~/kimodo-out/src --takes                # every take scored
python3 $K/check_posture.py ~/kimodo-out/src picks-clips.tsv        # the takes actually in Unity
python3 $K/check_pointing.py ~/kimodo-out/src/StandPointLeft
python3 $K/make_gif.py --all ~/kimodo-out/src ~/kimodo-out/gifs picks-clips.tsv clips.tsv
python3 $K/build_gif_index.py ~/kimodo-out/gifs [groups.tsv] && open ~/kimodo-out/gifs/index.html
```

Hips sit near 1.0 m standing and 0.55 m seated; travel is near zero for a gesture and metres for a walk. Pick by
intent (no hands overhead or T-pose, turns end at the named angle, walk loops at a steady speed), record it with
`fetch.sh --pick`, so a later plain `fetch.sh` does not revert it.

## Loops

Unity's loopTime treats the last key as the first; Kimodo takes never end where they start. `loop_trim.py` finds the
window whose ends match best and blends the remaining gap over the last 0.5 s. `--travel` (runs) also moves the
window's first hip XZ to the origin and yaws the static Root so the hips travel straight along +Z. It converts with
the local Blender (`BLENDER`, default the macOS app path), so copy the staged FBX into Unity by hand.

```bash
python3 $K/loop_trim.py ~/kimodo-out/src/KidRunLoop/KidRunLoop_00.npz ~/kimodo-out/staged --travel
python3 $K/loop_trim.py --selftest
```

## Prompt rules

- Say "sitting" if you want sitting: the clip name does nothing. Start with "A person ...".
- One or two behaviours per prompt; longer prompts drift. Clips past ~6 s leave the ground (10 s max).
- Things the model would not do in 12-30 takes, so the runtime supplies them: pointing in a chosen direction (arm IK),
  finger shapes (hand-pose layer), nods (head-aim pitch), seated look-backs, head turns past ~45 deg.
