#!/usr/bin/env bash
# Run a whole Kimodo clip manifest on the remote GPU host (KIMODO_HOST=user@host, required).
#
#   KIMODO_HOST=user@host ./run_batch.sh clips.tsv    # rows: Name<TAB>samples<TAB>seconds<TAB>prompt
#
# Uploads the manifest, loops it through ~/kimodo_fbx.sh on the VPS, and leaves
# the FBX files under ~/kimodo/output/<name>/ there. Pull them with fetch.sh.
#
# Safe to re-run: a clip whose FBX files already exist is skipped, so a failed
# run can be resumed without regenerating what already worked.
set -euo pipefail

MANIFEST="${1:?usage: run_batch.sh <clips.tsv>}"
[ -f "$MANIFEST" ] || { echo "no manifest at $MANIFEST" >&2; exit 1; }

: "${KIMODO_HOST:?set KIMODO_HOST=user@host (the Kimodo GPU box, see remote/install.sh)}"

echo "=== uploading manifest to $KIMODO_HOST ==="
scp -q "$MANIFEST" "$KIMODO_HOST:~/clips.tsv"

echo "=== checking text encoder ==="
ssh "$KIMODO_HOST" 'tmux ls | grep -q "^kimodo:"' || {
  echo "text encoder tmux session is down; start it first:" >&2
  echo "  ssh $KIMODO_HOST 'tmux new -d -s kimodo \"cd ~/kimodo && ~/kimodo_textencoder_v100.sh 2>&1 | tee ~/textencoder.log\"'" >&2
  exit 1
}

ssh "$KIMODO_HOST" 'bash -s' <<'REMOTE'
set -uo pipefail
total=$(grep -cvE '^\s*(#|$)' ~/clips.tsv)
i=0
failed=""
while IFS=$'\t' read -r name samples duration prompt; do
  case "$name" in ''|\#*) continue ;; esac
  i=$((i+1))
  if compgen -G "$HOME/kimodo/output/$name/*.fbx" > /dev/null; then
    echo "[$i/$total] $name -- already done, skipping"
    continue
  fi
  echo "[$i/$total] $name (${samples}x ${duration}s): $prompt"
  # </dev/null: Kimodo/Blender must not eat the manifest this loop reads from stdin.
  if ! ~/kimodo_fbx.sh "$prompt" "$name" "$samples" "$duration" </dev/null 2>&1 | grep -E "^===|KIMODO_FBX_OK|Error|Traceback|\.fbx$"; then
    echo "  !! FAILED: $name"
    failed="$failed $name"
  fi
done < ~/clips.tsv

echo "=== batch complete ==="
[ -n "$failed" ] && echo "failed clips:$failed" || echo "all clips generated"
ls ~/kimodo/output | tr '\n' ' '; echo
REMOTE
