"""MCP tools for non-destructive voice-by-voice MP3 export from MuseScore 4."""

import asyncio
import os
from typing import Any, Dict, Optional, Tuple

from ..client import MuseScoreClient
from ..utils.audio_exporter import (
    export_score_audio,
    inspect_score_voices,
)
from ..utils.score_memory import resolve_score_file_path


async def _resolve_active_score_path(
    client: MuseScoreClient,
    score_path: Optional[str],
) -> Tuple[Optional[str], bool, Optional[str]]:
    """Resolve the `.mscz`/`.mscx` path on disk and check whether MuseScore has unsaved changes.

    Returns `(resolved_path, is_dirty, error_message)`.
    """
    if score_path:
        expanded = os.path.abspath(os.path.expanduser(score_path))
        if not os.path.isfile(expanded):
            return None, False, f"Fichier partition introuvable : {expanded}"
        return expanded, False, None

    try:
        response = await client.send_command("getScore")
    except Exception as exc:
        return None, False, f"Erreur de connexion à MuseScore : {exc}"

    if response.get("status") != "success" or "result" not in response or "analysis" not in response["result"]:
        err = response.get("message", response.get("error", "Erreur inconnue"))
        return None, False, f"Impossible de lire la partition ouverte dans MuseScore : {err}"

    score_data: Dict[str, Any] = response["result"]["analysis"]
    is_dirty = bool(score_data.get("dirty"))
    resolved = resolve_score_file_path(score_data)
    if not resolved:
        score_name = score_data.get("scoreName") or score_data.get("title") or "inconnue"
        return (
            None,
            is_dirty,
            f"Impossible de localiser le fichier `.mscz` de '{score_name}' sur le disque. "
            "Sauvegardez la partition dans MuseScore ou passez `score_path` explicitement.",
        )

    return resolved, is_dirty, None


def setup_audio_export_tools(mcp: Any, client: MuseScoreClient) -> None:
    """Register non-destructive MP3 voice export tools on the MCP server."""

    @mcp.tool()
    async def list_exportable_voices(score_path: Optional[str] = None) -> str:
        """Inspect the active (or specified) MuseScore file and list its exportable voice presets.

        Args:
            score_path: Optional path to a `.mscz`/`.mscx` file. Uses the open MuseScore score if omitted.
        """
        resolved, is_dirty, err = await _resolve_active_score_path(client, score_path)
        if err or not resolved:
            return err or "Erreur lors de la localisation de la partition."

        try:
            voice_map = await asyncio.to_thread(inspect_score_voices, resolved)
        except Exception as exc:
            return f"Erreur lors de l'analyse de la partition : {exc}"

        lines = [
            f"Partition : {resolved}",
            f"Disposition détectée : {voice_map.layout}",
            "",
            "Portées et voix :",
        ]
        for st in voice_map.staves:
            voices_str = ", ".join(f"Voix {v + 1}" for v in st.voice_indices)
            lines.append(f"- Staff {st.staff_id} ({st.part_name}) : {voices_str}")

        lines.append("")
        lines.append("Préréglages disponibles :")
        for name in sorted(voice_map.presets.keys()):
            targets_str = ", ".join(
                f"staff{sid}:v{v + 1}" for sid, v in sorted(voice_map.presets[name])
            )
            lines.append(f"- {name} -> {targets_str}")

        if is_dirty:
            lines.append("")
            lines.append(
                "⚠️ La partition ouverte contient des modifications non sauvegardées. "
                "Sauvegardez dans MuseScore avant d'exporter l'audio."
            )

        return "\n".join(lines)

    @mcp.tool()
    async def export_voice_audio(
        targets: str = "tutti",
        mode: str = "solo",
        background_volume: float = 0.25,
        output_dir: Optional[str] = None,
        score_path: Optional[str] = None,
        bitrate: int = 192,
        sound_profile: Optional[str] = None,
    ) -> str:
        """Export voice-by-voice or group MP3 recordings from MuseScore without modifying the score.

        Works on both 2-staff short scores (SATB rapproché with Voice 1/2 per staff)
        and 4-staff open scores. Exports to a dedicated `audio/` subfolder next to the `.mscz` by default.

        Args:
            targets: Voice(s) or group(s) to export, comma-separated.
                     Examples: "alto", "soprano,alto", "femmes", "hommes", "tutti", "all", "staff:1:voice:2".
            mode: "solo" (isolated voice), "highlight" (target voice at 100% + other voices attenuated),
                  or "both" (generates both solo and highlight MP3s).
            background_volume: Relative volume (0.05 to 0.8) for other voices in "highlight" mode (default 0.25).
            output_dir: Optional output directory. Defaults to `<score_folder>/audio`.
            score_path: Optional path to a `.mscz`/`.mscx` file. Uses the open MuseScore score if omitted.
            bitrate: MP3 bitrate in kbps (default 192).
            sound_profile: Optional MuseScore sound profile ("MuseSounds" or "MuseScore Basic").
        """
        resolved, is_dirty, err = await _resolve_active_score_path(client, score_path)
        if err or not resolved:
            return err or "Erreur lors de la localisation de la partition."

        try:
            voice_map, exported = await asyncio.to_thread(
                export_score_audio,
                score_path=resolved,
                targets=targets,
                mode=mode,
                output_dir=output_dir,
                background_volume=background_volume,
                bitrate=bitrate,
                sound_profile=sound_profile,
            )
        except Exception as exc:
            return f"Erreur lors de l'export audio : {exc}"

        lines = [
            f"Export MP3 terminé ({len(exported)} fichier(s)) — disposition : {voice_map.layout}",
        ]
        for item in exported:
            size_kb = item.size_bytes / 1024.0
            lines.append(f"- [{item.mode}] {item.target} : {item.path} ({size_kb:.1f} Ko)")

        if is_dirty:
            lines.append("")
            lines.append(
                "⚠️ Attention : la partition ouverte dans MuseScore avait des modifications non sauvegardées. "
                "L'export reflète la dernière version enregistrée sur disque."
            )

        return "\n".join(lines)
