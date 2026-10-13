#!/usr/bin/env python3
"""Convert a Kimodo BVH clip to an armature-only FBX with names preserved."""
from __future__ import annotations

import sys
from pathlib import Path

import bpy


def _args() -> tuple[Path, Path]:
    try:
        tail = sys.argv[sys.argv.index("--") + 1 :]
    except ValueError:
        tail = sys.argv[1:]
    if len(tail) != 2:
        raise SystemExit("usage: blender -b --python bvh2fbx.py -- INPUT.bvh OUTPUT.fbx")
    source, destination = map(Path, tail)
    if source.suffix.lower() != ".bvh" or destination.suffix.lower() != ".fbx":
        raise SystemExit("input must be .bvh and output must be .fbx")
    return source.resolve(), destination.resolve()


def _fcurves(action: object) -> list:
    """Action F-curves on Blender < 5 (action.fcurves) and on 5.x layered actions."""
    if hasattr(action, "fcurves"):
        return list(action.fcurves)
    return [c for layer in action.layers for strip in layer.strips for bag in strip.channelbags for c in bag.fcurves]


def _shift_action_to_frame_one(armature: object) -> None:
    """Keep the first BVH sample at frame 1, reserving frame 0 for the rest pose."""
    animation_data = armature.animation_data
    action = animation_data.action if animation_data is not None else None
    if action is None:
        return
    points = [point for curve in _fcurves(action) for point in curve.keyframe_points]
    if not points:
        return
    offset = 1.0 - min(point.co.x for point in points)
    if abs(offset) < 1e-6:
        return
    for curve in _fcurves(action):
        for point in curve.keyframe_points:
            point.co.x += offset
            point.handle_left.x += offset
            point.handle_right.x += offset
    action.update()


def _key_true_rest_pose(armature: object, scene: object) -> None:
    """Key identity local rotations and zero root translation at frame 0."""
    scene.frame_set(0)
    for bone in armature.pose.bones:
        if bone.rotation_mode == "QUATERNION":
            bone.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)
            bone.keyframe_insert(data_path="rotation_quaternion", frame=0, group=bone.name)
        elif bone.rotation_mode == "AXIS_ANGLE":
            bone.rotation_axis_angle = (0.0, 0.0, 1.0, 0.0)
            bone.keyframe_insert(data_path="rotation_axis_angle", frame=0, group=bone.name)
        else:
            bone.rotation_euler = (0.0, 0.0, 0.0)
            bone.keyframe_insert(data_path="rotation_euler", frame=0, group=bone.name)
        bone.location = (0.0, 0.0, 0.0)
        bone.keyframe_insert(data_path="location", frame=0, group=bone.name)
        bone.scale = (1.0, 1.0, 1.0)
        bone.keyframe_insert(data_path="scale", frame=0, group=bone.name)
    scene.frame_set(0)


def _set_frame_range(armature: object, scene: object) -> None:
    animation_data = armature.animation_data
    action = animation_data.action if animation_data is not None else None
    scene.frame_start = 0
    scene.frame_end = max(1, int(round(action.frame_range[1]))) if action is not None else 1


def main() -> None:
    source, destination = _args()
    if not source.is_file():
        raise SystemExit(f"missing BVH: {source}")
    destination.parent.mkdir(parents=True, exist_ok=True)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_anim.bvh(
        filepath=str(source),
        target="ARMATURE",
        global_scale=1.0,
        use_fps_scale=False,
        update_scene_fps=True,
        update_scene_duration=True,
        rotate_mode="NATIVE",
    )
    armatures = [obj for obj in bpy.context.scene.objects if obj.type == "ARMATURE"]
    if len(armatures) != 1:
        raise RuntimeError(f"expected one imported armature, found {len(armatures)}")
    armature = armatures[0]
    scene = bpy.context.scene
    _shift_action_to_frame_one(armature)
    _set_frame_range(armature, scene)
    _key_true_rest_pose(armature, scene)


    # KimodoClipImporter.cs maps the Kimodo names explicitly. Do not rename or add
    # Blender leaf bones; the export must stay an armature-only source clip.
    bpy.ops.object.select_all(action="DESELECT")
    armature.select_set(True)
    bpy.context.view_layer.objects.active = armature
    bpy.context.scene.unit_settings.system = "METRIC"
    bpy.context.scene.unit_settings.scale_length = 0.01
    bpy.ops.export_scene.fbx(
        filepath=str(destination),
        use_selection=True,
        object_types={"ARMATURE"},
        add_leaf_bones=False,
        bake_anim=True,
        bake_anim_use_all_bones=True,
        bake_anim_use_nla_strips=False,
        bake_anim_use_all_actions=True,
        use_armature_deform_only=False,
        primary_bone_axis="Y",
        secondary_bone_axis="X",
        axis_forward="-Z",
        axis_up="Y",
        apply_unit_scale=True,
        apply_scale_options="FBX_SCALE_NONE",
        use_custom_props=False,
    )
    if not destination.is_file() or destination.stat().st_size == 0:
        raise RuntimeError(f"Blender did not write {destination}")


if __name__ == "__main__":
    main()
