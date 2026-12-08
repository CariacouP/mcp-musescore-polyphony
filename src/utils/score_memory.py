"""Persistent per-score Markdown memory (<score>.memory.md) for MuseScore MCP."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
import os
import re
import unicodedata
from typing import Any, Dict, List, Optional, Tuple


DEFAULT_SCORE_SEARCH_ROOTS: List[str] = [
    os.path.expanduser("~/Documents/MuseScore4/Scores"),
    os.path.expanduser("~/Documents/MuseScore3/Scores"),
]

_REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def _read_dotenv_var(var_name: str, dotenv_path: Optional[str] = None) -> str:
    """Read a single KEY=VALUE entry from a local gitignored `.env` file without external deps."""
    path = dotenv_path or os.path.join(_REPO_ROOT, ".env")
    if not os.path.isfile(path):
        return ""
    try:
        with open(path, "r", encoding="utf-8") as f:
            for raw in f:
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                if k.strip() == var_name:
                    return v.strip().strip('"').strip("'")
    except OSError:
        return ""
    return ""


@dataclass
class TonalityEntry:
    measure: int
    key: str
    note: str = ""


@dataclass
class AcceptedLicence:
    measure: int
    rule: str
    justification: str
    beat: str = ""
    voices: str = ""
    date: str = ""


@dataclass
class PassLogEntry:
    date: str
    measures: str
    score_hash: str
    summary: str


@dataclass
class ScoreMemory:
    title: str = ""
    score_file: str = ""
    last_updated: str = ""
    last_hash: str = ""
    tonalities: List[TonalityEntry] = field(default_factory=list)
    accepted_licences: List[AcceptedLicence] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)
    passes: List[PassLogEntry] = field(default_factory=list)


_VOICE_ALIASES: Dict[str, List[str]] = {
    "s": ["soprano", "s"],
    "soprano": ["soprano", "s"],
    "a": ["alto", "a"],
    "alto": ["alto", "a"],
    "t": ["ténor", "tenor", "t"],
    "tenor": ["ténor", "tenor", "t"],
    "ténor": ["ténor", "tenor", "t"],
    "b": ["basse", "bass", "b"],
    "bass": ["basse", "bass", "b"],
    "basse": ["basse", "bass", "b"],
}

_RULE_SYNONYMS: Dict[str, List[str]] = {
    "quinte parallèle": ["parallel 5th"],
    "quintes parallèles": ["parallel 5th"],
    "quinte parallele": ["parallel 5th"],
    "quintes paralleles": ["parallel 5th"],
    "octave parallèle": ["parallel 8ve"],
    "octaves parallèles": ["parallel 8ve"],
    "octave parallele": ["parallel 8ve"],
    "octaves paralleles": ["parallel 8ve"],
    "unisson parallèle": ["parallel unison"],
    "unissons parallèles": ["parallel unison"],
    "quinte directe": ["direct 5th"],
    "quintes directes": ["direct 5th"],
    "octave directe": ["direct 8ve"],
    "octaves directes": ["direct 8ve"],
    "unisson direct": ["direct unison"],
    "croisement": ["voice crossing"],
    "croisement de voix": ["voice crossing"],
    "espacement": ["spacing > 1 octave"],
    "ambitus": ["out of ambitus"],
    "sensible": ["sensible", "leading tone"],
    "doublure sensible": ["doubled leading tone"],
    "tierce doublée": ["doubled third"],
    "tierce doublee": ["doubled third"],
    "accord vide": ["empty chord"],
    "sixte et quarte": ["6/4 chord"],
    "quarte et sixte": ["6/4 chord"],
    "6/4": ["6/4 chord"],
    "fausse relation": ["false chromatic relation"],
    "seconde augmentée": ["augmented interval"],
    "seconde augmentee": ["augmented interval"],
    "intervalle augmenté": ["augmented interval"],
    "quarte diminuée": ["diminished 4th"],
    "quinte diminuée": ["diminished 5th"],
    "septième diminuée": ["diminished 7th"],
    "ergonomie": ["ergonomie", "wide leap", "angular melodic contour"],
}


def _normalize_name(name: str) -> str:
    """Normalize a filename stem for macOS NFD/NFC-safe, case-insensitive comparison."""
    return unicodedata.normalize("NFC", name).strip().casefold()


def get_score_search_roots(custom_roots: Optional[List[str]] = None) -> List[str]:
    """Return ordered directories to search when MuseScore omits `filePath`.

    Reads `MUSESCORE_SCORES_DIR` from the environment or local `.env` file, then falls back
    to standard MuseScore default folders.
    """
    if custom_roots is not None:
        return [os.path.expanduser(p) for p in custom_roots if p]
    env_val = os.environ.get("MUSESCORE_SCORES_DIR", "").strip() or _read_dotenv_var("MUSESCORE_SCORES_DIR")
    roots: List[str] = []
    if env_val:
        roots.extend(os.path.expanduser(p.strip()) for p in env_val.split(os.pathsep) if p.strip())
    for default_root in DEFAULT_SCORE_SEARCH_ROOTS:
        if default_root not in roots:
            roots.append(default_root)
    return roots


def resolve_score_file_path(
    score_data: Dict[str, Any],
    search_roots: Optional[List[str]] = None,
) -> Optional[str]:
    """Resolve the on-disk `.mscz`/`.mscx` path for a live MuseScore payload.

    1. Uses `score_data['filePath']` when present.
    2. Otherwise searches `search_roots` recursively for `<scoreName>.mscz` (or `.mscx`),
       handling macOS NFD/NFC Unicode normalization and picking the most recently modified match.
    """
    raw_path = (score_data.get("filePath") or "").strip()
    if raw_path:
        return raw_path

    candidate_name = (score_data.get("scoreName") or score_data.get("title") or "").strip()
    if not candidate_name:
        return None

    target_stem = _normalize_name(os.path.splitext(candidate_name)[0])
    if not target_stem:
        return None

    matches: List[Tuple[float, str]] = []
    for root in get_score_search_roots(search_roots):
        if not os.path.isdir(root):
            continue
        for dirpath, _, filenames in os.walk(root):
            for fname in filenames:
                stem, ext = os.path.splitext(fname)
                if ext.lower() not in (".mscz", ".mscx"):
                    continue
                if _normalize_name(stem) == target_stem:
                    full_path = os.path.join(dirpath, fname)
                    try:
                        mtime = os.path.getmtime(full_path)
                    except OSError:
                        mtime = 0.0
                    matches.append((mtime, full_path))
        if matches:
            break

    if not matches:
        return None
    matches.sort(key=lambda item: item[0], reverse=True)
    return matches[0][1]


def get_memory_file_path(score_file_path: str) -> Optional[str]:
    """Resolve `<stem>.memory.md` next to the given MuseScore file path."""
    if not score_file_path or not isinstance(score_file_path, str):
        return None
    cleaned = score_file_path.strip()
    if not cleaned:
        return None
    stem, _ = os.path.splitext(cleaned)
    if not stem:
        return None
    return f"{stem}.memory.md"


def _escape_cell(value: str) -> str:
    """Escape pipe characters and newlines for safe Markdown table rendering."""
    return str(value or "").replace("|", "/").replace("\n", " ").strip()


def _parse_table_rows(lines: List[str]) -> List[List[str]]:
    """Extract data rows from a Markdown table, skipping header and separator rows."""
    rows: List[List[str]] = []
    table_lines = [ln.strip() for ln in lines if ln.strip().startswith("|") and ln.strip().endswith("|")]
    if len(table_lines) < 3:
        return rows
    for raw in table_lines[2:]:
        cells = [c.strip() for c in raw.strip("|").split("|")]
        if any(cells):
            rows.append(cells)
    return rows


def parse_memory_markdown(content: str) -> ScoreMemory:
    """Parse a `<score>.memory.md` document into a structured ScoreMemory object."""
    memory = ScoreMemory()
    if not content:
        return memory

    lines = content.splitlines()
    current_section: Optional[str] = None
    section_lines: Dict[str, List[str]] = {
        "tonalities": [],
        "licences": [],
        "notes": [],
        "passes": [],
    }

    for line in lines:
        stripped = line.strip()
        if stripped.startswith("# "):
            title_match = re.match(r"^#\s+Mémoire de partition\s*[—-]\s*(.+)$", stripped)
            if title_match:
                memory.title = title_match.group(1).strip()
            else:
                memory.title = stripped[2:].strip()
            continue

        if stripped.startswith("## "):
            lower = stripped.lower()
            if "tonalit" in lower or "modulation" in lower:
                current_section = "tonalities"
            elif "licence" in lower or "faute" in lower:
                current_section = "licences"
            elif "note" in lower or "intention" in lower:
                current_section = "notes"
            elif "journal" in lower or "passe" in lower:
                current_section = "passes"
            else:
                current_section = None
            continue

        if current_section is None:
            m_file = re.match(r"^-\s+\*\*Partition\s*:\*\*\s*(.+)$", stripped)
            if m_file:
                memory.score_file = m_file.group(1).strip().strip("`")
                continue
            m_upd = re.match(r"^-\s+\*\*Dernière mise à jour\s*:\*\*\s*(.+)$", stripped)
            if m_upd:
                memory.last_updated = m_upd.group(1).strip().strip("`")
                continue
            m_hash = re.match(r"^-\s+\*\*Dernier hash\s*:\*\*\s*(.+)$", stripped)
            if m_hash:
                memory.last_hash = m_hash.group(1).strip().strip("`")
                continue
        else:
            section_lines[current_section].append(line)

    # Parse tonalities table: | Mesure | Tonalité | Note |
    for cells in _parse_table_rows(section_lines["tonalities"]):
        if len(cells) >= 2:
            m_digits = re.search(r"\d+", cells[0])
            if not m_digits:
                continue
            measure_num = int(m_digits.group(0))
            key_val = cells[1].strip()
            note_val = cells[2].strip() if len(cells) >= 3 else ""
            if key_val:
                memory.tonalities.append(TonalityEntry(measure=measure_num, key=key_val, note=note_val))
    memory.tonalities.sort(key=lambda t: t.measure)

    # Parse accepted licences table: | Mesure | Temps | Voix | Règle | Justification | Date |
    for cells in _parse_table_rows(section_lines["licences"]):
        if len(cells) >= 5:
            m_digits = re.search(r"\d+", cells[0])
            if not m_digits:
                continue
            measure_num = int(m_digits.group(0))
            beat_val = "" if cells[1] in ("-", "*") else cells[1]
            voices_val = "" if cells[2] in ("-", "*") else cells[2]
            rule_val = cells[3]
            justif_val = cells[4]
            date_val = cells[5] if len(cells) >= 6 else ""
            if rule_val:
                memory.accepted_licences.append(
                    AcceptedLicence(
                        measure=measure_num,
                        beat=beat_val,
                        voices=voices_val,
                        rule=rule_val,
                        justification=justif_val,
                        date=date_val,
                    )
                )

    # Parse free notes
    for line in section_lines["notes"]:
        s = line.strip()
        if not s or s == "_Aucune note enregistrée._":
            continue
        if s.startswith("- "):
            memory.notes.append(s[2:].strip())
        else:
            memory.notes.append(s)

    # Parse passes table: | Date | Mesures | Hash | Résumé |
    for cells in _parse_table_rows(section_lines["passes"]):
        if len(cells) >= 4:
            memory.passes.append(
                PassLogEntry(
                    date=cells[0],
                    measures=cells[1],
                    score_hash=cells[2].strip("`"),
                    summary=cells[3],
                )
            )

    return memory


def render_memory_markdown(memory: ScoreMemory) -> str:
    """Serialize a ScoreMemory object into clean, human-readable Markdown."""
    title = memory.title or memory.score_file or "Sans titre"
    lines: List[str] = [
        f"# Mémoire de partition — {title}",
        "",
        f"- **Partition :** `{memory.score_file or 'Inconnu'}`",
        f"- **Dernière mise à jour :** {memory.last_updated or datetime.now(timezone.utc).isoformat(timespec='seconds')}",
        f"- **Dernier hash :** `{memory.last_hash or 'inconnu'}`",
        "",
        "## 1. Tonalités & Modulations",
        "",
    ]

    if memory.tonalities:
        lines.append("| Mesure | Tonalité | Note |")
        lines.append("|---|---|---|")
        for t in sorted(memory.tonalities, key=lambda x: x.measure):
            lines.append(f"| {t.measure} | {_escape_cell(t.key)} | {_escape_cell(t.note)} |")
    else:
        lines.append("_Aucune tonalité enregistrée._")

    lines.extend(["", "## 2. Fautes & Licences assumées", ""])
    if memory.accepted_licences:
        lines.append("| Mesure | Temps | Voix | Règle | Justification | Date |")
        lines.append("|---|---|---|---|---|---|")
        for lic in sorted(memory.accepted_licences, key=lambda x: (x.measure, x.beat, x.rule.lower())):
            beat_disp = _escape_cell(lic.beat) or "-"
            voices_disp = _escape_cell(lic.voices) or "-"
            lines.append(
                f"| {lic.measure} | {beat_disp} | {voices_disp} | "
                f"{_escape_cell(lic.rule)} | {_escape_cell(lic.justification)} | {_escape_cell(lic.date)} |"
            )
    else:
        lines.append("_Aucune licence assumée enregistrée._")

    lines.extend(["", "## 3. Notes & Intentions artistiques", ""])
    if memory.notes:
        for note in memory.notes:
            lines.append(f"- {note}")
    else:
        lines.append("_Aucune note enregistrée._")

    lines.extend(["", "## 4. Journal des passes", ""])
    if memory.passes:
        lines.append("| Date | Mesures | Hash | Résumé |")
        lines.append("|---|---|---|---|")
        for p in memory.passes:
            lines.append(
                f"| {_escape_cell(p.date)} | {_escape_cell(p.measures)} | "
                f"`{_escape_cell(p.score_hash)}` | {_escape_cell(p.summary)} |"
            )
    else:
        lines.append("_Aucune passe enregistrée._")

    lines.append("")
    return "\n".join(lines)


def load_score_memory(score_file_path: str) -> Tuple[Optional[str], Optional[ScoreMemory]]:
    """Load `<score>.memory.md` if it exists. Returns `(memory_path, memory_or_none)`."""
    mem_path = get_memory_file_path(score_file_path)
    if not mem_path:
        return None, None
    if not os.path.exists(mem_path):
        return mem_path, None
    try:
        with open(mem_path, "r", encoding="utf-8") as f:
            content = f.read()
        return mem_path, parse_memory_markdown(content)
    except OSError:
        return mem_path, None


def save_score_memory(score_file_path: str, memory: ScoreMemory) -> str:
    """Write `<score>.memory.md` next to the score file and return its path."""
    mem_path = get_memory_file_path(score_file_path)
    if not mem_path:
        raise ValueError("Cannot determine memory file path: score has no filePath on disk.")
    parent_dir = os.path.dirname(mem_path)
    if parent_dir and not os.path.exists(parent_dir):
        os.makedirs(parent_dir, exist_ok=True)
    rendered = render_memory_markdown(memory)
    with open(mem_path, "w", encoding="utf-8") as f:
        f.write(rendered)
    return mem_path


def _normalize_beat(beat: str) -> str:
    """Normalize beat string ('1.0' -> '1', '2.50' -> '2.5')."""
    raw = beat.strip()
    if not raw or raw in ("-", "*"):
        return ""
    try:
        val = float(raw.replace(",", "."))
        if val.is_integer():
            return str(int(val))
        return f"{val:g}"
    except ValueError:
        return raw


def _rule_matches(rule_pattern: str, error_line_lower: str) -> bool:
    """Check whether a licence rule string (English or French) matches an error line."""
    pat = rule_pattern.strip().lower()
    if not pat:
        return False
    if pat in error_line_lower:
        return True
    for fr_key, en_targets in _RULE_SYNONYMS.items():
        if fr_key in pat:
            if any(t in error_line_lower for t in en_targets):
                return True
    return False


def _voices_match(voices_spec: str, error_line_lower: str) -> bool:
    """Check whether all voice tokens specified in the licence appear in the error line."""
    raw = voices_spec.strip()
    if not raw or raw in ("-", "*"):
        return True
    tokens = [tok.strip().lower() for tok in re.split(r"[,/&+]+|\s+", raw) if tok.strip()]
    if not tokens:
        return True
    for tok in tokens:
        aliases = _VOICE_ALIASES.get(tok, [tok])
        if not any(re.search(rf"\b{re.escape(alias)}\b", error_line_lower) for alias in aliases):
            return False
    return True


def _beat_matches(beat_spec: str, error_line_lower: str) -> bool:
    """Check whether an optional beat specification matches `(temps X...)` in the error line."""
    norm = _normalize_beat(beat_spec)
    if not norm:
        return True
    m = re.search(r"\(temps\s+([0-9]+(?:[.,][0-9]+)?)", error_line_lower)
    if not m:
        return False
    err_beat = _normalize_beat(m.group(1))
    return err_beat == norm


def match_accepted_licence(
    error_line: str,
    error_measure: int,
    licences: List[AcceptedLicence],
) -> Optional[AcceptedLicence]:
    """Return the first matching AcceptedLicence for a given harmony error line, or None."""
    if not licences:
        return None
    err_lower = error_line.lower()
    for lic in licences:
        if lic.measure != error_measure:
            continue
        if not _beat_matches(lic.beat, err_lower):
            continue
        if not _voices_match(lic.voices, err_lower):
            continue
        if _rule_matches(lic.rule, err_lower):
            return lic
    return None


def filter_errors_with_memory(
    errors: List[Tuple[str, int]],
    licences: List[AcceptedLicence],
) -> Tuple[List[str], List[Tuple[str, AcceptedLicence]]]:
    """Split `(error_line, measure)` items into active errors and memory-assumed licences."""
    active: List[str] = []
    assumed: List[Tuple[str, AcceptedLicence]] = []
    for err_line, m_num in errors:
        matched = match_accepted_licence(err_line, m_num, licences)
        if matched is not None:
            assumed.append((err_line, matched))
        else:
            active.append(err_line)
    return active, assumed
