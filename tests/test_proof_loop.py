#!/usr/bin/env python3
"""Focused stdlib-unittest coverage for scripts/proof_loop.py (UNI-300).

Every subprocess/socket interaction is mocked so NO real Unity, ffmpeg,
paid-asset generator, or proof loop runs. Exercises init rejection, command
timeout kill-by-PID, packages lock refusal, install-source lock/collision
refusal and --refresh restore, probe expect/refuse, cleanup path rejection +
stop-only-recorded + write-result-before-marker, and release-session
start/status/stop guard + overlap proof.
"""

import argparse
import json
import signal
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

TESTS_DIR = Path(__file__).resolve().parent
SCRIPTS_DIR = TESTS_DIR.parent / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import proof_loop as pl  # noqa: E402


def ns(**kw):
    return argparse.Namespace(**kw)


def make_png(path, w=1280, h=720, tag=0):
    """Write a minimal PNG header claiming w x h (body not decoded)."""
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n")
        f.write(struct.pack(">I", 13))
        f.write(b"IHDR")
        f.write(struct.pack(">II", w, h))
        f.write(b"\x08\x02\x00\x00\x00")
        f.write(struct.pack(">I", tag))  # varied so frames differ


def make_frames(dir_path, count=450, w=1280, h=720, vary=True):
    dir_path = Path(dir_path)
    dir_path.mkdir(parents=True, exist_ok=True)
    for i in range(count):
        make_png(dir_path / ("frame%06d.png" % i), w, h, i if vary else 0)


def make_host_layout(target, host):
    """Mirror publish.sh with the default layers (proof-loop, harness)."""
    cfg = pl.HOSTS[host]
    target = Path(target)
    target.mkdir(parents=True, exist_ok=True)
    (target / "unity.md").write_text("# unity guide\n")
    manifest = target / cfg["manifest"]
    if not manifest.exists():  # seeded once, never managed
        manifest.write_text("# manifest\n")
    skill_dir = target / cfg["skills_dir"] / "asset-gen"
    skill_dir.mkdir(parents=True, exist_ok=True)
    (skill_dir / "SKILL.md").write_text("# asset-gen skill\n")
    sr = target / ".unity-skills" / "source"
    (sr / "Runtime").mkdir(parents=True, exist_ok=True)
    (sr / "Runtime" / "Pipeline").mkdir(parents=True, exist_ok=True)
    (sr / "Editor").mkdir(parents=True, exist_ok=True)
    (sr / "Runtime" / "UnityBridge.cs").write_text("// bridge\n")
    (sr / "Runtime" / "UnityBridge.asmdef").write_text('{"name":"UnityBridge"}\n')
    (sr / "Runtime" / "Pipeline" / "ProofPipelineBootstrap.cs").write_text("// pipeline bootstrap\n")
    (sr / "Runtime" / "Pipeline" / "ProofPipelineCommands.cs").write_text("// pipeline commands\n")
    (sr / "Runtime" / "ProofGame.cs").write_text("// proof\n")
    (sr / "Runtime" / "Pipeline" / "UnitySkills.Pipeline.asmdef").write_text('{"name":"UnitySkills.Pipeline"}\n')
    (sr / "Editor" / "SceneBuilder.cs").write_text("// builder\n")
    (sr / "Editor" / "UnitySkills.Editor.asmdef").write_text('{"name":"UnitySkills.Editor"}\n')
    harness = [
        target / cfg["skills_dir"] / "unity-video-proof" / "SKILL.md",
        target / "tools" / "unity-harness" / "unity-watchdog.sh",
        target / "tools" / "unity-harness" / "proof" / "motion_check.py",
        target / "tools" / "unity-harness" / "proof.sh",
        sr / "Editor" / "Harness" / "ProofRecorder.cs",
    ]
    if host == "omp":
        harness += [target / ".omp" / "rules" / "unity-harness.md", target / ".omp" / "rules" / "unity-coordinator.md"]
        harness += [target / ".omp" / "agents" / ("%s.md" % n) for n in pl.HARNESS_ROSTER]
    for p in harness:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("# %s\n" % p.name)
    managed = {}
    cands = [
        target / "unity.md",
        skill_dir / "SKILL.md",
        sr / "Runtime" / "UnityBridge.cs",
        sr / "Runtime" / "UnityBridge.asmdef",
        sr / "Runtime" / "Pipeline" / "ProofPipelineBootstrap.cs",
        sr / "Runtime" / "Pipeline" / "ProofPipelineCommands.cs",
        sr / "Runtime" / "ProofGame.cs",
        sr / "Runtime" / "Pipeline" / "UnitySkills.Pipeline.asmdef",
        sr / "Editor" / "SceneBuilder.cs",
        sr / "Editor" / "UnitySkills.Editor.asmdef",
    ] + harness
    for p in cands:
        managed[str(p.relative_to(target))] = pl.sha256_file(p)
    pl._write_json(
        target / ".unity-skills-publish.json",
        {
            "version": 1,
            "host": host,
            "engine": "unity",
            "layers": ["proof-loop", "harness"],
            "runtime_asset_dir": "Assets/Game/GameAssets",
            "managed": managed,
        },
    )


def fake_publish_run(argv, timeout, log_path, cwd=None, label="command"):
    Path(log_path).write_text("ok")
    agent = argv[argv.index("--agent") + 1]
    out = argv[argv.index("--out") + 1]
    make_host_layout(Path(out), agent)
    return {
        "argv": list(argv),
        "timeout": timeout,
        "log": str(log_path),
        "pid": 1,
        "exit": 0,
        "timed_out": False,
        "duration": 0.1,
    }


class TestInit(unittest.TestCase):
    def test_reject_empty_runroot(self):
        self.assertEqual(pl.cmd_init(ns(timeout=10, run_root="", project="/tmp/x/proj"), ["init"]), 2)

    def test_reject_root_runroot(self):
        self.assertEqual(pl.cmd_init(ns(timeout=10, run_root="/", project="/tmp/x/proj"), ["init"]), 2)

    def test_reject_source_repo_runroot(self):
        self.assertEqual(pl.cmd_init(ns(timeout=10, run_root=str(pl.SOURCE_REPO_ROOT), project="/tmp/x/proj"), ["init"]), 2)

    def test_reject_project_equals_runroot(self):
        with tempfile.TemporaryDirectory() as fd:
            self.assertEqual(pl.cmd_init(ns(timeout=10, run_root=fd, project=fd), ["init"]), 2)

    def test_reject_project_outside_runroot(self):
        with tempfile.TemporaryDirectory() as fd:
            outside = str(Path(fd).parent / "outside-project")
            self.assertEqual(pl.cmd_init(ns(timeout=10, run_root=fd, project=outside), ["init"]), 2)

    def test_reject_project_is_root(self):
        self.assertEqual(pl.cmd_init(ns(timeout=10, run_root="/tmp/x", project="/"), ["init"]), 2)

    def test_reject_project_is_source_repo(self):
        self.assertEqual(pl.cmd_init(ns(timeout=10, run_root="/tmp/x", project=str(pl.SOURCE_REPO_ROOT)), ["init"]), 2)

    def test_init_success_marks_root(self):
        with tempfile.TemporaryDirectory() as fd:
            root = Path(fd) / "runroot"
            proj = root / "proj"
            code = pl.cmd_init(ns(timeout=10, run_root=str(root), project=str(proj)), ["init"])
            self.assertEqual(code, 0)
            self.assertTrue((root / pl.MARKER_NAME).exists())
            self.assertTrue((root / "environment.txt").exists())
            self.assertTrue((root / "init.json").exists())
            env = (root / "environment.txt").read_text()
            self.assertIn("UNITY_PROJECT=%s" % proj.resolve(), env)


class TestPidAlive(unittest.TestCase):
    def test_not_our_child_alive(self):
        with mock.patch("proof_loop.os.waitpid", side_effect=ChildProcessError()):
            with mock.patch("proof_loop.os.kill", return_value=None):
                self.assertTrue(pl._pid_alive(123))

    def test_not_our_child_dead(self):
        with mock.patch("proof_loop.os.waitpid", side_effect=ChildProcessError()):
            with mock.patch("proof_loop.os.kill", side_effect=ProcessLookupError()):
                self.assertFalse(pl._pid_alive(123))

    def test_our_child_running(self):
        with mock.patch("proof_loop.os.waitpid", return_value=(0, 0)):
            self.assertTrue(pl._pid_alive(123))

    def test_our_child_exited(self):
        with mock.patch("proof_loop.os.waitpid", return_value=(123, 0)):
            self.assertFalse(pl._pid_alive(123))


class TestCommand(unittest.TestCase):
    class _FakeProc:
        def __init__(self, pid=999):
            self.pid = pid

        def wait(self, timeout=None):
            raise subprocess.TimeoutExpired("cmd", timeout)

    def test_timeout_kills_by_recorded_pid_not_name(self):
        killed = []

        def spy_killpg(pgid, sig):
            killed.append((pgid, sig))
            if sig == 0:
                raise ProcessLookupError()

        with mock.patch("proof_loop.subprocess.Popen", return_value=self._FakeProc(pid=999)) as popen:
            with mock.patch("proof_loop.os.killpg", side_effect=spy_killpg):
                with tempfile.TemporaryDirectory() as fd:
                    log = str(Path(fd) / "x.log")
                    args = ns(timeout=2, log=log, cwd=None, argv=["--", "python3", "-c", "import time; time.sleep(30)"])
                    code = pl.cmd_command(args, ["command"])
        self.assertEqual(code, 124)
        # spawned argv is the child command, not a name-kill target
        self.assertEqual(popen.call_args[0][0], ["python3", "-c", "import time; time.sleep(30)"])
        self.assertEqual(popen.call_args[1]["start_new_session"], True)
        self.assertTrue(killed)
        # every group kill uses an int PID (recorded child), never a name
        self.assertTrue(all(isinstance(p, int) for p, s in killed))
        self.assertTrue(all(p == 999 for p, s in killed))

    def test_empty_argv_after_separator_rejected(self):
        args = ns(timeout=2, log="/tmp/x.log", cwd=None, argv=["--"])
        self.assertEqual(pl.cmd_command(args, ["command"]), 2)


