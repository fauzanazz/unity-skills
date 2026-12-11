#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml>=6"]
# ///
"""Patch-based wiki for a Unity project. Commands: gen, bootstrap, fill, sync, drift. See README.md.

Config: `unity-harness.json` at the repo root (`unityProject`, `docs.genDocs|model|codeRoot|rootPaths`).
Project-specific gen kinds: `tools/wiki_ext.py` (imported after this module; it may subclass `wiki.Gen`
and reassign `wiki.Gen`, `wiki.page_specs` or any other module global)."""
from __future__ import annotations

import argparse
import datetime as dt
import fcntl
import fnmatch
import glob as globlib
import json
import os
import re
import subprocess
import sys
import tempfile
from functools import cache
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]  # repo root: <root>/tools/unity-harness/docs/wiki.py
_cfg_path = ROOT / "unity-harness.json"
CFG = json.loads(_cfg_path.read_text()) if _cfg_path.is_file() else {}
DOCS = CFG.get("docs") or {}
PROJ_REL = CFG.get("unityProject", ".")
PROJ = (ROOT / PROJ_REL).resolve()
PROJECT = PROJ.name  # page/sync key and prompt name
# ponytail: a nested project is its own git repo (paths into the outer repo start with ../); a plain
# subdirectory of the same repo is not supported.
NESTED = PROJ != ROOT
WIKI_DIR = "docs/wiki"
SYNC_FILE = f"{WIKI_DIR}/.sync"
LEARNINGS_FILE = "docs/learnings.yaml"
BRANCH = "wiki-sync"
MODEL = DOCS.get("model", "opencode-go/deepseek-v4.1-flash")
CODE_ROOT = DOCS.get("codeRoot", "Assets")  # project-owned code: assembly pages, `undocumented:`
# Unprefixed paths that live in the outer repo when NESTED (e.g. `tools/x.py` cited from a project page).
ROOT_PATHS = tuple(DOCS.get("rootPaths", ["tools/", ".omp/", ".agents/"]))
# ponytail: omp adds ~9.4k input tokens of its own per call (measured 2026-10-02 with a 1-line prompt).
OMP_OVERHEAD_TOKENS = 9400
# Files whose diffs a model cannot read usefully; their facts reach pages through gen sections.
ASSET_RE = re.compile(r"\.(unity|asset|prefab|mat|controller|anim|playable|fbx|blend|png|jpg|wav|mp3|mp4|gif|meta|overrideController|mask|lighting|exr|tga|psd)$", re.I)
# No newline after the start marker = inline block. The kind must be a word so prose like `<!-- gen:start … -->` never matches.
GEN_RE = re.compile(r"(<!-- gen:start ([\w-]+(?::[^\s>]+)?) -->\n?)(.*?)(<!-- gen:end -->)", re.S)
# Non-wiki docs whose gen blocks `gen` and `sync` refresh (no front matter, never model-patched). ../ = outer repo root.
GEN_DOCS = DOCS.get("genDocs", ["PROJECT_MAP.md", "AGENTS.md"])
STUB = "<!-- stub -->"
LINK_RE = re.compile(r"\]\(((?:[^()#:\s]|\([^()\s]*\))+)\)")  # relative markdown link target; one level of parens
CITE_RE = re.compile(r"(?<![\w/:.])((?:\.\./)?[\w.\-]+(?:/[\w.\-]+)*\.[A-Za-z]{1,10}):(\d+)(?:-(\d+))?")


# ---------------------------------------------------------------- git + trees

def git(repo: Path, *args: str, input: str | None = None, env: dict | None = None, check: bool = True) -> str:
    r = subprocess.run(["git", "-c", "core.quotepath=off", "-C", str(repo), *args], capture_output=True, text=True, input=input, env=env)
    if check and r.returncode:
        raise SystemExit(f"git {' '.join(args)} failed: {r.stderr.strip()}")
    return r.stdout


class Tree:
    """Read files of one repo at a revision (rev=None: working tree)."""

    def __init__(self, repo: Path, rev: str | None = None):
        self.repo, self.rev = repo, rev
        self._cache: dict[str, str | None] = {}

    @property
    @cache
    def files(self) -> list[str]:
        out = git(self.repo, "ls-tree", "-r", "--name-only", self.rev) if self.rev else \
            git(self.repo, "ls-files", "-co", "--exclude-standard")
        return out.splitlines()

    def read(self, path: str) -> str | None:
        if path not in self._cache:
            if self.rev:
                r = subprocess.run(["git", "-C", str(self.repo), "show", f"{self.rev}:{path}"], capture_output=True)
                self._cache[path] = r.stdout.decode("utf-8", "replace") if r.returncode == 0 else None
            else:
                p = self.repo / path
                self._cache[path] = p.read_text("utf-8", "replace") if p.is_file() else None
        return self._cache[path]

    @cache
    def rg_files(self, dot_ignore: bool = True) -> list[str]:
        """What `rg --files` lists from the repo root: no hidden paths, no gitignored ones, and `.ignore` unless
        dot_ignore=False (`--no-ignore-dot`)."""
        files = [f for f in self.files if not any(s.startswith(".") for s in f.split("/"))]
        gone = set(git(self.repo, "check-ignore", "--no-index", "--stdin", input="\n".join(files), check=False).splitlines())
        # ponytail: .ignore is read as plain dir patterns (anchored if they contain a '/', else any segment); no ! or globs.
        pats = [l.strip().rstrip("/") for l in (self.read(".ignore") or "").splitlines() if dot_ignore and l.strip() and not l.startswith("#")]
        return [f for f in files if f not in gone and not any(
            f.startswith(p + "/") if "/" in p else p in f.split("/")[:-1] for p in pats)]

    def match(self, pattern: str) -> list[str]:
        return [f for f in self.files if fnmatch.fnmatchcase(f, pattern)]

    @property
    @cache
    def guids(self) -> dict[str, str]:
        """guid -> asset path, from every Assets/**/*.meta."""
        args = ["grep", "-I", "--full-name", "-e", "^guid: "] + ([self.rev] if self.rev else []) + ["--", ":(glob)Assets/**/*.meta"]
        out = git(self.repo, *args, check=False)
        idx = {}
        for line in out.splitlines():
            m = re.match(r"^(?:[0-9a-f]{7,40}:)?(.+?)\.meta:guid: ([0-9a-f]{32})", line)
            if m:
                idx[m.group(2)] = m.group(1)
        return idx


