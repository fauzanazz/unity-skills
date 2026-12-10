#!/usr/bin/env python3
"""Scan a proof motion log for animation defects that fall between review frames.

    python3 tools/unity-harness/proof/motion_check.py <unity project>/Proof/<slug>/motion.csv [--from T] [--to T] [flags]
    python3 tools/unity-harness/proof/motion_check.py --selftest

motion.csv is written by the proof recorder next to the PNG frames (row frame N = PNG N):
frame,t,actor,part,px..pz,qx..qw[,bcx..bcz,bex..bez]; props have actor "prop" and oriented
bounds (centre/half-extents in the prop's own orientation, metres). motion_meshes.json beside
it holds each prop's triangles in that frame. Times come from the log, so any fps works.

Prints `t(s) | actor/prop | bone | kind | value`, one row per event:
  snap       a bone's world angular speed spikes far above its own neighbourhood in time
  pop        positional spike: bones in their Root frame, Root in world (teleport)
  twist      angular spike that barely moves the bone direction: a roll/IK flip
  foot_slide the stance foot (planted: at its local lowest height, slower of the two) moves horizontally
  prop_jump  prop position/rotation spike while visible (not a smooth flight)
  overlap    two resting props interpenetrate: same-sized props by box SAT depth, a small prop
             against a container-sized one (>= 3x volume, e.g. a bag) by its real mesh surface
  poke       a resting prop sitting inside a container's mesh reaches out through its surface
  hips_jump  a seated actor's hips (height above Root) rise too fast and sit back down: a stand-up pop
Exit code 1 when anything is found. Standard library only.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import statistics
import sys
from collections import defaultdict

# ponytail: thresholds tuned on one VR scene @24 fps (human-sized characters, box-like books, one bag).
# Samples are 26 box points of the small prop against the container mesh, so a poke between
# sample points is missed; slide uses the foot bone (ankle), not toes. Per-vertex tests / toe
# bones are the upgrade if those bite.
DEFAULTS = dict(
    k=4.0,                 # spike = speed > k x median speed of the surrounding window
    window=0.5,            # +- seconds of neighbourhood for the median
    snap_floor=650.0,      # deg/s; bone angular spikes below this are ignored
    pop_floor=3.0,         # m/s; positional spikes below this are ignored (bones in Root frame, Root in world)
    prop_floor=1.0,        # m/s; prop positional spikes below this are ignored
    prop_window=0.1,       # +- s; a prop jump must beat its immediate neighbours (a tween ramps, a jump does not)
    prop_rot_floor=360.0,  # deg/s; prop angular spikes below this are ignored
    plant_height=0.03,     # m above the foot's local minimum height that still counts as planted
    plant_window=1.0,      # +- seconds over which that minimum is taken
    slide_speed=0.3,       # m/s horizontal speed of a planted foot that counts as sliding
    slide_min=0.10,        # m slid by one foot in one burst before it is reported
    rest_speed=0.02,       # m/s; props slower than this (and rest_rot) are at rest
    rest_rot=5.0,          # deg/s
    overlap_depth=0.004,   # m of SAT penetration between resting props before it is reported
    poke_depth=0.005,      # m a contained prop may stick out of its container's sides/bottom
    merge_gap=0.25,        # s; detections of one kind on one target closer than this merge
    hips_rise=0.10,        # m the hips rise above Root ...
    hips_rise_window=0.3,  # s ... within this long (a real stand-up from a chair is slower)
    hips_back=2.0,         # s; and come back down within this (stood up and sat back = a pop, not a stand)
)


# ---------- math ----------
def qmul_vec(q, v):
    x, y, z, w = q
    vx, vy, vz = v
    # v' = v + 2w(q x v) + 2 q x (q x v)
    cx, cy, cz = y * vz - z * vy, z * vx - x * vz, x * vy - y * vx
    cx2, cy2, cz2 = y * cz - z * cy, z * cx - x * cz, x * cy - y * cx
    return (vx + 2 * (w * cx + cx2), vy + 2 * (w * cy + cy2), vz + 2 * (w * cz + cz2))


def qangle(a, b):
    # atan2 of the relative rotation, not acos(dot): acos turns 5-decimal log rounding into ~0.5 deg of noise
    av, bv = a[:3], b[:3]
    w = a[3] * b[3] + dot(av, bv)
    c = cross(av, bv)
    v = tuple(a[3] * bv[i] - b[3] * av[i] - c[i] for i in range(3))
    return math.degrees(2 * math.atan2(norm(v), abs(w)))


def vangle(a, b):
    return math.degrees(math.atan2(norm(cross(a, b)), dot(a, b)))


# bone -> the bone it points at, for telling a swing from a roll
CHILD = {"Hips": "Spine", "Spine": "Chest", "Chest": "Neck", "Neck": "Head",
         **{f"{s}{a}": f"{s}{b}" for s in ("Left", "Right") for a, b in
            (("UpperArm", "LowerArm"), ("LowerArm", "Hand"), ("UpperLeg", "LowerLeg"), ("LowerLeg", "Foot"))}}


def sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def norm(a):
    return math.sqrt(dot(a, a))


class Box:
    def __init__(self, pos, rot, c, e):
        self.pos, self.rot, self.c = pos, rot, c
        self.axes = [qmul_vec(rot, ax) for ax in ((1, 0, 0), (0, 1, 0), (0, 0, 1))]
        off = qmul_vec(rot, c)
        self.center = (pos[0] + off[0], pos[1] + off[1], pos[2] + off[2])
        self.e = e

    def samples(self):
        """Corners, edge midpoints and face centres."""
        for sx in (-1, 0, 1):
            for sy in (-1, 0, 1):
                for sz in (-1, 0, 1):
                    if sx or sy or sz:
                        s = (sx * self.e[0], sy * self.e[1], sz * self.e[2])
                        yield tuple(self.center[i] + sum(s[k] * self.axes[k][i] for k in range(3)) for i in range(3))

    def to_frame(self, p):
        """World point -> this prop's own frame (the frame its mesh and bounds are logged in)."""
        return qinv_vec(self.rot, sub(p, self.pos))

    def volume(self):
        return self.e[0] * self.e[1] * self.e[2]


