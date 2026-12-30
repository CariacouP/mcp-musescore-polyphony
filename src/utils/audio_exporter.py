"""Non-destructive voice-by-voice MP3 audio exporter for MuseScore 4 (.mscz/.mscx).

Operates exclusively on temporary copies of the score file on disk so the
original `.mscz` and the live score open in MuseScore are never modified.
"""

from dataclasses import dataclass, field
import os
import re
import shutil
import subprocess
import tempfile
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
from typing import Dict, List, Optional, Sequence, Set, Tuple

# (staff_id_str, zero_based_voice_index_in_measure)
VoiceTarget = Tuple[str, int]


@dataclass
class StaffInfo:
    """Metadata for a single staff inside an `.mscx` score."""

    staff_id: str
    part_name: str
    short_name: str
    track_name: str
    voice_indices: List[int] = field(default_factory=list)


@dataclass
class ScoreVoiceMap:
    """Detected layout and preset-to-(staff, voice) mapping for a score."""

    layout: str  # "short_score_satb", "open_score_satb", "custom"
    staves: List[StaffInfo]
    presets: Dict[str, Set[VoiceTarget]]
    all_targets: Set[VoiceTarget]


@dataclass
class ExportedFile:
    """Result record for one exported MP3 file."""

    target: str
    mode: str
    path: str
    size_bytes: int


_PRESET_ALIASES: Dict[str, str] = {
    "tutti": "tutti",
    "full": "tutti",
    "complet": "tutti",
    "all_voices": "tutti",
    "s": "soprano",
    "sop": "soprano",
    "soprano": "soprano",
    "sopranos": "soprano",
    "a": "alto",
    "alt": "alto",
    "alto": "alto",
    "altos": "alto",
    "t": "tenor",
    "ten": "tenor",
    "tenor": "tenor",
    "tenors": "tenor",
    "b": "basse",
    "bas": "basse",
    "bass": "basse",
    "basse": "basse",
    "basses": "basse",
    "femmes": "femmes",
    "femme": "femmes",
    "women": "femmes",
    "sa": "femmes",
    "hommes": "hommes",
    "homme": "hommes",
    "men": "hommes",
    "tb": "hommes",
    "all": "all",
    "toutes": "all",
    "tout": "all",
}


def _normalize_token(text: str) -> str:
    """Lowercase, strip accents, and collapse separators."""
    nfkd = unicodedata.normalize("NFKD", text.strip().lower())
    ascii_text = "".join(ch for ch in nfkd if not unicodedata.combining(ch))
    return re.sub(r"[\s\-]+", "_", ascii_text)


def find_musescore_cli() -> Optional[str]:
    """Locate the MuseScore 4 CLI executable on the current system."""
    env_path = os.environ.get("MUSESCORE_CLI_PATH", "").strip()
    if env_path and os.path.isfile(env_path) and os.access(env_path, os.X_OK):
        return env_path

    for name in ("mscore", "mscore4", "musescore", "musescore4"):
        found = shutil.which(name)
        if found:
            return found

    mac_candidates = [
        "/Applications/MuseScore 4.app/Contents/MacOS/mscore",
        os.path.expanduser("~/Applications/MuseScore 4.app/Contents/MacOS/mscore"),
        "/Applications/MuseScore 3.app/Contents/MacOS/mscore",
    ]
    for candidate in mac_candidates:
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate

    return None


def find_ffmpeg_cli() -> Optional[str]:
    """Locate the ffmpeg executable on the current system."""
    return shutil.which("ffmpeg")


def _read_mscx_bytes(score_path: str) -> Tuple[bytes, bool]:
    """Read the raw `.mscx` XML bytes from a `.mscz` archive or `.mscx` file.

    Returns `(xml_bytes, is_zip)`.
    """
    if zipfile.is_zipfile(score_path):
        with zipfile.ZipFile(score_path, "r") as zf:
            mscx_names = [n for n in zf.namelist() if n.lower().endswith(".mscx")]
            if not mscx_names:
                raise ValueError(f"Aucun fichier .mscx trouvé dans l'archive : {score_path}")
            return zf.read(mscx_names[0]), True

    with open(score_path, "rb") as f:
        return f.read(), False