class NoRepo(Tree):
    """The outer repo of a single-repo layout: empty, so ../ paths resolve to nothing."""
    files: list[str] = []

    def __init__(self):
        super().__init__(ROOT)

    def read(self, path: str) -> str | None:
        return None


class Ctx:
    """Both repos at the revisions a run looks at. Paths starting with ../ live in the outer repo (NESTED only)."""

    def __init__(self, proj_rev: str | None = None, root_rev: str | None = None):
        self.proj, self.root = Tree(PROJ, proj_rev), Tree(ROOT, root_rev) if NESTED else NoRepo()

    def resolve(self, path: str) -> tuple[Tree, str]:
        if path.startswith("../"):
            return self.root, path[3:]
        if NESTED and path.startswith(PROJ_REL + "/"):
            return self.proj, path[len(PROJ_REL) + 1:]
        if NESTED and path.startswith(ROOT_PATHS):
            return self.root, path
        return self.proj, path

    def read(self, path: str) -> str | None:
        t, p = self.resolve(path)
        return t.read(p)

    def match(self, pattern: str) -> list[str]:
        t, p = self.resolve(pattern)
        pre = "../" if t is self.root else ""
        return [pre + f for f in t.match(p)]


def rev_parse(repo: Path, rev: str) -> str:
    return git(repo, "rev-parse", "--verify", f"{rev}^{{commit}}").strip()


def changed_files(repo: Path, since: str, until: str) -> list[str]:
    return git(repo, "diff", "--name-only", f"{since}..{until}").splitlines()


# ---------------------------------------------------------------- pages

def split_page(text: str) -> tuple[dict, str]:
    m = re.match(r"---\n(.*?)\n---\n", text, re.S)
    if not m:
        return {}, text
    return yaml.safe_load(m.group(1)) or {}, text[m.end():]


def join_page(meta: dict, body: str) -> str:
    return "---\n" + yaml.safe_dump(meta, sort_keys=False, allow_unicode=True, width=200) + "---\n" + body


def load_pages(tree: Tree) -> dict[str, str]:
    """path (PROJ-relative) -> text, every markdown page under docs/wiki."""
    return {f: tree.read(f) or "" for f in tree.files if f.startswith(WIKI_DIR + "/") and f.endswith(".md")}


def page_sources(text: str) -> list[str]:
    return list(split_page(text)[0].get("sources") or [])


def matches(path: str, globs: list[str]) -> bool:
    # ponytail: fnmatch '*' also crosses '/', so 'dir/**' and 'dir/*.cs' both mean "anything below".
    return any(fnmatch.fnmatchcase(path, g) for g in globs)


# ---------------------------------------------------------------- deterministic sections

class Gen:
    def __init__(self, ctx: Ctx, pages: dict[str, str]):
        self.ctx, self.pages = ctx, pages

    def run(self, name: str) -> str:
        kind, _, arg = name.partition(":")
        fn = getattr(self, "gen_" + kind.replace("-", "_"), None)
        if fn is None:
            return f"_unknown generator `{name}`_\n"
        return fn(arg).rstrip("\n") + "\n"

    # -- assemblies
    @property
    @cache
    def asmdefs(self) -> dict[str, tuple[str, dict]]:
        out = {}
        for f in self.ctx.proj.match(f"{CODE_ROOT}/*.asmdef"):
            d = json.loads(self.ctx.proj.read(f) or "{}")
            out[d.get("name", f)] = (f, d)
        return out

    def asm_files(self, name: str) -> list[str]:
        f, _ = self.asmdefs[name]
        root = f.rsplit("/", 1)[0] + "/"
        others = [o.rsplit("/", 1)[0] + "/" for o, _ in self.asmdefs.values() if o != f]
        return [x for x in self.ctx.proj.files if x.startswith(root) and x.endswith(".cs")
                and not any(x.startswith(o) and len(o) > len(root) for o in others)]

    def ref_name(self, ref: str) -> str:
        if ref.startswith("GUID:"):
            p = self.ctx.proj.guids.get(ref[5:])
            return Path(p).stem if p else ref
        return ref

    def gen_assembly(self, name: str) -> str:
        if name not in self.asmdefs:
            return f"_No asmdef named {name}._"
        f, d = self.asmdefs[name]
        refs = [self.ref_name(r) for r in d.get("references", [])]
        files = self.asm_files(name)
        root = f.rsplit("/", 1)[0] + "/"
        by_dir: dict[str, list[str]] = {}
        for x in files:
            rel = x[len(root):]
            by_dir.setdefault(rel.rsplit("/", 1)[0] if "/" in rel else ".", []).append(rel.rsplit("/", 1)[-1][:-3])
        out = [f"- asmdef: `{f}`", f"- Root namespace: `{d.get('rootNamespace', '')}`",
               f"- Platforms: {', '.join(d.get('includePlatforms') or []) or 'all'}",
               f"- References: {', '.join(f'`{r}`' for r in refs) or '—'}",
               f"- Auto-referenced: {d.get('autoReferenced', True)}", f"- `.cs` files: {len(files)}", "",
               "| Folder | Files | Types (file stems) |", "|---|---|---|"]
        out += [f"| `{k}` | {len(v)} | {', '.join(sorted(v))} |" for k, v in sorted(by_dir.items())]
        return "\n".join(out)

    def gen_assemblies(self, _: str) -> str:
        rows = ["| Assembly | Page | Platforms | Project refs | `.cs` |", "|---|---|---|---|---|"]
        for name, (f, d) in sorted(self.asmdefs.items()):
            proj = [r for r in map(self.ref_name, d.get("references", [])) if r in self.asmdefs]
            page = f"assemblies/{name}.md"
            link = f"[page]({page})" if f"{WIKI_DIR}/{page}" in self.pages or self.ctx.proj.read(f"{WIKI_DIR}/{page}") is not None \
                else "— (`wiki.py bootstrap`)"
            rows.append(f"| `{name}` | {link} | {', '.join(d.get('includePlatforms') or []) or 'all'} | "
                        f"{', '.join(proj) or '—'} | {len(self.asm_files(name))} |")
        return "\n".join(rows)

    # -- misc
    def gen_files(self, arg: str) -> str:
        files = self.ctx.match(arg.rstrip("/") + "/*")
        files = [f for f in files if "__pycache__" not in f]
        return "\n".join(f"- `{f}`" for f in files) or "_No tracked files._"

    def gen_pages(self, _: str) -> str:
        rows = ["| Page | Title | Sources |", "|---|---|---|"]
        for p, text in sorted(self.pages.items()):
            meta = split_page(text)[0]
            rel = p[len(WIKI_DIR) + 1:]
            if rel in ("index.md",):
                continue
            src = meta.get("sources") or []
            rows.append(f"| [{rel}]({rel}) | {meta.get('title', '')} | {len(src)} glob(s) |")
        return "\n".join(rows)

    # -- inline counts, e.g. <!-- gen:start count:Assets/Scenes/*.unity -->14<!-- gen:end -->
    def gen_count(self, glob: str) -> str:
        """Tracked files matching glob ('*' crosses '/'), .meta excluded."""
        return f"{sum(not f.endswith('.meta') for f in self.ctx.match(glob)):,}"

    def gen_search(self, glob: str) -> str:
        """`rg --files` from the project root, filtered by glob."""
        return f"{sum(fnmatch.fnmatchcase(f, glob) for f in self.ctx.proj.rg_files()):,}"

    def gen_search_no_ignore_dot(self, glob: str) -> str:
        """`rg --files --no-ignore-dot` from the project root, filtered by glob."""
        return f"{sum(fnmatch.fnmatchcase(f, glob) for f in self.ctx.proj.rg_files(False)):,}"

    def gen_asm_cs(self, name: str) -> str:
        return str(len(self.asm_files(name))) if name in self.asmdefs else f"_No asmdef named {name}._"

    def gen_build_scenes(self, which: str) -> str:
        """build-scenes:all (entries in EditorBuildSettings) or build-scenes:enabled."""
        flags = re.findall(r"^\s*- enabled: (\d)", self.ctx.proj.read("ProjectSettings/EditorBuildSettings.asset") or "", re.M)
        return str(len(flags) if which == "all" else flags.count("1"))

    def gen_grep(self, arg: str) -> str:
        """grep:LITERAL@GLOB -> files matching GLOB whose text contains LITERAL."""
        lit, _, glob = arg.partition("@")
        return str(sum(lit in (self.ctx.read(f) or "") for f in self.ctx.match(glob)))

    def gen_undocumented(self, doc: str) -> str:
        """Project .cs files (under CODE_ROOT) whose file stem the doc never mentions outside its gen blocks."""
        text = GEN_RE.sub("", self.ctx.read(doc) or "")
        files = self.ctx.match(f"{CODE_ROOT}/*.cs")
        return "\n".join(f"- `{f}`" for f in sorted(files) if not re.search(rf"\b{re.escape(f.rsplit('/', 1)[-1][:-3])}\b", text)) or "_None._"