class TestPackages(unittest.TestCase):
    def test_refuses_missing_lock(self):
        with tempfile.TemporaryDirectory() as fd:
            proj = Path(fd)
            (proj / "Packages").mkdir(parents=True)
            (proj / "Packages" / "manifest.json").write_text(json.dumps({"dependencies": {}}))

            def fake_run(argv, timeout, log_path, cwd=None, label="command"):
                return {"argv": list(argv), "timeout": timeout, "log": str(log_path), "pid": 1, "exit": 0, "timed_out": False, "duration": 0.1}

            with mock.patch("proof_loop.run_bounded", side_effect=fake_run):
                args = ns(timeout=300, unity_cli="unity", project=str(proj), package=["com.unity.cloud.gltfast@2.0.0"], receipt=str(Path(fd) / "r.json"))
                code = pl.cmd_packages(args, ["packages"])
        self.assertEqual(code, 2)

    def test_happy_path_writes_receipt_and_lock(self):
        with tempfile.TemporaryDirectory() as fd:
            proj = Path(fd)
            (proj / "Packages").mkdir(parents=True)
            manifest = proj / "Packages" / "manifest.json"
            manifest.write_text(json.dumps({"dependencies": {}}))
            (proj / "Packages" / "packages-lock.json").write_text(json.dumps({"dependencies": {"a": "1"}}))

            def fake_run(argv, timeout, log_path, cwd=None, label="command"):
                Path(log_path).write_text("ok")
                return {"argv": list(argv), "timeout": timeout, "log": str(log_path), "pid": 1, "exit": 0, "timed_out": False, "duration": 0.1}

            receipt = Path(fd) / "pkg.json"
            with mock.patch("proof_loop.run_bounded", side_effect=fake_run):
                args = ns(timeout=300, unity_cli="unity", project=str(proj), package=["com.unity.cloud.gltfast@2.0.0", "com.unity.nuget.newtonsoft-json@3.2.1"], receipt=str(receipt))
                code = pl.cmd_packages(args, ["packages"])
            self.assertEqual(code, 0)
            m = json.loads(manifest.read_text())
            self.assertIn("com.unity.cloud.gltfast", m["dependencies"])
            self.assertIn("com.unity.nuget.newtonsoft-json", m["dependencies"])
            data = json.loads(receipt.read_text())
            self.assertEqual(data["exit"], 0)
            self.assertGreater(data["lock_entries"], 0)
    def test_run_argv_excludes_reserved_flags(self):
        """unity run argv must not forward -batchmode/-quit after -- (CLI rejects them)."""
        with tempfile.TemporaryDirectory() as fd:
            proj = Path(fd)
            (proj / "Packages").mkdir(parents=True)
            (proj / "Packages" / "manifest.json").write_text(json.dumps({"dependencies": {}}))
            (proj / "Packages" / "packages-lock.json").write_text(json.dumps({"dependencies": {"a": "1"}}))
            captured = {}

            def fake_run(argv, timeout, log_path, cwd=None, label="command"):
                Path(log_path).write_text("ok")
                captured[label] = list(argv)
                return {"argv": list(argv), "timeout": timeout, "log": str(log_path), "pid": 1, "exit": 0, "timed_out": False, "duration": 0.1}

            with mock.patch("proof_loop.run_bounded", side_effect=fake_run):
                args = ns(timeout=300, unity_cli="unity", project=str(proj), package=["com.unity.cloud.gltfast@2.0.0"], receipt=str(Path(fd) / "r.json"))
                code = pl.cmd_packages(args, ["packages"])
            self.assertEqual(code, 0)
            rargv = captured["packages-resolve"]
            self.assertNotIn("-batchmode", rargv)
            self.assertNotIn("-quit", rargv)
            self.assertNotIn("--", rargv)
            self.assertEqual(rargv[-2:], ["run", str(proj.resolve())])


class TestInstallSource(unittest.TestCase):
    def _proj(self, fd, with_lock=True):
        proj = Path(fd)
        (proj / "Packages").mkdir(parents=True)
        if with_lock:
            (proj / "Packages" / "packages-lock.json").write_text('{"dependencies":{}}')
        return proj

    def _staged(self, fd, extra=None):
        staged = Path(fd) / "staged"
        (staged / "Runtime").mkdir(parents=True)
        (staged / "Editor").mkdir(parents=True)
        (staged / "Runtime" / "UnityBridge.cs").write_text("// bridge\n")
        (staged / "Editor" / "SceneBuilder.cs").write_text("// builder\n")
        if extra:
            (staged / extra).write_text("x")
        return staged

    def _args(self, **kw):
        base = dict(timeout=30, staged="", project="", require_lock="", receipt="", refresh=False, unity_cli=None, prior_receipt=None, audit=None)
        base.update(kw)
        return ns(**base)

    def test_refuse_missing_lock(self):
        with tempfile.TemporaryDirectory() as fd:
            proj = self._proj(fd, with_lock=False)
            staged = self._staged(fd)
            args = self._args(staged=str(staged), project=str(proj), require_lock=str(proj / "Packages" / "packages-lock.json"), receipt=str(Path(fd) / "r.json"))
            self.assertEqual(pl.cmd_install_source(args, ["install-source"]), 2)

    def test_refuse_destination_collision(self):
        with tempfile.TemporaryDirectory() as fd:
            proj = self._proj(fd)
            staged = self._staged(fd)
            (proj / "Assets" / "UnitySkills").mkdir(parents=True)
            args = self._args(staged=str(staged), project=str(proj), require_lock=str(proj / "Packages" / "packages-lock.json"), receipt=str(Path(fd) / "r.json"))
            self.assertEqual(pl.cmd_install_source(args, ["install-source"]), 2)

    def test_refuse_extra_staged_file(self):
        with tempfile.TemporaryDirectory() as fd:
            proj = self._proj(fd)
            staged = self._staged(fd, extra="undeclared.txt")
            args = self._args(staged=str(staged), project=str(proj), require_lock=str(proj / "Packages" / "packages-lock.json"), receipt=str(Path(fd) / "r.json"))
            self.assertEqual(pl.cmd_install_source(args, ["install-source"]), 2)

    def test_initial_install_success(self):
        with tempfile.TemporaryDirectory() as fd:
            proj = self._proj(fd)
            staged = self._staged(fd)
            receipt = Path(fd) / "src.json"
            args = self._args(staged=str(staged), project=str(proj), require_lock=str(proj / "Packages" / "packages-lock.json"), receipt=str(receipt))
            code = pl.cmd_install_source(args, ["install-source"])
            self.assertEqual(code, 0)
            dest = proj / "Assets" / "UnitySkills"
            self.assertTrue((dest / "Runtime" / "UnityBridge.cs").exists())
            self.assertTrue((dest / ".unity-skills-owner").exists())
            data = json.loads(receipt.read_text())
            self.assertIn("Assets/UnitySkills/Runtime/UnityBridge.cs", data["managed"])

    def test_refresh_failure_restores_prior_tree(self):
        with tempfile.TemporaryDirectory() as fd:
            proj = self._proj(fd)
            dest = proj / "Assets" / "UnitySkills"
            (dest / "Runtime").mkdir(parents=True)
            (dest / "Runtime" / "UnityBridge.cs").write_text("OLD")
            pl._write_owner_marker(dest)
            staged = self._staged(fd)
            prior = {
                "lock": {"sha256": pl.sha256_file(proj / "Packages" / "packages-lock.json")},
                "managed": {
                    "Assets/UnitySkills/Runtime/UnityBridge.cs": pl.sha256_file(dest / "Runtime" / "UnityBridge.cs"),
                    "Assets/UnitySkills/.unity-skills-owner": pl.sha256_file(dest / ".unity-skills-owner"),
                },
                "unmanaged": {},
            }
            prior_path = Path(fd) / "prior.json"
            pl._write_json(prior_path, prior)

            def fake_run(argv, timeout, log_path, cwd=None, label="command"):
                return {"argv": list(argv), "timeout": timeout, "log": str(log_path), "pid": 1, "exit": 1, "timed_out": False, "duration": 0.1}

            with mock.patch("proof_loop.run_bounded", side_effect=fake_run):
                args = self._args(timeout=300, staged=str(staged), project=str(proj), require_lock=str(proj / "Packages" / "packages-lock.json"), receipt=str(Path(fd) / "src-install.json"), refresh=True, unity_cli="unity", prior_receipt=str(prior_path), audit=str(Path(fd) / "audit.json"))
                code = pl.cmd_install_source(args, ["install-source"])
            self.assertEqual(code, 1)
            self.assertEqual((dest / "Runtime" / "UnityBridge.cs").read_text(), "OLD")
    def test_import_argv_excludes_reserved_flags(self):
        """unity run argv for import/compile must not forward -batchmode/-quit after --."""
        with tempfile.TemporaryDirectory() as fd:
            proj = self._proj(fd)
            dest = proj / "Assets" / "UnitySkills"
            (dest / "Runtime").mkdir(parents=True)
            (dest / "Runtime" / "UnityBridge.cs").write_text("OLD")
            pl._write_owner_marker(dest)
            staged = self._staged(fd)
            prior = {
                "lock": {"sha256": pl.sha256_file(proj / "Packages" / "packages-lock.json")},
                "managed": {
                    "Assets/UnitySkills/Runtime/UnityBridge.cs": pl.sha256_file(dest / "Runtime" / "UnityBridge.cs"),
                    "Assets/UnitySkills/.unity-skills-owner": pl.sha256_file(dest / ".unity-skills-owner"),
                },
                "unmanaged": {},
            }
            prior_path = Path(fd) / "prior.json"
            pl._write_json(prior_path, prior)
            captured = {}

            def fake_run(argv, timeout, log_path, cwd=None, label="command"):
                captured[label] = list(argv)
                return {"argv": list(argv), "timeout": timeout, "log": str(log_path), "pid": 1, "exit": 0, "timed_out": False, "duration": 0.1}

            with mock.patch("proof_loop.run_bounded", side_effect=fake_run):
                args = self._args(timeout=300, staged=str(staged), project=str(proj), require_lock=str(proj / "Packages" / "packages-lock.json"), receipt=str(Path(fd) / "src-install.json"), refresh=True, unity_cli="unity", prior_receipt=str(prior_path), audit=str(Path(fd) / "audit.json"))
                code = pl.cmd_install_source(args, ["install-source"])
            self.assertEqual(code, 0)
            iargv = captured["install-source-import"]
            self.assertNotIn("-batchmode", iargv)
            self.assertNotIn("-quit", iargv)
            self.assertNotIn("--", iargv)
            self.assertEqual(iargv[-2:], ["run", str(proj.resolve())])


class TestProbe(unittest.TestCase):
    class _FakeSock:
        def __init__(self, reply):
            self.reply = reply

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def sendall(self, b):
            pass

        def settimeout(self, t):
            pass

        def recv(self, n):
            return (json.dumps(self.reply) + "\n").encode()

    def test_expect_refused_success(self):
        with mock.patch("proof_loop.socket.create_connection", side_effect=ConnectionRefusedError("refused")):
            args = ns(timeout=5, host="127.0.0.1", port=9080, expect_refused=True, require_live_receipt=None, receipt=None)
            self.assertEqual(pl.cmd_probe(args, ["probe"]), 0)

    def test_expect_refused_but_accepted_fails(self):
        with mock.patch("proof_loop.socket.create_connection", return_value=self._FakeSock({"ok": True})):
            args = ns(timeout=5, host="127.0.0.1", port=9080, expect_refused=True, require_live_receipt=None, receipt=None)
            self.assertEqual(pl.cmd_probe(args, ["probe"]), 2)

    def test_expect_accept_ping_ok(self):
        with mock.patch("proof_loop.socket.create_connection", return_value=self._FakeSock({"ok": True, "frame": 1})):
            args = ns(timeout=5, host="127.0.0.1", port=9080, expect_refused=False, require_live_receipt=None, receipt=None)
            self.assertEqual(pl.cmd_probe(args, ["probe"]), 0)

    def test_require_live_receipt_dead_pid_fails(self):
        with tempfile.TemporaryDirectory() as fd:
            live = Path(fd) / "live.json"
            pl._write_json(live, {"pid": 123, "started_at": 1})
            with mock.patch("proof_loop._pid_alive", return_value=False):
                args = ns(timeout=5, host="127.0.0.1", port=9080, expect_refused=True, require_live_receipt=str(live), receipt=None)
                self.assertEqual(pl.cmd_probe(args, ["probe"]), 2)
    def test_pipeline_runtime_refused_success(self):
        def fake_run(argv, timeout, log_path, cwd=None, label="command"):
            Path(log_path).write_text(json.dumps({
                "success": False,
                "errors": [{
                    "code": "COMMAND_FAILED",
                    "message": "No Pipeline runtime instance found at: /path/release.app",
                }],
            }))
            return _ok_run(argv=list(argv), log=str(log_path), exit=6)

        with tempfile.TemporaryDirectory() as fd:
            receipt = Path(fd) / "probe.json"
            args = ns(
                timeout=5,
                unity_cli="unity",
                runtime_path="/path/release.app",
                host=None,
                port=None,
                expect_refused=True,
                require_live_receipt=None,
                receipt=str(receipt),
            )
            with mock.patch("proof_loop.run_bounded", side_effect=fake_run):
                self.assertEqual(pl.cmd_probe(args, ["probe"]), 0)
            data = json.loads(receipt.read_text())
            self.assertEqual(data["transport"], "unity-command")
            self.assertEqual(data["result"], "refused")

    def test_pipeline_runtime_accept_success(self):
        def fake_run(argv, timeout, log_path, cwd=None, label="command"):
            Path(log_path).write_text(json.dumps({
                "success": True,
                "data": {"success": True, "result": {"status": "ready"}},
                "errors": [],
            }))
            return _ok_run(argv=list(argv), log=str(log_path))

        args = ns(
            timeout=5,
            unity_cli="unity",
            runtime_path="/path/dev.app",
            host=None,
            port=None,
            expect_refused=False,
            require_live_receipt=None,
            receipt=None,
        )
        with mock.patch("proof_loop.run_bounded", side_effect=fake_run) as run:
            self.assertEqual(pl.cmd_probe(args, ["probe"]), 0)
        self.assertEqual(run.call_args.args[0][-1], "runtime_status")


