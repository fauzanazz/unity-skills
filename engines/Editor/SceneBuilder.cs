#if UNITY_EDITOR
using System;
using System.IO;
using System.Linq;
using UnityEditor;
using UnityEditor.Build;
using UnityEditor.Build.Reporting;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;

namespace UnitySkills.Editor
{
    /// <summary>
    /// Editor-only scene/prefab builder and build orchestrator shared by the UNI-200
    /// source payload and the UNI-300 proof loop.
    ///
    /// Contract (owned by UNI-200):
    ///   * SceneBuilder.Generate and SceneBuilder.Validate are SEPARATE Editor calls
    ///     (invoked through --executeMethod = UnitySkills.Editor.SceneBuilder.*).
    ///   * Generate authors output ONLY into Assets/Game/Generated.__staging__; it never
    ///     crafts content directly into the live root.
    ///   * Validate checks imported PNG (alpha channel + dimensions) and GLB (mesh,
    ///     material, scale, clips) and blocks generation when imports are missing/failed.
    ///   * Prefabs via PrefabUtility, scenes via EditorSceneManager, playable scene via
    ///     EditorBuildSettings.
    ///   * Promotion staging -> live honours owner markers, keeps a last-good backup and
    ///     rolls back to it on failure (G-DATA).
    ///   * BuildDevelopment / BuildRelease are the player-build entry points invoked by the
    ///     bounded build command.
    /// </summary>
    public static class SceneBuilder
    {
        public const string GameRoot = "Assets/Game";
        public const string GameAssets = "Assets/Game/GameAssets";
        public const string StagingDir = "Assets/Game/Generated.__staging__";
        public const string LiveDir = "Assets/Game/Generated";
        public const string BackupDir = "Assets/Game/Generated.__backup__";
        public const string OwnerMarkerName = ".unity-skills-owner";
        public const string StagedPrefabsDir = "Assets/Game/Generated.__staging__/Prefabs";
        public const string StagedScenePath = "Assets/Game/Generated.__staging__/Generated.unity";
        public const string LiveScenePath = "Assets/Game/Generated/Generated.unity";

        /// <summary>Separate Editor call: validate imported PNG/GLB before generation.</summary>
        public static void Validate()
        {
            ValidateImportedAssets();
            Debug.Log("[SceneBuilder] Validate PASSED");
        }

        /// <summary>Editor call: build prefabs/scene into the staging root, then promote.</summary>
        public static void Generate()
        {
            EnsureRoot();
            ValidateImportedAssets();          // missing/failed imports block generation

            ResetStaging();
            BuildPrefabs();
            BuildProofScene();

            PromoteStagedToLive();
            RegisterBuildScenes();

            Debug.Log("[SceneBuilder] Generate COMPLETE; live scene = " + LiveScenePath);
        }

        public static void BuildDevelopment()
        {
            BuildPlayer(BuildOptions.Development);
        }

        public static void BuildRelease()
        {
            BuildPlayer(BuildOptions.None);
        }

        // ------------------------------------------------------------------ validate

        private static void ValidateImportedAssets()
        {
            if (!Directory.Exists(ToFullPath(GameAssets)))
                throw new BuildFailedException("SceneBuilder.Validate: no imported assets at " + GameAssets);

            string[] pngs = Directory.GetFiles(ToFullPath(GameAssets), "*.png", SearchOption.AllDirectories);
            string[] glbs = Directory.GetFiles(ToFullPath(GameAssets), "*.glb", SearchOption.AllDirectories);

            if (pngs.Length == 0 && glbs.Length == 0)
                throw new BuildFailedException("SceneBuilder.Validate: no PNG/GLB imports found in " + GameAssets);

            foreach (string png in pngs) ValidatePng(png);
            foreach (string glb in glbs) ValidateGlb(glb);

            Debug.Log("[SceneBuilder] Validate: " + pngs.Length + " PNG, " + glbs.Length + " GLB imports checked");
        }

        private static void ValidatePng(string sourceFile)
        {
            string assetPath = ToAssetPath(sourceFile);
            var tex = AssetDatabase.LoadAssetAtPath<Texture2D>(assetPath);
            if (tex == null)
                throw new BuildFailedException("SceneBuilder.Validate: PNG import failed (null Texture2D): " + assetPath);
            if (tex.width < 16 || tex.height < 16)
                throw new BuildFailedException("SceneBuilder.Validate: PNG dimensions too small " + tex.width + "x" + tex.height + ": " + assetPath);
            var importer = AssetImporter.GetAtPath(assetPath) as TextureImporter;
            if (importer == null || !importer.DoesSourceTextureHaveAlpha())
                throw new BuildFailedException("SceneBuilder.Validate: PNG has no alpha channel: " + assetPath);
        }

