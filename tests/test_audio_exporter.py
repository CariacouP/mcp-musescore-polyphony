"""Unit and integration tests for non-destructive voice-by-voice MP3 audio export."""

import os
from pathlib import Path
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zipfile

from src.utils.audio_exporter import (
    create_filtered_score_copy,
    expand_target_list,
    export_score_audio,
    filter_mscx_xml,
    find_ffmpeg_cli,
    find_musescore_cli,
    inspect_score_voices,
    resolve_target_spec,
)


SHORT_SCORE_SATB_XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<museScore version="4.50">
  <Score>
    <Part id="1">
      <Staff id="1"/>
      <Staff id="2"/>
      <Instrument>
        <longName>Choir</longName>
        <shortName>SATB</shortName>
      </Instrument>
    </Part>
    <Staff id="1">
      <Measure>
        <voice>
          <Chord><Note><pitch>72</pitch></Note></Chord>
        </voice>
        <voice>
          <Chord><Note><pitch>64</pitch></Note></Chord>
        </voice>
      </Measure>
    </Staff>
    <Staff id="2">
      <Measure>
        <voice>
          <Chord><Note><pitch>60</pitch></Note></Chord>
        </voice>
        <voice>
          <Chord><Note><pitch>48</pitch></Note></Chord>
        </voice>
      </Measure>
    </Staff>
  </Score>
</museScore>
"""

OPEN_SCORE_SATB_XML = b"""<?xml version="1.0" encoding="UTF-8"?>
<museScore version="4.50">
  <Score>
    <Part id="1"><Staff id="1"/><Instrument><longName>Soprano</longName></Instrument></Part>
    <Part id="2"><Staff id="2"/><Instrument><longName>Alto</longName></Instrument></Part>
    <Part id="3"><Staff id="3"/><Instrument><longName>T\xc3\xa9nor</longName></Instrument></Part>
    <Part id="4"><Staff id="4"/><Instrument><longName>Basse</longName></Instrument></Part>
    <Staff id="1"><Measure><voice><Chord><Note><pitch>72</pitch></Note></Chord></voice></Measure></Staff>
    <Staff id="2"><Measure><voice><Chord><Note><pitch>64</pitch></Note></Chord></voice></Measure></Staff>
    <Staff id="3"><Measure><voice><Chord><Note><pitch>60</pitch></Note></Chord></voice></Measure></Staff>
    <Staff id="4"><Measure><voice><Chord><Note><pitch>48</pitch></Note></Chord></voice></Measure></Staff>
  </Score>
