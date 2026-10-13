#!/usr/bin/env python3
"""Report hip height per clip, to tell a seated motion from a standing one.

    python3 check_posture.py output                 # checks sample _00 of each clip
    python3 check_posture.py output picks.tsv       # checks the sample actually in Unity

The Kimodo rig stands with the hips at roughly 1.0 m. Sitting drops them to about
0.5-0.6 m. A clip whose prompt said "sits" but whose hips never drop below ~0.75 m is a
standing take, and the prompt did not land.

Naming a clip Sit* does nothing on its own. The prompt has to say it: "A person sitting
on a chair laughs..." works, "A person laughs..." gives you a standing laugh.

`picks.tsv` is written by fetch.sh --pick and maps clip name to the sample number that
was copied into the Unity project. Pass it, or this script measures a take that is not
the one in the game.

    python3 check_posture.py output --takes         # every take, with pick metrics

--takes adds, per take: hands above the head (m, >0 = overhead), share of T-pose
frames (both hands at shoulder height and >1.2 m apart), pelvis turn start->end
(deg, + = the character's own left), peak shoulder-vs-pelvis twist (deg), and hip
speed with its variation (steady walk loops have a low cv), mean head/hand speed
relative to the hips (act, m/s: how visible the motion is), the closest the two
hands get (hGap, m: hands that touch retarget badly onto other bodies), peak head
yaw vs the pelvis (lookL/lookR, deg), head pitch range (nod, deg) and mean head
pitch vs the BVH rest (gaze, deg, + = looking down; idles want roughly -5..+10).
"""
import glob
import os
import sys

import numpy as np

SEATED_CEILING = 0.75
# posed_joints rows (BVH index - 1).
HEAD, L_SH, L_ARM, L_HAND, R_SH, R_ARM, R_HAND, L_LEG, R_LEG = 6, 11, 12, 14, 39, 40, 42, 67, 72
HEAD_END, L_EYE, R_EYE = 7, 9, 10
# Head->HeadEnd leans back 6.5 deg in the BVH OFFSET rest pose; add it back so gaze 0 = rest.
HEAD_REST_PITCH = -6.5


def _yaw(j, left, right):
    """Facing yaw per frame in degrees, + = turned to the character's own left."""
    r = j[:, right] - j[:, left]
    return np.degrees(np.unwrap(np.arctan2(r[:, 2], -r[:, 0])))


def _fwd(j):
    """Pelvis forward per frame as a unit XZ vector."""
    r = j[:, R_LEG, [0, 2]] - j[:, L_LEG, [0, 2]]
    f = np.stack([r[:, 1], -r[:, 0]], axis=1)
    return f / (np.linalg.norm(f, axis=1, keepdims=True) + 1e-8)


def take_metrics(path):
    j = np.load(path)["posed_joints"]
    hips = j[:, 0, 1]
    travel = float(np.linalg.norm(j[-1, 0, [0, 2]] - j[0, 0, [0, 2]]))
    hands_y = np.maximum(j[:, L_HAND, 1], j[:, R_HAND, 1])
    overhead = float((hands_y - j[:, HEAD, 1]).max())
    shoulder_y = np.minimum(j[:, L_SH, 1], j[:, R_SH, 1]) - 0.15
    span = np.linalg.norm(j[:, L_HAND] - j[:, R_HAND], axis=1)
    tpose = float(np.mean((np.minimum(j[:, L_HAND, 1], j[:, R_HAND, 1]) > shoulder_y) & (span > 1.2)))
    pelvis = _yaw(j, L_LEG, R_LEG)
    twist = float(np.abs((_yaw(j, L_ARM, R_ARM) - pelvis + 180.0) % 360.0 - 180.0).max())
    step = np.linalg.norm(np.diff(j[:, 0, [0, 2]], axis=0), axis=1) * 30.0
    speed = np.convolve(step, np.ones(15) / 15, mode="valid")[8:]
    mean = float(speed.mean()) if speed.size else 0.0
    cv = float(speed.std() / mean) if mean > 1e-3 else 0.0
    rel = j[:, [HEAD, L_HAND, R_HAND]] - j[:, :1]
    act = float(np.linalg.norm(np.diff(rel, axis=0), axis=2).mean() * 30.0)
    look = (_yaw(j, L_EYE, R_EYE) - pelvis + 180.0) % 360.0 - 180.0
    up = j[:, HEAD_END] - j[:, HEAD]
    pitch = np.degrees(np.arctan2(np.einsum("ij,ij->i", up[:, [0, 2]], _fwd(j)), up[:, 1]))
    return (float(hips.min()), float(hips.mean()), travel, overhead, tpose,
            float(pelvis[-1] - pelvis[0]), twist, mean, cv, act, float(span.min()),
            float(look.max()), float(look.min()), float(np.ptp(pitch)),
            float(pitch.mean() - HEAD_REST_PITCH))