        private static void ValidateGlb(string sourceFile)
        {
            string assetPath = ToAssetPath(sourceFile);
            var importer = AssetImporter.GetAtPath(assetPath) as ModelImporter;
            if (importer == null)
                throw new BuildFailedException("SceneBuilder.Validate: GLB import failed (no ModelImporter): " + assetPath);

            var prefab = AssetDatabase.LoadAssetAtPath<GameObject>(assetPath);
            if (prefab == null)
                throw new BuildFailedException("SceneBuilder.Validate: GLB produced no prefab GameObject: " + assetPath);

            bool hasMesh = prefab.GetComponentsInChildren<MeshFilter>(true).Length > 0
                        || prefab.GetComponentsInChildren<SkinnedMeshRenderer>(true).Length > 0;
            if (!hasMesh)
                throw new BuildFailedException("SceneBuilder.Validate: GLB has no mesh: " + assetPath);

            bool hasMaterial = prefab.GetComponentsInChildren<MeshRenderer>(true).Any(r => r.sharedMaterial != null)
                            || prefab.GetComponentsInChildren<SkinnedMeshRenderer>(true).Any(r => r.sharedMaterial != null);
            if (!hasMaterial)
                throw new BuildFailedException("SceneBuilder.Validate: GLB has no material: " + assetPath);

            Vector3 scale = prefab.transform.localScale;
            if (scale.x <= 0f || scale.y <= 0f || scale.z <= 0f || !IsFinite(scale.x) || !IsFinite(scale.y) || !IsFinite(scale.z))
                throw new BuildFailedException("SceneBuilder.Validate: GLB non-positive/non-finite scale: " + assetPath);

            bool expectsClips = importer.animationType != ModelImporterAnimationType.None;
            bool hasClips = AssetDatabase.LoadAllAssetsAtPath(assetPath).OfType<AnimationClip>().Any();
            if (expectsClips && !hasClips)
                throw new BuildFailedException("SceneBuilder.Validate: GLB expects animation clips but none imported: " + assetPath);
            if (hasClips)
                Debug.Log("[SceneBuilder] Validate: GLB has " + AssetDatabase.LoadAllAssetsAtPath(assetPath).OfType<AnimationClip>().Count() + " clip(s): " + assetPath);
        }

        // ------------------------------------------------------------------ generate

        private static void EnsureRoot()
        {
            if (!AssetDatabase.IsValidFolder(GameRoot))
                AssetDatabase.CreateFolder("Assets", "Game");
            if (!AssetDatabase.IsValidFolder(GameAssets))
            {
                AssetDatabase.CreateFolder(GameRoot, "GameAssets");
                Debug.Log("[SceneBuilder] created empty " + GameAssets + "; drop the proof PNG/GLB here first");
            }
        }

        private static void ResetStaging()
        {
            if (AssetDatabase.IsValidFolder(StagingDir))
                AssetDatabase.DeleteAsset(StagingDir);
            AssetDatabase.CreateFolder(GameRoot, "Generated.__staging__");
            AssetDatabase.CreateFolder(StagingDir, "Prefabs");
            AssetDatabase.Refresh();
        }

        private static void BuildPrefabs()
        {
            foreach (string png in Directory.GetFiles(ToFullPath(GameAssets), "*.png", SearchOption.AllDirectories))
                BuildPngPrefab(png);
            foreach (string glb in Directory.GetFiles(ToFullPath(GameAssets), "*.glb", SearchOption.AllDirectories))
                BuildGlbPrefab(glb);
        }

        private static void BuildPngPrefab(string sourceFile)
        {
            string assetPath = ToAssetPath(sourceFile);
            var tex = AssetDatabase.LoadAssetAtPath<Texture2D>(assetPath);
            string name = Path.GetFileNameWithoutExtension(assetPath);

            var quad = GameObject.CreatePrimitive(PrimitiveType.Quad);
            quad.name = name;
            quad.transform.localScale = new Vector3(2f, 2f, 1f);
            var renderer = quad.GetComponent<MeshRenderer>();
            if (tex != null)
            {
                Shader shader = FindShader("Unlit/Texture", "Standard", "Sprites/Default");
                if (shader != null)
                {
                    string matPath = StagedPrefabsDir + "/" + name + ".mat";
                    var mat = new Material(shader) { mainTexture = tex };
                    AssetDatabase.CreateAsset(mat, matPath);
                    renderer.sharedMaterial = mat;
                }
                else
                {
                    Debug.LogWarning("[SceneBuilder] no shader found; PNG prefab " + name + " has a placeholder material");
                }
            }

            string prefabPath = StagedPrefabsDir + "/" + name + ".prefab";
            PrefabUtility.SaveAsPrefabAsset(quad, prefabPath);
            UnityEngine.Object.DestroyImmediate(quad);
        }

