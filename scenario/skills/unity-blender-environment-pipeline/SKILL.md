---
name: unity-blender-environment-pipeline
description: Export Unity prefab environments through Blender and integrate production-ready FBX environments into scenario scenes.
---

Use this workflow when building reusable environment sets from Unity prefabs.

1. Confirm the live Unity Editor with `unity status` from the Unity project.
2. Ensure `com.unity.formats.fbx` (5.x) is installed.
3. Write (or reuse, if `AGENTS.md` names one) an Editor exporter: instantiate real prefab assets under a temporary root, arrange them in Unity coordinates, and call `ModelExporter.ExportObject` with `ExportModelOptions { ExportFormat = ExportFormat.Binary, EmbedTextures = true, KeepInstances = true, ObjectPosition = ObjectPosition.Reset }`.
4. Export to `Assets/<Environment>Export/<Environment>Source.fbx`. Avoid direct Blender import of Unity ASCII FBX files.
5. In Blender, import the binary export via `bpy.ops.import_scene.fbx`. Unity prefab exports may be centimeter-scale; measure bounds and apply the required scale before composition. Exclude oversized demo-shell geometry by ancestor name while retaining real prop meshes.
6. Build only missing room architecture in Blender: floor, walls, signage, layout, lighting, camera. Do not replace available prefab props with primitive stand-ins.
7. Save `.blend`, render a proof PNG, and export a Unity-ready FBX selecting mesh objects only; exclude Blender cameras/lights and demo-shell descendants.
8. Refresh Unity, replace the scene's environment root with the exported FBX, set scale from measured bounds, save the scene, and capture a close proof of the key set piece plus a wide environment proof.
9. Production checks: no compile errors, verify source prefab names exist in the exported FBX hierarchy, verify renderer count/bounds, confirm the scene saves, and show proof images in the final response.

Known constraints: some Asset Store packs ship ASCII FBX files, which Blender 5.x rejects; the Unity FBX Exporter conversion (step 3) is the bridge. Use the pack's prefab paths as the model source, not `Assets/Standard Assets`.
