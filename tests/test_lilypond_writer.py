import unittest
import asyncio
from src.utils.lilypond_writer import (
    parse_lilypond_pitch,
    parse_lilypond_duration,
    split_lilypond_voices,
    lilypond_to_actions
)

class TestLilyPondWriter(unittest.TestCase):

    def test_pitch_parsing(self):
        # c' is Middle C = 60
        midi, tpc = parse_lilypond_pitch("c'")
        self.assertEqual(midi, 60)
        self.assertEqual(tpc, 14)

        # c is C3 = 48
        midi, tpc = parse_lilypond_pitch("c")
        self.assertEqual(midi, 48)

        # c'' is C5 = 72
        midi, tpc = parse_lilypond_pitch("c''")
        self.assertEqual(midi, 72)

        # c, is C2 = 36
        midi, tpc = parse_lilypond_pitch("c,")
        self.assertEqual(midi, 36)

        # fis' is F#4 = 66
        midi, tpc = parse_lilypond_pitch("fis'")
        self.assertEqual(midi, 66)
        self.assertEqual(tpc, 20)

        # bes' is Bb4 = 70
        midi, tpc = parse_lilypond_pitch("bes'")
        self.assertEqual(midi, 70)
        self.assertEqual(tpc, 12)

    def test_duration_parsing(self):
        dur, ticks = parse_lilypond_duration("4")
        self.assertEqual(dur, {"numerator": 1, "denominator": 4})
        self.assertEqual(ticks, 480)

        dur, ticks = parse_lilypond_duration("2.")
        self.assertEqual(dur, {"numerator": 3, "denominator": 4})
        self.assertEqual(ticks, 1440)

        dur, ticks = parse_lilypond_duration("8")
        self.assertEqual(dur, {"numerator": 1, "denominator": 8})
        self.assertEqual(ticks, 240)

        dur, ticks = parse_lilypond_duration("1")
        self.assertEqual(dur, {"numerator": 1, "denominator": 1})
        self.assertEqual(ticks, 1920)

    def test_split_voices(self):
        code_double_slash = "<< { c''4 d'' e'' f'' } \\\\ { e'4 f' g' a' } >>"
        voices = split_lilypond_voices(code_double_slash)
        self.assertEqual(len(voices), 2)
        self.assertEqual(voices[0], "c''4 d'' e'' f''")
        self.assertEqual(voices[1], "e'4 f' g' a'")

        code_new_voice = '<< \\new Voice = "1" { c\'\'2 d\'\' } \\new Voice = "2" { e\'1 } >>'
        voices = split_lilypond_voices(code_new_voice)
        self.assertEqual(len(voices), 2)
        self.assertEqual(voices[0], "c''2 d''")
        self.assertEqual(voices[1], "e'1")

    def test_lilypond_to_actions_monophonic(self):
        code = "c'4 d' e' f' | g'2 c''"
        actions, max_measure = lilypond_to_actions(code, start_measure=1, staff_idx=0)
        self.assertEqual(max_measure, 2)
        self.assertEqual(len(actions), 6)

        # First note in measure 1 has explicit coordinates
        self.assertEqual(actions[0]["action"], "addNote")
        self.assertEqual(actions[0]["params"]["pitch"], 60)
        self.assertEqual(actions[0]["params"]["measure"], 1)
        self.assertEqual(actions[0]["params"]["voice"], 0)

        # First note in measure 2 has explicit coordinates for measure 2
        self.assertEqual(actions[4]["action"], "addNote")
        self.assertEqual(actions[4]["params"]["pitch"], 67)
        self.assertEqual(actions[4]["params"]["measure"], 2)
        self.assertEqual(actions[4]["params"]["voice"], 0)

    def test_lilypond_to_actions_polyphonic_ordering(self):
        code = "<< { c''4 d'' e'' f'' | g''1 } \\\\ { e'4 f' g' a' | c'1 } >>"
        actions, max_measure = lilypond_to_actions(code, start_measure=3, staff_idx=0)
        self.assertEqual(max_measure, 4)

        # Measure 3 Voice 0: 4 notes
        # Measure 3 Voice 1: 4 notes
        # Measure 4 Voice 0: 1 note
        # Measure 4 Voice 1: 1 note
        self.assertEqual(len(actions), 10)

        # Check that Measure 3 Voice 0 comes before Measure 3 Voice 1
        m3_v0_first = actions[0]["params"]
        self.assertEqual(m3_v0_first["measure"], 3)
        self.assertEqual(m3_v0_first["voice"], 0)

        m3_v1_first = actions[4]["params"]
        self.assertEqual(m3_v1_first["measure"], 3)
        self.assertEqual(m3_v1_first["voice"], 1)

        # Check Measure 4 Voice 0 then Voice 1
        m4_v0_first = actions[8]["params"]
        self.assertEqual(m4_v0_first["measure"], 4)
        self.assertEqual(m4_v0_first["voice"], 0)

        m4_v1_first = actions[9]["params"]
        self.assertEqual(m4_v1_first["measure"], 4)
        self.assertEqual(m4_v1_first["voice"], 1)

    def test_rests_and_chords(self):
        code = "r4 <c' e' g'>4 r2"
        actions, max_measure = lilypond_to_actions(code, start_measure=1, staff_idx=0)
        self.assertEqual(max_measure, 1)
        # 1 rest + 3 chord notes + 1 rest = 5 actions
        self.assertEqual(len(actions), 5)
        self.assertEqual(actions[0]["action"], "addRest")
        self.assertEqual(actions[1]["action"], "addNote")
        self.assertEqual(actions[2]["action"], "addNote")
        self.assertTrue(actions[2]["params"].get("addToChord", False))
        self.assertEqual(actions[3]["action"], "addNote")
        self.assertTrue(actions[3]["params"].get("addToChord", False))
        self.assertEqual(actions[4]["action"], "addRest")

    def test_irregular_measure_offset_before_start_measure(self):
        """Measure 11 has 10 beats (4800 ticks); writing at measure 14 must start at real tick 27840."""
        # Build realistic score map: m1..m10 = 1920, m11 = 4800 (10 beats), m12..m15 = 1920
        measure_start_ticks = {}
        measure_durations = {}
        tick = 0
        for m in range(1, 16):
            dur = 4800 if m == 11 else 1920
            measure_start_ticks[m] = tick
            measure_durations[m] = dur
            tick += dur

        self.assertEqual(measure_start_ticks[12], 24000)
        self.assertEqual(measure_start_ticks[14], 27840)

        code = "c'4 d' e' f' | g'2 c''"
        actions, max_measure = lilypond_to_actions(
            code,
            start_measure=14,
            staff_idx=0,
            measure_start_ticks=measure_start_ticks,
            measure_durations=measure_durations,
        )

        self.assertEqual(max_measure, 15)
        self.assertEqual(len(actions), 6)
        # Measure 14 beats 1..4
        self.assertEqual(actions[0]["params"]["measure"], 14)
        self.assertEqual(actions[0]["params"]["startTick"], 27840)
        self.assertEqual(actions[1]["params"]["startTick"], 27840 + 480)
        self.assertEqual(actions[2]["params"]["startTick"], 27840 + 960)
        self.assertEqual(actions[3]["params"]["startTick"], 27840 + 1440)
        # Measure 15 beats 1 and 3
        self.assertEqual(actions[4]["params"]["measure"], 15)
        self.assertEqual(actions[4]["params"]["startTick"], 29760)
        self.assertEqual(actions[5]["params"]["startTick"], 29760 + 960)

    def test_writing_across_irregular_long_and_short_measures(self):
        """Writing directly into a 10-beat measure (m11) then a 3/4 measure (m12) then m13."""
        measure_start_ticks = {11: 19200, 12: 24000, 13: 25440}
        measure_durations = {11: 4800, 12: 1440, 13: 1920}

        # 5 half notes = 10 beats (4800 ticks) in m11 | 3 quarters (1440 ticks) in m12 | 1 whole in m13
        code = "c'2 d' e' f' g' | a'4 b' c'' | d''1"
        actions, max_measure = lilypond_to_actions(
            code,
            start_measure=11,
            staff_idx=0,
            measure_start_ticks=measure_start_ticks,
            measure_durations=measure_durations,
        )

        self.assertEqual(max_measure, 13)
        # All 5 half notes stay in measure 11
        for i in range(5):
            self.assertEqual(actions[i]["params"]["measure"], 11)
            self.assertEqual(actions[i]["params"]["startTick"], 19200 + i * 960)
        # Next 3 quarters are in measure 12
        for i in range(3):
            self.assertEqual(actions[5 + i]["params"]["measure"], 12)
            self.assertEqual(actions[5 + i]["params"]["startTick"], 24000 + i * 480)
        # Final whole note is in measure 13
        self.assertEqual(actions[8]["params"]["measure"], 13)
        self.assertEqual(actions[8]["params"]["startTick"], 25440)

    def test_bar_check_resyncs_partial_irregular_measure(self):
        """A bar check '|' forces jump to next real measure even when ticks < measure duration."""
        measure_start_ticks = {11: 19200, 12: 24000}
        measure_durations = {11: 4800, 12: 1920}

        code = "c'2 | d'4 e'"
        actions, max_measure = lilypond_to_actions(
            code,
            start_measure=11,
            staff_idx=0,
            measure_start_ticks=measure_start_ticks,
            measure_durations=measure_durations,
        )

        self.assertEqual(max_measure, 12)
        self.assertEqual(actions[0]["params"]["measure"], 11)
        self.assertEqual(actions[0]["params"]["startTick"], 19200)
        self.assertEqual(actions[1]["params"]["measure"], 12)
        self.assertEqual(actions[1]["params"]["startTick"], 24000)
        self.assertEqual(actions[2]["params"]["startTick"], 24480)

    def test_write_lilypond_tool_uses_real_measure_ticks_from_get_score(self):
        """MCP tool write_lilypond must use analysis.measures from getScore and report real startTick/duration."""
        from src.tools.notes_measures import setup_notes_measures_tools

        measures = []
        tick = 0
        for m in range(1, 16):
            dur = 4800 if m == 11 else 1920
            measures.append({"measure": m, "startTick": tick, "durationTicks": dur})
            tick += dur

        class MockClient:
            def __init__(self):
                self.commands = []

            async def send_command(self, action, params=None):
                self.commands.append((action, params))
                if action == "getScore":
                    return {
                        "status": "success",
                        "result": {
                            "analysis": {
                                "numMeasures": len(measures),
                                "measures": measures,
                            }
                        },
                    }
                if action == "processSequence":
                    return {"status": "success", "result": {"success": True}}
                return {"status": "success"}

        class MockMCP:
            def __init__(self):
                self.tools = {}

            def tool(self):
                def decorator(func):
                    self.tools[func.__name__] = func
                    return func
                return decorator

        client = MockClient()
        mcp = MockMCP()
        setup_notes_measures_tools(mcp, client)

        result = asyncio.run(
            mcp.tools["write_lilypond"]("c'4 d' e' f' | g'1", start_measure=14, staff_idx=0)
        )

        # Verify processSequence received exact startTick 27840 (m14) and 29760 (m15)
        seq_calls = [p for a, p in client.commands if a == "processSequence"]
        self.assertEqual(len(seq_calls), 1)
        seq = seq_calls[0]["sequence"]
        self.assertEqual(seq[0]["params"]["startTick"], 27840)
        self.assertEqual(seq[4]["params"]["startTick"], 29760)
        # Verify diagnostic info in success message
        self.assertIn("startTick=27840", result)
        self.assertIn("durationTicks=1920", result)

    def test_write_lilypond_tool_appends_measures_and_refreshes_ticks(self):
        """When max_measure > numMeasures after an irregular measure, appendMeasure and refresh getScore."""
        from src.tools.notes_measures import setup_notes_measures_tools

        measures = [
            {"measure": 1, "startTick": 0, "durationTicks": 1920},
            {"measure": 2, "startTick": 1920, "durationTicks": 4800},
        ]

        class MockClient:
            def __init__(self):
                self.commands = []

            async def send_command(self, action, params=None):
                self.commands.append((action, params))
                if action == "appendMeasure":
                    count = params.get("count", 1)
                    next_tick = measures[-1]["startTick"] + measures[-1]["durationTicks"]
                    for _ in range(count):
                        measures.append({
                            "measure": len(measures) + 1,
                            "startTick": next_tick,
                            "durationTicks": 1920,
                        })
                        next_tick += 1920
                    return {"status": "success"}
                if action == "getScore":
                    return {
                        "status": "success",
                        "result": {
                            "analysis": {
                                "numMeasures": len(measures),
                                "measures": list(measures),
                            }
                        },
                    }
                if action == "processSequence":
                    return {"status": "success", "result": {"success": True}}
                return {"status": "success"}

        class MockMCP:
            def __init__(self):
                self.tools = {}

            def tool(self):
                def decorator(func):
                    self.tools[func.__name__] = func
                    return func
                return decorator

        client = MockClient()
        mcp = MockMCP()
        setup_notes_measures_tools(mcp, client)

        result = asyncio.run(
            mcp.tools["write_lilypond"]("c'1 | d'1", start_measure=3, staff_idx=0)
        )

        actions_called = [a for a, _ in client.commands]
        self.assertEqual(actions_called, ["getScore", "appendMeasure", "getScore", "processSequence"])
        seq = [p for a, p in client.commands if a == "processSequence"][0]["sequence"]
        self.assertEqual(seq[0]["params"]["startTick"], 6720)
        self.assertEqual(seq[1]["params"]["startTick"], 8640)
        self.assertIn("startTick=6720", result)


