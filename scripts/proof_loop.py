#!/usr/bin/env python3
"""proof_loop.py -- finite-time Unity proof-loop runner (UNI-300).

Subcommands: init, command, publish-smoke, packages, install-source, probe,
verify, release-session, cleanup. Python standard library only. Every
subcommand records argv, timeout, exit code, duration, child PID (where
applicable), and a focused log path. Children are stopped only by recorded
PID/process group, never by name; only recorded children are stopped.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

MARKER_NAME = ".proof-loop-root"
LOCK_REL = "Packages/packages-lock.json"
SOURCE_REPO_ROOT = Path(__file__).resolve().parent.parent
# macOS 26: the player renders only while its window is unoccluded, so keep it
# fullscreen so the launch window is not covered -> Metal drawable stays available.
MACOS_FULLSCREEN_FLAGS = ["-screen-fullscreen", "1", "-screen-width", "1280", "-screen-height", "720"]

# Host -> consumer manifest + skills location (mirrors publish.sh).
HOSTS = {
    "claude": {"manifest": "CLAUDE.md", "skills_dir": ".claude/skills"},
    "codex": {"manifest": "AGENTS.md", "skills_dir": ".agents/skills"},
    "opencode": {"manifest": "AGENTS.md", "skills_dir": ".opencode/skills"},
    "omp": {"manifest": "AGENTS.md", "skills_dir": ".omp/skills"},
}

STAGED_SOURCE_REQUIRED = [
    ".unity-skills/source/Runtime/UnityBridge.cs",
    ".unity-skills/source/Runtime/UnityBridge.asmdef",
    ".unity-skills/source/Runtime/Pipeline/ProofPipelineBootstrap.cs",
    ".unity-skills/source/Runtime/Pipeline/ProofPipelineCommands.cs",
    ".unity-skills/source/Runtime/ProofGame.cs",
    ".unity-skills/source/Runtime/Pipeline/UnitySkills.Pipeline.asmdef",
    ".unity-skills/source/Editor/SceneBuilder.cs",
    ".unity-skills/source/Editor/UnitySkills.Editor.asmdef",
]

MANAGED_SUBDIRS = ("Runtime", "Editor")
# BIND-ENV receipt keys resolved from environment variables (ROADMAP BIND-ENV).
# A missing value is written as a documented pending marker (late-resolve
# contract), never a fabricated live value. Editor version/architecture and the
# project-creation template are late-resolved bindings only runtime discovery
# can fill; the connected bootstrap appends them after discovery.
BIND_ENV_ENV_KEYS = (
    ("UNITY_CLI", "UNITY_CLI"),
    ("UNITY_BUILD_TARGET", "UNITY_BUILD_TARGET"),
    ("GLTFAST_PACKAGE", "GLTFAST_PACKAGE"),
    ("NEWTONSOFT_PACKAGE", "NEWTONSOFT_PACKAGE"),
    ("UNITY_PROJECT_TEMPLATE", "UNITY_PROJECT_TEMPLATE"),
)
LATE_BINDING_KEYS = ("UNITY_EDITOR_VERSION", "UNITY_EDITOR_ARCH", "UNITY_TEMPLATE")
EXECUTABLE_BINDINGS = (("FFMPEG", "ffmpeg"), ("FFPROBE", "ffprobe"))
BINDING_PENDING = "__PENDING__"

# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _load_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _is_valid_json(path):
    return _load_json(path) is not None


def _write_json(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2, sort_keys=True)
        f.write("\n")
    os.replace(tmp, path)


def _is_empty(value):
    return value is None or str(value).strip() == ""


def _strict_descendant(child, parent):
    """True when child resolves strictly inside parent (never equal)."""
    try:
        rel = Path(child).resolve().relative_to(Path(parent).resolve())
        return str(rel) != "."
    except (ValueError, OSError):
        return False


def _has_unresolved_token(text):
    """True when text contains a genuinely unresolved `${...}` placeholder.

    Shell-parameter guards (`${VAR:?message}`) and the doc-literal `${...}`
    in the verbatim guide are intentional shell syntax, not unresolved tokens.
    Any other `${...}` — a bare `${IDENTIFIER}` left unsubstituted in a
    rendered doc — is unresolved.
    """
    for m in re.finditer(r"\$\{([^{}]*)\}", text):
        inner = m.group(1)
        if inner == "..." or re.match(r"[A-Za-z_][A-Za-z0-9_]*:", inner):
            continue
        return True
    return False


def _record_base(record_type, argv, timeout):
    return {
        "version": 1,
        "record_type": record_type,
        "subcommand": record_type,
        "argv": list(argv),
        "timeout": timeout,
        "duration": None,
        "exit": None,
    }

def _write_bind_env(env_path, run_root, project):
    """Write the full BIND-ENV receipt into environment.txt (ROADMAP BIND-ENV).

    Values come from env vars and resolvable executables WITHOUT running Unity.
    Bindings only knowable at runtime are recorded as BINDING_PENDING; the
    connected bootstrap appends them after editor discovery.
    """
    env_path = Path(env_path)
    existing = {}
    if env_path.exists():
        for line in env_path.read_text().splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                existing[k] = v
    existing.update({"UNITY_PROJECT": str(project), "RUN_ROOT": str(run_root)})
    for key, env_name in BIND_ENV_ENV_KEYS:
        if key not in existing:
            existing[key] = os.environ.get(env_name, "") or BINDING_PENDING
    for key in LATE_BINDING_KEYS:
        if key not in existing:
            existing[key] = BINDING_PENDING
    for key, exe in EXECUTABLE_BINDINGS:
        if key not in existing:
            existing[key] = shutil.which(exe) or BINDING_PENDING
    env_path.write_text("".join(f"{k}={v}\n" for k, v in sorted(existing.items())))
    return existing


def _subset(rec):
    return {
        k: rec.get(k)
        for k in ("argv", "timeout", "exit", "duration", "pid", "timed_out")
    }


def _elapsed(start):
    return round(time.monotonic() - start, 3)


def _kill_pgid(pgid, grace=2.0):
    """SIGTERM then SIGKILL a recorded process group; never by name."""
    try:
        os.killpg(pgid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        pass
    deadline = time.monotonic() + grace
    while time.monotonic() < deadline:
        try:
            os.killpg(pgid, 0)
        except (ProcessLookupError, PermissionError):
            return
        time.sleep(0.05)
    try:
        os.killpg(pgid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def run_bounded(argv, timeout, log_path, cwd=None, label="command"):
    """Run argv with a finite timeout; stop only the recorded PID's group."""
    log_path = Path(log_path)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    start = time.monotonic()
    rec = {
        "version": 1,
        "record_type": label,
        "subcommand": label,
        "argv": list(argv),
        "timeout": timeout,
        "log": str(log_path),
        "pid": None,
    }
    try:
        with open(log_path, "w", encoding="utf-8") as lf:
            proc = subprocess.Popen(
                list(argv),
                cwd=cwd,
                stdout=lf,
                stderr=lf,
                start_new_session=True,
            )
            rec["pid"] = proc.pid
            try:
                rec["exit"] = proc.wait(timeout=timeout)
                rec["timed_out"] = False
            except subprocess.TimeoutExpired:
                _kill_pgid(proc.pid)
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    pass
                rec["exit"] = 124
                rec["timed_out"] = True
    except FileNotFoundError:
        rec["exit"] = 127
        rec["timed_out"] = False
    rec["duration"] = _elapsed(start)
    _write_json(str(log_path) + ".record.json", rec)
    return rec