def _match_satb_label(text: str) -> Optional[str]:
    """Match a staff/part name to a canonical SATB voice label, if recognizable."""
    norm = _normalize_token(text)
    if not norm:
        return None
    if "soprano" in norm or norm in ("s", "s1", "s2", "sop"):
        return "soprano"
    if "alto" in norm or norm in ("a", "a1", "a2", "alt"):
        return "alto"
    if "tenor" in norm or norm in ("t", "t1", "t2", "ten"):
        return "tenor"
    if "bass" in norm or norm in ("b", "b1", "b2", "bas"):
        return "basse"
    return None


def inspect_score_voices(score_path: str) -> ScoreVoiceMap:
    """Inspect a `.mscz` or `.mscx` score and build its voice preset mapping."""
    xml_bytes, _ = _read_mscx_bytes(score_path)
    root = ET.fromstring(xml_bytes)
    score_el = root.find("Score")
    if score_el is None:
        raise ValueError("Balise <Score> introuvable dans le fichier .mscx.")

    # 1. Collect Part/Staff metadata (ordered as declared in the score)
    staff_meta: Dict[str, StaffInfo] = {}
    ordered_staff_ids: List[str] = []

    for part in score_el.findall("Part"):
        instr = part.find("Instrument")
        long_name = ""
        short_name = ""
        track_name = ""
        if instr is not None:
            ln = instr.find("longName")
            sn = instr.find("shortName")
            tn = instr.find("trackName")
            if ln is not None and ln.text:
                long_name = ln.text.strip()
            if sn is not None and sn.text:
                short_name = sn.text.strip()
            if tn is not None and tn.text:
                track_name = tn.text.strip()
        if not track_name:
            ptn = part.find("trackName")
            if ptn is not None and ptn.text:
                track_name = ptn.text.strip()

        for st in part.findall("Staff"):
            sid = st.attrib.get("id", "")
            if sid and sid not in staff_meta:
                staff_meta[sid] = StaffInfo(
                    staff_id=sid,
                    part_name=long_name or track_name or f"Staff {sid}",
                    short_name=short_name,
                    track_name=track_name,
                )
                ordered_staff_ids.append(sid)

    # 2. Scan actual <Score><Staff id="..."> measures to find present voice indices
    all_targets: Set[VoiceTarget] = set()
    for staff_el in score_el.findall("Staff"):
        sid = staff_el.attrib.get("id", "")
        if not sid:
            continue
        if sid not in staff_meta:
            staff_meta[sid] = StaffInfo(
                staff_id=sid,
                part_name=f"Staff {sid}",
                short_name="",
                track_name="",
            )
            ordered_staff_ids.append(sid)

        voices_found: Set[int] = set()
        for measure in staff_el.findall("Measure"):
            for v_idx, voice_el in enumerate(measure.findall("voice")):
                # Record voice index if it contains any Note or Chord or even exists
                if voice_el.find(".//Note") is not None or v_idx == 0:
                    voices_found.add(v_idx)
                    all_targets.add((sid, v_idx))
        staff_meta[sid].voice_indices = sorted(voices_found) if voices_found else [0]
        if not voices_found:
            all_targets.add((sid, 0))

    staves = [staff_meta[sid] for sid in ordered_staff_ids]
    presets: Dict[str, Set[VoiceTarget]] = {"tutti": set(all_targets)}

    # 3. Detect layout and map SATB presets
    num_staves = len(staves)
    has_polyphony_2_staves = (
        num_staves == 2
        and (
            len(staves[0].voice_indices) >= 2
            or len(staves[1].voice_indices) >= 2
        )
    )

    if num_staves == 2 and has_polyphony_2_staves:
        layout = "short_score_satb"
        s0, s1 = staves[0].staff_id, staves[1].staff_id
        presets["soprano"] = {(s0, 0)}
        presets["alto"] = {(s0, 1)}
        presets["tenor"] = {(s1, 0)}
        presets["basse"] = {(s1, 1)}
        presets["femmes"] = {(s0, 0), (s0, 1)}
        presets["hommes"] = {(s1, 0), (s1, 1)}
    elif num_staves >= 4:
        # Try matching staff/part labels first
        matched: Dict[str, Set[VoiceTarget]] = {}
        for st in staves:
            label = (
                _match_satb_label(st.part_name)
                or _match_satb_label(st.short_name)
                or _match_satb_label(st.track_name)
            )
            if label:
                targets_for_staff = {(st.staff_id, v) for v in st.voice_indices}
                matched.setdefault(label, set()).update(targets_for_staff)

        if len(matched) >= 2:
            layout = "open_score_satb"
            presets.update(matched)
        elif num_staves == 4:
            layout = "open_score_satb"
            for idx, voice_name in enumerate(("soprano", "alto", "tenor", "basse")):
                st = staves[idx]
                presets[voice_name] = {(st.staff_id, v) for v in st.voice_indices}
        else:
            layout = "custom"

        if "soprano" in presets or "alto" in presets:
            presets["femmes"] = set(presets.get("soprano", set())) | set(presets.get("alto", set()))
        if "tenor" in presets or "basse" in presets:
            presets["hommes"] = set(presets.get("tenor", set())) | set(presets.get("basse", set()))
    else:
        layout = "custom"
        # Still try label matching (e.g. 2-staff SA or TB choir)
        for st in staves:
            label = (
                _match_satb_label(st.part_name)
                or _match_satb_label(st.short_name)
                or _match_satb_label(st.track_name)
            )
            if label:
                presets.setdefault(label, set()).update(
                    {(st.staff_id, v) for v in st.voice_indices}
                )
        if "soprano" in presets or "alto" in presets:
            presets["femmes"] = set(presets.get("soprano", set())) | set(presets.get("alto", set()))
        if "tenor" in presets or "basse" in presets:
            presets["hommes"] = set(presets.get("tenor", set())) | set(presets.get("basse", set()))

    # Always expose per-staff presets (staff1, staff2, ...)
    for idx, st in enumerate(staves, start=1):
        presets.setdefault(f"staff{idx}", {(st.staff_id, v) for v in st.voice_indices})

    return ScoreVoiceMap(
        layout=layout,
        staves=staves,
        presets=presets,
        all_targets=all_targets,
    )


