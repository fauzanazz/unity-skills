#!/usr/bin/env python3
"""Draw a stick-figure contact sheet for a Kimodo clip so the motion can be eyeballed.

    python3 contact_sheet.py output/StandIdle/StandIdle_00.npz sheets/StandIdle.png

Reads `posed_joints` (frames, joints, 3) from the .npz and the bone hierarchy from the
matching .bvh, then renders 8 evenly spaced frames left to right. Figures are drawn in a
fixed world box so travel across the frame is visible: a walk drifts sideways, a gesture
stays put.

This is a sanity check, not a preview. It shows pose and travel; it cannot show timing,
foot contact quality, or whether the motion reads as the thing the prompt asked for.
"""
import sys
from pathlib import Path

import numpy as np
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

FRAMES_PER_SHEET = 8


def bvh_parents(bvh_path):
    """Return (names, parent_index) in BVH declaration order."""
    names, parents, stack = [], [], []
    for raw in Path(bvh_path).read_text().splitlines():
        line = raw.strip()
        if line.startswith("ROOT ") or line.startswith("JOINT "):
            names.append(line.split(None, 1)[1])
            parents.append(stack[-1] if stack else -1)
            stack.append(len(names) - 1)
        elif line.startswith("End Site"):
            stack.append(None)  # placeholder, popped by its own closing brace
        elif line == "}":
            if stack:
                stack.pop()
        elif line.startswith("MOTION"):
            break
    return names, parents


def draw(npz_path, out_path):
    npz_path = Path(npz_path)
    data = np.load(npz_path, allow_pickle=True)
    joints = data["posed_joints"]  # (frames, joints, 3)

    bvh = npz_path.with_suffix(".bvh")
    names, parents = bvh_parents(bvh)

    # posed_joints may omit the BVH's synthetic Root; align from the tail.
    offset = len(names) - joints.shape[1]
    bones = [
        (p - offset, i - offset)
        for i, p in enumerate(parents)
        if p >= offset and i >= offset
    ]

    total = joints.shape[0]
    picks = np.linspace(0, total - 1, FRAMES_PER_SHEET).astype(int)

    # Shared box so travel between panels is honest.
    xs, ys, zs = joints[..., 0], joints[..., 1], joints[..., 2]
    pad = 0.25
    xlim = (xs.min() - pad, xs.max() + pad)
    ylim = (min(ys.min(), 0.0) - 0.05, ys.max() + pad)
    span = max(xlim[1] - xlim[0], ylim[1] - ylim[0])

    fig, axes = plt.subplots(
        1, FRAMES_PER_SHEET, figsize=(2.0 * FRAMES_PER_SHEET, 3.4), facecolor="white"
    )
    for ax, f in zip(axes, picks):
        p = joints[f]
        for a, b in bones:
            ax.plot(
                [p[a, 0], p[b, 0]], [p[a, 1], p[b, 1]],
                color="#1f3864", linewidth=1.4, solid_capstyle="round",
            )
        ax.scatter(p[:, 0], p[:, 1], s=1.5, color="#c00000", zorder=3)
        ax.axhline(0.0, color="#cccccc", linewidth=0.8)

        cx = 0.5 * (xlim[0] + xlim[1])
        cy = 0.5 * (ylim[0] + ylim[1])
        ax.set_xlim(cx - span / 2, cx + span / 2)
        ax.set_ylim(cy - span / 2, cy + span / 2)
        ax.set_aspect("equal")
        ax.set_xticks([])
        ax.set_yticks([])
        for side in ax.spines.values():
            side.set_color("#dddddd")
        ax.set_title(f"f{f}", fontsize=7, color="#666666")

    travel = float(np.linalg.norm(joints[-1, 0, [0, 2]] - joints[0, 0, [0, 2]]))
    fig.suptitle(
        f"{npz_path.parent.name}   {total} frames / {total / 30:.1f}s   "
        f"root travel {travel:.2f} m",
        fontsize=10,
    )
    fig.tight_layout(rect=(0, 0, 1, 0.94))

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, dpi=90)
    plt.close(fig)
    return travel


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print(__doc__)
        sys.exit(2)
    t = draw(sys.argv[1], sys.argv[2])
    print(f"OK {sys.argv[2]} travel={t:.2f}m")