def sat_depth(a: Box, b: Box) -> float:
    """Minimum penetration depth over the 15 SAT axes; <= 0 means separated."""
    axes = a.axes + b.axes + [cross(i, j) for i in a.axes for j in b.axes]
    d = sub(b.center, a.center)
    depth = math.inf
    for ax in axes:
        n = norm(ax)
        if n < 1e-6:
            continue
        ax = (ax[0] / n, ax[1] / n, ax[2] / n)
        ra = sum(e * abs(dot(u, ax)) for e, u in zip(a.e, a.axes))
        rb = sum(e * abs(dot(u, ax)) for e, u in zip(b.e, b.axes))
        depth = min(depth, ra + rb - abs(dot(d, ax)))
        if depth <= 0:
            return depth
    return depth


def qinv_vec(q, v):
    return qmul_vec((-q[0], -q[1], -q[2], q[3]), v)


class Mesh:
    """Triangles in a prop's own frame (see the recorder's motion_meshes.json)."""
    RAYS = [(0.5774, 0.5771, 0.5776), (-0.3015, 0.9045, 0.3015), (0.7071, -0.1414, -0.6929)]

    def __init__(self, verts, tris):
        self.tris = [(verts[a], sub(verts[b], verts[a]), sub(verts[c], verts[a])) for a, b, c in tris]
        self.lo = [min(v[i] for v in verts) for i in range(3)]
        self.hi = [max(v[i] for v in verts) for i in range(3)]

    @staticmethod
    def box(c, e):
        v = [(c[0] + sx * e[0], c[1] + sy * e[1], c[2] + sz * e[2]) for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)]
        quads = ((0, 1, 3, 2), (4, 5, 7, 6), (0, 1, 5, 4), (2, 3, 7, 6), (0, 2, 6, 4), (1, 3, 7, 5))
        return Mesh(v, [t for q in quads for t in ((q[0], q[1], q[2]), (q[0], q[2], q[3]))])

    def hits(self, o, d, tmax=math.inf):
        """Möller-Trumbore distances along unit d from o."""
        out = []
        for v0, e1, e2 in self.tris:
            p = cross(d, e2)
            det = dot(e1, p)
            if abs(det) < 1e-12:
                continue
            s = sub(o, v0)
            u = dot(s, p) / det
            if u < 0 or u > 1:
                continue
            q = cross(s, e1)
            v = dot(d, q) / det
            if v < 0 or u + v > 1:
                continue
            t = dot(e2, q) / det
            if 1e-9 < t < tmax:
                out.append(t)
        return out

    def inside(self, p):
        # ponytail: ray parity, majority of 3 rays; open or self-intersecting meshes can misvote
        if any(p[i] < self.lo[i] or p[i] > self.hi[i] for i in range(3)):
            return False
        return sum(len(self.hits(p, d)) % 2 for d in self.RAYS) >= 2

    def cross_depth(self, points, center):
        """(depth, centre inside): how far the points on the other side of the surface from the
        centre reach past it, measured along the line back to the centre."""
        cin = self.inside(center)
        worst = 0.0
        for p in points:
            if self.inside(p) == cin:
                continue
            d = sub(center, p)
            n = norm(d)
            ts = self.hits(p, (d[0] / n, d[1] / n, d[2] / n), n) if n > 1e-9 else []
            if ts:
                worst = max(worst, min(ts))
        return worst, cin


