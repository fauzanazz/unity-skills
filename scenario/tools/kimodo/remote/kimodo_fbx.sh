#!/usr/bin/env bash
# Generate SOMA motion with Kimodo, then convert each BVH to an armature-only FBX.
set -euo pipefail

usage() {
  echo "usage: $0 \"prompt\" Name samples duration" >&2
  exit 2
}
[ "$#" -eq 4 ] || usage

prompt=$1
name=$2
samples=$3
duration=$4
case "$name" in
  ''|.|..|*[!A-Za-z0-9_.-]*) echo "invalid clip name: $name" >&2; exit 2 ;;
esac
case "$samples" in
  ''|*[!0-9]*) echo "samples must be a positive integer" >&2; exit 2 ;;
esac
[ "$samples" -gt 0 ] || { echo "samples must be a positive integer" >&2; exit 2; }
case "$duration" in
  ''|*[!0-9.\-]*) echo "duration must be a number" >&2; exit 2 ;;
esac

KIMODO_DIR="${KIMODO_DIR:-$HOME/kimodo}"
OUTPUT_ROOT="${KIMODO_OUTPUT_DIR:-$KIMODO_DIR/output}"
BLENDER="${BLENDER:-blender}"
CONVERTER="${KIMODO_BVH2FBX:-$HOME/bvh2fbx.py}"
KIMODO_BIN="${KIMODO_BIN:-$KIMODO_DIR/.venv/bin/kimodo_gen}"
[ -x "$KIMODO_BIN" ] || { echo "missing Kimodo CLI: $KIMODO_BIN (run remote/install.sh)" >&2; exit 1; }
[ -f "$CONVERTER" ] || { echo "missing Blender converter: $CONVERTER (run remote/install.sh)" >&2; exit 1; }
command -v "$BLENDER" >/dev/null || { echo "missing Blender: $BLENDER (run remote/install.sh)" >&2; exit 1; }

mkdir -p "$OUTPUT_ROOT"
stage="$(mktemp -d "$OUTPUT_ROOT/.${name}.XXXXXX")"
cleanup() { rm -rf "$stage"; }
trap cleanup EXIT

# The text service is deliberately required. The V100 wrapper runs the encoder
# in fp16; falling back to Kimodo's local bfloat16 encoder is not allowed.
export TEXT_ENCODER_MODE=api
export TEXT_ENCODER_URL="${TEXT_ENCODER_URL:-http://127.0.0.1:9550/}"
export PYTORCH_CUDA_ALLOC_CONF="${PYTORCH_CUDA_ALLOC_CONF:-expandable_segments:True}"

stem="$stage/$name"
echo "=== Kimodo $name (${samples}x ${duration}s) ==="
"$KIMODO_BIN" "$prompt" \
  --model "${KIMODO_MODEL:-Kimodo-SOMA-RP-v1.1}" \
  --duration "$duration" \
  --num_samples "$samples" \
  --bvh --bvh_standard_tpose \
  --output "$stem"

clip_dir="$stage/$name"
if [ "$samples" -eq 1 ]; then
  mkdir -p "$clip_dir"
  mv "$stage/$name.npz" "$clip_dir/${name}_00.npz"
  mv "$stage/$name.bvh" "$clip_dir/${name}_00.bvh"
fi

for npz in "$clip_dir"/"${name}"_*.npz; do
  [ -f "$npz" ] || { echo "missing generated NPZ in $clip_dir" >&2; exit 1; }
  bvh="${npz%.npz}.bvh"
  fbx="${npz%.npz}.fbx"
  [ -f "$bvh" ] || { echo "missing generated BVH: $bvh" >&2; exit 1; }
  "$BLENDER" -b --factory-startup --python "$CONVERTER" -- "$bvh" "$fbx"
done

final="$OUTPUT_ROOT/$name"
if compgen -G "$final/*.fbx" >/dev/null; then
  echo "output already exists with FBX files: $final" >&2
  exit 1
fi
rm -rf "$final"
mv "$clip_dir" "$final"

echo "KIMODO_FBX_OK"
find "$final" -maxdepth 1 -type f -name '*.fbx' -print | sort
