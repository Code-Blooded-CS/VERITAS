"""Lightweight async event bus for SSE telemetry streaming."""

import asyncio
from collections import defaultdict
from collections.abc import AsyncIterator
from datetime import datetime, timezone
from uuid import uuid4

from app.schemas.research import SSEEvent


class InMemoryEventBus:
    """Per-job pub/sub queue for local development without Redis."""

    def __init__(self) -> None:
        self._subscribers: dict[str, list[asyncio.Queue[SSEEvent]]] = defaultdict(list)

    async def publish(self, job_id: str, event_type: str, stage: str, payload: dict) -> SSEEvent:
        """Broadcast a structured telemetry event to all active subscribers of a job."""
        event = SSEEvent(
            event_id=f"evt_{uuid4().hex[:8]}",
            job_id=job_id,
            timestamp=datetime.now(timezone.utc),
            type=event_type,
            stage=stage,
            payload=payload,
        )
        for queue in list(self._subscribers.get(job_id, [])):
            await queue.put(event)
        return event

    async def subscribe(self, job_id: str) -> AsyncIterator[SSEEvent]:
        """Yield telemetry events for a job until the subscriber disconnects."""
        queue: asyncio.Queue[SSEEvent] = asyncio.Queue()
        self._subscribers[job_id].append(queue)
        try:
            while True:
                yield await queue.get()
        finally:
            if queue in self._subscribers.get(job_id, []):
                self._subscribers[job_id].remove(queue)
            if not self._subscribers.get(job_id):
                self._subscribers.pop(job_id, None)


event_bus = InMemoryEventBus()
