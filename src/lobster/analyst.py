"""Pre-run агент-аналитик: формирует первую версию задания (v1) из внешнего goal."""

from __future__ import annotations

from dataclasses import dataclass

from lobster.llm import LLMClient


@dataclass(slots=True)
class AnalystResult:
    original_goal: str
    refined_goal: str
    assignment_markdown: str


class AnalystAgent:
    def __init__(self, mode: str = "ultra-thinking", llm: LLMClient | None = None) -> None:
        self.mode = mode
        self.llm = llm

    def build_initial_assignment(self, goal: str, context_hints: list[str] | None = None) -> AnalystResult:
        if self.llm and self.llm.is_available():
            generated = self._build_with_llm(goal, context_hints)
            if generated is not None:
                return generated

        hints = context_hints or []
        fragments = self._extract_fragments(goal)
        top_fragments = fragments[:4]

        scope_line = "; ".join(top_fragments) if top_fragments else goal
        refined_goal = (
            f"{goal}. "
            "Версия задания v1: выполнить декомпозицию, реализацию, проверку качества и подготовить handoff. "
            f"Ключевой scope: {scope_line}."
        )

        hints_text = "\n".join(f"- {item}" for item in hints[:10]) if hints else "- Нет артефактов предыдущих запусков"
        fragments_text = "\n".join(f"- {item}" for item in top_fragments) if top_fragments else f"- {goal}"

        assignment_markdown = "\n".join(
            [
                "# Analyst Initial Assignment (v1)",
                "",
                f"- Mode: {self.mode}",
                f"- Original goal: {goal}",
                "",
                "## Ultra Thinking Decomposition",
                fragments_text,
                "",
                "## Constraints & Context",
                hints_text,
                "",
                "## Assumptions",
                "- Scope может быть выполнен внутри workdir",
                "- Артефакты должны быть воспроизводимыми и проверяемыми",
                "- Качество подтверждается тестами/проверками",
                "",
                "## Delivery Plan v1",
                "1. Декомпозиция цели в BMAD/FMA+A3 задачи",
                "2. Реализация минимально достаточного решения",
                "3. Проверка качества (линт/типы/тесты)",
                "4. Подготовка отчёта и handoff",
                "",
                "## Acceptance Criteria v1",
                "- Сформированы роли и task-spec",
                "- Созданы проверяемые артефакты в workdir",
                "- Подготовлен итоговый run_report и runtime отчёт",
                "",
                "## Refined Goal",
                refined_goal,
                "",
            ]
        )

        return AnalystResult(
            original_goal=goal,
            refined_goal=refined_goal,
            assignment_markdown=assignment_markdown,
        )

    def _build_with_llm(self, goal: str, context_hints: list[str] | None = None) -> AnalystResult | None:
        llm = self.llm
        if llm is None:
            return None
        hints = context_hints or []
        hints_text = "\n".join(f"- {item}" for item in hints[:20]) if hints else "- Нет артефактов предыдущих запусков"
        user_prompt = "\n".join(
            [
                f"Goal: {goal}",
                "",
                "Context hints:",
                hints_text,
                "",
                "Сформируй markdown-документ с разделами:",
                "# Analyst Initial Assignment (v1)",
                "## Ultra Thinking Decomposition",
                "## Constraints & Context",
                "## Assumptions",
                "## Delivery Plan v1",
                "## Acceptance Criteria v1",
                "## Refined Goal",
                "",
                "Требования:",
                "- Верни только markdown",
                "- Refined Goal должен быть одной четкой строкой",
                "- Учитывай, что это мультиагентная система для широкого класса задач, не только разработки",
            ]
        )
        system_prompt = (
            "Ты pre-run аналитик мультиагентной системы. "
            "Выдавай структурированный A3/BMAD-совместимый initial assignment без воды."
        )
        try:
            content = llm.complete(system_prompt=system_prompt, user_prompt=user_prompt)
        except Exception:
            return None

        refined_goal = goal
        marker = "## Refined Goal"
        if marker in content:
            tail = content.split(marker, 1)[1].strip()
            if tail:
                first_line = tail.splitlines()[0].strip("- ").strip()
                if first_line:
                    refined_goal = first_line

        return AnalystResult(
            original_goal=goal,
            refined_goal=refined_goal,
            assignment_markdown=content,
        )

    @staticmethod
    def _extract_fragments(goal: str) -> list[str]:
        separators = [",", ";", " и ", " and ", " then ", "\n"]
        items = [goal]
        for sep in separators:
            next_items: list[str] = []
            for item in items:
                next_items.extend(item.split(sep))
            items = next_items
        cleaned = [item.strip() for item in items if len(item.strip()) >= 6]
        unique: list[str] = []
        for item in cleaned:
            if item not in unique:
                unique.append(item)
        return unique