class TestCleanup(unittest.TestCase):
    def test_reject_root(self):
        self.assertEqual(pl.cmd_cleanup(ns(timeout=50, run_root="/"), ["cleanup"]), 2)

    def test_reject_source_repo(self):
        self.assertEqual(pl.cmd_cleanup(ns(timeout=50, run_root=str(pl.SOURCE_REPO_ROOT)), ["cleanup"]), 2)

    def test_reject_empty(self):
        self.assertEqual(pl.cmd_cleanup(ns(timeout=50, run_root=""), ["cleanup"]), 2)

    def test_reject_unmarked(self):
        with tempfile.TemporaryDirectory() as fd:
            self.assertEqual(pl.cmd_cleanup(ns(timeout=50, run_root=fd), ["cleanup"]), 2)

    def test_stop_only_recorded_and_write_result_before_marker(self):
        with tempfile.TemporaryDirectory() as fd:
            rr = Path(fd) / "rr"
            rr.mkdir()
            pl._write_json(rr / pl.MARKER_NAME, {"version": 1, "run_root": str(rr)})
            pl._write_json(rr / "child.record.json", {"pid": 12345, "record_type": "command"})
            killed, reaped = [], []
            with mock.patch("proof_loop._pid_alive", return_value=True):
                with mock.patch("proof_loop._kill_pgid", side_effect=lambda pid: killed.append(pid)):
                    with mock.patch("proof_loop._reap", side_effect=lambda pid: reaped.append(pid)):
                        with mock.patch("proof_loop.shutil.rmtree", side_effect=lambda p: None):
                            code = pl.cmd_cleanup(ns(timeout=50, run_root=str(rr)), ["cleanup"])
            self.assertEqual(code, 0)
            self.assertEqual(killed, [12345])
            self.assertEqual(reaped, [12345])
            # final result written BEFORE the marker was removed
            self.assertTrue((rr / "cleanup-result.json").exists())
            self.assertFalse((rr / pl.MARKER_NAME).exists())


class TestReleaseSession(unittest.TestCase):
    class _FakePlayer:
        pid = 555

    def test_start_records_pid_argv_and_guard(self):
        with mock.patch("proof_loop.sys.platform", "linux"):
            with mock.patch("proof_loop.subprocess.Popen", return_value=self._FakePlayer()):
                with tempfile.TemporaryDirectory() as fd:
                    receipt = Path(fd) / "rs.json"
                    args = ns(timeout=60, action="start", player="/path/release", player_args=["--bridge", "9080"], inspector="human", receipt=str(receipt))
                    code = pl.cmd_release_session(args, ["release-session", "start"])
                    self.assertEqual(code, 0)
                    data = json.loads(receipt.read_text())
                    self.assertEqual(data["player_argv"], ["/path/release", "--bridge", "9080"])
                    self.assertEqual(data["pid"], 555)
                    self.assertEqual(data["inspector"], "human")
                    self.assertGreater(data["guard_until"], data["started_at"])
                    self.assertEqual(data["guard_seconds"], 60)

    def test_start_darwin_appends_fullscreen_flags_after_player_args(self):
        with mock.patch("proof_loop.sys.platform", "darwin"):
            with mock.patch("proof_loop.subprocess.Popen", return_value=self._FakePlayer()):
                with tempfile.TemporaryDirectory() as fd:
                    receipt = Path(fd) / "rs.json"
                    args = ns(timeout=60, action="start", player="/path/release", player_args=["--bridge", "9080"], inspector="human", receipt=str(receipt))
                    code = pl.cmd_release_session(args, ["release-session", "start"])
                    self.assertEqual(code, 0)
                    data = json.loads(receipt.read_text())
                    self.assertEqual(data["player_argv"], ["/path/release", "--bridge", "9080"] + pl.MACOS_FULLSCREEN_FLAGS)

    def test_status_expect_alive(self):
        with tempfile.TemporaryDirectory() as fd:
            receipt = Path(fd) / "rs.json"
            pl._write_json(receipt, {"pid": 555, "started_at": 1})
            with mock.patch("proof_loop._pid_alive", return_value=True):
                args = ns(timeout=5, action="status", receipt=str(receipt), expect_alive=True)
                code = pl.cmd_release_session(args, ["release-session", "status"])
        self.assertEqual(code, 0)

    def test_status_expect_alive_dead_fails(self):
        with tempfile.TemporaryDirectory() as fd:
            receipt = Path(fd) / "rs.json"
            pl._write_json(receipt, {"pid": 555, "started_at": 1})
            with mock.patch("proof_loop._pid_alive", return_value=False):
                args = ns(timeout=5, action="status", receipt=str(receipt), expect_alive=True)
                code = pl.cmd_release_session(args, ["release-session", "status"])
        self.assertEqual(code, 2)

    def test_stop_only_recorded_pid_with_overlap(self):
        with tempfile.TemporaryDirectory() as fd:
            receipt = Path(fd) / "rs.json"
            rp = Path(fd) / "probe.json"
            pl._write_json(receipt, {"pid": 555, "started_at": 1000.0, "stopped_at": None})
            pl._write_json(rp, {"probed_at": 1005.0})
            killed = []
            with mock.patch("proof_loop._kill_pgid", side_effect=lambda pid: killed.append(pid)):
                with mock.patch("proof_loop._reap", side_effect=lambda pid: None):
                    args = ns(timeout=10, action="stop", receipt=str(receipt), require_overlap=str(rp))
                    code = pl.cmd_release_session(args, ["release-session", "stop"])
            self.assertEqual(code, 0)
            self.assertEqual(killed, [555])
            data = json.loads(receipt.read_text())
            self.assertTrue(data["overlap"]["overlapping"])

    def test_stop_non_overlap_fails_without_kill(self):
        with tempfile.TemporaryDirectory() as fd:
            receipt = Path(fd) / "rs.json"
            rp = Path(fd) / "probe.json"
            pl._write_json(receipt, {"pid": 555, "started_at": time.time() + 1000})
            pl._write_json(rp, {"probed_at": time.time()})
            killed = []
            with mock.patch("proof_loop._kill_pgid", side_effect=lambda pid: killed.append(pid)):
                args = ns(timeout=10, action="stop", receipt=str(receipt), require_overlap=str(rp))
                code = pl.cmd_release_session(args, ["release-session", "stop"])
        self.assertEqual(code, 2)
        self.assertEqual(killed, [])


class TestPublishSmoke(unittest.TestCase):
    def test_smoke_passes_all_hosts_with_mocked_publisher(self):
        with tempfile.TemporaryDirectory() as fd:
            root = Path(fd) / "smoke"
            with mock.patch("proof_loop.run_bounded", side_effect=fake_publish_run):
                args = ns(timeout=300, per_publish_timeout=60, publisher="./publish.sh", root=str(root))
                code = pl.cmd_publish_smoke(args, ["publish-smoke"])
                self.assertEqual(code, 0)
                self.assertTrue((root / "claude" / ".unity-skills-publish.json").exists())
                self.assertTrue((root / "omp" / ".unity-skills-publish.json").exists())

    def test_smoke_ignores_guide_guards(self):
        def fake(argv, timeout, log_path, cwd=None, label="command"):
            agent = argv[argv.index("--agent") + 1]
            out = Path(argv[argv.index("--out") + 1])
            make_host_layout(out, agent)
            (out / "unity.md").write_text(
                "BIND: ${UNITY_CLI:?set UNITY_CLI}\n"
                "BIND: ${RUN_ROOT:?set RUN_ROOT}\n"
                "Scan for unresolved `${...}` tokens.\n"
            )
            receipt = out / ".unity-skills-publish.json"
            d = json.loads(receipt.read_text())
            d["managed"]["unity.md"] = pl.sha256_file(out / "unity.md")
            pl._write_json(receipt, d)
            return _ok_run(argv=list(argv), log=str(log_path))

        with mock.patch("proof_loop.run_bounded", side_effect=fake):
            with tempfile.TemporaryDirectory() as fd:
                root = Path(fd) / "smoke"
                args = ns(timeout=300, per_publish_timeout=60, publisher="./publish.sh", root=str(root))
                self.assertEqual(pl.cmd_publish_smoke(args, ["publish-smoke"]), 0)


class TestVerifyHelpers(unittest.TestCase):
    def test_frame_inventory_ok(self):
        with tempfile.TemporaryDirectory() as fd:
            make_frames(fd, 450)
            self.assertEqual(pl._verify_frame_inventory(fd, 450, 1280, 720), [])

    def test_frame_inventory_missing(self):
        with tempfile.TemporaryDirectory() as fd:
            make_frames(fd, 449)
            problems = pl._verify_frame_inventory(fd, 450, 1280, 720)
            self.assertTrue(any("missing" in p for p in problems))

    def test_frame_inventory_wrong_size(self):
        with tempfile.TemporaryDirectory() as fd:
            make_frames(fd, 450, w=640, h=360)
            problems = pl._verify_frame_inventory(fd, 450, 1280, 720)
            self.assertTrue(any("expected 1280x720" in p for p in problems))

    def test_frame_inventory_static(self):
        with tempfile.TemporaryDirectory() as fd:
            make_frames(fd, 450, vary=False)
            problems = pl._verify_frame_inventory(fd, 450, 1280, 720)
            self.assertTrue(any("static" in p for p in problems))

    def test_parse_duration(self):
        with tempfile.TemporaryDirectory() as fd:
            log = Path(fd) / "d.log"
            log.write_text("15.00\n")
            self.assertEqual(pl._parse_duration(str(log)), 15.0)

    def test_parse_duration_missing(self):
        self.assertIsNone(pl._parse_duration("/nonexistent/d.log"))


