"""Offline unit tests for per-score Markdown memory (<score>.memory.md) and MCP memory tools."""

import asyncio
import os
import tempfile
import unittest
from typing import Any, Callable, Dict, List

from src.tools.analysis import analyze_harmony_data
from src.tools.memory import setup_memory_tools
from src.utils.score_memory import (
    AcceptedLicence,
    PassLogEntry,
    ScoreMemory,
    TonalityEntry,
    filter_errors_with_memory,
    get_memory_file_path,
    load_score_memory,
    match_accepted_licence,
    parse_memory_markdown,
    render_memory_markdown,
    resolve_score_file_path,
    save_score_memory,
)


def _make_parallel_5th_score(file_path: str = "") -> Dict[str, Any]:
    """Minimal 2-voice score with a parallel 5th in measure 1, beat 2 (C4-G4 -> D4-A4)."""
    return {
        "title": "Test Choral",
        "scoreName": "test_choral.mscz",
        "filePath": file_path,
        "numMeasures": 1,
        "staves": [
            {"name": "staff0", "shortName": "S", "visible": True},
            {"name": "staff1", "shortName": "B", "visible": True},
        ],
        "measures": [
            {
                "measure": 1,
                "startTick": 0,
                "durationTicks": 1920,
                "elements": {
                    "staff0": [
                        {"name": "TimeSig", "timesig": "4/4", "startTick": 0, "durationTicks": 0, "voice": 0},
                        {"name": "KeySig", "key": 0, "startTick": 0, "durationTicks": 0, "voice": 0},
                        {"name": "Chord", "startTick": 0, "durationTicks": 480, "voice": 0, "isTie": False, "isTuplet": False, "notes": [{"pitchMidi": 67, "tpc": 15, "pitchName": "G4"}]},
                        {"name": "Chord", "startTick": 480, "durationTicks": 480, "voice": 0, "isTie": False, "isTuplet": False, "notes": [{"pitchMidi": 69, "tpc": 17, "pitchName": "A4"}]},
                    ],
                    "staff1": [
                        {"name": "Chord", "startTick": 0, "durationTicks": 480, "voice": 0, "isTie": False, "isTuplet": False, "notes": [{"pitchMidi": 60, "tpc": 14, "pitchName": "C4"}]},
                        {"name": "Chord", "startTick": 480, "durationTicks": 480, "voice": 0, "isTie": False, "isTuplet": False, "notes": [{"pitchMidi": 62, "tpc": 16, "pitchName": "D4"}]},
                    ],
                },
            }
        ],
    }


class _FakeMCP:
    def __init__(self) -> None:
        self.tools: Dict[str, Callable[..., Any]] = {}

    def tool(self) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
            self.tools[fn.__name__] = fn
            return fn
        return decorator


class _FakeClient:
    def __init__(self, score_data: Dict[str, Any]) -> None:
        self.score_data = score_data

    async def send_command(self, action: str, params: Any = None) -> Dict[str, Any]:
        if action == "getScore":
            return {"status": "success", "result": {"analysis": self.score_data}}
        return {"status": "error", "message": f"Unsupported action: {action}"}


