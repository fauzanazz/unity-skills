#!/usr/bin/env python3
"""Generate placeholder voice WAVs for scenario specs with macOS `say`, and update <voiceDir>/manifest.tsv.

Usage: python3 tools/unity-harness/scenario/voice/gen_voice.py <spec.json> [...]

Voices: unity-harness.json `scenario.voices`, speaker -> {"say": <macOS voice>, "locale": "en_US", "pitch": semitones,
"tempo": multiplier on top of the pitch shift's natural speed change}. "default" fills missing keys and unlisted
speakers; with neither `say` nor `locale` anywhere the voice is Samantha (en_US). A locale alone picks its first
installed voice (`say -v ?`); `say` and `locale` together must agree, so a voice in the wrong language fails here
instead of reading the lines with the wrong accent. Each speaker's voice id + locale is printed on first use.

Pipeline: `say -v <voice>` -> ffmpeg pitch shift (asetrate) + tempo -> 44.1 kHz mono s16 WAV at
<voiceDir>/<scenarioId>/<cueId>.wav (`scenario.voiceDir`, default tools/voice-staging, relative to the repo root).
Spec: scenarioId, beats[{beatId, endTime}], dialogue[{time, speaker, line, beatId}], and one
audioCues[{type: "voice", time, target: speaker lower-cased, cueId}] per dialogue line at the line's time.
window_s = gap to the next dialogue line (any speaker), or the line's beat end for the last.
Manifest rows of other specs are kept; stale wavs in a regenerated spec folder are removed.
"""
import csv, functools, json, os, re, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]  # <root>/tools/unity-harness/scenario/voice/gen_voice.py
_cfg = ROOT / 'unity-harness.json'
SCENARIO = (json.loads(_cfg.read_text()) if _cfg.is_file() else {}).get('scenario') or {}
VOICES = SCENARIO.get('voices') or {}
REL = SCENARIO.get('voiceDir', 'tools/voice-staging')
STAGE = str(ROOT / REL)
OUT_SR = 44100
DEFAULT_VOICE = {'say': 'Samantha', 'locale': 'en_US'}
FIELDS = ['spec', 'line index/id', 'speaker', 'text', 'file', 'duration_s', 'window_s', 'overrun']


def tts_text(text):
    """Spoken form only (manifest/spec keep the scripted text). `Ma...kan` (ellipsis inside a word) is a
    syllable-by-syllable decoding read: slow rate, 0.7 s gaps. Other inner ellipses become 0.3 s pauses."""
    core = text.strip().strip('.').strip()
    if re.search(r'\w\.\.\.\w', core):
        return '[[rate 90]]' + '[[slnc 700]]'.join(core.split('...'))
    return core.replace('...', '[[slnc 300]]') if '...' in text else text


def parse_voices(listing):
    """`say -v ?` output -> {voice name: locale}. Names may contain spaces: `Eddy (English (US)) en_US    # Hi`."""
    return {m[1]: m[2] for m in re.finditer(r'^(.+?)\s+([a-z]{2,3}_[A-Za-z0-9]+)\s+#', listing, re.M)}


@functools.cache
def installed_voices():
    return parse_voices(subprocess.run(['say', '-v', '?'], capture_output=True, text=True, check=True).stdout)


def voice_for(speaker, voices, installed):
    """(voice, locale, pitch semitones, tempo) for a speaker; SystemExit when the config can't be honoured."""
    v = {**voices.get('default', {}), **voices.get(speaker, {})}
    if 'say' not in v and 'locale' not in v:
        v = {**DEFAULT_VOICE, **v}
    say, loc = v.get('say'), (v.get('locale') or '').replace('-', '_') or None
    if say is None:
        say = next((n for n, l in installed.items() if l == loc), None)
        if say is None:
            raise SystemExit(f'{speaker}: no installed `say` voice for locale {loc} (System Settings > Spoken Content)')
    elif say not in installed:
        raise SystemExit(f'{speaker}: `say` voice {say!r} is not installed (`say -v ?` lists them)')
    elif loc is None:
        loc = installed[say]
    elif installed[say] != loc:
        raise SystemExit(f'{speaker}: voice {say} speaks {installed[say]}, but the config says locale {loc}')
    return say, loc, float(v.get('pitch', 0)), float(v.get('tempo', 1))


