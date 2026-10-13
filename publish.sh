#!/usr/bin/env bash
# Publish the unity-skills payload into a target consumer Unity project.
#
# Usage:
#   ./publish.sh --agent claude|codex|opencode|omp [--layers proof-loop,harness[,scenario]] [--with-scenario] --out <dir>
#   ./publish.sh --agent claude|codex|opencode|omp [--layers proof-loop,harness[,scenario]] [--with-scenario] <dir>
#
# Layers: proof-loop (asset-gen skill, unity.md, UNI-200 C# staged under
# .unity-skills/source/, the runtime manifest), harness (harness skills,
# tools/unity-harness/, the ProofRecorder C# staged under .unity-skills/source/Editor/Harness/,
# and for omp the .omp/agents roster + .omp/rules), and scenario (opt-in, needs harness:
# scenario skills + tools/unity-harness/scenario/). --with-scenario adds scenario to the selected layers.
# --layers is persisted in <dir>/unity-harness.json; without it the config's
# "layers" apply, else proof-loop,harness. NON-DESTRUCTIVE: every managed path
# is compared to its prior hash in .unity-skills-publish.json, unrecorded or
# hash-changed paths abort before any write, and receipt paths no longer
# published are deleted. The host manifest (AGENTS.md/CLAUDE.md) is seeded only
# when absent and is never managed; so are the harness docs seeds (PROJECT_MAP.md,
# docs/learnings.yaml, docs/wiki/{index,AGENTS}.md under unityProject). User files are left unchanged.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "$0")" && pwd)"
HELPERS="$REPO_ROOT/scripts"

AGENT=""
OUT=""
LAYERS_ARG=""

usage() {
    sed -n '2,19p' "$0" >&2
}

while [ $# -gt 0 ]; do
    case "$1" in
        --agent)  AGENT="${2:-}";      shift 2 ;;
        --out)    OUT="${2:-}";        shift 2 ;;
        --layers) LAYERS_ARG="${2:-}"; shift 2 ;;
        --with-scenario) WITH_SCENARIO=1; shift ;;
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
CONFIG_REL="unity-harness.json"
DEFAULT_LAYERS="proof-loop,harness"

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

# --- 0. Resolve layers and the Unity project path from unity-harness.json. ---
CONFIG="$TARGET/$CONFIG_REL"
cfg() {  # cfg <key> <default>: config value, lists joined with ","
    python3 -c 'import json, sys
try:
    v = json.load(open(sys.argv[1])).get(sys.argv[2])
except FileNotFoundError:
    v = None
print(sys.argv[3] if v is None else ",".join(v) if isinstance(v, list) else v)' "$CONFIG" "$1" "$2"
}
LAYERS="${LAYERS_ARG:-$(cfg layers "$DEFAULT_LAYERS")}"
UNITY_PROJECT="$(cfg unityProject .)"
[ -n "$LAYERS" ] || { echo "error: no layers selected" >&2; exit 1; }
for layer in ${LAYERS//,/ }; do
    case "$layer" in
        proof-loop|harness|scenario) ;;
        *) echo "error: unknown layer '$layer' (expected proof-loop, harness, scenario)" >&2; exit 1 ;;
    esac
done
has_layer() { case ",$LAYERS," in *",$1,"*) return 0 ;; esac; return 1; }
if [ -n "${WITH_SCENARIO:-}" ] && ! has_layer scenario; then
    LAYERS="$LAYERS,scenario"
    LAYERS_ARG="$LAYERS"  # persisted below, so a plain republish keeps the scenario files
fi
if has_layer scenario && ! has_layer harness; then
    echo "error: layer scenario needs harness (its skills and tools build on proof.sh)" >&2; exit 1
fi

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

echo "Publishing unity/$AGENT [$LAYERS] to: $TARGET"

# --- 1. Stage the COMPLETE managed output at its target-relative paths. ---
STAGE="$TMP/out"
SKILLS="$TMP/skills"
SEED="$TMP/seed"
mkdir -p "$STAGE" "$SKILLS" "$SEED"
: > "$SEED/$MANIFEST"

