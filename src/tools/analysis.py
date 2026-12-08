"""Analysis tools for MuseScore MCP, including harmony rules checking and simulation."""

import copy
import json
import re
from typing import Any, Dict, List, Optional, Tuple, Union

from ..client import MuseScoreClient
from ..utils.measure_formatter import (
    format_beat,
    format_pitch_french,
    get_active_track_labels,
    parse_pitch_flexible,
    parse_timesig_beat_ticks,
)
from ..utils.score_memory import (
    AcceptedLicence,
    filter_errors_with_memory,
    load_score_memory,
    resolve_score_file_path,
)


def _sgn(x: int) -> int:
    if x > 0:
        return 1
    if x < 0:
        return -1
    return 0


def _is_between(note1: Dict[str, Any], note2: Dict[str, Any], n: Dict[str, Any]) -> bool:
    """Test if pitch of note n is strictly between note1 and note2."""
    p1, p2, pn = note1["pitchMidi"], note2["pitchMidi"], n["pitchMidi"]
    if p1 > p2:
        return p2 < pn < p1
    return p1 < pn < p2


def _is_augmented_int(note1: Dict[str, Any], note2: Dict[str, Any]) -> bool:
    dtpc = note2["tpc"] - note1["tpc"]
    dpitch = note2["pitchMidi"] - note1["pitchMidi"]
    if _sgn(dtpc) != _sgn(dpitch):
        return False
    dtpc = abs(dtpc)
    dpitch = abs(dpitch) % 12
    if dtpc < 6:
        return False
    return (dtpc, dpitch) in {
        (7, 1), (9, 3), (11, 5), (6, 6), (8, 8), (10, 10), (12, 0),
    }


def _is_octave(note1: Dict[str, Any], note2: Dict[str, Any]) -> bool:
    dtpc = abs(note2["tpc"] - note1["tpc"])
    dpitch = abs(note2["pitchMidi"] - note1["pitchMidi"])
    return dpitch == 12 and dtpc == 0


def _get_triad_info(pitches: List[int]) -> Optional[Dict[str, int]]:
    if not pitches:
        return None
    bass_pc = min(pitches) % 12
    pcs = sorted(set(p % 12 for p in pitches))
    if len(pcs) != 3:
        return None
    intervals = sorted((pc - bass_pc) % 12 for pc in pcs)
    if intervals in ([0, 3, 7], [0, 4, 7]):
        return {"inversion": 0, "root": bass_pc, "third": (bass_pc + intervals[1]) % 12, "fifth": (bass_pc + 7) % 12}
    if intervals in ([0, 3, 8], [0, 4, 9]):
        root = (bass_pc + intervals[2]) % 12
        return {"inversion": 1, "root": root, "third": bass_pc, "fifth": (bass_pc + intervals[1]) % 12}
    if intervals in ([0, 5, 8], [0, 5, 9]):
        root = (bass_pc + intervals[1]) % 12
        return {"inversion": 2, "root": root, "third": (bass_pc + intervals[2]) % 12, "fifth": bass_pc}
    return None


def parse_key_spec(key_str: str) -> Optional[Tuple[int, bool]]:
    """Parse a key string in English or French (e.g. 'Eb', 'Gm', 'Mi♭ majeur', 'Sol mineur')
    into (tonic_pc, is_minor).
    """
    if not key_str or not isinstance(key_str, str):
        return None
    cleaned = key_str.strip().lower().replace("♭", "b").replace("♯", "#")
    is_minor = False
    if re.search(r"\b(minor|mineur|min)\b", cleaned):
        is_minor = True
        cleaned = re.sub(r"\b(minor|mineur|min)\b", "", cleaned).strip()
    elif re.search(r"\b(major|majeur|maj)\b", cleaned):
        cleaned = re.sub(r"\b(major|majeur|maj)\b", "", cleaned).strip()
    elif cleaned.endswith("m") and cleaned not in ("mi",):
        is_minor = True
        cleaned = cleaned[:-1].strip()

    key_map: Dict[str, int] = {
        "c": 0, "do": 0,
        "c#": 1, "db": 1, "do#": 1, "reb": 1, "réb": 1,
        "d": 2, "re": 2, "ré": 2,
        "d#": 3, "eb": 3, "re#": 3, "ré#": 3, "mib": 3,
        "e": 4, "mi": 4,
        "f": 5, "fa": 5,
        "f#": 6, "gb": 6, "fa#": 6, "solb": 6,
        "g": 7, "sol": 7,
        "g#": 8, "ab": 8, "sol#": 8, "lab": 8,
        "a": 9, "la": 9,
        "a#": 10, "bb": 10, "la#": 10, "sib": 10,
        "b": 11, "si": 11,
    }
    if cleaned in key_map:
        return key_map[cleaned], is_minor
    return None


def _build_measure_index(score_data: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], Dict[int, Dict[str, Any]]]:
    """Compute measure boundaries, durations, and active time signatures."""
    measures = score_data.get("measures", [])
    num_staves = len(score_data.get("staves", []))
    total = len(measures)
    current_timesig = "4/4"
    measure_list: List[Dict[str, Any]] = []
    measure_by_num: Dict[int, Dict[str, Any]] = {}

    for idx, m_data in enumerate(measures):
        m_num = m_data.get("measure", idx + 1)
        m_start = m_data.get("startTick", 0)
        if idx + 1 < total:
            m_end = measures[idx + 1].get("startTick", m_start + 1920)
        else:
            dur = m_data.get("durationTicks", 0)
            m_end = m_start + (dur if dur > 0 else 1920)

        m_elems = m_data.get("elements", {})
        for s_idx in range(num_staves):
            for el in m_elems.get(f"staff{s_idx}", []):
                if el.get("name") == "TimeSig" and el.get("timesig"):
                    current_timesig = el["timesig"]

        info = {
            "measure": m_num,
            "startTick": m_start,
            "endTick": m_end,
            "timesig": current_timesig,
            "beatTicks": parse_timesig_beat_ticks(current_timesig),
        }
        measure_list.append(info)
        measure_by_num[m_num] = info

    return measure_list, measure_by_num


