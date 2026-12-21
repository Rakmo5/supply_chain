"""Organization-scoped EventBus & WebSocket/SSE fanout hub."""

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
    """Manages active WebSocket and SSE subscribers scoped by org_id."""

    def __init__(self) -> None:
        self._ws_clients: dict[WebSocket, str] = {}
        self._sse_queues: dict[asyncio.Queue[str], str] = {}

    async def connect_ws(self, ws: WebSocket, org_id: str) -> None:
        await ws.accept()
        self._ws_clients[ws] = org_id

    def disconnect_ws(self, ws: WebSocket) -> None:
        self._ws_clients.pop(ws, None)

    async def subscribe_sse(self, org_id: str) -> AsyncIterator[str]:
        queue: asyncio.Queue[str] = asyncio.Queue(maxsize=100)
        self._sse_queues[queue] = org_id
        try:
            while True:
                msg = await queue.get()
                yield f"data: {msg}\n\n"
        finally:
            self._sse_queues.pop(queue, None)

    async def broadcast_json(self, payload_json: str, target_org_ids: list[str] | None = None) -> None:
        targets = set(target_org_ids) if target_org_ids else None
        dead_ws: list[WebSocket] = []
        for ws, org_id in list(self._ws_clients.items()):
            if targets is not None and org_id not in targets:
                continue
            try:
                await ws.send_text(payload_json)
            except Exception:
                dead_ws.append(ws)
        for ws in dead_ws:
            self._ws_clients.pop(ws, None)

        for queue, org_id in list(self._sse_queues.items()):
            if targets is not None and org_id not in targets:
                continue
            try:
                queue.put_nowait(payload_json)
            except asyncio.QueueFull:
                pass


class InMemoryEventBus:
    """Publishes EventEnvelopes strictly to participating organizations."""

    def __init__(self, hub: WebSocketHub) -> None:
        self.hub = hub
        self.history: list[dict[str, Any]] = []

    async def publish(self, event: EventEnvelope[Any]) -> None:
        data = event.model_dump(mode="json")
        self.history.append(data)
        if len(self.history) > 200:
            self.history.pop(0)
        targets = event.target_org_ids or None
        await self.hub.broadcast_json(json.dumps(data), target_org_ids=targets)
