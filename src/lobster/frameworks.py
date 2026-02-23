"""Фабрика task-card на базе FMA/A3 для каждой назначенной роли."""

from __future__ import annotations

import json

from lobster.llm import LLMClient
from lobster.models import AgentRole, TaskCard


def build_fma_a3_task(goal: str, role: AgentRole, idx: int, llm: LLMClient | None = None) -> TaskCard:
    if llm and llm.is_available():
        generated = _build_with_llm(goal, role, idx, llm)
        if generated is not None:
            return generated

    title = f"[{role.name}] Шаг {idx + 1} для цели: {goal}"
    tags = ", ".join(role.specialization_tags) if role.specialization_tags else "general"
    return TaskCard(
        title=title,
        owner=role.name,
        focus=f"{role.assignment} (tags: {tags})",
        measure="Критерии приёмки описаны в BMAD-спеке и подтверждены артефактами",
        act="Выполнить задачу в пределах workdir и обновить память агента",
        a3_background=f"Цель проекта: {goal}",
        a3_current=(
            "Текущее состояние и ограничения зафиксированы в контексте сессии; "
            f"системный промт роли определяет рабочие границы: {role.name}"
        ),
        a3_target=f"Получить проверяемый артефакт по назначению роли: {role.assignment}",
        a3_analysis="Оценить причины блокеров, ограничений инструментов и риски качества",
        a3_countermeasures="Сузить scope, усилить проверки и синхронизировать зависимости между агентами",
        a3_plan="Сформировать подплан на 1-3 конкретных действий",
        a3_follow_up="Обновить статус в отчёте, зафиксировать выводы в памяти",
    )


def _build_with_llm(goal: str, role: AgentRole, idx: int, llm: LLMClient) -> TaskCard | None:
    user_prompt = "\n".join(
        [
            f"Goal: {goal}",
            f"Role name: {role.name}",
            f"Role purpose: {role.purpose}",
            f"Assignment: {role.assignment}",
            f"RACI: {role.raci}",
            f"Responsibilities: {'; '.join(role.responsibilities)}",
            f"Specialization tags: {', '.join(role.specialization_tags) if role.specialization_tags else 'general'}",
            "",
            "Верни только JSON-объект с полями:",
            "title, focus, measure, act, a3_background, a3_current, a3_target, a3_analysis, a3_countermeasures, a3_plan, a3_follow_up",
            "",
            "Требования: компактно, конкретно, ориентировано на проверяемые артефакты.",
        ]
    )
    system_prompt = "Ты planner-агент. Сгенерируй A3/FMA task card в валидном JSON без markdown."

    try:
        raw = llm.complete(system_prompt=system_prompt, user_prompt=user_prompt)
        payload = json.loads(raw)
    except Exception:
        return None

    if not isinstance(payload, dict):
        return None

    def text(name: str, fallback: str) -> str:
        value = payload.get(name)
        return str(value).strip() if value is not None and str(value).strip() else fallback

    return TaskCard(
        title=text("title", f"[{role.name}] Шаг {idx + 1} для цели: {goal}"),
        owner=role.name,
        focus=text("focus", role.assignment),
        measure=text("measure", "Критерии приёмки описаны в BMAD-спеке и подтверждены артефактами"),
        act=text("act", "Выполнить задачу в пределах workdir и обновить память агента"),
        a3_background=text("a3_background", f"Цель проекта: {goal}"),
        a3_current=text("a3_current", "Текущее состояние зафиксировано в контексте сессии"),
        a3_target=text("a3_target", f"Получить проверяемый артефакт по назначению роли: {role.assignment}"),
        a3_analysis=text("a3_analysis", "Оценить причины блокеров, ограничений инструментов и риски качества"),
        a3_countermeasures=text("a3_countermeasures", "Сузить scope, усилить проверки и синхронизировать зависимости"),
        a3_plan=text("a3_plan", "Сформировать подплан на 1-3 конкретных действий"),
        a3_follow_up=text("a3_follow_up", "Обновить статус в отчёте и зафиксировать выводы в памяти"),
    )