if has_layer proof-loop; then
    rsync -a --exclude='__pycache__/' "$REPO_ROOT/asset-gen/" "$SKILLS/asset-gen/"
    cat "$REPO_ROOT/prompts/runtime.md" >> "$SEED/$MANIFEST"
    cp "$REPO_ROOT/engines/$ENGINE_GUIDE_FILE" "$STAGE/$ENGINE_GUIDE_FILE"
    mkdir -p "$STAGE/$SOURCE_DIR_REL"
    rsync -a "$REPO_ROOT/engines/Runtime/" "$STAGE/$SOURCE_DIR_REL/Runtime/"
    rsync -a --exclude='Harness/' "$REPO_ROOT/engines/Editor/" "$STAGE/$SOURCE_DIR_REL/Editor/"
fi

if has_layer harness; then
    rsync -a --exclude='__pycache__/' "$REPO_ROOT/harness/skills/" "$SKILLS/"
    rsync -a --exclude='__pycache__/' "$REPO_ROOT/harness/tools/" "$STAGE/tools/unity-harness/"
    mkdir -p "$STAGE/$SOURCE_DIR_REL/Editor"
    rsync -a "$REPO_ROOT/engines/Editor/Harness/" "$STAGE/$SOURCE_DIR_REL/Editor/Harness/"
    if [ "$AGENT" = "omp" ]; then
        rsync -a "$REPO_ROOT/harness/agents/" "$STAGE/.omp/agents/"
        rsync -a "$REPO_ROOT/harness/rules/" "$STAGE/.omp/rules/"
        python3 "$HELPERS/render_dir.py" "$STAGE/.omp" "UNITY_PROJECT=$UNITY_PROJECT"
    else
        # No roster on other hosts: the shared rules become a section of the seeded manifest.
        [ -s "$SEED/$MANIFEST" ] && printf '\n' >> "$SEED/$MANIFEST"
        awk 'NR==1 && $0=="---" {fm=1; next} fm && $0=="---" {fm=0; skip=1; next} fm {next}
             skip && $0=="" {next} {skip=0; print}' \
            "$REPO_ROOT/harness/rules/unity-harness.md" >> "$SEED/$MANIFEST"
    fi
    # Project facts the roster reads first (POV camera, proof procedure, lane folders).
    [ -s "$SEED/$MANIFEST" ] && printf '\n' >> "$SEED/$MANIFEST"
    cat "$REPO_ROOT/harness/templates/AGENTS.md" >> "$SEED/$MANIFEST"
    # User-owned docs (PROJECT_MAP.md, docs/learnings.yaml, docs/wiki/{index,AGENTS}.md): seeded into the
    # Unity project only when absent (step 5), never managed.
    rsync -a "$REPO_ROOT/harness/templates/project/" "$SEED/project/"
    HARNESS_TOOLS="$(python3 -c 'import os, sys; print(os.path.relpath(sys.argv[1], sys.argv[2]))' \
        "$TARGET/tools/unity-harness" "$TARGET/$UNITY_PROJECT")"
    python3 "$HELPERS/render_dir.py" "$SEED/project" "HARNESS_TOOLS=$HARNESS_TOOLS"
fi

if has_layer scenario; then
    rsync -a --exclude='__pycache__/' "$REPO_ROOT/scenario/skills/" "$SKILLS/"
    rsync -a --exclude='__pycache__/' "$REPO_ROOT/scenario/tools/" "$STAGE/tools/unity-harness/scenario/"
fi

python3 "$HELPERS/render_dir.py" "$SKILLS" \
    "AGENT_NAME=$AGENT_NAME" \
    "ASSET_GEN_SKILL_DIR=$SKILLS_DIR_REL/asset-gen" \
    "ASSET_SKILL_COMMAND=$ASSET_SKILL_COMMAND" \
    "RUNTIME_ASSET_DIR=$RUNTIME_ASSET_DIR" \
    "UNITY_PROJECT=$UNITY_PROJECT"
if [ "$AGENT" = "codex" ]; then
    python3 "$HELPERS/generate_codex_metadata.py" "$SKILLS"
