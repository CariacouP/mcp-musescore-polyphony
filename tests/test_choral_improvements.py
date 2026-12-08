import asyncio
import json
import os
import unittest
from typing import Any, Dict, List

from src.client.websocket_client import MuseScoreClient
from src.tools.analysis import analyze_harmony_data, parse_key_spec, simulate_changes_in_memory
from src.utils.lilypond_converter import json_to_lilypond
from src.utils.measure_formatter import format_measures_table, parse_pitch_flexible
from src.utils.response_formatter import build_score_metadata


def _note(pitch_midi: int, tpc: int, start_tick: int, duration: int = 480, voice: int = 0) -> Dict[str, Any]:
    return {
        "name": "Chord",
        "startTick": start_tick,
        "durationTicks": duration,
        "voice": voice,
        "isTie": False,
        "isTuplet": False,
        "notes": [{"pitchMidi": pitch_midi, "tpc": tpc, "pitchName": ""}],
    }


def _make_satb_score(measures_spec: List[Dict[str, Any]], key_sig: int = -3) -> Dict[str, Any]:
    """Build a minimal 2-staff SATB score JSON (staff0: v0=S, v1=A; staff1: v0=T, v1=B)."""
    measures = []
    for idx, m in enumerate(measures_spec):
        m_num = m["measure"]
        m_start = m.get("startTick", idx * 1920)
        s0 = list(m.get("staff0", []))
        s1 = list(m.get("staff1", []))
        if idx == 0:
            s0.insert(0, {"name": "KeySig", "key": key_sig, "startTick": m_start, "durationTicks": 0, "voice": 0})
            s0.insert(0, {"name": "TimeSig", "timesig": "4/4", "startTick": m_start, "durationTicks": 0, "voice": 0})
        measures.append({
            "measure": m_num,
            "startTick": m_start,
            "durationTicks": m.get("durationTicks", 1920),
            "elements": {"staff0": s0, "staff1": s1},
        })
    return {
        "title": "Test Choral",
        "scoreName": "choral_test.mscz",
        "filePath": "/tmp/choral_test.mscz",
        "dirty": True,
        "readTimestamp": "2026-12-04T00:00:00Z",
        "numMeasures": len(measures),
        "staves": [
            {"name": "staff0", "shortName": "SA", "visible": True},
            {"name": "staff1", "shortName": "TB", "visible": True},
        ],
        "measures": measures,
    }