def fill_gen(text: str, gen: Gen) -> str:
    def one(m: re.Match) -> str:
        out = gen.run(m.group(2))
        return m.group(1) + (out if m.group(1).endswith("\n") else out.strip()) + m.group(4)
    return GEN_RE.sub(one, text)


# ---------------------------------------------------------------- model

@cache
def model_rates() -> tuple[float, float] | None:
    """($/1M input, $/1M output) as omp's model registry reports them; None if unavailable."""
    try:
        out = subprocess.run(["omp", "models", "--json", MODEL.split("/")[0]], capture_output=True, text=True, timeout=60).stdout
        for m in json.loads(out)["models"]:
            if m.get("selector") == MODEL:
                return m["cost"]["input"], m["cost"]["output"]
    except Exception:
        pass
    return None


def estimate(prompt: str, out_tokens: int = 1500) -> str:
    tin = len(prompt) // 4 + OMP_OVERHEAD_TOKENS
    rates = model_rates()
    cost = f"~${(tin * rates[0] + out_tokens * rates[1]) / 1e6:.4f} at omp registry rates (plan billing may differ)" if rates else "cost n/a"
    return f"~{tin} input tokens (incl. ~{OMP_OVERHEAD_TOKENS} omp overhead) + ~{out_tokens} output; {cost}"


def cost_log() -> Path:
    return Path(git(PROJ, "rev-parse", "--absolute-git-dir").strip()) / "docs-pipeline-cost.jsonl"


def check_model(msg: dict) -> None:
    """omp answers from a fallback model when docs.model has no credential (other price, other quota): stop the run."""
    got = f"{msg.get('provider')}/{msg.get('model')}"
    if got != MODEL:
        raise SystemExit(f"FAILED: asked for model {MODEL}, {got} answered (omp fallback). Log omp in to that provider "
                         f"or set docs.model in unity-harness.json to an exact <provider>/<id>. Nothing written.")


def llm(system: str, prompt: str, tag: str, thinking: str = "low") -> str:
    """One headless omp call (OpenCode Go, credentials held by omp). No tools, temp cwd: it can't touch the repo."""
    with tempfile.TemporaryDirectory() as d:
        Path(d, "prompt.md").write_text(prompt)
        r = subprocess.run(["omp", "-p", "--mode", "json", "--model", MODEL, "--thinking", thinking, "--no-session",
                            "--no-tools", "--no-skills", "--no-rules", "--no-context-files", "--no-extensions", "--no-title", "--no-lsp",
                            "--system-prompt", system, "@prompt.md"], cwd=d, capture_output=True, text=True, timeout=900)
    msg = None
    for line in r.stdout.splitlines():
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if ev.get("type") == "message_end" and ev["message"].get("role") == "assistant":
            msg = ev["message"]
    if not msg:
        raise RuntimeError(f"omp returned no assistant message (rc={r.returncode}): {r.stderr[-400:]}")
    if msg.get("stopReason") not in ("stop", "end_turn", None):
        raise RuntimeError(f"omp stopped with {msg.get('stopReason')}: {msg.get('errorMessage', '')}")
    check_model(msg)
    u = msg.get("usage", {})
    with cost_log().open("a") as f:
        f.write(json.dumps({"ts": dt.datetime.now().isoformat(timespec="seconds"), "tag": tag, "model": MODEL,
                            "input": u.get("input"), "output": u.get("output"), "cacheRead": u.get("cacheRead"),
                            "omp_cost_usd": (u.get("cost") or {}).get("total")}) + "\n")
    print(f"  [model] {tag}: in={u.get('input')} out={u.get('output')} cacheRead={u.get('cacheRead')} omp_cost=${(u.get('cost') or {}).get('total', 0):.5f}")
    return "".join(c.get("text", "") for c in msg["content"] if c.get("type") == "text").strip()