class TestVerify(unittest.TestCase):
    class _FakePlayer:
        pid = 777

        def wait(self, timeout=None):
            return 0

    @staticmethod
    def _pipeline_payload(command, result):
        return {
            "success": True,
            "command": "unity command " + command,
            "data": {
                "command": command,
                "parameters": {},
                "result": result,
                "success": True,
            },
            "errors": [],
            "warnings": [],
        }

    def _fake_run(self, pipeline_results=None, ffmpeg_exit=0, ffprobe_duration="15.0\n"):
        if pipeline_results is None:
            pipeline_results = [
                {"status": "ready"},
                {"status": "ready"},
                {"proof_action": False, "phase": 0.1, "position": "(0.00, 0.12, 0.00)"},
                {"proof_action": True, "phase": 0.2, "position": "(0.00, 0.21, 0.00)"},
                {"proof_action": True, "phase": 0.3, "position": "(0.00, 0.24, 0.00)"},
            ]
        results = iter(pipeline_results)

        def fake(argv, timeout, log_path, cwd=None, label="command"):
            Path(log_path).parent.mkdir(parents=True, exist_ok=True)
            if label == "pipeline-command":
                command = argv[argv.index("--runtime-path") + 2]
                Path(log_path).write_text(json.dumps(self._pipeline_payload(command, next(results))))
            elif label == "ffprobe":
                Path(log_path).write_text(ffprobe_duration)
            else:
                Path(log_path).write_text("ok")
            return _ok_run(
                argv=list(argv),
                timeout=timeout,
                log=str(log_path),
                exit=ffmpeg_exit if label == "ffmpeg" else 0,
            )

        return fake

    def _run_verify_capture_argv(self, platform):
        with tempfile.TemporaryDirectory() as fd:
            frames = Path(fd) / "frames"
            make_frames(frames, 450)
            output = Path(fd) / "proof.mp4"
            receipt = Path(fd) / "dev-proof.json"
            args = ns(
                timeout=120,
                probe_timeout=5,
                unity_cli="/path/unity",
                development_player="/path/dev",
                pipeline_runtime_path="/path/dev.app",
                frames=str(frames),
                output=str(output),
                receipt=str(receipt),
            )
            with mock.patch("proof_loop.sys.platform", platform):
                with mock.patch("proof_loop.spawn_live", return_value=self._FakePlayer()):
                    with mock.patch("proof_loop.run_bounded", side_effect=self._fake_run()):
                        code = pl.cmd_verify(args, ["verify"])
            self.assertEqual(code, 0)
            return json.loads(receipt.read_text())["player_argv"]

    def test_verify_chain_passes_with_pipeline_commands(self):
        with tempfile.TemporaryDirectory() as fd:
            frames = Path(fd) / "frames"
            make_frames(frames, 450)
            output = Path(fd) / "proof.mp4"
            receipt = Path(fd) / "dev-proof.json"
            args = ns(
                timeout=120,
                probe_timeout=5,
                unity_cli="/path/unity",
                development_player="/path/dev",
                pipeline_runtime_path="/path/dev.app",
                frames=str(frames),
                output=str(output),
                receipt=str(receipt),
            )
            with mock.patch("proof_loop.spawn_live", return_value=self._FakePlayer()):
                with mock.patch("proof_loop.run_bounded", side_effect=self._fake_run()):
                    code = pl.cmd_verify(args, ["verify"])
            self.assertEqual(code, 0)
            data = json.loads(receipt.read_text())
            self.assertEqual(data["exit"], 0)
            self.assertTrue(data["pipeline_ready"])
            self.assertEqual(data["probe_duration"], 15.0)

    def test_verify_darwin_appends_fullscreen_flags_after_frames_argv(self):
        argv = self._run_verify_capture_argv("darwin")
        self.assertEqual(argv[0], "/path/dev")
        self.assertEqual(argv[1], "--frames-dir")
        self.assertTrue(argv[2].endswith("frames"))
        self.assertEqual(argv[3:], pl.MACOS_FULLSCREEN_FLAGS)

    def test_verify_non_darwin_omits_fullscreen_flags(self):
        argv = self._run_verify_capture_argv("linux")
        self.assertEqual(argv[0], "/path/dev")
        self.assertEqual(argv[1], "--frames-dir")
        self.assertTrue(argv[2].endswith("frames"))
        self.assertNotIn("-screen-fullscreen", argv)



def _ok_run(**over):
    rec = {"argv": ["x"], "timeout": 1, "log": "x.log", "pid": 1, "exit": 0, "timed_out": False, "duration": 0.1}
    rec.update(over)
    return rec


def make_smoke_fake(second_exit=0, mutate_second=False, break_sentinel=False):
    calls = {"n": 0}

    def fake(argv, timeout, log_path, cwd=None, label="command"):
        calls["n"] += 1
        agent = argv[argv.index("--agent") + 1]
        out = Path(argv[argv.index("--out") + 1])
        make_host_layout(out, agent)
        if calls["n"] % 2 == 0:
            if mutate_second:
                extra = out / "extra.txt"
                extra.write_text("x")
                receipt = out / ".unity-skills-publish.json"
                d = json.loads(receipt.read_text())
                d["managed"]["extra.txt"] = pl.sha256_file(extra)
                pl._write_json(receipt, d)
            if break_sentinel:
                (out / ".smoke-sentinel").write_bytes(b"different")
            if second_exit:
                return _ok_run(exit=second_exit, argv=list(argv), log=str(log_path))
        return _ok_run(argv=list(argv), log=str(log_path))

    return fake


class TestInitBindEnv(unittest.TestCase):
    def test_reject_empty_project(self):
        self.assertEqual(pl.cmd_init(ns(timeout=10, run_root="/tmp/x", project=""), ["init"]), 2)

    def test_init_writes_full_bind_env_from_vars(self):
        with tempfile.TemporaryDirectory() as fd:
            env = {"UNITY_CLI": "/usr/bin/unity", "UNITY_BUILD_TARGET": "StandaloneOSX",
                   "GLTFAST_PACKAGE": "2.5.0", "NEWTONSOFT_PACKAGE": "3.2.1"}
            with mock.patch.dict("os.environ", env, clear=False):
                root = Path(fd) / "root"
                proj = root / "proj"
                code = pl.cmd_init(ns(timeout=10, run_root=str(root), project=str(proj)), ["init"])
            self.assertEqual(code, 0)
            lines = (root / "environment.txt").read_text().splitlines()
            self.assertIn("UNITY_CLI=/usr/bin/unity", lines)
            self.assertIn("UNITY_BUILD_TARGET=StandaloneOSX", lines)
            self.assertIn("GLTFAST_PACKAGE=2.5.0", lines)
            self.assertIn("NEWTONSOFT_PACKAGE=3.2.1", lines)
            self.assertIn("RUN_ROOT=%s" % root.resolve(), lines)
            self.assertIn("UNITY_PROJECT=%s" % proj.resolve(), lines)

    def test_init_bind_env_pending_when_vars_absent(self):
        with mock.patch.dict("os.environ", {}, clear=False):
            with tempfile.TemporaryDirectory() as fd:
                root = Path(fd) / "root"
                proj = root / "proj"
                code = pl.cmd_init(ns(timeout=10, run_root=str(root), project=str(proj)), ["init"])
                self.assertEqual(code, 0)
                lines = (root / "environment.txt").read_text().splitlines()
                self.assertIn("UNITY_CLI=%s" % pl.BINDING_PENDING, lines)
                self.assertIn("UNITY_BUILD_TARGET=%s" % pl.BINDING_PENDING, lines)
                self.assertIn("UNITY_EDITOR_VERSION=%s" % pl.BINDING_PENDING, lines)
                self.assertIn("UNITY_EDITOR_ARCH=%s" % pl.BINDING_PENDING, lines)
                self.assertIn("UNITY_TEMPLATE=%s" % pl.BINDING_PENDING, lines)

    def test_init_re_run_preserves_existing_entries(self):
        with tempfile.TemporaryDirectory() as fd:
            root = Path(fd) / "root"
            root.mkdir()
            env_path = root / "environment.txt"
            env_path.write_text("FFMPEG=/custom/ffmpeg\nUNITY_CLI=/old/unity\n")
            proj = root / "proj"
            code = pl.cmd_init(ns(timeout=10, run_root=str(root), project=str(proj)), ["init"])
            self.assertEqual(code, 0)
            lines = env_path.read_text().splitlines()
            self.assertIn("FFMPEG=/custom/ffmpeg", lines)
            self.assertIn("UNITY_CLI=/old/unity", lines)
            self.assertIn("RUN_ROOT=%s" % root.resolve(), lines)


class TestHelperExtra(unittest.TestCase):
    def test_pid_alive_none(self):
        self.assertFalse(pl._pid_alive(None))

    def test_pid_alive_oserror_alive(self):
        with mock.patch("proof_loop.os.waitpid", side_effect=OSError("e")):
            with mock.patch("proof_loop.os.kill", return_value=None):
                self.assertTrue(pl._pid_alive(123))

    def test_pid_alive_oserror_dead(self):
        with mock.patch("proof_loop.os.waitpid", side_effect=OSError("e")):
            with mock.patch("proof_loop.os.kill", side_effect=ProcessLookupError()):
                self.assertFalse(pl._pid_alive(123))

    def test_kill_pgid_sigkill_after_grace(self):
        got = []

        def killpg(pgid, sig):
            got.append((pgid, sig))

        with mock.patch("proof_loop.os.killpg", side_effect=killpg):
            pl._kill_pgid(123, grace=0.01)
        self.assertEqual(got[0], (123, signal.SIGTERM))
        self.assertIn((123, signal.SIGKILL), got)

    def test_kill_pgid_sigkill_exception(self):
        def killpg(pgid, sig):
            if sig == signal.SIGKILL:
                raise ProcessLookupError()
            return None

        with mock.patch("proof_loop.os.killpg", side_effect=killpg):
            pl._kill_pgid(123, grace=0.01)  # must not raise

    def test_run_bounded_file_not_found(self):
        with mock.patch("proof_loop.subprocess.Popen", side_effect=FileNotFoundError("no binary")):
            with tempfile.TemporaryDirectory() as fd:
                log = str(Path(fd) / "x.log")
                rec = pl.run_bounded(["/does/not/exist"], 5, log)
                self.assertEqual(rec["exit"], 127)
                rec2 = pl._load_json(log + ".record.json")
                self.assertEqual(rec2["exit"], 127)

    def test_spawn_live_exception_closes_log(self):
        with mock.patch("proof_loop.subprocess.Popen", side_effect=OSError("spawn fail")):
            with tempfile.TemporaryDirectory() as fd:
                log = str(Path(fd) / "p.log")
                with self.assertRaises(OSError):
                    pl.spawn_live(["/nope"], log)
                self.assertTrue(Path(log).exists())
    def test_kill_pgid_sigterm_exception(self):
        def killpg(pgid, sig):
            if sig == signal.SIGTERM:
                raise ProcessLookupError()
            return None

        with mock.patch("proof_loop.os.killpg", side_effect=killpg):
            pl._kill_pgid(123, grace=0.01)  # must not raise

    def test_run_bounded_success(self):
        class _P:
            pid = 42

            def wait(self, timeout=None):
                return 0

        with mock.patch("proof_loop.subprocess.Popen", return_value=_P()):
            with tempfile.TemporaryDirectory() as fd:
                log = str(Path(fd) / "ok.log")
                rec = pl.run_bounded(["true"], 5, log)
        self.assertEqual(rec["exit"], 0)
        self.assertFalse(rec["timed_out"])

    def test_reap_no_child(self):
        with mock.patch("proof_loop.os.waitpid", side_effect=ChildProcessError()):
            pl._reap(123)  # must not raise

    def test_recorded_child_pids_gathers_players(self):
        with tempfile.TemporaryDirectory() as fd:
            rr = Path(fd) / "rr"
            rr.mkdir()
            pl._write_json(rr / "cmd.record.json", {"pid": 111, "record_type": "command"})
            pl._write_json(rr / "release-session.json", {"pid": 222, "record_type": "release-session/start"})
            pl._write_json(rr / "dev-proof.json", {"player_pid": 333, "record_type": "verify"})
            pl._write_json(rr / "probe.json", {"probed_at": 1})
            pl._write_json(rr / "list.json", [1, 2, 3])
            self.assertEqual(sorted(pl._recorded_child_pids(rr)), [111, 222, 333])

class TestRecvLine(unittest.TestCase):
    class _Sock:
        def __init__(self, chunks):
            self._chunks = iter(chunks)
            self.timeout = None

        def settimeout(self, t):
            self.timeout = t

        def recv(self, n):
            return next(self._chunks)

    def test_recv_line_conn_closed(self):
        s = self._Sock([b""])
        self.assertEqual(pl._recv_line(s, 5), b"")

    def test_recv_line_oversize(self):
        s = self._Sock([b"x" * 70000])
        self.assertEqual(pl._recv_line(s, 5), b"x" * 70000)


