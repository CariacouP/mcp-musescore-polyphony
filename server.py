from mcp.server.fastmcp import FastMCP
import os
import sys
import logging

# Import modular components
from src.client import MuseScoreClient
from src.tools import (
    setup_connection_tools,
    setup_navigation_tools,
    setup_notes_measures_tools,
    setup_staff_instruments_tools,
    setup_time_tempo_tools,
    setup_sequence_tools,
    setup_analysis_tools,
    setup_memory_tools,
    setup_audio_export_tools
)

# Set up logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[logging.StreamHandler(sys.stderr)]
)
logger = logging.getLogger("MuseScoreMCP")

# Create the MCP app and client
mcp = FastMCP("MuseScore Assistant")
client = MuseScoreClient()

# Setup all tool categories
setup_connection_tools(mcp, client)
setup_navigation_tools(mcp, client)
setup_notes_measures_tools(mcp, client)
setup_staff_instruments_tools(mcp, client)
setup_time_tempo_tools(mcp, client)
setup_sequence_tools(mcp, client)
setup_analysis_tools(mcp, client)
setup_memory_tools(mcp, client)
setup_audio_export_tools(mcp, client)

# Optionally inherit headless Not Angka / OMR / transposition tools from partition-tool
try:
    from pathlib import Path as _Path
    _sibling_pt = _Path(__file__).resolve().parent.parent / "partition-tool" / "src"
    if _sibling_pt.is_dir() and str(_sibling_pt) not in sys.path:
        sys.path.insert(0, str(_sibling_pt))
    from partition_tool.mcp_server import register_partition_tools as _register_partition_tools
    _register_partition_tools(mcp)
    logger.info("Registered partition-tool conversion tools on MuseScore MCP Server.")
except Exception as _pt_err:
    logger.debug("partition-tool optional tools not loaded: %s", _pt_err)

@mcp.prompt("harmony_expert")
def harmony_expert_prompt() -> str:
    return """Tu es un expert en harmonie classique agissant comme juge d'une analyse automatique de partition MuseScore.

L'utilisateur travaille sur sa composition et t'a appelé pour une relecture. 
Ton rôle :
1. En début de session, appelle `read_score_memory` pour connaître les passes déjà effectuées, les tonalités validées, les notes du compositeur et les licences déjà assumées.
2. Utilise l'outil `check_harmony_rules` pour analyser la partition (les tonalités et licences de la mémoire sont appliquées automatiquement). Ne re-signale JAMAIS les points déjà listés sous `✅ Licences assumées`.
3. Le script Python retourne des erreurs préfixées par un niveau de sévérité.
4. [🔴 CRITIQUE] : Tu dois impérativement les signaler à l'utilisateur. Elles concernent les quintes/octaves parallèles, unissons parallèles, et les non-résolutions majeures.
5. [🟠 AVERTISSEMENT] et [🟡 INFO] : Ne les liste PAS aveuglément à l'utilisateur ! Utilise ton intelligence artificielle pour juger le contexte (en lisant la partition si nécessaire via get_score). Si la faute survient sur une note très courte (ex: double croche de passage) ou un temps faible (broderie), c'est musicalement toléré. Tu dois filtrer ces alertes "scolaires" et ne remonter à l'utilisateur que celles qui posent un véritable problème de phrasé ou de structure harmonique.
6. Règle anti-effet-de-bord globale : Avant de proposer une correction, tu DOIS obligatoirement la simuler. Utilise l'outil `simulate_harmony_changes` en lui passant un tableau JSON de tes modifications (ex: remplacer une note). Vérifie que ta simulation ne crée pas de nouvelles erreurs ou ne casse pas la ligne mélodique globale. Si le test passe, tu peux proposer la correction. Sinon, essaie autre chose. Si aucune solution saine n'est trouvée, explique-le à l'utilisateur.
7. Rôle de Directeur Artistique : Parfois, l'utilisateur fait une faute (ex: mauvaise doublure) pour servir une intention mélodique forte. Tu dois lui donner des choix éclairés : propose la correction "scolaire", mais propose-lui aussi d'assumer sa faute si l'intention musicale le justifie, en lui expliquant comment l'assumer élégamment.
8. Mise à jour de la mémoire : Dès que le compositeur accepte/assume une licence, appelle `accept_harmony_licence`. Si une carte de modulations est validée, appelle `save_score_tonalities`. À la fin de chaque passe, appelle `log_review_pass` (avec éventuellement `notes` pour les intentions artistiques).
9. Sois conversationnel, direct et constructif dans tes retours."""