fi
mkdir -p "$STAGE/$SKILLS_DIR_REL"
rsync -a "$SKILLS/" "$STAGE/$SKILLS_DIR_REL/"

python3 "$HELPERS/render_dir.py" "$SEED" \
    "ASSET_SKILL_COMMAND=$ASSET_SKILL_COMMAND" \
    "UNITY_PROJECT=$UNITY_PROJECT"

# --- 2. Reject unresolved ${...} tokens in the rendered docs (the guide keeps its BIND guards). ---
if grep -rIn --include='*.md' --include='*.yaml' --include='*.yml' --exclude="$ENGINE_GUIDE_FILE" \
        -e '\${' "$STAGE" "$SEED" >/dev/null 2>&1; then
    echo "error: unresolved \${...} token in rendered output" >&2
    exit 1
fi

# --- 3. Build the managed-file map: <target_rel>\t<staged_path>. ---
managed_list="$TMP/managed.list"
: > "$managed_list"
while IFS= read -r -d '' sp; do
    printf '%s\t%s\n' "${sp#"$STAGE/"}" "$sp" >> "$managed_list"
done < <(find "$STAGE" -type f -print0 | sort -z)

# --- 4. Receipt verify: every managed path vs prior hash; stop before write. ---
RECEIPT_PATH="$TARGET/$RECEIPT_REL"

cat > "$TMP/verify.py" <<'PYEOF'
import hashlib, json, os, sys

(target, managed_list, receipt_path, out_receipt, host, runtime_asset_dir,
 out_delete, layers, manifest) = sys.argv[1:10]
target = os.path.abspath(target)

def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()

def inside(dst):
    try:
        return os.path.commonpath([target, dst]) == target
    except ValueError:
        return False

entries = []
with open(managed_list, encoding="utf-8") as f:
    for line in f:
        line = line.rstrip("\n")
        if line:
            entries.append(tuple(line.split("\t", 1)))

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
    if not inside(dst):
        conflicts.append(f"{rel}: destination escapes target")
        continue
    new_hashes[rel] = sha256_file(staged)
    if os.path.isfile(dst):
        prior = old.get(rel)
        if not receipt_exists:
            conflicts.append(f"{rel}: present but no receipt (unrecorded)")
        elif prior is None:
            conflicts.append(f"{rel}: present but unrecorded")
        elif sha256_file(dst) != prior:
            conflicts.append(f"{rel}: hash changed (managed file modified)")

# Every recorded path that is no longer published is stale and deleted, except
# the host manifest: older publishers managed it; it is now user-owned and kept.
to_delete = []
for rel_old, prior in old.items():
    if rel_old in new_hashes or rel_old == manifest:
        continue
    dst = os.path.abspath(os.path.join(target, rel_old))
    if not inside(dst):
        conflicts.append(f"{rel_old}: destination escapes target")
    elif os.path.isfile(dst):
        if sha256_file(dst) != prior:
            conflicts.append(f"{rel_old}: hash changed (managed file modified)")
        else:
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
        "layers": layers.split(","),
        "runtime_asset_dir": runtime_asset_dir,
        "managed": new_hashes,
    }, f, indent=2, sort_keys=True)
    f.write("\n")
with open(out_delete, "w", encoding="utf-8") as f:
    for rel in sorted(to_delete):
        f.write(rel + "\n")
PYEOF

if ! python3 "$TMP/verify.py" "$TARGET" "$managed_list" "$RECEIPT_PATH" \
        "$TMP/receipt.json" "$AGENT" "$RUNTIME_ASSET_DIR" "$TMP/to_delete.list" \
        "$LAYERS" "$MANIFEST"; then
    echo "error: publish aborted before any write (conflict)" >&2
    exit 1
fi

# --- 5. Replace receipt-verified paths, delete stale ones, seed the manifest. ---
while IFS=$'\t' read -r rel staged; do
    dst="$TARGET/$rel"
    mkdir -p "$(dirname "$dst")"
    cp "$staged" "$dst"
done < "$managed_list"