# ---------------------------------------------------------------- learnings (read side; learn.py owns writes)

def load_learnings(tree: Tree | None = None) -> list[dict]:
    text = tree.read(LEARNINGS_FILE) if tree else (PROJ / LEARNINGS_FILE).read_text() if (PROJ / LEARNINGS_FILE).exists() else None
    return (yaml.safe_load(text or "") or {}).get("learnings") or []


def learnings_for(paths: list[str], entries: list[dict]) -> str:
    hits = [e for e in entries if e.get("status") == "active" and any(matches(p, e.get("scope") or ["**"]) for p in paths)]
    return "\n".join(f"- [{e['id']}] {e['rule']}" + (f" (Do not apply when: {e['do_not_apply_when']})" if e.get("do_not_apply_when") else "")
                     for e in hits) or "(none)"


# ---------------------------------------------------------------- validation

def expand_cites(text: str, ctx: Ctx) -> str:
    """Models shorten long paths ('.../public-01.json:12'); restore the full path when the suffix is unique."""
    def full(m: re.Match) -> str:
        hits = [f for f in ctx.proj.files if f.endswith("/" + m.group(1))] + ["../" + f for f in ctx.root.files if f.endswith("/" + m.group(1))]
        return hits[0] if len(hits) == 1 else m.group(0)
    return re.sub(r"(?:\.\.\.|…)/([\w.\-/]+\.[A-Za-z]{1,10})(?=:\d)", full, text)


def check_citations(text: str, ctx: Ctx) -> list[str]:
    """Every path:line in text must name a file at the checked revision with at least that many lines."""
    bad = []
    for m in CITE_RE.finditer(text):
        path, a, b = m.group(1), int(m.group(2)), int(m.group(3) or m.group(2))
        cands = [path] if "/" in path else [f for f in ctx.proj.files if f.rsplit("/", 1)[-1] == path] + \
            ["../" + f for f in ctx.root.files if f.rsplit("/", 1)[-1] == path]
        content = next((c for c in map(ctx.read, cands) if c is not None), None)
        if content is None:
            bad.append(f"{path}:{a} — no such file")
        elif max(a, b) > content.count("\n") + 1 or a < 1:
            bad.append(f"{path}:{a} — file has {content.count(chr(10)) + 1} lines")
    return bad


def apply_patch(old: str, patch: str) -> str:
    """Apply a model-written unified diff by content. Models miscount header line numbers and drop context lines,
    which `git apply` rejects although every changed line is right; the header only picks between repeated text."""
    fenced = re.search(r"(?ms)^```\w*\n(.*?)^```[ \t]*$", patch)  # text after the fence (a closing remark) is not patch
    patch = fenced.group(1) if fenced else patch.strip()
    hunks = re.split(r"(?m)^(?=@@ )", patch)[1:]
    if not hunks:
        raise ValueError("patch does not apply: no @@ hunk")
    lines = old.split("\n")
    for h in hunks:
        hdr, *body = h.rstrip("\n").split("\n")
        body = [l or " " for l in body if not l.startswith("\\")]  # a blank context line may lose its space
        if any(l[0] not in " +-" for l in body):
            raise ValueError(f"patch does not apply: corrupt line in hunk {hdr}")
        pre, post = [l[1:] for l in body if l[0] in " -"], [l[1:] for l in body if l[0] in " +"]
        at = [i for i in range(len(lines) - len(pre) + 1) if lines[i:i + len(pre)] == pre] if pre else []
        if not at:
            raise ValueError(f"patch does not apply: text of hunk {hdr} is not in the page")
        m = re.match(r"@@ -(\d+)", hdr)
        start = int(m.group(1)) - 1 if m else 0
        i = min(at, key=lambda x: abs(x - start))
        lines[i:i + len(pre)] = post
    return "\n".join(lines)


def validate(old: str, new: str, ctx: Ctx) -> list[str]:
    """Reasons to reject `new`; empty list means accept."""
    errs = []
    if split_page(old)[0] != split_page(new)[0]:
        errs.append("front matter changed")
    if GEN_RE.findall(old) != GEN_RE.findall(new):
        errs.append("generated section edited")
    added = "\n".join(set(new.splitlines()) - set(old.splitlines()))
    errs += ["bad citation " + e for e in check_citations(added, ctx)]
    return errs


# ---------------------------------------------------------------- context for fill

DECL_RE = re.compile(r"^\s*(\[MenuItem\(.*|(public|internal|protected)\s[^=;]*\b(class|struct|interface|enum|record)\s+\w+.*|(public|internal)\s+(static\s+)?[\w<>\[\],. ?]+\s+\w+\s*\(.*)$")


def numbered(path: str, text: str, limit: int | None = None) -> str:
    lines = text.splitlines()
    body = "\n".join(f"{i}| {l}" for i, l in enumerate(lines[:limit] if limit else lines, 1))
    more = f"\n[... {len(lines) - limit} more lines]" if limit and len(lines) > limit else ""
    return f"### FILE {path}\n{body}{more}\n"


