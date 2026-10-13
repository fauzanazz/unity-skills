#!/usr/bin/env python3
"""Report where a pointing take actually points: which arm, which direction, how long.

    python3 check_pointing.py ~/kimodo-out/v2/src/StandPointLeft

Kimodo does not reliably honour "right", "left" or "straight ahead" in a prompt,
so a clip named StandPointRight may point left. This measures it instead of
trusting the name.

Method: for each arm, take the hand relative to its own shoulder (upper-arm
joint) in the CHARACTER's frame: sideways = the shoulder line (right minus left,
flattened), forward = up x sideways. At the frame of greatest horizontal reach it
reports azimuth (0 = straight ahead, + = the character's own right, - = own
left), elevation (+ = up), and how long the arm holds within 80% of that reach.

posed_joints rows are the BVH joint index minus one (the BVH has an extra Root).
"""
import glob
import math
import os
import sys

import numpy as np

ARMS = {"R": (40, 42), "L": (12, 14)}  # (upper arm, hand) rows

# A point has to clearly leave the body to read as a point on screen.
MIN_REACH_M = 0.30


def arm_report(path):
    j = np.load(path)["posed_joints"]
    side = j[:, ARMS["R"][0]] - j[:, ARMS["L"][0]]
    side[:, 1] = 0.0
    side /= np.linalg.norm(side, axis=1, keepdims=True) + 1e-8
    fwd = np.stack([side[:, 2], np.zeros(len(side)), -side[:, 0]], axis=1)
    out = {}
    for arm, (shoulder, hand) in ARMS.items():
        v = j[:, hand] - j[:, shoulder]
        reach = np.linalg.norm(v[:, [0, 2]], axis=1)
        k = int(reach.argmax())
        az = math.degrees(math.atan2(v[k] @ side[k], v[k] @ fwd[k]))
        el = math.degrees(math.atan2(v[k, 1], reach[k]))
        hold = float((reach > 0.8 * reach[k]).sum() / 30.0)
        out[arm] = (float(reach[k]), az, el, hold)
    return out


def verdict(reach, az, el):
    if reach < MIN_REACH_M:
        return "no clear point (arm stays close to body)"
    where = "down" if el < -35 else ("up" if el > 35 else "level")
    if abs(az) <= 30:
        return f"points AHEAD, {where}"
    return f"points to CHARACTER'S {'RIGHT' if az > 0 else 'LEFT'} ({az:+.0f} deg), {where}"


def main(folder):
    files = sorted(glob.glob(os.path.join(folder, "*_[0-9][0-9].npz")))
    if not files:
        print(f"no .npz under {folder}")
        return
    print(f"{'take':>6s} {'arm':>3s} {'reach':>5s} {'az':>5s} {'el':>4s} {'hold':>5s}  verdict")
    for f in files:
        r = arm_report(f)
        arm = max(r, key=lambda a: r[a][0])
        reach, az, el, hold = r[arm]
        take = os.path.basename(f).rsplit("_", 1)[-1].replace(".npz", "")
        print(f"{take:>6s} {arm:>3s} {reach:5.2f} {az:+5.0f} {el:+4.0f} {hold:5.1f}  {verdict(reach, az, el)}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "output")