class TestPackagesExtra(unittest.TestCase):
    def _proj(self, fd, manifest_text=None):
        proj = Path(fd)
        (proj / "Packages").mkdir(parents=True, exist_ok=True)
        if manifest_text is not None:
            (proj / "Packages" / "manifest.json").write_text(manifest_text)
        return proj

    def test_missing_manifest(self):
        with tempfile.TemporaryDirectory() as fd:
            proj = self._proj(fd)
            args = ns(timeout=300, unity_cli="unity", project=str(proj), package=["a@1"], receipt=str(Path(fd) / "r.json"))
            self.assertEqual(pl.cmd_packages(args, ["packages"]), 2)

    def test_package_spec_missing_version(self):
        with tempfile.TemporaryDirectory() as fd:
            proj = self._proj(fd, manifest_text=json.dumps({"dependencies": {}}))
            args = ns(timeout=300, unity_cli="unity", project=str(proj), package=["com.unity.cloud.gltfast"], receipt=str(Path(fd) / "r.json"))
            self.assertEqual(pl.cmd_packages(args, ["packages"]), 2)

    def test_manifest_not_object(self):
        with tempfile.TemporaryDirectory() as fd:
            proj = self._proj(fd, manifest_text="[]")
            args = ns(timeout=300, unity_cli="unity", project=str(proj), package=["com.unity.cloud.gltfast@2.0.0"], receipt=str(Path(fd) / "r.json"))
            self.assertEqual(pl.cmd_packages(args, ["packages"]), 2)

    def test_resolve_exit_nonzero(self):
        with tempfile.TemporaryDirectory() as fd:
            proj = self._proj(fd, manifest_text=json.dumps({"dependencies": {}}))
            with mock.patch("proof_loop.run_bounded", return_value=_ok_run(exit=1)):
                args = ns(timeout=300, unity_cli="unity", project=str(proj), package=["com.unity.cloud.gltfast@2.0.0"], receipt=str(Path(fd) / "r.json"))
                self.assertEqual(pl.cmd_packages(args, ["packages"]), 1)

    def test_lock_unparseable(self):
        with tempfile.TemporaryDirectory() as fd:
            proj = self._proj(fd, manifest_text=json.dumps({"dependencies": {}}))
            (proj / "Packages" / "packages-lock.json").write_text("not json{")
            with mock.patch("proof_loop.run_bounded", return_value=_ok_run(exit=0)):
                args = ns(timeout=300, unity_cli="unity", project=str(proj), package=["com.unity.cloud.gltfast@2.0.0"], receipt=str(Path(fd) / "r.json"))
                self.assertEqual(pl.cmd_packages(args, ["packages"]), 2)


class TestInstallRefresh(unittest.TestCase):
    def _staged(self, fd, text="NEW"):
        staged = Path(fd) / "staged"
        (staged / "Runtime").mkdir(parents=True)
        (staged / "Editor").mkdir(parents=True)
        (staged / "Runtime" / "UnityBridge.cs").write_text(text)
        (staged / "Editor" / "SceneBuilder.cs").write_text("// builder")
        return staged

    def _proj(self, fd):
        proj = Path(fd)
        (proj / "Packages").mkdir(parents=True)
        (proj / "Packages" / "packages-lock.json").write_text('{"dependencies":{}}')
        return proj

    def _args(self, **kw):
        base = dict(timeout=300, staged="", project="", require_lock="", receipt="", refresh=True, unity_cli="unity", prior_receipt="", audit=None)
        base.update(kw)
        return ns(**base)

    def _dest(self, proj, old="OLD", with_owner=True):
        dest = proj / "Assets" / "UnitySkills"
        (dest / "Runtime").mkdir(parents=True)
        (dest / "Runtime" / "UnityBridge.cs").write_text(old)
        if with_owner:
            pl._write_owner_marker(dest)
        return dest

    def test_refresh_requires_unity_cli(self):
        with tempfile.TemporaryDirectory() as fd:
            proj = self._proj(fd)
            args = self._args(staged=str(self._staged(fd)), project=str(proj), require_lock=str(proj / "Packages" / "packages-lock.json"), receipt=str(Path(fd) / "r.json"), unity_cli=None)
            self.assertEqual(pl.cmd_install_source(args, ["install-source"]), 2)

    def test_refresh_prior_receipt_missing(self):
        with tempfile.TemporaryDirectory() as fd:
            proj = self._proj(fd)
            args = self._args(staged=str(self._staged(fd)), project=str(proj), require_lock=str(proj / "Packages" / "packages-lock.json"), receipt=str(Path(fd) / "r.json"), prior_receipt=str(Path(fd) / "none.json"))
            self.assertEqual(pl.cmd_install_source(args, ["install-source"]), 2)

    def test_refresh_lock_missing(self):
        with tempfile.TemporaryDirectory() as fd:
            proj = Path(fd)
            args = self._args(staged=str(self._staged(fd)), project=str(proj), require_lock=str(proj / "Packages" / "packages-lock.json"), receipt=str(Path(fd) / "r.json"), prior_receipt=str(Path(fd) / "prior.json"))
            self.assertEqual(pl.cmd_install_source(args, ["install-source"]), 2)

    def test_refresh_staged_missing(self):
        with tempfile.TemporaryDirectory() as fd:
            proj = self._proj(fd)
            args = self._args(staged=str(Path(fd) / "no-staged"), project=str(proj), require_lock=str(proj / "Packages" / "packages-lock.json"), receipt=str(Path(fd) / "r.json"), prior_receipt=str(Path(fd) / "prior.json"))
            self.assertEqual(pl.cmd_install_source(args, ["install-source"]), 2)

    def test_refresh_dest_missing(self):
        with tempfile.TemporaryDirectory() as fd:
            proj = self._proj(fd)
            prior = Path(fd) / "prior.json"
            pl._write_json(prior, {"lock": {"sha256": pl.sha256_file(proj / "Packages" / "packages-lock.json")}, "managed": {}, "unmanaged": {}})
            args = self._args(staged=str(self._staged(fd)), project=str(proj), require_lock=str(proj / "Packages" / "packages-lock.json"), receipt=str(Path(fd) / "r.json"), prior_receipt=str(prior))
            self.assertEqual(pl.cmd_install_source(args, ["install-source"]), 2)

    def test_refresh_lock_drift(self):
        with tempfile.TemporaryDirectory() as fd:
            proj = self._proj(fd)
            dest = self._dest(proj)
            prior = Path(fd) / "prior.json"
            pl._write_json(prior, {"lock": {"sha256": "wrong"}, "managed": {}, "unmanaged": {}})
            staged = self._staged(fd)
            args = self._args(staged=str(staged), project=str(proj), require_lock=str(proj / "Packages" / "packages-lock.json"), receipt=str(Path(fd) / "r.json"), prior_receipt=str(prior))
            self.assertEqual(pl.cmd_install_source(args, ["install-source"]), 2)

    def test_refresh_dest_unmarked(self):
        with tempfile.TemporaryDirectory() as fd:
            proj = self._proj(fd)
            dest = self._dest(proj, with_owner=False)
            prior = Path(fd) / "prior.json"
            pl._write_json(prior, {"lock": {"sha256": pl.sha256_file(proj / "Packages" / "packages-lock.json")}, "managed": {}, "unmanaged": {}})
            args = self._args(staged=str(self._staged(fd)), project=str(proj), require_lock=str(proj / "Packages" / "packages-lock.json"), receipt=str(Path(fd) / "r.json"), prior_receipt=str(prior))
            self.assertEqual(pl.cmd_install_source(args, ["install-source"]), 2)

    def test_refresh_managed_path_missing(self):
        with tempfile.TemporaryDirectory() as fd:
            proj = self._proj(fd)
            dest = self._dest(proj)
            prior = Path(fd) / "prior.json"
            pl._write_json(prior, {"lock": {"sha256": pl.sha256_file(proj / "Packages" / "packages-lock.json")}, "managed": {"Assets/UnitySkills/Editor/SceneBuilder.cs": "deadbeef"}, "unmanaged": {}})
            args = self._args(staged=str(self._staged(fd)), project=str(proj), require_lock=str(proj / "Packages" / "packages-lock.json"), receipt=str(Path(fd) / "r.json"), prior_receipt=str(prior))
            self.assertEqual(pl.cmd_install_source(args, ["install-source"]), 2)

    def test_refresh_managed_hash_drift(self):
        with tempfile.TemporaryDirectory() as fd:
            proj = self._proj(fd)
            dest = self._dest(proj, old="OLD")
            prior = Path(fd) / "prior.json"
            pl._write_json(prior, {"lock": {"sha256": pl.sha256_file(proj / "Packages" / "packages-lock.json")}, "managed": {"Assets/UnitySkills/Runtime/UnityBridge.cs": "deadbeef"}, "unmanaged": {}})
            args = self._args(staged=str(self._staged(fd)), project=str(proj), require_lock=str(proj / "Packages" / "packages-lock.json"), receipt=str(Path(fd) / "r.json"), prior_receipt=str(prior))
            self.assertEqual(pl.cmd_install_source(args, ["install-source"]), 2)

    def test_refresh_unmanaged_changed(self):
        with tempfile.TemporaryDirectory() as fd:
            proj = self._proj(fd)
            dest = self._dest(proj, old="OLD")
            user = dest.parent / "user.txt"
            user.write_text("user bytes")
            rel = str(user.relative_to(proj))
            prior = Path(fd) / "prior.json"
            pl._write_json(prior, {"lock": {"sha256": pl.sha256_file(proj / "Packages" / "packages-lock.json")}, "managed": {
                "Assets/UnitySkills/Runtime/UnityBridge.cs": pl.sha256_file(dest / "Runtime" / "UnityBridge.cs"),
                "Assets/UnitySkills/.unity-skills-owner": pl.sha256_file(dest / ".unity-skills-owner"),
            }, "unmanaged": {rel: "deadbeef"}})
            args = self._args(staged=str(self._staged(fd)), project=str(proj), require_lock=str(proj / "Packages" / "packages-lock.json"), receipt=str(Path(fd) / "r.json"), prior_receipt=str(prior))
            self.assertEqual(pl.cmd_install_source(args, ["install-source"]), 2)

    def test_refresh_success_generates_new_receipt(self):
        with tempfile.TemporaryDirectory() as fd:
            proj = self._proj(fd)
            lock = proj / "Packages" / "packages-lock.json"
            dest = self._dest(proj, old="OLD")
            (proj / "Assets" / "UnitySkills.__staging__").mkdir(parents=True)
            pl._refresh_backup_path(proj).mkdir(parents=True)
            prior = Path(fd) / "prior.json"
            pl._write_json(prior, {"lock": {"sha256": pl.sha256_file(lock)}, "managed": {
                "Assets/UnitySkills/Runtime/UnityBridge.cs": pl.sha256_file(dest / "Runtime" / "UnityBridge.cs"),
                "Assets/UnitySkills/.unity-skills-owner": pl.sha256_file(dest / ".unity-skills-owner"),
            }, "unmanaged": {}})
            staged = self._staged(fd, text="NEW")
            receipt = Path(fd) / "src-install.json"
            audit = Path(fd) / "audit.json"
            with mock.patch("proof_loop.run_bounded", return_value=_ok_run(exit=0)):
                args = self._args(staged=str(staged), project=str(proj), require_lock=str(lock), receipt=str(receipt), prior_receipt=str(prior), audit=str(audit))
                code = pl.cmd_install_source(args, ["install-source"])
            self.assertEqual(code, 0)
            self.assertEqual((dest / "Runtime" / "UnityBridge.cs").read_text(), "NEW")
            self.assertFalse(pl._refresh_backup_path(proj).exists())
            self.assertFalse((proj / "Assets" / "UnitySkills.__staging__").exists())
            data = json.loads(receipt.read_text())
            self.assertEqual(data["exit"], 0)
            self.assertIn("Assets/UnitySkills/Runtime/UnityBridge.cs", data["managed"])
            self.assertTrue(Path(audit).exists())

    def test_refresh_backup_outside_assets_during_import(self):
        with tempfile.TemporaryDirectory() as fd:
            proj = self._proj(fd)
            lock = proj / "Packages" / "packages-lock.json"
            dest = self._dest(proj, old="OLD")
            prior = Path(fd) / "prior.json"
            pl._write_json(prior, {"lock": {"sha256": pl.sha256_file(lock)}, "managed": {
                "Assets/UnitySkills/Runtime/UnityBridge.cs": pl.sha256_file(dest / "Runtime" / "UnityBridge.cs"),
                "Assets/UnitySkills/.unity-skills-owner": pl.sha256_file(dest / ".unity-skills-owner"),
            }, "unmanaged": {}})
            staged = self._staged(fd, text="NEW")
            receipt = Path(fd) / "src-install.json"
            seen = {}
            backup = pl._refresh_backup_path(proj)

            def import_gate(argv, timeout, log_path, cwd=None, label="command"):
                # At the import gate NO backup subtree may live under the Unity
                # project root; the prior tree must be fully OUTSIDE it, so the
                # import never sees the old Runtime/Editor asmdefs.
                seen["inside_assets_backup"] = (proj / "Assets" / "UnitySkills.__backup__").exists()
                seen["inside_project_backup"] = (proj / "UnitySkills.__backup__").exists()
                seen["outside_backup"] = backup.exists()
                seen["outside_backup_old"] = (
                    (backup / "Runtime" / "UnityBridge.cs").read_text()
                    if seen["outside_backup"] else None
                )
                seen["staging_exists"] = (proj / "Assets" / "UnitySkills.__staging__").exists()
                seen["promoted"] = (dest / "Runtime" / "UnityBridge.cs").read_text()
                seen["dest_entries"] = sorted(p.name for p in dest.iterdir() if p.is_dir())
                return _ok_run(exit=0)

            with mock.patch("proof_loop.run_bounded", side_effect=import_gate):
                args = self._args(staged=str(staged), project=str(proj), require_lock=str(lock), receipt=str(receipt), prior_receipt=str(prior))
                code = pl.cmd_install_source(args, ["install-source"])
            self.assertEqual(code, 0)
            self.assertFalse(seen["inside_assets_backup"])
            self.assertFalse(seen["inside_project_backup"])
            self.assertTrue(seen["outside_backup"])
            self.assertEqual(seen["outside_backup_old"], "OLD")
            self.assertFalse(seen["staging_exists"])
            self.assertEqual(seen["promoted"], "NEW")
            self.assertEqual(seen["dest_entries"], ["Editor", "Runtime"])
            self.assertFalse(pl._refresh_backup_path(proj).exists())
            self.assertFalse((proj / "UnitySkills.__backup__").exists())

    def test_refresh_import_failure_restores_prior_tree(self):
        with tempfile.TemporaryDirectory() as fd:
            proj = self._proj(fd)
            lock = proj / "Packages" / "packages-lock.json"
            dest = self._dest(proj, old="OLD")
            prior = Path(fd) / "prior.json"
            pl._write_json(prior, {"lock": {"sha256": pl.sha256_file(lock)}, "managed": {
                "Assets/UnitySkills/Runtime/UnityBridge.cs": pl.sha256_file(dest / "Runtime" / "UnityBridge.cs"),
                "Assets/UnitySkills/.unity-skills-owner": pl.sha256_file(dest / ".unity-skills-owner"),
            }, "unmanaged": {}})
            staged = self._staged(fd, text="NEW")
            receipt = Path(fd) / "src-install.json"
            with mock.patch("proof_loop.run_bounded", return_value=_ok_run(exit=1)):
                args = self._args(staged=str(staged), project=str(proj), require_lock=str(lock), receipt=str(receipt), prior_receipt=str(prior))
                code = pl.cmd_install_source(args, ["install-source"])
            self.assertEqual(code, 1)
            self.assertEqual((dest / "Runtime" / "UnityBridge.cs").read_text(), "OLD")
            self.assertTrue((dest / ".unity-skills-owner").exists())
            self.assertFalse((proj / "UnitySkills.__backup__").exists())
            self.assertFalse((proj / "Assets" / "UnitySkills.__backup__").exists())
            self.assertFalse(pl._refresh_backup_path(proj).exists())
            self.assertFalse(receipt.exists())

    def test_initial_install_lock_unparseable(self):
        with tempfile.TemporaryDirectory() as fd:
            proj = Path(fd)
            (proj / "Packages").mkdir(parents=True)
            (proj / "Packages" / "packages-lock.json").write_text("{bad")
            staged = self._staged(fd)
            args = ns(timeout=30, staged=str(staged), project=str(proj), require_lock=str(proj / "Packages" / "packages-lock.json"), receipt=str(Path(fd) / "r.json"), refresh=False, unity_cli=None, prior_receipt=None, audit=None)
            self.assertEqual(pl.cmd_install_source(args, ["install-source"]), 2)

    def test_refresh_backup_guard_rejects_inside_project(self):
        with tempfile.TemporaryDirectory() as fd:
            proj = self._proj(fd)
            lock = proj / "Packages" / "packages-lock.json"
            dest = self._dest(proj, old="OLD")
            prior = Path(fd) / "prior.json"
            pl._write_json(prior, {"lock": {"sha256": pl.sha256_file(lock)}, "managed": {
                "Assets/UnitySkills/Runtime/UnityBridge.cs": pl.sha256_file(dest / "Runtime" / "UnityBridge.cs"),
                "Assets/UnitySkills/.unity-skills-owner": pl.sha256_file(dest / ".unity-skills-owner"),
            }, "unmanaged": {}})
            staged = self._staged(fd, text="NEW")
            receipt = Path(fd) / "src-install.json"
            # Force the computed backup inside the project root: the command must
            # fail closed rather than place an import-visible backup there.
            forced_backup = proj / "Assets" / "UnitySkills.__backup__"
            with mock.patch.object(pl, "_refresh_backup_path", return_value=forced_backup):
                args = self._args(staged=str(staged), project=str(proj), require_lock=str(lock), receipt=str(receipt), prior_receipt=str(prior))
                code = pl.cmd_install_source(args, ["install-source"])
            self.assertEqual(code, 2)
            self.assertFalse(forced_backup.exists())
            self.assertEqual((dest / "Runtime" / "UnityBridge.cs").read_text(), "OLD")
            self.assertTrue((dest / ".unity-skills-owner").exists())
            self.assertFalse(receipt.exists())

    def test_list_managed_includes_owner(self):
        with tempfile.TemporaryDirectory() as fd:
            proj = Path(fd)
            dest = proj / "Assets" / "UnitySkills"
            (dest / "Runtime").mkdir(parents=True)
            (dest / "Runtime" / "UnityBridge.cs").write_text("x")
            (dest / "Editor").mkdir(parents=True)
            (dest / "Editor" / "SceneBuilder.cs").write_text("y")
            pl._write_owner_marker(dest)
            m = pl._list_managed(dest, "Assets/UnitySkills", proj)
            self.assertIn("Assets/UnitySkills/.unity-skills-owner", m)

    def test_list_managed_skips_missing_subdir(self):
        with tempfile.TemporaryDirectory() as fd:
            proj = Path(fd)
            dest = proj / "Assets" / "UnitySkills"
            (dest / "Runtime").mkdir(parents=True)
            (dest / "Runtime" / "UnityBridge.cs").write_text("x")
            m = pl._list_managed(dest, "Assets/UnitySkills", proj)
            self.assertIn("Assets/UnitySkills/Runtime/UnityBridge.cs", m)
            self.assertNotIn("Assets/UnitySkills/.unity-skills-owner", m)

    def test_list_unmanaged(self):
        with tempfile.TemporaryDirectory() as fd:
            proj = Path(fd)
            dest = proj / "Assets" / "UnitySkills"
            (dest / "Runtime").mkdir(parents=True)
            (dest / "Runtime" / "UnityBridge.cs").write_text("x")
            (dest / "user.dat").write_text("user")
            (dest / "cache.pyc").write_text("pyc")
            u = pl._list_unmanaged(dest, {"Assets/UnitySkills/Runtime/UnityBridge.cs": 1}, proj)
            self.assertEqual(u, {"Assets/UnitySkills/user.dat": pl.sha256_file(dest / "user.dat")})
    def test_initial_install_staged_missing(self):
        with tempfile.TemporaryDirectory() as fd:
            proj = Path(fd)
            (proj / "Packages").mkdir(parents=True)
            (proj / "Packages" / "packages-lock.json").write_text('{"dependencies":{}}')
            args = ns(timeout=30, staged=str(Path(fd) / "nope"), project=str(proj), require_lock=str(proj / "Packages" / "packages-lock.json"), receipt=str(Path(fd) / "r.json"), refresh=False, unity_cli=None, prior_receipt=None, audit=None)
            self.assertEqual(pl.cmd_install_source(args, ["install-source"]), 2)
    def test_install_tree_skips_missing_subdir(self):
        with tempfile.TemporaryDirectory() as fd:
            staged = Path(fd) / "staged"
            (staged / "Runtime").mkdir(parents=True)
            (staged / "Runtime" / "UnityBridge.cs").write_text("x")
            dest = Path(fd) / "dest"
            managed = pl._install_tree(staged, dest, "Assets/UnitySkills")
            self.assertEqual(managed, {"Assets/UnitySkills/Runtime/UnityBridge.cs": pl.sha256_file(dest / "Runtime" / "UnityBridge.cs")})


