"""Общие dataclass-модели: роли, task-карточки и контекст сессии."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass(slots=True)
class AgentRole:
    name: str
    purpose: str
    raci: str
    responsibilities: list[str]
    assignment: str
    system_prompt: str
    specialization_tags: list[str] = field(default_factory=list)
    default_terminal_commands: list[str] = field(default_factory=list)
    terminal_command_modes: dict[str, str] = field(default_factory=dict)
    default_python_snippets: list[str] = field(default_factory=list)
    default_web_queries: list[str] = field(default_factory=list)


@dataclass(slots=True)
class TaskCard:
    title: str
    owner: str
    focus: str
    measure: str
    act: str
    a3_background: str
    a3_current: str
    a3_target: str
    a3_analysis: str
    a3_countermeasures: str
    a3_plan: str
    a3_follow_up: str
    created_at: str = field(default_factory=utc_now_iso)


@dataclass(slots=True)
class SessionContext:
    goal: str
    workdir: str
    ai_art_dir: str
    output_dir: str
    started_at: str = field(default_factory=utc_now_iso)
    existing_artifacts: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
