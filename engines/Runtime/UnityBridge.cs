#if DEVELOPMENT_BUILD || UNITY_EDITOR
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Text;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using UnityEngine;
using Debug = UnityEngine.Debug;

namespace UnitySkills
{
    /// <summary>
    /// Development-only loopback JSON-lines command bridge.
    ///
    /// Wire contract (see engines/unity.md and the UNI-300 proof_loop.py driver):
    ///   ping   -> {"ok":true,"frame":<int>}
    ///   state  -> {"ok":true,"state":{...}}
    ///   action -> {"ok":true} with "name" (non-empty string) and optional "hold" (0..10 s)
    ///   <other>-> {"ok":false,"error":"unknown cmd <name>"}
    ///
    /// Rules enforced here (all owned by UNI-200, runtime-validated by UNI-300):
    ///   * compiled/started only under DEVELOPMENT_BUILD || UNITY_EDITOR
    ///   * binds IPAddress.Loopback, default OFF, enabled only with --bridge <1..65535>
    ///   * one JSON command per TCP connection; one concurrent client.
    ///     A second concurrent connection gets {"ok":false,"error":"server busy"} and closes.
    ///   * request capped at 65536 bytes, five-second read deadline, strict JSON parse
    ///     (malformed JSON, duplicate keys, wrong field types -> ok:false, never silence).
    ///   * game state/actions are read and processed on the main thread.
    ///   * a bridge-owned action table holds each action; overlapping holds extend the
    ///     later deadline and every pressed/released edge fires exactly once.
    /// </summary>
    public static class UnityBridge
    {
        public const int MaxRequestBytes = 65536;
        public const int ReadTimeoutMs = 5000;
        public const float MaxHoldSeconds = 10f;
        public const float DefaultHoldSeconds = 0.1f;
        public const string BridgeArg = "--bridge";

        /// <summary>Fired once per action edge: (name, pressed).</summary>
        public static event Action<string, bool> ActionChanged;

        private static readonly Stopwatch _clock = Stopwatch.StartNew();

        private static TcpListener _listener;
        private static readonly List<PendingClient> _pending = new List<PendingClient>();
        private static readonly Dictionary<string, HoldEntry> _holds = new Dictionary<string, HoldEntry>();
        private static Func<Dictionary<string, object>> _stateProvider;
        private static int _boundPort;
        private static bool _activeClient;
        private static string _startReason;

        private sealed class PendingClient
        {
            public TcpClient Client;
            public readonly StringBuilder Buffer = new StringBuilder();
            public readonly double StartedSeconds = _clock.Elapsed.TotalSeconds;
        }

        private sealed class HoldEntry
        {
            public double DeadlineMs;
        }

        /// <summary>True while the bridge is listening.</summary>
        public static bool IsActive => _listener != null;

        /// <summary>The single state-provider registration seam. A game registers a
        /// function that returns the keys added to the `state` reply.</summary>
        public static void SetStateProvider(Func<Dictionary<string, object>> provider)
        {
            _stateProvider = provider;
        }

