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
    cfg = pl.HOSTS[host]
    target = Path(target)
    target.mkdir(parents=True, exist_ok=True)
    (target / "unity.md").write_text("# unity guide\n")
    (target / cfg["manifest"]).write_text("# manifest\n")
    skill_dir = target / cfg["skills_dir"] / "asset-gen"
    skill_dir.mkdir(parents=True, exist_ok=True)
    (skill_dir / "SKILL.md").write_text("# asset-gen skill\n")
    sr = target / ".unity-skills" / "source"
    (sr / "Runtime").mkdir(parents=True, exist_ok=True)
    (sr / "Editor").mkdir(parents=True, exist_ok=True)
    (sr / "Runtime" / "UnityBridge.cs").write_text("// bridge\n")
    (sr / "Runtime" / "UnityBridge.asmdef").write_text('{"name":"UnityBridge"}\n')
    (sr / "Runtime" / "ProofGame.cs").write_text("// proof\n")
    (sr / "Editor" / "SceneBuilder.cs").write_text("// builder\n")
    (sr / "Editor" / "UnitySkills.Editor.asmdef").write_text('{"name":"UnitySkills.Editor"}\n')
    managed = {}
    cands = [
        target / "unity.md",
        target / cfg["manifest"],
        skill_dir / "SKILL.md",
        sr / "Runtime" / "UnityBridge.cs",
        sr / "Runtime" / "UnityBridge.asmdef",
        sr / "Runtime" / "ProofGame.cs",
        sr / "Editor" / "SceneBuilder.cs",
        sr / "Editor" / "UnitySkills.Editor.asmdef",
    ]
    for p in cands:
        managed[str(p.relative_to(target))] = pl.sha256_file(p)
    pl._write_json(
        target / ".unity-skills-publish.json",
        {
            "version": 1,
            "host": host,
            "engine": "unity",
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
        with mock.patch("proof_loop.subprocess.Popen", return_value=self._FakePlayer()):
            with tempfile.TemporaryDirectory() as fd:
                receipt = Path(fd) / "rs.json"
                args = ns(timeout=60, action="start", player="/path/release", player_args=["--bridge", "9080"], inspector="human", receipt=str(receipt))
                code = pl.cmd_release_session(args, ["release-session", "start"])
                self.assertEqual(code, 0)
                data = json.loads(receipt.read_text())
                self.assertEqual(data["pid"], 555)
                self.assertEqual(data["player_argv"], ["/path/release", "--bridge", "9080"])
                self.assertEqual(data["inspector"], "human")
                self.assertGreater(data["guard_until"], data["started_at"])
                self.assertEqual(data["guard_seconds"], 60)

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

    def test_verify_chain_passes_with_mocks(self):
        replies = iter(
            [
                {"ok": True, "frame": 0},
                {"ok": True, "state": {"n": 1}},
                {"ok": True},
                {"ok": True, "state": {"n": 2}},
            ]
        )

        def _connect(*a, **k):
            return self._FakeSock(next(replies))

        def fake_run(argv, timeout, log_path, cwd=None, label="command"):
            Path(log_path).parent.mkdir(parents=True, exist_ok=True)
            if label == "ffprobe":
                Path(log_path).write_text("15.0\n")
            else:
                Path(log_path).write_text("ok")
            return {"argv": list(argv), "timeout": timeout, "log": str(log_path), "pid": 1, "exit": 0, "timed_out": False, "duration": 0.1}

        with tempfile.TemporaryDirectory() as fd:
            frames = Path(fd) / "frames"
            make_frames(frames, 450)
            output = Path(fd) / "proof.mp4"
            receipt = Path(fd) / "dev-proof.json"
            with mock.patch("proof_loop.spawn_live", return_value=self._FakePlayer()):
                with mock.patch("proof_loop.socket.create_connection", side_effect=_connect):
                    with mock.patch("proof_loop.run_bounded", side_effect=fake_run):
                        args = ns(timeout=120, probe_timeout=5, development_player="/path/dev", bridge_port=9080, frames=str(frames), output=str(output), receipt=str(receipt))
                        code = pl.cmd_verify(args, ["verify"])
            self.assertEqual(code, 0)
            data = json.loads(receipt.read_text())
            self.assertEqual(data["exit"], 0)
            self.assertEqual(data["probe_duration"], 15.0)
            self.assertEqual(data["player_pid"], 777)


if __name__ == "__main__":
    unittest.main()
