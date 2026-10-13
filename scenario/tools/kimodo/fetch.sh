#!/usr/bin/env bash
# Pull generated FBX clips off the Kimodo host into the Unity project.
#
#   fetch.sh <clips.tsv> <dest>                              # one take per clip (its pick, else 00) -> <dest>/<Name>.fbx
#   fetch.sh <clips.tsv> --all                               # every take, staged only, for cherry-picking
#   fetch.sh <clips.tsv> <dest> --pick <Clip> <NN> ["reason"] # replace one clip with another take and record it
#
# <dest>: a folder inside the Unity project's Assets/ (e.g. MyGame/Assets/Animations/Kimodo); Unity writes the
# .meta files on the next import. Required env: KIMODO_HOST=user@host (the GPU box run_batch.sh used).
# Optional env: KIMODO_STAGE (default ~/kimodo-out/<manifest stem>), KIMODO_PICKS (default picks-<manifest stem>.tsv
# beside the manifest), KIMODO_REMOTE_DIR (remote folder under ~/kimodo, default output), KIMODO_PICK_REQUIRED=1
# (never copy a clip that has no pick: its _00 had no usable take).
#
# Only folders named in the manifest are pulled; the remote output folder may also hold old smoke-test runs.
set -euo pipefail

usage() { sed -n '3,5p' "$0" | sed 's/^# *//' >&2; exit 2; }
MANIFEST="${1:-}"; DEST="${2:-}"
[ -n "$MANIFEST" ] && [ -n "$DEST" ] || usage
[ -f "$MANIFEST" ] || { echo "no manifest at $MANIFEST" >&2; exit 1; }
STEM="$(basename "$MANIFEST" .tsv)"
STAGE="${KIMODO_STAGE:-$HOME/kimodo-out/$STEM}"
PICKS="${KIMODO_PICKS:-$(cd "$(dirname "$MANIFEST")" && pwd)/picks-$STEM.tsv}"
mkdir -p "$STAGE"

# --pick swaps in a different take for one clip, without re-pulling everything.
if [ "${3:-}" = "--pick" ]; then
  name="${4:?usage: fetch.sh <clips.tsv> <dest> --pick <ClipName> <NN>}"
  sample="${5:?usage: fetch.sh <clips.tsv> <dest> --pick <ClipName> <NN>}"
  src="$STAGE/$name/${name}_${sample}.fbx"
  [ -f "$src" ] || { echo "no such sample: $src (run fetch.sh $MANIFEST --all first)" >&2; exit 1; }
  mkdir -p "$DEST"
  cp "$src" "$DEST/$name.fbx"

  # Record it, so check_posture.py measures the take that is actually in the project
  # rather than always reading sample _00.
  touch "$PICKS"
  grep -v "^$name\b" "$PICKS" > "$PICKS.tmp" 2>/dev/null || true
  if [ -n "${6:-}" ]; then printf '%s\t%s\t%s\n' "$name" "$sample" "$6"; else printf '%s\t%s\n' "$name" "$sample"; fi >> "$PICKS.tmp"
  sort -o "$PICKS" "$PICKS.tmp"
  rm -f "$PICKS.tmp"

  echo "$name.fbx <- sample $sample  (recorded in $(basename "$PICKS"))"
  echo "Reimport it in Unity (Humanoid, the project's Kimodo clip importer if it has one)."
  exit 0
fi
[ "$#" -eq 2 ] || usage
: "${KIMODO_HOST:?set KIMODO_HOST=user@host (the Kimodo GPU box)}"

# Include only the clip folders named in the manifest. These are passed as literal
# --include arguments; an rsync "merge" filter file is read by the sender, which is
# the remote host here, so a local temp file would not be found.
INCLUDES=()
clips=0
while IFS=$'\t' read -r name _rest; do
  case "$name" in ''|\#*) continue ;; esac
  INCLUDES+=(--include="/$name/")
  clips=$((clips+1))
done < "$MANIFEST"

echo "=== pulling $clips clip folders from $KIMODO_HOST to $STAGE ==="
rsync -az --prune-empty-dirs \
  "${INCLUDES[@]}" --include="*.fbx" --exclude="*" \
  "$KIMODO_HOST:~/kimodo/${KIMODO_REMOTE_DIR:-output}/" "$STAGE/"

if [ "$DEST" = "--all" ]; then
  echo "staged only; nothing copied into Unity"
  find "$STAGE" -name "*.fbx" | sort
  exit 0
fi

echo "=== copying one sample per clip into $DEST ==="
mkdir -p "$DEST"
n=0
for d in "$STAGE"/*/; do
  name="$(basename "$d")"

  # Honour a recorded pick. Without this, re-running fetch.sh silently reverts every
  # hand-chosen take back to sample 00.
  sample="00"
  note=""
  if [ -f "$PICKS" ]; then
    recorded="$(awk -v n="$name" -F'\t' '$1==n {print $2; exit}' "$PICKS")"
    if [ -n "$recorded" ]; then
      sample="$recorded"
      note="  (picked)"
    fi
  fi
  if [ -z "$note" ] && [ -n "${KIMODO_PICK_REQUIRED:-}" ]; then
    echo "  $name: no pick in $(basename "$PICKS"), skipped"
    continue
  fi

  src="$d/${name}_${sample}.fbx"
  [ -f "$src" ] || continue
  cp "$src" "$DEST/$name.fbx"
  n=$((n+1))
  echo "  $name.fbx <- $sample$note"
done
echo "=== $n clips in $DEST ==="
echo "Open Unity to import. Per clip: Rig -> Humanoid, Scale Factor 1."