def resolve_target_spec(spec: str, voice_map: ScoreVoiceMap) -> Tuple[str, Set[VoiceTarget]]:
    """Resolve a single target string into `(canonical_name, set_of_voice_targets)`.

    Supports presets (`alto`, `soprano`, `femmes`, `hommes`, `tutti`),
    `staff:<N>` (1-based staff id), and `staff:<N>:voice:<V>` (1-based voice).
    """
    raw = spec.strip()
    norm = _normalize_token(raw)

    # Explicit staff:N:voice:V or staff:N syntax
    m_sv = re.fullmatch(r"staff[:_]?(\d+)[:_]voice[:_]?(\d+)", norm)
    if m_sv:
        sid = m_sv.group(1)
        v_one_based = int(m_sv.group(2))
        if v_one_based < 1 or v_one_based > 4:
            raise ValueError(f"Numéro de voix invalide dans '{raw}' (attendu 1..4).")
        return f"staff{sid}_voice{v_one_based}", {(sid, v_one_based - 1)}

    m_s = re.fullmatch(r"staff[:_]?(\d+)", norm)
    if m_s:
        sid = m_s.group(1)
        targets = {t for t in voice_map.all_targets if t[0] == sid}
        if not targets:
            raise ValueError(f"Portée '{sid}' introuvable dans la partition.")
        return f"staff{sid}", targets

    canonical = _PRESET_ALIASES.get(norm, norm)
    if canonical in voice_map.presets:
        return canonical, set(voice_map.presets[canonical])

    # Fallback: match by part name substring
    for st in voice_map.staves:
        if norm and (
            norm in _normalize_token(st.part_name)
            or (st.short_name and norm == _normalize_token(st.short_name))
        ):
            return norm, {(st.staff_id, v) for v in st.voice_indices}

    available = ", ".join(sorted(voice_map.presets.keys()))
    raise ValueError(
        f"Voix ou groupe inconnu : '{raw}'. Options disponibles : {available}."
    )