def spawn_live(argv, log_path, cwd=None):
    """Spawn a detached-session child and return immediately with its PID."""
    log_path = Path(log_path)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    lf = open(log_path, "w", encoding="utf-8")
    try:
        proc = subprocess.Popen(
            list(argv),
            cwd=cwd,
            stdout=lf,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    except BaseException:
        lf.close()
        raise
    lf.close()
    return proc


def _pid_alive(pid):
    """True while the recorded PID exists and has not been reaped."""
    if not pid:
        return False
    try:
        res = os.waitpid(pid, os.WNOHANG)
    except ChildProcessError:
        # Not our child (spawned by a different proof_loop invocation).
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
    except OSError:
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
    if res[0] == 0:
        return True
    return False


def _reap(pid):
    try:
        os.waitpid(pid, 0)
    except (ChildProcessError, OSError):
        pass


# --------------------------------------------------------------------------
# init
# --------------------------------------------------------------------------


def cmd_init(args, argv):
    start = time.monotonic()
    timeout = args.timeout
    rec = _record_base("init", argv, timeout)
    problems = []
    run_root, project = args.run_root, args.project

    if _is_empty(run_root):
        problems.append("run-root is empty")
    else:
        rr = Path(run_root).resolve()
        if str(rr) == "/":
            problems.append("run-root is the filesystem root")
        if str(rr) == str(SOURCE_REPO_ROOT):
            problems.append("run-root is the source repository")
        if not _is_empty(project) and str(Path(project).resolve()) == str(rr):
            problems.append("run-root equals the consumer project")

    if _is_empty(project):
        problems.append("project is empty")
    else:
        pr = Path(project).resolve()
        if str(pr) == "/":
            problems.append("project is the filesystem root")
        if str(pr) == str(SOURCE_REPO_ROOT):
            problems.append("project is the source repository")
        if not _is_empty(run_root) and not _strict_descendant(pr, Path(run_root).resolve()):
            problems.append("project is outside the marked run root")

    if problems:
        rec["errors"] = problems
        rec["exit"] = 2
        rec["duration"] = _elapsed(start)
        print(json.dumps(rec))
        return 2

    rr = Path(run_root).resolve()
    pr = Path(project).resolve()
    rr.mkdir(parents=True, exist_ok=True)
    marker = rr / MARKER_NAME
    if not marker.exists():
        _write_json(marker, {"version": 1, "run_root": str(rr), "created_at": time.time()})

    env = rr / "environment.txt"
    _write_bind_env(env, rr, pr)

    rec.update(
        {
            "run_root": str(rr),
            "project": str(pr),
            "marker": str(marker),
            "exit": 0,
            "duration": _elapsed(start),
        }
    )
    _write_json(rr / "init.json", rec)
    print(json.dumps(rec))
    return 0


# --------------------------------------------------------------------------
# command
# --------------------------------------------------------------------------


def cmd_command(args, argv):
    child_argv = list(args.argv)
    if child_argv and child_argv[0] == "--":
        child_argv = child_argv[1:]
    if not child_argv:
        rec = _record_base("command", argv, args.timeout)
        rec["errors"] = ["empty argv after --"]
        rec["exit"] = 2
        print(json.dumps(rec))
        return 2
    rec = run_bounded(child_argv, args.timeout, args.log, cwd=args.cwd, label="command")
    print(json.dumps(rec))
    return rec["exit"]


# --------------------------------------------------------------------------
# publish-smoke
# --------------------------------------------------------------------------


HARNESS_ROSTER = ("camera-lights", "director", "engineer", "proof", "props", "set-builder", "staging")
SCENARIO_TOOLS = ("kimodo/loop_trim.py", "kimodo/remote/bvh2fbx.py", "voice/gen_voice.py", "proof/mux_audio.py")


def _validate_host(target, cfg, host):
    errors = []
    target = Path(target)
    receipt = _load_json(target / ".unity-skills-publish.json")
    # Receipts from before layers existed only carried the proof-loop payload.
    layers = (receipt or {}).get("layers") or ["proof-loop"]
    if "proof-loop" in layers or host != "omp":
        if not (target / cfg["manifest"]).exists():
            errors.append("host manifest %s missing" % cfg["manifest"])
    if "proof-loop" in layers:
        if not (target / "unity.md").exists():
            errors.append("guide unity.md missing")
        for rel in STAGED_SOURCE_REQUIRED:
            if not (target / rel).exists():
                errors.append("staged source %s missing" % rel)
        if not (target / cfg["skills_dir"] / "asset-gen" / "SKILL.md").exists():
            errors.append("asset-gen SKILL.md missing")
    if "harness" in layers:
        required = [
            "%s/unity-video-proof/SKILL.md" % cfg["skills_dir"],
            "tools/unity-harness/unity-watchdog.sh",
            "tools/unity-harness/proof/motion_check.py",
            "tools/unity-harness/proof.sh",
            ".unity-skills/source/Editor/Harness/ProofRecorder.cs",
        ]
        if host == "omp":
            required += [".omp/rules/unity-harness.md", ".omp/rules/unity-coordinator.md"]
            required += [".omp/agents/%s.md" % name for name in HARNESS_ROSTER]
        for rel in required:
            if not (target / rel).exists():
                errors.append("harness %s missing" % rel)
    if "scenario" in layers:
        required = ["%s/scenario-video-proof/SKILL.md" % cfg["skills_dir"]]
        required += ["tools/unity-harness/scenario/%s" % rel for rel in SCENARIO_TOOLS]
        for rel in required:
            if not (target / rel).exists():
                errors.append("scenario %s missing" % rel)

    if receipt is None:
        errors.append(".unity-skills-publish.json missing/unreadable")
        return errors
    if receipt.get("host") != host:
        errors.append("receipt host mismatch")
    if receipt.get("engine") != "unity":
        errors.append("receipt engine != unity")
    if receipt.get("version") != 1:
        errors.append("receipt version != 1")
    if receipt.get("runtime_asset_dir") != "Assets/Game/GameAssets":
        errors.append("receipt runtime_asset_dir mismatch")
    managed = receipt.get("managed", {})
    if not isinstance(managed, dict) or not managed:
        errors.append("receipt managed map empty")
    for rel, h in managed.items():
        p = target / rel
        if not p.exists():
            errors.append("managed path missing: %s" % rel)
        elif sha256_file(p) != h:
            errors.append("managed path hash mismatch: %s" % rel)
        if p.suffix in (".md", ".yaml", ".yml", ".json"):
            try:
                text = p.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            if _has_unresolved_token(text):
                errors.append("unresolved token in %s" % rel)
    return errors


def _publish_smoke_host(publisher, host, target, per_timeout):
    cfg = HOSTS[host]
    target = Path(target)
    target.mkdir(parents=True, exist_ok=True)
    errors = []

    r1 = run_bounded(
        [publisher, "--agent", host, "--with-scenario", "--out", str(target)],
        per_timeout,
        str(target / "publish-1.log"),
        label="publish-smoke",
    )
    out = {"publish1": _subset(r1)}
    if r1.get("exit") != 0 or r1.get("timed_out"):
        errors.append(
            "publisher host %s exited %s (timed_out=%s)" % (host, r1.get("exit"), r1.get("timed_out"))
        )
        out["errors"] = errors
        return out

    errs1 = _validate_host(target, cfg, host)
    if errs1:
        errors.extend(errs1)
        out["errors"] = errors
        return out

    receipt1 = _load_json(target / ".unity-skills-publish.json")
    snapshot1 = receipt1.get("managed", {}) if receipt1 else {}

    sentinel = target / ".smoke-sentinel"
    sibling = target / "user-sibling.txt"
    sentinel.write_bytes(b"sentinel-bytes-v1")
    sibling.write_bytes(b"sibling-bytes-v1")
    # The host manifest is seeded once and then user-owned: a user edit must survive.
    manifest = target / cfg["manifest"]
    if manifest.exists():
        manifest.write_bytes(manifest.read_bytes() + b"\n<!-- user edit -->\n")
    manifest_bytes = manifest.read_bytes() if manifest.exists() else None

    # Plain republish: the persisted layers must keep the scenario payload (inventory compared below).
    r2 = run_bounded(
        [publisher, "--agent", host, "--out", str(target)],
        per_timeout,
        str(target / "publish-2.log"),
        label="publish-smoke",
    )
    out["publish2"] = _subset(r2)
    if r2.get("exit") != 0 or r2.get("timed_out"):
        errors.append(
            "re-publish host %s exited %s (timed_out=%s)" % (host, r2.get("exit"), r2.get("timed_out"))
        )
        out["errors"] = errors
        return out

    errs2 = _validate_host(target, cfg, host)
    if errs2:
        errors.extend(errs2)
        out["errors"] = errors
        return out

    receipt2 = _load_json(target / ".unity-skills-publish.json")
    snapshot2 = receipt2.get("managed", {}) if receipt2 else {}
    if isinstance(snapshot1, dict) and snapshot1 != snapshot2:
        errors.append("managed inventory changed between publishes")
    if sentinel.read_bytes() != b"sentinel-bytes-v1" or sibling.read_bytes() != b"sibling-bytes-v1":
        errors.append("sentinel/sibling bytes changed across re-publish")
    if (manifest.read_bytes() if manifest.exists() else None) != manifest_bytes:
        errors.append("user-edited %s changed across re-publish" % cfg["manifest"])

    out["errors"] = errors
    return out


def cmd_publish_smoke(args, argv):
    start = time.monotonic()
    timeout = args.timeout
    per = args.per_publish_timeout
    root = Path(args.root).resolve() if args.root else Path(tempfile.mkdtemp(prefix="publish-smoke-"))
    root.mkdir(parents=True, exist_ok=True)
    rec = _record_base("publish-smoke", argv, timeout)
    rec["publisher"] = args.publisher
    rec["root"] = str(root)
    rec["per_publish_timeout"] = per
    problems = []
    hosts = {}
    for host in sorted(HOSTS):
        result = _publish_smoke_host(args.publisher, host, root / host, per)
        hosts[host] = result
        if result.get("errors"):
            problems.append("%s: %s" % (host, "; ".join(result["errors"])))
    rec["hosts"] = hosts
    rec["errors"] = problems
    rec["exit"] = 2 if problems else 0
    rec["duration"] = _elapsed(start)
    print(json.dumps(rec))
    return rec["exit"]


# --------------------------------------------------------------------------
# packages
# --------------------------------------------------------------------------


def cmd_packages(args, argv):
    start = time.monotonic()
    timeout = args.timeout
    project = Path(args.project).resolve()
    rec = _record_base("packages", argv, timeout)
    rec["project"] = str(project)
    rec["unity_cli"] = args.unity_cli
    manifest = project / "Packages" / "manifest.json"
    rec["manifest"] = str(manifest)
    problems = []

    if not manifest.exists():
        problems.append("Packages/manifest.json missing: %s" % manifest)
    deps_to_add = []
    for spec in args.package:
        if "@" not in spec:
            problems.append("package spec missing '@version': %s" % spec)
            continue
        name, _, version = spec.rpartition("@")
        deps_to_add.append((name, version))
    if problems:
        rec["errors"] = problems
        rec["exit"] = 2
        rec["duration"] = _elapsed(start)
        print(json.dumps(rec))
        return 2

    data = json.loads(manifest.read_text())
    if not isinstance(data, dict):
        rec["errors"] = ["manifest.json is not a JSON object"]
        rec["exit"] = 2
        rec["duration"] = _elapsed(start)
        print(json.dumps(rec))
        return 2
    deps = data.setdefault("dependencies", {})
    for name, version in deps_to_add:
        deps[name] = version
    _write_json(manifest, data)
    rec["dependencies_added"] = {n: v for n, v in deps_to_add}

    resolve = run_bounded(
        [args.unity_cli, "--no-banner", "--non-interactive", "run", str(project)],
        timeout,
        str(project / "Packages" / "resolve.log"),
        label="packages-resolve",
    )
    rec["resolve"] = _subset(resolve)

    lock = project / LOCK_REL
    rec["lock_path"] = str(lock)
    if resolve.get("exit", 0) != 0:
        rec["errors"] = ["unity package resolution failed (exit %s)" % resolve.get("exit")]
        rec["exit"] = resolve.get("exit") or 1
        rec["duration"] = _elapsed(start)
        print(json.dumps(rec))
        return rec["exit"]
    if not lock.exists():
        rec["errors"] = ["packages-lock.json missing after resolution: %s" % lock]
        rec["exit"] = 2
        rec["duration"] = _elapsed(start)
        print(json.dumps(rec))
        return 2
    lock_data = _load_json(lock)
    if lock_data is None:
        rec["errors"] = ["packages-lock.json unparseable: %s" % lock]
        rec["exit"] = 2
        rec["duration"] = _elapsed(start)
        print(json.dumps(rec))
        return 2
    rec["lock_sha256"] = sha256_file(lock)
    rec["lock_entries"] = len(lock_data.get("dependencies", {})) if isinstance(lock_data, dict) else 0

    rec["exit"] = 0
    rec["duration"] = _elapsed(start)
    if args.receipt:
        _write_json(args.receipt, rec)
    print(json.dumps(rec))
    return 0


# --------------------------------------------------------------------------
# install-source
# --------------------------------------------------------------------------


def _unexpected_staged_files(staged):
    unexpected = []
    for entry in Path(staged).iterdir():
        if entry.name not in MANAGED_SUBDIRS:
            unexpected.append(str(entry.relative_to(staged)))
    return unexpected


def _install_tree(staged, dest_abs, dest_rel):
    managed = {}
    dest_abs.mkdir(parents=True, exist_ok=True)
    for sub in MANAGED_SUBDIRS:
        src = Path(staged) / sub
        if not src.exists():
            continue
        dst = dest_abs / sub
        dst.mkdir(parents=True, exist_ok=True)
        for f in src.rglob("*"):
            if f.is_file() and f.suffix != ".pyc":
                rel = f.relative_to(src)
                target = dst / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, target)
                managed[str(Path(dest_rel) / sub / rel)] = sha256_file(target)
    return managed


