"""Structured measure-by-measure formatting and pitch conversion utilities."""

import re
from typing import Dict, Any, List, Optional, Tuple
from .lilypond_converter import ticks_to_lilypond_duration
from .lilypond_writer import parse_lilypond_pitch, PITCH_CLASS_MAP, TPC_MAP
from .response_formatter import build_score_metadata

# MuseScore TPC -> French solfège pitch name (exact spelling with accidentals)
TPC_TO_FRENCH: Dict[int, str] = {
    -1: "Fa♭♭",
    0: "Do♭♭", 1: "Sol♭♭", 2: "Ré♭♭", 3: "La♭♭", 4: "Mi♭♭", 5: "Si♭♭", 6: "Fa♭",
    7: "Do♭", 8: "Sol♭", 9: "Ré♭", 10: "La♭", 11: "Mi♭", 12: "Si♭", 13: "Fa",
    14: "Do", 15: "Sol", 16: "Ré", 17: "La", 18: "Mi", 19: "Si", 20: "Fa#",
    21: "Do#", 22: "Sol#", 23: "Ré#", 24: "La#", 25: "Mi#", 26: "Si#",
    27: "Fa##", 28: "Do##", 29: "Sol##", 30: "Ré##", 31: "La##", 32: "Mi##", 33: "Si##",
}

# Fallback pitch class -> French name when TPC is missing
PC_TO_FRENCH: List[str] = ["Do", "Do#", "Ré", "Mi♭", "Mi", "Fa", "Fa#", "Sol", "La♭", "La", "Si♭", "Si"]

KEY_SIG_TO_LABEL: Dict[int, str] = {
    -7: "Do♭ maj / La♭ min (7♭)",
    -6: "Sol♭ maj / Mi♭ min (6♭)",
    -5: "Ré♭ maj / Si♭ min (5♭)",
    -4: "La♭ maj / Fa min (4♭)",
    -3: "Mi♭ maj / Do min (3♭)",
    -2: "Si♭ maj / Sol min (2♭)",
    -1: "Fa maj / Ré min (1♭)",
    0: "Do maj / La min (0)",
    1: "Sol maj / Mi min (1#)",
    2: "Ré maj / Si min (2#)",
    3: "La maj / Fa# min (3#)",
    4: "Mi maj / Do# min (4#)",
    5: "Si maj / Sol# min (5#)",
    6: "Fa# maj / Ré# min (6#)",
    7: "Do# maj / La# min (7#)",
}

FRENCH_TO_ENGLISH_BASE: Dict[str, str] = {
    "do": "c",
    "re": "d",
    "ré": "d",
    "mi": "e",
    "fa": "f",
    "sol": "g",
    "la": "a",
    "si": "b",
}


