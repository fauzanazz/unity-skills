#!/usr/bin/env python3
"""Render a Kimodo clip as an animated GIF you can actually look at.

    python3 make_gif.py output/SitMock/SitMock_00.npz gifs/SitMock.gif
    python3 make_gif.py --all output gifs [picks.tsv] [clips.tsv]

Three things make the output readable where a raw joint dump is not:

1. Fingers, jaw and eyes are dropped. They are 50 of the 77 joints and they
   collapse into an unreadable blob at this size. Only the body is drawn.
2. The camera is aimed three-quarters-on relative to where the character
   actually faces, read from `global_root_heading`. A fixed front view flattens
   every forward gesture (pointing, reaching, handing over) into nothing.
3. The camera is fixed in world space for the whole clip, so a walk reads as
   travel across the frame rather than a treadmill.

Left limbs are drawn in orange and right limbs in blue, so you can tell which
hand is doing the work. Output is 15 fps, every second frame of the 30 fps source.

Needs the clip's .bvh beside the .npz for the bone hierarchy.
"""
import glob
import math
import os
import sys

import numpy as np
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.animation import FuncAnimation, PillowWriter  # noqa: E402

STEP = 2                  # 30 fps source -> 15 fps gif
VIEW_OFFSET = math.radians(-40)  # how far off dead-front the camera sits

LEFT = "#e07b1a"
RIGHT = "#1a5fb4"
SPINE = "#243b53"

# Fingers, jaw and eyes are noise at this size.
DROP = ("Thumb", "Index", "Middle", "Ring", "Pinky", "Jaw", "Eye")


def bvh_joints(bvh_path):
    """Return (names, parents) for real joints, skipping End Site markers."""
    names, parents, stack = [], [], []
    for raw in open(bvh_path):
        line = raw.strip()
        if line.startswith("ROOT ") or line.startswith("JOINT "):
            names.append(line.split(None, 1)[1])
            parents.append(stack[-1] if stack else -1)
            stack.append(len(names) - 1)
        elif line.startswith("End Site"):
            stack.append(None)
        elif line == "}":
            if stack:
                stack.pop()
        elif line.startswith("MOTION"):
            break
    return names, parents


def limb_colour(name):
    if name.startswith("Left"):
        return LEFT
    if name.startswith("Right"):
        return RIGHT
    return SPINE


def camera_axis(joints, left_arm, right_arm):
    """Screen-right axis in world XZ, placing the camera three-quarters-on.

    Measured from the pose rather than assumed from `global_root_heading`, whose
    sign and zero point are easy to get wrong by ninety degrees. The projected
    distance between the shoulders is widest when the camera faces the chest or the
    back and near zero in profile, so sweeping the angle and taking the maximum
    finds the front/back axis. Signing it by which shoulder lands on screen-right
    picks the chest over the back: when someone faces you, their left is your right.

    Averaged over the whole clip, so the camera is fixed and travel reads as travel.
    """
    best_phi, best_sep = 0.0, -math.inf
    for step in range(72):                       # 5-degree sweep
        phi = step * math.pi / 36
        ax_x, ax_z = math.sin(phi), -math.cos(phi)
        left = joints[:, left_arm, 0] * ax_x + joints[:, left_arm, 2] * ax_z
        right = joints[:, right_arm, 0] * ax_x + joints[:, right_arm, 2] * ax_z
        sep = float(np.mean(left - right))       # positive => facing the camera
        if sep > best_sep:
            best_phi, best_sep = phi, sep

    phi = best_phi + VIEW_OFFSET
    return math.sin(phi), -math.cos(phi)


