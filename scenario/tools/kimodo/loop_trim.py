#!/usr/bin/env python3
"""Cut a Kimodo take to its best loop window and measure it (root speed, foot slide).

    python3 loop_trim.py SRC/KidRunLoop/KidRunLoop_03.npz OUTDIR [--travel] [--no-blend]
    python3 loop_trim.py --selftest

Kimodo clips are not loops. This finds frames s..e (>= 2 s and >= 60% of the take, or >= 0.6 s
with --travel) where the pose at e matches the pose at s (hip-relative, heading-aligned joints,
plus joint velocity), then writes OUTDIR/<Clip>.npz (frames s..e, unblended, for measuring and
GIFs) and OUTDIR/<Clip>.bvh, whose last min(15, len/3) frames are blended so frame e equals
frame s (Unity's loopTime treats the last key as the first; --no-blend skips it). The BVH is
converted to OUTDIR/<Clip>.fbx with the local Blender and remote/bvh2fbx.py (frame 0 = rest
pose, as the importer expects).

--travel: the clip travels (runs). Net hip XZ motion is wanted, so it is not part of the loop
cost, and the reported speed is what a path mover must match. The window may be one gait cycle,
which is how game run cycles loop. Without it, net hip XZ drift counts against the window (the
importer bakes XZ into the pose, so drift pops at the loop).

Prints one line: window, mismatch (mean/max joint cm, the mean as frames of the clip's own
motion, yaw deg, hip XZ cm), hip speed m/s with its cv, travel heading, and planted-foot slide
m/s (world space, before any root lock).
"""
import os
import subprocess
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from check_posture import _fwd  # noqa: E402

BLENDER = os.environ.get("BLENDER", "/Applications/Blender.app/Contents/MacOS/Blender")
# Joints behind Kimodo's foot_contacts columns: Left/Right Foot, ToeBase, ToeEnd (posed_joints rows).
CONTACT_JOINTS = (69, 70, 71, 74, 75, 76)
FPS = 30.0


def aligned_pose(j):
    """Joints relative to the hips (XZ only), rotated so the pelvis faces +Z every frame."""
    f = _fwd(j)
    yaw = np.arctan2(f[:, 0], f[:, 1])
    c, s = np.cos(-yaw), np.sin(-yaw)
    rel = j - j[:, :1] * np.array([1, 0, 1])
    x, z = rel[..., 0], rel[..., 2]
    out = np.stack([c[:, None] * x + s[:, None] * z, rel[..., 1], -s[:, None] * x + c[:, None] * z], -1)
    return out, np.unwrap(yaw)


def best_window(j, travel, min_frac=None):
    """(s, e, cost) minimising the s->e pose/velocity/yaw (and drift) mismatch.

    In-place clips keep >= 2 s and >= 60% of the take (an idle must not visibly repeat).
    A travelling clip repeats its gait cycle, so its floor is 0.6 s (one running cycle).
    """
    if min_frac is None:
        min_frac = 0.0 if travel else 0.6
    n = len(j)
    p, yaw = aligned_pose(j)
    v = np.gradient(p, axis=0) * FPS
    hip = j[:, 0, [0, 2]]
    min_len = max(int(min_frac * n), int((0.6 if travel else 2.0) * FPS))
    best = (0, n - 1, np.inf)
    for s in range(0, n - min_len):
        e = np.arange(s + min_len, n)
        cost = (np.linalg.norm(p[e] - p[s], axis=2).mean(1)
                + 0.05 * np.linalg.norm(v[e] - v[s], axis=2).mean(1)
                + 0.3 * np.abs(yaw[e] - yaw[s])
                + 0.02 * (n - (e - s)) / n)            # prefer the longer window on a tie
        if not travel:
            cost = cost + np.linalg.norm(hip[e] - hip[s], axis=1)
        k = int(np.argmin(cost))
        if cost[k] < best[2]:
            best = (s, int(e[k]), float(cost[k]))
    return best


