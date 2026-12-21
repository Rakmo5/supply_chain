"""In-process EventBus & WebSocket/SSE fanout hub (with optional Redis PubSub)."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator
from typing import Any

from fastapi import WebSocket

from dockflow_contracts.events import EventEnvelope

logger = logging.getLogger(__name__)


class WebSocketHub:
    """Manages active WebSocket and SSE subscribers for real-time Experience Layer updates."""

    def __init__(self) -> None:
        self._ws_clients: set[WebSocket] = set()
        self._sse_queues: set[asyncio.Queue[str]] = set()

    async def connect_ws(self, ws: WebSocket) -> None:
        await ws.accept()
        self._ws_clients.add(ws)

    def disconnect_ws(self, ws: WebSocket) -> None:
        self._ws_clients.discard(ws)

    async def subscribe_sse(self) -> AsyncIterator[str]:
        queue: asyncio.Queue[str] = asyncio.Queue(maxsize=100)
        self._sse_queues.add(queue)
        try:
            while True:
                msg = await queue.get()
                yield f"data: {msg}\n\n"
        finally:
            self._sse_queues.discard(queue)

    async def broadcast_json(self, payload_json: str) -> None:
        dead_ws: list[WebSocket] = []
        for ws in list(self._ws_clients):
            try:
                await ws.send_text(payload_json)
            except Exception:
                dead_ws.append(ws)
        for ws in dead_ws:
            self._ws_clients.discard(ws)

        for queue in list(self._sse_queues):
            try:
                queue.put_nowait(payload_json)
            except asyncio.QueueFull:
                pass


class InMemoryEventBus:
    """Publishes EventEnvelopes to connected Experience Layer WebSockets & SSE streams."""

    def __init__(self, hub: WebSocketHub) -> None:
        self.hub = hub
        self.history: list[dict[str, Any]] = []

    async def publish(self, event: EventEnvelope[Any]) -> None:
        data = event.model_dump(mode="json")
        self.history.append(data)
        if len(self.history) > 200:
            self.history.pop(0)
        await self.hub.broadcast_json(json.dumps(data))
