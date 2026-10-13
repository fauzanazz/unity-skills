using System;
using System.IO;
using Unity.Pipeline.Commands;

namespace UnitySkills.Harness.Editor
{
    /// <summary>`unity command proof_record --out Proof/&lt;slug&gt; --seconds 5`: starts ProofRecorder.Begin and
    /// returns at once; poll &lt;out&gt;/done.txt (tools/unity-harness/proof.sh does).</summary>
    static class ProofCommands
    {
        [CliCommand("proof_record", "Record Play Mode cameras to <out>/<cam>/%04d.png, done.txt and motion.csv (returns at once; poll done.txt).", Tags = new[] { "capture" })]
        public static string Record(
            [CliArg("out", "Output directory; relative to the project root.", Required = true)] string outDir,
            [CliArg("seconds", "Game seconds to record from now.")] float seconds = 5f,
            [CliArg("cameras", "Comma-separated camera GameObject names; Main = Camera.main, OverviewCam is created when missing.")] string cameras = "Main," + ProofRecorder.OverviewName,
            [CliArg("fps", "Frames per second.")] float fps = 24f,
            [CliArg("width", "Frame width per camera.")] int width = 640,
            [CliArg("height", "Frame height per camera.")] int height = 360,
            [CliArg("realtime", "Wall-clock pacing (audio/lip sync) instead of stepped capture.")] bool realtime = false)
        {
            var names = Array.ConvertAll(cameras.Split(new[] { ',' }, StringSplitOptions.RemoveEmptyEntries), n => n.Trim());
            return ProofRecorder.Begin(Path.GetFullPath(outDir), seconds, fps, width, height, names, realtime);
        }
    }
}