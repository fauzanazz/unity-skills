#!/usr/bin/env bash
# Publish the Unity runtime payload into a target consumer Unity project.
#
# Usage:
#   ./publish.sh --agent claude|codex|opencode|omp --out <dir>
#   ./publish.sh --agent claude|codex|opencode|omp <dir>
#
# Four fixed host mappings, no engine selector. This publisher is
# NON-DESTRUCTIVE: it replaces only the selected host's managed asset-gen
# directory, stages UNI-200 C# under .unity-skills/source/ (never Assets/),
# compares every managed path to its prior hash in .unity-skills-publish.json,
# refuses unrecorded or hash-changed paths before any write, and atomically
# rewrites the receipt. Sibling skills and all user files are left unchanged.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "$0")" && pwd)"
HELPERS="$REPO_ROOT/scripts"

AGENT=""
OUT=""

usage() {
    sed -n '1,12p' "$0" >&2
}

while [ $# -gt 0 ]; do
    case "$1" in
        --agent) AGENT="${2:-}"; shift 2 ;;
        --out)   OUT="${2:-}";   shift 2 ;;
        -h|--help) usage; exit 0 ;;
        -*) echo "error: unknown option $1" >&2; usage; exit 1 ;;
        *)
            if [ -n "$OUT" ]; then
                echo "error: target specified more than once" >&2
                exit 1
            fi
            OUT="$1"
            shift
            ;;
    esac
done

case "$AGENT" in
    claude)
        MANIFEST="CLAUDE.md"
        SKILLS_DIR_REL=".claude/skills"
        AGENT_NAME="Claude"
        ASSET_SKILL_COMMAND="/asset-gen"
        ;;
    codex)
        MANIFEST="AGENTS.md"
        SKILLS_DIR_REL=".agents/skills"
        AGENT_NAME="Codex"
        ASSET_SKILL_COMMAND='$asset-gen'
        ;;
    opencode)
        MANIFEST="AGENTS.md"
        SKILLS_DIR_REL=".opencode/skills"
        AGENT_NAME="OpenCode"
        ASSET_SKILL_COMMAND='the "asset-gen" skill'
        ;;
    omp)
        MANIFEST="AGENTS.md"
        SKILLS_DIR_REL=".omp/skills"
        AGENT_NAME="OMP"
        ASSET_SKILL_COMMAND="skill://asset-gen"
        ;;
    *) echo "error: --agent must be claude, codex, opencode, or omp" >&2; usage; exit 1 ;;
esac

ENGINE_GUIDE_FILE="unity.md"
RUNTIME_ASSET_DIR="Assets/Game/GameAssets"
SOURCE_DIR_REL=".unity-skills/source"
RECEIPT_REL=".unity-skills-publish.json"

if [ -z "$OUT" ]; then
    echo "error: --out <target_dir> is required" >&2
    usage
    exit 1
fi

TARGET="$(cd "$OUT" 2>/dev/null && pwd || (mkdir -p "$OUT" && cd "$OUT" && pwd))"
if [ "$TARGET" = "$REPO_ROOT" ]; then
    echo "error: refusing to publish into the source repository ($TARGET)" >&2
    exit 1
fi

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

echo "Publishing unity/$AGENT to: $TARGET"

# --- 1. Stage the COMPLETE managed output in a temp tree. ---
mkdir -p "$TMP/skills/asset-gen"
rsync -a --exclude='__pycache__/' "$REPO_ROOT/asset-gen/" "$TMP/skills/asset-gen/"
python3 "$HELPERS/render_dir.py" "$TMP/skills" \
    "AGENT_NAME=$AGENT_NAME" \
    "ASSET_GEN_SKILL_DIR=$SKILLS_DIR_REL/asset-gen" \
    "ASSET_SKILL_COMMAND=$ASSET_SKILL_COMMAND" \
    "RUNTIME_ASSET_DIR=$RUNTIME_ASSET_DIR"
if [ "$AGENT" = "codex" ]; then
    python3 "$HELPERS/generate_codex_metadata.py" "$TMP/skills"
fi

