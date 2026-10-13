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
            // Pipeline 0.7+: the runtime server boots itself before scene load when
            // RuntimePipelineConfig.enableInBuilds is on (SceneBuilder turns it on). Idempotent.
            Unity.Pipeline.RuntimePipelineBootstrap.Bootstrap();
#endif
        }
    }
}
