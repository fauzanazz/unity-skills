using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Text;
using UnityEditor;
using UnityEngine;
using UnityEngine.Rendering;
#if UNITY_SKILLS_URP
using UnityEngine.Rendering.Universal;
#endif
using Object = UnityEngine.Object;

namespace UnitySkills.Harness.Editor
{
    /// <summary>
    /// Records Play Mode from one or more cameras as numbered PNGs sampled on a caller clock, so frame
    /// spacing is exact even when the Editor stutters. Output (contract shared with tools/unity-harness):
    /// &lt;outDir&gt;/&lt;camera&gt;/%04d.png, done.txt ("ok frames=N late=L held=H"), motion.csv (row frame N =
    /// PNG N: world pose of every tracked actor root + humanoid bones, and of every motion prop with its
    /// oriented bounds) and motion_meshes.json (prop triangles), read by proof/motion_check.py.
    /// Frames sample [start, end) on the 1/fps grid: N = round((end - start) * fps).
    /// Camera "Main" = Camera.main; "OverviewCam" is created behind and above Main when no such
    /// GameObject exists (a project poses its own by creating it before Record).
    /// Default (stepped): Time.captureDeltaTime fixes every game frame at stepRate (rounded to a whole
    /// number of frames per sample) and the Editor runs uncapped, so samples land exactly on the grid,
    /// independent of wall clock and identical run to run; the lead-in to start fast-forwards without
    /// rendering. realtime = true keeps wall-clock pacing (audio and lip sync run on wall clock).
    /// </summary>
    public static class ProofRecorder
    {
        public const string OverviewName = "OverviewCam";

        private static Func<float> _clock;
        private static Camera[] _cameras;
        private static string[] _names;
        private static RenderTexture _rt, _resolve;
        private static Texture2D _tex;
        private static string _outDir;
        private static float _start, _step, _tolerance;
        private static int _frame, _frames, _lastFrameCount, _late, _held;
        private static int? _savedFrameRate;
        private static bool? _savedRunInBackground;
        private static Behaviour _lockedPose;
        private static StreamWriter _motion;
        private static readonly List<(string actor, string part, Transform t)> _tracked = new();
        private static readonly List<Transform> _props = new();
        private static readonly HashSet<Transform> _propSet = new();
        private static readonly List<Renderer> _rendererScratch = new();
        private static readonly HumanBodyBones[] LoggedBones =
        {
            HumanBodyBones.Hips, HumanBodyBones.Spine, HumanBodyBones.Chest, HumanBodyBones.Neck, HumanBodyBones.Head,
            HumanBodyBones.LeftUpperArm, HumanBodyBones.LeftLowerArm, HumanBodyBones.LeftHand,
            HumanBodyBones.RightUpperArm, HumanBodyBones.RightLowerArm, HumanBodyBones.RightHand,
            HumanBodyBones.LeftUpperLeg, HumanBodyBones.LeftLowerLeg, HumanBodyBones.LeftFoot,
            HumanBodyBones.RightUpperLeg, HumanBodyBones.RightLowerLeg, HumanBodyBones.RightFoot,
        };

        public static bool IsRecording => _clock != null;

        /// <summary>Records the next <paramref name="seconds"/> of game time (clock = Time.time from now).</summary>
        public static string Begin(string outDir, float seconds, float fps, int width, int height, string[] cameras, bool realtime = false)
        {
            if (!EditorApplication.isPlaying) return "FAILED: enter Play Mode first.";
            var t0 = Time.time;
            return Record(() => Time.time - t0, outDir, 0f, seconds, fps, width, height, realtime, cameras);
        }