def source_context(paths: list[str], ctx: Ctx, budget: int = 150_000) -> str:
    out, used, skipped = [], 0, []
    for p in paths:
        text = ctx.read(p)
        if text is None or ASSET_RE.search(p):
            skipped.append(p)
            continue
        if p.endswith(".cs") and len(text) > 6000:
            decl = [f"{i}| {l.strip()}" for i, l in enumerate(text.splitlines(), 1) if DECL_RE.match(l)]
            chunk = f"### OUTLINE {p} ({text.count(chr(10))} lines)\n" + "\n".join(decl) + "\n"
        elif len(text) > 90_000:
            chunk = numbered(p, text, 600)
        else:
            chunk = numbered(p, text)
        if used + len(chunk) > budget:
            skipped.append(p)
            continue
        out.append(chunk)
        used += len(chunk)
    if skipped:
        out.append("### NOT SHOWN (binary/asset or over budget; facts come from generated sections)\n" + "\n".join(f"- {s}" for s in skipped[:200]))
    return "\n".join(out)


def expand_sources(globs: list[str], ctx: Ctx) -> list[str]:
    seen = []
    for g in globs:
        for f in ctx.match(g):
            if f not in seen and "__pycache__" not in f:
                seen.append(f)
    return seen


def sections(body: str) -> list[tuple[str, str]]:
    """[(heading, text)] split on '## ' headings; first item has heading ''."""
    parts = re.split(r"^## (.+)\n", body, flags=re.M)
    out = [("", parts[0])]
    out += [(parts[i].strip(), parts[i + 1]) for i in range(1, len(parts), 2)]
    return out


def join_sections(secs: list[tuple[str, str]]) -> str:
    return "".join((f"## {h}\n" if h else "") + t for h, t in secs)


FILL_SYSTEM = f"""You write one page of an internal engineering wiki for {PROJECT}, a Unity project.
Use only facts present in the provided sources; never invent APIs, files, menu items or numbers.
Cite code as `path:line` using the full paths exactly as shown after FILE/OUTLINE (never shortened, no "..." prefixes) and the line numbers shown at the left. If unsure of a line, cite the path alone.
Do not restate the generated tables already on the page; explain what they don't: purpose, flow, how to use, pitfalls.
Never mention stubs, prompts, or how the page is produced. If the sources don't support a section, write one short line saying what the page owner should check.
Answer with ONLY a JSON object: {{"sections": {{"<heading>": "<markdown body>"}}}} with exactly the requested headings.
Bodies are concise markdown (bullets or short paragraphs, at most ~200 words each), no '#'/'##' headings."""

PATCH_SYSTEM = f"""You maintain one page of an internal engineering wiki for {PROJECT} (a Unity project).
You get the current page, a git diff of the source files mapped to it, and project learnings.
Change only prose that the diff makes wrong or incomplete; keep everything else byte-identical.
Never edit the YAML front matter or anything between `<!-- gen:start ... -->` and `<!-- gen:end -->` (regenerated by a parser).
Cite code as `path:line` valid at the NEW revision (use the + side of hunk headers); if unsure of a line, cite the path alone.
Answer with ONLY a unified diff against page.md (headers `--- a/page.md` and `+++ b/page.md`, @@ hunks with 3 lines of context),
or exactly NO_CHANGE if the page is still accurate."""


def fill_prompt(path: str, text: str, ctx: Ctx, rewrite: bool, entries: list[dict]) -> tuple[str, list[str]] | None:
    meta, body = split_page(text)
    targets = [h for h, t in sections(body) if h and "gen:start" not in t and (rewrite or STUB in t)]
    if not targets:
        return None
    srcs = expand_sources(meta.get("sources") or [], ctx)
    prompt = (f"# Page `{path}`\n\n```markdown\n{text}\n```\n\n# Headings to write\n" + "\n".join(f"- {h}" for h in targets) +
              f"\n\n# Project learnings (apply when relevant)\n{learnings_for(srcs, entries)}\n\n# Sources\n{source_context(srcs, ctx)}")
    return prompt, targets


def parse_json(reply: str) -> dict:
    return json.JSONDecoder().raw_decode(reply[reply.find("{"):])[0]  # ignores any trailing text


def apply_fill(text: str, reply: str, targets: list[str]) -> str:
    meta, body = split_page(text)
    got = parse_json(reply)["sections"]
    secs = [(h, (got[h].strip() + "\n\n") if h in targets and h in got and "gen:start" not in got[h] else t) for h, t in sections(body)]
    return join_page(meta, join_sections(secs))


# ---------------------------------------------------------------- bootstrap page set

def page_specs() -> dict[str, dict]:
    """Initial page set: one page per assembly under CODE_ROOT. `index.md` and `AGENTS.md` are seeded by publish.sh.
    After bootstrap the front matter in each page is the source of truth."""
    specs: dict[str, dict] = {}
    for name, (f, _) in Gen(Ctx(), {}).asmdefs.items():
        d = f.rsplit("/", 1)[0]
        specs[f"assemblies/{name}.md"] = dict(title=f"Assembly {name}", sources=[f"{d}/*.cs", f"{d}/*.asmdef"],
                                              gen=[("Contents", f"assembly:{name}")], prose=["Purpose", "Key flows", "Pitfalls"])
    return specs


def render_page(path: str, spec: dict) -> str:
    body = f"# {spec['title']}\n\n"
    for heading, gen in spec["gen"]:
        body += f"## {heading}\n<!-- gen:start {gen} -->\n<!-- gen:end -->\n\n"
    stub_src = ", ".join(f"`{s}`" for s in spec["sources"][:6]) + (" …" if len(spec["sources"]) > 6 else "")
    for heading in spec["prose"]:
        body += f"## {heading}\n{STUB}\n_Stub. Written by `wiki.py fill` from: {stub_src}._\n\n"
    return join_page({"title": spec["title"], "sources": spec["sources"]}, body)


# ---------------------------------------------------------------- commands

def write_wt(pages: dict[str, str]) -> None:
    for p, text in pages.items():
        f = PROJ / p
        f.parent.mkdir(parents=True, exist_ok=True)
        if not f.exists() or f.read_text() != text:
            f.write_text(text)
            print(f"  wrote {p}")


def load_docs(ctx: Ctx, proj: Tree | None = None, root: Tree | None = None) -> dict[str, str]:
    """GEN_DOCS that exist, read from the given trees (default: ctx's)."""
    out = {}
    for p in GEN_DOCS:
        t = (root or ctx.root).read(p[3:]) if p.startswith("../") else (proj or ctx.proj).read(p)
        if t is not None:
            out[p] = t
    return out


