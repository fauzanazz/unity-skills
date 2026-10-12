---
name: unity-lighting-stale-bake-diagnosis
description: "Diagnose unnatural Unity interior lighting caused by invalid bakes, black ambient fill, stale probes, glossy materials, or Scene View overlays."
---

# Unity interior-lighting diagnosis

Use when a Unity scene's Sun/daylight looks dark, harsh, stale, or visually polluted by apparent probe artifacts.

1. Read the active scene and hierarchy. Locate `Sun`, `ReflectionProbe`, `ProbeVolume`, global `Volume`, main room surfaces, and windows.
2. Read the Sun's `Light` and `UniversalAdditionalLightData`: mode, intensity, colour, shadow strength/bias, and whether it is mixed/baked. Compare its forward vector to the window-wall normal before rotating it.
3. Read console warnings. Treat incompatible `LightingData`, missing bake files, and UV-invalid meshes excluded from baking as root-cause evidence.
4. Use a read-only editor command to report:
   - `RenderSettings.ambientMode`, actual `ambientProbe` directional samples, ambient/reflection intensity, fog;
   - lightmap count, baked-probe count, lighting-data asset;
   - enabled post-processing: tone mapping, exposure, contrast, white balance, bloom;
   - static room renderers' lightmap index and GI mode.
5. Inspect wall, ceiling, and floor material PBR values. `Smoothness = 1` on plaster or ordinary wood is mirror-level and can make an otherwise valid interior look dark. Use scene-local material copies before reducing plaster to about `0.3`; avoid changing a shared project material without explicit scope.
6. If bake/GI/materials are valid but the desired brief is readable interior daylight, use a scene-specific copy of the shared `VolumeProfile`; reduce only the requested contrast. Raise scene-local `RenderSettings.ambientIntensity` mildly rather than adding an artificial point light, then rebuild the bake. Do not edit the shared profile.
7. For a bright, soft, reference-like daylight interior: begin from neutral post-processing (`contrast = 0`, `saturation = 0`), raise exposure conservatively (for example `+0.8`), use near-neutral warm Sun colour, lower shadow strength to about `0.55`, and lift sky ambient to about `1.8`. Rebake and validate; these are starting values, not universal presets.
8. Scan active `LineRenderer`, `TrailRenderer`, `ParticleSystem`, and `Projector` components. If artifacts appear in Scene View but no runtime source exists, identify them as a likely gizmo/probe overlay, explicitly marked inference.
9. Diagnose in priority order:
   - rebuild incompatible or missing lighting data first;
   - repair lightmap UV warnings;
   - restore plausible ambient sky/gradient fill;
   - rebake lightmaps, probe volume, and reflection probes;
   - correct physically implausible material smoothness;
   - apply scoped exposure/contrast for the chosen visual target;
   - only then tune Sun.

Do not mutate lighting, regenerate bakes, or alter scene data without an explicit user request.