def _list_managed(dest, dest_rel, project):
    managed = {}
    for sub in MANAGED_SUBDIRS:
        d = dest / sub
        if not d.exists():
            continue
        for f in sorted(d.rglob("*")):
            if f.is_file() and f.suffix != ".pyc":
                rel = str(Path(dest_rel) / f.relative_to(dest))
                managed[rel] = sha256_file(f)
    owner = dest / ".unity-skills-owner"
    if owner.exists():
        managed[str(Path(dest_rel) / ".unity-skills-owner")] = sha256_file(owner)
    return managed


def _list_unmanaged(dest, managed, project):
    unmanaged = {}
    for f in sorted(dest.rglob("*")):
        if not f.is_file() or f.suffix == ".pyc":
            continue
        rel = str(f.relative_to(project))
        if rel not in managed:
            unmanaged[rel] = sha256_file(f)
    return unmanaged


def _write_owner_marker(dest):
    _write_json(Path(dest) / ".unity-skills-owner", {"version": 1, "engine": "unity", "managed": True})


def _refresh_backup_path(project):
    """Return the pre-import refresh backup path for Assets/UnitySkills.

    The backup MUST live fully OUTSIDE the Unity project root. Unity 6000
    imports every directory under the project root (not only Assets/), so a
    backup at project/UnitySkills.__backup__ is imported by the import gate and
    its Runtime/Editor asmdefs collide with the promoted source (duplicate
    assembly names). A sibling of the project root directory is the placement
    Unity never scans.
    """
    proj = Path(project).resolve()
    return proj.parent / (proj.name + ".UnitySkills.__backup__")


