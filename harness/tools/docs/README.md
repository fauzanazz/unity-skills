# docs pipeline (unity-harness)

Patch-based wiki and learnings for a Unity project, modelled on cubic's AI wiki and learnings,
with one difference: pages are **patched** from diffs instead of regenerated.
The model (default DeepSeek V4.1 Flash) is called through omp
(`omp -p --model <docs.model> --no-tools`, with a temp cwd); omp holds the credentials, so the pipeline needs no API key.
Published by unity-skills `publish.sh` (harness layer) to `tools/unity-harness/docs/`; edit upstream, not here.

`P` below is the Unity project directory (`unityProject` in `unity-harness.json`, default `.` = the repo root).

| Thing | Where |
|---|---|
| Config | `unity-harness.json` at the repo root: `unityProject`, `docs.genDocs` (default `["PROJECT_MAP.md", "AGENTS.md"]`), `docs.model`, `docs.codeRoot` (project-owned code, default `Assets`), `docs.rootPaths` (nested layout only) |
| Project gen kinds | `tools/wiki_ext.py` at the repo root (optional): imported after `wiki.py`; may subclass `wiki.Gen` and reassign `wiki.Gen`, `wiki.page_specs`, `wiki.FILL_SYSTEM`, `wiki.PATCH_SYSTEM` |
| Wiki | `P/docs/wiki/` (`index.md` and `AGENTS.md` seeded by publish.sh; `bootstrap` adds one page per assembly) |
| Last synced SHAs | `P/docs/wiki/.sync` (`<project dir name> <sha>`, plus `root <sha>` when `P` is a nested git repo) |
| Learnings | `P/docs/learnings.yaml` (seeded empty by publish.sh) |
| Sync output | branch `wiki-sync` in `P`'s repo (plumbing commits, no checkout), plus `wiki-sync` in the outer repo when a `../` gen doc changes; merge them yourself |
| Hook log, cost log, lock | `<git-dir>/docs-pipeline.{log,lock}`, `<git-dir>/docs-pipeline-cost.jsonl` (untracked) |

Layouts: `unityProject: "."` (single repo), or a nested Unity git repo inside an outer repo (`"unityProject": "MyGame"`);
paths starting `../` and the `docs.rootPaths` prefixes then resolve in the outer repo. A plain subdirectory of the same
repo is not supported. Requires a git repo with at least one commit for `sync`; `gen`/`drift` read `git ls-files`.

## Setup

You need `uv` and `omp` on `PATH`, with omp logged in to the provider of `docs.model` (an exact `<provider>/<id>`; the sync stops if omp answers from a fallback model). Python deps are inline (`pyyaml`).

```sh
tools/unity-harness/docs/install-hook.sh            # chain the sync after the git-lfs pre-push hook (idempotent)
tools/unity-harness/docs/install-hook.sh --uninstall
uv run --script tools/unity-harness/docs/test_pipeline.py   # self-check: no model calls, no writes
```

## How a page works

- The front matter `sources:` holds globs that map code to the page, like CODEOWNERS. Globs are relative to `P`; prefix `../` for outer-repo paths (nested layout). A `*` also crosses `/`.
- `<!-- gen:start kind:arg -->` … `<!-- gen:end -->` blocks are written by a parser with no model:
  - `assembly:Name`, `assemblies`, `files:dir`, `pages`
  - plus whatever `tools/wiki_ext.py` adds (a method `gen_<kind>` on the `Gen` subclass serves `<!-- gen:start <kind>:arg -->`)
- Prose sections are written by the model. A model edit that touches front matter or a gen block is rejected.

### Generated counts outside the wiki

The `docs.genDocs` files carry the same markers, usually inline (`<!-- gen:start count:Assets/Scenes/*.unity -->14<!-- gen:end -->`). `gen` and every `sync` refresh them with no model call; they are never model-patched.

