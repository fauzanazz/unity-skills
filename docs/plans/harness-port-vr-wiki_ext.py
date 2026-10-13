"""VR_Dyslexia extension of the generic tools/unity-harness/docs/wiki.py (lives at <repo>/tools/wiki_ext.py).

Adds the gen kinds `episode:N`, `cast:N`, `proof:N`, `proof-table`, the VR bootstrap page set and the VR prompts.
wiki.py execs this file after its own definitions; everything here reaches the core through `wiki.<name>`."""
from __future__ import annotations

import datetime as dt
import json
import re
from functools import cache
from pathlib import Path

import wiki
from wiki import PROJ, ROOT, Ctx, git


def field(yaml_text: str, key: str) -> str:
    m = re.search(rf"^\s*{key}: ?(.*)$", yaml_text, re.M)
    return m.group(1).strip() if m else ""


def guid_of(ref: str | None) -> str | None:
    m = re.search(r"guid: ([0-9a-f]{32})", ref or "")
    return m.group(1) if m else None


def list_items(text: str, key: str = "characterId") -> list[dict]:
    """Serialized `- characterId:` list entries (scene bindings, catalog rows) as flat dicts."""
    out = []
    for m in re.finditer(rf"^(\s*)- {key}: (.*)\n((?:\1  \S.*\n)*)", text, re.M):
        item = {key: m.group(2).strip()}
        for line in m.group(3).splitlines():
            k, _, v = line.strip().partition(": ")
            item[k.rstrip(":")] = v.strip()
        out.append(item)
    return out


def norm(name: str) -> str:
    return name.strip().lower()  # mirrors ScenarioCharacterManager.Normalize