# ---------- log ----------
def load(path):
    tracks = defaultdict(list)  # (actor, part) -> [(t, pos, rot, bounds|None)]
    with open(path, newline="") as f:
        for r in csv.DictReader(f):
            pos = (float(r["px"]), float(r["py"]), float(r["pz"]))
            rot = (float(r["qx"]), float(r["qy"]), float(r["qz"]), float(r["qw"]))
            b = None
            if r.get("bex"):
                b = ((float(r["bcx"]), float(r["bcy"]), float(r["bcz"])),
                     (float(r["bex"]), float(r["bey"]), float(r["bez"])))
            tracks[(r["actor"], r["part"])].append((float(r["t"]), pos, rot, b))
    return tracks


def speeds(track, min_dt):
    """Per step i (frame i-1 -> i): (t_i, linear m/s, angular deg/s); None where dt is a catch-up repeat."""
    out = [None]
    for (t0, p0, q0, _), (t1, p1, q1, _) in zip(track, track[1:]):
        dt = t1 - t0
        out.append(None if dt < min_dt else (t1, norm(sub(p1, p0)) / dt, qangle(q0, q1) / dt))
    return out


def spikes(sp, idx, floor, k, window, guard=2):
    """Steps whose value idx (1 lin, 2 ang) exceeds floor and k x the median of its time window."""
    hits = []
    for i, s in enumerate(sp):
        if s is None or s[idx] < floor:
            continue
        nb = [x[idx] for j, x in enumerate(sp) if x is not None and abs(j - i) > guard and abs(x[0] - s[0]) <= window]
        base = statistics.median(nb) if nb else 0.0
        if s[idx] > k * base:
            hits.append((s[0], s[idx], i))
    return hits


def merge(events, gap):
    """events: (t, value, extra) sorted by t -> [(t_start, t_end, peak_value, extra_at_peak)]."""
    out = []
    for t, v, x in sorted(events):
        if out and t - out[-1][1] <= gap:
            s, _, pv, px = out[-1]
            out[-1] = (s, t, max(pv, v), px if pv >= v else x)
        else:
            out.append((t, t, v, x))
    return out