        /// <param name="clock">Seconds on the recorded timeline; NaN ends the recording ("play mode ended").</param>
        /// <param name="stepRate">Stepped game frame rate; 0 = Application.targetFrameRate, else 60.</param>
        /// <param name="spectatorCullMask">ANDed into every camera but Main (hide head-locked overlays).</param>
        /// <param name="motionProps">GameObject or component type names whose transforms (plus rendered siblings) go in motion.csv.</param>
        /// <param name="actorPrefix">Track roots named prefix+Actor; null = every humanoid Animator, actor = its GameObject name.</param>
        public static string Record(Func<float> clock, string outDir, float start, float end, float fps, int width, int height,
            bool realtime, string[] cameras, int stepRate = 0, int spectatorCullMask = ~0, string[] motionProps = null,
            string actorPrefix = null)
        {
            if (!EditorApplication.isPlaying) return "FAILED: enter Play Mode first.";
            if (clock == null || cameras == null || cameras.Length == 0 || fps <= 0f || end <= start || width <= 0 || height <= 0)
                return "FAILED: need a clock, cameras, fps > 0, end > start and a positive size.";

            var cams = new Camera[cameras.Length];
            for (var i = 0; i < cameras.Length; i++)
            {
                var go = cameras[i] == "Main" ? (Camera.main != null ? Camera.main.gameObject : null) : GameObject.Find(cameras[i]);
                if (go == null && cameras[i] == OverviewName) go = CreateOverview();
                cams[i] = go != null ? go.GetComponent<Camera>() : null;
                if (cams[i] == null) return $"FAILED: camera '{cameras[i]}' not found.";
                if (cameras[i] != "Main") cams[i].cullingMask &= spectatorCullMask;
                var dir = Path.Combine(outDir, cameras[i]);
                Directory.CreateDirectory(dir);
                // A shorter rerun must not leave the previous run's tail frames for the encoder.
                foreach (var old in Directory.GetFiles(dir, "*.png")) File.Delete(old);
            }

            Stop();
            // Mouse/keyboard input reaching an XR simulator mid-run would swing the recorded POV.
            if (Camera.main != null && Camera.main.GetComponent("TrackedPoseDriver") is Behaviour pose && pose.enabled)
            {
                pose.enabled = false;
                _lockedPose = pose;
            }
            // An unfocused Editor (driven from a terminal) pauses Play Mode unless the player runs in background.
            _savedRunInBackground = Application.runInBackground;
            Application.runInBackground = true;
            // A time scale left at 0 by an earlier tool would record the same frozen frame forever.
            Time.timeScale = 1f;
            _tolerance = 0f;
            if (!realtime)
            {
                var rate = stepRate > 0 ? stepRate : Application.targetFrameRate > 0 ? Application.targetFrameRate : 60;
                var frame = 1f / (fps * Mathf.Max(1, Mathf.RoundToInt(rate / fps)));
                Time.captureDeltaTime = frame;
                _tolerance = frame * 0.5f; // stepped: `now` lands on the grid up to float drift
                _savedFrameRate = Application.targetFrameRate;
                Application.targetFrameRate = -1;
            }
            _cameras = cams;
            _clock = clock;
            _names = cameras;
            _outDir = outDir;
            File.Delete(Path.Combine(outDir, "done.txt"));
            // Match the game's MSAA: without it sub-pixel lines turn into flickering dashes.
            // HDR like a URP HDR asset: an 8-bit target makes URP render low range and clip near 213/255.
            _rt = new RenderTexture(width, height, 24, RenderTextureFormat.DefaultHDR) { antiAliasing = GameMsaa };
            // 8-bit sRGB: the Blit into it does the linear-to-sRGB encode ReadPixels needs.
            _resolve = new RenderTexture(width, height, 0, RenderTextureFormat.ARGB32, RenderTextureReadWrite.sRGB);
            _tex = new Texture2D(width, height, TextureFormat.RGB24, false);
            _step = 1f / fps;
            _start = start;
            _frames = Mathf.Max(1, Mathf.RoundToInt((end - start) * fps));
            _frame = 0;
            // Not this frame: a caller that just restarted its timeline has not been through a player loop yet.
            _lastFrameCount = Time.frameCount;
            _late = _held = 0;
            BeginMotionLog(outDir, motionProps, actorPrefix);
            EditorApplication.update += Tick;
            return $"recording {cameras.Length} camera(s) {start}-{end}s @ {fps}fps {(realtime ? "realtime" : "stepped")} -> {outDir}";
        }

