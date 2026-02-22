"""Постоянная память сессии: markdown-хранилище, ретеншн и интеграция Mem0."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from lobster.events import EventLogger


@dataclass(slots=True)
class MemoryManager:
    ai_art_dir: Path
    event_logger: EventLogger | None = None
    max_markdown_bytes: int = 262_144
    memory_dir: Path = field(init=False)
    markdown_memory: Path = field(init=False)

    def __post_init__(self) -> None:
        self.memory_dir = self.ai_art_dir / "memory"
        self.memory_dir.mkdir(parents=True, exist_ok=True)
        self.markdown_memory = self.memory_dir / "agent_memory.md"
        if not self.markdown_memory.exists():
            self.markdown_memory.write_text("# Agent Persistent Memory\n\n", encoding="utf-8")

    def append_markdown_memory(self, section_title: str, content: str) -> None:
        if self.markdown_memory.exists() and self.markdown_memory.stat().st_size > self.max_markdown_bytes:
            prev = self.markdown_memory.read_text(encoding="utf-8")
            trimmed = prev[-(self.max_markdown_bytes // 2) :]
            self.markdown_memory.write_text(
                "# Agent Persistent Memory\n\n"
                "## retention\n\n"
                "История памяти была сокращена по лимиту размера.\n\n"
                f"{trimmed}\n",
                encoding="utf-8",
            )
        with self.markdown_memory.open("a", encoding="utf-8") as stream:
            stream.write(f"## {section_title}\n\n{content}\n\n")
        if self.event_logger:
            self.event_logger.emit("memory_appended", section=section_title)

    def read_markdown_memory(self) -> str:
        return self.markdown_memory.read_text(encoding="utf-8")

    def try_mem0_store(self, messages: list[dict[str, Any]], user_id: str = "local-user") -> str:
        try:
            from mem0 import Memory  # type: ignore

            memory = Memory()
            memory.add(messages, user_id=user_id)
            if self.event_logger:
                self.event_logger.emit("mem0_store", status="stored")
            return "mem0:stored"
        except Exception as exc:
            if self.event_logger:
                self.event_logger.emit("mem0_store", status="skipped", error=exc.__class__.__name__)
            return f"mem0:skipped:{exc.__class__.__name__}"