class TestProbeExtra(unittest.TestCase):
    def test_expect_refused_oserror(self):
        with mock.patch("proof_loop.socket.create_connection", side_effect=OSError("boom")):
            args = ns(timeout=5, host="127.0.0.1", port=9080, expect_refused=True, require_live_receipt=None, receipt=None)
            self.assertEqual(pl.cmd_probe(args, ["probe"]), 2)

    def test_expect_accept_not_ok(self):
        with mock.patch("proof_loop.socket.create_connection", return_value=TestProbe._FakeSock({"ok": False})):
            args = ns(timeout=5, host="127.0.0.1", port=9080, expect_refused=False, require_live_receipt=None, receipt=None)
            self.assertEqual(pl.cmd_probe(args, ["probe"]), 2)

    def test_probe_accept_oserror(self):
        with mock.patch("proof_loop.socket.create_connection", side_effect=OSError("boom")):
            args = ns(timeout=5, host="127.0.0.1", port=9080, expect_refused=False, require_live_receipt=None, receipt=None)
            self.assertEqual(pl.cmd_probe(args, ["probe"]), 2)

    def test_probe_writes_receipt_success(self):
        with tempfile.TemporaryDirectory() as fd:
            receipt = Path(fd) / "probe.json"
            with mock.patch("proof_loop.socket.create_connection", return_value=TestProbe._FakeSock({"ok": True, "frame": 1})):
                args = ns(timeout=5, host="127.0.0.1", port=9080, expect_refused=False, require_live_receipt=None, receipt=str(receipt))
                self.assertEqual(pl.cmd_probe(args, ["probe"]), 0)
            data = json.loads(receipt.read_text())
            self.assertEqual(data["result"], "ok")

    def test_require_live_receipt_missing(self):
        with tempfile.TemporaryDirectory() as fd:
            args = ns(timeout=5, host="127.0.0.1", port=9080, expect_refused=True, require_live_receipt=str(Path(fd) / "nope.json"), receipt=None)
            self.assertEqual(pl.cmd_probe(args, ["probe"]), 2)