class Gen(wiki.Gen):
    def asset(self, guid: str | None) -> str:
        if not guid:
            return "—"
        path = self.ctx.proj.guids.get(guid)
        return f"`{path}`" if path else f"guid `{guid}` (outside Assets/)"

    # -- episodes
    @property
    @cache
    def episodes(self) -> dict[int, dict]:
        eps = {}
        for f in self.ctx.proj.match("Assets/VRDyslexia/ScriptableObjects/Scenarios/*.asset"):
            y = self.ctx.proj.read(f) or ""
            m = re.search(r"/Ep(\d+)\.unity$", field(y, "scenePath"))
            if m:
                sid = field(y, "scenarioId")
                stem = "".join(p.capitalize() for p in sid.split("-"))  # home-01 -> Home01
                eps[int(m.group(1))] = dict(
                    id=sid, name=field(y, "displayName"), scene=field(y, "scenePath"), asset=f,
                    spec=f"Assets/VRDyslexia/ScenarioAuthoring/Specs/{sid}.json",
                    graph=f"Assets/VRDyslexia/ScenarioAuthoring/PreviewGraphs/{stem}PreviewGraph.asset",
                    timeline=f"Assets/VRDyslexia/ScenarioAuthoring/PreviewTimelines/{stem}PreviewTimeline.playable",
                    script=next(iter(self.ctx.match(f"../docs/dyslexlens-empathy/episode-{int(m.group(1)):02d}-*.md")), ""),
                    next=field(y, "nextScenarioId"))
        return eps

    def gen_episode(self, arg: str) -> str:
        e = self.episodes.get(int(arg))
        if not e:
            return f"_No scenario asset points at Ep{arg}.unity._"
        rows = [("Scenario id", f"`{e['id']}`"), ("Title", e["name"]), ("Scene", f"`{e['scene']}`"),
                ("Spec", f"`{e['spec']}`"), ("Scenario asset", f"`{e['asset']}`"),
                ("Preview graph", f"`{e['graph']}`"), ("Preview timeline", f"`{e['timeline']}`"),
                ("Script (source of truth)", f"`{e['script']}`" if e["script"] else "—"), ("Next scenario", f"`{e['next']}`" if e["next"] else "—")]
        return "| Field | Value |\n|---|---|\n" + "\n".join(f"| {k} | {v} |" for k, v in rows)

    def gen_cast(self, arg: str) -> str:
        e = self.episodes.get(int(arg))
        if not e:
            return "_No episode._"
        spec = json.loads(self.ctx.proj.read(e["spec"]) or "{}")
        scene = self.ctx.proj.read(e["scene"]) or ""
        binds = {norm(b["characterId"]): b for b in list_items(scene) if "root" in b}
        catalog = {norm(c["characterId"]): c for c in list_items(self.ctx.proj.read("Assets/VRDyslexia/ScriptableObjects/ScenarioAssetCatalog.asset") or "")}
        idles = {norm(i.get("character", "")): i.get("baseIdle", "") for i in spec.get("characterIdles") or []}
        rows = ["| Character | Scene binding | Model used | Model source | Base idle |", "|---|---|---|---|---|"]
        names = list(spec.get("characters") or [])
        names += [n for n in binds if n not in {norm(x) for x in names}]  # bound but not in spec
        for name in names:
            key = norm(name)
            if key == "ari":
                rows.append(f"| {name} | — (player, Ari POV) | — | — | — |")
                continue
            b = binds.get(key)
            override, cat = guid_of(b and b.get("modelOverride")), guid_of(catalog.get(key, {}).get("modelPrefab"))
            if override:
                model, src = self.asset(override), "**modelOverride** (scene)"
            elif cat:
                model, src = self.asset(cat), "catalog"
            else:
                model, src = "—", "none"
            # Same order as ScenarioEvaluator: spec characterIdles > binding baseIdleOverride > catalog.
            idle = f"spec: `{idles[key]}`" if key in idles else (self.asset(guid_of(b.get("baseIdleOverride"))) if b and guid_of(b.get("baseIdleOverride")) else "catalog shared idle")
            bind = f"`{b['characterId']}`" if b else "**missing**"
            rows.append(f"| {name} | {bind} | {model} | {src} | {idle} |")
        bg = spec.get("backgroundCharacters") or []
        if bg:
            rows.append("")
            rows.append("Background characters (spec): " + ", ".join(f"`{x}`" for x in bg))
        return "\n".join(rows)

    # -- proof
    def verdict(self, n: int) -> str:
        best = None  # (date, text)
        for repo, rev in ((PROJ, self.ctx.proj.rev or "HEAD"), (ROOT, self.ctx.root.rev or "HEAD")):
            for line in git(repo, "log", "--format=%as%x09%h%x09%s", rev).splitlines():
                date, sha, subj = line.split("\t", 2)
                if re.search(rf"\bEp{n}\b", subj, re.I) and re.search(r"director", subj, re.I):
                    v = "PASS" if re.search(r"\bPASS\b|\bpasses\b", subj, re.I) else "FAIL" if re.search(r"\bFAIL|\bfails\b|\bREDO\b", subj, re.I) else "?"
                    cand = (date, f"**{v}** — {date} `{repo.name}@{sha}` {subj[:90]}")
                    if not best or cand[0] > best[0]:
                        best = cand
                    break
        for f in self.ctx.proj.match("docs/reports/*.md"):
            if re.search(rf"ep{n}\b", f, re.I):
                first = (self.ctx.proj.read(f) or "").lstrip().splitlines()[:1]
                m = re.match(r"\W*(PASS|FAIL|REDO)\b", first[0] if first else "", re.I)
                date = git(PROJ, "log", "-1", "--format=%as", self.ctx.proj.rev or "HEAD", "--", f, check=False).strip()
                if m and date and (not best or date >= best[0]):
                    best = (date, f"**{m.group(1).upper()}** — {date} `{f}`")
        return best[1] if best else "—"

    @staticmethod
    def latest_proof(n: int) -> str:
        vids = [p for d in (PROJ / "Proof").glob(f"ep{n}-*") if d.is_dir() for p in [*d.glob("*.mp4"), *d.glob("*.gif")]]
        if not vids:
            return "—"
        p = max(vids, key=lambda p: p.stat().st_mtime)
        mp4 = p.with_suffix(".mp4")
        p = mp4 if mp4.exists() else p
        return f"`{p.relative_to(PROJ)}` ({dt.date.fromtimestamp(p.stat().st_mtime)})"

    def gen_proof(self, arg: str) -> str:
        n = int(arg)
        return f"| Latest local proof | Director verdict |\n|---|---|\n| {self.latest_proof(n)} | {self.verdict(n)} |"

    def gen_proof_table(self, _: str) -> str:
        rows = ["| Episode | Scenario | Latest local proof | Director verdict |", "|---|---|---|---|"]
        for n, e in sorted(self.episodes.items()):
            rows.append(f"| [Ep{n}](episodes/ep{n}.md) | `{e['id']}` | {self.latest_proof(n)} | {self.verdict(n)} |")
        return "\n".join(rows) + "\n\n_Proof/ is gitignored, so the proof column reflects this machine._"


FILL_SYSTEM = """You write one page of an internal engineering wiki for VR_Dyslexia, a Unity 6 VR empathy project.
Use only facts present in the provided sources; never invent APIs, files, menu items or numbers.
Cite code as `path:line` using the full paths exactly as shown after FILE/OUTLINE (never shortened, no "..." prefixes) and the line numbers shown at the left. If unsure of a line, cite the path alone.
Do not restate the generated tables already on the page; explain what they don't: purpose, flow, how to use, pitfalls.
Never mention stubs, prompts, or how the page is produced. If the sources don't support a section, write one short line saying what the page owner should check.
Answer with ONLY a JSON object: {"sections": {"<heading>": "<markdown body>"}} with exactly the requested headings.
Bodies are concise markdown (bullets or short paragraphs, at most ~200 words each), no '#'/'##' headings."""