        /// <summary>MSAA the player sees: the URP asset's sample count, else the quality setting.</summary>
        public static int GameMsaa =>
#if UNITY_SKILLS_URP
            GraphicsSettings.currentRenderPipeline is UniversalRenderPipelineAsset urp ? Mathf.Max(1, urp.msaaSampleCount) :
#endif
            Mathf.Max(1, QualitySettings.antiAliasing);

        private static GameObject CreateOverview()
        {
            var main = Camera.main;
            if (main == null) return null;
            var go = new GameObject(OverviewName);
            var cam = go.AddComponent<Camera>();
            cam.CopyFrom(main);
            cam.enabled = false;
            cam.fieldOfView = 70f;
            // ponytail: fixed offset behind and above Main; a project that needs a framed shot creates OverviewCam itself.
            var eye = main.transform.position;
            var fwd = Vector3.ProjectOnPlane(main.transform.forward, Vector3.up);
            fwd = fwd.sqrMagnitude > 1e-4f ? fwd.normalized : Vector3.forward;
            go.transform.position = eye + Vector3.up * 1.5f - fwd * 3f;
            go.transform.LookAt(eye + fwd * 3f);
            return go;
        }

        private static void Tick()
        {
            try
            {
                Sample();
            }
            catch (Exception e)
            {
                Finish("error " + e.GetType().Name + ": " + e.Message.Replace('\n', ' '));
            }
        }

        private static void Sample()
        {
            var now = EditorApplication.isPlaying ? _clock() : float.NaN;
            if (float.IsNaN(now)) { Finish("play mode ended"); return; }
            var next = _start + _frame * _step;
            // Stepped lead-in: skip rendering until a second before the first sample, never while capturing.
            if (_tolerance > 0f) OnDemandRendering.renderFrameInterval = _frame == 0 && now < next - 1f ? 1000 : 1;
            // One sample per game frame (EditorApplication.update can tick twice per frame).
            if (Time.frameCount == _lastFrameCount || now < next - _tolerance) return;
            _lastFrameCount = Time.frameCount;
            // Behind the grid: this frame fills every slot it covers, so PNG N stays at start + N/fps.
            var slots = 1;
            if (now > next + _step * 0.5f)
            {
                _late++;
                slots = Mathf.Min(_frames - _frame, 1 + Mathf.RoundToInt((now - next) / _step));
                _held += slots - 1;
            }

            for (var i = 0; i < _cameras.Length; i++)
            {
                var cam = _cameras[i];
                if (cam == null) { Finish($"camera {_names[i]} destroyed"); return; }
                var previous = cam.targetTexture;
                cam.targetTexture = _rt;
                cam.Render();
                cam.targetTexture = previous;
                Graphics.Blit(_rt, _resolve);
                RenderTexture.active = _resolve;
                _tex.ReadPixels(new Rect(0, 0, _rt.width, _rt.height), 0, 0);
                RenderTexture.active = null;
                var png = _tex.EncodeToPNG();
                for (var s = 0; s < slots; s++)
                    File.WriteAllBytes(Path.Combine(_outDir, _names[i], $"{_frame + s:0000}.png"), png);
            }
            for (var s = 0; s < slots; s++)
            {
                LogMotion(now);
                _frame++;
            }
            if (_frame >= _frames) Finish("ok");
        }

        private static void Finish(string status)
        {
            Stop();
            File.WriteAllText(Path.Combine(_outDir, "done.txt"), $"{status} frames={_frame} late={_late} held={_held}\n");
        }