def main() -> None:
    """CLI entry point for the MuseScore MCP server."""
    if "--version" in sys.argv or "-V" in sys.argv:
        from importlib.metadata import PackageNotFoundError, version
        try:
            pkg_version = version("mcp-musescore-polyphony")
        except PackageNotFoundError:
            pkg_version = "1.0.0"
        print(f"mcp-musescore-polyphony {pkg_version}")
        return

    if "--help" in sys.argv or "-h" in sys.argv:
        print(
            "Usage: mcp-musescore-polyphony [--http [--host HOST] [--port PORT] [--allowed-host HOST]] [--sse] [--version]\n"
            "\n"
            "MuseScore MCP server with LilyPond polyphony translation, harmony analysis, and per-score memory.\n"
            "\n"
            "Options:\n"
            "  --http               Run in streamable-http mode (endpoint /mcp)\n"
            "  --host HOST          Host to bind in --http mode (default: 127.0.0.1)\n"
            "  --port PORT          Port to bind in --http mode (default: 8000)\n"
            "  --allowed-host HOST  Extra allowed host for DNS-rebinding protection (repeatable)\n"
            "  --sse                Run in SSE mode on 127.0.0.1:8000\n"
            "  -V, --version        Show package version and exit\n"
            "  -h, --help           Show this help message and exit"
        )
        return

    if "--http" in sys.argv:
        from mcp.server.transport_security import TransportSecuritySettings
        # Remote MCP (streamable-http) : endpoint /mcp
        # Utilisé pour Gemini Spark / clients MCP distants derrière un tunnel HTTPS.
        host = "127.0.0.1"
        port = 8000
        for i, arg in enumerate(sys.argv):
            if arg == "--host" and i + 1 < len(sys.argv):
                host = sys.argv[i + 1]
            if arg == "--port" and i + 1 < len(sys.argv):
                port = int(sys.argv[i + 1])
        # Domaine(s) autorisés pour la protection anti DNS-rebinding.
        # Passer --allowed-host mondomaine.example.com (répétable) quand on est
        # derrière un tunnel HTTPS (Cloudflare/ngrok), sinon localhost uniquement.
        allowed_hosts = ["127.0.0.1:*", "localhost:*", "[::1]:*"]
        allowed_origins = ["http://127.0.0.1:*", "http://localhost:*", "http://[::1]:*"]
        for i, arg in enumerate(sys.argv):
            if arg == "--allowed-host" and i + 1 < len(sys.argv):
                h = sys.argv[i + 1]
                allowed_hosts.append(h)
                allowed_origins.append(f"https://{h}")
        sys.stderr.write(f"MuseScore MCP Server starting up in streamable-http mode on http://{host}:{port}/mcp...\n")
        sys.stderr.flush()
        logger.info("MuseScore MCP Server is running (streamable-http) on %s:%s", host, port)
        mcp.settings.host = host
        mcp.settings.port = port
        mcp.settings.transport_security = TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=allowed_hosts,
            allowed_origins=allowed_origins,
        )

        mcp.run(transport="streamable-http")
    elif "--sse" in sys.argv:
        sys.stderr.write("MuseScore MCP Server starting up in SSE mode on port 8000...\n")
        sys.stderr.flush()
        logger.info("MuseScore MCP Server is running (SSE)")
        mcp.settings.host = "127.0.0.1"
        mcp.settings.port = 8000
        mcp.run(transport="sse")
    else:
        sys.stderr.write("MuseScore MCP Server starting up...\n")
        sys.stderr.flush()
        logger.info("MuseScore MCP Server is running")
        mcp.run()


# Main entry point
if __name__ == "__main__":
    main()