def expand_target_list(targets_arg: str, voice_map: ScoreVoiceMap) -> List[Tuple[str, Set[VoiceTarget]]]:
    """Parse a comma-separated target string (or `all`) into ordered export entries."""
    parts = [p.strip() for p in targets_arg.split(",") if p.strip()]
    if not parts:
        parts = ["tutti"]

    expanded: List[Tuple[str, Set[VoiceTarget]]] = []
    seen_names: Set[str] = set()

    for part in parts:
        norm = _normalize_token(part)
        if _PRESET_ALIASES.get(norm) == "all":
            preferred_order = ["tutti", "soprano", "alto", "tenor", "basse", "femmes", "hommes"]
            for name in preferred_order:
                if name in voice_map.presets and name not in seen_names:
                    expanded.append((name, set(voice_map.presets[name])))
                    seen_names.add(name)
            if len(expanded) <= 1:
                # Fallback for non-SATB scores: export each staff
                for idx, st in enumerate(voice_map.staves, start=1):
                    sname = f"staff{idx}"
                    if sname not in seen_names:
                        expanded.append((sname, set(voice_map.presets[sname])))
                        seen_names.add(sname)
            continue

        name, voice_targets = resolve_target_spec(part, voice_map)
        if name not in seen_names:
            expanded.append((name, voice_targets))
            seen_names.add(name)

    return expanded


def filter_mscx_xml(xml_bytes: bytes, keep_targets: Set[VoiceTarget]) -> bytes:
    """Return modified `.mscx` XML bytes where every note outside `keep_targets` has `<play>0</play>`."""
    root = ET.fromstring(xml_bytes)
    score_el = root.find("Score")
    if score_el is None:
        raise ValueError("Balise <Score> introuvable dans le fichier .mscx.")

    for staff_el in score_el.findall("Staff"):
        sid = staff_el.attrib.get("id", "")
        for measure in staff_el.findall("Measure"):
            for v_idx, voice_el in enumerate(measure.findall("voice")):
                if (sid, v_idx) in keep_targets:
                    continue
                for note in voice_el.findall(".//Note"):
                    play_el = note.find("play")
                    if play_el is None:
                        play_el = ET.SubElement(note, "play")
                    play_el.text = "0"

    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def create_filtered_score_copy(
    src_path: str,
    dst_path: str,
    keep_targets: Set[VoiceTarget],
) -> None:
    """Create a temporary `.mscz` or `.mscx` copy with unselected voices muted via `<play>0</play>`."""
    if zipfile.is_zipfile(src_path):
        with zipfile.ZipFile(src_path, "r") as zin, zipfile.ZipFile(
            dst_path, "w", zipfile.ZIP_DEFLATED
        ) as zout:
            for item in zin.infolist():
                data = zin.read(item.filename)
                if item.filename.lower().endswith(".mscx"):
                    data = filter_mscx_xml(data, keep_targets)
                zout.writestr(item, data)
    else:
        with open(src_path, "rb") as f:
            xml_bytes = f.read()
        filtered = filter_mscx_xml(xml_bytes, keep_targets)
        with open(dst_path, "wb") as f:
            f.write(filtered)


