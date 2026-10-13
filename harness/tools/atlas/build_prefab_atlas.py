#!/usr/bin/env python3
"""Turn <unityProject>/docs/prefab-atlas/atlas.ndjson (written by atlas_dump.cs) into <unityProject>/docs/PREFAB_ATLAS.md.

    tools/unity-harness/atlas/run_atlas_dump.sh --fresh       # needs the live Editor
    python3 tools/unity-harness/atlas/build_prefab_atlas.py

The measurements come from the live Unity Editor: every prefab is opened in an
isolated prefab stage, its renderer bounds measured, and a 320px preview rendered.

Groups: one per top-level Assets/ folder, unless unity-harness.json `atlas.packs` names them:
    "atlas": {"packs": [{"prefix": "Assets/MyGame/", "label": "MyGame (ours)", "note": "Project-owned.", "owned": true},
                        {"prefix": "Assets/SomePack/", "label": "Some Pack", "note": "Vendor - never edit."}]}
Listed packs come first, in that order; `owned` packs are counted as project-owned in "Before you build".
"""
import json
import os
import sys
from collections import defaultdict

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
_cfg = os.path.join(ROOT, "unity-harness.json")
CFG = json.load(open(_cfg)) if os.path.isfile(_cfg) else {}
PROJECT = os.path.abspath(os.path.join(ROOT, CFG.get("unityProject", ".")))
ATLAS = os.path.join(PROJECT, "docs", "prefab-atlas", "atlas.ndjson")
OUT = os.path.join(PROJECT, "docs", "PREFAB_ATLAS.md")

# Asset folder prefix -> human label, note, and whether it is ours to edit.
PACKS = [(p["prefix"], p["label"], p.get("note", ""), bool(p.get("owned")))
         for p in (CFG.get("atlas") or {}).get("packs", [])]


def pack_of(path):
    for prefix, label, note, _ in PACKS:
        if path.startswith(prefix):
            return label, note
    parts = path.split("/")
    return (parts[1] if len(parts) > 2 else "Assets (top level)"), ""


def classify(p):
    """Placement class from the measured bounding box. Returns (class, how to place it)."""
    x, y, z = p["sizeX"], p["sizeY"], p["sizeZ"]
    if max(x, y, z) == 0:
        return "empty", "No renderers — logic/holder prefab. Placement is arbitrary."
    footprint = max(x, z)
    thin = min(x, z)
    if p["canvases"] > 0:
        return "ui", "UI panel. Faces the player; place at eye height (~1.6 m) and rotate to face the rig."
    if y < 0.06 and footprint > 0.5:
        return "floor-flat", "Flat and wide — rug/decal. Sits on the floor plane, y=0."
    if y > 1.2 and thin < 0.35 * footprint:
        return "wall", "Tall and thin — wall piece. Back face is the thin side; push it flush against the wall."
    if y < 0.35 and footprint < 0.5:
        return "tabletop", "Small — tabletop/handheld. Place on a surface, not the floor."
    if footprint > 2.0 or y > 2.2:
        return "large", "Large structure. Blocks movement — check the player path before placing."
    return "prop", "Freestanding prop. Sits on the floor or a surface."


def facing(p):
    """Which local axis the front points along, and how sure we are.

    Measured: the tall side of an object is its back (headboard, backrest, wall panel).
    We sample mesh vertices, take the top 20% by height, and see which side of the
    bounding box they sit on. 'assumed' means the object read as symmetric.
    """
    if max(p["sizeX"], p["sizeY"], p["sizeZ"]) == 0:
        return "n/a"
    axis = p.get("frontAxis", "+Z (assumed)")
    if "manual" in axis:
        return f"**{axis.split()[0]}** *(corrected by hand)*"
    if "assumed" in axis:
        return "**+Z** *(assumed — reads symmetric)*"
    strength = max(abs(p.get("topMassX", 0)), abs(p.get("topMassZ", 0)))
    return f"**{axis}** *(measured, {strength:.2f})*"


def pivot(p):
    """Where the pivot sits relative to the geometry — this is what bites when you place things."""
    notes = []
    if abs(p["minY"]) <= 0.01:
        notes.append("base (y=0)")
    elif p["minY"] > 0.01:
        notes.append(f"floats {p['minY']:.2f} m above pivot")
    else:
        notes.append(f"sinks {abs(p['minY']):.2f} m below pivot")
    if abs(p["centerX"]) > 0.05 or abs(p["centerZ"]) > 0.05:
        notes.append(f"off-centre by ({p['centerX']:+.2f}, {p['centerZ']:+.2f}) in XZ")
    return ", ".join(notes)


def dims(p):
    return f"{p['sizeX']:.2f} x {p['sizeY']:.2f} x {p['sizeZ']:.2f}"


