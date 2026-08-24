using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using UnityEngine;

namespace UnitySkills
{
    /// <summary>
    /// Minimal proof-of-loop game: the smallest scene that proves the Unity build/run/
    /// control/capture loop actually runs.
    ///
    /// The generated scene (built by UnitySkills.Editor.SceneBuilder) carries this
    /// component on a primitive. It:
    ///   * moves continuously, so captured frames cannot be mistaken for a static image;
    ///   * exposes a bridge-owned action (proof_action) that visibly changes the world
    ///     (colour + rotation) so the Development proof driver can prove that a timed
    ///     action changed observable state;
    ///   * registers the single bridge state provider, so `state` reports the action and
    ///     the motion phase.
    ///
    /// Bridge references are compiled only in Development builds or the Editor, matching
    /// the DEVELOPMENT_BUILD || UNITY_EDITOR guard on UnityBridge itself.
    /// </summary>
    public class ProofGame : MonoBehaviour
    {
        public const string ProofActionName = "proof_action";

        private Vector3 _startPos;
        private float _phase;
        private Renderer _renderer;
#if DEVELOPMENT_BUILD || UNITY_EDITOR
        private const int CaptureFrameCount = 450;
        private string _captureDir;
        private int _captureCount;
        private bool _captureStarted;
#endif

        private void Start()
        {
            _startPos = transform.position;
            _renderer = GetComponent<Renderer>();
#if DEVELOPMENT_BUILD || UNITY_EDITOR
            UnityBridge.SetStateProvider(BuildState);
            UnityBridge.ActionChanged += OnActionChanged;
            var argv = Environment.GetCommandLineArgs();
            int bridgeIdx = Array.IndexOf(argv, "--bridge");
            if (bridgeIdx >= 0 && bridgeIdx + 2 < argv.Length)
            {
                _captureDir = argv[bridgeIdx + 2];
                if (!string.IsNullOrEmpty(_captureDir))
                {
                    Directory.CreateDirectory(_captureDir);
                    Screen.SetResolution(1280, 720, false);
                    Time.captureFramerate = 30;
                }
            }
#endif
        }

        private void OnDestroy()
        {
#if DEVELOPMENT_BUILD || UNITY_EDITOR
            UnityBridge.ActionChanged -= OnActionChanged;
#endif
        }

        private void Update()
        {
            _phase += Time.deltaTime;

            // Continuous motion: the proof loop's capture must show change frame to frame.
            transform.position = _startPos + new Vector3(0f, Mathf.Sin(_phase * 2f) * 0.5f, 0f);

#if DEVELOPMENT_BUILD || UNITY_EDITOR
            bool pressed = UnityBridge.IsActionPressed(ProofActionName);
            if (pressed)
            {
                transform.Rotate(0f, 180f * Time.deltaTime, 0f);
            }
            if (_renderer != null)
            {
                var c = pressed ? Color.magenta : Color.cyan;
                _renderer.material.color = c; // a held action is visible in any single frame
            }
#endif
        }

#if DEVELOPMENT_BUILD || UNITY_EDITOR
        private void OnActionChanged(string name, bool pressed)
        {
            if (name != ProofActionName) return;
            if (pressed && !_captureStarted && !string.IsNullOrEmpty(_captureDir))
            {
                _captureStarted = true;
                StartCoroutine(CaptureFrames());
            }
            // The visible colour/rotation swap already responds to the edge; logging makes
            // the ActionChanged seam observable for the proof driver.
            Debug.Log("[ProofGame] action '" + name + "' " + (pressed ? "pressed" : "released"));
        }

        private Dictionary<string, object> BuildState()
        {
            return new Dictionary<string, object>
            {
                { ProofActionName, UnityBridge.IsActionPressed(ProofActionName) },
                { "phase", _phase },
                { "position", transform.position.ToString("F2") },
            };
        }

        private System.Collections.IEnumerator CaptureFrames()
        {
            while (_captureCount < CaptureFrameCount)
            {
                yield return new WaitForEndOfFrame();
                Texture2D shot = ScreenCapture.CaptureScreenshotAsTexture();
                if (shot != null)
                {
                    byte[] png = shot.EncodeToPNG();
                    File.WriteAllBytes(Path.Combine(_captureDir, "frame" + _captureCount.ToString("D6") + ".png"), png);
                    Destroy(shot);
                    _captureCount++;
                }
            }
            Application.Quit();
        }
#endif
    }
}