class TestVerifyHelpersExtra(unittest.TestCase):
    def test_frame_inventory_dir_missing(self):
        problems = pl._verify_frame_inventory("/nonexistent/frames", 450, 1280, 720)
        self.assertTrue(any("frames dir missing" in p for p in problems))

    def test_frame_inventory_extra(self):
        with tempfile.TemporaryDirectory() as fd:
            make_frames(fd, 450)
            make_png(Path(fd) / "frame450000.png")
            problems = pl._verify_frame_inventory(fd, 450, 1280, 720)
            self.assertTrue(any("extra frame" in p for p in problems))

    def test_frame_inventory_not_png(self):
        with tempfile.TemporaryDirectory() as fd:
            make_frames(fd, 450)
            (Path(fd) / "frame000001.png").write_bytes(b"not a png")
            problems = pl._verify_frame_inventory(fd, 450, 1280, 720)
            self.assertTrue(any("not a parsable PNG" in p for p in problems))

    def test_parse_png_oserror(self):
        self.assertIsNone(pl._parse_png_size("/nonexistent.png"))

    def test_parse_png_not_png(self):
        with tempfile.TemporaryDirectory() as fd:
            p = Path(fd) / "x.png"
            p.write_bytes(b"0123456789abcdefghijklmnop")
            self.assertIsNone(pl._parse_png_size(str(p)))

    def test_parse_png_missing_ihdr(self):
        with tempfile.TemporaryDirectory() as fd:
            p = Path(fd) / "x.png"
            p.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\x0d" + b"JUNK" + b"\x00" * 16)
            self.assertIsNone(pl._parse_png_size(str(p)))

    def test_parse_duration_blank_and_garbage(self):
        with tempfile.TemporaryDirectory() as fd:
            log = Path(fd) / "d.log"
            log.write_text("abc\n\nxyz\n")
            self.assertIsNone(pl._parse_duration(str(log)))

    def test_drive_pipeline_probes_error(self):
        def fake_run(argv, timeout, log_path, cwd=None, label="command"):
            Path(log_path).parent.mkdir(parents=True, exist_ok=True)
            Path(log_path).write_text(json.dumps({
                "success": False,
                "errors": [{"code": "COMMAND_FAILED", "message": "boom"}],
            }))
            return _ok_run(argv=list(argv), log=str(log_path), exit=6)

        with mock.patch("proof_loop.run_bounded", side_effect=fake_run):
            replies = pl._drive_pipeline_probes("/path/unity", "/path/dev.app", 5, "/tmp/pipeline")
        self.assertEqual(len(replies), 4)
        self.assertTrue(all(not reply["ok"] for reply in replies))


class TestVerifyExtra(unittest.TestCase):
    class _TimeoutPlayer:
        pid = 777

        def wait(self, timeout=None):
            raise subprocess.TimeoutExpired("dev", timeout)

    def _fake_run(self, pipeline_results=None, ffmpeg_exit=0, ffprobe_duration="15.0\n"):
        if pipeline_results is None:
            pipeline_results = [
                {"status": "ready"},
                {"status": "ready"},
                {"proof_action": False, "phase": 0.1, "position": "(0.00, 0.12, 0.00)"},
                {"proof_action": True, "phase": 0.2, "position": "(0.00, 0.21, 0.00)"},
                {"proof_action": True, "phase": 0.3, "position": "(0.00, 0.24, 0.00)"},
            ]
        results = iter(pipeline_results)


        def fake(argv, timeout, log_path, cwd=None, label="command"):
            Path(log_path).parent.mkdir(parents=True, exist_ok=True)
            if label == "pipeline-command":
                command = argv[argv.index("--runtime-path") + 2]
                Path(log_path).write_text(json.dumps(TestVerify._pipeline_payload(command, next(results))))
            elif label == "ffprobe":
                Path(log_path).write_text(ffprobe_duration)
            else:
                Path(log_path).write_text("ok")
            return _ok_run(
                exit=ffmpeg_exit if label == "ffmpeg" else 0,
                argv=list(argv),
                log=str(log_path),
            )

        return fake

    def _run(self, fd, fake_run, spawn, **extra):
        frames = Path(fd) / "frames"
        make_frames(frames, 450)
        output = Path(fd) / "proof.mp4"
        receipt = Path(fd) / "dev-proof.json"
        base = dict(
            timeout=120,
            probe_timeout=5,
            unity_cli="/path/unity",
            development_player="/path/dev",
            pipeline_runtime_path="/path/dev.app",
            frames=str(frames),
            output=str(output),
            receipt=str(receipt),
        )
        base.update(extra)
        with mock.patch("proof_loop.spawn_live", return_value=spawn):
            with mock.patch("proof_loop.run_bounded", side_effect=fake_run):
                code = pl.cmd_verify(ns(**base), ["verify"])
        return code, json.loads(receipt.read_text())

    def test_player_timeout_sets_124_and_kills(self):
        killed = []
        with tempfile.TemporaryDirectory() as fd:
            frames = Path(fd) / "frames"
            make_frames(frames, 450)
            output = Path(fd) / "proof.mp4"
            receipt = Path(fd) / "dev-proof.json"
            args = ns(
                timeout=120,
                probe_timeout=5,
                unity_cli="/path/unity",
                development_player="/path/dev",
                pipeline_runtime_path="/path/dev.app",
                frames=str(frames),
                output=str(output),
                receipt=str(receipt),
            )
            with mock.patch("proof_loop.spawn_live", return_value=self._TimeoutPlayer()):
                with mock.patch("proof_loop.run_bounded", side_effect=self._fake_run()):
                    with mock.patch("proof_loop._kill_pgid", side_effect=lambda pid: killed.append(pid)):
                        code = pl.cmd_verify(args, ["verify"])
            data = json.loads(receipt.read_text())
            self.assertEqual(code, 2)
            self.assertEqual(data["player_exit"], 124)
            self.assertEqual(killed, [777])

    def test_ffmpeg_encode_failure(self):
        with tempfile.TemporaryDirectory() as fd:
            code, data = self._run(
                fd,
                fake_run=self._fake_run(ffmpeg_exit=1),
                spawn=TestVerify._FakePlayer(),
            )
            self.assertEqual(code, 2)
            self.assertTrue(any("ffmpeg encode failed" in e for e in data["errors"]))

    def test_ffprobe_duration_missing(self):
        with tempfile.TemporaryDirectory() as fd:
            code, data = self._run(
                fd,
                fake_run=self._fake_run(ffprobe_duration=""),
                spawn=TestVerify._FakePlayer(),
            )
            self.assertEqual(code, 2)
            self.assertTrue(any("did not report a duration" in e for e in data["errors"]))

    def test_ffprobe_duration_off(self):
        with tempfile.TemporaryDirectory() as fd:
            code, data = self._run(
                fd,
                fake_run=self._fake_run(ffprobe_duration="20.0\n"),
                spawn=TestVerify._FakePlayer(),
            )
            self.assertEqual(code, 2)
            self.assertTrue(any("not ~15s" in e for e in data["errors"]))

    def test_action_no_state_change(self):
        state = {"proof_action": False, "phase": 0.1, "position": "(0.00, 0.12, 0.00)"}
        with tempfile.TemporaryDirectory() as fd:
            code, data = self._run(
                fd,
                fake_run=self._fake_run(
                    pipeline_results=[
                        {"status": "ready"},
                        {"status": "ready"},
                        state,
                        state,
                        state,
                    ]
                ),
                spawn=TestVerify._FakePlayer(),
            )
            self.assertEqual(code, 2)
            self.assertTrue(any("action did not change" in e for e in data["errors"]))

    def test_verify_waits_for_pipeline_and_records_wait(self):
        calls = {"pipeline": 0}
        fallback = self._fake_run()

        def fake_run(argv, timeout, log_path, cwd=None, label="command"):
            if label == "pipeline-command" and calls["pipeline"] == 0:
                calls["pipeline"] += 1
                Path(log_path).parent.mkdir(parents=True, exist_ok=True)
                Path(log_path).write_text(json.dumps({
                    "success": False,
                    "errors": [{"code": "COMMAND_FAILED", "message": "not ready"}],
                }))
                return _ok_run(argv=list(argv), log=str(log_path), exit=6)
            if label == "pipeline-command":
                calls["pipeline"] += 1
            return fallback(argv, timeout, log_path, cwd, label)

        with tempfile.TemporaryDirectory() as fd:
            code, data = self._run(fd, fake_run=fake_run, spawn=TestVerify._FakePlayer())
            self.assertEqual(code, 0)
            self.assertTrue(data["pipeline_ready"])
            self.assertGreater(data["pipeline_wait_seconds"], 0.0)
            self.assertEqual(len(data["probes"]), 4)


class TestVerifyPipelineWait(unittest.TestCase):
    @staticmethod
    def _payload(success, result=None, message="not ready"):
        if success:
            return TestVerify._pipeline_payload("runtime_status", result or {"status": "ready"})
        return {"success": False, "errors": [{"code": "COMMAND_FAILED", "message": message}]}

    def test_ready_returns_runtime_status(self):
        def fake_run(argv, timeout, log_path, cwd=None, label="command"):
            Path(log_path).parent.mkdir(parents=True, exist_ok=True)
            Path(log_path).write_text(json.dumps(self._payload(True)))
            return _ok_run(argv=list(argv), log=str(log_path))

        with mock.patch("proof_loop.run_bounded", side_effect=fake_run) as run:
            ready = pl._wait_for_pipeline("/path/unity", "/path/dev.app", 1.0, 5, "/tmp/pipeline")
        self.assertEqual(ready["data"]["result"]["status"], "ready")
        self.assertIn("--runtime-path", run.call_args.args[0])

    def test_not_ready_retries_then_succeeds(self):
        calls = {"n": 0}

        def fake_run(argv, timeout, log_path, cwd=None, label="command"):
            calls["n"] += 1
            Path(log_path).parent.mkdir(parents=True, exist_ok=True)
            Path(log_path).write_text(json.dumps(self._payload(calls["n"] > 1)))
            return _ok_run(argv=list(argv), log=str(log_path), exit=0 if calls["n"] > 1 else 6)

        with mock.patch("proof_loop.run_bounded", side_effect=fake_run):
            with mock.patch("proof_loop.time.sleep"):
                ready = pl._wait_for_pipeline("/path/unity", "/path/dev.app", 1.0, 5, "/tmp/pipeline")
        self.assertIsNotNone(ready)
        self.assertEqual(calls["n"], 2)

    def test_never_ready_is_bounded(self):
        def fake_run(argv, timeout, log_path, cwd=None, label="command"):
            Path(log_path).parent.mkdir(parents=True, exist_ok=True)
            Path(log_path).write_text(json.dumps(self._payload(False)))
            return _ok_run(argv=list(argv), log=str(log_path), exit=6)

        with mock.patch("proof_loop.run_bounded", side_effect=fake_run):
            ready = pl._wait_for_pipeline("/path/unity", "/path/dev.app", 0, 5, "/tmp/pipeline")
        self.assertIsNone(ready)

class TestReleaseSessionExtra(unittest.TestCase):
    class _FakePlayer:
        pid = 555

    def test_start_records_player_log(self):
        with mock.patch("proof_loop.subprocess.Popen", return_value=self._FakePlayer()):
            with tempfile.TemporaryDirectory() as fd:
                receipt = Path(fd) / "rs.json"
                args = ns(timeout=60, action="start", player="/path/release", player_args=["--bridge", "9080"], inspector="human", receipt=str(receipt))
                self.assertEqual(pl.cmd_release_session(args, ["release-session", "start"]), 0)
                data = json.loads(receipt.read_text())
                self.assertEqual(data["player_log"], str(Path(fd) / "release-session-player.log"))

    def test_status_plain_no_expect(self):
        with tempfile.TemporaryDirectory() as fd:
            receipt = Path(fd) / "rs.json"
            pl._write_json(receipt, {"pid": 555, "started_at": 1})
            with mock.patch("proof_loop._pid_alive", return_value=True):
                args = ns(timeout=5, action="status", receipt=str(receipt), expect_alive=False)
                self.assertEqual(pl.cmd_release_session(args, ["release-session", "status"]), 0)

    def test_status_receipt_missing(self):
        with tempfile.TemporaryDirectory() as fd:
            args = ns(timeout=5, action="status", receipt=str(Path(fd) / "nope.json"), expect_alive=False)
            self.assertEqual(pl.cmd_release_session(args, ["release-session", "status"]), 2)

    def test_stop_no_pid(self):
        with tempfile.TemporaryDirectory() as fd:
            receipt = Path(fd) / "rs.json"
            pl._write_json(receipt, {"record_type": "release-session/start"})
            args = ns(timeout=10, action="stop", receipt=str(receipt), require_overlap=None)
            self.assertEqual(pl.cmd_release_session(args, ["release-session", "stop"]), 2)

    def test_stop_unreadable_overlap(self):
        with tempfile.TemporaryDirectory() as fd:
            receipt = Path(fd) / "rs.json"
            pl._write_json(receipt, {"pid": 555, "started_at": 1})
            args = ns(timeout=10, action="stop", receipt=str(receipt), require_overlap=str(Path(fd) / "nope.json"))
            self.assertEqual(pl.cmd_release_session(args, ["release-session", "stop"]), 2)

    def test_unknown_action(self):
        with tempfile.TemporaryDirectory() as fd:
            receipt = Path(fd) / "rs.json"
            pl._write_json(receipt, {"pid": 555, "started_at": 1})
            args = ns(timeout=5, action="frobnicate", receipt=str(receipt))
            self.assertEqual(pl.cmd_release_session(args, ["release-session", "frobnicate"]), 2)