def _install_source_refresh(args, argv, rec, start, project, staged, lock_path, receipt_path):
    timeout = args.timeout
    prior_receipt = Path(args.prior_receipt)
    dest = project / "Assets" / "UnitySkills"
    rec["prior_receipt"] = str(prior_receipt)
    problems = []

    if not prior_receipt.exists():
        problems.append("prior receipt missing: %s" % prior_receipt)
    if not lock_path.exists():
        problems.append("required lock missing: %s" % lock_path)
    if not staged.exists() or not staged.is_dir():
        problems.append("staged source missing: %s" % staged)
    if not dest.exists():
        problems.append("managed destination missing: %s" % dest)
    if problems:
        rec["errors"] = problems
        rec["exit"] = 2
        rec["duration"] = _elapsed(start)
        print(json.dumps(rec))
        return 2

    prior = json.loads(prior_receipt.read_text())
    if not prior.get("lock", {}).get("sha256") == sha256_file(lock_path):
        problems.append("lock drifted vs prior receipt")
    owner = dest / ".unity-skills-owner"
    if not owner.exists():
        problems.append("managed destination unmarked (no .unity-skills-owner)")
    if not problems:
        for rel, h in prior.get("managed", {}).items():
            p = project / rel
            if not p.exists():
                problems.append("managed path missing: %s" % rel)
            elif sha256_file(p) != h:
                problems.append("managed path hash drifted: %s" % rel)
        now_unmanaged = _list_unmanaged(dest, prior.get("managed", {}), project)
        for rel, h in prior.get("unmanaged", {}).items():
            if now_unmanaged.get(rel) != h:
                problems.append("user/unmanaged path changed: %s" % rel)
    if problems:
        rec["errors"] = problems
        rec["exit"] = 2
        rec["duration"] = _elapsed(start)
        print(json.dumps(rec))
        return 2

    staging = project / "Assets" / "UnitySkills.__staging__"
    # The refresh backup MUST live fully OUTSIDE the Unity project root. Unity
    # 6000 imports every directory under the project root (not only Assets/), so
    # a backup at project/UnitySkills.__backup__ is imported by the import gate
    # and its Runtime/Editor asmdefs collide with the promoted source (duplicate
    # assembly names). A sibling of the project root dir is never imported.
    backup = _refresh_backup_path(project)
    # Defensive guard: never place the backup under the Unity project root. If
    # the computed backup resolves inside (or equal to) the project, fail closed
    # rather than create an import-visible backup that collides with the
    # promoted source.
    if backup == project or _strict_descendant(backup, project):
        rec["errors"] = ["refresh backup path must be outside the Unity project root: %s" % backup]
        rec["exit"] = 2
        rec["duration"] = _elapsed(start)
        print(json.dumps(rec))
        return 2
    if staging.exists():
        shutil.rmtree(staging)
    if backup.exists():
        shutil.rmtree(backup)
    _install_tree(staged, staging, "Assets/UnitySkills")
    _write_owner_marker(staging)

    shutil.move(str(dest), str(backup))
    shutil.move(str(staging), str(dest))

    imp = run_bounded(
        [args.unity_cli, "--no-banner", "--non-interactive", "run", str(project)],
        timeout,
        str(project / "Assets" / "UnitySkills.import.log"),
        label="install-source-import",
    )
    rec["import"] = _subset(imp)
    if imp.get("exit", 0) != 0 or imp.get("timed_out"):
        # restore exact prior tree + receipt
        if dest.exists():
            shutil.rmtree(dest)
        shutil.move(str(backup), str(dest))
        rec["errors"] = ["import/compile failed; restored prior tree+receipt"]
        rec["exit"] = imp.get("exit") or 1
        rec["restored"] = True
        rec["duration"] = _elapsed(start)
        print(json.dumps(rec))
        return rec["exit"]

    shutil.rmtree(backup)
    new_managed = _list_managed(dest, "Assets/UnitySkills", project)
    new_unmanaged = _list_unmanaged(dest, new_managed, project)
    rec["managed"] = new_managed
    rec["unmanaged"] = new_unmanaged
    rec["restored"] = False
    rec["lock"] = {"path": str(lock_path), "sha256": sha256_file(lock_path)}
    rec["exit"] = 0
    rec["duration"] = _elapsed(start)
    if args.audit:
        _write_json(args.audit, rec)
    if receipt_path:
        _write_json(receipt_path, rec)
    print(json.dumps(rec))
    return 0