def contents(p):
    bits = []
    if p["colliders"]:
        kinds = p["colliderKinds"].replace("|", ", ").replace("Collider", "")
        bits.append(f"{p['colliders']} collider{'s' if p['colliders'] != 1 else ''} ({kinds})")
    else:
        bits.append("**no collider**")
    if p["rigidbodies"]:
        bits.append(f"{p['rigidbodies']} rigidbody")
    if p["lights"]:
        bits.append(f"{p['lights']} light{'s' if p['lights'] != 1 else ''}")
    if p["audio"]:
        bits.append(f"{p['audio']} audio")
    if p["particles"]:
        bits.append(f"{p['particles']} particle")
    if p["animators"]:
        bits.append(f"{p['animators']} animator")
    return "; ".join(bits)


def main():
    if not os.path.exists(ATLAS):
        sys.exit(f"missing {ATLAS} — run tools/unity-harness/atlas/run_atlas_dump.sh first")
    data = [json.loads(line) for line in open(ATLAS) if line.strip()]

    groups = defaultdict(list)
    for p in data:
        label, _ = pack_of(p["path"])
        groups[label].append(p)

    order = [label for _, label, _, _ in PACKS if label in groups]
    order += sorted(k for k in groups if k not in order)

    L = []
    A = L.append
    A("# Prefab Atlas")
    A("")
    A("Every prefab in this project: what it looks like, how big it is, which way it")
    A("faces, and where its pivot sits. Generated, not hand-written — regenerate it")
    A("after adding prefabs (see [Regenerating](#regenerating) at the bottom).")
    A("")
    A(f"**{len(data)} prefabs** measured by opening each one in an isolated prefab stage")
    A("in the live Unity Editor and reading its renderer bounds. Dimensions are metres,")
    A("as **width (X) x height (Y) x depth (Z)**, axis-aligned at the prefab's authored rotation.")
    A("")
    A("## How to read a row")
    A("")
    A("| Column | Meaning |")
    A("|---|---|")
    A("| **Front view** | Rendered looking at the object's measured front. So every picture "
      "shows you the side a player should see. |")
    A("| **Size** | Bounding box of all renderers, in metres. A 1.8 m-tall human is the reference. |")
    A("| **Pivot** | Where the transform origin sits. `base (y=0)` drops straight onto the floor. Anything else needs a y offset when you place it. |")
    A("| **Front faces** | Which local axis the front points along, *before* you rotate it. "
      "To aim the front at a player standing in direction `d`, rotate so this axis lands on `d`. |")
    A("| **Place** | Placement class inferred from the box shape. |")
    A("| **Contents** | Colliders, rigidbodies, lights, audio, particles, animators. **no collider** means the player's hands and raycasts pass straight through. |")
    A("")
    A("### How the front is worked out")
    A("")
    A("Unity prefabs carry no \"front\" flag, so it is measured, not read. The tall side of")
    A("an object is almost always its back: a bed's headboard, a chair's backrest, a")
    A("cabinet's panel. So every prefab's mesh vertices are sampled, the top 20% by height")
    A("taken, and the side of the bounding box they sit on becomes the back. The front is")
    A("the opposite side.")
    A("")
    A("This matters because **asset packs are not authored to a single convention.** Two")
    A("chairs in the same pack can face +X and +Z. Assuming +Z for everything would put")
    A("some of the furniture in backwards.")
    A("")
    A("`*(measured, 0.40)*` is the confidence: how far off-centre the tall geometry sits,")
    A("as a fraction of the box. Above 0.12 counts as measured; below that the object")
    A("reads as symmetric (a table, a vase) and the column says *assumed*. For those,")
    A("rotation is your choice — there is no wrong way round.")
    A("")
    A("**How accurate is it?** On the pack it was tuned on, roughly one in eight *measured*")
    A("fronts was wrong (a fridge whose rear grille is taller than its door) or meaningless")
    A("(a vase). Fix any you spot in `prefab-atlas/overrides.json`")
    A("(`{\"overrides\": {\"Assets/.../X.prefab\": \"+Z\"}}`) — an entry there wins over the")
    A("measurement and is marked *corrected by hand* in the table.")
    A("")

    A("## Contents")
    A("")
    for label in order:
        anchor = label.lower().replace(" ", "-").replace("(", "").replace(")", "").replace("/", "").replace(".", "")
        A(f"- [{label}](#{anchor}) — {len(groups[label])} prefabs")
    A("")

    for label in order:
        note = next((n for _, l, n, _ in PACKS if l == label), "")
        items = sorted(groups[label], key=lambda p: p["path"])
        A(f"## {label}")
        A("")
        if note:
            A(f"*{note}*")
            A("")
        A(f"{len(items)} prefabs.")
        A("")
        A("| Front view | Prefab | Size (W x H x D m) | Pivot | Front faces | Place | Contents |")
        A("|---|---|---|---|---|---|---|")
        for p in items:
            shot = p.get("frontImage") or p.get("image")
            img = f"![]({'prefab-atlas/' + shot})" if shot else ""
            cls, _how = classify(p)
            folder = os.path.dirname(p["path"])
            name = f"**{p['name']}**<br><sub>`{folder}`</sub>"
            if p["variantOf"]:
                name += f"<br><sub>variant of `{os.path.basename(p['variantOf'])}`</sub>"
            A(f"| {img} | {name} | {dims(p)} | {pivot(p)} | {facing(p)} | {cls} | {contents(p)} |")
        A("")

    A("## Placement classes")
    A("")
    A("| Class | What it means when you build a scene |")
    A("|---|---|")
    seen = {}
    for p in data:
        c, how = classify(p)
        seen.setdefault(c, how)
    for c in sorted(seen):
        A(f"| `{c}` | {seen[c]} |")
    A("")

    A("## Placing one from the command line")
    A("")
    A("With the Editor open, you do not need to drag anything. Say you want a chair")
    A("at the origin, turned so its front points north (world +Z). Its front is +X, so it")
    A("needs a -90 degree turn on Y:")
    A("")
    A("```bash")
    A("unity command instantiate_prefab \\")
    A("  --prefab 'Assets/<Pack>/Chair.prefab' \\")
    A("  --name Chair_A")
    A("unity command set_transform --target Chair_A --position '[0,0,0]' --rotation '[0,-90,0]'")
    A("```")
    A("")
    A("The turn you need is the angle from the prefab's **Front faces** axis to the")
    A("direction you want it to look:")
    A("")
    A("| Front faces | Y rotation to face world +Z | +X | -Z | -X |")
    A("|---|---|---|---|---|")
    A("| `+Z` | 0 | 90 | 180 | 270 |")
    A("| `+X` | -90 | 0 | 90 | 180 |")
    A("| `-Z` | 180 | 270 | 0 | 90 |")
    A("| `-X` | 90 | 180 | 270 | 0 |")
    A("")
    A("And mind the **Pivot** column: `base (y=0)` means y=0 puts it on the floor, but")
    A("`floats 0.80 m above pivot` means the prefab sits 0.80 m up from wherever you put")
    A("its transform — place that one at y=0 and it hovers.")
    A("")

    # --- things worth knowing before you build ---
    owned = [prefix for prefix, _, _, own in PACKS if own]
    ours = [p for p in data if any(p["path"].startswith(o) for o in owned)]
    usable = [p for p in data if max(p["sizeX"], p["sizeY"], p["sizeZ"]) > 0]
    no_col = [p for p in usable if p["colliders"] == 0]
    odd_pivot = [p for p in usable if abs(p["minY"]) > 0.05]
    measured = [p for p in usable if "assumed" not in p.get("frontAxis", "")]
    heavy = sorted(usable, key=lambda p: -p["tris"])[:5]

    A("## Before you build")
    A("")
    A(f"- **{len(no_col)} of {len(usable)} prefabs with geometry have no collider.** Hands, "
      "physics and raycasts pass straight through them. Check the Contents column before "
      "you make something interactive.")
    A(f"- **{len(odd_pivot)} prefabs do not sit on their pivot** (more than 5 cm out). Dropping "
      "them at y=0 leaves them floating or sunk into the floor.")
    A(f"- **{len(measured)} prefabs have a measured front**; the rest read as symmetric and can "
      "go in at any rotation.")
    if owned:
        A(f"- **Only {len(ours)} prefabs are project-owned** ("
          + ", ".join(f"`{o}`" for o in owned) + "). Everything else is vendor content — make "
          "a variant rather than editing it, or the next pack update overwrites your work.")
    A("- Heaviest meshes, if you hit frame-rate trouble on the target device: "
      + ", ".join(f"`{p['name']}` ({p['tris']:,} tris)" for p in heavy) + ".")
    A("")

    A("## Regenerating")
    A("")
    A("Needs a running Unity Editor for this project (`unity status` must show `ready`).")
    A("")
    A("```bash")
    A("tools/unity-harness/atlas/run_atlas_dump.sh --fresh    # measures + renders every prefab")
    A("python3 tools/unity-harness/atlas/build_prefab_atlas.py # turns that into this file")
    A("```")
    A("")
    A("The dumper writes `docs/prefab-atlas/atlas.ndjson` plus one PNG per prefab. Both")
    A("live outside `Assets/`, so Unity never imports them and no `.meta` files appear.")
    A("")

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    open(OUT, "w").write("\n".join(L))
    print(f"wrote {OUT} ({len(data)} prefabs, {len(order)} groups)")


if __name__ == "__main__":
    main()