def render(npz_path, out_path):
    npz_path = str(npz_path)
    npz = np.load(npz_path)
    joints = npz["posed_joints"]

    names, parents = bvh_joints(npz_path[:-4] + ".bvh")
    # The BVH carries a Root that posed_joints does not, so indices are shifted.
    offset = len(names) - joints.shape[1]

    keep = [i for i in range(offset, len(names))
            if not any(tag in names[i] for tag in DROP)]
    keep_set = set(keep)
    bones = [(names[i], parents[i] - offset, i - offset)
             for i in keep if parents[i] in keep_set]
    kept_idx = [i - offset for i in keep]

    ax_x, ax_z = camera_axis(joints,
                             names.index("LeftArm") - offset,
                             names.index("RightArm") - offset)
    pts = np.stack([joints[..., 0] * ax_x + joints[..., 2] * ax_z,
                    joints[..., 1]], axis=-1)

    vis = pts[:, kept_idx]
    pad = 0.18
    xlo, xhi = vis[..., 0].min() - pad, vis[..., 0].max() + pad
    ylo, yhi = min(vis[..., 1].min(), 0.0) - 0.1, vis[..., 1].max() + pad
    span = max(xhi - xlo, yhi - ylo)
    cx, cy = (xlo + xhi) / 2, (ylo + yhi) / 2

    fig, ax = plt.subplots(figsize=(4.0, 4.0), dpi=80, facecolor="white")
    ax.set_xlim(cx - span / 2, cx + span / 2)
    ax.set_ylim(cy - span / 2, cy + span / 2)
    ax.set_aspect("equal")
    ax.set_xticks([])
    ax.set_yticks([])
    for side in ax.spines.values():
        side.set_color("#dddddd")
    ax.axhline(0.0, color="#cccccc", linewidth=1.2, zorder=0)

    name = os.path.basename(os.path.dirname(npz_path))
    travel = float(np.linalg.norm(joints[-1, 0, [0, 2]] - joints[0, 0, [0, 2]]))
    ax.set_title(f"{name}   {joints.shape[0] / 30:.1f}s   travel {travel:.2f} m",
                 fontsize=9.5, color="#444444")

    segments = [ax.plot([], [], color=limb_colour(n), lw=3.0,
                        solid_capstyle="round", zorder=3)[0]
                for n, _, _ in bones]
    head_i = names.index("Head") - offset
    head = ax.plot([], [], marker="o", markersize=11, color=SPINE, zorder=4)[0]
    shadow = ax.plot([], [], color="#00000022", lw=5, solid_capstyle="round", zorder=1)[0]

    frames = range(0, joints.shape[0], STEP)

    def update(f):
        p = pts[f]
        for line, (_, a, b) in zip(segments, bones):
            line.set_data([p[a, 0], p[b, 0]], [p[a, 1], p[b, 1]])
        head.set_data([p[head_i, 0]], [p[head_i, 1]])
        foot = vis[f][:, 0]
        shadow.set_data([foot.min(), foot.max()], [0.0, 0.0])
        return segments + [head, shadow]

    anim = FuncAnimation(fig, update, frames=frames, interval=1000 / 15, blit=True)
    os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".", exist_ok=True)
    anim.save(out_path, writer=PillowWriter(fps=15))
    plt.close(fig)
    return out_path


HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from check_posture import load_picks  # noqa: E402  clip name -> sample number (the take that is in Unity)


def load_manifest(path):
    """Clip names we actually generated.

    The output directory may also hold old smoke-test folders (jog, fbxtest) that have
    no .bvh and are not clips, so rendering everything on disk crashes on them.
    """
    if not path or not os.path.exists(path):
        return None
    names = set()
    for line in open(path):
        if line.startswith("#") or not line.strip():
            continue
        names.add(line.split("\t")[0].strip())
    return names or None


def main(argv):
    if 3 <= len(argv) <= 5 and argv[0] == "--all":
        root, outdir = argv[1], argv[2]
        picks = load_picks(argv[3] if len(argv) > 3 else None)
        manifest = load_manifest(argv[4] if len(argv) > 4 else None)
        made, skipped = 0, []
        for d in sorted(glob.glob(os.path.join(root, "*/"))):
            name = os.path.basename(d.rstrip("/"))
            if manifest is not None and name not in manifest:
                continue
            f = os.path.join(d, f"{name}_{picks.get(name, '00')}.npz")
            if not os.path.exists(f) or not os.path.exists(f[:-4] + ".bvh"):
                skipped.append(name)
                continue
            render(f, os.path.join(outdir, f"{name}.gif"))
            made += 1
            print(f"  {name}.gif")
        if skipped:
            print(f"skipped (no .npz/.bvh): {', '.join(skipped)}")
        print(f"{made} gifs in {outdir}")
        return

    if len(argv) != 2:
        print(__doc__)
        sys.exit(2)
    print(render(argv[0], argv[1]))


if __name__ == "__main__":
    main(sys.argv[1:])
