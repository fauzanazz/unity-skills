#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6"]
# ///
"""Self-check for the docs pipeline against this project's tree. No model calls, no repo writes.
Run: uv run --script tools/unity-harness/docs/test_pipeline.py"""
import contextlib
import datetime as dt
import io
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import learn  # noqa: E402
import wiki  # noqa: E402


def run_sync(*argv: str) -> str:
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        wiki.main(["sync", "--dry-run", *argv])
    return out.getvalue()


def a_source(ctx) -> str:
    """A tracked .cs file under CODE_ROOT whose last two path segments are unique (for the `.../x/y.cs` expansion)."""
    files = [f for f in ctx.proj.files if f.startswith(wiki.CODE_ROOT + "/") and f.endswith(".cs") and (ctx.proj.read(f) or "").strip()]
    tails = [f.rsplit("/", 2)[-2:] for f in files]
    for f, t in zip(files, tails):
        if tails.count(t) == 1 and "/" in f:
            return f
    raise AssertionError(f"no unique .cs file under {wiki.CODE_ROOT}/ to test against")


def test_validator() -> None:
    ctx = wiki.Ctx()
    src = a_source(ctx)
    real = f"{src}:1"
    assert wiki.check_citations(f"see `{real}`", ctx) == []
    assert wiki.check_citations(f"see `{src}:99999`", ctx), "line past EOF must fail"
    assert wiki.check_citations(f"see `{wiki.CODE_ROOT}/MadeUp/Nope.cs:12`", ctx), "fabricated file must fail"
    tail = "/".join(src.rsplit("/", 2)[-2:])
    assert wiki.expand_cites(f"x `.../{tail}:1`", ctx) == f"x `{real}`"
    page = "---\ntitle: t\nsources: []\n---\n# T\n\n## Facts\n<!-- gen:start files:Assets -->\n- a\n<!-- gen:end -->\n\n## Notes\nold line\n"
    good = wiki.apply_patch(page, f"--- a/x\n+++ b/x\n@@ -13,1 +13,1 @@\n-old line\n+new line, see `{real}`\n")
    assert wiki.validate(page, good, ctx) == [] and "new line" in good
    fake = wiki.apply_patch(page, f"--- a/x\n+++ b/x\n@@ -13,1 +13,1 @@\n-old line\n+see `{wiki.CODE_ROOT}/MadeUp/Nope.cs:12`\n")
    assert any("bad citation" in e for e in wiki.validate(page, fake, ctx)), "fabricated path:line must reject the patch"
    gen_edit = wiki.apply_patch(page, "--- a/x\n+++ b/x\n@@ -8,3 +8,3 @@\n <!-- gen:start files:Assets -->\n-- a\n+- b\n <!-- gen:end -->\n")
    assert "generated section edited" in wiki.validate(page, gen_edit, ctx)
    try:
        wiki.apply_patch(page, "--- a/x\n+++ b/x\n@@ -13,1 +13,1 @@\n-line that is not there\n+x\n")
        raise AssertionError("non-applying patch accepted")
    except ValueError:
        pass


def test_doc_gen_blocks() -> None:
    """Inline gen blocks in non-wiki docs: filled from the tree, idempotent, and prose mentions are left alone."""
    ctx = wiki.Ctx()
    g = wiki.Gen(ctx, {})
    doc = (f"owns <!-- gen:start count:{wiki.CODE_ROOT}/*.cs --><!-- gen:end --> files; "
           "<!-- gen:start build-scenes:enabled -->99<!-- gen:end --> built; "
           "markers look like `<!-- gen:start ... -->`\n")
    once = wiki.fill_gen(doc, g)
    n_cs = sum(1 for f in ctx.proj.files if f.startswith(wiki.CODE_ROOT + "/") and f.endswith(".cs"))
    assert f"-->{n_cs:,}<!-- gen:end --> files" in once, once
    assert "-->99<" not in once and "`<!-- gen:start ... -->`" in once, once
    assert wiki.fill_gen(once, g) == once, "gen must be idempotent"
    assert "\n" not in once.rstrip("\n"), "inline blocks must stay on one line"
    docs = wiki.load_docs(ctx)
    assert "PROJECT_MAP.md" in docs and wiki.GEN_RE.search(docs["PROJECT_MAP.md"]), "PROJECT_MAP.md carries gen blocks"
    regen = wiki.regen_all(docs, ctx)
    assert wiki.regen_all(regen, ctx) == regen, "doc regen must be idempotent"


