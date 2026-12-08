"""MCP tools for reading and updating per-score Markdown memory (<score>.memory.md)."""

from datetime import datetime, timezone
import json
import os
from typing import Any, Dict, List, Optional, Tuple, Union

from ..client import MuseScoreClient
from ..utils.response_formatter import compute_score_hash
from ..utils.score_memory import (
    AcceptedLicence,
    PassLogEntry,
    ScoreMemory,
    TonalityEntry,
    get_memory_file_path,
    load_score_memory,
    render_memory_markdown,
    resolve_score_file_path,
    save_score_memory,
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _today_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


async def _fetch_live_score(client: MuseScoreClient) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """Fetch live score analysis from MuseScore and return `(score_data, error_msg)`."""
    response = await client.send_command("getScore")
    if response.get("status") != "success" or "result" not in response or "analysis" not in response["result"]:
        err = response.get("message", response.get("error", "Unknown error"))
        return None, f"Error retrieving score: {err}"
    return response["result"]["analysis"], None


def _ensure_memory(score_data: Dict[str, Any]) -> Tuple[Optional[str], Optional[str], Optional[ScoreMemory], Optional[str]]:
    """Load existing memory or initialize a new ScoreMemory for the live score.

    Returns `(score_file_path, memory_file_path, memory, error_msg)`.
    """
    file_path = resolve_score_file_path(score_data) or ""
    mem_path = get_memory_file_path(file_path)
    if not mem_path:
        score_name = score_data.get("scoreName") or score_data.get("title") or "inconnue"
        return None, None, None, (
            f"Impossible de localiser la partition `{score_name}` sur le disque "
            "(filePath vide dans MuseScore et aucun fichier .mscz correspondant trouvé dans les dossiers configurés)."
        )

    _, existing = load_score_memory(file_path)
    memory = existing if existing is not None else ScoreMemory()

    if not memory.title:
        memory.title = score_data.get("title") or score_data.get("scoreName") or os.path.splitext(os.path.basename(file_path))[0]
    memory.score_file = os.path.basename(file_path)
    return file_path, mem_path, memory, None


def setup_memory_tools(mcp: Any, client: MuseScoreClient) -> None:
    """Register per-score Markdown memory tools on the MCP server."""

    @mcp.tool()
    async def read_score_memory() -> str:
        """Read the persistent `<score>.memory.md` file associated with the active MuseScore file.

        Returns the saved tonalities, accepted licences, composer notes, review pass journal,
        and whether the score hash has changed since the last pass.
        """
        score_data, err = await _fetch_live_score(client)
        if err or score_data is None:
            return err or "Error retrieving score."

        file_path = resolve_score_file_path(score_data) or ""
        mem_path = get_memory_file_path(file_path)
        if not mem_path:
            score_name = score_data.get("scoreName") or score_data.get("title") or "inconnue"
            return (
                f"Aucune mémoire disponible : impossible de localiser `{score_name}` sur le disque "
                "(filePath vide dans MuseScore ; configurez `MUSESCORE_SCORES_DIR` dans `.env`)."
            )

        current_hash = compute_score_hash(score_data)
        _, memory = load_score_memory(file_path)
        if memory is None:
            return (
                f"Aucun fichier mémoire trouvé pour cette partition.\n"
                f"- Chemin cible : `{mem_path}`\n"
                f"- Hash actuel : `{current_hash}`\n"
                f"Utilisez `accept_harmony_licence`, `save_score_tonalities` ou `log_review_pass` pour le créer."
            )

        sync_status = (
            "Identique à la dernière passe"
            if memory.last_hash and memory.last_hash == current_hash
            else f"Modifiée depuis la dernière passe (mémoire: `{memory.last_hash or 'inconnu'}` → actuel: `{current_hash}`)"
        )
        header = (
            f"> **Fichier mémoire :** `{mem_path}`\n"
            f"> **État de la partition :** {sync_status}\n\n"
        )
        return header + render_memory_markdown(memory)

    @mcp.tool()
    async def accept_harmony_licence(
        measure: int,
        rule: str,
        justification: str,
        beat: Optional[str] = None,
        voices: Optional[str] = None,
    ) -> str:
        """Record an accepted harmony licence/exception in `<score>.memory.md`.

        Future calls to `check_harmony_rules` will automatically filter matching violations
        into the assumed-licences section instead of re-reporting them as errors.

        Args:
            measure: 1-based measure number where the licence applies.
            rule: Rule label or keyword (e.g. 'Parallel 5th', 'Direct 5th', 'Doubled third', 'quinte directe').
            justification: Composer's musical justification (e.g. 'Intention mélodique assumée').
            beat: Optional beat number (e.g. '1', '2.5'). Leave empty to match any beat in the measure.
            voices: Optional voices involved (e.g. 'Soprano, Basse' or 'A, T'). Leave empty to match any voices.
        """
        score_data, err = await _fetch_live_score(client)
        if err or score_data is None:
            return err or "Error retrieving score."

        file_path, mem_path, memory, mem_err = _ensure_memory(score_data)
        if mem_err or memory is None or mem_path is None or file_path is None:
            return mem_err or "Memory error."

        beat_clean = (beat or "").strip()
        voices_clean = (voices or "").strip()
        rule_clean = rule.strip()
        justif_clean = justification.strip()
        today = _today_iso()

        if not rule_clean:
            return "Erreur : le paramètre `rule` ne peut pas être vide."

        updated = False
        for lic in memory.accepted_licences:
            if (
                lic.measure == measure
                and lic.beat.strip() == beat_clean
                and lic.voices.strip().lower() == voices_clean.lower()
                and lic.rule.strip().lower() == rule_clean.lower()
            ):
                lic.justification = justif_clean
                lic.date = today
                updated = True
                break

        if not updated:
            memory.accepted_licences.append(
                AcceptedLicence(
                    measure=measure,
                    beat=beat_clean,
                    voices=voices_clean,
                    rule=rule_clean,
                    justification=justif_clean,
                    date=today,
                )
            )

        memory.last_updated = _now_iso()
        memory.last_hash = compute_score_hash(score_data)
        saved_path = save_score_memory(file_path, memory)
        action_word = "mise à jour" if updated else "enregistrée"
        return (
            f"✅ Licence {action_word} dans `{saved_path}` : "
            f"Mesure {measure} ({rule_clean}) — {justif_clean}"
        )

    @mcp.tool()
    async def remove_harmony_licence(
        measure: int,
        rule: str,
        beat: Optional[str] = None,
    ) -> str:
        """Remove a previously accepted harmony licence from `<score>.memory.md`.

        Args:
            measure: 1-based measure number.
            rule: Rule label or keyword to match (case-insensitive substring).
            beat: Optional beat to narrow removal.
        """
        score_data, err = await _fetch_live_score(client)
        if err or score_data is None:
            return err or "Error retrieving score."

        file_path = resolve_score_file_path(score_data) or ""
        mem_path, memory = load_score_memory(file_path)
        if not mem_path or memory is None:
            return "Aucun fichier mémoire existant pour cette partition."

        rule_low = rule.strip().lower()
        beat_clean = (beat or "").strip()
        kept: List[AcceptedLicence] = []
        removed_count = 0

        for lic in memory.accepted_licences:
            matches = (
                lic.measure == measure
                and rule_low in lic.rule.strip().lower()
                and (not beat_clean or lic.beat.strip() == beat_clean)
            )
            if matches:
                removed_count += 1
            else:
                kept.append(lic)

        if removed_count == 0:
            return f"Aucune licence correspondante trouvée à la mesure {measure} pour '{rule}'."

        memory.accepted_licences = kept
        memory.last_updated = _now_iso()
        memory.last_hash = compute_score_hash(score_data)
        saved_path = save_score_memory(file_path, memory)
        return f"✅ {removed_count} licence(s) supprimée(s) dans `{saved_path}`."

    @mcp.tool()
    async def save_score_tonalities(keys: Union[List[Dict[str, Any]], str]) -> str:
        """Save the validated tonality / modulation map into `<score>.memory.md`.

        `check_harmony_rules` will reuse this map automatically when `key` and `keys` are omitted.

        Args:
            keys: JSON array (or stringified JSON) of objects:
                  `[{"measure": 1, "key": "Eb", "note": "Exposition"}, {"measure": 20, "key": "Gm"}]`.
        """
        score_data, err = await _fetch_live_score(client)
        if err or score_data is None:
            return err or "Error retrieving score."

        raw_list: Any = keys
        if isinstance(keys, str):
            try:
                raw_list = json.loads(keys)
            except Exception as e:
                return f"Erreur de parsing JSON pour `keys` : {e}"

        if not isinstance(raw_list, list):
            return "Erreur : `keys` doit être une liste d'objets {measure, key, note?}."

        entries: List[TonalityEntry] = []
        for item in raw_list:
            if not isinstance(item, dict) or "measure" not in item or "key" not in item:
                continue
            try:
                m_num = int(item["measure"])
            except (TypeError, ValueError):
                continue
            key_str = str(item["key"]).strip()
            note_str = str(item.get("note", "")).strip()
            if key_str:
                entries.append(TonalityEntry(measure=m_num, key=key_str, note=note_str))

        if not entries:
            return "Erreur : aucune entrée de tonalité valide trouvée."

        file_path, mem_path, memory, mem_err = _ensure_memory(score_data)
        if mem_err or memory is None or mem_path is None or file_path is None:
            return mem_err or "Memory error."

        entries.sort(key=lambda t: t.measure)
        memory.tonalities = entries
        memory.last_updated = _now_iso()
        memory.last_hash = compute_score_hash(score_data)
        saved_path = save_score_memory(file_path, memory)
        summary = ", ".join(f"M{e.measure}={e.key}" for e in entries)
        return f"✅ Tonalités enregistrées dans `{saved_path}` : {summary}"

    @mcp.tool()
    async def log_review_pass(
        measures: str,
        summary: str,
        notes: Optional[str] = None,
    ) -> str:
        """Append a completed review pass (and optional composer note) to `<score>.memory.md`.

        Call this at the end of a review pass so future sessions know which measures
        were already checked and at which score hash.

        Args:
            measures: Measure range reviewed (e.g. '1-16', '20-24', 'Complète').
            summary: Concise summary of findings, fixes applied, or validated state.
            notes: Optional composer note or artistic intention to append to section 3.
        """
        score_data, err = await _fetch_live_score(client)
        if err or score_data is None:
            return err or "Error retrieving score."

        file_path, mem_path, memory, mem_err = _ensure_memory(score_data)
        if mem_err or memory is None or mem_path is None or file_path is None:
            return mem_err or "Memory error."

        current_hash = compute_score_hash(score_data)
        memory.passes.append(
            PassLogEntry(
                date=_today_iso(),
                measures=measures.strip() or "?",
                score_hash=current_hash,
                summary=summary.strip(),
            )
        )

        if notes and notes.strip():
            note_text = notes.strip()
            if note_text not in memory.notes:
                memory.notes.append(note_text)

        memory.last_updated = _now_iso()
        memory.last_hash = current_hash
        saved_path = save_score_memory(file_path, memory)
        return f"✅ Passe enregistrée dans `{saved_path}` (mesures {measures}, hash `{current_hash}`)."