def cmd_install_source(args, argv):
    start = time.monotonic()
    project = Path(args.project).resolve()
    staged = Path(args.staged).resolve()
    lock_path = Path(args.require_lock)
    receipt_path = args.receipt
    rec = _record_base("install-source", argv, args.timeout)
    rec["project"] = str(project)
    rec["staged"] = str(staged)
    rec["lock"] = str(lock_path)

    if args.refresh:
        if not args.unity_cli or not args.prior_receipt:
            rec["errors"] = ["--unity-cli and --prior-receipt are required with --refresh"]
            rec["exit"] = 2
            rec["duration"] = _elapsed(start)
            print(json.dumps(rec))
            return 2
        return _install_source_refresh(args, argv, rec, start, project, staged, lock_path, receipt_path)

    problems = []
    if not lock_path.exists() or not lock_path.is_file():
        problems.append("required lock missing: %s" % lock_path)
    elif not _is_valid_json(lock_path):
        problems.append("lock drifted/unparseable: %s" % lock_path)
    if not staged.exists() or not staged.is_dir():
        problems.append("staged source missing: %s" % staged)
    dest = project / "Assets" / "UnitySkills"
    if dest.exists():
        problems.append("destination collision (Assets/UnitySkills exists): %s" % dest)
    bad = _unexpected_staged_files(staged) if staged.exists() else []
    if bad:
        problems.append("extra/undeclared staged file(s): %s" % ", ".join(bad))
    if problems:
        rec["errors"] = problems
        rec["exit"] = 2
        rec["duration"] = _elapsed(start)
        print(json.dumps(rec))
        return 2

    managed = _install_tree(staged, dest, "Assets/UnitySkills")
    _write_owner_marker(dest)
    managed[str(Path("Assets/UnitySkills") / ".unity-skills-owner")] = sha256_file(dest / ".unity-skills-owner")
    rec["managed"] = managed
    rec["unmanaged"] = {}
    rec["lock"] = {"path": str(lock_path), "sha256": sha256_file(lock_path)}
    rec["exit"] = 0
    rec["duration"] = _elapsed(start)
    if receipt_path:
        _write_json(receipt_path, rec)
    print(json.dumps(rec))
    return 0


# --------------------------------------------------------------------------
# probe
# --------------------------------------------------------------------------


def _recv_line(sock, timeout):
    sock.settimeout(timeout)
    buf = b""
    while b"\n" not in buf:
        chunk = sock.recv(4096)
        if not chunk:
            break
        buf += chunk
        if len(buf) > 65536:
            break
    return buf
PIPELINE_READY_INTERVAL = 0.25
PIPELINE_COMMAND_TIMEOUT = 5


def _runtime_path_for_player(player):
    path = Path(player).resolve()
    if sys.platform == "darwin":
        for parent in (path,) + tuple(path.parents):
            if parent.suffix.lower() == ".app":
                return str(parent)
    return str(path.parent)


def _pipeline_command_argv(unity_cli, runtime_path, command, parameters=None):
    argv = [
        str(unity_cli),
        "--no-banner",
        "--non-interactive",
        "--json",
        "command",
        "--runtime-path",
        str(runtime_path),
        command,
    ]
    for name, value in (parameters or {}).items():
        argv.extend(["--" + name, str(value).lower() if isinstance(value, bool) else str(value)])
    return argv


def _pipeline_command(unity_cli, runtime_path, command, parameters, timeout, log_path):
    run = run_bounded(
        _pipeline_command_argv(unity_cli, runtime_path, command, parameters),
        timeout,
        log_path,
        label="pipeline-command",
    )
    return run, _load_json(log_path)


def _pipeline_ok(payload):
    if not isinstance(payload, dict) or payload.get("success") is not True:
        return False
    data = payload.get("data")
    # Pipeline <=0.6 nests its own "success"; 0.7 (CLI 1.0 beta.12) drops it and
    # signals failure only through the outer flag.
    return isinstance(data, dict) and data.get("success", True) is True


def _pipeline_result(payload):
    data = payload.get("data") if isinstance(payload, dict) else None
    return data.get("result") if isinstance(data, dict) else None


def _pipeline_error_text(payload):
    if not isinstance(payload, dict):
        return ""
    errors = payload.get("errors") or []
    return "; ".join(
        item.get("message", str(item)) if isinstance(item, dict) else str(item)
        for item in errors
    )


def _pipeline_instance_missing(payload):
    text = _pipeline_error_text(payload).lower()
    return "no pipeline runtime instance found" in text or "connection refused" in text


def _wait_for_pipeline(unity_cli, runtime_path, budget_seconds, command_timeout, log_dir):
    """Wait for a live Pipeline runtime instance using bounded unity commands."""
    deadline = time.monotonic() + budget_seconds
    attempt = 0
    while True:
        log_path = Path(log_dir) / ("pipeline-ready-%03d.log" % attempt)
        _, payload = _pipeline_command(
            unity_cli,
            runtime_path,
            "runtime_status",
            {},
            command_timeout,
            str(log_path),
        )
        if _pipeline_ok(payload):
            return payload
        if time.monotonic() >= deadline:
            return None
        attempt += 1
        time.sleep(PIPELINE_READY_INTERVAL)