def test_drift_scope() -> None:
    ctx = wiki.Ctx()
    src = a_source(ctx)
    text = (f"see `{src}` and `Assets/Nowhere/Gone.cs`\n"
            f"run `rg -l 'Assets/Scenes' {wiki.CODE_ROOT} -g '*.cs'`; menu `Tools/Some Menu/Item`\n"
            "Creates `Assets/Nowhere/GeneratedAtRunTime.unity` while running\n"
            "```\nAssets/InsideFence/Ignored.cs\n```\n")
    found = [p for _, p in wiki.doc_paths(text)]
    assert "Assets/Nowhere/Gone.cs" in found and src in found, found
    assert not any("GeneratedAtRunTime" in p or "InsideFence" in p or p == "*.cs" for p in found), found
    dead = [p for p in found if not wiki.path_alive(p, wiki.PROJ, ctx)]
    assert dead == ["Assets/Nowhere/Gone.cs"], dead
    report = wiki.drift_docs(ctx)
    assert not any(p.startswith(("docs/archive/", "docs/wiki/")) for p in report), "archive/ and wiki are out of scope"


def test_sync_ranges() -> None:
    """Empty range: the sync plumbing runs end to end with no page touched and no model call."""
    out = run_sync("--since", "HEAD", "--until", "HEAD")
    assert ": 0 changed file(s)" in out and "no page sources touched" in out and "model calls: 0" in out, out


def test_sync_page_marks() -> None:
    """A run with a rejected page marks the pages that worked; the retry keeps those marks and the main line."""
    w = wiki.WIKI_DIR
    text = wiki.sync_text("s1", "r1") + wiki.mark_lines(wiki.read_sync(wiki.sync_text("s1", "r1")), [f"{w}/a.md", f"{w}/b.md"], [f"{w}/b.md"], "s2", "r2")
    state = wiki.read_sync(text)
    assert state[wiki.PROJECT] == "s1" and state["root"] == "r1", text
    assert wiki.page_marks(state) == {f"{w}/a.md": ("s2", "r2")}, text
    # second run at s3: a fails this time and keeps s2, b works, c is new and fails (no mark)
    again = wiki.read_sync(wiki.sync_text("s1", "r1") + wiki.mark_lines(state, [f"{w}/a.md", f"{w}/b.md", f"{w}/c.md"], [f"{w}/a.md", f"{w}/c.md"], "s3", None))
    assert wiki.page_marks(again) == {f"{w}/a.md": ("s2", "r2"), f"{w}/b.md": ("s3", None)}, again


def test_apply_patch() -> None:
    page = "a\nb\nc\n\nd\ne\nb\nf\n"
    # full context and right numbers; a fenced reply; a blank context line without its space
    assert wiki.apply_patch(page, "```diff\n--- a/page.md\n+++ b/page.md\n@@ -2,4 +2,4 @@\n b\n-c\n+C\n\n d\n```") == "a\nb\nC\n\nd\ne\nb\nf\n"
    # a remark after the fence is dropped; a fence inside the page text (context line) does not end the patch
    assert wiki.apply_patch("x\n```mermaid\ny\n```\n", "```diff\n@@ -1,4 +1,4 @@\n x\n ```mermaid\n-y\n+Y\n ```\n```\n\nI did not run any checks.") == "x\n```mermaid\nY\n```\n"
    # no context and a wrong line number (models miscount): found by its text
    assert wiki.apply_patch(page, "--- a/page.md\n+++ b/page.md\n@@ -1,1 +1,1 @@\n-e\n+E\n") == "a\nb\nc\n\nd\nE\nb\nf\n"
    # repeated text: the header picks the nearest match; two hunks; an added line
    assert wiki.apply_patch(page, "@@ -7,1 +7,2 @@\n-b\n+B\n+B2\n@@ -1,1 +1,1 @@\n-a\n+A\n") == "A\nb\nc\n\nd\ne\nB\nB2\nf\n"
    for bad in ("@@ -2,1 +2,1 @@\n-zzz\n+y\n", "@@ -2,0 +3,1 @@\n+only added\n", "@@ -2,1 +2,1 @@\n-b\nstray\n+y\n", "no hunk here"):
        try:
            wiki.apply_patch(page, bad)
        except ValueError as e:
            assert str(e).startswith("patch does not apply"), e
        else:
            raise AssertionError(f"must be rejected: {bad!r}")


def test_check_model() -> None:
    provider, _, model = wiki.MODEL.partition("/")
    wiki.check_model({"provider": provider, "model": model})
    try:
        wiki.check_model({"provider": "anthropic", "model": "some-fallback"})
    except SystemExit as e:
        assert wiki.MODEL in str(e) and "anthropic/some-fallback" in str(e), e
    else:
        raise AssertionError("a fallback model must stop the run")


