"""Фабрика task-card на базе FMA/A3 для каждой назначенной роли."""

from __future__ import annotations

from lobster.models import AgentRole, TaskCard


def build_fma_a3_task(goal: str, role: AgentRole, idx: int) -> TaskCard:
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