def measure(j, s, e, contacts=None):
    """Loop and travel numbers for frames s..e. `contacts` is Kimodo's foot_contacts (n, 6);
    slide is the median XZ speed of a foot joint while Kimodo marks it planted."""
    p, yaw = aligned_pose(j)
    d = np.linalg.norm(p[e] - p[s], axis=1)
    hip = j[:, 0, [0, 2]]
    w = hip[s:e + 1]
    secs = (e - s) / FPS
    disp = w[-1] - w[0]
    step = np.linalg.norm(np.diff(w, axis=0), axis=1) * FPS
    sm = np.convolve(step, np.ones(15) / 15, mode="valid")
    speed = float(np.linalg.norm(disp) / secs)
    feet = j[s:e + 1][:, CONTACT_JOINTS]
    fv = np.linalg.norm(np.diff(feet[..., [0, 2]], axis=0), axis=2) * FPS
    if contacts is not None:
        planted = contacts[s + 1:e + 1].astype(bool)
    else:
        planted = feet[1:, :, 1] < feet[..., 1].min() + 0.04
    per_frame = np.linalg.norm(np.diff(p[s:e + 1], axis=0), axis=2).mean()
    return {
        "s": s, "e": e, "len": secs, "poseCm": d.mean() * 100, "poseMaxCm": d.max() * 100,
        # Seam mismatch in frames of the clip's own motion: below 1 it is smaller than one
        # 30 fps step, which Unity's loopPose blend hides.
        "seamFrames": float(d.mean() / per_frame) if per_frame > 1e-6 else float("inf"),
        "yawDeg": float(np.degrees(yaw[e] - yaw[s])), "hipCm": float(np.linalg.norm(disp) * 100),
        "speed": speed, "cv": float(sm.std() / sm.mean()) if sm.mean() > 1e-3 else 0.0,
        "heading": float(np.degrees(np.arctan2(disp[0], disp[1]))),
        "bodyYaw": float(np.degrees(yaw[s:e + 1].mean())),
        "slide": float(np.median(fv[planted])) if planted.any() else float("nan"),
    }


def trim_bvh(src, dst, s, e, blend, travel):
    """Write frames s..e. Unity treats a looping clip's last key as the same instant as its first,
    so frame e must equal frame s: the remaining seam (rotation per joint, hip height, and hip XZ
    unless travelling) is spread over the last `blend` frames with a smoothstep ramp. A travelling
    clip is also yawed so it travels straight along +Z (see align_travel). Returns that yaw."""
    lines = open(src).read().splitlines()
    m = lines.index("MOTION")
    frames = lines[m + 3:]
    assert len(frames) >= e + 1, f"{src}: {len(frames)} frames, need {e + 1}"
    f = np.array([[float(x) for x in r.split()] for r in frames[s:e + 1]])
    yaw = 0.0
    if travel:
        f, yaw = align_travel(lines[:m], f)
    rows = blend_seam(lines[:m], f, blend, travel) if blend > 0 else [" ".join(f"{v:.6f}" for v in r) for r in f]
    out = lines[:m + 1] + [f"Frames: {e - s + 1}", lines[m + 2]] + rows
    open(dst, "w").write("\n".join(out) + "\n")
    return yaw


def channel_layout(header):
    """(first column, channel names) per joint, in file order."""
    layout, col = [], 0
    for line in header:
        parts = line.split()
        if parts and parts[0] == "CHANNELS":
            layout.append((col, parts[2:]))
            col += int(parts[1])
    return layout, col


def align_travel(header, f):
    """Start a travelling clip at the origin, heading straight along +Z.

    1. Re-zero the hips XZ at the window's first frame. The window is cut from the middle of a
       take, so the hips start metres from the origin; the importer keeps the original XZ for
       locomotion clips (keepOriginalPositionXZ), and that offset would draw the body ahead of
       its GameObject.
    2. Yaw the (unanimated) Root so the hips travel along +Z. Kimodo runs drift a few degrees
       off their start heading; a path mover pushes the character along its facing, so any angle
       between facing and travel shows as sideways foot slide (5 deg = 9% of the speed). The yaw
       turns about the origin, so the zeroed start stays at the origin."""
    layout, _ = channel_layout(header)
    (r0, rnames), (h0, hnames) = layout[0], layout[1]
    rx, rz = r0 + rnames.index("Xposition"), r0 + rnames.index("Zposition")
    hx, hz = h0 + hnames.index("Xposition"), h0 + hnames.index("Zposition")
    rot = [r0 + i for i, n in enumerate(rnames) if n.endswith("rotation")]
    assert np.allclose(f[:, rot], 0.0), "Root is animated; align_travel expects a static Root"
    assert np.allclose(f[:, [rx, rz]], 0.0), "Root translates; align_travel expects a static Root"
    out = f.copy()
    out[:, hx] -= f[0, hx]
    out[:, hz] -= f[0, hz]
    heading = float(np.degrees(np.arctan2(out[-1, hx], out[-1, hz])))
    out[:, r0 + rnames.index("Yrotation")] = -heading  # Ry(phi) turns heading h into h + phi
    return out, -heading