class TestPublishSmokeExtra(unittest.TestCase):
    def _validate_target(self, fd):
        make_host_layout(fd, "claude")
        return Path(fd)

    def test_validate_host_missing_components(self):
        with tempfile.TemporaryDirectory() as fd:
            t = Path(fd)
            errors = pl._validate_host(str(t), pl.HOSTS["claude"], "claude")
            joined = " ".join(errors)
            self.assertTrue(any("guide" in e for e in errors))
            self.assertTrue(any("manifest" in e for e in errors))
            self.assertTrue(any("staged source" in e for e in errors))
            self.assertIn("asset-gen SKILL.md missing", joined)
            self.assertIn(".unity-skills-publish.json missing", joined)

    def test_validate_host_receipt_mismatch(self):
        with tempfile.TemporaryDirectory() as fd:
            t = self._validate_target(fd)
            receipt = t / ".unity-skills-publish.json"
            d = json.loads(receipt.read_text())
            d["host"] = "codex"
            d["engine"] = "godot"
            d["version"] = 2
            d["runtime_asset_dir"] = "Assets/Other"
            pl._write_json(receipt, d)
            errors = pl._validate_host(str(t), pl.HOSTS["claude"], "claude")
            self.assertTrue(any("host mismatch" in e for e in errors))
            self.assertTrue(any("engine != unity" in e for e in errors))
            self.assertTrue(any("version != 1" in e for e in errors))
            self.assertTrue(any("runtime_asset_dir" in e for e in errors))

    def test_validate_host_managed_issue(self):
        with tempfile.TemporaryDirectory() as fd:
            t = self._validate_target(fd)
            (t / "unity.md").write_text("has ${UNRESOLVED} token\n")
            receipt = t / ".unity-skills-publish.json"
            d = json.loads(receipt.read_text())
            d["managed"]["nonexistent.md"] = "abc"
            pl._write_json(receipt, d)
            errors = pl._validate_host(str(t), pl.HOSTS["claude"], "claude")
            self.assertTrue(any("managed path missing" in e for e in errors))
            self.assertTrue(any("unresolved token" in e for e in errors))

    def test_validate_host_ignores_guide_guards_and_prose(self):
        with tempfile.TemporaryDirectory() as fd:
            t = self._validate_target(fd)
            (t / "unity.md").write_text(
                "BIND: ${UNITY_CLI:?set UNITY_CLI}\n"
                "BIND: ${RUN_ROOT:?set RUN_ROOT}\n"
                "Scan for unresolved `${...}` tokens.\n"
            )
            receipt = t / ".unity-skills-publish.json"
            d = json.loads(receipt.read_text())
            d["managed"]["unity.md"] = pl.sha256_file(t / "unity.md")
            pl._write_json(receipt, d)
            errors = pl._validate_host(str(t), pl.HOSTS["claude"], "claude")
            self.assertFalse(any("unresolved token" in e for e in errors))

    def test_validate_host_flags_unresolved_token_in_rendered_doc(self):
        with tempfile.TemporaryDirectory() as fd:
            t = self._validate_target(fd)
            skill = t / pl.HOSTS["claude"]["skills_dir"] / "asset-gen" / "SKILL.md"
            skill.write_text("Use ${MISSING_TOKEN} here.\n")
            receipt = t / ".unity-skills-publish.json"
            d = json.loads(receipt.read_text())
            d["managed"][str(skill.relative_to(t))] = pl.sha256_file(skill)
            pl._write_json(receipt, d)
            errors = pl._validate_host(str(t), pl.HOSTS["claude"], "claude")
            self.assertTrue(any("unresolved token" in e for e in errors))

    def test_validate_host_managed_empty(self):
        with tempfile.TemporaryDirectory() as fd:
            t = self._validate_target(fd)
            receipt = t / ".unity-skills-publish.json"
            d = json.loads(receipt.read_text())
            d["managed"] = {}
            pl._write_json(receipt, d)
            errors = pl._validate_host(str(t), pl.HOSTS["claude"], "claude")
            self.assertTrue(any("managed map empty" in e for e in errors))

    def test_validate_host_harness_missing(self):
        with tempfile.TemporaryDirectory() as fd:
            t = Path(fd)
            make_host_layout(t, "omp")
            (t / ".omp" / "agents" / "proof.md").unlink()
            errors = pl._validate_host(str(t), pl.HOSTS["omp"], "omp")
            self.assertIn("harness .omp/agents/proof.md missing", errors)

    def test_validate_host_harness_only_needs_no_proof_loop(self):
        with tempfile.TemporaryDirectory() as fd:
            t = Path(fd)
            make_host_layout(t, "omp")
            receipt = t / ".unity-skills-publish.json"
            d = json.loads(receipt.read_text())
            d["layers"] = ["harness"]
            d["managed"].pop("unity.md")
            pl._write_json(receipt, d)
            (t / "unity.md").unlink()
            (t / "AGENTS.md").unlink()
            self.assertEqual(pl._validate_host(str(t), pl.HOSTS["omp"], "omp"), [])

    def test_publish1_failure(self):
        with mock.patch("proof_loop.run_bounded", return_value=_ok_run(exit=1)):
            with tempfile.TemporaryDirectory() as fd:
                args = ns(timeout=300, per_publish_timeout=60, publisher="./publish.sh", root=str(Path(fd) / "smoke"))
                self.assertEqual(pl.cmd_publish_smoke(args, ["publish-smoke"]), 2)

    def test_publish2_failure(self):
        with mock.patch("proof_loop.run_bounded", side_effect=make_smoke_fake(second_exit=1)):
            with tempfile.TemporaryDirectory() as fd:
                args = ns(timeout=300, per_publish_timeout=60, publisher="./publish.sh", root=str(Path(fd) / "smoke"))
                self.assertEqual(pl.cmd_publish_smoke(args, ["publish-smoke"]), 2)

    def test_validate1_failure(self):
        with mock.patch("proof_loop.run_bounded", side_effect=make_smoke_fake()):
            with mock.patch("proof_loop._validate_host", return_value=["boom"]):
                with tempfile.TemporaryDirectory() as fd:
                    args = ns(timeout=300, per_publish_timeout=60, publisher="./publish.sh", root=str(Path(fd) / "smoke"))
                    self.assertEqual(pl.cmd_publish_smoke(args, ["publish-smoke"]), 2)

    def test_validate2_failure(self):
        calls = {"n": 0}

        def vh(target, cfg, host):
            calls["n"] += 1
            return [] if calls["n"] == 1 else ["validate2 boom"]

        with mock.patch("proof_loop.run_bounded", side_effect=make_smoke_fake()):
            with mock.patch("proof_loop._validate_host", side_effect=vh):
                with tempfile.TemporaryDirectory() as fd:
                    args = ns(timeout=300, per_publish_timeout=60, publisher="./publish.sh", root=str(Path(fd) / "smoke"))
                    self.assertEqual(pl.cmd_publish_smoke(args, ["publish-smoke"]), 2)

    def test_inventory_changed(self):
        with mock.patch("proof_loop.run_bounded", side_effect=make_smoke_fake(mutate_second=True)):
            with tempfile.TemporaryDirectory() as fd:
                args = ns(timeout=300, per_publish_timeout=60, publisher="./publish.sh", root=str(Path(fd) / "smoke"))
                code = pl.cmd_publish_smoke(args, ["publish-smoke"])
                self.assertEqual(code, 2)

    def test_sentinel_changed(self):
        with mock.patch("proof_loop.run_bounded", side_effect=make_smoke_fake(break_sentinel=True)):
            with tempfile.TemporaryDirectory() as fd:
                args = ns(timeout=300, per_publish_timeout=60, publisher="./publish.sh", root=str(Path(fd) / "smoke"))
                self.assertEqual(pl.cmd_publish_smoke(args, ["publish-smoke"]), 2)


class TestParserAndCleanupExtra(unittest.TestCase):
    def test_build_parser_lists_subcommands(self):
        p = pl.build_parser()
        self.assertEqual(p.prog, "proof_loop.py")
    def test_main_dispatch(self):
        with tempfile.TemporaryDirectory() as fd:
            root = Path(fd) / "root"
            proj = root / "proj"
            code = pl.main(["init", "--timeout", "10", "--run-root", str(root), "--project", str(proj)])
            self.assertEqual(code, 0)
            self.assertTrue((root / pl.MARKER_NAME).exists())

    def test_cleanup_oserror_paths(self):
        with tempfile.TemporaryDirectory() as fd:
            rr = Path(fd) / "rr"
            rr.mkdir()
            pl._write_json(rr / pl.MARKER_NAME, {"version": 1, "run_root": str(rr)})
            with mock.patch("proof_loop._stop_recorded_children", return_value=[]):
                with mock.patch.object(Path, "unlink", side_effect=OSError("unlink fail")):
                    with mock.patch("proof_loop.shutil.rmtree", side_effect=OSError("rmtree fail")):
                        code = pl.cmd_cleanup(ns(timeout=50, run_root=str(rr)), ["cleanup"])
            self.assertEqual(code, 0)

    def test_stop_recorded_children_stops_players(self):
        with tempfile.TemporaryDirectory() as fd:
            rr = Path(fd) / "rr"
            rr.mkdir()
            pl._write_json(rr / "release-session.json", {"pid": 111, "record_type": "release-session/start"})
            pl._write_json(rr / "dev-proof.json", {"player_pid": 222, "record_type": "verify"})
            pl._write_json(rr / "cmd.record.json", {"pid": 333, "record_type": "command"})
            killed = []
            with mock.patch("proof_loop._pid_alive", return_value=True):
                with mock.patch("proof_loop._kill_pgid", side_effect=lambda pid: killed.append(pid)):
                    with mock.patch("proof_loop._reap", side_effect=lambda pid: None):
                        stopped = pl._stop_recorded_children(rr)
            self.assertEqual(stopped, [111, 222, 333])

    def test_pipeline_ok_accepts_both_envelopes(self):
        self.assertTrue(pl._pipeline_ok({"success": True, "data": {"success": True, "result": {}}}))  # <=0.6
        self.assertTrue(pl._pipeline_ok({"success": True, "data": {"command": "x", "result": {}}}))  # 0.7
        self.assertFalse(pl._pipeline_ok({"success": True, "data": {"success": False}}))
        self.assertFalse(pl._pipeline_ok({"success": False, "data": {"result": {}}}))


class TestPublishLayerSwitch(unittest.TestCase):
    def test_dropping_a_layer_leaves_no_empty_dirs(self):
        publish = str(TESTS_DIR.parent / "publish.sh")
        with tempfile.TemporaryDirectory() as fd:
            for layers in ("proof-loop,harness", "proof-loop"):
                subprocess.run([publish, "--agent", "omp", "--layers", layers, fd],
                               check=True, capture_output=True, timeout=120)
            empty = [str(p.relative_to(fd)) for p in Path(fd).rglob("*") if p.is_dir() and not any(p.iterdir())]
            self.assertEqual(empty, [])
            self.assertFalse((Path(fd) / ".omp" / "agents").exists())


if __name__ == "__main__":
    unittest.main()
