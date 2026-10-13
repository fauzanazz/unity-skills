// Prefab atlas dumper — resumable.
//
// The Unity pipeline kills any single eval that holds the main thread past 5 s, so this
// works until a ~3.2 s budget is spent, records a cursor, and returns. Call it repeatedly
// until it reports done=true (tools/unity-harness/atlas/run_atlas_dump.sh does that).
//
// Per prefab it records:
//   * renderer bounding box (size, centre, lowest point) — real metres
//   * a vertex-sampled height profile, which is how we find the BACK of furniture:
//     backrests and headboards are tall, not heavy, so the volume centroid misses them
//     while "where does the top 20% of the geometry sit" finds them reliably
//   * colliders, rigidbodies, lights, audio, particles, canvases, animators, scripts
//   * two PNGs: Unity's own 3/4 thumbnail, and a render from the computed FRONT
//
// Everything is opened with PrefabUtility.LoadPrefabContents / an isolated preview scene,
// so the Editor's open scene is never touched.
//
// Output (all outside Assets/, so Unity never imports it and no .meta files appear):
//   docs/prefab-atlas/atlas.ndjson        one JSON record per line
//   docs/prefab-atlas/<guid>_<name>.png       3/4 thumbnail
//   docs/prefab-atlas/<guid>_<name>_front.png front view
//   docs/prefab-atlas/.cursor             next index to process
// Input (optional, user-owned): docs/prefab-atlas/overrides.json, {"overrides": {"Assets/.../X.prefab": "+Z"}}

var projectRoot = System.IO.Path.GetFullPath(System.IO.Path.Combine(UnityEngine.Application.dataPath, ".."));
var outDir = System.IO.Path.Combine(projectRoot, "docs/prefab-atlas");
System.IO.Directory.CreateDirectory(outDir);
var ndjsonPath = System.IO.Path.Combine(outDir, "atlas.ndjson");
var cursorPath = System.IO.Path.Combine(outDir, ".cursor");

var previewType = System.Type.GetType("UnityEditor.AssetPreviewUpdater, UnityEditor");
var previewMethod = previewType.GetMethod("CreatePreview",
    System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Public | System.Reflection.BindingFlags.Static);

System.Func<string, string> Esc = (s) => {
    if (s == null) return "null";
    return "\"" + s.Replace("\\", "\\\\").Replace("\"", "\\\"") + "\"";
};
System.Func<float, string> F = (v) => {
    if (float.IsNaN(v) || float.IsInfinity(v)) return "0";
    return System.Math.Round((double)v, 3).ToString(System.Globalization.CultureInfo.InvariantCulture);
};

var guids = UnityEditor.AssetDatabase.FindAssets("t:Prefab", new[] { "Assets" });
var paths = new System.Collections.Generic.List<string>();
foreach (var g in guids) paths.Add(UnityEditor.AssetDatabase.GUIDToAssetPath(g));
paths.Sort();

// ---- manual front-axis corrections from docs/prefab-atlas/overrides.json ----
// Parsed by hand: JsonUtility cannot deserialize a dictionary, and the file is a flat
// "asset path": "+X" map inside an "overrides" object.
var overrides = new System.Collections.Generic.Dictionary<string, string>();
var overridePath = System.IO.Path.Combine(outDir, "overrides.json");
if (System.IO.File.Exists(overridePath)) {
    bool inBlock = false;
    foreach (var raw in System.IO.File.ReadAllLines(overridePath)) {
        var line = raw.Trim();
        if (line.StartsWith("\"overrides\"")) { inBlock = true; continue; }
        if (!inBlock) continue;
        if (line.StartsWith("}")) break;
        var parts = line.TrimEnd(',').Split(new[] { "\":" }, System.StringSplitOptions.None);
        if (parts.Length != 2) continue;
        var key = parts[0].Trim().TrimStart('"');
        var val = parts[1].Trim().Trim('"');
        if (key.Length > 0 && val.Length > 0) overrides[key] = val;
    }
}

int start = 0;
if (System.IO.File.Exists(cursorPath)) int.TryParse(System.IO.File.ReadAllText(cursorPath).Trim(), out start);
if (start == 0 && System.IO.File.Exists(ndjsonPath)) System.IO.File.Delete(ndjsonPath);

var sw = System.Diagnostics.Stopwatch.StartNew();
var batch = new System.Text.StringBuilder();
int i = start, done = 0, failed = 0;