async def run_integration_test():
    import sys
    from src.client import MuseScoreClient
    from src.tools.notes_measures import setup_notes_measures_tools

    class MockMCP:
        def __init__(self):
            self.tools = {}
        def tool(self):
            def decorator(func):
                self.tools[func.__name__] = func
                return func
            return decorator

    print("=== Test d'intégration WebSocket avec MuseScore ===")
    client = MuseScoreClient()
    mcp = MockMCP()
    setup_notes_measures_tools(mcp, client)

    test_polyphony = "<< { c''4 d'' e'' f'' | g''2 c''' } \\\\ { e'4 f' g' a' | e'2 e' } >>"
    print(f"Code LilyPond à injecter :\n{test_polyphony}\n")
    
    print("1. Écriture polyphonique (Mesures 1 à 2) :")
    write_tool = mcp.tools["write_lilypond"]
    result1 = await write_tool(lilypond_code=test_polyphony, start_measure=1, staff_idx=0)
    print(result1)

    print("\n2. Test Auto-Append (Écriture au-delà des mesures existantes, ex: Mesure 7 à 8) :")
    append_polyphony = "<< { g''2 a'' | b''1 } \\\\ { c''2 f' | g'1 } >>"
    result2 = await write_tool(lilypond_code=append_polyphony, start_measure=7, staff_idx=0)
    print(result2)


if __name__ == "__main__":
    import sys
    if "--integration" in sys.argv:
        asyncio.run(run_integration_test())
    else:
        unittest.main()