def analyze(tracks, a, t_from=-math.inf, t_to=math.inf, meshes=None):
    meshes = meshes or {}
    rows = []  # (t_start, t_end, target, bone, kind, value)
    dts = [y[0] - x[0] for tr in tracks.values() for x, y in zip(tr, tr[1:])]
    med_dt = statistics.median(dts) if dts else 1 / 24
    min_dt = 0.3 * med_dt
    in_win = lambda t: t_from <= t <= t_to
    sp = {key: speeds(tr, min_dt) for key, tr in tracks.items()}

    # Per actor, so a whole-body snap is one row naming its worst bone:
    #   snap  angular spike; twist when it barely moves the bone's direction (towards its child),
    #         i.e. a roll flip; pop  positional spike, bones in the Root frame (walking/turning cancel),
    #         Root itself in world space (teleport).
    per_actor = defaultdict(list)
    for (actor, part), s in sp.items():
        if actor == "prop":
            continue
        tr, child = tracks[(actor, part)], tracks.get((actor, CHILD.get(part)))
        for t, v, i in spikes(s, 2, a.snap_floor, a.k, a.window):
            kind = "snap"
            if child and len(child) == len(tr):
                swing = vangle(sub(child[i - 1][1], tr[i - 1][1]), sub(child[i][1], tr[i][1]))
                if swing < 0.25 * qangle(tr[i - 1][2], tr[i][2]):
                    kind = "twist"
            per_actor[(actor, kind)].append((t, v, part))
        root = tracks.get((actor, "Root"))
        if part != "Root" and root and len(root) == len(tr):
            s = speeds([(x[0], qinv_vec(r[2], sub(x[1], r[1])), x[2], None) for x, r in zip(tr, root)], min_dt)
        for t, v, _ in spikes(s, 1, a.pop_floor, a.k, a.window):
            per_actor[(actor, "pop")].append((t, v, part))
    for (actor, kind), ev in per_actor.items():
        for s, e, v, part in merge(ev, a.merge_gap):
            n = len({p for t, _, p in ev if s <= t <= e})
            rows.append((s, e, actor, part + (f" +{n - 1} bones" if n > 1 else ""), kind, f"{v:.2f} m/s" if kind == "pop" else f"{v:.0f} deg/s"))

    # hips jump: hips height above Root rises > hips_rise within hips_rise_window, then is back
    # within 0.05 m of where it rose from inside hips_back (a seated actor popped up and down).
    for (actor, part), tr in tracks.items():
        root = tracks.get((actor, "Root"))
        if actor == "prop" or part != "Hips" or not root or len(root) != len(tr):
            continue
        h = [(x[0], x[1][1] - r[1][1]) for x, r in zip(tr, root)]
        ev, j = [], 0
        for i, (t0, y0) in enumerate(h):
            j = max(j, i)
            while j + 1 < len(h) and h[j + 1][0] - t0 < a.hips_rise_window:
                j += 1
            k = max(range(i, j + 1), key=lambda m: h[m][1])
            if h[k][1] - y0 > a.hips_rise and any(y - y0 < 0.05 for t, y in h[k:] if t - t0 <= a.hips_back):
                ev.append((t0, h[k][1] - y0, f"{h[k][0] - t0:.2f}"))
        for s, e, v, dt in merge(ev, a.merge_gap):
            rows.append((s, e, actor, "Hips", "hips_jump", f"+{v:.2f} m in {dt} s"))

    # foot slide: the stance foot (near its local lowest height and the slower of the two) should
    # stay put; while it moves too, the body glides. One row per actor and burst.
    slides = defaultdict(list)
    for (actor, part), tr in tracks.items():
        if actor == "prop" or not part.endswith("Foot"):
            continue
        other = tracks.get((actor, "RightFoot" if part == "LeftFoot" else "LeftFoot"), [])
        w = max(1, round(a.plant_window / med_dt))
        for i in range(1, len(tr)):
            t0, p0 = tr[i - 1][0], tr[i - 1][1]
            t1, p1 = tr[i][0], tr[i][1]
            if t1 - t0 < min_dt:
                continue
            lo = min(x[1][1] for x in tr[max(0, i - w):i + w + 1])
            if p0[1] - lo > a.plant_height or p1[1] - lo > a.plant_height:
                continue
            h = math.hypot(p1[0] - p0[0], p1[2] - p0[2])
            if len(other) == len(tr):
                q0, q1 = other[i - 1][1], other[i][1]
                if h > math.hypot(q1[0] - q0[0], q1[2] - q0[2]):
                    continue  # the swing foot: the other one is the stance foot this frame
            if h / (t1 - t0) > a.slide_speed:
                slides[actor].append((t1, h, part))
    for actor, ev in slides.items():
        for s, e, _, _ in merge(ev, a.merge_gap):
            per_foot = defaultdict(float)
            for t, h, part in ev:
                if s <= t <= e:
                    per_foot[part] += h
            foot, dist = max(per_foot.items(), key=lambda x: x[1])
            if dist >= a.slide_min:
                rows.append((s, e, actor, foot + (" +1 foot" if len(per_foot) > 1 else ""), "foot_slide", f"{dist * 100:.1f} cm"))

    # prop jumps (only between two visible frames: show/hide swaps are not motion)
    props = {part: tr for (actor, part), tr in tracks.items() if actor == "prop"}
    for name, tr in props.items():
        s = [x if x is not None and tr[i][3] is not None and tr[i - 1][3] is not None else None
             for i, x in enumerate(sp[("prop", name)])]
        for idx, floor, unit in ((1, a.prop_floor, "m/s"), (2, a.prop_rot_floor, "deg/s")):
            for st, e, v, _ in merge([(t, v, None) for t, v, _ in spikes(s, idx, floor, a.k, a.prop_window, guard=0)], a.merge_gap):
                rows.append((st, e, "prop", name, "prop_jump", f"{v:.2f} {unit}" if idx == 1 else f"{v:.0f} {unit}"))

    # overlap / poke between resting, visible props
    names = sorted(props)
    frames = defaultdict(dict)  # t -> name -> (Box, at_rest)
    for name in names:
        tr, s = props[name], sp[("prop", name)]
        for i, (t, pos, rot, b) in enumerate(tr):
            if b is None or not in_win(t):
                continue
            near = [x for x in (s[i] if i < len(s) else None, s[i + 1] if i + 1 < len(s) else None) if x is not None]
            rest = all(x[1] < a.rest_speed and x[2] < a.rest_rot for x in near)
            frames[round(t, 3)][name] = (Box(pos, rot, *b), rest)
    pair_ev = defaultdict(list)
    cache = {}
    for t, by in frames.items():
        for i, na in enumerate(names):
            for nb in names[i + 1:]:
                if na not in by or nb not in by or not (by[na][1] and by[nb][1]):
                    continue
                A, B = by[na][0], by[nb][0]
                d = sat_depth(A, B)
                if d <= 0:
                    continue
                big, small, bn, sn = (A, B, na, nb) if A.volume() >= B.volume() else (B, A, nb, na)
                if big.volume() < 3 * small.volume():  # twins (book on book): their boxes are the shapes
                    if d > a.overlap_depth:
                        pair_ev[(na, nb, "overlap")].append((t, d, None))
                    continue
                # A container-sized prop (bag): test the small one against its real surface.
                key = (bn, sn, tuple(round(v, 3) for v in big.pos + big.rot + small.pos + small.rot))
                if key not in cache:
                    mesh = meshes.get(bn) or Mesh.box(big.c, big.e)
                    cache[key] = mesh.cross_depth([big.to_frame(p) for p in small.samples()], big.to_frame(small.center))
                d, cin = cache[key]
                if d > (a.poke_depth if cin else a.overlap_depth):
                    pair_ev[(sn, bn, "poke" if cin else "overlap")].append((t, d, None))
    for (x, y, kind), ev in pair_ev.items():
        for s, e, v, _ in merge(ev, a.merge_gap):
            rows.append((s, e, "prop", f"{x} / {y}", kind, f"{v * 1000:.0f} mm"))

    rows = [r for r in rows if in_win(r[0]) or in_win(r[1])]
    rows.sort()
    t_all = [x[0] for x in next(iter(tracks.values()), [])]
    return rows, (len(t_all) - 1) / (t_all[-1] - t_all[0]) if len(t_all) > 1 else 0.0


