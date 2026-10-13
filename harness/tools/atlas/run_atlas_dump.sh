#!/usr/bin/env bash
# Drive atlas_dump.cs to completion against the running Unity Editor.
# The pipeline kills any eval that holds the main thread past 5 s, so the dumper
# works in ~3.2 s slices and records a cursor; this just calls it until done.
#
#   tools/unity-harness/atlas/run_atlas_dump.sh [--fresh]
#
# --fresh deletes the cursor so the run starts from prefab 0.
# Project: "unityProject" from <repo>/unity-harness.json, else the repo root.

set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../../.." && pwd)"
PROJ="$(python3 -c 'import json,sys
try: print(json.load(open(sys.argv[1])).get("unityProject", "."))
except FileNotFoundError: print(".")' "$ROOT/unity-harness.json")" || exit 1
PROJECT="$(cd "$ROOT/$PROJ" && pwd)" || exit 1
CURSOR="$PROJECT/docs/prefab-atlas/.cursor"

if [[ "${1:-}" == "--fresh" ]]; then
  rm -f "$CURSOR"
  echo "cursor reset"
fi

cd "$PROJECT"

for attempt in $(seq 1 400); do
  line=$(unity command eval_file --file "$HERE/atlas_dump.cs" --timeout 60 --json 2>&1 \
    | python3 -c '
import sys, json
try:
    d = json.load(sys.stdin)
except Exception as e:
    print("PARSE_FAIL " + str(e)); raise SystemExit
if d.get("success"):
    print(d["data"]["result"]["result"].strip())
else:
    print("FAIL " + json.dumps(d.get("errors"))[:300])
')
  echo "[$attempt] $line"
  case "$line" in
    done=true*) echo "complete"; exit 0 ;;
    FAIL*|PARSE_FAIL*) echo "aborting"; exit 1 ;;
  esac
done

echo "hit attempt cap without finishing"
exit 1
