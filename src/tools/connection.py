"""Connection and utility tools for MuseScore MCP."""

from typing import Any, Dict, Optional
from ..client import MuseScoreClient
from ..utils.response_formatter import run_and_format_response
from ..utils.measure_formatter import format_measures_table


def setup_connection_tools(mcp: Any, client: MuseScoreClient) -> None:
    """Setup connection and utility tools."""
    
    @mcp.tool()
    async def connect_to_musescore() -> Dict[str, bool]:
        """Connect to the MuseScore WebSocket API."""
        result = await client.connect()
        return {"success": result}

    @mcp.tool()
    async def ping_musescore() -> Any:
        """Ping the MuseScore WebSocket API to check connection."""
        return await run_and_format_response(client, "ping")

    @mcp.tool()
    async def get_score() -> Any:
        """Get information about the current score."""
        return await run_and_format_response(client, "getScore")

    @mcp.tool()
    async def get_measures(start_measure: int = 1, end_measure: Optional[int] = None) -> str:
        """Read a structured measure-by-measure table directly from MuseScore segments.

        Returns exact beats, durations, real accidentals (from TPC), and voice columns (S, A, T, B)
        along with live file metadata (filename, path, hash, unsaved status).

        Args:
            start_measure: 1-based first measure to display (default: 1).
            end_measure: Optional 1-based last measure to display (defaults to end of score).
        """
        response = await client.send_command("getScore")
        if response.get("status") != "success" or "result" not in response or "analysis" not in response["result"]:
            return f"Error retrieving score: {response.get('message', response.get('error', 'Unknown error'))}"

        score_data = response["result"]["analysis"]
        return format_measures_table(score_data, start_measure=start_measure, end_measure=end_measure)