def fmt(rows):
    out = ["t(s) | actor/prop | bone | kind | value", "--- | --- | --- | --- | ---"]
    for s, e, target, bone, kind, value in rows:
        t = f"{s:.2f}" if e - s < 1e-6 else f"{s:.2f}-{e:.2f}"
        out.append(f"{t} | {target} | {bone} | {kind} | {value}")
    return "\n".join(out)


# ---------- self-check ----------
def selftest():
    a = argparse.Namespace(**DEFAULTS)
    fps, tracks = 24.0, defaultdict(list)
    ident = (0.0, 0.0, 0.0, 1.0)
    for f in range(240):
        t = f / fps
        # spine turns slowly, then snaps 70 deg within one frame at frame 120
        ang = math.radians(0.2 * f + (70 if f >= 120 else 0))
        tracks[("ActorA", "Spine")].append((t, (0, 1, 0), (math.sin(ang / 2), 0, 0, math.cos(ang / 2)), None))
        # body glides 4-5 s with no step: left foot slides 0.5 m/s, right foot 0.4 m/s
        glide = min(max(t - 4, 0.0), 1.0)
        tracks[("ActorA", "LeftFoot")].append((t, (glide * 0.5, 0.05, 0), ident, None))
        # right foot steps every other second (the swing foot is never judged)
        step = (f // 24) % 2 == 1
        tracks[("ActorA", "RightFoot")].append((t, ((f // 48) * 0.6 + glide * 0.4 + (0.6 * min(1.0, max(0.0, (f % 24 - 2) / 20)) if step else 0), 0.05 + (0.15 * math.sin(math.pi * (f % 24) / 24) if step else 0), 0), ident, None))
        # two books resting 2 cm apart vertically but 1.8 cm thick each: 0 overlap; then sink 1 cm
        tracks[("prop", "BookA")].append((t, (0, 1.0, 0), ident, ((0, 0, 0), (0.15, 0.009, 0.1))))
        yb = 1.02 if f < 180 else 1.008
        tracks[("prop", "BookB")].append((t, (0.05, yb, 0), ident, ((0, 0, 0), (0.15, 0.009, 0.1))))
        # bag with the book inside: the book's corner leaves the bag's side by 3 cm after frame 200
        tracks[("prop", "Bag")].append((t, (3, 0.2, 0), ident, ((0, 0, 0), (0.15, 0.2, 0.1))))
        bx = 3.0 if f < 200 else 3.03
        tracks[("prop", "BookC")].append((t, (bx, 0.25, 0), ident, ((0, 0, 0), (0.15, 0.009, 0.08))))
        # a prop teleports 0.5 m in one frame at frame 60
        tracks[("prop", "Sheet")].append((t, (5 + (0.5 if f >= 60 else 0), 1, 0), ident, ((0, 0, 0), (0.1, 0.001, 0.1))))
        # seated hips pop up 0.3 m over 4 frames at frame 150 and sit back at 170; a real stand-up
        # (ActorC) rises 0.3 m over 1.5 s and stays up; ActorD sits down fast (never a jump)
        up = min(1.0, max(0.0, (f - 150) / 4)) - min(1.0, max(0.0, (f - 170) / 4))
        tracks[("ActorB", "Root")].append((t, (0, 0, 0), ident, None))
        tracks[("ActorB", "Hips")].append((t, (0, 0.53 + 0.3 * up, 0), ident, None))
        tracks[("ActorC", "Root")].append((t, (2, 0, 0), ident, None))
        tracks[("ActorC", "Hips")].append((t, (2, 0.53 + 0.3 * min(1.0, max(0.0, (t - 3) / 1.5)), 0), ident, None))
        tracks[("ActorD", "Root")].append((t, (4, 0, 0), ident, None))
        tracks[("ActorD", "Hips")].append((t, (4, 0.83 - 0.3 * min(1.0, max(0.0, (f - 100) / 4)), 0), ident, None))
    rows, got_fps = analyze(tracks, a)
    kinds = {(r[4], r[3].split(" +")[0]) for r in rows}
    assert abs(got_fps - fps) < 0.01, got_fps
    assert ("snap", "Spine") in kinds, rows
    slides = [r for r in rows if r[4] == "foot_slide"]
    assert len(slides) == 1 and 3.9 < slides[0][0] and slides[0][1] <= 5.05, slides  # glide only, never the step
    assert ("overlap", "BookA / BookB") in kinds, rows
    assert ("poke", "BookC / Bag") in kinds, rows
    assert ("prop_jump", "Sheet") in kinds, rows
    snap = next(r for r in rows if r[4] == "snap")
    assert abs(snap[0] - 120 / fps) < 0.05, snap
    ov = next(r for r in rows if r[4] == "overlap")
    assert abs(ov[0] - 180 / fps) < 0.05, ov
    hips = [r for r in rows if r[4] == "hips_jump"]
    assert len(hips) == 1 and hips[0][2] == "ActorB" and 150 / fps - 0.3 <= hips[0][0] <= 154 / fps, hips
    assert len(rows) == 6, fmt(rows)
    print("selftest ok")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("log", nargs="?")
    ap.add_argument("--from", dest="t_from", type=float, default=-math.inf, help="report events from this scenario time")
    ap.add_argument("--to", dest="t_to", type=float, default=math.inf, help="report events up to this scenario time")
    ap.add_argument("--selftest", action="store_true")
    for name, v in DEFAULTS.items():
        ap.add_argument("--" + name.replace("_", "-"), dest=name, type=float, default=v)
    a = ap.parse_args()
    if a.selftest:
        selftest()
        return 0
    if not a.log:
        ap.error("motion log required")
    tracks = load(a.log)
    mesh_path = os.path.join(os.path.dirname(a.log), "motion_meshes.json")
    meshes = {}
    if os.path.exists(mesh_path):
        with open(mesh_path) as f:
            for name, m in json.load(f).items():
                v = m["v"]
                if m["t"]:
                    meshes[name] = Mesh([tuple(v[i:i + 3]) for i in range(0, len(v), 3)], list(zip(*[iter(m["t"])] * 3)))
    rows, fps = analyze(tracks, a, a.t_from, a.t_to, meshes)
    print(f"# {a.log}: {len(next(iter(tracks.values()), []))} frames @ {fps:.1f} fps, {len(tracks)} tracks, "
          f"{len(meshes)} prop meshes, {len(rows)} events")
    print(fmt(rows))
    return 1 if rows else 0


if __name__ == "__main__":
    sys.exit(main())