def format_pitch_french(midi_pitch: int, tpc: Optional[int] = None) -> str:
    """Format a MIDI pitch + optional TPC into a readable French note with scientific octave (C4 = 60)."""
    octave = (midi_pitch // 12) - 1
    if tpc is not None and tpc in TPC_TO_FRENCH:
        base = TPC_TO_FRENCH[tpc]
        # Adjust octave for enharmonic boundary notes (Cb -> octave+1, B# -> octave-1)
        if tpc in (7, 0):  # Cb / Cbb
            octave += 1
        elif tpc in (26, 33):  # B# / B##
            octave -= 1
    else:
        base = PC_TO_FRENCH[midi_pitch % 12]
    return f"{base}{octave}"


def parse_pitch_flexible(pitch_str: str) -> Tuple[int, int, str]:
    """Parse a pitch in French ('Fa2', 'Si♭1', 'Ré#4'), English ('F2', 'Bb1', 'D#4'),
    or LilyPond ('f,', 'bes,,', "d'") into (midi_pitch, tpc, display_french).
    """
    raw = pitch_str.strip()
    if not raw:
        raise ValueError("Empty pitch string")

    # 1. Try French solfège + scientific octave: e.g. Fa2, Si♭1, Sib1, Ré#4, Do##3
    fr_match = re.match(
        r"^(do|ré|re|mi|fa|sol|la|si)(##|#|♯♯|♯|bb|b|♭♭|♭)?(-?\d)$",
        raw,
        flags=re.IGNORECASE,
    )
    if fr_match:
        letter = FRENCH_TO_ENGLISH_BASE[fr_match.group(1).lower()]
        acc = (fr_match.group(2) or "").lower().replace("♯", "#").replace("♭", "b")
        octave = int(fr_match.group(3))
        acc_map = {"": "", "#": "is", "##": "isis", "b": "es", "bb": "eses"}
        lily_base = f"{letter}{acc_map[acc]}"
        pc = PITCH_CLASS_MAP[lily_base]
        tpc = TPC_MAP[lily_base]
        midi_pitch = max(0, min(127, (octave + 1) * 12 + pc))
        return midi_pitch, tpc, format_pitch_french(midi_pitch, tpc)

    # 2. Try English scientific pitch: e.g. F2, Bb1, Eb4, C#4
    en_match = re.match(
        r"^([A-Ga-g])(##|#|♯♯|♯|bb|b|♭♭|♭)?(-?\d)$",
        raw,
    )
    if en_match:
        letter = en_match.group(1).lower()
        acc = (en_match.group(2) or "").lower().replace("♯", "#").replace("♭", "b")
        octave = int(en_match.group(3))
        acc_map = {"": "", "#": "is", "##": "isis", "b": "es", "bb": "eses"}
        lily_base = f"{letter}{acc_map[acc]}"
        pc = PITCH_CLASS_MAP[lily_base]
        tpc = TPC_MAP[lily_base]
        midi_pitch = max(0, min(127, (octave + 1) * 12 + pc))
        return midi_pitch, tpc, format_pitch_french(midi_pitch, tpc)

    # 3. Fallback to LilyPond pitch syntax: e.g. c', bes,, fis''
    midi_pitch, tpc = parse_lilypond_pitch(raw)
    return midi_pitch, tpc, format_pitch_french(midi_pitch, tpc)


def parse_timesig_beat_ticks(timesig: str) -> int:
    """Return ticks per beat for a time signature string (e.g. '4/4' -> 480, '6/8' -> 240)."""
    try:
        parts = timesig.split("/")
        if len(parts) == 2:
            den = int(parts[1])
            if den > 0:
                return 1920 // den
    except Exception:
        pass
    return 480


def get_active_track_labels(score_data: Dict[str, Any]) -> Tuple[List[int], Dict[int, str]]:
    """Detect active tracks (containing Chord or Rest) and assign readable voice labels (S, A, T, B)."""
    staves = score_data.get("staves", [])
    num_staves = len(staves)
    active_set = set()

    for m_data in score_data.get("measures", []):
        m_elems = m_data.get("elements", {})
        for staff_idx in range(num_staves):
            for el in m_elems.get(f"staff{staff_idx}", []):
                if el.get("name") == "Chord" and el.get("notes"):
                    track = staff_idx * 4 + el.get("voice", 0)
                    active_set.add(track)

    active_tracks = sorted(active_set)
    labels: Dict[int, str] = {}
    if len(active_tracks) == 4:
        for t, name in zip(active_tracks, ["S", "A", "T", "B"]):
            labels[t] = name
    else:
        for idx, t in enumerate(active_tracks):
            s_idx = t // 4
            v_idx = t % 4
            short = staves[s_idx].get("shortName") if s_idx < len(staves) else ""
            prefix = short if short else f"St{s_idx}"
            labels[t] = f"{prefix}.v{v_idx + 1}"
    return active_tracks, labels


def format_beat(tick_offset: int, beat_ticks: int) -> str:
    """Format a tick offset from measure start into a 1-based beat string (e.g. 1.0, 2.5, 3.25)."""
    beat_val = 1.0 + (tick_offset / float(beat_ticks if beat_ticks > 0 else 480))
    rounded = round(beat_val, 2)
    if abs(rounded - round(rounded, 1)) < 1e-6:
        return f"{rounded:.1f}"
    return f"{rounded:.2f}"


def format_measures_table(
    score_data: Dict[str, Any],
    start_measure: int = 1,
    end_measure: Optional[int] = None,
) -> str:
    """Format a range of measures as a structured Markdown table by measure, beat, and voice."""
    measures = score_data.get("measures", [])
    if not measures:
        return "Error: No measures found in score."

    total_measures = len(measures)
    start_m = max(1, start_measure)
    end_m = total_measures if end_measure is None else min(total_measures, end_measure)
    if start_m > end_m:
        return f"Error: Invalid measure range ({start_m}..{end_m}) for score with {total_measures} measures."

    staves = score_data.get("staves", [])
    num_staves = len(staves)
    active_tracks, track_labels = get_active_track_labels(score_data)
    if not active_tracks:
        return "No pitched notes found in score."

    # Build per-track timeline across the whole score so sustained notes across barlines are visible
    track_events: Dict[int, List[Dict[str, Any]]] = {t: [] for t in active_tracks}
    measure_meta: Dict[int, Dict[str, Any]] = {}
    current_timesig = "4/4"
    current_keysig: Optional[int] = None

    for idx, m_data in enumerate(measures):
        m_num = m_data.get("measure", idx + 1)
        m_start = m_data.get("startTick", 0)
        if idx + 1 < total_measures:
            m_end = measures[idx + 1].get("startTick", m_start + 1920)
        else:
            dur = m_data.get("durationTicks", 0)
            m_end = m_start + (dur if dur > 0 else 1920)

        m_elems = m_data.get("elements", {})
        for s_idx in range(num_staves):
            for el in m_elems.get(f"staff{s_idx}", []):
                el_name = el.get("name", "")
                if el_name == "TimeSig" and el.get("timesig"):
                    current_timesig = el["timesig"]
                elif el_name == "KeySig" and "key" in el:
                    current_keysig = el["key"]
                elif el_name in ("Chord", "Rest"):
                    track = s_idx * 4 + el.get("voice", 0)
                    if track in track_events:
                        el_start = el.get("startTick", m_start)
                        el_dur = el.get("durationTicks", 480)
                        track_events[track].append({
                            "name": el_name,
                            "startTick": el_start,
                            "endTick": el_start + el_dur,
                            "durationTicks": el_dur,
                            "isTie": el.get("isTie", False),
                            "notes": el.get("notes", []),
                            "measure": m_num,
                        })

        measure_meta[m_num] = {
            "startTick": m_start,
            "endTick": m_end,
            "timesig": current_timesig,
            "keysig": current_keysig,
            "beatTicks": parse_timesig_beat_ticks(current_timesig),
        }

    for t in active_tracks:
        track_events[t].sort(key=lambda e: e["startTick"])

    lines: List[str] = []
    lines.append(f"[Métadonnées] {build_score_metadata(score_data)}")
    lines.append(f"[Plage affichée] Mesures {start_m} à {end_m}")
    lines.append("")

    header_cols = ["Temps"] + [f"{track_labels[t]} (T{t})" for t in active_tracks]
    header_line = "| " + " | ".join(header_cols) + " |"
    sep_line = "| " + " | ".join(["---"] * len(header_cols)) + " |"

    for m_num in range(start_m, end_m + 1):
        meta = measure_meta.get(m_num)
        if not meta:
            continue
        m_start = meta["startTick"]
        m_end = meta["endTick"]
        beat_ticks = meta["beatTicks"]
        ks = meta["keysig"]
        ks_label = KEY_SIG_TO_LABEL.get(ks, "Inconnue") if ks is not None else "Non détectée"

        lines.append(f"### Mesure {m_num} ({meta['timesig']} | Armure: {ks_label})")

        # Collect all onset ticks inside this measure
        slice_ticks = set()
        for t in active_tracks:
            for ev in track_events[t]:
                if m_start <= ev["startTick"] < m_end:
                    slice_ticks.add(ev["startTick"])

        if not slice_ticks:
            lines.append("*(Mesure vide)*")
            lines.append("")
            continue

        lines.append(header_line)
        lines.append(sep_line)

        for tick in sorted(slice_ticks):
            beat_str = format_beat(tick - m_start, beat_ticks)
            row = [beat_str]
            for t in active_tracks:
                cell = "—"
                # Find event starting at this tick, or sustaining across this tick
                starting_ev = None
                sustaining_ev = None
                for ev in track_events[t]:
                    if ev["startTick"] == tick:
                        starting_ev = ev
                        break
                    if ev["startTick"] < tick < ev["endTick"]:
                        sustaining_ev = ev
                if starting_ev:
                    dur_str = ticks_to_lilypond_duration(starting_ev["durationTicks"])
                    if starting_ev["name"] == "Rest" or not starting_ev["notes"]:
                        cell = f"r [{dur_str}]"
                    else:
                        pitches = [
                            format_pitch_french(n["pitchMidi"], n.get("tpc"))
                            for n in starting_ev["notes"]
                            if "pitchMidi" in n
                        ]
                        pitch_txt = "/".join(pitches) if pitches else "?"
                        tie = "~" if starting_ev["isTie"] else ""
                        cell = f"**{pitch_txt}** [{dur_str}]{tie}"
                elif sustaining_ev:
                    if sustaining_ev["name"] == "Chord" and sustaining_ev["notes"]:
                        pitches = [
                            format_pitch_french(n["pitchMidi"], n.get("tpc"))
                            for n in sustaining_ev["notes"]
                            if "pitchMidi" in n
                        ]
                        cell = f"*(tenue: {'/'.join(pitches)})*"
                    else:
                        cell = "*(silence)*"
                row.append(cell)
            lines.append("| " + " | ".join(row) + " |")
        lines.append("")

    return "\n".join(lines).strip()