def _run_musescore_export(
    mscore_cli: str,
    input_score: str,
    output_audio: str,
    bitrate: int = 192,
    sound_profile: Optional[str] = None,
) -> None:
    """Invoke MuseScore CLI to render `input_score` to `output_audio` (.mp3 or .wav)."""
    cmd: List[str] = [mscore_cli, "-o", output_audio]
    if output_audio.lower().endswith(".mp3") and bitrate > 0:
        cmd.extend(["-b", str(bitrate)])
    if sound_profile:
        cmd.extend(["--sound-profile", sound_profile])
    cmd.append(input_score)

    last_proc: Optional[subprocess.CompletedProcess[str]] = None
    for attempt in range(2):
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        last_proc = proc
        file_ok = os.path.isfile(output_audio) and os.path.getsize(output_audio) > 0
        if proc.returncode == 0 and file_ok:
            return
        # MuseScore 4 on macOS can occasionally crash on Qt/asio teardown (-11 / -6)
        # AFTER flushing the complete output audio file.
        if file_ok and proc.returncode in (-11, 139, -6, 134):
            return
        if attempt == 0 and not file_ok:
            continue

    assert last_proc is not None
    err_tail = (last_proc.stderr or last_proc.stdout or "").strip()[-400:]
    raise RuntimeError(
        f"Échec de l'export MuseScore CLI (code {last_proc.returncode}) : {err_tail}"
    )