def _drive_pipeline_probes(unity_cli, runtime_path, command_timeout, log_dir):
    commands = [
        ("ping", "runtime_status", {}),
        ("state", "proof_state", {}),
        ("action", "proof_action", {"hold": 0.2}),
        ("state", "proof_state", {}),
    ]
    replies = []
    for index, (label, command, parameters) in enumerate(commands):
        run, payload = _pipeline_command(
            unity_cli,
            runtime_path,
            command,
            parameters,
            command_timeout,
            str(Path(log_dir) / ("pipeline-%02d-%s.log" % (index, label))),
        )
        replies.append(
            {
                "label": label,
                "command": command,
                "reply": _pipeline_result(payload) if _pipeline_ok(payload) else {
                    "error": _pipeline_error_text(payload) or "unity command failed",
                },
                "ok": _pipeline_ok(payload) and run.get("exit") == 0,
                "cli": run,
            }
        )
    return replies


def cmd_probe(args, argv):
    start = time.monotonic()
    timeout = args.timeout
    runtime_path = getattr(args, "runtime_path", None)
    pipeline = bool(runtime_path)
    rec = _record_base("probe", argv, timeout)
    rec["transport"] = "unity-command" if pipeline else "tcp"
    rec["expect_refused"] = args.expect_refused
    if pipeline:
        rec["unity_cli"] = args.unity_cli
        rec["runtime_path"] = runtime_path
    else:
        rec["host"] = args.host
        rec["port"] = args.port
    problems = []

    if args.require_live_receipt:
        live = _load_json(args.require_live_receipt)
        if live is None:
            problems.append("live receipt missing/unreadable: %s" % args.require_live_receipt)
        else:
            pid = live.get("pid")
            alive = _pid_alive(pid)
            rec["live_pid"] = pid
            rec["live_alive"] = alive
            if not alive:
                problems.append("recorded release PID is not alive")
    if pipeline and not args.unity_cli:
        problems.append("--unity-cli is required with --runtime-path")
    if not pipeline and args.port is None:
        problems.append("--port is required unless --runtime-path is used")
    if problems:
        rec["errors"] = problems
        rec["exit"] = 2
        rec["duration"] = _elapsed(start)
        print(json.dumps(rec))
        return 2

    probed_at = time.time()
    result = ""
    if pipeline:
        log_path = (
            str(args.receipt) + ".pipeline.log"
            if args.receipt
            else str(Path(tempfile.gettempdir()) / ("unity-pipeline-probe-%d.log" % os.getpid()))
        )
        run, payload = _pipeline_command(
            args.unity_cli,
            runtime_path,
            "runtime_status",
            {},
            timeout,
            log_path,
        )
        rec["command"] = "runtime_status"
        rec["cli"] = _subset(run)
        rec["response"] = payload
        if args.expect_refused:
            if _pipeline_ok(payload):
                result = "unexpected-accept"
                problems.append("Pipeline runtime expected refused but command succeeded")
            elif _pipeline_instance_missing(payload):
                result = "refused"
            else:
                result = "unexpected-error"
                problems.append(
                    "Pipeline refusal probe failed: %s"
                    % (_pipeline_error_text(payload) or "unity command failed")
                )
        elif _pipeline_ok(payload):
            result = "ok"
        else:
            result = "error"
            problems.append(
                "Pipeline runtime command failed: %s"
                % (_pipeline_error_text(payload) or "unity command failed")
            )
    else:
        try:
            if args.expect_refused:
                try:
                    with socket.create_connection((args.host, args.port), timeout=timeout):
                        result = "unexpected-accept"
                    problems.append("bridge expected refused but connection accepted")
                except ConnectionRefusedError:
                    result = "refused"
                except OSError as e:
                    result = "unexpected-error"
                    problems.append("bridge probe error (expected refused): %s" % e)
            else:
                with socket.create_connection((args.host, args.port), timeout=timeout) as s:
                    s.sendall(b'{"cmd":"ping"}\n')
                    data = _recv_line(s, timeout)
                    reply = json.loads(data.decode("utf-8"))
                    if reply.get("ok") is True:
                        result = "ok"
                    else:
                        result = "not-ok"
                        problems.append("ping reply not ok")
        except (OSError, ValueError) as e:
            result = "error"
            problems.append("bridge ping failed: %s" % e)

    rec["probed_at"] = probed_at
    rec["result"] = result
    if problems:
        rec["errors"] = problems
        rec["exit"] = 2
        rec["duration"] = _elapsed(start)
        print(json.dumps(rec))
        return 2
    rec["exit"] = 0
    rec["duration"] = _elapsed(start)
    if args.receipt:
        _write_json(args.receipt, rec)
    print(json.dumps(rec))
    return 0


# --------------------------------------------------------------------------
# verify
# --------------------------------------------------------------------------


