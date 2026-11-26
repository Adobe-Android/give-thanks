from __future__ import annotations

import asyncio
from typing import Any

from fastapi import WebSocket


class ConnectionManager:
    """Tracks connected WebSocket clients and identified active players."""

    def __init__(self) -> None:
        self._connections: dict[WebSocket, int | None] = {}
        self._lock = asyncio.Lock()

    async def connect(self, websocket: WebSocket, player_id: int | None = None) -> None:
        await websocket.accept()
        async with self._lock:
            self._connections[websocket] = player_id

    async def disconnect(self, websocket: WebSocket) -> None:
        async with self._lock:
            self._connections.pop(websocket, None)

    async def set_player_id(self, websocket: WebSocket, player_id: int | None) -> None:
        async with self._lock:
            if websocket in self._connections:
                self._connections[websocket] = player_id

    def connected_player_ids(self) -> set[int]:
        return {pid for pid in self._connections.values() if pid is not None}

    async def broadcast(self, message: dict[str, Any]) -> None:
        async with self._lock:
            targets = list(self._connections.keys())

        stale: list[WebSocket] = []
        for ws in targets:
            try:
                await ws.send_json(message)
            except Exception:
                stale.append(ws)

        if stale:
            async with self._lock:
                for ws in stale:
                    self._connections.pop(ws, None)
