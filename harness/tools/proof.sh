#!/usr/bin/env bash
# Record a Play Mode video proof: <project>/Proof/<slug>/<slug>.mp4 (cameras side by side), <slug>.gif, motion check.
# usage: [UNITY_PROJECT_PATH=<abs project>] tools/unity-harness/proof.sh <slug> <seconds> [cams=Main,OverviewCam]
# env: PROOF_FPS (24), PROOF_SIZE per camera (640x360), PROOF_REALTIME=1 (wall-clock pacing for audio/lip sync),
#      PROOF_COMMAND (Editor command that starts the recording; default "proofCommand" from unity-harness.json, else
#      proof_record), PROOF_ARGS (extra args for it, e.g. "--start 50" for a project adapter).
# unity-harness.json "prePlayEval": C# run via `unity command eval` right before Play (e.g. a play-config refresh).
# Default project: "unityProject" from <repo>/unity-harness.json, else the repo root.
# Fail-fast: one progress line per step, exit 1 at the first failed step, every wait capped (play 120 s, stop 60 s,
# recording 10 min). Play Mode this script entered is stopped again on any exit.
set -euo pipefail
SLUG="${1:?usage: proof.sh <slug> <seconds> [cams]}"; SECS="${2:?usage: proof.sh <slug> <seconds> [cams]}"
CAMS="${3:-Main,OverviewCam}"
FPS="${PROOF_FPS:-24}"; SIZE="${PROOF_SIZE:-640x360}"; REALTIME="${PROOF_REALTIME:-0}"
HERE="$(cd "$(dirname "$0")" && pwd)"; ROOT="$(cd "$HERE/../.." && pwd)"

say() { echo "proof: $*"; }
die() { echo "proof: FAILED: $*" >&2; exit 1; }
[[ "$SLUG" =~ ^[A-Za-z0-9._-]+$ ]] || die "slug must match [A-Za-z0-9._-]+"
[[ "$SECS" =~ ^[0-9]+([.][0-9]+)?$ && "$FPS" =~ ^[0-9]+$ && "$SIZE" =~ ^[0-9]+x[0-9]+$ ]] || die "bad seconds/PROOF_FPS/PROOF_SIZE"
command -v ffmpeg >/dev/null || die "ffmpeg not on PATH"
command -v unity >/dev/null || die "unity CLI not on PATH"

cfg() {  # cfg <key> <default>: top-level value from <repo>/unity-harness.json
  python3 -c 'import json,sys
try: print(json.load(open(sys.argv[1])).get(sys.argv[2], sys.argv[3]))
except FileNotFoundError: print(sys.argv[3])' "$ROOT/unity-harness.json" "$1" "$2"
}
PROJ="$(cfg unityProject .)"
CMD="${PROOF_COMMAND:-$(cfg proofCommand proof_record)}"
PRE_PLAY="$(cfg prePlayEval '')"
read -r -a XARGS <<< "${PROOF_ARGS:-}"
export UNITY_PROJECT_PATH="${UNITY_PROJECT_PATH:-$(cd "$ROOT/$PROJ" && pwd)}"
OUT="$UNITY_PROJECT_PATH/Proof/$SLUG"
IFS=',' read -r -a CAM_LIST <<< "$CAMS"

# Pipeline command -> its result as plain text; empty when the Editor is unreachable or the call failed.
u() {
  unity --no-banner --non-interactive command --timeout 15 --json "$@" 2>/dev/null | python3 -c 'import json,sys
try: d = json.load(sys.stdin)
except ValueError: sys.exit()
r = (d.get("data") or {}).get("result") if d.get("success") else None
if isinstance(r, dict) and "result" in r: r = r["result"] if r.get("success", True) else None  # eval nests its own envelope
print(r if isinstance(r, str) else "" if r is None else json.dumps(r))' || true
}
state() { u eval 'return (UnityEditor.EditorApplication.isPlaying?"play":"edit")+" "+UnityEditor.EditorApplication.isCompiling+" "+UnityEngine.SceneManagement.SceneManager.GetActiveScene().name;'; }
# wait_for <regex> <seconds>: poll state every 2 s until it matches; die on timeout.
wait_for() {
  local s="" t0=$SECONDS
  while (( SECONDS - t0 < $2 )); do s="$(state)"; [[ "$s" =~ $1 ]] && return 0; sleep 2; done
  die "state '$s' never matched /$1/ within $2 s"
}

