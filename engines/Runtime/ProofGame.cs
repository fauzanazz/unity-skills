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
    ///   * exposes a Pipeline proof action (proof_action) that visibly changes the world
    ///     (colour + rotation) so the Development proof driver can prove a timed
    ///     action changed observable state;
    ///   * keeps the old UnityBridge state seam available for direct bridge consumers.
    ///
    /// Development-only control and capture code is compiled under
    /// DEVELOPMENT_BUILD || UNITY_EDITOR.
    /// </summary>
    public class ProofGame : MonoBehaviour
    {
        public const string ProofActionName = "proof_action";

        private static ProofGame _instance;
        private Vector3 _startPos;
        private float _phase;
        private Renderer _renderer;
#if DEVELOPMENT_BUILD || UNITY_EDITOR
        private const int CaptureFrameCount = 450;
        private string _captureDir;
        private int _captureCount;
        private bool _captureStarted;
        private bool _pipelineActionPressed;
        private float _pipelineActionDeadline;
#endif

        public static ProofGame Instance => _instance;

        private void Awake()
        {
            _instance = this;
        }

        private void Start()
        {
            _startPos = transform.position;
            _renderer = GetComponent<Renderer>();
#if DEVELOPMENT_BUILD || UNITY_EDITOR
            UnityBridge.SetStateProvider(BuildState);
            UnityBridge.ActionChanged += OnActionChanged;
            var argv = Environment.GetCommandLineArgs();
            _captureDir = ReadCaptureDirectory(argv);
            if (!string.IsNullOrEmpty(_captureDir))
            {
                Directory.CreateDirectory(_captureDir);
                Screen.SetResolution(1280, 720, false);
                Time.captureFramerate = 30;
            }
#endif
        }

        private void OnDestroy()
        {
#if DEVELOPMENT_BUILD || UNITY_EDITOR
            UnityBridge.ActionChanged -= OnActionChanged;
#endif
            if (_instance == this) _instance = null;
        }

        private void Update()
        {
            _phase += Time.deltaTime;

            // Continuous motion: the proof loop's capture must show change frame to frame.
            transform.position = _startPos + new Vector3(0f, Mathf.Sin(_phase * 2f) * 0.5f, 0f);

#if DEVELOPMENT_BUILD || UNITY_EDITOR
            if (_pipelineActionPressed && Time.realtimeSinceStartup >= _pipelineActionDeadline)
            {
                _pipelineActionPressed = false;
                OnActionChanged(ProofActionName, false);
            }

            bool pressed = IsProofActionPressed();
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
        public void TriggerPipelineAction(float hold)
        {
            bool wasPressed = IsProofActionPressed();
            _pipelineActionPressed = true;
            _pipelineActionDeadline = Mathf.Max(
                _pipelineActionDeadline,
                Time.realtimeSinceStartup + Mathf.Max(0f, hold));
            if (!wasPressed)
                OnActionChanged(ProofActionName, true);
        }

        public Dictionary<string, object> GetPipelineState()
        {
            return BuildState();
        }

        private static string ReadCaptureDirectory(string[] argv)
        {
            int framesIdx = Array.IndexOf(argv, "--frames-dir");
            if (framesIdx >= 0 && framesIdx + 1 < argv.Length)
                return argv[framesIdx + 1];

            int bridgeIdx = Array.IndexOf(argv, "--bridge");
            return bridgeIdx >= 0 && bridgeIdx + 2 < argv.Length
                ? argv[bridgeIdx + 2]
                : null;
        }

        private bool IsProofActionPressed()
        {
            return _pipelineActionPressed || UnityBridge.IsActionPressed(ProofActionName);
        }

        private void OnActionChanged(string name, bool pressed)
        {
            if (name != ProofActionName) return;
            if (pressed && !_captureStarted && !string.IsNullOrEmpty(_captureDir))
            {
                _captureStarted = true;
                StartCoroutine(CaptureFrames());
            }
            // The visible colour/rotation swap already responds to the edge; logging makes
            // the action seam observable for the proof driver.
            Debug.Log("[ProofGame] action '" + name + "' " + (pressed ? "pressed" : "released"));
        }

        private Dictionary<string, object> BuildState()
        {
            return new Dictionary<string, object>
            {
                { ProofActionName, IsProofActionPressed() },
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
