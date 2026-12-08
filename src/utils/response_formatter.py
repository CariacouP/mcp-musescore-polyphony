import hashlib
import json
import logging
import os
from datetime import datetime, timezone
from typing import Dict, Any, Optional, List
from .score_memory import resolve_score_file_path

logger = logging.getLogger("ResponseFormatter")


def compute_score_hash(analysis: Dict[str, Any]) -> str:
    """Compute a deterministic short SHA-256 fingerprint of the live score content."""
    payload = {
        "numMeasures": analysis.get("numMeasures"),
        "staves": analysis.get("staves", []),
        "measures": analysis.get("measures", []),
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:12]


def build_score_metadata(analysis: Dict[str, Any]) -> str:
    """Build a concise metadata header for get_score and get_measures."""
    meta: List[str] = []

    file_name = analysis.get("scoreName") or analysis.get("title") or ""
    if file_name:
        meta.append(f"Fichier: {file_name}")

    file_path = resolve_score_file_path(analysis) or ""
    if file_path:
        meta.append(f"Chemin: {file_path}")
        if os.path.exists(file_path):
            try:
                mtime = datetime.fromtimestamp(os.path.getmtime(file_path), tz=timezone.utc).isoformat(timespec="seconds")
                meta.append(f"Modifié (disque): {mtime}")
            except OSError:
                pass

    dirty = analysis.get("dirty")
    if dirty is True:
        meta.append("Modifications non enregistrées: Oui")
    elif dirty is False:
        meta.append("Modifications non enregistrées: Non")
    else:
        meta.append("Modifications non enregistrées: Inconnu")

    read_ts = analysis.get("readTimestamp") or datetime.now(timezone.utc).isoformat(timespec="seconds")
    meta.append(f"Lecture: {read_ts}")
    meta.append(f"Hash: {compute_score_hash(analysis)}")

    if "numMeasures" in analysis:
        meta.append(f"Total Mesures: {analysis['numMeasures']}")

    num_staves = len(analysis.get("staves", []))
    if num_staves > 0:
        meta.append(f"Portées: {num_staves}")

    return " | ".join(meta) if meta else "Aucune métadonnée"


async def run_and_format_response(client: Any, action: str, params: Optional[Dict[str, Any]] = None) -> Any:
    """
    Executes a command and formats the response to save LLM tokens.
    Converts raw JSON selections and scores into concise LilyPond strings.
    """
    res = await client.send_command(action, params)

    if not isinstance(res, dict):
        return res

    # Handle wrapped WebSocket responses from the QML plugin
    is_success = res.get("status") == "success" or res.get("success") is True
    
    if is_success:
        # Extract the inner result payload to process
        if "result" in res and isinstance(res["result"], dict):
            res = res["result"]
            
        output = []

        # Include any text message from the server
        if "message" in res and res["message"]:
            # If message is a dictionary, ignore or serialize it differently, but usually it's a string
            if isinstance(res["message"], str):
                output.append(f"[Message] {res['message']}")
            else:
                output.append(f"[Message] Action successful")

        # Format currentSelection if present
        if "currentSelection" in res:
            from .lilypond_converter import json_to_lilypond
            sel = res["currentSelection"]
            lily_str = json_to_lilypond(sel)

            meta = []
            score_info = res.get("currentScore", {})
            if not isinstance(score_info, dict):
                score_info = {}

            if "startTick" in sel:
                tick = sel["startTick"]
                # Default math fallback
                measure_num = res.get("measure") or ((tick // 1920) + 1)
                beat_num = ((tick % 1920) // 480) + 1

                if "measures" in score_info and score_info["measures"]:
                    measures = sorted(score_info["measures"], key=lambda m: m.get("startTick", 0))
                    current_m = measures[0]
                    for m in measures:
                        if m.get("startTick", 0) > tick:
                            break
                        current_m = m
                    measure_num = current_m.get("measure", measure_num)
                    m_start = current_m.get("startTick", 0)
                    beat_num = (max(0, tick - m_start) // 480) + 1

                meta.append(f"Mesure: {measure_num}")
                meta.append(f"Temps: {beat_num}")

            if "startStaff" in sel:
                start_s = sel["startStaff"]
                end_s = sel.get("endStaff", start_s)
                staff_name = f"{start_s}-{end_s}" if start_s != end_s else str(start_s)

                if "staves" in score_info:
                    staves = score_info["staves"]
                    if 0 <= start_s < len(staves):
                        st_info = staves[start_s]
                        name = st_info.get("shortName") or st_info.get("name")
                        if name:
                            staff_name = name

                meta.append(f"Portée: {staff_name}")

            if "numMeasures" in score_info:
                meta.append(f"Total Mesures: {score_info['numMeasures']}")

            file_name = score_info.get("scoreName") or score_info.get("title")
            if file_name:
                meta.append(f"Fichier: {file_name}")

            meta_str = ", ".join(meta) if meta else "Aucune métadonnée"
            output.append(f"[Métadonnées] {meta_str}\n[Partition]\n{lily_str}")

        elif "analysis" in res:
            from .lilypond_converter import json_to_lilypond
            analysis = res["analysis"]
            lily_str = json_to_lilypond(analysis)
            meta_str = build_score_metadata(analysis)
            output.append(f"[Métadonnées] {meta_str}\n[Partition]\n{lily_str}")

        if output:
            return "\n\n".join(output)

    return res