STARTED=0
cleanup() { if [[ $STARTED == 1 ]]; then STARTED=0; u editor_stop >/dev/null; fi; }
trap cleanup EXIT

say "[1/7] editor state ($UNITY_PROJECT_PATH)"
S="$(state)"
[[ -n "$S" ]] || die "Unity unreachable (Editor closed, busy, or in Safe Mode)"
read -r MODE COMPILING SCENE <<< "$S"
[[ "$MODE" == edit ]] || die "Editor already in Play Mode; stop it first (proof.sh only stops Play Mode it started)"
[[ "$COMPILING" == False ]] || die "Editor is compiling; retry when it finishes"
say "      scene=$SCENE"

say "[2/7] enter Play Mode"
if [[ -n "$PRE_PLAY" ]]; then R="$(u eval "$PRE_PLAY")"; say "      prePlayEval -> ${R:-<no result>}"; fi
STARTED=1
[[ "$(u editor_play)" == *"play mode"* ]] || die "editor_play failed"
wait_for "^play False $SCENE\$" 120

say "[3/7] $CMD $SECS s @ $FPS fps ${SIZE} cams=$CAMS ${PROOF_ARGS:-}"
RT=(); [[ $REALTIME == 1 ]] && RT=(--realtime true)
R="$(u "$CMD" --out "$OUT" --seconds "$SECS" --cameras "$CAMS" --fps "$FPS" \
  --width "${SIZE%x*}" --height "${SIZE#*x}" ${RT[@]+"${RT[@]}"} ${XARGS[@]+"${XARGS[@]}"})"
[[ "$R" == recording* ]] || die "$CMD: ${R:-no result (command missing? publish the harness layer and install-source)}"

say "[4/7] wait for done.txt (Play checked every 5 s, cap 600 s)"
MISS=0; T0=$SECONDS; LAST=-1; MOVED=$SECONDS
while [[ ! -f "$OUT/done.txt" ]]; do
  (( SECONDS - T0 < 600 )) || die "no done.txt after 600 s"
  N=$(find "$OUT/${CAMS%%,*}" -name '*.png' 2>/dev/null | wc -l | tr -d ' ')
  if (( N != LAST )); then LAST=$N; MOVED=$SECONDS; fi
  # A project adapter may fast-forward to a later start without frames: allow 5 min before the first one.
  (( SECONDS - MOVED < (N == 0 ? 300 : 60) )) || die "stalled: no new frame in time ($N captured; Play Mode paused?)"
  S="$(state)"
  if [[ -z "$S" ]]; then (( ++MISS < 4 )) || die "Unity unreachable for 4 checks in a row"; else MISS=0; fi
  [[ -z "$S" || "$S" == play* ]] || die "Play Mode ended before done.txt (state: $S)"
  sleep 5
done
read -r DONE < "$OUT/done.txt"
say "      $DONE"

say "[5/7] exit Play Mode"
u editor_stop >/dev/null
STARTED=0
wait_for "^edit " 60
[[ "$DONE" == ok* ]] || die "recording: $DONE"

say "[6/7] encode $SLUG.mp4 + $SLUG.gif"
ARGS=(); for c in "${CAM_LIST[@]}"; do ARGS+=(-framerate "$FPS" -i "$OUT/$c/%04d.png"); done
N=${#CAM_LIST[@]}
FILTER="[0:v]null[v]"; (( N > 1 )) && FILTER="$(for (( i = 0; i < N; i++ )); do printf '[%d:v]' "$i"; done)hstack=inputs=$N[v]"
ffmpeg -v error -y "${ARGS[@]}" -filter_complex "$FILTER" -map "[v]" -c:v libx264 -pix_fmt yuv420p "$OUT/$SLUG.mp4" \
  || die "ffmpeg mp4"
ffmpeg -v error -y -i "$OUT/$SLUG.mp4" \
  -vf "scale=960:-1:flags=lanczos,split[s0][s1];[s0]palettegen=max_colors=128[p];[s1][p]paletteuse=dither=bayer" \
  "$OUT/$SLUG.gif" || die "ffmpeg gif"

say "[7/7] motion check"
set +e; python3 "$HERE/proof/motion_check.py" "$OUT/motion.csv"; MC=$?; set -e
(( MC <= 1 )) || die "motion_check crashed (exit $MC)"
(( MC == 0 )) || say "      motion events above: read the frames at those times"
say "done: $OUT/$SLUG.mp4 $OUT/$SLUG.gif"