def probe(path, entry):
    return subprocess.check_output(['ffprobe', '-v', 'error', '-show_entries', entry,
                                    '-of', 'default=nw=1:nk=1', path], text=True).split()[0]


def synth(text, voice, out):
    name, _, st, tempo = voice
    with tempfile.TemporaryDirectory(prefix='voice-') as td:
        aiff = os.path.join(td, 'src.aiff')
        subprocess.run(['say', '-v', name, '-o', aiff, tts_text(text)], check=True)
        cmd = ['ffmpeg', '-v', 'error', '-y', '-i', aiff]
        if st or tempo != 1:
            sr = int(probe(aiff, 'stream=sample_rate'))  # 22.05 kHz for compact voices, higher for premium ones
            cmd += ['-af', f'asetrate={sr * 2 ** (st / 12):.6f},aresample={OUT_SR},atempo={tempo:.8f}']
        subprocess.run(cmd + ['-ar', str(OUT_SR), '-ac', '1', '-c:a', 'pcm_s16le', out], check=True)
    return float(probe(out, 'format=duration'))


@functools.cache
def speaker_voice(speaker):
    voice = voice_for(speaker, VOICES, installed_voices())
    print(f'{speaker}: voice {voice[0]} ({voice[1]}) pitch {voice[2]:+g} tempo {voice[3]:g}')
    return voice


def rows_for(path):
    spec = json.load(open(path, encoding='utf-8'))
    sid = spec['scenarioId']
    beat_end = {b['beatId']: float(b['endTime']) for b in spec['beats']}
    voices = [c for c in spec['audioCues'] if c['type'] == 'voice']
    lines = spec['dialogue']
    outdir = os.path.join(STAGE, sid)
    os.makedirs(outdir, exist_ok=True)
    rows, ids = [], set()
    for i, line in enumerate(lines):
        t, who = float(line['time']), line['speaker']
        cue = [c for c in voices if abs(float(c['time']) - t) < 1e-3 and c['target'] == who.lower()]
        assert len(cue) == 1, f'{sid} line {i + 1} @{t} {who}: {len(cue)} voice cues'
        cid = cue[0]['cueId']
        ids.add(cid)
        window = (float(lines[i + 1]['time']) if i + 1 < len(lines) else beat_end[line['beatId']]) - t
        dur = synth(line['line'], speaker_voice(who), os.path.join(outdir, cid + '.wav'))
        rows.append(dict(zip(FIELDS, [sid, f'{i + 1}/{cid}', who, line['line'], f'{REL}/{sid}/{cid}.wav',
                                      f'{dur:.3f}', f'{window:.3f}', f'{max(dur - window, 0):.3f}'])))
        print(f'{cid}\t{dur:.2f}/{window:.2f}' + ('\tOVERRUN' if dur > window else ''))
    for f in os.listdir(outdir):
        if f.endswith('.wav') and f[:-4] not in ids:
            os.remove(os.path.join(outdir, f))
            print('removed stale', f)
    return sid, rows


if __name__ == '__main__':
    if len(sys.argv) < 2 or sys.argv[1].startswith('-'):
        sys.exit(__doc__)
    assert tts_text('...to...geth...') == '[[rate 90]]to[[slnc 700]]geth'
    assert tts_text('Oh... so it is gone.') == 'Oh[[slnc 300]] so it is gone'
    assert tts_text('Come and play.') == 'Come and play.'
    manifest = os.path.join(STAGE, 'manifest.tsv')
    old = list(csv.DictReader(open(manifest, encoding='utf-8'), delimiter='\t')) if os.path.exists(manifest) else []
    new = dict(rows_for(p) for p in sys.argv[1:])
    out = [r for r in old if r['spec'] not in new]
    for sid, rows in new.items():
        out += rows
    out.sort(key=lambda r: r['spec'])  # stable: keeps line order within a spec
    with open(manifest, 'w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, delimiter='\t', lineterminator='\n')
        w.writeheader()
        w.writerows(out)