        private static void BuildGlbPrefab(string sourceFile)
        {
            string assetPath = ToAssetPath(sourceFile);
            var source = AssetDatabase.LoadAssetAtPath<GameObject>(assetPath);
            string name = Path.GetFileNameWithoutExtension(assetPath);
            if (source == null)
            {
                Debug.LogWarning("[SceneBuilder] GLB produced no GameObject; skipping prefab: " + assetPath);
                return;
            }

            var instance = (GameObject)PrefabUtility.InstantiatePrefab(source);
            instance.name = name;
            NormalizeScale(instance);

            string prefabPath = StagedPrefabsDir + "/" + name + ".prefab";
            PrefabUtility.SaveAsPrefabAsset(instance, prefabPath);
            UnityEngine.Object.DestroyImmediate(instance);
        }

        private static void BuildProofScene()
        {
            var scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);

            var camGo = new GameObject("Main Camera") { tag = "MainCamera" };
            camGo.transform.position = new Vector3(0f, 1.2f, -6f);
            var cam = camGo.AddComponent<Camera>();
            cam.clearFlags = CameraClearFlags.SolidColor;
            cam.backgroundColor = new Color(0.05f, 0.05f, 0.08f);
            camGo.AddComponent<AudioListener>();

            var sun = new GameObject("Sun");
            sun.transform.rotation = Quaternion.Euler(50f, -30f, 0f);
            var light = sun.AddComponent<Light>();
            light.type = LightType.Directional;
            light.intensity = 1.1f;

            var cube = GameObject.CreatePrimitive(PrimitiveType.Cube);
            cube.name = "ProofGame";
            cube.transform.position = Vector3.zero;
            cube.AddComponent<UnitySkills.ProofGame>();
            var pipeline = new GameObject("[ProofPipelineBootstrap]");
            pipeline.AddComponent<UnitySkills.ProofPipelineBootstrap>();
            var pipelineConfig = Unity.Pipeline.Config.RuntimePipelineConfig.Load()
                ?? ScriptableObject.CreateInstance<Unity.Pipeline.Config.RuntimePipelineConfig>();
            if (!pipelineConfig.enableInBuilds)
            {
                pipelineConfig.enableInBuilds = true; // Development builds only: Pipeline 0.7 strips it from release
                pipelineConfig.Save();
            }


            PlaceGeneratedPrefabs();

            if (!EditorSceneManager.SaveScene(scene, StagedScenePath))
                throw new BuildFailedException("SceneBuilder: failed to save staged scene " + StagedScenePath);
            Debug.Log("[SceneBuilder] saved staged scene: " + StagedScenePath);
        }

        private static void PlaceGeneratedPrefabs()
        {
            int slot = 0;
            foreach (string prefab in Directory.GetFiles(ToFullPath(StagedPrefabsDir), "*.prefab"))
            {
                string assetPath = ToAssetPath(prefab);
                var go = (GameObject)PrefabUtility.InstantiatePrefab(AssetDatabase.LoadAssetAtPath<GameObject>(assetPath));
                go.transform.position = new Vector3(slot * 2.2f, 0f, 2f);
                slot++;
            }
        }

        // ------------------------------------------------------------------ promotion

        private static void PromoteStagedToLive()
        {
            EnsureOwnerMarker(StagingDir);

            bool liveExists = AssetDatabase.IsValidFolder(LiveDir);
            bool backupExists = AssetDatabase.IsValidFolder(BackupDir);

            if (liveExists) RequireOwner(LiveDir, "live");
            if (backupExists) RequireOwner(BackupDir, "backup");

            // stale backup from a prior cycle is discarded before the current live is parked
            if (backupExists)
            {
                AssetDatabase.DeleteAsset(BackupDir);
                AssetDatabase.Refresh();
            }

            if (liveExists)
            {
                AssetDatabase.MoveAsset(LiveDir, BackupDir); // last-good parks in backup
                AssetDatabase.Refresh();
            }

            try
            {
                AssetDatabase.MoveAsset(StagingDir, LiveDir);
                AssetDatabase.Refresh();
                EnsureOwnerMarker(LiveDir);

                // open the promoted scene so the editor and build see it as current
                EditorSceneManager.OpenScene(LiveScenePath, OpenSceneMode.Single);

                if (AssetDatabase.IsValidFolder(BackupDir))
                {
                    AssetDatabase.DeleteAsset(BackupDir);
                    AssetDatabase.Refresh();
                }
            }
            catch (Exception e)
            {
                RestoreLastGood(backupExists);
                throw new BuildFailedException("SceneBuilder: promotion failed; restored last good. " + e.Message);
            }
        }

        private static void RestoreLastGood(bool backupExists)
        {
            try
            {
                if (AssetDatabase.IsValidFolder(LiveDir))
                {
                    AssetDatabase.DeleteAsset(LiveDir);
                    AssetDatabase.Refresh();
                }
                if (backupExists && AssetDatabase.IsValidFolder(BackupDir))
                {
                    AssetDatabase.MoveAsset(BackupDir, LiveDir);
                    AssetDatabase.Refresh();
                }
            }
            catch (Exception e)
            {
                Debug.LogError("[SceneBuilder] rollback failed: " + e.Message);
            }
        }

