# Project Map

**Read this first.** One page to find anything in this Unity project without walking the tree.
Per-area pages start at `docs/wiki/index.md`; apply the `status: active` entries of `docs/learnings.yaml`
(pipeline: `${HARNESS_TOOLS}/docs/README.md`).

Numbers between `<!-- gen:start … -->` markers are generated from the tree by `${HARNESS_TOOLS}/docs/wiki.py gen`
and refreshed on every push once `${HARNESS_TOOLS}/docs/install-hook.sh` has run; never hand-edit them.
Prose is yours: seeded once by publish.sh, never overwritten. If you move or add a top-level folder, update this file.

The project owns **<!-- gen:start count:Assets/*.cs --><!-- gen:end --> `.cs`** files in
<!-- gen:start count:Assets/*.asmdef --><!-- gen:end --> assemblies.

## 1. Search setup

| Scope (run from the Unity project root) | Visible files |
|---|---|
| `rg --files --no-ignore-dot` | <!-- gen:start search-no-ignore-dot:* --><!-- gen:end --> |
| `rg --files` | <!-- gen:start search:* --><!-- gen:end --> |
| `rg --files -g '*.cs'` | <!-- gen:start search:*.cs --><!-- gen:end --> |

Hide third-party asset packs from ripgrep and agent search with a `.ignore` file (one folder per line);
reach them with `rg --no-ignore-dot`. Git does not read `.ignore`.

## 2. Layout

| Path | Owner | What |
|---|---|---|
| `Assets/` | you | <!-- gen:start count:Assets/* --><!-- gen:end --> tracked files |
| `Assets/Scenes/` | you | <!-- gen:start count:Assets/Scenes/*.unity --><!-- gen:end --> scenes, <!-- gen:start build-scenes:enabled --><!-- gen:end --> enabled in Build Settings |
| `Packages/manifest.json` | you | package list |
| `ProjectSettings/` | Unity | re-serialized on Editor open; keep those changes out of feature commits |
| `${HARNESS_TOOLS}/` | unity-skills | harness tools (managed by publish.sh; edit upstream) |

Assemblies and their pages: `docs/wiki/index.md`.