def _mix_highlight_mp3(
    ffmpeg_cli: str,
    fg_wav: str,
    bg_wav: str,
    output_mp3: str,
    background_volume: float = 0.25,
    bitrate: int = 192,
) -> None:
    """Mix foreground WAV (100%) and attenuated background WAV into a single MP3."""
    vol = max(0.01, min(1.0, float(background_volume)))
    filter_expr = (
        f"[0:a]volume=1.0[fg];"
        f"[1:a]volume={vol:.4f}[bg];"
        f"[fg][bg]amix=inputs=2:duration=longest:normalize=0[out]"
    )
    cmd = [
        ffmpeg_cli,
        "-y",
        "-i",
        fg_wav,
        "-i",
        bg_wav,
        "-filter_complex",
        filter_expr,
        "-map",
        "[out]",
        "-b:a",
        f"{bitrate}k",
        output_mp3,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0 or not os.path.isfile(output_mp3):
        err_tail = (proc.stderr or proc.stdout or "").strip()[-400:]
        raise RuntimeError(
            f"Échec du mixage ffmpeg (code {proc.returncode}) : {err_tail}"
        )


def _safe_filename_stem(name: str) -> str:
    """Sanitize a score title/basename for use in output MP3 filenames."""
    cleaned = re.sub(r'[\\/:*?"<>|]+', "_", name).strip()
    return cleaned or "partition"


def export_score_audio(
    score_path: str,
    targets: str = "tutti",
    mode: str = "solo",
    output_dir: Optional[str] = None,
    background_volume: float = 0.25,
    bitrate: int = 192,
    sound_profile: Optional[str] = None,
    mscore_cli: Optional[str] = None,
    ffmpeg_cli: Optional[str] = None,
) -> Tuple[ScoreVoiceMap, List[ExportedFile]]:
    """Export one or more voice/group MP3 files from a MuseScore file without modifying it.

    Args:
        score_path: Path to the `.mscz` or `.mscx` file.
        targets: Comma-separated target names (`alto`, `soprano`, `femmes`, `hommes`, `tutti`, `all`, ...).
        mode: `"solo"`, `"highlight"` (target voice forward + others attenuated), or `"both"`.
        output_dir: Destination directory. Defaults to `<score_dir>/audio`.
        background_volume: Relative gain (0.05..0.8) for non-selected voices in `highlight` mode.
        bitrate: Output MP3 bitrate in kbps (default 192).
        sound_profile: Optional MuseScore sound profile (`"MuseSounds"` or `"MuseScore Basic"`).
        mscore_cli: Optional explicit path to MuseScore CLI.
        ffmpeg_cli: Optional explicit path to ffmpeg CLI.

    Returns:
        `(voice_map, list_of_exported_files)`
    """
    if not os.path.isfile(score_path):
        raise FileNotFoundError(f"Fichier partition introuvable : {score_path}")

    mode_norm = mode.strip().lower()
    if mode_norm not in ("solo", "highlight", "both"):
        raise ValueError("Paramètre `mode` invalide. Valeurs acceptées : 'solo', 'highlight', 'both'.")

    mscore_bin = mscore_cli or find_musescore_cli()
    if not mscore_bin:
        raise RuntimeError(
            "Exécutable MuseScore CLI introuvable. Installez MuseScore 4 ou définissez MUSESCORE_CLI_PATH."
        )

    ffmpeg_bin = ffmpeg_cli or find_ffmpeg_cli()
    if mode_norm in ("highlight", "both") and not ffmpeg_bin:
        raise RuntimeError(
            "Exécutable `ffmpeg` introuvable. Requis pour le mode `highlight` (voix en avant + voix atténuées)."
        )

    voice_map = inspect_score_voices(score_path)
    expanded_targets = expand_target_list(targets, voice_map)

    dest_dir = output_dir or os.path.join(os.path.dirname(os.path.abspath(score_path)), "audio")
    os.makedirs(dest_dir, exist_ok=True)

    stem = _safe_filename_stem(os.path.splitext(os.path.basename(score_path))[0])
    ext = os.path.splitext(score_path)[1] or ".mscz"
    exported: List[ExportedFile] = []

    with tempfile.TemporaryDirectory(prefix="musescore_mcp_audio_") as tmp_dir:
        # Cache rendered WAVs by frozenset(keep_targets) within this export call
        wav_cache: Dict[frozenset, str] = {}

        def _get_or_render_wav(keep: Set[VoiceTarget], label: str) -> str:
            key = frozenset(keep)
            if key in wav_cache:
                return wav_cache[key]
            wav_path = os.path.join(tmp_dir, f"{label}_{len(wav_cache)}.wav")
            if keep == voice_map.all_targets:
                _run_musescore_export(mscore_bin, score_path, wav_path, sound_profile=sound_profile)
            else:
                tmp_score = os.path.join(tmp_dir, f"{label}_{len(wav_cache)}{ext}")
                create_filtered_score_copy(score_path, tmp_score, keep)
                _run_musescore_export(mscore_bin, tmp_score, wav_path, sound_profile=sound_profile)
            wav_cache[key] = wav_path
            return wav_path

        for target_name, keep_targets in expanded_targets:
            is_tutti = (target_name == "tutti") or (keep_targets >= voice_map.all_targets)

            # Solo export (also used for tutti regardless of mode)
            if mode_norm in ("solo", "both") or is_tutti:
                out_mp3 = os.path.join(dest_dir, f"{stem} - {target_name}.mp3")
                if is_tutti:
                    _run_musescore_export(
                        mscore_bin,
                        score_path,
                        out_mp3,
                        bitrate=bitrate,
                        sound_profile=sound_profile,
                    )
                else:
                    tmp_score = os.path.join(tmp_dir, f"solo_{target_name}{ext}")
                    create_filtered_score_copy(score_path, tmp_score, keep_targets)
                    _run_musescore_export(
                        mscore_bin,
                        tmp_score,
                        out_mp3,
                        bitrate=bitrate,
                        sound_profile=sound_profile,
                    )
                exported.append(
                    ExportedFile(
                        target=target_name,
                        mode="tutti" if is_tutti else "solo",
                        path=out_mp3,
                        size_bytes=os.path.getsize(out_mp3),
                    )
                )

            # Highlight export (target at 100% + remaining voices attenuated)
            if mode_norm in ("highlight", "both") and not is_tutti:
                bg_targets = voice_map.all_targets - keep_targets
                if not bg_targets:
                    continue
                fg_wav = _get_or_render_wav(keep_targets, f"fg_{target_name}")
                bg_wav = _get_or_render_wav(bg_targets, f"bg_{target_name}")
                out_focus_mp3 = os.path.join(dest_dir, f"{stem} - {target_name} (focus).mp3")
                assert ffmpeg_bin is not None
                _mix_highlight_mp3(
                    ffmpeg_bin,
                    fg_wav,
                    bg_wav,
                    out_focus_mp3,
                    background_volume=background_volume,
                    bitrate=bitrate,
                )
                exported.append(
                    ExportedFile(
                        target=target_name,
                        mode="highlight",
                        path=out_focus_mp3,
                        size_bytes=os.path.getsize(out_focus_mp3),
                    )
                )

    return voice_map, exported
