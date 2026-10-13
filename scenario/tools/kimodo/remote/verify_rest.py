#!/usr/bin/env python3
"""Check an exported FBX carries the true BVH rest T-pose (R1).

    blender -b --factory-startup --python verify_rest.py -- CLIP.bvh CLIP.fbx

Re-imports both files and compares, per bone, the FBX rest orientation (its node
transforms, which is what Unity reads as the default pose) against:
  - the BVH OFFSET rest pose (all joint rotations identity)  -> must be ~0 deg
  - the first BVH motion sample                              -> the old, wrong rest
It also checks FBX frame 0 is the rest pose and FBX frame 1 is BVH sample 1.
Exits non-zero when any checked bone is off by more than TOLERANCE_DEG.
"""
import math
import sys

import bpy

TOLERANCE_DEG = 0.5
BONES = [
    "Hips", "Chest", "Neck1", "Head",
    "LeftArm", "LeftForeArm", "LeftHand", "RightArm", "RightForeArm", "RightHand",
    "LeftLeg", "LeftShin", "LeftFoot", "RightLeg", "RightShin", "RightFoot",
]


def world_rot(obj, matrix):
    return (obj.matrix_world @ matrix).to_quaternion().normalized()


def angle(a, b):
    deg = math.degrees(a.rotation_difference(b).angle)
    return min(deg, 360.0 - deg)


def twist(a, b):
    """Rotation of b relative to a about a's own bone (Y) axis, in degrees."""
    d = a.inverted() @ b  # local delta
    tw = math.degrees(2.0 * math.atan2(d.y, d.w))
    return (tw + 180.0) % 360.0 - 180.0


def snapshot(obj, frame=None):
    rest = {b.name: world_rot(obj, b.matrix_local) for b in obj.data.bones}
    if frame is None:
        return rest
    bpy.context.scene.frame_set(frame)
    return {p.name: world_rot(obj, p.matrix) for p in obj.pose.bones}


def only_armature():
    arms = [o for o in bpy.context.scene.objects if o.type == "ARMATURE"]
    assert len(arms) == 1, arms
    return arms[0]


def main():
    bvh, fbx = sys.argv[sys.argv.index("--") + 1:]
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_anim.bvh(filepath=bvh, target="ARMATURE", global_scale=1.0,
                            use_fps_scale=False, rotate_mode="NATIVE")
    arm = only_armature()
    first = int(arm.animation_data.action.frame_range[0])
    bvh_rest = snapshot(arm)
    bvh_f1 = snapshot(arm, first)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.fbx(filepath=fbx, primary_bone_axis="Y", secondary_bone_axis="X")
    arm = only_armature()
    lo, hi = arm.animation_data.action.frame_range
    fbx_rest = snapshot(arm)
    fbx_f0 = snapshot(arm, int(lo))
    fbx_f1 = snapshot(arm, int(lo) + 1)
    print(f"FBX action frames {lo:.0f}..{hi:.0f}; BVH first sample frame {first}")

    worst = 0.0
    print(f"{'bone':14s} {'rest-vs-BVHrest':>16s} {'twist':>7s} {'rest-vs-BVHf1':>14s} {'f1twist':>8s} {'f0-vs-rest':>11s} {'f1-vs-BVHf1':>12s}")
    for n in BONES:
        e_rest = angle(fbx_rest[n], bvh_rest[n])
        e_f0 = angle(fbx_f0[n], bvh_rest[n])
        e_f1 = angle(fbx_f1[n], bvh_f1[n])
        worst = max(worst, e_rest, e_f0, e_f1)
        print(f"{n:14s} {e_rest:16.3f} {twist(bvh_rest[n], fbx_rest[n]):7.3f} "
              f"{angle(fbx_rest[n], bvh_f1[n]):14.2f} {twist(bvh_rest[n], bvh_f1[n]):8.2f} "
              f"{e_f0:11.3f} {e_f1:12.3f}")
    print(f"WORST {worst:.3f} deg -> {'PASS' if worst <= TOLERANCE_DEG else 'FAIL'}")
    sys.exit(0 if worst <= TOLERANCE_DEG else 1)


main()
