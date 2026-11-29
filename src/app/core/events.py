"""进程内任务事件总线。单进程演示够用；多 worker 不在 v1 范围。"""

from __future__ import annotations

import asyncio
import time
from collections import defaultdict
from typing import Any, AsyncIterator


class TaskEventBus:
    def __init__(self) -> None:
        self._subscribers: dict[str, list[asyncio.Queue[dict[str, Any]]]] = defaultdict(list)
        self._history: dict[str, list[dict[str, Any]]] = defaultdict(list)

    async def publish(self, task_id: str, event: dict[str, Any]) -> None:
        payload = {"task_id": task_id, "ts": time.time(), **event}
        self._history[task_id].append(payload)
        if len(self._history[task_id]) > 500:
            self._history[task_id] = self._history[task_id][-200:]
        for queue in list(self._subscribers.get(task_id, [])):
            await queue.put(payload)

    async def subscribe(self, task_id: str) -> AsyncIterator[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self._subscribers[task_id].append(queue)
        try:
            for event in self._history.get(task_id, []):
                yield event
            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=15)
                    yield event
                except asyncio.TimeoutError:
                    yield {"task_id": task_id, "type": "heartbeat", "ts": time.time()}
        finally:
            if queue in self._subscribers.get(task_id, []):
                self._subscribers[task_id].remove(queue)

    def history(self, task_id: str) -> list[dict[str, Any]]:
        return list(self._history.get(task_id, []))


event_bus = TaskEventBus()