class TestScoreMemory(unittest.TestCase):
    def test_get_memory_file_path(self) -> None:
        self.assertEqual(get_memory_file_path("/tmp/Fugue en Do.mscz"), "/tmp/Fugue en Do.memory.md")
        self.assertIsNone(get_memory_file_path(""))
        self.assertIsNone(get_memory_file_path("   "))

    def test_resolve_score_file_path_fallback_and_unicode(self) -> None:
        import unicodedata

        with tempfile.TemporaryDirectory() as tmpdir:
            sub = os.path.join(tmpdir, "Mon Chant")
            os.makedirs(sub)
            nfd_name = unicodedata.normalize("NFD", "Consécration rapproché.mscz")
            target_file = os.path.join(sub, nfd_name)
            with open(target_file, "wb") as f:
                f.write(b"fake")

            nfc_score_name = unicodedata.normalize("NFC", "Consécration rapproché")
            resolved = resolve_score_file_path(
                {"filePath": "", "scoreName": nfc_score_name, "title": "Partition sans titre"},
                search_roots=[tmpdir],
            )
            self.assertIsNotNone(resolved)
            assert resolved is not None
            self.assertEqual(os.path.realpath(resolved), os.path.realpath(target_file))

    def test_markdown_roundtrip(self) -> None:
        mem = ScoreMemory(
            title="Choral en Mi bémol",
            score_file="choral.mscz",
            last_updated="2026-12-08T10:00:00+00:00",
            last_hash="abcdef123456",
            tonalities=[
                TonalityEntry(measure=1, key="Eb", note="Exposition"),
                TonalityEntry(measure=12, key="Gm", note="Modulation | Pont"),
            ],
            accepted_licences=[
                AcceptedLicence(
                    measure=4,
                    beat="2",
                    voices="Soprano, Basse",
                    rule="Direct 5th",
                    justification="Intention mélodique assumée",
                    date="2026-12-08",
                )
            ],
            notes=["Garder un caractère modal dans le pont."],
            passes=[
                PassLogEntry(
                    date="2026-12-08",
                    measures="1-16",
                    score_hash="abcdef123456",
                    summary="Première relecture complète.",
                )
            ],
        )

        md = render_memory_markdown(mem)
        parsed = parse_memory_markdown(md)

        self.assertEqual(parsed.title, "Choral en Mi bémol")
        self.assertEqual(parsed.score_file, "choral.mscz")
        self.assertEqual(parsed.last_hash, "abcdef123456")
        self.assertEqual(len(parsed.tonalities), 2)
        self.assertEqual(parsed.tonalities[1].measure, 12)
        self.assertEqual(parsed.tonalities[1].note, "Modulation / Pont")
        self.assertEqual(len(parsed.accepted_licences), 1)
        self.assertEqual(parsed.accepted_licences[0].rule, "Direct 5th")
        self.assertEqual(parsed.notes, ["Garder un caractère modal dans le pont."])
        self.assertEqual(len(parsed.passes), 1)
        self.assertEqual(parsed.passes[0].score_hash, "abcdef123456")

    def test_licence_matching_french_and_english(self) -> None:
        err = "[🔴 CRITIQUE] - **Measure 7** (temps 2, Soprano, Basse): Parallel 5th"

        # French synonym + abbreviated voices + float beat
        lic_fr = AcceptedLicence(measure=7, beat="2.0", voices="S, B", rule="quinte parallèle", justification="Effet voulu")
        self.assertIsNotNone(match_accepted_licence(err, 7, [lic_fr]))

        # Wrong measure
        lic_wrong_m = AcceptedLicence(measure=8, rule="Parallel 5th", justification="x")
        self.assertIsNone(match_accepted_licence(err, 7, [lic_wrong_m]))

        # Wrong voice
        lic_wrong_v = AcceptedLicence(measure=7, voices="Alto", rule="Parallel 5th", justification="x")
        self.assertIsNone(match_accepted_licence(err, 7, [lic_wrong_v]))

        # Filter helper splits active vs assumed
        active, assumed = filter_errors_with_memory([(err, 7)], [lic_fr])
        self.assertEqual(active, [])
        self.assertEqual(len(assumed), 1)

    def test_analyze_harmony_data_filters_memory_licences_and_loads_tonalities(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            score_path = os.path.join(tmpdir, "piece.mscz")
            score_data = _make_parallel_5th_score(file_path=score_path)

            # Before memory: Parallel 5th is reported as active violation
            report_before = analyze_harmony_data(score_data)
            self.assertIn("Parallel 5th", report_before)
            self.assertNotIn("Licences assumées", report_before)

            # Save memory with tonality + accepted licence for Parallel 5th at measure 1
            mem = ScoreMemory(
                title="Test Choral",
                score_file="piece.mscz",
                tonalities=[TonalityEntry(measure=1, key="C", note="Principal")],
                accepted_licences=[
                    AcceptedLicence(
                        measure=1,
                        beat="2",
                        rule="quinte parallèle",
                        justification="Effet organum assumé",
                        date="2026-12-08",
                    )
                ],
            )
            save_score_memory(score_path, mem)

            report_after = analyze_harmony_data(score_data)
            self.assertIn("Tonalités chargées depuis la mémoire : M1=C", report_after)
            self.assertIn("Licences assumées", report_after)
            self.assertIn("Effet organum assumé", report_after)
            # Parallel 5th must not be in the active Harmony Rule Violations block
            if "### Harmony Rule Violations" in report_after:
                active_block = report_after.split("### ✅ Licences assumées")[0]
                self.assertNotIn("Parallel 5th", active_block)

    def test_mcp_memory_tools_lifecycle(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            score_path = os.path.join(tmpdir, "fugue.mscz")
            score_data = _make_parallel_5th_score(file_path=score_path)
            mcp = _FakeMCP()
            client = _FakeClient(score_data)
            setup_memory_tools(mcp, client)  # type: ignore[arg-type]

            async def run_flow() -> None:
                # 1. Read before creation
                r0 = await mcp.tools["read_score_memory"]()
                self.assertIn("Aucun fichier mémoire trouvé", r0)

                # 2. Save tonalities
                r1 = await mcp.tools["save_score_tonalities"]([{"measure": 1, "key": "Cm", "note": "Thème"}])
                self.assertIn("Tonalités enregistrées", r1)

                # 3. Accept licence
                r2 = await mcp.tools["accept_harmony_licence"](
                    measure=1, rule="Parallel 5th", justification="Organum", beat="2", voices="S, B"
                )
                self.assertIn("Licence enregistrée", r2)

                # 4. Log pass with note
                r3 = await mcp.tools["log_review_pass"](
                    measures="1-4", summary="Exposition validée", notes="Couleur archaïque recherchée."
                )
                self.assertIn("Passe enregistrée", r3)

                # 5. Read back
                r4 = await mcp.tools["read_score_memory"]()
                self.assertIn("Identique à la dernière passe", r4)
                self.assertIn("Organum", r4)
                self.assertIn("Couleur archaïque recherchée.", r4)

                # 6. Remove licence
                r5 = await mcp.tools["remove_harmony_licence"](measure=1, rule="Parallel 5th")
                self.assertIn("1 licence(s) supprimée(s)", r5)

                _, loaded = load_score_memory(score_path)
                self.assertIsNotNone(loaded)
                assert loaded is not None
                self.assertEqual(len(loaded.accepted_licences), 0)
                self.assertEqual(len(loaded.passes), 1)

            asyncio.run(run_flow())


if __name__ == "__main__":
    unittest.main()