class TestChoralImprovements(unittest.TestCase):
    def test_get_measures_table_on_fixture(self) -> None:
        fixture_path = os.path.join(os.path.dirname(__file__), "fixtures", "score_dump.json")
        with open(fixture_path, "r", encoding="utf-8") as f:
            raw = json.load(f)
        analysis = raw["result"]["analysis"]
        table = format_measures_table(analysis, start_measure=1, end_measure=2)
        self.assertIn("[Métadonnées]", table)
        self.assertIn("Hash:", table)
        self.assertIn("### Mesure 1", table)
        self.assertIn("### Mesure 2", table)
        self.assertNotIn("### Mesure 3", table)
        self.assertIn("| Temps | S (", table)
        self.assertNotIn("\\key c \\major", table)
        self.assertNotIn("s8", table)

    def test_json_to_lilypond_dict_selection(self) -> None:
        sel = {
            "startStaff": 0,
            "endStaff": 1,
            "startTick": 0,
            "elements": {
                "staff0": [_note(60, 14, 0, 480, voice=0)],
            },
        }
        lily = json_to_lilypond(sel)
        self.assertIn("c'4", lily)
        self.assertNotEqual(lily.strip(), "<< >>")

    def test_metadata_header_exposes_file_state(self) -> None:
        score = _make_satb_score([{"measure": 1, "staff0": [], "staff1": []}])
        meta = build_score_metadata(score)
        self.assertIn("Fichier: choral_test.mscz", meta)
        self.assertIn("Chemin: /tmp/choral_test.mscz", meta)
        self.assertIn("Modifications non enregistrées: Oui", meta)
        self.assertIn("Hash:", meta)

    def test_websocket_requests_are_serialized(self) -> None:
        events: List[str] = []

        class FakeWebSocket:
            closed = False

            async def send(self, payload: str) -> None:
                action = json.loads(payload)["action"]
                events.append(f"send:{action}")
                await asyncio.sleep(0.02)

            async def recv(self) -> str:
                last_action = events[-1].split(":")[1]
                events.append(f"recv:{last_action}")
                return json.dumps({"status": "success", "result": last_action})

            async def close(self) -> None:
                self.closed = True

        async def run_parallel() -> None:
            client = MuseScoreClient()
            client.websocket = FakeWebSocket()
            r1, r2 = await asyncio.gather(
                client.send_command("first"),
                client.send_command("second"),
            )
            self.assertEqual(r1["result"], "first")
            self.assertEqual(r2["result"], "second")

        asyncio.run(run_parallel())
        # Strict FIFO send->recv pairing with no interleaving
        self.assertEqual(events, ["send:first", "recv:first", "send:second", "recv:second"])

    def test_parse_pitch_flexible(self) -> None:
        midi_f2, tpc_f2, disp_f2 = parse_pitch_flexible("Fa2")
        self.assertEqual((midi_f2, tpc_f2, disp_f2), (41, 13, "Fa2"))

        midi_bb1, tpc_bb1, disp_bb1 = parse_pitch_flexible("Si♭1")
        self.assertEqual((midi_bb1, tpc_bb1, disp_bb1), (34, 12, "Si♭1"))

        midi_en, tpc_en, _ = parse_pitch_flexible("Bb1")
        self.assertEqual((midi_en, tpc_en), (34, 12))

        midi_ly, tpc_ly, _ = parse_pitch_flexible("f,")
        self.assertEqual((midi_ly, tpc_ly), (41, 13))

    def test_sensible_doubling_on_eighth_slice_measure_12(self) -> None:
        # Measure 12 in Eb major (sensible = D, pc=2):
        # Soprano holds Ré4 (62) on beat 3 (tick 960..1440)
        # Bass plays Fa2 (1.0), Si♭1 (2.0), Ré2 (2.5), Ré2 (3.0), Fa2 (3.5)
        score = _make_satb_score(
            [
                {
                    "measure": 12,
                    "startTick": 0,
                    "staff0": [
                        _note(63, 11, 0, 960, voice=0),    # S: Mi♭4 (1.0-2.5)
                        _note(62, 16, 960, 480, voice=0),  # S: Ré4 (3.0)
                        _note(63, 11, 1440, 480, voice=0), # S: Mi♭4 (4.0)
                        _note(58, 12, 0, 1920, voice=1),   # A: Si♭3
                    ],
                    "staff1": [
                        _note(53, 13, 0, 1920, voice=0),   # T: Fa3
                        _note(41, 13, 0, 480, voice=1),    # B: Fa2 (1.0)
                        _note(34, 12, 480, 240, voice=1),  # B: Si♭1 (2.0)
                        _note(38, 16, 720, 240, voice=1),  # B: Ré2 (2.5)
                        _note(38, 16, 960, 240, voice=1),  # B: Ré2 (3.0) -> DOUBLES S Ré4!
                        _note(41, 13, 1200, 240, voice=1), # B: Fa2 (3.5)
                        _note(39, 11, 1440, 480, voice=1), # B: Mi♭2 (4.0)
                    ],
                }
            ],
            key_sig=-3,
        )
        report = analyze_harmony_data(score, start_measure=12, end_measure=12, key="Eb")
        self.assertIn("Doubled leading tone (sensible)", report)
        self.assertIn("temps 3.0", report)

        # Now simulate replacing Bass beat 3.0 with Fa2
        sim = simulate_changes_in_memory(
            score,
            [{"measure": 12, "voice": "B", "beat": 3.0, "new_pitch": "Fa2"}],
            start_measure=12,
            end_measure=12,
            key="Eb",
        )
        self.assertIn("Ligne résultante des voix modifiées", sim)
        self.assertIn("Fa2 (3.0)", sim)
        self.assertNotIn("Doubled leading tone (sensible)", sim)

    def test_modulation_keys_map(self) -> None:
        # Measure 1 in Eb major (D is sensible), Measure 20 in Gm (F# is sensible, D is dominant)
        score = _make_satb_score(
            [
                {
                    "measure": 1,
                    "startTick": 0,
                    "staff0": [_note(67, 15, 0, 1920, 0), _note(63, 11, 0, 1920, 1)],
                    "staff1": [_note(58, 12, 0, 1920, 0), _note(51, 11, 0, 1920, 1)],
                },
                {
                    "measure": 20,
                    "startTick": 1920,
                    # Gm dominant chord: D - F# - A - D (D doubled is valid in Gm, NOT sensible!)
                    "staff0": [_note(62, 16, 1920, 1920, 0), _note(57, 17, 1920, 1920, 1)],
                    "staff1": [_note(54, 20, 1920, 1920, 0), _note(50, 16, 1920, 1920, 1)],
                },
            ],
            key_sig=-3,
        )
        keys_map = [{"measure": 1, "key": "Eb"}, {"measure": 20, "key": "Gm"}]
        report = analyze_harmony_data(score, start_measure=20, end_measure=20, keys=keys_map)
        self.assertNotIn("Doubled leading tone", report)
        self.assertEqual(parse_key_spec("Sol mineur"), (7, True))

    def test_choral_licences_admises(self) -> None:
        # 1. Doubled third on degree VI in C major (Am triad: A-C-E with C doubled)
        # 2. Empty chord on off-beat eighth (beat 2.5)
        # 3. Direct 8ve with stepwise soprano (beat 3.0 -> beat 4.0)
        score = _make_satb_score(
            [
                {
                    "measure": 1,
                    "startTick": 0,
                    "staff0": [
                        _note(72, 14, 0, 480, 0),    # S: C5 (beat 1.0)
                        _note(71, 19, 480, 240, 0),  # S: B4 (beat 2.0)
                        _note(72, 14, 720, 240, 0),  # S: C5 (beat 2.5 - empty chord C-G)
                        _note(71, 19, 960, 480, 0),  # S: B4 (beat 3.0)
                        _note(72, 14, 1440, 480, 0), # S: C5 (beat 4.0 - stepwise up to 8ve with Bass)
                        _note(64, 18, 0, 480, 1),    # A: E4
                        _note(62, 16, 480, 240, 1),  # A: D4
                        _note(67, 15, 720, 240, 1),  # A: G4 (beat 2.5 - 5th, no 3rd)
                        _note(62, 16, 960, 480, 1),  # A: D4
                        _note(64, 18, 1440, 480, 1), # A: E4
                    ],
                    "staff1": [
                        _note(60, 14, 0, 480, 0),    # T: C4 (doubled third on VI!)
                        _note(55, 15, 480, 240, 0),  # T: G3
                        _note(60, 14, 720, 240, 0),  # T: C4
                        _note(55, 15, 960, 480, 0),  # T: G3
                        _note(55, 15, 1440, 480, 0), # T: G3
                        _note(45, 17, 0, 480, 1),    # B: A2 (VI root)
                        _note(43, 15, 480, 240, 1),  # B: G2
                        _note(48, 14, 720, 240, 1),  # B: C3 (beat 2.5 - empty chord)
                        _note(43, 15, 960, 480, 1),  # B: G2 (beat 3.0)
                        _note(48, 14, 1440, 480, 1), # B: C3 (beat 4.0 - leap up to 8ve with S C5)
                    ],
                }
            ],
            key_sig=0,
        )
        report = analyze_harmony_data(score, start_measure=1, end_measure=1, key="C")
        self.assertIn("[🟢 LICENCE ADMISE]", report)
        self.assertIn("Doubled third on tonal degree VI", report)
        self.assertIn("Empty chord on weak/passing subdivision", report)
        self.assertIn("Direct 8ve between extreme voices with stepwise soprano", report)

    def test_vocal_ergonomics_checks(self) -> None:
        # Bass plays angular repeated contour Ré2 -> Fa2 -> Fa2 -> Sol2 on eighths, plus fast wide leap >= 6th
        score = _make_satb_score(
            [
                {
                    "measure": 1,
                    "startTick": 0,
                    "staff0": [_note(67, 15, 0, 1920, 0), _note(62, 16, 0, 1920, 1)],
                    "staff1": [
                        _note(55, 15, 0, 1920, 0),
                        _note(38, 16, 0, 240, 1),    # Ré2
                        _note(41, 13, 240, 240, 1),  # Fa2
                        _note(41, 13, 480, 240, 1),  # Fa2
                        _note(43, 15, 720, 240, 1),  # Sol2
                        _note(52, 18, 960, 240, 1),  # Mi3 (major 6th leap on eighth!)
                    ],
                }
            ],
            key_sig=0,
        )
        report = analyze_harmony_data(score, start_measure=1, end_measure=1, key="C")
        self.assertIn("[🟡 ERGONOMIE]", report)
        self.assertIn("Angular melodic contour with repeated note", report)
        self.assertIn("Wide leap (>= 6th) on fast note", report)


if __name__ == "__main__":
    unittest.main()