</museScore>
"""


def _write_mscz(path: Path, xml_bytes: bytes) -> str:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("score.mscx", xml_bytes)
        zf.writestr("audiosettings.json", b"{}")
    return str(path)


class TestAudioExporter(unittest.TestCase):
    """Tests for voice layout detection, XML muting, and MP3 export."""

    def test_short_score_satb_detection_and_presets(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            score_path = _write_mscz(Path(td) / "choral.mscz", SHORT_SCORE_SATB_XML)
            vmap = inspect_score_voices(score_path)

            self.assertEqual(vmap.layout, "short_score_satb")
            self.assertEqual(vmap.presets["soprano"], {("1", 0)})
            self.assertEqual(vmap.presets["alto"], {("1", 1)})
            self.assertEqual(vmap.presets["tenor"], {("2", 0)})
            self.assertEqual(vmap.presets["basse"], {("2", 1)})
            self.assertEqual(vmap.presets["femmes"], {("1", 0), ("1", 1)})
            self.assertEqual(vmap.presets["hommes"], {("2", 0), ("2", 1)})
            self.assertEqual(
                vmap.presets["tutti"],
                {("1", 0), ("1", 1), ("2", 0), ("2", 1)},
            )

    def test_open_score_satb_detection_and_presets(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            score_path = _write_mscz(Path(td) / "open.mscz", OPEN_SCORE_SATB_XML)
            vmap = inspect_score_voices(score_path)

            self.assertEqual(vmap.layout, "open_score_satb")
            self.assertEqual(vmap.presets["soprano"], {("1", 0)})
            self.assertEqual(vmap.presets["alto"], {("2", 0)})
            self.assertEqual(vmap.presets["tenor"], {("3", 0)})
            self.assertEqual(vmap.presets["basse"], {("4", 0)})
            self.assertEqual(vmap.presets["femmes"], {("1", 0), ("2", 0)})
            self.assertEqual(vmap.presets["hommes"], {("3", 0), ("4", 0)})

    def test_filter_mscx_mutes_only_unselected_voices(self) -> None:
        # Keep only Alto in short score -> staff "1", voice 1 (pitch 64)
        filtered = filter_mscx_xml(SHORT_SCORE_SATB_XML, {("1", 1)})
        root = ET.fromstring(filtered)

        play_by_pitch = {}
        for note in root.findall(".//Note"):
            pitch = note.findtext("pitch")
            play = note.findtext("play")
            play_by_pitch[pitch] = play

        self.assertIsNone(play_by_pitch["64"])  # Alto stays playable
        self.assertEqual(play_by_pitch["72"], "0")  # Soprano muted
        self.assertEqual(play_by_pitch["60"], "0")  # Tenor muted
        self.assertEqual(play_by_pitch["48"], "0")  # Bass muted

    def test_create_filtered_copy_preserves_original_and_other_zip_entries(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp_path = Path(td)
            src = _write_mscz(tmp_path / "orig.mscz", SHORT_SCORE_SATB_XML)
            orig_bytes = Path(src).read_bytes()
            dst = str(tmp_path / "filtered.mscz")

            create_filtered_score_copy(src, dst, {("1", 1)})

            self.assertEqual(Path(src).read_bytes(), orig_bytes)
            with zipfile.ZipFile(dst, "r") as zf:
                self.assertIn("audiosettings.json", zf.namelist())
                self.assertIn("score.mscx", zf.namelist())

    def test_target_resolution_and_expansion(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            score_path = _write_mscz(Path(td) / "choral.mscz", SHORT_SCORE_SATB_XML)
            vmap = inspect_score_voices(score_path)

            name, targets = resolve_target_spec("Ténor", vmap)
            self.assertEqual(name, "tenor")
            self.assertEqual(targets, {("2", 0)})

            name_sv, targets_sv = resolve_target_spec("staff:1:voice:2", vmap)
            self.assertEqual(name_sv, "staff1_voice2")
            self.assertEqual(targets_sv, {("1", 1)})

            expanded = expand_target_list("all", vmap)
            self.assertEqual(
                [n for n, _ in expanded],
                ["tutti", "soprano", "alto", "tenor", "basse", "femmes", "hommes"],
            )

    @unittest.skipIf(
        not find_musescore_cli() or not find_ffmpeg_cli(),
        "Requires MuseScore 4 CLI and ffmpeg installed locally",
    )
    def test_end_to_end_export_solo_and_highlight(self) -> None:
        example = Path("examples/string quartet/String Quartet.mscz")
        if not example.is_file():
            self.skipTest("Example score not found")

        with tempfile.TemporaryDirectory() as td:
            tmp_path = Path(td)
            local_score = tmp_path / "Quartet.mscz"
            local_score.write_bytes(example.read_bytes())

            vmap, exported = export_score_audio(
                score_path=str(local_score),
                targets="alto",
                mode="both",
                background_volume=0.25,
            )

            self.assertEqual(vmap.layout, "open_score_satb")
            self.assertEqual(len(exported), 2)
            modes = {e.mode: e for e in exported}
            self.assertIn("solo", modes)
            self.assertIn("highlight", modes)

            expected_dir = tmp_path / "audio"
            for item in exported:
                self.assertEqual(Path(item.path).parent, expected_dir)
                self.assertTrue(os.path.isfile(item.path))
                self.assertGreater(item.size_bytes, 10_000)


if __name__ == "__main__":
    unittest.main()
