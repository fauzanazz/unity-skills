#!/bin/bash
# Stall check for a Unity-writing omp subagent. Run instead of a bare wait (every <=10 min).
# usage: [UNITY_PROJECT_PATH=<abs project>] tools/unity-harness/unity-watchdog.sh <AgentName> [stall_minutes=10]
# Default project: "unityProject" from <repo>/unity-harness.json, else the repo root.
# Exit 0 = progressing, 2 = STALL (Unity idle AND agent transcript idle), 1 = Unity unreachable.
# ponytail: heuristic (idle Editor + idle transcript); add a Proof-dir mtime check if it false-alarms during long Edit-mode bakes.
# ponytail: macOS-only (`stat -f %m`, BSD `ps etime`); port both if a Linux user needs it.
set -u
AGENT="${1:?agent name}"; LIMIT="${2:-10}"
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
PROJ="$(python3 -c 'import json,sys
try: print(json.load(open(sys.argv[1])).get("unityProject", "."))
except FileNotFoundError: print(".")' "$ROOT/unity-harness.json")" || exit 1
export UNITY_PROJECT_PATH="${UNITY_PROJECT_PATH:-$(cd "$ROOT/$PROJ" && pwd)}"
# omp session dir = "-" + repo path relative to $HOME with "/" -> "-".
REL="${ROOT#"$HOME"/}"
SESS="$(ls -td "$HOME/.omp/agent/sessions/-${REL//\//-}"/*/ 2>/dev/null | head -1)"
LOG="${SESS%/}/$AGENT.jsonl"

state=$(unity command eval 'return (UnityEditor.EditorApplication.isPlaying?"play":"edit")+" compiling="+UnityEditor.EditorApplication.isCompiling+" scene="+UnityEngine.SceneManagement.SceneManager.GetActiveScene().name;' 2>&1 | grep -o '"result":"[^"]*"' | cut -d'"' -f4)
[ -z "$state" ] && { echo "UNREACHABLE: Unity eval failed (busy main thread or Editor closed)"; exit 1; }

idle=-1
[ -n "$SESS" ] && [ -f "$LOG" ] && idle=$(( ( $(date +%s) - $(stat -f %m "$LOG") ) / 60 ))
echo "unity: $state | $AGENT transcript idle: ${idle} min"
# Shell/python loops agents left running (scripts in /tmp), older than LIMIT.
ps -axo pid,etime,command | awk -v lim="$LIMIT" '$3 ~ /(^|\/)(bash|sh|zsh|python3?)$/ && /\/tmp\// && !/unity-watchdog/ {
  n=split($2,a,/[-:]/); m=(n==4)?a[1]*1440+a[2]*60+a[3]:(n==3)?a[1]*60+a[2]:a[1];
  if (m>=lim) print "long-running:", $0 }'

if [[ "$state" == edit* && "$state" != *compiling=True* && $idle -ge $LIMIT ]]; then
  echo "STALL: Editor idle in Edit mode and $AGENT silent for ${idle} min. Inspect history://$AGENT, kill its hung loop, message it."
  exit 2
fi
exit 0