def regen_all(pages: dict[str, str], ctx: Ctx) -> dict[str, str]:
    gen = Gen(ctx, {p: t for p, t in pages.items() if p.startswith(WIKI_DIR + "/")})
    return {p: fill_gen(t, gen) for p, t in pages.items()}


def cmd_gen(args) -> None:
    ctx = Ctx()
    write_wt(regen_all({**load_pages(ctx.proj), **load_docs(ctx)}, ctx))


def do_fill(pages: dict[str, str], only: list[str], ctx: Ctx, args) -> dict[str, str]:
    entries = load_learnings(ctx.proj)
    calls = 0
    for p in sorted(pages):
        if only and not any(p.endswith(o) for o in only):
            continue
        res = fill_prompt(p, pages[p], ctx, args.rewrite, entries)
        if not res:
            continue
        prompt, targets = res
        print(f"- {p}: {len(targets)} section(s); {estimate(FILL_SYSTEM + prompt, 2500)}")
        if args.dry_run:
            if args.print_prompt:
                print(prompt)
            continue
        for attempt in (1, 2):  # ponytail: one retry covers malformed JSON / rejected cites; no backoff needed
            try:
                calls += 1
                new = apply_fill(pages[p], expand_cites(llm(FILL_SYSTEM, prompt, f"fill {p}"), ctx), targets)
                errs = validate(pages[p], new, ctx)
                if errs:
                    raise ValueError("; ".join(errs[:6]))
                pages[p] = new
                write_wt({p: new})  # keep finished pages if a later one is interrupted
                break
            except Exception as ex:  # one bad page must not stop the rest
                print(f"  {'REJECTED' if attempt == 2 else 'retrying'} {p}: {ex}")
    print(f"model calls: {calls}")
    return pages


def cmd_bootstrap(args) -> None:
    ctx = Ctx()
    existing = load_pages(ctx.proj)
    pages = {f"{WIKI_DIR}/{p}": render_page(p, s) for p, s in page_specs().items() if f"{WIKI_DIR}/{p}" not in existing}
    pages = {**existing, **pages}
    pages = regen_all(pages, ctx)
    if args.fill:
        pages = do_fill(pages, [], ctx, args)
    if not args.dry_run:
        write_wt(pages)
        sync = PROJ / SYNC_FILE
        if not sync.exists():
            sync.write_text(sync_text(rev_parse(PROJ, "HEAD"), rev_parse(ROOT, "HEAD") if NESTED else None))
            print(f"  wrote {SYNC_FILE}")


def cmd_fill(args) -> None:
    ctx = Ctx()
    pages = do_fill(regen_all(load_pages(ctx.proj), ctx), args.pages, ctx, args)
    if not args.dry_run:
        write_wt(pages)


def read_sync(text: str | None) -> dict[str, str]:
    return dict(line.split() for line in (text or "").splitlines() if len(line.split()) == 2)


def sync_text(proj_sha: str, root_sha: str | None) -> str:
    return f"{PROJECT} {proj_sha}\n" + (f"root {root_sha}\n" if root_sha else "")


# A page line in .sync ("<page> <sha>[:<root sha>]") is a page already synced past the main line, written by a run
# that had rejected pages: it restarts from its own shas, so a retry does not pay again for the pages that worked.
def page_marks(state: dict[str, str]) -> dict[str, tuple[str, str | None]]:
    return {p: (v.partition(":")[0], v.partition(":")[2] or None) for p, v in state.items() if p.startswith(WIKI_DIR + "/")}


def mark_lines(state: dict[str, str], affected, rejected, until: str, root_until: str | None) -> str:
    """Rejected pages keep the mark they had (none: they retry from the main line); every other touched page is done."""
    marks = page_marks(state)
    now = f"{until}{':' + root_until if root_until else ''}"
    lines = {p: state[p] for p in marks} | {p: now for p in (set(marks) | set(affected)) - set(rejected)}
    return "".join(f"{p} {v}\n" for p, v in sorted(lines.items()))


def branch_base(repo: Path) -> str:
    """Unmerged wiki-sync work stacks on itself; a merged or absent branch restarts from HEAD."""
    head = rev_parse(repo, "HEAD")
    tip = git(repo, "rev-parse", "--verify", "-q", f"refs/heads/{BRANCH}", check=False).strip()
    pending = tip and subprocess.run(["git", "-C", str(repo), "merge-base", "--is-ancestor", tip, head]).returncode != 0
    return tip if pending else head


def commit_branch(repo: Path, files: dict[str, str], parent: str, msg: str) -> str | None:
    with tempfile.TemporaryDirectory() as d:
        env = {**os.environ, "GIT_INDEX_FILE": str(Path(d, "index"))}
        git(repo, "read-tree", parent, env=env)
        for path, content in files.items():
            sha = git(repo, "hash-object", "-w", "--stdin", input=content).strip()
            git(repo, "update-index", "--add", "--cacheinfo", f"100644,{sha},{path}", env=env)
        tree = git(repo, "write-tree", env=env).strip()
    if tree == git(repo, "rev-parse", f"{parent}^{{tree}}").strip():
        return None
    commit = git(repo, "commit-tree", tree, "-p", parent, "-m", msg).strip()
    git(repo, "update-ref", f"refs/heads/{BRANCH}", commit)
    return commit