        private static void Stop()
        {
            EditorApplication.update -= Tick;
            _clock = null;
            Time.captureDeltaTime = 0f;
            OnDemandRendering.renderFrameInterval = 1;
            if (_savedFrameRate is int frameRate) Application.targetFrameRate = frameRate;
            if (_savedRunInBackground is bool runInBackground) Application.runInBackground = runInBackground;
            _savedRunInBackground = null;
            if (_lockedPose != null) _lockedPose.enabled = true;
            _lockedPose = null;
            _savedFrameRate = null;
            if (_rt != null) Object.DestroyImmediate(_rt);
            if (_resolve != null) Object.DestroyImmediate(_resolve);
            if (_tex != null) Object.DestroyImmediate(_tex);
            _rt = null;
            _resolve = null;
            _tex = null;
            _motion?.Dispose();
            _motion = null;
        }

        // ponytail: the sort-mode overload is obsolete from 6000.4; the no-arg one may not exist before it.
        private static T[] FindAll<T>() where T : Object =>
#if UNITY_6000_4_OR_NEWER
            Object.FindObjectsByType<T>();
#else
            Object.FindObjectsByType<T>(FindObjectsSortMode.None);
#endif

        private static void BeginMotionLog(string outDir, string[] motionProps, string actorPrefix)
        {
            _tracked.Clear();
            _props.Clear();
            _propSet.Clear();
            if (string.IsNullOrEmpty(actorPrefix))
            {
                foreach (var a in FindAll<Animator>())
                    if (a.isHuman) Track(a.name, a.transform, a);
            }
            else
            {
                foreach (var t in FindAll<Transform>())
                    if (t.name.StartsWith(actorPrefix, StringComparison.Ordinal))
                        Track(t.name.Substring(actorPrefix.Length), t, t.GetComponentInChildren<Animator>());
            }

            // Props that move, plus their rendered siblings in the same group (a static container
            // still has to be in the overlap check).
            if (motionProps != null && motionProps.Length > 0)
            {
                var moved = new HashSet<Transform>();
                foreach (var t in FindAll<Transform>())
                    foreach (var n in motionProps)
                        if (t.name == n || t.GetComponent(n) != null) { moved.Add(t); break; }
                var props = new HashSet<Transform>(moved);
                foreach (var p in moved)
                {
                    if (p.parent == null) continue;
                    foreach (Transform sibling in p.parent)
                        if (sibling.GetComponentInChildren<Renderer>() != null) props.Add(sibling);
                }
                // A group node (an empty parent of props) is not a prop of its own: its renderers are its
                // logged children's, so its mesh held them and every child "poked" out of it. Each prop
                // owns only the renderers no logged descendant owns; one with none left is not logged.
                _propSet.UnionWith(props);
                foreach (var p in props)
                    if (OwnRenderers(p, true).Count == 0) _propSet.Remove(p);
                _props.AddRange(_propSet);
                _props.Sort((a, b) => string.CompareOrdinal(a.name, b.name));
            }

            _motion = new StreamWriter(Path.Combine(outDir, "motion.csv"));
            _motion.WriteLine("frame,t,actor,part,px,py,pz,qx,qy,qz,qw,bcx,bcy,bcz,bex,bey,bez");
            File.WriteAllText(Path.Combine(outDir, "motion_meshes.json"), PropMeshesJson());
        }

        private static void Track(string actor, Transform root, Animator animator)
        {
            _tracked.Add((actor, "Root", root));
            if (animator == null || !animator.isHuman) return;
            foreach (var bone in LoggedBones)
            {
                var b = animator.GetBoneTransform(bone);
                if (b != null) _tracked.Add((actor, bone.ToString(), b));
            }
        }

        /// <summary>The prop's renderers whose nearest logged prop at or above them is the prop itself.</summary>
        private static List<Renderer> OwnRenderers(Transform prop, bool includeInactive)
        {
            prop.GetComponentsInChildren(includeInactive, _rendererScratch);
            _rendererScratch.RemoveAll(r =>
            {
                var t = r.transform;
                while (!_propSet.Contains(t)) t = t.parent;
                return t != prop;
            });
            return _rendererScratch;
        }