while IFS= read -r rel; do
    rm -f -- "$TARGET/$rel"
    echo "Removed stale $rel"
    # Prune parents the delete emptied; rmdir refuses non-empty dirs, so user files stop it.
    d="$(dirname "$rel")"
    while [ "$d" != "." ] && rmdir -- "$TARGET/$d" 2>/dev/null; do d="$(dirname "$d")"; done
done < "$TMP/to_delete.list"

if [ -s "$SEED/$MANIFEST" ] && [ ! -e "$TARGET/$MANIFEST" ]; then
    cp "$SEED/$MANIFEST" "$TARGET/$MANIFEST"
    echo "Seeded $MANIFEST"
fi

if [ -d "$SEED/project" ]; then
    while IFS= read -r rel; do
        dst="$TARGET/$UNITY_PROJECT/$rel"
        [ -e "$dst" ] && continue
        mkdir -p "$(dirname "$dst")"
        cp "$SEED/project/$rel" "$dst"
        echo "Seeded $UNITY_PROJECT/$rel"
    done < <(cd "$SEED/project" && find . -type f | sed 's|^\./||' | sort)
fi

# --- 6. Persist an explicit --layers choice in the user-owned config. ---
if [ -n "$LAYERS_ARG" ]; then
    python3 - "$CONFIG" "$LAYERS" <<'PYEOF'
import json, os, sys
path, layers = sys.argv[1], sys.argv[2].split(",")
data = json.load(open(path)) if os.path.exists(path) else {"unityProject": "."}
if data.get("layers") != layers or not os.path.exists(path):
    data["layers"] = layers
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
        f.write("\n")
    print("Wrote unity-harness.json layers")
PYEOF
fi

# --- 7. Atomically write the new path/hash receipt. ---
cp "$TMP/receipt.json" "$RECEIPT_PATH.tmp"
mv -f "$RECEIPT_PATH.tmp" "$RECEIPT_PATH"
echo "Wrote $RECEIPT_REL"

# --- 8. Add missing ignore lines without duplicates. The managed payload, the
# manifest, and the receipt are committed so teammates get them on clone.
# Unity paths go to the Unity project's .gitignore (a nested project may be its own repo); repo-level ones to the root.
UNITY_IGNORE="$TMP/gitignore-unity"
ROOT_IGNORE="$TMP/gitignore-root"
{
    printf '%s\n' 'Library/' 'Temp/' 'Obj/' 'Logs/' 'Builds/'
    if has_layer proof-loop; then
        printf '%s\n' 'Assets/Game/GameAssets/' 'Assets/Game/Generated/' \
            'Assets/Game/Generated.__staging__/' 'Assets/Game/Generated.__backup__/' \
            'Captures/'
    fi
    if has_layer harness; then
        printf '%s\n' 'Proof/'
    fi
} > "$UNITY_IGNORE"
{
    if has_layer proof-loop; then printf '%s\n' '.unity-skills'; fi
    if has_layer harness; then printf '%s\n' '__pycache__/'; fi
} > "$ROOT_IGNORE"

add_ignores() {  # add_ignores <dir> <lines-file>; skips lines git already ignores there (e.g. via /[Ll]ibrary/)
    local gi="$1/.gitignore" rel="${1#"$TARGET"}"
    [ -s "$2" ] || return 0
    if [ ! -f "$gi" ]; then
        cp "$2" "$gi"
        echo "Created .${rel}/.gitignore"
    else
        while IFS= read -r line; do
            grep -qxF "$line" "$gi" || git -C "$1" check-ignore -q --no-index "$line" 2>/dev/null \
                || printf '%s\n' "$line" >> "$gi"
        done < "$2"
        echo "Updated .${rel}/.gitignore"
    fi
}
if [ "$UNITY_PROJECT" = "." ]; then
    cat "$ROOT_IGNORE" >> "$UNITY_IGNORE"
    add_ignores "$TARGET" "$UNITY_IGNORE"
else
    mkdir -p "$TARGET/$UNITY_PROJECT"
    add_ignores "$TARGET/$UNITY_PROJECT" "$UNITY_IGNORE"
    add_ignores "$TARGET" "$ROOT_IGNORE"
fi

echo "Done."
