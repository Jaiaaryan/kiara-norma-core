"""Record every MCP tool call (args, result summary, duration, error) to logs/toolcalls.jsonl and fan it out
to live subscribers (the UI's server-sent events)."""

from __future__ import annotations

import asyncio
import json
import time
from collections import deque
from datetime import datetime, timezone
from typing import Any

from kiara.config.settings import REPO_ROOT

LOG_PATH = REPO_ROOT / "logs" / "toolcalls.jsonl"
MAX_TEXT = 2000


def _summarise(value: Any) -> Any:
    """Keep results readable: drop image bytes, cap long text."""
    if isinstance(value, (bytes, bytearray)):
        return f"<{len(value)} bytes>"
    if isinstance(value, dict):
        return {k: _summarise(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_summarise(v) for v in value[:50]]
    if isinstance(value, str) and len(value) > MAX_TEXT:
        return value[:MAX_TEXT] + "…"
    if hasattr(value, "type") and getattr(value, "type", None) == "image":
        return "<image>"
    return value


class ToolCallRecorder:
    def __init__(self, keep: int = 200):
        self.recent: deque[dict] = deque(maxlen=keep)
        self.subscribers: set[asyncio.Queue] = set()
        self._seq = 0

    def _publish(self, event: dict) -> None:
        self.recent.append(event)
        LOG_PATH.parent.mkdir(exist_ok=True)
        with LOG_PATH.open("a") as f:
            f.write(json.dumps(event, default=str) + "\n")
        for q in list(self.subscribers):
            q.put_nowait(event)

    def start(self, tool: str, args: dict) -> dict:
        self._seq += 1
        call = {"id": self._seq, "tool": tool, "args": _summarise(args), "status": "running",
                "t": datetime.now(timezone.utc).isoformat(timespec="seconds"), "_t0": time.monotonic()}
        self._publish({k: v for k, v in call.items() if k != "_t0"})
        return call

    def finish(self, call: dict, result: Any = None, error: str | None = None) -> None:
        done = {k: v for k, v in call.items() if k != "_t0"}
        done.update(status="error" if error else "ok", duration_ms=round((time.monotonic() - call["_t0"]) * 1000),
                    result=_summarise(result), error=error)
        self._publish(done)

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue()
        self.subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self.subscribers.discard(q)


RECORDER = ToolCallRecorder()