def report_takes(root):
    print(f"{'take':30s} {'hipMin':>6s} {'hipMean':>7s} {'travel':>6s} {'ovrHd':>6s} "
          f"{'tpose':>5s} {'turn':>6s} {'twist':>5s} {'speed':>5s} {'cv':>5s} {'act':>5s} {'hGap':>5s} "
          f"{'lookL':>5s} {'lookR':>5s} {'nod':>4s} {'gaze':>4s}")
    for f in sorted(glob.glob(os.path.join(root, "*", "*_[0-9][0-9].npz"))):
        m = take_metrics(f)
        print(f"{os.path.basename(f)[:-4]:30s} {m[0]:6.2f} {m[1]:7.2f} {m[2]:6.2f} {m[3]:6.2f} "
              f"{m[4]:5.2f} {m[5]:6.0f} {m[6]:5.0f} {m[7]:5.2f} {m[8]:5.2f} {m[9]:5.2f} {m[10]:5.2f} "
              f"{m[11]:5.0f} {m[12]:5.0f} {m[13]:4.0f} {m[14]:+4.0f}")


def load_picks(path):
    picks = {}
    if not path or not os.path.exists(path):
        return picks
    with open(path) as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split("\t")
            if len(parts) >= 2:
                picks[parts[0]] = parts[1]
    return picks


def main(root, picks_path=None):
    picks = load_picks(picks_path)
    rows = []
    for d in sorted(glob.glob(os.path.join(root, "*/"))):
        name = os.path.basename(d.rstrip("/"))
        sample = picks.get(name, "00")
        f = os.path.join(d, f"{name}_{sample}.npz")
        if not os.path.exists(f):
            continue
        joints = np.load(f)["posed_joints"]
        hips = joints[:, 0, 1]
        travel = float(np.linalg.norm(joints[-1, 0, [0, 2]] - joints[0, 0, [0, 2]]))
        rows.append((name, sample, float(hips.min()), float(hips.mean()), travel))

    rows.sort(key=lambda r: r[3])
    print(f"{'clip':24s} {'take':>4s} {'hipMin':>7s} {'hipMean':>8s} {'travel':>7s}  posture")
    for name, sample, lo, mean, travel in rows:
        if mean < SEATED_CEILING:
            posture = "SEATED"
        elif lo < SEATED_CEILING:
            posture = "sits down / stands up"
        else:
            posture = "standing"
        print(f"{name:24s} {sample:>4s} {lo:7.2f} {mean:8.2f} {travel:7.2f}  {posture}")

    wrong = [n for n, _, lo, _, _ in rows if n.startswith("Sit") and lo >= SEATED_CEILING]
    drifting = [
        (n, t) for n, _, _, _, t in rows
        if t > 0.6 and not n.startswith(("StandWalk", "StandCarry", "StandQueue"))
        and n not in ("SitDownOnChair", "StandUpFromChair")
    ]

    print()
    print(f"Sit* clips that never sit: {len(wrong)}" + ("".join(f"\n  {n}" for n in wrong)))
    print(f"gestures drifting over 0.6 m: {len(drifting)}"
          + "".join(f"\n  {n} ({t:.2f} m)" for n, t in drifting))


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[2] == "--takes":
        report_takes(sys.argv[1])
    else:
        main(
            sys.argv[1] if len(sys.argv) > 1 else "output",
            sys.argv[2] if len(sys.argv) > 2 else None,
        )