for (; i < paths.Count; i++) {
    if (sw.ElapsedMilliseconds > 3200) break;
    var path = paths[i];
    UnityEngine.GameObject root = null;
    try {
        root = UnityEditor.PrefabUtility.LoadPrefabContents(path);
        if (root == null) { failed++; continue; }

        // ---------- bounding box ----------
        var rends = root.GetComponentsInChildren<UnityEngine.Renderer>(true);
        bool hasBounds = false;
        var b = new UnityEngine.Bounds();
        foreach (var r in rends) {
            if (r is UnityEngine.ParticleSystemRenderer) continue;
            if (r.bounds.size == UnityEngine.Vector3.zero) continue;
            if (!hasBounds) { b = r.bounds; hasBounds = true; } else b.Encapsulate(r.bounds);
        }
        var size = hasBounds ? b.size : UnityEngine.Vector3.zero;
        var center = hasBounds ? b.center : UnityEngine.Vector3.zero;

        // ---------- vertex-sampled height profile (finds backrests / headboards) ----------
        var pts = new System.Collections.Generic.List<UnityEngine.Vector3>();
        long tris = 0;
        foreach (var mf in root.GetComponentsInChildren<UnityEngine.MeshFilter>(true)) {
            var mesh = mf.sharedMesh;
            if (mesh == null) continue;
            tris += mesh.triangles.Length / 3;
            var verts = mesh.vertices;
            int step = UnityEngine.Mathf.Max(1, verts.Length / 1200);
            var m = mf.transform.localToWorldMatrix;
            for (int v = 0; v < verts.Length; v += step) pts.Add(m.MultiplyPoint3x4(verts[v]));
        }
        foreach (var smr in root.GetComponentsInChildren<UnityEngine.SkinnedMeshRenderer>(true)) {
            var mesh = smr.sharedMesh;
            if (mesh == null) continue;
            tris += mesh.triangles.Length / 3;
            var verts = mesh.vertices;
            int step = UnityEngine.Mathf.Max(1, verts.Length / 1200);
            var m = smr.transform.localToWorldMatrix;
            for (int v = 0; v < verts.Length; v += step) pts.Add(m.MultiplyPoint3x4(verts[v]));
        }

        float topMassZ = 0f, topMassX = 0f;
        if (pts.Count > 0 && hasBounds && size.y > 0.001f) {
            float topBand = b.max.y - size.y * 0.2f;
            float zSum = 0f, xSum = 0f; int n = 0;
            foreach (var p in pts) {
                if (p.y >= topBand) { zSum += p.z - center.z; xSum += p.x - center.x; n++; }
            }
            if (n > 0) {
                topMassZ = zSum / n / UnityEngine.Mathf.Max(size.z, 0.001f);
                topMassX = xSum / n / UnityEngine.Mathf.Max(size.x, 0.001f);
            }
        }

        // Front = away from the tall side. Threshold 0.12 of the box keeps noise out.
        var front = new UnityEngine.Vector3(0f, 0f, 1f);
        string frontAxis = "+Z (assumed)";
        if (UnityEngine.Mathf.Abs(topMassZ) >= UnityEngine.Mathf.Abs(topMassX) && UnityEngine.Mathf.Abs(topMassZ) > 0.12f) {
            front = new UnityEngine.Vector3(0f, 0f, topMassZ > 0f ? -1f : 1f);
            frontAxis = topMassZ > 0f ? "-Z" : "+Z";
        } else if (UnityEngine.Mathf.Abs(topMassX) > 0.12f) {
            front = new UnityEngine.Vector3(topMassX > 0f ? -1f : 1f, 0f, 0f);
            frontAxis = topMassX > 0f ? "-X" : "+X";
        }
        if (overrides.ContainsKey(path)) {
            frontAxis = overrides[path] + " (manual)";
            switch (overrides[path]) {
                case "+X": front = new UnityEngine.Vector3(1f, 0f, 0f); break;
                case "-X": front = new UnityEngine.Vector3(-1f, 0f, 0f); break;
                case "+Z": front = new UnityEngine.Vector3(0f, 0f, 1f); break;
                case "-Z": front = new UnityEngine.Vector3(0f, 0f, -1f); break;
            }
        }

        // ---------- components ----------
        var cols = root.GetComponentsInChildren<UnityEngine.Collider>(true);
        var colKinds = new System.Collections.Generic.SortedSet<string>();
        int triggers = 0;
        foreach (var c in cols) { colKinds.Add(c.GetType().Name); if (c.isTrigger) triggers++; }

        var scripts = new System.Collections.Generic.SortedSet<string>();
        foreach (var mb in root.GetComponentsInChildren<UnityEngine.MonoBehaviour>(true))
            if (mb != null) scripts.Add(mb.GetType().Name);

        var mats = new System.Collections.Generic.SortedSet<string>();
        foreach (var r in rends)
            foreach (var m in r.sharedMaterials)
                if (m != null) mats.Add(m.name);

        var stem = UnityEditor.AssetDatabase.AssetPathToGUID(path).Substring(0, 8)
                   + "_" + System.IO.Path.GetFileNameWithoutExtension(path).Replace(" ", "_");
        foreach (var bad in System.IO.Path.GetInvalidFileNameChars()) stem = stem.Replace(bad, '_');

        // ---------- Unity's own 3/4 thumbnail ----------
        string img = "";
        var asset = UnityEditor.AssetDatabase.LoadAssetAtPath<UnityEngine.Object>(path);
        if (asset != null) {
            var tex = previewMethod.Invoke(null, new object[] { asset, new UnityEngine.Object[0], path, 320, 320 }) as UnityEngine.Texture2D;
            if (tex != null) {
                img = stem + ".png";
                System.IO.File.WriteAllBytes(System.IO.Path.Combine(outDir, img), UnityEngine.ImageConversion.EncodeToPNG(tex));
            }
        }

        // ---------- render from the computed front ----------
        string frontImg = "";
        if (hasBounds && size.magnitude > 0.0001f) {
            var scene = UnityEditor.SceneManagement.EditorSceneManager.NewPreviewScene();
            UnityEngine.GameObject inst = null, camGo = null, lightGo = null;
            try {
                inst = UnityEngine.Object.Instantiate(
                    UnityEditor.AssetDatabase.LoadAssetAtPath<UnityEngine.GameObject>(path));
                UnityEditor.SceneManagement.EditorSceneManager.MoveGameObjectToScene(inst, scene);

                bool hb2 = false; var b2 = new UnityEngine.Bounds();
                foreach (var r in inst.GetComponentsInChildren<UnityEngine.Renderer>(true)) {
                    if (r is UnityEngine.ParticleSystemRenderer) continue;
                    if (r.bounds.size == UnityEngine.Vector3.zero) continue;
                    if (!hb2) { b2 = r.bounds; hb2 = true; } else b2.Encapsulate(r.bounds);
                }
                if (hb2) {
                    camGo = new UnityEngine.GameObject("atlas_cam");
                    UnityEditor.SceneManagement.EditorSceneManager.MoveGameObjectToScene(camGo, scene);
                    var cam = camGo.AddComponent<UnityEngine.Camera>();
                    cam.scene = scene;
                    cam.clearFlags = UnityEngine.CameraClearFlags.SolidColor;
                    cam.backgroundColor = new UnityEngine.Color(0.24f, 0.24f, 0.26f, 1f);
                    cam.fieldOfView = 35f;

                    lightGo = new UnityEngine.GameObject("atlas_light");
                    UnityEditor.SceneManagement.EditorSceneManager.MoveGameObjectToScene(lightGo, scene);
                    var li = lightGo.AddComponent<UnityEngine.Light>();
                    li.type = UnityEngine.LightType.Directional;
                    li.intensity = 1.25f;
                    lightGo.transform.rotation = UnityEngine.Quaternion.LookRotation(
                        UnityEngine.Quaternion.Euler(35f, 25f, 0f) * -front);

                    // slightly off-axis so the front reads as 3D rather than flat
                    var dir = (front * 0.92f + new UnityEngine.Vector3(0f, 0.42f, 0f)
                               + UnityEngine.Vector3.Cross(UnityEngine.Vector3.up, front) * 0.34f).normalized;
                    float radius = UnityEngine.Mathf.Max(b2.extents.magnitude, 0.02f);
                    float dist = radius / UnityEngine.Mathf.Sin(cam.fieldOfView * 0.5f * UnityEngine.Mathf.Deg2Rad) * 1.12f;
                    cam.transform.position = b2.center + dir * dist;
                    cam.transform.LookAt(b2.center);
                    cam.nearClipPlane = UnityEngine.Mathf.Max(0.01f, dist - radius * 3f);
                    cam.farClipPlane = dist + radius * 4f;

                    var rt = new UnityEngine.RenderTexture(320, 320, 24, UnityEngine.RenderTextureFormat.ARGB32);
                    rt.antiAliasing = 4;
                    cam.targetTexture = rt;
                    cam.Render();
                    var prevActive = UnityEngine.RenderTexture.active;
                    UnityEngine.RenderTexture.active = rt;
                    var shot = new UnityEngine.Texture2D(320, 320, UnityEngine.TextureFormat.RGB24, false);
                    shot.ReadPixels(new UnityEngine.Rect(0, 0, 320, 320), 0, 0);
                    shot.Apply();
                    UnityEngine.RenderTexture.active = prevActive;
                    cam.targetTexture = null;

                    frontImg = stem + "_front.png";
                    System.IO.File.WriteAllBytes(System.IO.Path.Combine(outDir, frontImg),
                        UnityEngine.ImageConversion.EncodeToPNG(shot));
                    UnityEngine.Object.DestroyImmediate(shot);
                    rt.Release();
                    UnityEngine.Object.DestroyImmediate(rt);
                }
            } catch (System.Exception rex) {
                UnityEngine.Debug.LogWarning("atlas front-render " + path + ": " + rex.Message);
            } finally {
                if (inst != null) UnityEngine.Object.DestroyImmediate(inst);
                if (camGo != null) UnityEngine.Object.DestroyImmediate(camGo);
                if (lightGo != null) UnityEngine.Object.DestroyImmediate(lightGo);
                UnityEditor.SceneManagement.EditorSceneManager.ClosePreviewScene(scene);
            }
        }

        var variantOf = "";
        var baseAsset = UnityEditor.PrefabUtility.GetCorrespondingObjectFromSource(
            UnityEditor.AssetDatabase.LoadAssetAtPath<UnityEngine.GameObject>(path));
        if (baseAsset != null) variantOf = UnityEditor.AssetDatabase.GetAssetPath(baseAsset);

        batch.Append("{");
        batch.Append("\"path\":" + Esc(path));
        batch.Append(",\"name\":" + Esc(System.IO.Path.GetFileNameWithoutExtension(path)));
        batch.Append(",\"image\":" + Esc(img));
        batch.Append(",\"frontImage\":" + Esc(frontImg));
        batch.Append(",\"variantOf\":" + Esc(variantOf));
        batch.Append(",\"sizeX\":" + F(size.x) + ",\"sizeY\":" + F(size.y) + ",\"sizeZ\":" + F(size.z));
        batch.Append(",\"centerX\":" + F(center.x) + ",\"centerY\":" + F(center.y) + ",\"centerZ\":" + F(center.z));
        batch.Append(",\"minY\":" + F(hasBounds ? b.min.y : 0f));
        batch.Append(",\"topMassX\":" + F(topMassX) + ",\"topMassZ\":" + F(topMassZ));
        batch.Append(",\"frontAxis\":" + Esc(frontAxis));
        batch.Append(",\"sampledVerts\":" + pts.Count);
        batch.Append(",\"tris\":" + tris);
        batch.Append(",\"renderers\":" + rends.Length);
        batch.Append(",\"descendants\":" + (root.GetComponentsInChildren<UnityEngine.Transform>(true).Length - 1));
        batch.Append(",\"colliders\":" + cols.Length + ",\"triggers\":" + triggers);
        batch.Append(",\"colliderKinds\":" + Esc(string.Join("|", new System.Collections.Generic.List<string>(colKinds).ToArray())));
        batch.Append(",\"rigidbodies\":" + root.GetComponentsInChildren<UnityEngine.Rigidbody>(true).Length);
        batch.Append(",\"lights\":" + root.GetComponentsInChildren<UnityEngine.Light>(true).Length);
        batch.Append(",\"cameras\":" + root.GetComponentsInChildren<UnityEngine.Camera>(true).Length);
        batch.Append(",\"audio\":" + root.GetComponentsInChildren<UnityEngine.AudioSource>(true).Length);
        batch.Append(",\"particles\":" + root.GetComponentsInChildren<UnityEngine.ParticleSystem>(true).Length);
        batch.Append(",\"canvases\":" + root.GetComponentsInChildren<UnityEngine.Canvas>(true).Length);
        batch.Append(",\"animators\":" + root.GetComponentsInChildren<UnityEngine.Animator>(true).Length);
        batch.Append(",\"materials\":" + mats.Count);
        batch.Append(",\"scripts\":" + Esc(string.Join("|", new System.Collections.Generic.List<string>(scripts).ToArray())));
        batch.AppendLine("}");
        done++;
    } catch (System.Exception ex) {
        failed++;
        UnityEngine.Debug.LogWarning("atlas skip " + path + ": " + ex.Message);
    } finally {
        if (root != null) UnityEditor.PrefabUtility.UnloadPrefabContents(root);
    }
}

System.IO.File.AppendAllText(ndjsonPath, batch.ToString());
System.IO.File.WriteAllText(cursorPath, i.ToString());
bool finished = i >= paths.Count;
return "done=" + (finished ? "true" : "false") + " cursor=" + i + "/" + paths.Count
     + " wrote=" + done + " failed=" + failed + " ms=" + sw.ElapsedMilliseconds;
