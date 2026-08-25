#if UNITY_EDITOR || DEVELOPMENT_BUILD
using System.Collections.Generic;
using Unity.Pipeline.Commands;
using UnityEngine;

namespace UnitySkills
{
    /// <summary>
    /// Proof-loop commands exposed through Unity Pipeline's runtime server.
    /// These replace the proof runner's private TCP bridge contract.
    /// </summary>
    public static class ProofPipelineCommands
    {
        [CliCommand("proof_state", "Return the generated proof game's observable state.", MainThreadRequired = true, RuntimeOnly = true, Tags = new[] { "runtime" })]
        public static Dictionary<string, object> State()
        {
            var proof = Object.FindFirstObjectByType<ProofGame>();
            return proof == null
                ? new Dictionary<string, object> { { "error", "ProofGame not found" } }
                : proof.GetPipelineState();
        }

        [CliCommand("proof_action", "Hold the generated proof action for a bounded duration.", MainThreadRequired = true, RuntimeOnly = true, Tags = new[] { "runtime" })]
        public static Dictionary<string, object> Action(
            [CliArg("hold", "Hold duration in seconds (0..10).", Required = false)] float hold = 0.2f)
        {
            var proof = Object.FindFirstObjectByType<ProofGame>();
            if (proof == null)
                return new Dictionary<string, object> { { "error", "ProofGame not found" } };

            proof.TriggerPipelineAction(Mathf.Clamp(hold, 0f, 10f));
            return proof.GetPipelineState();
        }
    }
}
#endif
