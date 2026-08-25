using UnityEngine;

namespace UnitySkills
{
    /// <summary>
    /// Starts Unity Pipeline's authenticated runtime server in Development builds.
    /// The component remains inert in release builds.
    /// </summary>
    public sealed class ProofPipelineBootstrap : MonoBehaviour
    {
        private void Awake()
        {
#if UNITY_EDITOR || DEVELOPMENT_BUILD
            if (FindFirstObjectByType<Unity.Pipeline.RuntimePipelineManager>() != null)
                return;

            var serverObject = new GameObject("[UnityPipelineRuntime]");
            var manager = serverObject.AddComponent<Unity.Pipeline.RuntimePipelineManager>();
            manager.enableInBuilds = true;
            manager.autoStart = true;
            manager.port = 0;
            DontDestroyOnLoad(serverObject);
#endif
        }
    }
}