def _parse_png_size(path):
    try:
        with open(path, "rb") as f:
            head = f.read(33)
    except OSError:
        return None
    if len(head) < 24 or head[:8] != b"\x89PNG\r\n\x1a\n" or head[12:16] != b"IHDR":
        return None
    return (int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big"))


def _verify_frame_inventory(frames_dir, count=450, width=1280, height=720):
    problems = []
    if not Path(frames_dir).exists() or not Path(frames_dir).is_dir():
        return ["frames dir missing/not a directory: %s" % frames_dir]
    expected = {"frame%06d.png" % i for i in range(count)}
    found = {p.name for p in Path(frames_dir).glob("frame*.png")}
    missing = sorted(expected - found)
    if missing:
        problems.append("missing %d frame(s), first: %s" % (len(missing), missing[:3]))
    extra = sorted(found - expected)
    if extra:
        problems.append("extra frame(s): %s" % extra[:5])
    hashes = []
    for p in sorted(Path(frames_dir).glob("frame*.png")):
        size = _parse_png_size(p)
        if size is None:
            problems.append("not a parsable PNG: %s" % p.name)
            hashes.append(None)
            continue
        if size != (width, height):
            problems.append("frame %s is %s, expected %dx%d" % (p.name, size, width, height))
        hashes.append(sha256_file(p))
    if len(set(h for h in hashes if h)) == 1 and len(hashes) > 1:
        problems.append("static proof: all frames byte-identical")
    return problems


def _parse_duration(log_path):
    try:
        text = Path(log_path).read_text().strip()
    except OSError:
        return None
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            return float(line)
        except ValueError:
            continue
    return None


def _pipeline_command_timeout(probe_timeout):
    return max(1, min(int(probe_timeout), PIPELINE_COMMAND_TIMEOUT))


def cmd_verify(args, argv):
    start = time.monotonic()
    timeout = args.timeout
    rec = _record_base("verify", argv, timeout)
    rec["development_player"] = args.development_player
    rec["unity_cli"] = args.unity_cli
    frames_dir = Path(args.frames)
    output = Path(args.output)
    runtime_path = args.pipeline_runtime_path or _runtime_path_for_player(args.development_player)
    pipeline_dir = frames_dir.parent / "pipeline"
    rec["runtime_path"] = str(runtime_path)
    rec["frames"] = str(frames_dir)
    rec["output"] = str(output)
    problems = []

    player_argv = [args.development_player, "--frames-dir", str(frames_dir)]
    if sys.platform == "darwin":
        player_argv += MACOS_FULLSCREEN_FLAGS
    player = spawn_live(player_argv, str(frames_dir.parent / "dev-player.log"))
    rec["player_pid"] = player.pid
    rec["player_argv"] = list(player_argv)

    pipeline_budget = max(args.probe_timeout * 4, 30.0)
    command_timeout = _pipeline_command_timeout(args.probe_timeout)
    wait_start = time.monotonic()
    ready_payload = _wait_for_pipeline(
        args.unity_cli,
        runtime_path,
        pipeline_budget,
        command_timeout,
        str(pipeline_dir),
    )
    rec["pipeline_wait_seconds"] = _elapsed(wait_start)
    rec["pipeline_ready"] = ready_payload is not None
    rec["pipeline_ready_response"] = _pipeline_result(ready_payload)
    if ready_payload is None:
        problems.append("Pipeline runtime readiness failed")

    probes = _drive_pipeline_probes(
        args.unity_cli,
        runtime_path,
        command_timeout,
        str(pipeline_dir),
    )
    rec["probes"] = [
        {
            "cmd": probe["label"],
            "pipeline_command": probe["command"],
            "reply": probe["reply"],
            "ok": probe["ok"],
            "cli": _subset(probe["cli"]),
        }
        for probe in probes
    ]
    for probe in probes:
        if not probe["ok"]:
            problems.append("Pipeline command failed: %s" % probe["command"])
    states = [probe["reply"] for probe in probes if probe["label"] == "state" and probe["ok"]]
    if len(states) >= 2 and states[0] == states[1]:
        problems.append("action did not change observable state (states identical)")

    try:
        code = player.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill_pgid(player.pid)
        code = 124
    rec["player_exit"] = code
    if code != 0:
        problems.append("Development player exited %s" % code)

    problems.extend(_verify_frame_inventory(frames_dir, 450, 1280, 720))

    encode = run_bounded(
        ["ffmpeg", "-y", "-framerate", "30", "-start_number", "0", "-i",
         str(frames_dir / "frame%06d.png"), "-c:v", "libx264", "-pix_fmt", "yuv420p", str(output)],
        timeout,
        str(output) + ".log",
        label="ffmpeg",
    )
    rec["encode"] = _subset(encode)
    if encode.get("exit", 0) != 0:
        problems.append("ffmpeg encode failed (exit %s)" % encode.get("exit"))

    probe_cmd = run_bounded(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(output)],
        timeout,
        str(output) + ".probe.log",
        label="ffprobe",
    )
    rec["ffprobe"] = _subset(probe_cmd)
    duration = _parse_duration(str(output) + ".probe.log")
    rec["probe_duration"] = duration
    if duration is None:
        problems.append("ffprobe did not report a duration")
    elif not (14.5 <= duration <= 15.5):
        problems.append("duration %s not ~15s" % duration)

    if problems:
        rec["errors"] = problems
        rec["exit"] = 2
    else:
        rec["exit"] = 0
    rec["duration"] = _elapsed(start)
    if args.receipt:
        _write_json(args.receipt, rec)
    print(json.dumps(rec))
    return rec["exit"]


# --------------------------------------------------------------------------
# release-session
# --------------------------------------------------------------------------


def cmd_release_session(args, argv):
    action = args.action
    timeout = args.timeout
    receipt_path = args.receipt
    if action == "start":
        rec = _record_base("release-session/start", argv, timeout)
        child_argv = [args.player] + list(args.player_args)
        if sys.platform == "darwin":
            child_argv += MACOS_FULLSCREEN_FLAGS
        player_log = str(Path(receipt_path).with_name("release-session-player.log"))
        player = spawn_live(child_argv, player_log)
        rec.update(
            {
                "pid": player.pid,
                "player_argv": child_argv,
                "player_log": player_log,
                "inspector": args.inspector,
                "started_at": time.time(),
                "guard_until": time.time() + timeout,
                "guard_seconds": timeout,
                "exit": 0,
            }
        )
        _write_json(receipt_path, rec)
        print(json.dumps(rec))
        return 0

    rec = _load_json(receipt_path)
    if rec is None:
        rec = _record_base("release-session/" + action, argv, timeout)
        rec["errors"] = ["receipt missing/unreadable: %s" % receipt_path]
        rec["exit"] = 2
        print(json.dumps(rec))
        return 2

    if action == "status":
        pid = rec.get("pid")
        alive = _pid_alive(pid)
        rec["status_checked"] = True
        rec["alive"] = alive
        rec["checked_at"] = time.time()
        if args.expect_alive and not alive:
            rec["errors"] = ["expected alive but recorded PID is dead"]
            rec["exit"] = 2
        else:
            rec["exit"] = 0
        print(json.dumps(rec))
        return rec["exit"]

    if action == "stop":
        pid = rec.get("pid")
        stopped_at = time.time()
        if not pid:
            rec["errors"] = ["no recorded PID in receipt"]
            rec["exit"] = 2
            print(json.dumps(rec))
            return 2
        if args.require_overlap:
            probe_rec = _load_json(args.require_overlap)
            if probe_rec is None:
                rec["errors"] = ["require-overlap receipt unreadable: %s" % args.require_overlap]
                rec["exit"] = 2
                print(json.dumps(rec))
                return 2
            probed_at = probe_rec.get("probed_at")
            started_at = rec.get("started_at")
            overlapping = bool(probed_at and started_at and started_at <= probed_at <= stopped_at)
            rec["overlap"] = {
                "started_at": started_at,
                "probed_at": probed_at,
                "stopped_at": stopped_at,
                "overlapping": overlapping,
            }
            if not overlapping:
                rec["errors"] = ["refusal probe not within recorded PID lifetime"]
                rec["exit"] = 2
                print(json.dumps(rec))
                return 2
        _kill_pgid(pid)
        _reap(pid)
        rec["stopped_at"] = stopped_at
        rec["alive"] = _pid_alive(pid)
        rec["exit"] = 0
        _write_json(receipt_path, rec)
        print(json.dumps(rec))
        return 0

    rec["errors"] = ["unknown release-session action: %s" % action]
    rec["exit"] = 2
    print(json.dumps(rec))
    return 2


# --------------------------------------------------------------------------
# cleanup
# --------------------------------------------------------------------------


