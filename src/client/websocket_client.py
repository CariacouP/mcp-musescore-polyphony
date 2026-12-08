"""WebSocket client for communicating with MuseScore."""

import asyncio
import websockets
import json
import logging
from typing import Dict, Any, Optional

logger = logging.getLogger("MuseScoreMCP.Client")


class MuseScoreClient:
    """Client to communicate with MuseScore WebSocket API."""
    
    def __init__(self, host: str = "localhost", port: int = 8765):
        self.uri = f"ws://{host}:{port}"
        self.websocket = None
        self._lock = asyncio.Lock()
    
    async def connect(self) -> bool:
        """Connect to the MuseScore WebSocket API."""
        try:
            self.websocket = await websockets.connect(self.uri)
            logger.info(f"Connected to MuseScore API at {self.uri}")
            return True
        except Exception as e:
            logger.error(f"Failed to connect to MuseScore API: {str(e)}")
            self.websocket = None
            return False

    def _is_connected(self) -> bool:
        """Check whether the current WebSocket connection appears open."""
        if self.websocket is None:
            return False
        closed = getattr(self.websocket, "closed", None)
        if closed is not None:
            return not closed
        state = getattr(self.websocket, "state", None)
        if state is not None and getattr(state, "name", None) == "CLOSED":
            return False
        return True
    
    async def send_command(self, action: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Send a command to MuseScore and wait for response.

        Requests are serialized through an asyncio lock so parallel MCP calls
        do not interleave frames or drop the WebSocket stream.
        """
        if params is None:
            params = {}
        
        command = {"action": action, "params": params}
        payload = json.dumps(command)

        async with self._lock:
            for attempt in range(2):
                if not self._is_connected():
                    connected = await self.connect()
                    if not connected:
                        return {"error": "Not connected to MuseScore"}

                try:
                    logger.info(f"Sending command: {payload}")
                    await self.websocket.send(payload)
                    response = await self.websocket.recv()
                    logger.info(f"Received response ({len(response)} bytes)")
                    return json.loads(response)
                except Exception as e:
                    logger.warning(f"WebSocket error on attempt {attempt + 1} for {action}: {str(e)}")
                    await self._reset_connection()
                    if attempt == 1:
                        logger.error(f"Error sending command {action}: {str(e)}")
                        return {"error": str(e)}

            return {"error": "Failed to send command"}

    async def _reset_connection(self) -> None:
        """Safely close and clear a broken WebSocket connection."""
        if self.websocket is not None:
            try:
                await self.websocket.close()
            except Exception:
                pass
            self.websocket = None
    
    async def close(self) -> None:
        """Close the WebSocket connection."""
        async with self._lock:
            if self.websocket:
                await self.websocket.close()
                self.websocket = None
                logger.info("Disconnected from MuseScore API")