mkdir -p "$TMP/manifest"
cp "$REPO_ROOT/prompts/runtime.md" "$TMP/manifest/$MANIFEST"
python3 "$HELPERS/render_dir.py" "$TMP/manifest" \
    "ASSET_SKILL_COMMAND=$ASSET_SKILL_COMMAND"

cp "$REPO_ROOT/engines/$ENGINE_GUIDE_FILE" "$TMP/$ENGINE_GUIDE_FILE"

mkdir -p "$TMP/source/Runtime" "$TMP/source/Editor"
rsync -a "$REPO_ROOT/engines/Runtime/" "$TMP/source/Runtime/"
rsync -a "$REPO_ROOT/engines/Editor/" "$TMP/source/Editor/"

# --- 2. Reject unresolved ${...} tokens in the rendered docs. ---
if grep -rIn --include='*.md' --include='*.yaml' --include='*.yml' -e '\${' \
    "$TMP/skills" "$TMP/manifest" >/dev/null 2>&1; then
    echo "error: unresolved \${...} token in rendered output" >&2
    exit 1
fi

# --- 3. Build the managed-file map: <target_rel>\t<staged_path>. ---
managed_list="$TMP/managed.list"
: > "$managed_list"
printf '%s\t%s\n' "$MANIFEST" "$TMP/manifest/$MANIFEST" >> "$managed_list"
printf '%s\t%s\n' "$ENGINE_GUIDE_FILE" "$TMP/$ENGINE_GUIDE_FILE" >> "$managed_list"
while IFS= read -r -d '' sp; do
    rel="${sp#"$TMP/skills/asset-gen/"}"
    printf '%s\t%s\n' "$SKILLS_DIR_REL/asset-gen/$rel" "$sp" >> "$managed_list"
done < <(find "$TMP/skills/asset-gen" -type f -print0 | sort -z)
while IFS= read -r -d '' sp; do
    rel="${sp#"$TMP/source/Runtime/"}"
    printf '%s\t%s\n' "$SOURCE_DIR_REL/Runtime/$rel" "$sp" >> "$managed_list"
done < <(find "$TMP/source/Runtime" -type f -print0 | sort -z)
while IFS= read -r -d '' sp; do
    rel="${sp#"$TMP/source/Editor/"}"
    printf '%s\t%s\n' "$SOURCE_DIR_REL/Editor/$rel" "$sp" >> "$managed_list"
done < <(find "$TMP/source/Editor" -type f -print0 | sort -z)

# --- 4. Receipt verify: every managed path vs prior hash; stop before write. ---
RECEIPT_PATH="$TARGET/$RECEIPT_REL"
ASSET_PREFIX="$SKILLS_DIR_REL/asset-gen/"
SOURCE_PREFIX="$SOURCE_DIR_REL/"

cat > "$TMP/verify.py" <<'PYEOF'
import hashlib, json, os, sys

target = os.path.abspath(sys.argv[1])
managed_list = sys.argv[2]
receipt_path = sys.argv[3]
asset_prefix = sys.argv[4]
source_prefix = sys.argv[5]
out_receipt = sys.argv[6]
host = sys.argv[7]
runtime_asset_dir = sys.argv[8]
out_delete = sys.argv[9]

def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()

def inside(target, dst):
    try:
        return os.path.commonpath([target, dst]) == target
    except ValueError:
        return False

entries = []
with open(managed_list, encoding="utf-8") as f:
    for line in f:
        line = line.rstrip("\n")
        if not line:
            continue
        rel, staged = line.split("\t", 1)
        entries.append((rel, staged))

old = {}
receipt_exists = os.path.isfile(receipt_path)
if receipt_exists:
    try:
        with open(receipt_path, encoding="utf-8") as f:
            old = json.load(f).get("managed", {})
    except Exception as exc:
        print(f"CONFLICT: unreadable receipt: {exc}", flush=True)
        sys.exit(3)