- `count:GLOB` (tracked files, `.meta` excluded), `search:GLOB` / `search-no-ignore-dot:GLOB` (what `rg --files` lists from `P`), `asm-cs:Name`
- `build-scenes:all|enabled` (`EditorBuildSettings`), `grep:LITERAL@GLOB` (files containing a string), `undocumented:DOC` (`.cs` under `docs.codeRoot` the doc never names)

## Commands

```sh
W="uv run --script tools/unity-harness/docs/wiki.py"; L="uv run --script tools/unity-harness/docs/learn.py"
$W gen                              # refresh gen blocks in the working tree ($0)
$W bootstrap [--fill]               # create missing pages + .sync; --fill writes stub prose (1 call/page)
$W fill [--rewrite] [page ...]      # write stub (or all) prose sections of the given pages
$W sync                             # what the hook runs: .sync..HEAD -> affected pages -> wiki-sync branch
$W sync --since HEAD~1 --until HEAD --dry-run       # print matched pages, prompts and estimates; no call, no write
$W sync --offline                   # no model; commits only gen-block updates to wiki-sync
$W drift                            # monthly ($0): dead globs, bad path:line, broken links, stale gen, stubs; plus dead
                                    #   backticked paths/links in the genDocs and P/docs/*.md (not archive/)
$L list [--status active]           # learnings
$L accept L003 | $L dismiss L003 [--reason ...]
$L ingest report.md ...             # 'Cause' / 'Open issues' text -> CREATE/IMPROVE/REMOVE/KEEP
$L mine [--dry-run]                 # new user corrections in omp sessions + new docs/reports/*.md
$L cleanup [--dry-run]              # weekly ($0): merge near-duplicates, archive stale entries
```

The cadence is: `sync` on every push (hook), then weekly `$L mine && $L cleanup`, then monthly `$W drift`.

## Sync flow (per push)

1. `git diff --name-only <.sync>..HEAD` in `P`, plus (nested layout) the outer repo since its own SHA (paths get a `../` prefix).
2. Match the changed paths against each page's `sources`.
3. Each affected page gets one call carrying the page, the diff of only its matched text files, and the matching **active** learnings.
   - If a page matched only assets (`.unity`, `.asset`, `.fbx`, …), it gets no call; its gen blocks cover those facts.
4. The model replies with a unified diff or `NO_CHANGE`.
5. The diff must apply (each hunk's old text is found in the page; header line numbers only pick between repeats), leave front matter and gen blocks untouched, and every added `path:line` must exist with that many lines at HEAD. Anything else is rejected and logged.
6. Gen blocks are refreshed on all pages, then everything is committed to `wiki-sync`.
   - While `wiki-sync` is unmerged, new runs stack on top of it.
   - `.sync` advances only when nothing was rejected, so failures are retried on the next push.
   - Nothing is pushed.

A push that touches no page source makes **0 model calls**.

## Cost model

- Each call costs about `prompt chars / 4 + ~9.4k` input tokens (the ~9.4k is omp's own per-call overhead), plus about 1.5k output tokens for a patch or 2.5k for a fill.
- `--dry-run` prints an estimate using the rates omp's model registry reports (`omp models --json`). Your OpenCode Go plan may bill differently.
- Each real call appends the actual tokens and omp's cost figure to `.git/docs-pipeline-cost.jsonl`.
- Typical costs:
  - a push touching one assembly is one call of about 11–15k input tokens
  - a bootstrap fill is one call per page
  - session mining is one call per 40 candidate messages

## Learnings

- Each entry has: `id`, `rule`, `scope` (globs), `do_not_apply_when`, `provenance` (commit / session / report refs), `status` (proposed → active via `accept`, archived via `dismiss` / REMOVE / cleanup), `created`, `updated`.
- The model only proposes per-signal ops. The script applies them one entry at a time, so the file is never regenerated.
- Session mining reads only top-level omp transcripts of this repo (`~/.omp/agent/sessions/-<repo path relative to $HOME with / replaced by ->`). It keeps messages with `attribution: user` that look like a rule ("don't", "always", "never", "instead", …), skips agent briefs ("You are …"), and lets the model drop everything that isn't a reusable rule (SKIP).
