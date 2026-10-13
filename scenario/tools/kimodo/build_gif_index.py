#!/usr/bin/env python3
"""Build an HTML index of the clip GIFs, optionally grouped (e.g. by the scene that uses them).

    python3 build_gif_index.py ~/kimodo-out/gifs [groups.tsv]

groups.tsv rows: `Title<TAB>ClipA ClipB ...` (# comments allowed). Clips no group names land in
a last section. Writes index.html next to the GIFs. Open it to see every clip playing at once,
which is the fastest way to judge whether a take is worth keeping.
"""
import os
import sys

CSS = """
body { font: 14px/1.5 -apple-system, system-ui, sans-serif; margin: 32px; background: #fafafa;
       color: #222; }
h1 { font-size: 20px; }
h2 { font-size: 15px; margin-top: 34px; padding-bottom: 6px; border-bottom: 1px solid #ddd;
     color: #444; font-weight: 600; }
.grid { display: flex; flex-wrap: wrap; gap: 14px; }
figure { margin: 0; background: #fff; border: 1px solid #e2e2e2; border-radius: 6px;
         padding: 6px; }
img { display: block; width: 240px; height: 240px; }
figcaption { text-align: center; font-size: 12px; padding: 4px 0 2px; color: #555; }
p.note { color: #666; max-width: 62em; }
"""


def load_groups(path):
    groups = []
    for line in open(path, encoding="utf-8"):
        if line.startswith("#") or "\t" not in line:
            continue
        title, clips = line.rstrip("\n").split("\t", 1)
        groups.append((title, clips.split()))
    return groups


def section(html, title, clips):
    html.append(f"<h2>{title}</h2><div class=grid>")
    for c in clips:
        html.append(f"<figure><img src='{c}.gif' alt='{c}' loading=lazy>"
                    f"<figcaption>{c}</figcaption></figure>")
    html.append("</div>")


def main(outdir, groups_path=None):
    present = {f[:-4] for f in os.listdir(outdir) if f.endswith(".gif")}
    placed, html = set(), [
        "<!doctype html><meta charset=utf-8><title>Kimodo clips</title>",
        f"<style>{CSS}</style>",
        "<h1>Kimodo clips</h1>",
        "<p class=note>Stick figures drawn from the raw joint data, viewed three-quarters-on. "
        "Orange is the character's left side, blue is their right. The grey line is the floor.</p>",
    ]

    for title, clips in (load_groups(groups_path) if groups_path else []):
        shown = [c for c in clips if c in present]
        if shown:
            placed.update(shown)
            section(html, title, shown)

    leftover = sorted(present - placed)
    if leftover:
        section(html, "Not referenced by the groups above" if placed else "All clips", leftover)

    path = os.path.join(outdir, "index.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(html) + "\n")
    print(f"{len(present)} gifs indexed -> {path}")


if __name__ == "__main__":
    a = sys.argv[1:]
    main(os.path.expanduser(a[0] if a else "~/kimodo-out/gifs"), a[1] if len(a) > 1 else None)