def test_learnings() -> None:
    data = {"learnings": []}
    chunk = [{"text": "never do X", "prov": {"kind": "session", "ref": "s#1"}}, {"text": "hi", "prov": {"kind": "session", "ref": "s#2"}}]
    learn.apply_ops(data, [{"signal": 1, "op": "CREATE", "rule": "Never do X in Foo.cs.", "scope": ["Assets/**"]},
                           {"signal": 2, "op": "SKIP"}, {"signal": 9, "op": "CREATE", "rule": "bogus"}], chunk)
    assert [e["id"] for e in data["learnings"]] == ["L001"]
    learn.apply_ops(data, [{"signal": 1, "op": "IMPROVE", "id": "L001", "rule": "Never do X in Foo.cs or Bar.cs.", "scope": ["Assets/**"]},
                           {"signal": 1, "op": "REMOVE", "id": "L999"}], chunk)
    assert data["learnings"][0]["rule"].endswith("Bar.cs.") and len(data["learnings"][0]["provenance"]) == 2
    learn.new_entry(data, "Never do X in Foo.cs or Bar.cs!", ["Assets/**"], "", {"kind": "seed", "ref": "t"})
    learn.new_entry(data, "Old idea.", ["Gone/**"], "", {"kind": "seed", "ref": "t"})
    log = learn.cleanup(data, ["Assets/a.cs"], dt.datetime.now(dt.timezone.utc))
    assert "MERGE L002 -> L001" in log and any(l.startswith("ARCHIVE L003") for l in log), log
    assert learn.is_rule_candidate("Don't touch the user tables in ep2") and not learn.is_rule_candidate("You are Engineer. Never ...")


def test_hook_chains_lfs() -> None:
    """install-hook.sh in a scratch repo with a git-lfs-style pre-push: LFS still runs first and decides the push;
    the sync is skipped (DOCS_SYNC=0). No real push, no writes to the project repo."""
    with tempfile.TemporaryDirectory() as d:
        repo = Path(d, "repo")
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        hooks = repo / ".git" / "hooks"
        hooks.mkdir(exist_ok=True)
        lfs_hook = hooks / "pre-push"
        lfs_hook.write_text('#!/bin/sh\ngit-lfs pre-push "$@"\n')
        lfs_hook.chmod(0o755)
        installer = Path(__file__).parent / "install-hook.sh"
        iso = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}  # a global core.hooksPath must not be touched
        subprocess.run([str(installer), str(repo)], check=True, capture_output=True, env=iso)
        assert "docs-pipeline hook" in lfs_hook.read_text() and (hooks / "pre-push.chained").exists()
        shim = Path(d, "git-lfs")
        shim.write_text(f'#!/bin/sh\necho "$@" > {d}/args; cat > {d}/stdin; exit ${{LFS_RC:-0}}\n')
        shim.chmod(0o755)
        env = {**os.environ, "PATH": f"{d}:{os.environ['PATH']}", "DOCS_SYNC": "0"}
        line = "refs/heads/main abc refs/heads/main def\n"
        t = time.time()
        r = subprocess.run([str(lfs_hook), "origin", "https://example.invalid/x.git"], cwd=repo, input=line, text=True, env=env)
        assert r.returncode == 0 and time.time() - t < 3
        assert Path(d, "args").read_text().split() == ["pre-push", "origin", "https://example.invalid/x.git"]
        assert Path(d, "stdin").read_text() == line, "LFS must still receive the ref list on stdin"
        r = subprocess.run([str(lfs_hook), "origin", "u"], cwd=repo, input=line, text=True, env={**env, "LFS_RC": "1"})
        assert r.returncode == 1, "an LFS failure must still fail the push"
        # The sync starts for a source branch, not for a push of only wiki-sync (its log is the redirect target).
        log, on = repo / ".git" / "docs-pipeline.log", {**env, "DOCS_SYNC": "1", "DOCS_SYNC_ARGS": "--help"}
        wline = "refs/heads/wiki-sync abc refs/heads/wiki-sync def\n"
        assert subprocess.run([str(lfs_hook), "origin", "u"], cwd=repo, input=wline, text=True, env=on).returncode == 0
        assert Path(d, "stdin").read_text() == wline
        time.sleep(1)
        assert not log.exists(), "a wiki-sync push must not start a sync"
        subprocess.run([str(lfs_hook), "origin", "u"], cwd=repo, input=wline + line, text=True, env=on, check=True)
        time.sleep(1)
        assert log.exists(), "a push that carries a source branch starts the sync"
        subprocess.run([str(installer), "--uninstall", str(repo)], check=True, capture_output=True, env=iso)
        assert "git-lfs pre-push" in lfs_hook.read_text(), "uninstall restores the original hook"


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"ok {name}")