def cmd_sync(args) -> None:
    lock = open(Path(git(PROJ, "rev-parse", "--absolute-git-dir").strip()) / "docs-pipeline.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("another sync is running; skipping")
        return
    print(f"== wiki sync {dt.datetime.now().isoformat(timespec='seconds')}")
    until = rev_parse(PROJ, args.until)
    root_until = rev_parse(ROOT, "HEAD") if NESTED else None
    base, root_base = branch_base(PROJ), (branch_base(ROOT) if NESTED else None)
    state = read_sync(Tree(PROJ, base).read(SYNC_FILE))
    since = rev_parse(PROJ, args.since) if args.since else state.get(PROJECT)
    if not since:
        raise SystemExit(f"no {SYNC_FILE} on {base[:9]}; run bootstrap first or pass --since")
    root_since = None if args.since or not NESTED else state.get("root")
    def changed_between(a: str, ra: str | None) -> list[str]:
        c = changed_files(PROJ, a, until)
        return c + (["../" + f for f in changed_files(ROOT, ra, root_until) if f != PROJ_REL] if ra else [])

    changed = changed_between(since, root_since)
    marks = {} if args.since else page_marks(state)
    print(f"range {PROJECT} {since[:9]}..{until[:9]}" + (f", root {root_since[:9]}..{root_until[:9]}" if root_since else "") + f": {len(changed)} changed file(s)")

    ctx = Ctx(until, root_until)
    # wiki not committed yet (fresh bootstrap): read pages from the working tree
    committed = load_pages(Tree(PROJ, base))
    pages = committed or load_pages(Tree(PROJ))
    affected = {p: [f for f in (changed_between(*marks[p]) if p in marks else changed) if matches(f, page_sources(t))] for p, t in pages.items()}
    affected = {p: fs for p, fs in affected.items() if fs}
    prev = Ctx(base, root_base)
    pages |= load_docs(ctx, prev.proj, prev.root)  # gen blocks only; never model-patched
    new = regen_all(pages, ctx)  # deterministic sections are free; always refresh
    entries = load_learnings(ctx.proj)
    calls, rejected = 0, []
    if not affected:
        print("no page sources touched")
    for p, files in sorted(affected.items()):
        text_files = [f for f in files if not ASSET_RE.search(f)]
        print(f"- {p}: {len(files)} matched ({', '.join(files[:4])}{' …' if len(files) > 4 else ''})")
        if not text_files:
            print("  asset-only change: generated sections refreshed, no model call")
            continue
        p_since, p_root_since = marks.get(p, (since, root_since))
        diffs = []
        for f in text_files:
            repo, rel, a, b = (ROOT, f[3:], p_root_since, root_until) if f.startswith("../") else (PROJ, f, p_since, until)
            d = git(repo, "diff", "-U5", f"{a}..{b}", "--", rel)
            diffs.append(d if len(d) < 15000 else d[:15000] + f"\n[... diff of {f} truncated]\n")
        assets = [f for f in files if f not in text_files]
        prompt = (f"# Page `{p}` (current)\n\n```markdown\n{new[p]}\n```\n\n# Learnings (apply when relevant)\n{learnings_for(files, entries)}\n\n"
                  f"# Diff of mapped sources ({p_since[:9]}..{until[:9]})\n```diff\n{''.join(diffs)}```\n" +
                  (f"\nAlso changed (assets, summarised by generated sections): {', '.join(assets)}\n" if assets else ""))
        print(f"  {estimate(PATCH_SYSTEM + prompt)}")
        if args.dry_run or args.offline:
            if args.dry_run:
                print("  ---- prompt ----\n" + PATCH_SYSTEM + "\n\n" + prompt + "\n  ---- end prompt ----")
            continue
        try:
            calls += 1
            reply = expand_cites(llm(PATCH_SYSTEM, prompt, f"patch {p}"), ctx)
            if reply.strip() == "NO_CHANGE":
                print("  NO_CHANGE")
                continue
            patched = apply_patch(new[p], reply)
            errs = validate(new[p], patched, ctx)
            if errs:
                raise ValueError("; ".join(errs[:6]))
            new[p] = patched
            print("  patched")
        except Exception as ex:
            rejected.append(p)
            print(f"  REJECTED: {ex}")
    print(f"model calls: {calls}")
    if args.dry_run:
        return
    files = {p: t for p, t in new.items() if t != pages[p] or (not committed and p.startswith(WIKI_DIR + "/"))}
    root_files = {p[3:]: files.pop(p) for p in list(files) if p.startswith("../")}
    if not args.offline and not rejected:
        files[SYNC_FILE] = sync_text(until, root_until)
    elif rejected and not args.offline and not args.since:
        files[SYNC_FILE] = sync_text(since, root_since) + mark_lines(state, affected, rejected, until, root_until)
    if not files and not root_files:
        print("nothing to write")
        return
    msg = f"wiki-sync: {since[:9]}..{until[:9]}"
    for repo, fs, parent, name in ((PROJ, files, base, PROJ_REL), (ROOT, root_files, root_base, ".")):
        if fs:
            commit = commit_branch(repo, fs, parent, f"{msg} ({len(fs)} file(s))")
            print(f"{name}: {BRANCH} -> {commit[:9] if commit else 'unchanged'}; review with: git -C {name} diff HEAD...{BRANCH}")


# ponytail: a backticked token is a path if it has a '/' or a known file extension; menu items, commands' flags and
# placeholders (<slug>, $VAR, ...) are skipped. Extend DOC_EXT when a doc cites a new file type.
DOC_EXT = r"\.(cs|md|unity|asset|prefab|mat|json|py|sh|asmdef|anim|controller|playable|fbx|blend|png|jpg|yaml|yml|tsv|txt|mixer|shader|mjs|tsx|ts|css|js|lighting|exr|gif|mp4|wav|mp3|bak|dat|meta|ndjson|jsonl)$"


@cache
def path_index(ctx: Ctx) -> tuple[frozenset[str], list[str]]:
    """Every run of whole segments of every file in both repos ('a/b/c.cs' -> 'a', 'a/b', 'b/c.cs', ...), plus the files."""
    files = ctx.proj.files + [f for f in ctx.root.files if not f.startswith(PROJ_REL + "/")]
    segs = set()
    for f in files:
        parts = f.split("/")
        segs.update("/".join(parts[i:j]) for i in range(len(parts)) for j in range(i + 1, len(parts) + 1))
    return frozenset(segs), files


def expand_braces(s: str) -> list[str]:
    m = re.search(r"\{([^{}]*)\}", s)
    return [x for alt in m.group(1).split(",") for x in expand_braces(s[:m.start()] + alt + s[m.end():])] if m else [s]


def path_alive(tok: str, doc_dir: Path, ctx: Ctx) -> bool:
    """Exists on disk next to the doc / in either repo root, or names a run of path segments of a tracked file.
    ponytail: suffix match, so a path written relative to any folder (`Scripts/Runtime/`, `Sets/`) counts as alive."""
    segs, files = path_index(ctx)
    for t in expand_braces(tok):
        if t.startswith(("/", "~")):
            if not globlib.glob(os.path.expanduser(t)):
                return False
            continue
        if any((b / t).exists() for b in (doc_dir, PROJ, ROOT)):
            continue
        core = re.sub(r"^(\.\.?/)+", "", t).removeprefix(PROJ_REL + "/").strip("/")
        if any(c in core for c in "*?["):
            if not any(fnmatch.fnmatchcase(f, core) or fnmatch.fnmatchcase(f, "*/" + core) for f in files):
                return False
        elif core not in segs:
            return False
    return True


def doc_paths(text: str) -> list[tuple[int, str]]:
    """(line, path) for every backticked path outside code fences. Skips bare extensions (`.cs`) and paths the
    sentence says are created at run time ("Creates `X`", "writes `Y`")."""
    out, fence = [], False
    for n, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith("```"):
            fence = not fence
        if fence or line.lstrip().startswith("```"):
            continue
        for m in re.finditer(r"`([^`\n]+)`", line):
            if re.search(r"(?i)\b(creates?|writes?)\b(?:(?!\. ).)*$", line[:m.start()]):
                continue
            tok = re.sub(r":\d+(-\d+)?$", "", m.group(1).strip())
            if re.match(r"[a-z][\w.-]*\s", tok):  # a command: check its path arguments
                pieces = [p.strip("'\"") for p in tok.split()[1:]]
            elif " " in tok and not (tok.endswith("/") or re.search(DOC_EXT, tok, re.I)):
                continue  # menu item or prose
            else:
                pieces = [tok]
            out += [(n, p) for p in pieces if ("/" in p or re.search(DOC_EXT, p, re.I)) and not p.startswith("-")
                    and not re.fullmatch(r"\*?\.\w+", p) and not re.search(r"[<>$=|@#:,]|\.\.\.|…", p)]
    return out


def drift_docs(ctx: Ctx) -> dict[str, list[str]]:
    """Dead paths + stale gen blocks in PROJECT_MAP.md, both AGENTS.md, docs/*.md (not docs/archive/, not the wiki)."""
    docs = load_docs(ctx) | {f: ctx.proj.read(f) or "" for f in ctx.proj.files if re.fullmatch(r"docs/[^/]+\.md", f)}
    regen = regen_all(docs, ctx)
    todo = {}
    for p, text in sorted(docs.items()):
        doc_dir = (PROJ / p).parent
        why = [f"line {n}: dead path `{t}`" for n, t in doc_paths(text) if not path_alive(t, doc_dir, ctx)]
        why += [f"broken link: {link}" for link in LINK_RE.findall(text) if not doc_dir.joinpath(link).resolve().exists()]
        if regen[p] != text:
            why.append("generated section stale (run: wiki.py gen)")
        if why:
            todo[p] = why
    return todo


def cmd_drift(args) -> None:
    ctx = Ctx()
    pages = load_pages(ctx.proj)
    regen = regen_all(pages, ctx)
    todo = {}
    for p, text in sorted(pages.items()):
        why = []
        for g in page_sources(text):
            if not ctx.match(g):
                why.append(f"source glob matches nothing: {g}")
        why += [f"citation: {e}" for e in check_citations(split_page(text)[1], ctx)]
        for link in LINK_RE.findall(text):
            if not (PROJ / p).parent.joinpath(link).resolve().exists():
                why.append(f"broken link: {link}")
        if regen[p] != text:
            why.append("generated section stale (run: wiki.py gen)")
        if STUB in text:
            why.append("has unfilled stubs (run: wiki.py fill)")
        if why:
            todo[p] = why
    docs = drift_docs(ctx)
    for p, why in [*todo.items(), *docs.items()]:
        print(p)
        for w in why:
            print(f"  - {w}")
    print(f"{len(todo)} page(s) to re-patch; {len(docs)} doc(s) with dead paths or stale gen blocks; 0 model calls"
          + ("" if not todo else "\nre-patch prose: wiki.py fill --rewrite <page>"))


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("gen", help="refresh generated sections in the working tree (no model)").set_defaults(fn=cmd_gen)
    b = sub.add_parser("bootstrap", help="create missing pages + .sync; --fill writes prose with the model")
    b.add_argument("--fill", action="store_true")
    f = sub.add_parser("fill", help="write stub (or with --rewrite, all) prose sections of pages")
    f.add_argument("pages", nargs="*", help="page path suffixes, e.g. episodes/ep1.md (default all)")
    f.add_argument("--rewrite", action="store_true")
    for p in (b, f):
        p.add_argument("--dry-run", action="store_true", help="print plan + estimate, no model call, no writes")
        p.add_argument("--print-prompt", action="store_true")
        p.set_defaults(rewrite=False)
    b.set_defaults(fn=cmd_bootstrap)
    f.set_defaults(fn=cmd_fill)
    s = sub.add_parser("sync", help="patch pages whose sources changed; result goes to the wiki-sync branch")
    s.add_argument("--since", help="override the last-synced project sha")
    s.add_argument("--until", default="HEAD")
    s.add_argument("--dry-run", action="store_true", help="print prompts + estimates; no model call, no writes")
    s.add_argument("--offline", action="store_true", help="no model call; still commits generated-section updates")
    s.set_defaults(fn=cmd_sync)
    sub.add_parser("drift", help="monthly: re-check sources, citations, links, gen sections (no model)").set_defaults(fn=cmd_drift)
    args = ap.parse_args(argv)
    args.fn(args)


# Project extension (VR_Dyslexia-style gen kinds): it may `import wiki`, subclass `wiki.Gen` and reassign module globals.
_EXT = ROOT / "tools" / "wiki_ext.py"
if _EXT.is_file():
    import importlib.util
    sys.modules.setdefault("wiki", sys.modules[__name__])  # run as a script: `import wiki` must see this module
    _spec = importlib.util.spec_from_file_location("wiki_ext", _EXT)
    _spec.loader.exec_module(importlib.util.module_from_spec(_spec))

if __name__ == "__main__":
    main()