PATCH_SYSTEM = """You maintain one page of an internal engineering wiki for VR_Dyslexia (Unity 6 VR project).
You get the current page, a git diff of the source files mapped to it, and project learnings.
Change only prose that the diff makes wrong or incomplete; keep everything else byte-identical.
Never edit the YAML front matter or anything between `<!-- gen:start ... -->` and `<!-- gen:end -->` (regenerated by a parser).
Cite code as `path:line` valid at the NEW revision (use the + side of hunk headers); if unsure of a line, cite the path alone.
Answer with ONLY a unified diff against page.md (headers `--- a/page.md` and `+++ b/page.md`, @@ hunks with 3 lines of context),
or exactly NO_CHANGE if the page is still accurate."""


def page_specs() -> dict[str, dict]:
    """Initial page set. After bootstrap the front matter in each page is the source of truth."""
    specs: dict[str, dict] = {}
    asm_dirs = {"VRDyslexia.Runtime": "Assets/VRDyslexia/Scripts/Runtime", "VRDyslexia.Editor": "Assets/VRDyslexia/Scripts/Editor",
                "VRDyslexia.Interaction": "Assets/VRDyslexia/Scripts/Interaction", "VRDyslexia.Tests.EditMode": "Assets/VRDyslexia/Tests/EditMode",
                "VRDyslexia.Tests.Editor": "Assets/VRDyslexia/Tests/Editor", "VRDyslexia.Tests.PlayMode": "Assets/VRDyslexia/Tests/PlayMode"}
    for name, d in asm_dirs.items():
        specs[f"assemblies/{name}.md"] = dict(title=f"Assembly {name}", sources=[f"{d}/*.cs", f"{d}/*.asmdef"],
                                              gen=[("Contents", f"assembly:{name}")], prose=["Purpose", "Key flows", "Pitfalls"])
    ctx = Ctx()
    for n, e in sorted(Gen(ctx, {}).episodes.items()):
        stem = Path(e["graph"]).name.replace("PreviewGraph.asset", "")
        src = [e["scene"], e["spec"], e["asset"], f"Assets/VRDyslexia/ScenarioAuthoring/PreviewGraphs/{stem}*",
               f"Assets/VRDyslexia/ScenarioAuthoring/PreviewTimelines/{stem}*", "Assets/VRDyslexia/ScriptableObjects/ScenarioAssetCatalog.asset"]
        if e["script"]:
            src.append(e["script"])
        src.append(f"../tools/voice-staging/{e['id']}/*")
        specs[f"episodes/ep{n}.md"] = dict(title=f"Ep{n} — {re.sub(r'^Episode \d+\s*-\s*', '', e['name'])}", sources=src,
                                           gen=[("Scenario", f"episode:{n}"), ("Cast and models", f"cast:{n}"), ("Proof status", f"proof:{n}")],
                                           prose=["Story and beats", "Staging and props", "Known issues"])
    specs["tools/kimodo.md"] = dict(title="Tool: Kimodo animation pipeline", sources=["../tools/kimodo/*"],
                                    gen=[("Files", "files:../tools/kimodo")], prose=["What it does", "How to run", "Pitfalls"])
    specs["tools/rig.md"] = dict(title="Tool: Blender rig pipeline", sources=["../tools/rig/*"],
                                 gen=[("Files", "files:../tools/rig")], prose=["What it does", "How to run", "Pitfalls"])
    specs["tools/voice.md"] = dict(title="Tool: voice and audio staging", sources=["../tools/voice-staging/manifest.tsv", "../tools/audio/*",
                                                                                  "Assets/VRDyslexia/Scripts/Runtime/Preview/ScenarioAudioLibrary.cs"],
                                   gen=[("Files", "files:../tools/audio")], prose=["What it does", "How to run", "Pitfalls"])
    specs["tools/episode-qa.md"] = dict(title="Tool: episode QA gate (run before Proof)",
                                        sources=["../tools/episode-qa/*", "Assets/VRDyslexia/Scripts/Editor/Preview/ScenarioSceneAudit.Playback.cs"],
                                        gen=[("Files", "files:../tools/episode-qa")], prose=["What it does", "How to run", "Pitfalls"])
    specs["proof-workflow.md"] = dict(title="Proof workflow (GIF + MP4, Director gate)",
                                      sources=["Assets/VRDyslexia/Scripts/Editor/Preview/*Proof*.cs", "../tools/proof/*",
                                               "../.omp/agents/proof.md", "../.omp/agents/director.md"],
                                      gen=[("Proof status", "proof-table")], prose=["How to record proof", "Director gate", "Pitfalls"])
    specs["index.md"] = dict(title="VR_Dyslexia wiki", sources=["PROJECT_MAP.md", "Assets/VRDyslexia/ScriptableObjects/Scenarios/*.asset"],
                             gen=[("Episodes", "proof-table"), ("Assemblies", "assemblies"), ("Pages", "pages")], prose=["Overview"])
    return specs


wiki.Gen = Gen
wiki.page_specs = page_specs
wiki.FILL_SYSTEM = FILL_SYSTEM
wiki.PATCH_SYSTEM = PATCH_SYSTEM