        /// <summary>
        /// Each prop's triangles at Begin, in the same frame as its bounds, as
        /// {"name":{"v":[x,y,z,...],"t":[i,...]}}: lets the analyzer test a small prop against the
        /// real surface of a non-box container. Snapshot: later deformation is not in it.
        /// </summary>
        private static string PropMeshesJson()
        {
            var ci = CultureInfo.InvariantCulture;
            var json = new StringBuilder("{");
            foreach (var prop in _props)
            {
                var inv = Quaternion.Inverse(prop.rotation);
                var verts = new StringBuilder();
                var tris = new StringBuilder();
                var baseIndex = 0;
                foreach (var r in OwnRenderers(prop, true))
                {
                    var mesh = r is SkinnedMeshRenderer smr ? smr.sharedMesh : r.TryGetComponent<MeshFilter>(out var mf) ? mf.sharedMesh : null;
                    if (mesh == null) continue;
                    foreach (var v in mesh.vertices)
                    {
                        var c = inv * (r.transform.TransformPoint(v) - prop.position);
                        verts.Append(string.Format(ci, "{0}{1:F4},{2:F4},{3:F4}", verts.Length > 0 ? "," : "", c.x, c.y, c.z));
                    }
                    foreach (var i in mesh.triangles)
                        tris.Append(tris.Length > 0 ? "," : "").Append((baseIndex + i).ToString(ci));
                    baseIndex += mesh.vertexCount;
                }
                json.Append(json.Length > 1 ? "," : "").Append('"').Append(prop.name.Replace("\\", "\\\\").Replace("\"", "\\\""))
                    .Append("\":{\"v\":[").Append(verts).Append("],\"t\":[").Append(tris).Append("]}");
            }
            return json.Append('}').ToString();
        }

        private static void LogMotion(float now)
        {
            foreach (var (actor, part, t) in _tracked)
                if (t != null) WriteRow(now, actor, part, t, "");
            foreach (var p in _props)
                if (p != null) WriteRow(now, "prop", p.name, p, PropBounds(p));
        }

        private static void WriteRow(float now, string actor, string part, Transform t, string bounds)
        {
            t.GetPositionAndRotation(out var p, out var q);
            _motion.WriteLine(string.Format(CultureInfo.InvariantCulture,
                "{0},{1:F4},{2},{3},{4:F4},{5:F4},{6:F4},{7:F5},{8:F5},{9:F5},{10:F5},{11}",
                _frame, now, actor, part, p.x, p.y, p.z, q.x, q.y, q.z, q.w, bounds == "" ? ",,,,," : bounds));
        }

        /// <summary>
        /// Bounds of the prop's visible renderers in its own orientation, metres, about its pivot:
        /// world OBB = centre pos + rot * c, axes rot, half-extents e. Empty when nothing renders.
        /// </summary>
        private static string PropBounds(Transform prop)
        {
            var inv = Quaternion.Inverse(prop.rotation);
            var any = false;
            var box = new Bounds();
            foreach (var r in OwnRenderers(prop, false))
            {
                if (!r.enabled) continue;
                Bounds local;
                if (r is SkinnedMeshRenderer smr) local = smr.localBounds;
                else if (r.TryGetComponent<MeshFilter>(out var mf) && mf.sharedMesh != null) local = mf.sharedMesh.bounds;
                else continue;
                for (var i = 0; i < 8; i++)
                {
                    var corner = local.center + Vector3.Scale(local.extents, new Vector3((i & 1) == 0 ? -1 : 1, (i & 2) == 0 ? -1 : 1, (i & 4) == 0 ? -1 : 1));
                    var c = inv * (r.transform.TransformPoint(corner) - prop.position);
                    if (any) box.Encapsulate(c); else box = new Bounds(c, Vector3.zero);
                    any = true;
                }
            }
            return any
                ? string.Format(CultureInfo.InvariantCulture, "{0:F4},{1:F4},{2:F4},{3:F4},{4:F4},{5:F4}",
                    box.center.x, box.center.y, box.center.z, box.extents.x, box.extents.y, box.extents.z)
                : "";
        }
    }
}
