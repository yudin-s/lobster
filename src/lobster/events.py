"""JSONL event-логирование сессии оркестратора и рантайма агентов."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass(slots=True)
class EventLogger:
    events_file: Path
    session_id: str
    stream_to_stdout: bool = False
    show_payload: bool = False
    payload_max_chars: int = 400
    _initialized: bool = field(default=False, init=False)

    def emit(self, event: str, **payload: Any) -> None:
        self.events_file.parent.mkdir(parents=True, exist_ok=True)
        if not self._initialized and not self.events_file.exists():
            self.events_file.write_text("", encoding="utf-8")
        self._initialized = True
        record = {
            "ts": utc_now_iso(),
            "session_id": self.session_id,
            "event": event,
            **payload,
        }
        with self.events_file.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(record, ensure_ascii=False) + "\n")
        if self.stream_to_stdout:
            print(self._format_terminal_line(record), flush=True)

    def _format_terminal_line(self, record: dict[str, Any]) -> str:
        ts = str(record.get("ts", ""))
        event = str(record.get("event", "unknown"))
        base = f"[lobster][{ts}] {event}"
        if not self.show_payload:
            return base
        payload = {k: v for k, v in record.items() if k not in {"ts", "session_id", "event"}}
        rendered = json.dumps(payload, ensure_ascii=False)
        if len(rendered) > self.payload_max_chars:
            rendered = rendered[: self.payload_max_chars] + "..."
        return f"{base} | payload={rendered}"
