---
title: Wiki entry point for agents
sources: []
---
# Wiki — agent entry point

- Start at [index.md](index.md).
- Each page's front matter `sources:` lists the code it documents (like CODEOWNERS). Check the page for the area you touch before searching.
- Tables between `<!-- gen:start … -->` and `<!-- gen:end -->` are parser output (`${HARNESS_TOOLS}/docs/wiki.py gen`). Never hand-edit them; fix the source instead.
- Prose is patched on push by `${HARNESS_TOOLS}/docs/wiki.py sync` onto the `wiki-sync` branch; the user merges it.
- Project learnings (traps, rules): `docs/learnings.yaml`. Apply entries with `status: active`; respect each `do_not_apply_when`.