        private static void RegisterBuildScenes()
        {
            EditorBuildSettings.scenes = new[] { new EditorBuildSettingsScene(LiveScenePath, true) };
            Debug.Log("[SceneBuilder] EditorBuildSettings playable scene = " + LiveScenePath);
        }

        // ------------------------------------------------------------------ build

        private static void BuildPlayer(BuildOptions options)
        {
            string output = ReadOutputPath();
            if (string.IsNullOrEmpty(output))
                throw new BuildFailedException("SceneBuilder: no -buildOutput path supplied (unity build -o <path>)");
            if (!File.Exists(ToFullPath(LiveScenePath)))
                throw new BuildFailedException("SceneBuilder: generated playable scene missing at " + LiveScenePath);

            // Pipeline 0.7's build processor reads EditorUserBuildSettings.development, not the
            // BuildOptions passed here; without this a Development player ships without its server.
            bool wasDevelopment = EditorUserBuildSettings.development;
            EditorUserBuildSettings.development = (options & BuildOptions.Development) != 0;
            BuildReport report;
            try
            {
                report = BuildPipeline.BuildPlayer(
                    new[] { LiveScenePath },
                    output,
                    BuildTargetFromArgs(),
                    options);
            }
            finally
            {
                EditorUserBuildSettings.development = wasDevelopment;
            }

            if (report.summary.result != BuildResult.Succeeded)
                throw new BuildFailedException(
                    "SceneBuilder: build failed (" + report.summary.result + ", errors=" + report.summary.totalErrors + ")");

            Debug.Log("[SceneBuilder] build OK -> " + output);
        }

        // ------------------------------------------------------------------ helpers

        private static void EnsureOwnerMarker(string assetDir)
        {
            string marker = Path.Combine(ToFullPath(assetDir), OwnerMarkerName);
            if (!File.Exists(marker))
            {
                File.WriteAllText(marker, "generated-by=UnitySkills.Editor.SceneBuilder\n");
                AssetDatabase.Refresh();
            }
        }

        private static void RequireOwner(string assetDir, string label)
        {
            string marker = Path.Combine(ToFullPath(assetDir), OwnerMarkerName);
            if (!File.Exists(marker))
                throw new BuildFailedException(
                    "SceneBuilder: " + label + " root " + assetDir + " is not owned (" + OwnerMarkerName + " missing); refusing to touch unmarked paths");
        }

        private static Shader FindShader(params string[] names)
        {
            foreach (string n in names)
            {
                Shader s = Shader.Find(n);
                if (s != null) return s;
            }
            return null;
        }

        private static bool IsFinite(float value)
        {
            return !float.IsNaN(value) && !float.IsInfinity(value);
        }

        private static void NormalizeScale(GameObject go)
        {
            var renderers = go.GetComponentsInChildren<Renderer>(true);
            if (renderers.Length == 0) return;
            var bounds = renderers[0].bounds;
            foreach (Renderer r in renderers) bounds.Encapsulate(r.bounds);
            float longest = Mathf.Max(bounds.size.x, Mathf.Max(bounds.size.y, bounds.size.z));
            if (longest > 0.0001f)
                go.transform.localScale *= 2f / longest;
        }

        // `unity build -o <path> --target <t>` forwards these as -buildOutput / -buildTarget.
        private static string ReadOutputPath()
        {
            string[] args = Environment.GetCommandLineArgs();
            for (int i = 0; i < args.Length - 1; i++)
                if (args[i] == "-buildOutput" && !string.IsNullOrEmpty(args[i + 1]))
                    return args[i + 1];
            return null;
        }

        private static BuildTarget BuildTargetFromArgs()
        {
            string[] args = Environment.GetCommandLineArgs();
            for (int i = 0; i < args.Length - 1; i++)
                if (args[i] == "-buildTarget" && Enum.TryParse(args[i + 1], true, out BuildTarget target))
                    return target;
            return EditorUserBuildSettings.activeBuildTarget;
        }

        private static string ToAssetPath(string filesystemPath)
        {
            string full = Path.GetFullPath(filesystemPath);
            string rel = full.Substring(Path.GetFullPath(Application.dataPath).Length + 1);
            return "Assets/" + rel.Replace('\\', '/');
        }

        private static string ToFullPath(string assetPath)
        {
            string rel = assetPath.StartsWith("Assets/") ? assetPath.Substring("Assets/".Length) : assetPath;
            return Path.Combine(Application.dataPath, rel.Replace('/', Path.DirectorySeparatorChar));
        }
    }
}
#endif