def _locate_tick(tick: int, measure_list: List[Dict[str, Any]]) -> Tuple[int, float, str]:
    """Map an absolute tick to (measure_num, beat_float, beat_str)."""
    if not measure_list:
        beat_f = 1.0 + (tick % 1920) / 480.0
        return (tick // 1920) + 1, beat_f, format_beat(tick % 1920, 480)

    chosen = measure_list[0]
    for m_info in measure_list:
        if m_info["startTick"] <= tick:
            chosen = m_info
        else:
            break

    offset = max(0, tick - chosen["startTick"])
    beat_ticks = chosen["beatTicks"] or 480
    beat_f = 1.0 + (offset / float(beat_ticks))
    return chosen["measure"], beat_f, format_beat(offset, beat_ticks)


def _parse_keys_map(
    keys: Optional[Union[List[Dict[str, Any]], str]],
) -> List[Tuple[int, int, bool]]:
    """Parse a per-measure key map into sorted [(measure, tonic_pc, is_minor), ...]."""
    if not keys:
        return []
    raw_list: Any = keys
    if isinstance(keys, str):
        try:
            raw_list = json.loads(keys)
        except Exception:
            return []
    if not isinstance(raw_list, list):
        return []

    parsed: List[Tuple[int, int, bool]] = []
    for item in raw_list:
        if not isinstance(item, dict):
            continue
        m_num = item.get("measure")
        k_str = item.get("key")
        if m_num is None or not k_str:
            continue
        spec = parse_key_spec(str(k_str))
        if spec is not None:
            parsed.append((int(m_num), spec[0], spec[1]))
    parsed.sort(key=lambda x: x[0])
    return parsed


def _resolve_voice_to_track(
    voice_spec: Union[str, int],
    active_tracks: List[int],
    track_labels: Dict[int, str],
) -> Optional[int]:
    """Resolve a voice name ('S', 'A', 'T', 'B', 'Basse', etc.) or integer track ID to a track index."""
    if isinstance(voice_spec, int):
        return voice_spec
    if isinstance(voice_spec, str):
        s = voice_spec.strip().lower()
        if s.isdigit():
            return int(s)
        alias_to_idx = {
            "s": 0, "sop": 0, "soprano": 0,
            "a": 1, "alt": 1, "alto": 1,
            "t": 2, "ten": 2, "tenor": 2, "ténor": 2,
            "b": 3, "bas": 3, "bass": 3, "basse": 3,
        }
        if s in alias_to_idx and alias_to_idx[s] < len(active_tracks):
            return active_tracks[alias_to_idx[s]]
        for t, lbl in track_labels.items():
            if lbl.lower() == s:
                return t
    return None


def analyze_harmony_data(
    score_data: Dict[str, Any],
    start_measure: Optional[int] = None,
    end_measure: Optional[int] = None,
    key: Optional[str] = None,
    keys: Optional[Union[List[Dict[str, Any]], str]] = None,
    accepted_licences: Optional[List[AcceptedLicence]] = None,
) -> str:
    """Analyze a score JSON payload for classical choral harmony rules and vocal ergonomics."""
    memory_tonalities_note = ""
    effective_licences: List[AcceptedLicence] = accepted_licences if accepted_licences is not None else []

    if accepted_licences is None:
        resolved_path = resolve_score_file_path(score_data) or ""
        _, loaded_mem = load_score_memory(resolved_path)
        if loaded_mem is not None:
            effective_licences = loaded_mem.accepted_licences
            if key is None and keys is None and loaded_mem.tonalities:
                keys = [{"measure": t.measure, "key": t.key} for t in loaded_mem.tonalities]
                tonality_summary = ", ".join(f"M{t.measure}={t.key}" for t in loaded_mem.tonalities)
                memory_tonalities_note = f"> ℹ️ Tonalités chargées depuis la mémoire : {tonality_summary}\n\n"

    staves = score_data.get("staves", [])
    num_staves = len(staves)
    measure_list, _ = _build_measure_index(score_data)
    active_track_ids, track_labels = get_active_track_labels(score_data)

    # Track data: dict of lists of events per track (staff * 4 + voice)
    tracks: Dict[int, List[Dict[str, Any]]] = {}
    for staff_idx in range(num_staves):
        for voice in range(4):
            tracks[staff_idx * 4 + voice] = []

    for measure_data in score_data.get("measures", []):
        measure_num = measure_data.get("measure", 1)
        for staff_idx in range(num_staves):
            staff_key = f"staff{staff_idx}"
            elements = measure_data.get("elements", {}).get(staff_key, [])
            for el in elements:
                if el.get("name") in ("Chord", "Rest"):
                    voice = el.get("voice", 0)
                    track = staff_idx * 4 + voice
                    start_tick = el.get("startTick", 0)
                    dur_ticks = el.get("durationTicks", 480)
                    if el["name"] == "Chord" and el.get("notes"):
                        note = el["notes"][-1]
                        p_midi = note["pitchMidi"]
                        tpc = note.get("tpc", 14)
                        tracks[track].append({
                            "type": "note",
                            "pitchMidi": p_midi,
                            "tpc": tpc,
                            "pitchName": format_pitch_french(p_midi, tpc),
                            "tick": start_tick,
                            "endTick": start_tick + dur_ticks,
                            "durationTicks": dur_ticks,
                            "measure": measure_num,
                        })
                    elif el["name"] == "Rest":
                        tracks[track].append({
                            "type": "rest",
                            "tick": start_tick,
                            "endTick": start_tick + dur_ticks,
                            "durationTicks": dur_ticks,
                            "measure": measure_num,
                        })

    for t in tracks:
        tracks[t].sort(key=lambda e: e["tick"])

    # Build tonality resolver per measure
    key_schedule = _parse_keys_map(keys)
    default_key_spec: Optional[Tuple[int, bool]] = parse_key_spec(key) if key else None

    if default_key_spec is None:
        key_sig_val: Optional[int] = None
        for measure_data in score_data.get("measures", []):
            for staff_idx in range(num_staves):
                for el in measure_data.get("elements", {}).get(f"staff{staff_idx}", []):
                    if el.get("name") == "KeySig" and "key" in el:
                        key_sig_val = el["key"]
                        break
                if key_sig_val is not None:
                    break
            if key_sig_val is not None:
                break

        last_tick = -1
        for els in tracks.values():
            for el in els:
                if el["type"] == "note" and el["tick"] > last_tick:
                    last_tick = el["tick"]

        inferred_tonic = 0
        inferred_minor = False
        if last_tick >= 0:
            notes_at_last = [
                el["pitchMidi"]
                for els in tracks.values()
                for el in els
                if el["type"] == "note" and el["tick"] == last_tick
            ]
            if notes_at_last:
                bass_pc = min(notes_at_last) % 12
                if key_sig_val is not None:
                    major_tonic = (key_sig_val * 7) % 12
                    minor_tonic = (major_tonic - 3) % 12
                    if bass_pc == minor_tonic:
                        inferred_tonic, inferred_minor = minor_tonic, True
                    elif bass_pc == major_tonic:
                        inferred_tonic, inferred_minor = major_tonic, False
                    else:
                        inferred_tonic = bass_pc
                else:
                    inferred_tonic = bass_pc
        elif key_sig_val is not None:
            inferred_tonic = (key_sig_val * 7) % 12

        default_key_spec = (inferred_tonic, inferred_minor)

    def get_key_for_measure(m_num: int) -> Tuple[int, bool, int]:
        """Return (tonic_pc, is_minor, sensible_pc) active at measure m_num."""
        tonic_pc, is_minor = default_key_spec
        if key_schedule:
            for km, kt, kmin in key_schedule:
                if km <= m_num:
                    tonic_pc, is_minor = kt, kmin
                else:
                    break
        return tonic_pc, is_minor, (tonic_pc - 1) % 12

    def v_name(t: int) -> str:
        return track_labels.get(t, f"Track {t}")

    errors: List[Tuple[str, int]] = []

    # Prepare deduplicated note sequences (for Pass 1 harmonic intervals) and raw note sequences (for ergonomics)
    track_notes: Dict[int, List[Dict[str, Any]]] = {}
    track_raw_notes: Dict[int, List[Dict[str, Any]]] = {}
    for t, elements in tracks.items():
        notes_only: List[Dict[str, Any]] = []
        raw_notes: List[Dict[str, Any]] = []
        for el in elements:
            if el["type"] == "note":
                raw_notes.append(el)
                if not notes_only or notes_only[-1]["pitchMidi"] != el["pitchMidi"]:
                    notes_only.append(el)
        track_notes[t] = notes_only
        track_raw_notes[t] = raw_notes

    ambitus_limits: Dict[int, Tuple[int, int, str]] = {}
    if len(active_track_ids) == 4:
        ambitus_limits = {
            active_track_ids[0]: (60, 81, "Soprano"),
            active_track_ids[1]: (53, 74, "Alto"),
            active_track_ids[2]: (48, 69, "Tenor"),
            active_track_ids[3]: (40, 64, "Bass"),
        }

    # Pass 1: Melodic voice-leading rules, ambitus, and sensible resolution
    for t, notes in track_notes.items():
        if t in ambitus_limits:
            min_pitch, max_pitch, voice_name = ambitus_limits[t]
            for n in notes:
                if n["pitchMidi"] < min_pitch or n["pitchMidi"] > max_pitch:
                    m_num, _, b_str = _locate_tick(n["tick"], measure_list)
                    errors.append((
                        f"[🟠 AVERTISSEMENT] - **Measure {m_num}** (temps {b_str}, {v_name(t)}): Out of ambitus for {voice_name} ({n['pitchName']})",
                        m_num,
                    ))

        for i in range(1, len(notes)):
            n1 = notes[i - 1]
            n2 = notes[i]
            m2, _, b2 = _locate_tick(n2["tick"], measure_list)

            if _is_augmented_int(n1, n2):
                errors.append((
                    f"[🟠 AVERTISSEMENT] - **Measure {m2}** (temps {b2}, {v_name(t)}): Augmented interval between {n1['pitchName']} and {n2['pitchName']}",
                    m2,
                ))

            dtpc = n2["tpc"] - n1["tpc"]
            dpitch = n2["pitchMidi"] - n1["pitchMidi"]
            same_sgn = _sgn(dtpc) == _sgn(dpitch)
            abs_dtpc = abs(dtpc)
            abs_dpitch = abs(dpitch) % 12

            if not same_sgn:
                if abs_dtpc == 8 and abs_dpitch == 4:
                    errors.append((
                        f"[🟠 AVERTISSEMENT] - **Measure {m2}** (temps {b2}, {v_name(t)}): Diminished 4th between {n1['pitchName']} and {n2['pitchName']}",
                        m2,
                    ))
                elif abs_dtpc == 9 and abs_dpitch == 9:
                    errors.append((
                        f"[🟠 AVERTISSEMENT] - **Measure {m2}** (temps {b2}, {v_name(t)}): Diminished 7th between {n1['pitchName']} and {n2['pitchName']}",
                        m2,
                    ))

            if abs(dpitch) > 9 and abs(dpitch) != 12 and abs_dtpc < 6:
                errors.append((
                    f"[🟠 AVERTISSEMENT] - **Measure {m2}** (temps {b2}, {v_name(t)}): Leap of 7th, 9th or larger ({n1['pitchName']} → {n2['pitchName']})",
                    m2,
                ))

            if i >= 2:
                n0 = notes[i - 2]
                m1, _, b1 = _locate_tick(n1["tick"], measure_list)
                dtpc_01 = n1["tpc"] - n0["tpc"]
                dpitch_01 = n1["pitchMidi"] - n0["pitchMidi"]
                if _sgn(dtpc_01) != _sgn(dpitch_01):
                    if abs(dtpc_01) == 6 and (abs(dpitch_01) % 12) == 6:
                        if not _is_between(n0, n1, n2):
                            errors.append((
                                f"[🟠 AVERTISSEMENT] - **Measure {m1}** (temps {b1}, {v_name(t)}): Diminished 5th not followed by note within interval",
                                m1,
                            ))

                same_sgn_01 = _sgn(dtpc_01) == _sgn(dpitch_01)
                a_dtpc = abs(dtpc_01)
                a_dpitch = abs(dpitch_01) % 12
                if (
                    (a_dtpc == 11 and a_dpitch == 7 and not same_sgn_01)
                    or (a_dtpc == 4 and a_dpitch == 8 and not same_sgn_01)
                    or (a_dtpc == 3 and a_dpitch == 9 and same_sgn_01)
                ):
                    if not _is_between(n0, n1, n2):
                        errors.append((
                            f"[🟠 AVERTISSEMENT] - **Measure {m1}** (temps {b1}, {v_name(t)}): 6th better avoided, must be followed by note within interval",
                            m1,
                        ))
                    else:
                        errors.append((
                            f"[🟡 INFO] - **Measure {m1}** (temps {b1}, {v_name(t)}): 6th better avoided",
                            m1,
                        ))

                if _is_octave(n1, n2) and not _is_between(n1, n2, n0):
                    errors.append((
                        f"[🟡 INFO] - **Measure {m2}** (temps {b2}, {v_name(t)}): Octave should be preceded by note within compass",
                        m2,
                    ))
                if _is_octave(n0, n1) and not _is_between(n0, n1, n2):
                    errors.append((
                        f"[🟡 INFO] - **Measure {m1}** (temps {b1}, {v_name(t)}): Octave should be followed by note within compass",
                        m1,
                    ))

            # Sensible resolution check using the measure's active tonality
            m1, _, b1 = _locate_tick(n1["tick"], measure_list)
            tonic_pc, _, sensible_pc = get_key_for_measure(m1)
            is_outer = (t == active_track_ids[0] or t == active_track_ids[-1]) if active_track_ids else False
            if n1["pitchMidi"] % 12 == sensible_pc:
                if n2["pitchMidi"] != n1["pitchMidi"] + 1:
                    resolved_later = False
                    if i + 1 < len(notes) and notes[i + 1]["pitchMidi"] % 12 == tonic_pc:
                        resolved_later = True
                    if not resolved_later and i + 2 < len(notes) and notes[i + 2]["pitchMidi"] % 12 == tonic_pc:
                        resolved_later = True

                    if resolved_later:
                        errors.append((
                            f"[🟡 INFO] - **Measure {m1}** (temps {b1}, {v_name(t)}): Sensible resolved via melodic escape/ornament (échappée)",
                            m1,
                        ))
                    elif is_outer:
                        errors.append((
                            f"[🔴 CRITIQUE] - **Measure {m1}** (temps {b1}, {v_name(t)}): Sensible in outer voice not resolved to tonic ({n1['pitchName']} → {n2['pitchName']})",
                            m1,
                        ))
                    else:
                        errors.append((
                            f"[🟠 AVERTISSEMENT] - **Measure {m1}** (temps {b1}, {v_name(t)}): Sensible in inner voice not resolved to tonic ({n1['pitchName']} → {n2['pitchName']})",
                            m1,
                        ))

    # Pass 1b: Vocal ergonomics (ergonomie vocale) on raw notes with durations
    for t, raw_notes in track_raw_notes.items():
        for i in range(1, len(raw_notes)):
            n1 = raw_notes[i - 1]
            n2 = raw_notes[i]
            # Ignore across long gaps (> 1 quarter rest)
            if n2["tick"] - n1["endTick"] > 480:
                continue
            leap = abs(n2["pitchMidi"] - n1["pitchMidi"])
            if leap >= 8 and (n1["durationTicks"] <= 240 or n2["durationTicks"] <= 240):
                m2, _, b2 = _locate_tick(n2["tick"], measure_list)
                errors.append((
                    f"[🟡 ERGONOMIE] - **Measure {m2}** (temps {b2}, {v_name(t)}): Wide leap (>= 6th) on fast note ({n1['pitchName']} → {n2['pitchName']})",
                    m2,
                ))

        for i in range(3, len(raw_notes)):
            n0, n1, n2, n3 = raw_notes[i - 3], raw_notes[i - 2], raw_notes[i - 1], raw_notes[i]
            if (
                n1["tick"] - n0["endTick"] > 480
                or n2["tick"] - n1["endTick"] > 480
                or n3["tick"] - n2["endTick"] > 480
            ):
                continue
            d01 = n1["pitchMidi"] - n0["pitchMidi"]
            d12 = n2["pitchMidi"] - n1["pitchMidi"]
            d23 = n3["pitchMidi"] - n2["pitchMidi"]
            # Repeated-note angular contour (e.g. Ré2 -> Fa2 -> Fa2 -> Sol2)
            if (
                d12 == 0
                and abs(d01) >= 3
                and d23 != 0
                and _sgn(d01) == _sgn(d23)
                and (n0["durationTicks"] <= 240 or n1["durationTicks"] <= 240 or n2["durationTicks"] <= 240)
            ):
                m2, _, b2 = _locate_tick(n2["tick"], measure_list)
                errors.append((
                    f"[🟡 ERGONOMIE] - **Measure {m2}** (temps {b2}, {v_name(t)}): Angular melodic contour with repeated note ({n0['pitchName']} → {n1['pitchName']} → {n2['pitchName']} → {n3['pitchName']})",
                    m2,
                ))

    # Pass 2: Vertical slices (every attack tick) & parallel/direct motion
    all_ticks = set()
    for els in tracks.values():
        for el in els:
            all_ticks.add(el["tick"])
    sorted_ticks = sorted(all_ticks)

    cur_note: Dict[int, Optional[Dict[str, Any]]] = {t: None for t in tracks}
    prev_note: Dict[int, Optional[Dict[str, Any]]] = {t: None for t in tracks}
    cur_rest: Dict[int, bool] = {t: True for t in tracks}
    prev_rest: Dict[int, bool] = {t: True for t in tracks}
    changed: Dict[int, bool] = {t: False for t in tracks}

    track_elements: Dict[int, Dict[int, Dict[str, Any]]] = {
        t: {el["tick"]: el for el in els} for t, els in tracks.items()
    }

    for tick in sorted_ticks:
        slice_measure, slice_beat_f, slice_beat_str = _locate_tick(tick, measure_list)
        tonic_pc, is_minor, sensible_pc = get_key_for_measure(slice_measure)
        degree_ii_pc = (tonic_pc + 2) % 12
        degree_vi_pc = (tonic_pc + (8 if is_minor else 9)) % 12

        started_durations: List[int] = []

        for t in tracks:
            el = track_elements[t].get(tick)
            if el:
                if el["type"] == "note":
                    started_durations.append(el["durationTicks"])
                    if not cur_rest[t] and cur_note[t] and cur_note[t]["pitchMidi"] != el["pitchMidi"]:
                        prev_note[t] = cur_note[t]
                        prev_rest[t] = cur_rest[t]
                        changed[t] = True
                    else:
                        changed[t] = False
                    cur_rest[t] = False
                    cur_note[t] = el
                elif el["type"] == "rest":
                    if not cur_rest[t]:
                        prev_note[t] = cur_note[t]
                        prev_rest[t] = cur_rest[t]
                        cur_rest[t] = True
                    changed[t] = False
            else:
                changed[t] = False
                # If previous note's duration has expired without an explicit rest, mark resting
                if not cur_rest[t] and cur_note[t] and tick >= cur_note[t]["endTick"]:
                    prev_note[t] = cur_note[t]
                    prev_rest[t] = False
                    cur_rest[t] = True

        note_started_this_tick = len(started_durations) > 0
        if note_started_this_tick:
            active_tracks = sorted(t for t in tracks if not cur_rest[t] and cur_note[t])

            # Voice crossing
            for i in range(len(active_tracks)):
                for j in range(i + 1, len(active_tracks)):
                    t1, t2 = active_tracks[i], active_tracks[j]
                    p1, p2 = cur_note[t1]["pitchMidi"], cur_note[t2]["pitchMidi"]
                    if p1 < p2:
                        errors.append((
                            f"[🔴 CRITIQUE] - **Measure {slice_measure}** (temps {slice_beat_str}, {v_name(t1)}, {v_name(t2)}): Voice crossing ({cur_note[t1]['pitchName']} is below {cur_note[t2]['pitchName']})",
                            slice_measure,
                        ))

            # Spacing (> 1 octave between upper voices)
            if len(active_tracks) >= 3:
                for i in range(len(active_tracks) - 2):
                    t1, t2 = active_tracks[i], active_tracks[i + 1]
                    if cur_note[t1]["pitchMidi"] - cur_note[t2]["pitchMidi"] > 12:
                        errors.append((
                            f"[🟠 AVERTISSEMENT] - **Measure {slice_measure}** (temps {slice_beat_str}, {v_name(t1)}, {v_name(t2)}): Spacing > 1 octave between upper voices ({cur_note[t1]['pitchName']} and {cur_note[t2]['pitchName']})",
                            slice_measure,
                        ))

            active_pitches = [cur_note[t]["pitchMidi"] for t in active_tracks]
            active_pcs = [p % 12 for p in active_pitches]

            # 1. Sensible doubling on EVERY vertical slice (quarter, eighth, sixteenth)
            sensible_voices = [
                f"{v_name(t)}: {cur_note[t]['pitchName']}"
                for t in active_tracks
                if cur_note[t]["pitchMidi"] % 12 == sensible_pc
            ]
            if len(sensible_voices) >= 2:
                errors.append((
                    f"[🟠 AVERTISSEMENT] - **Measure {slice_measure}** (temps {slice_beat_str}): Doubled leading tone (sensible) — {', '.join(sensible_voices)}",
                    slice_measure,
                ))

            # 2. Triad doubling & 6/4 check
            chord_info = _get_triad_info(active_pitches)
            if chord_info and chord_info["inversion"] == 0:
                third_pc = chord_info["third"]
                if active_pcs.count(third_pc) >= 2 and third_pc != sensible_pc:
                    if chord_info["root"] in (degree_ii_pc, degree_vi_pc):
                        deg_lbl = "II" if chord_info["root"] == degree_ii_pc else "VI"
                        errors.append((
                            f"[🟢 LICENCE ADMISE] - **Measure {slice_measure}** (temps {slice_beat_str}): Doubled third on tonal degree {deg_lbl}",
                            slice_measure,
                        ))
                    else:
                        errors.append((
                            f"[🟠 AVERTISSEMENT] - **Measure {slice_measure}** (temps {slice_beat_str}): Doubled third in root position triad",
                            slice_measure,
                        ))
            elif chord_info and chord_info["inversion"] == 2:
                errors.append((
                    f"[🟠 AVERTISSEMENT] - **Measure {slice_measure}** (temps {slice_beat_str}): 6/4 chord (2nd inversion) is unstable, must be passing or cadential",
                    slice_measure,
                ))

            # 3. Empty chord (accord vide - no third)
            if len(set(active_pcs)) >= 2:
                bass_pc = min(active_pitches) % 12
                intervals_from_bass = [(pc - bass_pc) % 12 for pc in set(active_pcs)]
                has_fifth = 7 in intervals_from_bass
                has_third = (3 in intervals_from_bass) or (4 in intervals_from_bass)
                has_suspension = (2 in intervals_from_bass) or (5 in intervals_from_bass)

                if has_fifth and not has_third and not has_suspension:
                    is_offbeat = abs(slice_beat_f - round(slice_beat_f)) > 0.05
                    min_dur = min(started_durations) if started_durations else 480
                    is_weak_passing = is_offbeat or (min_dur <= 240 and int(round(slice_beat_f)) in (2, 4))
                    if is_weak_passing:
                        errors.append((
                            f"[🟢 LICENCE ADMISE] - **Measure {slice_measure}** (temps {slice_beat_str}): Empty chord on weak/passing subdivision",
                            slice_measure,
                        ))
                    else:
                        errors.append((
                            f"[🟠 AVERTISSEMENT] - **Measure {slice_measure}** (temps {slice_beat_str}): Empty chord (accord vide, no third)",
                            slice_measure,
                        ))

        # False chromatic relations
        track_indices = list(tracks.keys())
        for t1 in track_indices:
            if changed[t1] and cur_note[t1]:
                for t2 in track_indices:
                    if t1 != t2 and prev_note[t2] and not prev_rest[t2]:
                        if (cur_note[t1]["tpc"] % 7 == prev_note[t2]["tpc"] % 7) and (cur_note[t1]["tpc"] != prev_note[t2]["tpc"]):
                            errors.append((
                                f"[🟠 AVERTISSEMENT] - **Measure {slice_measure}** (temps {slice_beat_str}, {v_name(t1)}, {v_name(t2)}): False relation ({prev_note[t2]['pitchName']} followed by {cur_note[t1]['pitchName']})",
                                slice_measure,
                            ))

        # Parallel and direct motion between pairs of moving tracks
        active_tracks_now = sorted(t for t in track_indices if not cur_rest[t] and cur_note[t])
        for i, t1 in enumerate(track_indices):
            if not changed[t1] or prev_rest[t1] or not prev_note[t1] or not cur_note[t1]:
                continue
            dir1 = _sgn(cur_note[t1]["pitchMidi"] - prev_note[t1]["pitchMidi"])
            if dir1 == 0:
                continue

            for j in range(i + 1, len(track_indices)):
                t2 = track_indices[j]
                if not changed[t2] or prev_rest[t2] or not prev_note[t2] or not cur_note[t2]:
                    continue
                dir2 = _sgn(cur_note[t2]["pitchMidi"] - prev_note[t2]["pitchMidi"])
                if dir1 != dir2:
                    continue

                cint = cur_note[t1]["pitchMidi"] - cur_note[t2]["pitchMidi"]
                pint = prev_note[t1]["pitchMidi"] - prev_note[t2]["pitchMidi"]
                cint_mod = abs(cint) % 12

                is_extreme = (
                    len(active_tracks_now) >= 2
                    and t1 == active_tracks_now[0]
                    and t2 == active_tracks_now[-1]
                )
                upper_voice_step = abs(cur_note[t1]["pitchMidi"] - prev_note[t1]["pitchMidi"]) <= 2

                # Unison
                if cint == 0:
                    if pint == 0:
                        errors.append((
                            f"[🔴 CRITIQUE] - **Measure {slice_measure}** (temps {slice_beat_str}, {v_name(t1)}, {v_name(t2)}): Parallel Unison",
                            slice_measure,
                        ))
                    else:
                        errors.append((
                            f"[🟡 INFO] - **Measure {slice_measure}** (temps {slice_beat_str}, {v_name(t1)}, {v_name(t2)}): Direct Unison",
                            slice_measure,
                        ))

                # 5th
                if cint_mod == 7:
                    if cint == pint:
                        errors.append((
                            f"[🔴 CRITIQUE] - **Measure {slice_measure}** (temps {slice_beat_str}, {v_name(t1)}, {v_name(t2)}): Parallel 5th",
                            slice_measure,
                        ))
                    elif abs(pint) % 12 == 6:
                        errors.append((
                            f"[🔴 CRITIQUE] - **Measure {slice_measure}** (temps {slice_beat_str}, {v_name(t1)}, {v_name(t2)}): Forbidden Diminished 5th to Perfect 5th (d5 -> P5)",
                            slice_measure,
                        ))
                    elif is_extreme:
                        if upper_voice_step:
                            errors.append((
                                f"[🟢 LICENCE ADMISE] - **Measure {slice_measure}** (temps {slice_beat_str}, {v_name(t1)}, {v_name(t2)}): Direct 5th between extreme voices with stepwise soprano",
                                slice_measure,
                            ))
                        else:
                            errors.append((
                                f"[🟡 INFO] - **Measure {slice_measure}** (temps {slice_beat_str}, {v_name(t1)}, {v_name(t2)}): Direct 5th between extreme voices (soprano leaps)",
                                slice_measure,
                            ))
                    elif not upper_voice_step:
                        errors.append((
                            f"[🟡 INFO] - **Measure {slice_measure}** (temps {slice_beat_str}, {v_name(t1)}, {v_name(t2)}): Direct 5th (upper voice leaps)",
                            slice_measure,
                        ))

                # 8ve
                if cint_mod == 0 and cint != 0:
                    if cint == pint:
                        errors.append((
                            f"[🔴 CRITIQUE] - **Measure {slice_measure}** (temps {slice_beat_str}, {v_name(t1)}, {v_name(t2)}): Parallel 8ve",
                            slice_measure,
                        ))
                    elif is_extreme:
                        if upper_voice_step:
                            errors.append((
                                f"[🟢 LICENCE ADMISE] - **Measure {slice_measure}** (temps {slice_beat_str}, {v_name(t1)}, {v_name(t2)}): Direct 8ve between extreme voices with stepwise soprano",
                                slice_measure,
                            ))
                        else:
                            errors.append((
                                f"[🟡 INFO] - **Measure {slice_measure}** (temps {slice_beat_str}, {v_name(t1)}, {v_name(t2)}): Direct 8ve between extreme voices (soprano leaps)",
                                slice_measure,
                            ))
                    elif not upper_voice_step:
                        errors.append((
                            f"[🟡 INFO] - **Measure {slice_measure}** (temps {slice_beat_str}, {v_name(t1)}, {v_name(t2)}): Direct 8ve (upper voice leaps)",
                            slice_measure,
                        ))

    # Filter by measure range and deduplicate
    filtered_pairs: List[Tuple[str, int]] = []
    seen_errors = set()
    for err, m_num in errors:
        if start_measure is not None and m_num < start_measure:
            continue
        if end_measure is not None and m_num > end_measure:
            continue
        if err not in seen_errors:
            filtered_pairs.append((err, m_num))
            seen_errors.add(err)

    active_errors, assumed_errors = filter_errors_with_memory(filtered_pairs, effective_licences)

    if not active_errors and not assumed_errors:
        msg = "✅ No harmony rules violations found"
        if start_measure or end_measure:
            msg += f" in measures {start_measure or 1} to {end_measure or 'end'}"
        return memory_tonalities_note + msg + "!"

    parts: List[str] = []
    if memory_tonalities_note:
        parts.append(memory_tonalities_note.rstrip())

    if active_errors:
        parts.append("### Harmony Rule Violations\n\n" + "\n".join(active_errors))
    else:
        msg = "✅ No active harmony rules violations found"
        if start_measure or end_measure:
            msg += f" in measures {start_measure or 1} to {end_measure or 'end'}"
        parts.append(msg + "!")

    if assumed_errors:
        assumed_lines = [
            f"- {err_line} — _Assumé : {lic.justification}_"
            for err_line, lic in assumed_errors
        ]
        parts.append(
            f"### ✅ Licences assumées ({len(assumed_errors)} filtrée(s) depuis la mémoire)\n\n"
            + "\n".join(assumed_lines)
        )

    return "\n\n".join(parts)


def _format_voice_line(
    score_data: Dict[str, Any],
    track: int,
    track_label: str,
    measure_by_num: Dict[int, Dict[str, Any]],
    start_m: int,
    end_m: int,
) -> str:
    """Render the melodic line of a single voice over measures [start_m, end_m]."""
    staff_idx = track // 4
    voice_idx = track % 4
    staff_key = f"staff{staff_idx}"

    parts: List[str] = []
    for m_data in score_data.get("measures", []):
        m_num = m_data.get("measure", 0)
        if m_num < start_m or m_num > end_m:
            continue
        m_info = measure_by_num.get(m_num, {"startTick": 0, "beatTicks": 480})
        m_start = m_info["startTick"]
        beat_ticks = m_info["beatTicks"] or 480
        elems = [
            el for el in m_data.get("elements", {}).get(staff_key, [])
            if el.get("name") in ("Chord", "Rest") and el.get("voice", 0) == voice_idx
        ]
        elems.sort(key=lambda e: e.get("startTick", 0))
        tokens: List[str] = []
        for el in elems:
            b_str = format_beat(max(0, el.get("startTick", m_start) - m_start), beat_ticks)
            if el["name"] == "Rest" or not el.get("notes"):
                tokens.append(f"r ({b_str})")
            else:
                n = el["notes"][-1]
                p_txt = format_pitch_french(n["pitchMidi"], n.get("tpc"))
                tokens.append(f"{p_txt} ({b_str})")
        if tokens:
            parts.append(f"Mes. {m_num}: " + " → ".join(tokens))

    if not parts:
        return f"- **{track_label} (T{track})**: *(aucune note dans la plage)*"
    return f"- **{track_label} (T{track})**: " + " | ".join(parts)


def simulate_changes_in_memory(
    score_data: Dict[str, Any],
    changes: List[Dict[str, Any]],
    start_measure: Optional[int] = None,
    end_measure: Optional[int] = None,
    key: Optional[str] = None,
    keys: Optional[Union[List[Dict[str, Any]], str]] = None,
) -> str:
    """Apply in-memory pitch modifications (by voice+beat or legacy track+element_index),
    render the resulting vocal lines, and run harmony analysis.
    """
    working = copy.deepcopy(score_data)
    _, measure_by_num = _build_measure_index(working)
    active_tracks, track_labels = get_active_track_labels(working)

    applied_logs: List[str] = []
    modified_tracks: List[int] = []
    touched_measures: List[int] = []

    for ch in changes:
        target_m = ch.get("measure")
        if target_m is None:
            applied_logs.append(f"⚠️ Ignored change (missing 'measure'): {ch}")
            continue
        target_m = int(target_m)

        # Resolve track from 'voice' or 'track'
        voice_spec = ch.get("voice") if ch.get("voice") is not None else ch.get("track")
        if voice_spec is None:
            applied_logs.append(f"⚠️ Ignored change in M{target_m} (missing 'voice' or 'track'): {ch}")
            continue
        target_t = _resolve_voice_to_track(voice_spec, active_tracks, track_labels)
        if target_t is None:
            applied_logs.append(f"⚠️ Unknown voice/track '{voice_spec}' in M{target_m}")
            continue

        pitch_spec = ch.get("new_pitch") or ch.get("new_pitch_lilypond")
        if not pitch_spec:
            applied_logs.append(f"⚠️ Missing 'new_pitch' in M{target_m} ({track_labels.get(target_t, target_t)})")
            continue

        try:
            new_midi, new_tpc, new_display = parse_pitch_flexible(str(pitch_spec))
        except Exception as exc:
            applied_logs.append(f"⚠️ Invalid pitch '{pitch_spec}' in M{target_m}: {exc}")
            continue

        staff_idx = target_t // 4
        voice_idx = target_t % 4
        staff_key = f"staff{staff_idx}"

        m_data = next((m for m in working.get("measures", []) if m.get("measure") == target_m), None)
        if m_data is None:
            applied_logs.append(f"⚠️ Measure {target_m} not found")
            continue

        voice_elements = [
            el for el in m_data.get("elements", {}).get(staff_key, [])
            if el.get("name") in ("Chord", "Rest") and el.get("voice", 0) == voice_idx
        ]
        voice_elements.sort(key=lambda e: e.get("startTick", 0))

        target_el: Optional[Dict[str, Any]] = None
        target_desc = ""

        if ch.get("beat") is not None:
            beat_val = float(ch["beat"])
            m_info = measure_by_num.get(target_m, {"startTick": m_data.get("startTick", 0), "beatTicks": 480})
            m_start = m_info["startTick"]
            beat_ticks = m_info["beatTicks"] or 480
            expected_tick = m_start + round((beat_val - 1.0) * beat_ticks)
            best_el = None
            best_diff = 10**9
            for el in voice_elements:
                diff = abs(el.get("startTick", 0) - expected_tick)
                if diff < best_diff:
                    best_diff = diff
                    best_el = el
            if best_el is not None and best_diff <= 15:
                target_el = best_el
                target_desc = f"temps {beat_val:g}"
            else:
                avail = [
                    format_beat(max(0, el.get("startTick", m_start) - m_start), beat_ticks)
                    for el in voice_elements
                ]
                applied_logs.append(
                    f"⚠️ No element at M{target_m} {track_labels.get(target_t, f'T{target_t}')} beat {beat_val:g} (available beats: {', '.join(avail) or 'none'})"
                )
                continue
        elif ch.get("element_index") is not None:
            target_idx = int(ch["element_index"])
            if 0 <= target_idx < len(voice_elements):
                target_el = voice_elements[target_idx]
                target_desc = f"index {target_idx}"
            else:
                applied_logs.append(f"⚠️ element_index {target_idx} out of range in M{target_m}")
                continue
        else:
            applied_logs.append(f"⚠️ Missing 'beat' or 'element_index' in M{target_m}")
            continue

        if target_el is not None:
            old_name = "r"
            if target_el.get("name") == "Chord" and target_el.get("notes"):
                old_n = target_el["notes"][-1]
                old_name = format_pitch_french(old_n["pitchMidi"], old_n.get("tpc"))
            else:
                target_el["name"] = "Chord"
                target_el["notes"] = [{}]
            target_el["notes"][-1]["pitchMidi"] = new_midi
            target_el["notes"][-1]["tpc"] = new_tpc
            target_el["notes"][-1]["pitchName"] = new_display

            v_lbl = track_labels.get(target_t, f"T{target_t}")
            applied_logs.append(f"✅ Mes. {target_m} ({v_lbl}, {target_desc}): {old_name} → **{new_display}**")
            if target_t not in modified_tracks:
                modified_tracks.append(target_t)
            touched_measures.append(target_m)

    # Determine measure range for resulting vocal lines
    line_start = start_measure if start_measure is not None else (min(touched_measures) if touched_measures else 1)
    line_end = end_measure if end_measure is not None else (max(touched_measures) if touched_measures else len(working.get("measures", [])))

    sections: List[str] = []
    if applied_logs:
        sections.append("### Modifications simulées\n\n" + "\n".join(applied_logs))

    if modified_tracks:
        voice_lines = [
            _format_voice_line(working, t, track_labels.get(t, f"T{t}"), measure_by_num, line_start, line_end)
            for t in modified_tracks
        ]
        sections.append("### Ligne résultante des voix modifiées\n\n" + "\n".join(voice_lines))

    analysis_report = analyze_harmony_data(working, start_measure, end_measure, key, keys)
    sections.append(analysis_report)
    return "\n\n".join(sections)


def setup_analysis_tools(mcp: Any, client: MuseScoreClient) -> None:
    """Setup analysis tools."""

    @mcp.tool()
    async def check_harmony_rules(
        start_measure: Optional[int] = None,
        end_measure: Optional[int] = None,
        key: Optional[str] = None,
        keys: Optional[Union[List[Dict[str, Any]], str]] = None,
    ) -> str:
        """Analyze the current score for harmony errors based on classical choral rules.

        Checks for:
        - Parallel 5ths/8ths/unisons and direct 5ths/8ths (stepwise soprano classified as Licence admise)
        - Voice crossing and spacing (> 1 octave)
        - Ambitus limits for SATB
        - Sensible resolution and sensible doubling on every vertical slice (eighth/sixteenth attacks)
        - Doubled thirds in root position (II/VI tonal degrees classified as Licence admise)
        - Unstable 6/4 chords and empty chords (weak/passing subdivisions classified as Licence admise)
        - False chromatic relations and vocal ergonomics (fast wide leaps, angular contours)

        Args:
            start_measure: Optional. Only returns errors from this measure onwards.
            end_measure: Optional. Only returns errors up to this measure.
            key: Optional. Single tonality for the range (e.g. 'Eb', 'Gm', 'Mi♭').
            keys: Optional. Per-measure modulation map as JSON array or string,
                  e.g. [{"measure": 1, "key": "Eb"}, {"measure": 20, "key": "Gm"}].

        Returns:
            A Markdown formatted string detailing violations, licences, and ergonomic alerts.
        """
        response = await client.send_command("getScore")
        if response.get("status") != "success" or "result" not in response or "analysis" not in response["result"]:
            return f"Error retrieving score: {response.get('message', response.get('error', 'Unknown error'))}"

        score_data = response["result"]["analysis"]
        return analyze_harmony_data(score_data, start_measure, end_measure, key, keys)

    @mcp.tool()
    async def simulate_harmony_changes(
        changes_json: str,
        start_measure: Optional[int] = None,
        end_measure: Optional[int] = None,
        key: Optional[str] = None,
        keys: Optional[Union[List[Dict[str, Any]], str]] = None,
    ) -> str:
        """Simulate harmony modifications in memory without modifying the actual MuseScore file.
        Returns the resulting melodic line of each modified voice and the updated harmony check.

        Args:
            changes_json: A JSON string containing an array of changes.
                          Recommended format (deterministic, by voice & beat):
                          [{"measure": 12, "voice": "B", "beat": 3.0, "new_pitch": "Fa2"}]
                          Legacy format (still supported):
                          [{"measure": 17, "track": 1, "element_index": 2, "new_pitch_lilypond": "c''"}]
                          Pitches accept French ('Fa2', 'Si♭1'), English ('F2', 'Bb1'), or LilyPond ('f,', 'bes,,').
            start_measure: Optional. Only returns errors from this measure onwards.
            end_measure: Optional. Only returns errors up to this measure.
            key: Optional. Single tonality for the range.
            keys: Optional. Per-measure modulation map, e.g. [{"measure": 1, "key": "Eb"}, {"measure": 20, "key": "Gm"}].
        """
        try:
            changes = json.loads(changes_json)
            if not isinstance(changes, list):
                return "Error parsing changes_json: expected a JSON array of change objects."
        except Exception as e:
            return f"Error parsing changes_json: {e}"

        response = await client.send_command("getScore")
        if response.get("status") != "success" or "result" not in response or "analysis" not in response["result"]:
            return f"Error retrieving score: {response.get('message', response.get('error', 'Unknown error'))}"

        score_data = response["result"]["analysis"]
        return simulate_changes_in_memory(score_data, changes, start_measure, end_measure, key, keys)