conflicts = []
new_hashes = {}
for rel, staged in entries:
    dst = os.path.abspath(os.path.join(target, rel))
    if not inside(target, dst):
        conflicts.append(f"{rel}: destination escapes target")
        continue
    new_hashes[rel] = sha256_file(staged)
    present = os.path.isfile(dst)
    if present:
        if not receipt_exists:
            conflicts.append(f"{rel}: present but no receipt (unrecorded)")
        else:
            prior = old.get(rel)
            if prior is None:
                conflicts.append(f"{rel}: present but unrecorded")
            else:
                if sha256_file(dst) != prior:
                    conflicts.append(f"{rel}: hash changed (managed file modified)")

to_delete = []
if receipt_exists:
    for rel_old in old:
        if (rel_old.startswith(asset_prefix) or rel_old.startswith(source_prefix)) \
                and rel_old not in new_hashes:
            dst = os.path.abspath(os.path.join(target, rel_old))
            if not inside(target, dst):
                conflicts.append(f"{rel_old}: destination escapes target")
                continue
            if not os.path.isfile(dst):
                continue
            prior = old.get(rel_old)
            if prior is None:
                conflicts.append(f"{rel_old}: present but unrecorded")
                continue
            if sha256_file(dst) != prior:
                conflicts.append(f"{rel_old}: hash changed (managed file modified)")
                continue
            to_delete.append(rel_old)

if conflicts:
    for c in conflicts:
        print("CONFLICT: " + c, flush=True)
    sys.exit(3)

with open(out_receipt, "w", encoding="utf-8") as f:
    json.dump({
        "version": 1,
        "host": host,
        "engine": "unity",
        "runtime_asset_dir": runtime_asset_dir,
        "managed": new_hashes,
    }, f, indent=2, sort_keys=True)
    f.write("\n")
with open(out_delete, "w", encoding="utf-8") as f:
    for rel in sorted(set(to_delete)):
        f.write(rel + "\n")
PYEOF

if ! python3 "$TMP/verify.py" "$TARGET" "$managed_list" "$RECEIPT_PATH" \
        "$ASSET_PREFIX" "$SOURCE_PREFIX" "$TMP/receipt.json" \
        "$AGENT" "$RUNTIME_ASSET_DIR" "$TMP/to_delete.list"; then
    echo "error: publish aborted before any write (conflict)" >&2
    exit 1
fi

# --- 5. Replace only receipt-verified paths, then delete superseded managed files. ---
while IFS=$'\t' read -r rel staged; do
    dst="$TARGET/$rel"
    mkdir -p "$(dirname "$dst")"
    cp "$staged" "$dst"
done < "$managed_list"

if [ -s "$TMP/to_delete.list" ]; then
    while IFS= read -r rel; do
        rm -f -- "$TARGET/$rel"
    done < "$TMP/to_delete.list"
fi

# --- 6. Atomically write the new path/hash receipt. ---
cp "$TMP/receipt.json" "$RECEIPT_PATH.tmp"
mv -f "$RECEIPT_PATH.tmp" "$RECEIPT_PATH"
echo "Wrote $RECEIPT_REL"

# --- 7. Add missing ignore lines without duplicates. ---
GITIGNORE_ADD="$TMP/gitignore-add"
{
    case "$AGENT" in
        claude)   printf '.claude\nCLAUDE.md\n' ;;
        codex)    printf '.agents\nAGENTS.md\n.codex\n' ;;
        opencode) printf '.opencode\nAGENTS.md\n' ;;
        omp)      printf '.omp\nAGENTS.md\n' ;;
    esac
    printf '%s\n' "$ENGINE_GUIDE_FILE" '.unity-skills' \
        'Assets/Game/GameAssets/' 'Assets/Game/Generated/' \
        'Assets/Game/Generated.__staging__/' 'Assets/Game/Generated.__backup__/' \
        'Library/' 'Temp/' 'Obj/' 'Logs/' 'Builds/' 'Captures/'
} > "$GITIGNORE_ADD"

if [ ! -f "$TARGET/.gitignore" ]; then
    cp "$GITIGNORE_ADD" "$TARGET/.gitignore"
    echo "Created .gitignore"
else
    while IFS= read -r line; do
        grep -qxF "$line" "$TARGET/.gitignore" || printf '%s\n' "$line" >> "$TARGET/.gitignore"
    done < "$GITIGNORE_ADD"
    echo "Updated .gitignore"
fi

echo "Done."