        /// <summary>True when the named action is currently held (its deadline not yet reached).</summary>
        public static bool IsActionPressed(string name)
        {
            if (string.IsNullOrEmpty(name)) return false;
            return _holds.TryGetValue(name, out var entry)
                && entry.DeadlineMs > _clock.Elapsed.TotalMilliseconds;
        }

        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.SubsystemRegistration)]
        private static void OnSubsystemRegistration()
        {
            // Play-mode / domain reload: throw away every static, so no stale holds,
            // dead sockets, or port leak survive a reload.
            Reset();
        }

        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.AfterSceneLoad)]
        private static void OnAfterSceneLoad()
        {
            StartFromCommandLine();
        }

        /// <summary>Resets all static state and stops the listener. Called on play/domain reload.</summary>
        public static void Reset()
        {
            StopListener();
            _pending.Clear();
            _holds.Clear();
            _stateProvider = null;
            _boundPort = 0;
            _activeClient = false;
            _startReason = null;
        }

        private static void StartFromCommandLine()
        {
            if (_listener != null) return; // already started this session

            string[] args = Environment.GetCommandLineArgs();
            int idx = Array.IndexOf(args, BridgeArg);
            if (idx < 0) return;                       // gate: bind only when asked
            if (idx + 1 >= args.Length)
            {
                Debug.LogWarning("[UnityBridge] " + BridgeArg + " requires a port 1..65535; bridge off");
                return;
            }
            if (!int.TryParse(args[idx + 1], out int port) || port < 1 || port > 65535)
            {
                Debug.LogWarning("[UnityBridge] " + BridgeArg + " given non-port '" + args[idx + 1] + "'; bridge off");
                return;
            }
            Start(port);
        }

        private static void Start(int port)
        {
            try
            {
                _listener = new TcpListener(IPAddress.Loopback, port);
                _listener.Start();
                _boundPort = port;
                _startReason = "loopback";

                var driver = new GameObject("[UnityBridgeDriver]");
                driver.AddComponent<UnityBridgeDriver>();
                UnityEngine.Object.DontDestroyOnLoad(driver);

                Debug.Log("[UnityBridge] listening on 127.0.0.1:" + port);
            }
            catch (Exception e)
            {
                Debug.LogError("[UnityBridge] listen failed on 127.0.0.1:" + port + " — " + e.Message);
                StopListener();
            }
        }

        private static void StopListener()
        {
            try
            {
                _listener?.Stop();
            }
            catch
            {
                // already stopped / socket torn down
            }
            finally
            {
                _listener = null;
            }
        }

        /// <summary>Main-thread pump; invoked every frame by the bridge driver.</summary>
        internal static void Pump()
        {
            if (_listener == null) return;
            AcceptPending();
            ProcessPendingClients();
            ProcessHolds();
        }

        private static void AcceptPending()
        {
            while (_listener.Pending())
            {
                TcpClient client = null;
                try
                {
                    client = _listener.AcceptTcpClient();
                }
                catch
                {
                    return; // listener stopped mid-accept
                }

                if (_activeClient)
                {
                    Refuse(client); // exactly one concurrent client
                }
                else
                {
                    _activeClient = true;
                    _pending.Add(new PendingClient { Client = client });
                }
            }
        }

        private static void Refuse(TcpClient client)
        {
            WriteAndClose(client, "{\"ok\":false,\"error\":\"server busy\"}");
        }

        private static void ProcessPendingClients()
        {
            for (int i = _pending.Count - 1; i >= 0; i--)
            {
                var p = _pending[i];
                bool drop = false;
                try
                {
                    var socket = p.Client.Client;
                    var stream = p.Client.GetStream();

                    // SelectRead + zero available bytes means the peer sent EOF.
                    // Release the single-client slot immediately instead of waiting
                    // for the five-second request deadline.
                    if (socket.Poll(0, SelectMode.SelectRead) && socket.Available == 0)
                    {
                        drop = true;
                    }
                    else if (stream.DataAvailable)
                    {
                        int avail = p.Client.Available;
                        if (avail > 0)
                        {
                            var chunk = new byte[Math.Min(avail, 4096)];
                            int read = stream.Read(chunk, 0, chunk.Length);
                            if (read > 0) p.Buffer.Append(Encoding.UTF8.GetString(chunk, 0, read));
                        }
                    }
                }
                catch
                {
                    drop = true; // peer closed or socket error
                }

                if (!drop && p.Buffer.Length > MaxRequestBytes) drop = true;
                int nl = drop ? -1 : p.Buffer.ToString().IndexOf('\n');
                bool stale = (_clock.Elapsed.TotalSeconds - p.StartedSeconds) > (ReadTimeoutMs / 1000.0);

                if (!drop && nl < 0 && !stale) continue; // keep waiting

                string line = null;
                if (!drop && nl >= 0) line = p.Buffer.ToString().Substring(0, nl).Trim();

                string response;
                if (drop)
                    response = Err(p.Buffer.Length > MaxRequestBytes ? "oversize" : "request error");
                else if (line == null)
                    response = Err("request timeout");
                else
                    response = Handle(line);

                WriteAndClose(p.Client, response);
                _pending.RemoveAt(i);
                _activeClient = false;
            }
        }

        private static void ProcessHolds()
        {
            if (_holds.Count == 0) return;
            double nowMs = _clock.Elapsed.TotalMilliseconds;

            List<string> expired = null;
            foreach (var kv in _holds)
            {
                if (kv.Value.DeadlineMs <= nowMs)
                {
                    (expired ?? (expired = new List<string>())).Add(kv.Key);
                }
            }

            if (expired == null) return;
            foreach (string name in expired)
            {
                _holds.Remove(name);
                Debug.Log("[UnityBridge] action '" + name + "' released");
                ActionChanged?.Invoke(name, false); // ended edge, once
            }
        }

        private static string Handle(string line)
        {
            if (string.IsNullOrWhiteSpace(line)) return Err("malformed request");

            try
            {
                JsonLoadSettings settings = new JsonLoadSettings
                {
                    DuplicatePropertyNameHandling = DuplicatePropertyNameHandling.Error,
                };

                JObject obj;
                using (var sr = new StringReader(line))
                using (var reader = new JsonTextReader(sr))
                {
                    obj = JObject.Load(reader, settings);
                }

                if (obj == null) return Err("malformed request");
                if (!(obj["cmd"] is JValue cmd) || cmd.Type != JTokenType.String)
                    return Err("malformed request");

                switch (cmd.Value<string>())
                {
                    case "ping":
                        return Ok(new JObject { ["frame"] = Time.frameCount });
                    case "state":
                        return Ok(new JObject { ["state"] = BuildState() });
                    case "action":
                        return HandleAction(obj);
                    default:
                        return Err("unknown cmd " + cmd.Value<string>());
                }
            }
            catch (JsonException)
            {
                return Err("malformed request");
            }
            catch (Exception e)
            {
                return Err("internal: " + e.GetType().Name);
            }
        }

        private static string HandleAction(JObject obj)
        {
            if (!(obj["name"] is JValue name) || name.Type != JTokenType.String)
                return Err("action needs a non-empty string name");
            string actionName = name.Value<string>();
            if (string.IsNullOrEmpty(actionName)) return Err("action needs a non-empty string name");

            float hold = DefaultHoldSeconds;
            if (obj["hold"] is JValue holdValue)
            {
                if (holdValue.Type != JTokenType.Float && holdValue.Type != JTokenType.Integer)
                    return Err("hold must be a number");
                hold = Convert.ToSingle(holdValue.Value<float>());
            }
            hold = Mathf.Clamp(hold, 0f, MaxHoldSeconds); // 0..10s ceiling

            double nowMs = _clock.Elapsed.TotalMilliseconds;
            double deadline = nowMs + hold * 1000.0;

            if (IsActionPressed(actionName))
            {
                // overlapping hold: extend the later deadline (press edge already fired once)
                _holds[actionName].DeadlineMs = Math.Max(_holds[actionName].DeadlineMs, deadline);
            }
            else
            {
                _holds[actionName] = new HoldEntry { DeadlineMs = deadline };
                Debug.Log("[UnityBridge] action '" + actionName + "' pressed hold=" + hold.ToString("0.###") + "s");
                ActionChanged?.Invoke(actionName, true); // started edge, once
            }

            return Ok(new JObject());
        }

        private static JObject BuildState()
        {
            var state = new JObject
            {
                ["frame"] = Time.frameCount,
                ["time"] = Time.time,
                ["uptime_ms"] = (long)_clock.Elapsed.TotalMilliseconds,
                ["fps"] = Mathf.RoundToInt(1f / Mathf.Max(Time.unscaledDeltaTime, 1e-6f)),
                ["paused"] = Time.timeScale <= 0f,
                ["held_actions"] = _holds.Count,
            };

            if (_stateProvider != null)
            {
                var custom = _stateProvider();
                if (custom != null)
                {
                    foreach (var kv in custom)
                    {
                        state[kv.Key] = kv.Value is JToken token ? token : JToken.FromObject(kv.Value);
                    }
                }
            }
            return state;
        }

        private static string Ok(JObject fields)
        {
            fields["ok"] = true;
            return fields.ToString(Formatting.None);
        }

        private static string Err(string reason)
        {
            var o = new JObject { ["ok"] = false, ["error"] = reason };
            return o.ToString(Formatting.None);
        }

        private static void WriteAndClose(TcpClient client, string response)
        {
            try
            {
                var bytes = Encoding.UTF8.GetBytes(response + "\n");
                client.GetStream().Write(bytes, 0, bytes.Length);
            }
            catch
            {
                // no reader yet / immediately closed
            }
            finally
            {
                client.Close();
            }
        }
    }
    public sealed class UnityBridgeDriver : MonoBehaviour
    {
        private void Update()
        {
            UnityBridge.Pump();
        }
    }
}
#endif
