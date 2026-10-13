#!/usr/bin/env python3
"""Scenario layer (L2): gen_voice's voices map, loop_trim's selftest, publish --with-scenario persistence, leak guard.

    python3 tests/test_scenario.py
"""

import importlib.util
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
TOOLS = REPO / "scenario" / "tools"
sys.path.insert(0, str(REPO / "scripts"))

import proof_loop as pl  # noqa: E402

spec = importlib.util.spec_from_file_location("gen_voice", TOOLS / "voice" / "gen_voice.py")
gv = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gv)

INSTALLED = gv.parse_voices(
    "Samantha            en_US    # Hello! My name is Samantha.\n"
    "Daniel              en_GB    # Hello! My name is Daniel.\n"
    "Eddy (English (US)) en_US    # Hello! My name is Eddy.\n"
    "Damayanti           id_ID    # Halo! Nama saya Damayanti.\n"
)


class TestGenVoice(unittest.TestCase):
    def test_parse_voices_keeps_names_with_spaces(self):
        self.assertEqual(INSTALLED["Eddy (English (US))"], "en_US")
        self.assertEqual(INSTALLED["Damayanti"], "id_ID")

    def test_no_config_is_samantha(self):
        self.assertEqual(gv.voice_for("Teacher", {}, INSTALLED), ("Samantha", "en_US", 0.0, 1.0))

    def test_speaker_overrides_default(self):
        voices = {"default": {"say": "Daniel", "pitch": 1}, "Kid": {"pitch": 4, "tempo": 0.9}}
        self.assertEqual(gv.voice_for("Kid", voices, INSTALLED), ("Daniel", "en_GB", 4.0, 0.9))
        self.assertEqual(gv.voice_for("Teacher", voices, INSTALLED), ("Daniel", "en_GB", 1.0, 1.0))

    def test_locale_alone_picks_installed_voice(self):
        self.assertEqual(gv.voice_for("Mum", {"Mum": {"locale": "id-ID"}}, INSTALLED)[:2], ("Damayanti", "id_ID"))

    def test_wrong_language_or_missing_voice_fails(self):
        with self.assertRaises(SystemExit):
            gv.voice_for("Mum", {"Mum": {"say": "Samantha", "locale": "id_ID"}}, INSTALLED)
        with self.assertRaises(SystemExit):
            gv.voice_for("Mum", {"Mum": {"say": "Nobody"}}, INSTALLED)
        with self.assertRaises(SystemExit):
            gv.voice_for("Mum", {"Mum": {"locale": "fr_FR"}}, INSTALLED)

    def test_tts_text(self):
        self.assertEqual(gv.tts_text("...to...geth..."), "[[rate 90]]to[[slnc 700]]geth")
        self.assertEqual(gv.tts_text("Oh... so it is gone."), "Oh[[slnc 300]] so it is gone")


class TestLoopTrim(unittest.TestCase):
    def test_selftest(self):
        try:
            import numpy, scipy  # noqa: F401
        except ImportError:
            self.skipTest("numpy/scipy not installed")
        r = subprocess.run([sys.executable, str(TOOLS / "kimodo" / "loop_trim.py"), "--selftest"],
                           capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("selftest ok", r.stdout)


class TestScenarioPublish(unittest.TestCase):
    def publish(self, target, *args, check=True):
        return subprocess.run([str(REPO / "publish.sh"), "--agent", "claude", *args, target],
                              check=check, capture_output=True, text=True, timeout=120)

    def test_with_scenario_persists_and_drops_cleanly(self):
        with tempfile.TemporaryDirectory() as fd:
            t = Path(fd)
            tool = t / "tools/unity-harness/scenario/voice/gen_voice.py"
            self.publish(fd, "--with-scenario")
            self.assertTrue(tool.is_file())
            self.assertEqual(json.loads((t / "unity-harness.json").read_text())["layers"],
                             ["proof-loop", "harness", "scenario"])
            self.assertEqual(pl._validate_host(fd, pl.HOSTS["claude"], "claude"), [])
            self.publish(fd)  # plain republish keeps the persisted layer
            self.assertTrue(tool.is_file())
            self.publish(fd, "--layers", "proof-loop,harness")
            self.assertFalse((t / "tools/unity-harness/scenario").exists())
            self.assertFalse((t / ".claude/skills/scenario-video-proof").exists())

    def test_scenario_needs_harness(self):
        with tempfile.TemporaryDirectory() as fd:
            r = self.publish(fd, "--layers", "proof-loop,scenario", check=False)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("needs harness", r.stderr)

    def test_validate_host_flags_missing_scenario_tool(self):
        with tempfile.TemporaryDirectory() as fd:
            self.publish(fd, "--with-scenario")
            (Path(fd) / "tools/unity-harness/scenario/proof/mux_audio.py").unlink()
            errors = pl._validate_host(fd, pl.HOSTS["claude"], "claude")
            self.assertTrue(any("scenario tools/unity-harness/scenario/proof/mux_audio.py missing" in e for e in errors))


class TestLeaks(unittest.TestCase):
    def test_no_source_project_terms(self):
        pat = re.compile(r"Ari|VRDyslexia|VR_Dyslexia|Ep[0-9]|Ibu|/Users/")
        roots = [REPO / "scenario", REPO / "harness" / "tools" / "atlas"]
        hits = [f"{p}:{n}" for r in roots for p in r.rglob("*") if p.is_file() and "__pycache__" not in p.parts
                for n, line in enumerate(p.read_text(errors="replace").splitlines(), 1) if pat.search(line)]
        self.assertEqual(hits, [])


if __name__ == "__main__":
    unittest.main()
