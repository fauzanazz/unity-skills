#!/usr/bin/env python3
"""Mix a scenario spec's audio cues onto a silent proof MP4, so directors can judge lip-sync.

    python3 tools/unity-harness/scenario/proof/mux_audio.py <spec.json> <proof.mp4> <t0> [--out OUT.mp4]
        [--types voice,murmur] [--loop-fade-at T --loop-fade-seconds S]

<t0> is the spec time (seconds) at the MP4's first frame; each cue starts at (cue.time - t0).
Without --out the MP4 is rewritten in place. The video stream is copied; one AAC track is added
(any existing audio track is replaced).

Cue clips resolve the way a scenario runtime with a cue library does:
- cueId (trimmed, lower-case) -> entry of any ScenarioAudioLibrary.asset under the spec's Assets/ (YAML lines
  `- cueId:`, `clip: {... guid: ...}`, `volume:`) -> clip guid -> .meta -> file, played at entry.volume * cue.intensity;
- if no library has the clip, <voiceDir>/manifest.tsv (spec, "N/<cueId>", file; written by
  scenario/voice/gen_voice.py) or <voiceDir>/<scenarioId>/<cueId>.* is used at cue.intensity
  (voiceDir: unity-harness.json `scenario.voiceDir`, default tools/voice-staging).
- dialogue lines with no voice audioCue get their staged placeholder from manifest.tsv
  ("N/<id>" = dialogue[N-1], text must match) at the dialogue line's time.
- loop cues (`loop: true`, or type ambient/roomtone) run to the end of the video; a later cue with the same cueId
  ramps the loop from its current volume to entry.volume * intensity over rampSeconds (instant when 0).
  Scene-driven end fades are not read from the scene; pass --loop-fade-at <spec time> --loop-fade-seconds <s>
  to ramp every loop linearly from its level to 0 over [T, T+S] (one-shots untouched; loop cues at/after T dropped).

--types limits the mix to some cue types (e.g. `voice`), handy for checking onsets with
ffmpeg silencedetect. Standard library + ffmpeg/ffprobe only.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]  # <root>/tools/unity-harness/scenario/proof/mux_audio.py
_cfg = REPO / "unity-harness.json"
CFG = json.loads(_cfg.read_text(encoding="utf-8")) if _cfg.is_file() else {}
PROJECT = REPO / CFG.get("unityProject", ".")
ASSETS = PROJECT / "Assets"
STAGING = REPO / ((CFG.get("scenario") or {}).get("voiceDir") or "tools/voice-staging")


def norm(cue_id: str) -> str:
    return (cue_id or "").strip().lower()


def load_library() -> dict[str, tuple[str, float]]:
    """cueId -> (clip guid, entry volume) from every ScenarioAudioLibrary.asset under Assets/."""
    entries: dict[str, tuple[str, float]] = {}
    for asset in sorted(ASSETS.rglob("ScenarioAudioLibrary.asset")):
        cue = guid = None
        vol = 1.0
        for line in asset.read_text(encoding="utf-8").splitlines():
            m = re.match(r"\s*- cueId:\s*(.*)$", line)
            if m:
                if cue and guid:
                    entries.setdefault(cue, (guid, vol))
                cue, guid, vol = norm(m[1]), None, 1.0
                continue
            m = re.match(r"\s*clip:\s*\{.*guid:\s*([0-9a-f]{32})", line)
            if m:
                guid = m[1]
                continue
            m = re.match(r"\s*volume:\s*([-0-9.eE]+)", line)
            if m:
                vol = float(m[1])
        if cue and guid:
            entries.setdefault(cue, (guid, vol))
    return entries


def guid_paths(wanted: set[str]) -> dict[str, Path]:
    """Resolve asset guids by reading the guid line of each .meta under Assets/."""
    found: dict[str, Path] = {}
    if not wanted:
        return found
    for root, _dirs, files in os.walk(ASSETS):
        for name in files:
            if not name.endswith(".meta"):
                continue
            meta = Path(root) / name
            try:
                with open(meta, "r", encoding="utf-8", errors="ignore") as fh:
                    head = fh.read(200)
            except OSError:
                continue
            m = re.search(r"guid:\s*([0-9a-f]{32})", head)
            if m and m[1] in wanted:
                found[m[1]] = meta.with_suffix("")
                if len(found) == len(wanted):
                    return found
    return found


def staging_file(spec_id: str, cue_id: str) -> Path | None:
    manifest = STAGING / "manifest.tsv"
    if manifest.is_file():
        with open(manifest, encoding="utf-8") as fh:
            for row in csv.DictReader(fh, delimiter="\t"):
                line_id = (row.get("line index/id") or "").split("/")[-1]
                if row.get("spec") == spec_id and norm(line_id) == cue_id and row.get("file"):
                    path = REPO / row["file"]
                    if path.is_file():
                        return path
    for path in sorted((STAGING / spec_id).glob(f"{cue_id}.*")):
        if path.suffix.lower() in (".wav", ".ogg", ".mp3", ".aif", ".aiff", ".flac", ".m4a"):
            return path
    return None


def staged_dialogue(spec_id: str, dialogue: list[dict]) -> list[tuple[str, Path, float]]:
    """(line id, file, dialogue time) for staged lines whose index and text match the spec dialogue."""
    manifest = STAGING / "manifest.tsv"
    lines: list[tuple[str, Path, float]] = []
    if not manifest.is_file():
        return lines
    with open(manifest, encoding="utf-8") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            index, _, line_id = (row.get("line index/id") or "").partition("/")
            if row.get("spec") != spec_id or not index.isdigit() or not row.get("file"):
                continue
            i = int(index) - 1
            path = REPO / row["file"]
            if 0 <= i < len(dialogue) and path.is_file() and \
                    dialogue[i].get("line", "").strip() == (row.get("text") or "").strip():
                lines.append((norm(line_id), path, float(dialogue[i].get("time", 0))))
    return lines


def probe_duration(path: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, check=True).stdout.strip()
    return float(out)


def volume_expr(points: list[tuple[float, float, float]]) -> str:
    """Piecewise-linear gain over the stream's own time t. points: (start, ramp, target), sorted."""
    expr = f"{points[-1][2]:.4f}"
    # Build from the last segment backwards: before each retrigger, hold the previous level.
    levels = []
    level = 0.0
    for start, ramp, target in points:
        levels.append((start, ramp, level, target))
        level = target
    for start, ramp, frm, to in reversed(levels):
        if ramp > 0:
            seg = f"if(lt(t,{start + ramp:.3f}),{frm:.4f}+({to:.4f}-{frm:.4f})*(t-{start:.3f})/{ramp:.3f},{expr})"
        else:
            seg = expr
        expr = f"if(lt(t,{start:.3f}),{frm:.4f},{seg})"
    return expr


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("spec")
    ap.add_argument("mp4")
    ap.add_argument("t0", type=float)
    ap.add_argument("--out")
    ap.add_argument("--types", help="comma list of cue types to include (default: all)")
    ap.add_argument("--loop-fade-at", type=float, help="spec time where every loop starts ramping to 0")
    ap.add_argument("--loop-fade-seconds", type=float, default=0.0, help="length of that ramp (0 = cut)")
    args = ap.parse_args()

    spec_path = Path(args.spec).resolve()
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    # Read clips from the project that owns the spec (a second worktree of the project too).
    global ASSETS
    ASSETS = next((p for p in spec_path.parents if p.name == "Assets"), ASSETS)
    spec_id = spec.get("scenarioId") or Path(args.spec).stem
    cues = sorted(spec.get("audioCues", []), key=lambda c: float(c.get("time", 0)))
    if args.types:
        keep = {t.strip().lower() for t in args.types.split(",")}
        cues = [c for c in cues if str(c.get("type", "")).lower() in keep]

    mp4 = Path(args.mp4).resolve()
    video_len = probe_duration(mp4)
    library = load_library()
    paths = guid_paths({library[norm(c["cueId"])][0] for c in cues if norm(c.get("cueId")) in library})

    def resolve(cue_id: str) -> tuple[Path | None, float, str]:
        if cue_id in library and library[cue_id][0] in paths and paths[library[cue_id][0]].is_file():
            return paths[library[cue_id][0]], library[cue_id][1], "library"
        staged = staging_file(spec_id, cue_id)
        return (staged, 1.0, "staging") if staged else (None, 0.0, "MISSING")

    loops: dict[str, dict] = {}
    shots: list[dict] = []
    missing: list[str] = []
    for cue in cues:
        cue_id = norm(cue.get("cueId"))
        path, entry_vol, origin = resolve(cue_id)
        start = float(cue.get("time", 0)) - args.t0
        gain = entry_vol * float(cue.get("intensity", 1.0))
        if path is None:
            missing.append(f"{cue_id}@{cue.get('time')}")
            continue
        # Roomtone/ambient types loop even without `loop: true`.
        if cue.get("loop") or any(k in str(cue.get("type", "")).lower() for k in ("ambience", "ambient", "roomtone")):
            loop = loops.setdefault(cue_id, {"path": path, "origin": origin, "start": start, "points": []})
            loop["points"].append((start - loop["start"], float(cue.get("rampSeconds", 0) or 0), gain))
        else:
            shots.append({"id": cue_id, "path": path, "origin": origin, "start": start, "gain": gain})

    # Specs whose dialogue has no voice audioCues yet: place the staged placeholder lines
    # (manifest "N/<id>" = dialogue[N-1], text must match) at their dialogue time.
    if not args.types or "voice" in {t.strip().lower() for t in args.types.split(",")}:
        cue_ids = {norm(c.get("cueId")) for c in cues}
        for line_id, path, dialogue_time in staged_dialogue(spec_id, spec.get("dialogue", [])):
            if line_id not in cue_ids:
                shots.append({"id": line_id, "path": path, "origin": "staging(dialogue)",
                              "start": dialogue_time - args.t0, "gain": 1.0})
        shots.sort(key=lambda s: s["start"])

    inputs: list[str] = []
    filters: list[str] = []
    labels: list[str] = []
    print(f"{'cue':24s} {'start':>7s} {'gain':>5s}  source")
    for i, shot in enumerate(shots):
        inputs += ["-i", str(shot["path"])]
        trim = f"atrim=start={-shot['start']:.3f}," if shot["start"] < 0 else ""
        delay = max(0, round(shot["start"] * 1000))
        filters.append(f"[{i + 1}:a]{trim}aresample=48000,aformat=channel_layouts=stereo,"
                       f"volume={shot['gain']:.4f},adelay={delay}:all=1[s{i}]")
        labels.append(f"[s{i}]")
        print(f"{shot['id']:24s} {shot['start']:7.2f} {shot['gain']:5.2f}  {shot['origin']}: {os.path.relpath(shot['path'], REPO)}")
    for k, (cue_id, loop) in enumerate(loops.items()):
        i = len(shots) + k
        inputs += ["-stream_loop", "-1", "-i", str(loop["path"])]
        start = loop["start"]
        span = max(0.0, video_len - max(start, 0.0))
        pts = loop["points"]
        if args.loop_fade_at is not None:
            # ponytail: ramps from the last target, not a mid-ramp level (same as retriggers here).
            fade = args.loop_fade_at - args.t0 - start
            pts = [p for p in pts if p[0] < fade] + [(fade, args.loop_fade_seconds, 0.0)]
        # For looped cues the gain expression runs on the loop's own clock (0 = first trigger).
        skip = -start if start < 0 else 0.0
        filters.append(f"[{i + 1}:a]atrim=start={skip:.3f}:duration={span:.3f},asetpts=PTS-STARTPTS,"
                       f"aresample=48000,aformat=channel_layouts=stereo,"
                       f"volume='{volume_expr([(p[0] - skip, p[1], p[2]) for p in pts])}':eval=frame,"
                       f"adelay={max(0, round(start * 1000))}:all=1[l{k}]")
        labels.append(f"[l{k}]")
        steps = ", ".join(f"{p[0] + start:.0f}s->{p[2]:.2f}" + (f"/{p[1]:.0f}s" if p[1] else "") for p in pts)
        print(f"{cue_id:24s} {start:7.2f}  loop  {loop['origin']}: {os.path.relpath(loop['path'], REPO)}  [{steps}]")
    if missing:
        print("no clip for:", ", ".join(missing), file=sys.stderr)
    if not labels:
        print("nothing to mix", file=sys.stderr)
        return 1

    filters.append(f"{''.join(labels)}amix=inputs={len(labels)}:duration=longest:normalize=0,"
                   f"apad,atrim=duration={video_len:.3f}[mix]")
    out = Path(args.out).resolve() if args.out else mp4
    fd, tmp = tempfile.mkstemp(suffix=".mp4", dir=out.parent)
    os.close(fd)
    graph = Path(tmp).with_suffix(".filter")
    graph.write_text(";\n".join(filters), encoding="utf-8")
    cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(mp4), *inputs,
           "-filter_complex_script", str(graph), "-map", "0:v", "-map", "[mix]",
           "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", tmp]
    try:
        subprocess.run(cmd, check=True)
        os.replace(tmp, out)
    finally:
        graph.unlink(missing_ok=True)
        if os.path.exists(tmp):
            os.unlink(tmp)
    print(f"wrote {out} ({len(shots)} one-shots, {len(loops)} loops, {len(missing)} missing)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