def blend_seam(header, f, k, travel):
    from scipy.spatial.transform import Rotation as Rot

    layout, col = channel_layout(header)
    assert col == f.shape[1], (col, f.shape)
    k = min(k, len(f) - 1)
    t = np.arange(1, k + 1) / k
    w = t * t * (3 - 2 * t)  # 0 -> 1 over the last k frames, frame e gets the full correction
    out = f.copy()
    for c0, names in layout:
        pos = [c0 + i for i, n in enumerate(names) if n.endswith("position")]
        rot = [c0 + i for i, n in enumerate(names) if n.endswith("rotation")]
        for c, n in zip(pos, (n for n in names if n.endswith("position"))):
            if travel and n[0] in "XZ":
                continue
            out[-k:, c] += w * (f[0, c] - f[-1, c])
        if rot:
            order = "".join(names[c - c0][0] for c in rot)  # e.g. "ZYX", intrinsic as BVH lists it
            r = Rot.from_euler(order, f[:, rot], degrees=True)
            delta = r[0] * r[-1].inv()  # parent-space correction that turns frame e into frame s
            fixed = Rot.from_rotvec(w[:, None] * delta.as_rotvec()[None]) * r[-k:]
            ang = fixed.as_euler(order, degrees=True)
            prev = f[-k - 1, rot]
            for i in range(k):  # keep channels continuous: (a, b, c) and (a+180, 180-b, c+180) are one rotation
                a = ang[i]
                best = None
                for cand in (a, np.array([a[0] + 180.0, 180.0 - a[1], a[2] + 180.0])):
                    cand = cand + 360.0 * np.round((prev - cand) / 360.0)
                    if best is None or np.abs(cand - prev).sum() < np.abs(best - prev).sum():
                        best = cand
                ang[i] = prev = best
            out[-k:, rot] = ang
    return [" ".join(f"{v:.6f}" for v in row) for row in out]