def _recorded_child_pids(run_root):
    """Return {pid: source receipt} for every run-recorded child PID.

    Covers command `*.record.json` children plus the live release-session and
    development-proof player receipts. Extracted PIDs only, never names.
    """
    candidates = {}
    for rec_file in sorted(Path(run_root).rglob("*.json")):
        data = _load_json(rec_file)
        if not isinstance(data, dict):
            continue
        pid = None
        if rec_file.name.endswith(".record.json"):
            pid = data.get("pid")
        elif data.get("record_type") == "verify":
            pid = data.get("player_pid")
        elif data.get("record_type") == "release-session/start":
            pid = data.get("pid")
        if isinstance(pid, int) and pid > 0:
            candidates[pid] = str(rec_file)
    return candidates


def _stop_recorded_children(run_root):
    """Stop only receipt-recorded children: command .record.json PIDs plus the
    live release-session and development-proof player PIDs. Never by name."""
    stopped = []
    for pid in sorted(_recorded_child_pids(run_root)):
        if _pid_alive(pid):
            _kill_pgid(pid)
            _reap(pid)
            stopped.append(pid)
    return stopped


def cmd_cleanup(args, argv):
    start = time.monotonic()
    timeout = args.timeout
    run_root = args.run_root
    rec = _record_base("cleanup", argv, timeout)
    problems = []

    if _is_empty(run_root):
        problems.append("run-root is empty")
    else:
        rr = Path(run_root).resolve()
        if str(rr) == "/":
            problems.append("run-root is the filesystem root")
        if str(rr) == str(SOURCE_REPO_ROOT):
            problems.append("run-root is the source repository")
        if not (rr / MARKER_NAME).exists():
            problems.append("run-root is unmarked (no %s marker)" % MARKER_NAME)
    if problems:
        rec["errors"] = problems
        rec["exit"] = 2
        rec["duration"] = _elapsed(start)
        print(json.dumps(rec))
        return 2

    rr = Path(run_root).resolve()
    marker = rr / MARKER_NAME
    stopped = _stop_recorded_children(rr)
    rec["stopped_pids"] = stopped
    rec["completed_at"] = time.time()
    rec["exit"] = 0
    rec["duration"] = _elapsed(start)
    _write_json(rr / "cleanup-result.json", rec)
    print(json.dumps(rec))
    # write result before removing the marker
    try:
        marker.unlink()
    except OSError:
        pass
    try:
        shutil.rmtree(rr)
    except OSError:
        pass
    return 0


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------


def build_parser():
    parser = argparse.ArgumentParser(prog="proof_loop.py", description="Finite-time Unity proof-loop runner (UNI-300).")
    sub = parser.add_subparsers(dest="subcommand", required=True)

    p = sub.add_parser("init", help="mark a run root and resolve the environment")
    p.add_argument("--timeout", type=int, default=10)
    p.add_argument("--run-root", required=True)
    p.add_argument("--project", required=True)
    p.set_defaults(handler=cmd_init)

    p = sub.add_parser("command", help="run a command with a finite timeout")
    p.add_argument("--timeout", type=int, required=True)
    p.add_argument("--log", required=True)
    p.add_argument("--cwd", default=None)
    p.add_argument("argv", nargs=argparse.REMAINDER)
    p.set_defaults(handler=cmd_command)

    p = sub.add_parser("publish-smoke", help="run the four-host publisher smoke")
    p.add_argument("--timeout", type=int, default=300)
    p.add_argument("--per-publish-timeout", type=int, default=60)
    p.add_argument("--publisher", required=True)
    p.add_argument("--root", default=None)
    p.set_defaults(handler=cmd_publish_smoke)

    p = sub.add_parser("packages", help="atomically add packages and require the lock")
    p.add_argument("--timeout", type=int, default=300)
    p.add_argument("--unity-cli", required=True)
    p.add_argument("--project", required=True)
    p.add_argument("--package", action="append", required=True)
    p.add_argument("--receipt", required=True)
    p.set_defaults(handler=cmd_packages)

    p = sub.add_parser("install-source", help="install staged source into Assets/UnitySkills")
    p.add_argument("--timeout", type=int, default=30)
    p.add_argument("--staged", required=True)
    p.add_argument("--project", required=True)
    p.add_argument("--require-lock", required=True)
    p.add_argument("--receipt", required=True)
    p.add_argument("--refresh", action="store_true")
    p.add_argument("--unity-cli", default=None)
    p.add_argument("--prior-receipt", default=None)
    p.add_argument("--audit", default=None)
    p.set_defaults(handler=cmd_install_source)

    p = sub.add_parser("probe", help="probe a Unity Pipeline runtime or legacy TCP bridge")
    p.add_argument("--timeout", type=int, default=5)
    p.add_argument("--unity-cli", default=None)
    p.add_argument("--runtime-path", default=None)
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=None)
    p.add_argument("--expect-refused", action="store_true")
    p.add_argument("--require-live-receipt", default=None)
    p.add_argument("--receipt", default=None)
    p.set_defaults(handler=cmd_probe)

    p = sub.add_parser("verify", help="drive Development proof through Unity Pipeline and require 450 frames and a ~15s video")
    p.add_argument("--timeout", type=int, default=120)
    p.add_argument("--probe-timeout", type=int, default=5)
    p.add_argument("--unity-cli", required=True)
    p.add_argument("--development-player", required=True)
    p.add_argument("--pipeline-runtime-path", default=None)
    p.add_argument("--frames", required=True)
    p.add_argument("--output", required=True)
    p.add_argument("--receipt", required=True)
    p.set_defaults(handler=cmd_verify)

    p = sub.add_parser("release-session", help="recorded live release player session")
    p.add_argument("--timeout", type=int, default=60)
    rs = p.add_subparsers(dest="action", required=True)
    s = rs.add_parser("start")
    s.add_argument("--player", required=True)
    s.add_argument("--player-arg", action="append", dest="player_args", default=[])
    s.add_argument("--inspector", required=True)
    s.add_argument("--receipt", required=True)
    st = rs.add_parser("status")
    st.add_argument("--receipt", required=True)
    st.add_argument("--expect-alive", action="store_true")
    sp = rs.add_parser("stop")
    sp.add_argument("--receipt", required=True)
    sp.add_argument("--require-overlap", default=None)
    p.set_defaults(handler=cmd_release_session)

    p = sub.add_parser("cleanup", help="bounded run-owned cleanup")
    p.add_argument("--timeout", type=int, default=50)
    p.add_argument("--run-root", required=True)
    p.set_defaults(handler=cmd_cleanup)

    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    return args.handler(args, sys.argv[1:])


if __name__ == "__main__":
    sys.exit(main())