def main(npz, outdir, travel, blend):
    clip = os.path.basename(os.path.dirname(os.path.abspath(npz)))
    data = np.load(npz)
    j = data["posed_joints"]
    s, e, _ = best_window(j, travel)
    m = measure(j, s, e, data["foot_contacts"] if "foot_contacts" in data.files else None)
    os.makedirs(outdir, exist_ok=True)
    stem = os.path.join(outdir, clip)
    np.savez(stem + ".npz", **{k: data[k][s:e + 1] for k in data.files})
    if blend is None:
        blend = min(15, (e - s) // 3)
    yaw = trim_bvh(npz[:-4] + ".bvh", stem + ".bvh", s, e, blend, travel)
    r = subprocess.run([BLENDER, "-b", "--factory-startup", "--python",
                        os.path.join(HERE, "remote", "bvh2fbx.py"), "--", stem + ".bvh", stem + ".fbx"],
                       capture_output=True, text=True)
    if r.returncode != 0 or not os.path.exists(stem + ".fbx"):
        sys.exit(f"bvh2fbx failed for {clip}:\n{r.stdout[-800:]}\n{r.stderr[-800:]}")
    print(f"{clip} <- {os.path.basename(npz)[:-4]} frames {s}-{e} ({m['len']:.2f} s) "
          f"loop pose {m['poseCm']:.1f}/{m['poseMaxCm']:.1f} cm = {m['seamFrames']:.2f} frames "
          f"yaw {m['yawDeg']:+.1f} hip {m['hipCm']:.0f} cm | "
          f"speed {m['speed']:.2f} m/s cv {m['cv']:.2f} heading {m['heading']:+.0f} body {m['bodyYaw']:+.0f} "
          f"slide {m['slide']:.2f} m/s | seam blend {blend} frames, travel yaw {yaw:+.1f} deg")


def selftest():
    """A pose with a 37-frame period must loop on a whole number of periods."""
    t = np.arange(150)[:, None, None]
    rng = np.random.default_rng(0)
    base = rng.normal(size=(1, 77, 3)) * 0.3
    j = base + 0.1 * np.sin(2 * np.pi * t / 37 + rng.uniform(0, 6, size=(1, 77, 3)))
    j[:, 67] = [-0.1, 1, 0]  # legs fixed so the pelvis faces +Z
    j[:, 72] = [0.1, 1, 0]
    s, e, cost = best_window(j, travel=False)
    assert (e - s) % 37 == 0 and cost < 0.05, (s, e, cost)
    j[:, :, 2] += np.arange(150)[:, None] * 0.1  # running forward at 3 m/s
    s, e, _ = best_window(j, travel=True)
    m = measure(j, s, e)
    assert (e - s) % 37 == 0 and abs(m["speed"] - 3.0) < 1e-6 and abs(m["heading"]) < 1e-6, m
    # Seam blend: frame e becomes frame s, frames before the ramp stay as they were,
    # and travelling clips keep their XZ displacement.
    from scipy.spatial.transform import Rotation as Rot
    header = ["ROOT Hips", "CHANNELS 6 Xposition Yposition Zposition Zrotation Yrotation Xrotation",
              "JOINT Arm", "CHANNELS 3 Zrotation Yrotation Xrotation"]
    f = np.zeros((40, 9))
    f[:, 0] = np.arange(40) * 0.1
    f[:, 1] = 1.0 + 0.01 * np.arange(40)
    f[:, 3:] = np.linspace(0, 1, 40)[:, None] * np.array([20, -170, 175, 30, 10, -40])
    for trav in (False, True):
        out = np.array([[float(x) for x in r.split()] for r in blend_seam(header, f, 10, trav)])
        assert np.allclose(out[:30], f[:30]), "rows before the ramp changed"
        assert abs(out[-1, 1] - f[0, 1]) < 1e-6 and (abs(out[-1, 0] - (f[-1, 0] if trav else f[0, 0])) < 1e-6)
        for cols in ((3, 4, 5), (6, 7, 8)):
            gap = (Rot.from_euler("ZYX", out[-1, cols], degrees=True)
                   * Rot.from_euler("ZYX", f[0, cols], degrees=True).inv()).magnitude()
            assert gap < 1e-6, gap
        assert np.abs(np.diff(out[25:, 3:], axis=0)).max() < 60, "Euler channels jumped"
    # Travel alignment: a window cut mid-take starts at the origin, and after the Root yaw the
    # hips travel straight along +Z with the same speed (Root first, as Kimodo's BVH has it).
    header = ["ROOT Root", "CHANNELS 6 Xposition Yposition Zposition Zrotation Yrotation Xrotation",
              "JOINT Hips", "CHANNELS 6 Xposition Yposition Zposition Zrotation Yrotation Xrotation"]
    f = np.zeros((23, 12))
    h = np.radians(-5.0)
    f[:, 6] = -50.0 + np.arange(23) * 10.0 * np.sin(h)
    f[:, 7] = 98.0
    f[:, 8] = 416.0 + np.arange(23) * 10.0 * np.cos(h)
    out, yaw = align_travel(header, f)
    assert np.allclose(out[0, [6, 8]], 0.0), ("start XZ not at the origin", out[0, [6, 8]])
    assert np.allclose(out[:, 7], f[:, 7]), "hip height changed"
    assert abs(yaw - 5.0) < 1e-9 and np.allclose(out[:, 4], yaw), yaw
    world = Rot.from_euler("y", yaw, degrees=True).apply(out[:, 6:9])  # Root's Ry applied to the hips
    assert np.allclose(world[0], [0, 98, 0]) and np.allclose(world[:, 0], 0, atol=1e-9), world[[0, -1]]
    assert abs(world[-1, 2] - 220.0) < 1e-9, world[-1]
    print("selftest ok")


if __name__ == "__main__":
    a = sys.argv[1:]
    if a == ["--selftest"]:
        selftest()
    elif 2 <= len(a) <= 4 and all(x in ("--travel", "--no-blend") for x in a[2:]):
        main(a[0], a[1], "--travel" in a, 0 if "--no-blend" in a else None)
    else:
        print(__doc__)
        sys.exit(2)
