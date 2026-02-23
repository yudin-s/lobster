"""Загрузка/валидация каталога ролей и вывод динамических RACI-агентов по цели."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from lobster.llm import LLMClient
from lobster.models import AgentRole


@dataclass(slots=True)
class RoleDefinition:
    slug: str
    kind: str
    name: str
    raci: str
    purpose: str
    assignment_template: str
    responsibilities: list[str]
    tags: list[str]
    keywords: list[str]
    default_terminal_commands: list[str]
    terminal_command_modes: dict[str, str]
    default_python_snippets: list[str]
    default_web_queries: list[str]


_REQUIRED_ROLE_FIELDS = {
    "slug",
    "kind",
    "name",
    "raci",
    "purpose",
    "assignment_template",
    "responsibilities",
    "tags",
    "keywords",
}


def validate_role_catalog_files(
    roles_json_path: Path | None = None,
    roles_md_path: Path | None = None,
) -> None:
    _load_role_definitions(roles_json_path, roles_md_path, strict=True)


def load_effective_role_catalog(
    roles_json_path: Path | None = None,
    roles_md_path: Path | None = None,
) -> list[RoleDefinition]:
    return _load_role_definitions(roles_json_path, roles_md_path, strict=True)


def derive_roles_from_goal(
    goal: str,
    context_hints: list[str] | None = None,
    roles_json_path: Path | None = None,
    roles_md_path: Path | None = None,
    llm: LLMClient | None = None,
) -> list[AgentRole]:
    normalized = goal.lower()
    hints = " ".join(context_hints or []).lower()
    task_fragments = _extract_task_fragments(goal)
    role_defs = load_effective_role_catalog(roles_json_path, roles_md_path)

    base_defs = [item for item in role_defs if item.kind == "base"]
    specialized_defs = [item for item in role_defs if item.kind == "specialized"]

    roles: list[AgentRole] = []
    for role_def in base_defs:
        assignment = _fill_assignment(role_def.assignment_template, goal, task_fragments, role_def.tags)
        roles.append(
            _build_role(
                name=role_def.name,
                raci=role_def.raci,
                goal=goal,
                purpose=role_def.purpose,
                assignment=assignment,
                responsibilities=role_def.responsibilities,
                specialization_tags=role_def.tags,
                default_terminal_commands=role_def.default_terminal_commands,
                terminal_command_modes=role_def.terminal_command_modes,
                default_python_snippets=role_def.default_python_snippets,
                default_web_queries=role_def.default_web_queries,
            )
        )

    if not roles:
        roles.extend(_fallback_base_roles(goal))

    selected_specialized_defs = specialized_defs
    if llm and llm.is_available():
        llm_defs = _select_specialized_role_defs_with_llm(goal, context_hints or [], specialized_defs, llm)
        if llm_defs:
            selected_specialized_defs = llm_defs

    for role in _derive_specialized_roles(goal, normalized, hints, task_fragments, selected_specialized_defs):
        roles.append(role)

    return roles


def _select_specialized_role_defs_with_llm(
    goal: str,
    context_hints: list[str],
    specialized_defs: list[RoleDefinition],
    llm: LLMClient,
) -> list[RoleDefinition]:
    if not specialized_defs:
        return []

    role_lines = [
        f"- slug={item.slug}; name={item.name}; purpose={item.purpose}; tags={','.join(item.tags)}; keywords={','.join(item.keywords)}"
        for item in specialized_defs
    ]
    hints_text = "\n".join(f"- {item}" for item in context_hints[:20]) if context_hints else "- none"
    user_prompt = "\n".join(
        [
            f"Goal: {goal}",
            "",
            "Context hints:",
            hints_text,
            "",
            "Candidate specialized roles:",
            *role_lines,
            "",
            "Выбери 1-4 наиболее релевантные specialized роли под цель.",
            "Верни только JSON: {\"slugs\": [\"slug1\", \"slug2\"]}",
        ]
    )
    system_prompt = "Ты orchestrator/planner. Выбирай специализированные роли по цели и контексту без лишних объяснений."

    try:
        content = llm.complete(system_prompt=system_prompt, user_prompt=user_prompt)
        payload = json.loads(content)
    except Exception:
        return []

    slugs = payload.get("slugs") if isinstance(payload, dict) else None
    if not isinstance(slugs, list):
        return []
    chosen = {str(item).strip() for item in slugs if str(item).strip()}
    if not chosen:
        return []
    selected = [item for item in specialized_defs if item.slug in chosen]
    return selected[:4]


def _build_role(
    name: str,
    raci: str,
    goal: str,
    purpose: str,
    assignment: str,
    responsibilities: list[str],
    specialization_tags: list[str],
    default_terminal_commands: list[str],
    terminal_command_modes: dict[str, str],
    default_python_snippets: list[str],
    default_web_queries: list[str],
) -> AgentRole:
    return AgentRole(
        name=name,
        purpose=purpose,
        raci=raci,
        responsibilities=responsibilities,
        assignment=assignment,
        system_prompt=_render_system_prompt(name, goal, purpose, assignment, responsibilities, specialization_tags),
        specialization_tags=specialization_tags,
        default_terminal_commands=default_terminal_commands,
        terminal_command_modes=terminal_command_modes,
        default_python_snippets=default_python_snippets,
        default_web_queries=default_web_queries,
    )


def _derive_specialized_roles(
    goal: str,
    normalized: str,
    hints: str,
    task_fragments: list[str],
    role_defs: list[RoleDefinition],
) -> list[AgentRole]:
    specialized: list[AgentRole] = []
    searchable = f"{normalized} {hints}".strip()

    for role_def in role_defs:
        if any(keyword in searchable for keyword in role_def.keywords):
            assignment = _fill_assignment(role_def.assignment_template, goal, task_fragments, role_def.tags)
            specialized.append(
                AgentRole(
                    name=role_def.name,
                    purpose=role_def.purpose,
                    raci=role_def.raci,
                    responsibilities=list(role_def.responsibilities),
                    assignment=assignment,
                    system_prompt=_render_system_prompt(
                        name=role_def.name,
                        goal=goal,
                        purpose=role_def.purpose,
                        assignment=assignment,
                        responsibilities=list(role_def.responsibilities),
                        specialization_tags=list(role_def.tags),
                    ),
                    specialization_tags=list(role_def.tags),
                    default_terminal_commands=list(role_def.default_terminal_commands),
                    terminal_command_modes=dict(role_def.terminal_command_modes),
                    default_python_snippets=list(role_def.default_python_snippets),
                    default_web_queries=list(role_def.default_web_queries),
                )
            )

    if not specialized and task_fragments:
        for idx, fragment in enumerate(task_fragments[:2], start=1):
            name = f"specialist_task_{idx}"
            assignment = f"Выполнить узкую подзадачу: {fragment.strip()}"
            responsibilities = [
                "Работает в узком контуре подзадачи",
                "Фиксирует артефакт и handoff для следующей роли",
            ]
            specialized.append(
                AgentRole(
                    name=name,
                    purpose="Task-oriented специализация под конкретный фрагмент цели",
                    raci="R",
                    responsibilities=responsibilities,
                    assignment=assignment,
                    system_prompt=_render_system_prompt(
                        name=name,
                        goal=goal,
                        purpose="Task-oriented специализация под конкретный фрагмент цели",
                        assignment=assignment,
                        responsibilities=responsibilities,
                        specialization_tags=["task-fragment"],
                    ),
                    specialization_tags=["task-fragment"],
                    default_terminal_commands=["ls -la"],
                    terminal_command_modes={},
                    default_python_snippets=[
                        "from pathlib import Path\n"
                        "p=Path('ai_art/runtime')\n"
                        "p.mkdir(parents=True, exist_ok=True)\n"
                        "(p/'task_fragment_note.txt').write_text('task fragment executed', encoding='utf-8')"
                    ],
                    default_web_queries=[fragment.strip()],
                )
            )

    return specialized


def _extract_task_fragments(goal: str) -> list[str]:
    chunks = re.split(r"[,;\n]|\bи\b|\band\b|\bthen\b", goal, flags=re.IGNORECASE)
    cleaned = [item.strip() for item in chunks if len(item.strip()) >= 8]
    unique: list[str] = []
    for item in cleaned:
        if item not in unique:
            unique.append(item)
    return unique[:4]


def _fill_assignment(template: str, goal: str, task_fragments: list[str], tags: list[str]) -> str:
    fragments_text = "; ".join(task_fragments[:2]) if task_fragments else goal
    tags_text = ", ".join(tags) if tags else "general"
    return (
        template.replace("{goal}", goal)
        .replace("{task_fragments}", fragments_text)
        .replace("{tags}", tags_text)
    )


def _load_role_definitions(
    roles_json_path: Path | None,
    roles_md_path: Path | None,
    strict: bool,
) -> list[RoleDefinition]:
    default_json, default_md = _default_catalog_paths()
    json_path = roles_json_path or default_json
    md_path = roles_md_path or default_md

    by_slug: dict[str, RoleDefinition] = {}
    for item in _load_json_catalog(json_path, strict=strict):
        by_slug[item.slug] = item
    for item in _load_markdown_catalog(md_path, strict=strict):
        by_slug[item.slug] = item

    return list(by_slug.values())


def _default_catalog_paths() -> tuple[Path, Path]:
    project_root = Path(__file__).resolve().parents[2]
    return project_root / "config" / "roles_catalog.json", project_root / "config" / "roles_catalog.md"


def _load_json_catalog(path: Path, strict: bool) -> list[RoleDefinition]:
    if not path.exists():
        if strict:
            raise ValueError(f"Roles JSON catalog not found: {path}")
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    payload = data.get("roles", []) if isinstance(data, dict) else data
    roles: list[RoleDefinition] = []
    for idx, item in enumerate(payload):
        if not isinstance(item, dict):
            if strict:
                raise ValueError(f"Invalid role at JSON index {idx}: expected object")
            continue
        roles.append(_to_role_definition(item, strict=strict, source=f"json:{path.name}:{idx}"))
    return roles


def _load_markdown_catalog(path: Path, strict: bool) -> list[RoleDefinition]:
    if not path.exists():
        if strict:
            raise ValueError(f"Roles markdown catalog not found: {path}")
        return []

    content = path.read_text(encoding="utf-8")
    blocks = re.findall(r"```json\s*(.*?)\s*```", content, flags=re.DOTALL)
    result: list[RoleDefinition] = []
    for idx, block in enumerate(blocks):
        try:
            payload = json.loads(block)
        except json.JSONDecodeError:
            if strict:
                raise ValueError(f"Invalid JSON block in markdown catalog: {path} (block #{idx + 1})")
            continue
        if isinstance(payload, dict):
            result.append(_to_role_definition(payload, strict=strict, source=f"md:{path.name}:{idx + 1}"))
        elif strict:
            raise ValueError(f"Invalid markdown block payload: {path} (block #{idx + 1}), expected object")
    if strict and not blocks:
        raise ValueError(f"Markdown catalog has no json blocks: {path}")
    return result


def _to_role_definition(data: dict, strict: bool, source: str) -> RoleDefinition:
    if strict:
        missing = sorted(_REQUIRED_ROLE_FIELDS - set(data.keys()))
        if missing:
            raise ValueError(f"Missing fields in role ({source}): {', '.join(missing)}")
        if str(data.get("kind", "")).strip() not in {"base", "specialized"}:
            raise ValueError(f"Invalid role kind in ({source}): {data.get('kind')}")
        raci = str(data.get("raci", "")).strip()
        if not raci or any(ch not in {"R", "A", "C", "I"} for ch in raci):
            raise ValueError(f"Invalid RACI value in ({source}): {raci}")
        for field_name in ("responsibilities", "tags", "keywords"):
            if not isinstance(data.get(field_name), list):
                raise ValueError(f"Field '{field_name}' must be list in ({source})")
        commands_value = data.get("default_terminal_commands", [])
        if not isinstance(commands_value, list):
            raise ValueError(f"Field 'default_terminal_commands' must be list in ({source})")

    parsed_commands, parsed_modes = _parse_terminal_commands(data.get("default_terminal_commands", []), strict, source)

    return RoleDefinition(
        slug=str(data.get("slug", data.get("name", "role"))),
        kind=str(data.get("kind", "specialized")),
        name=str(data.get("name", data.get("slug", "specialist"))),
        raci=str(data.get("raci", "R")),
        purpose=str(data.get("purpose", "Task-oriented специализация")),
        assignment_template=str(data.get("assignment_template", "Сфокусироваться на цели '{goal}'")),
        responsibilities=[str(item) for item in data.get("responsibilities", [])],
        tags=[str(item) for item in data.get("tags", [])],
        keywords=[str(item).lower() for item in data.get("keywords", [])],
        default_terminal_commands=parsed_commands,
        terminal_command_modes=parsed_modes,
        default_python_snippets=[str(item) for item in data.get("default_python_snippets", [])],
        default_web_queries=[str(item) for item in data.get("default_web_queries", [])],
    )


def _parse_terminal_commands(raw: object, strict: bool, source: str) -> tuple[list[str], dict[str, str]]:
    if not isinstance(raw, list):
        return [], {}
    commands: list[str] = []
    modes: dict[str, str] = {}
    for idx, item in enumerate(raw):
        if isinstance(item, str):
            command = item.strip()
            if command:
                commands.append(command)
            continue
        if isinstance(item, dict):
            command = str(item.get("command", "")).strip()
            if not command:
                if strict:
                    raise ValueError(f"default_terminal_commands[{idx}] missing command in ({source})")
                continue
            mode = str(item.get("interactive_mode", "non-interactive")).strip().lower()
            if mode not in {"interactive", "non-interactive"}:
                if strict:
                    raise ValueError(f"Invalid interactive_mode in ({source}): {mode}")
                mode = "non-interactive"
            commands.append(command)
            modes[command] = mode
            continue
        if strict:
            raise ValueError(f"default_terminal_commands[{idx}] has invalid type in ({source})")
    return commands, modes


def _fallback_base_roles(goal: str) -> list[AgentRole]:
    templates: list[
        tuple[
            str,
            str,
            str,
            str,
            list[str],
            list[str],
            list[str],
            list[str],
            list[str],
        ]
    ] = [
        (
            "orchestrator",
            "A",
            "Оркестрация",
            "Собрать execution-план",
            ["Координирует процесс"],
            ["coordination"],
            ["ls -la"],
            [],
            ["multi-agent orchestration best practices"],
        ),
        (
            "planner",
            "R",
            "Планирование",
            "Декомпозировать цель",
            ["Строит backlog"],
            ["planning"],
            ["find ai_art -maxdepth 2 -type f | sort"],
            [],
            ["task planning BMAD method"],
        ),
        (
            "implementer",
            "R",
            "Реализация",
            "Собрать артефакты реализации",
            ["Вносит изменения"],
            ["implementation"],
            [],
            [],
            ["python implementation patterns"],
        ),
    ]
    roles: list[AgentRole] = []
    for name, raci, purpose, assignment, responsibilities, tags, commands, snippets, queries in templates:
        roles.append(
            _build_role(
                name=name,
                raci=raci,
                goal=goal,
                purpose=purpose,
                assignment=assignment,
                responsibilities=responsibilities,
                specialization_tags=tags,
                default_terminal_commands=commands,
                terminal_command_modes={},
                default_python_snippets=snippets,
                default_web_queries=queries,
            )
        )
    return roles


def _render_system_prompt(
    name: str,
    goal: str,
    purpose: str,
    assignment: str,
    responsibilities: list[str],
    specialization_tags: list[str],
) -> str:
    resp = "\n".join(f"- {item}" for item in responsibilities)
    tags = ", ".join(specialization_tags) if specialization_tags else "general"
    return (
        f"Ты агент '{name}'.\n"
        f"Цель сессии: {goal}.\n"
        f"Твой мандат: {purpose}.\n"
        f"Назначение: {assignment}.\n"
        f"Теги специализации: {tags}.\n"
        "Обязательные правила: работай только в пределах workdir, фиксируй артефакты в ai_art/output, "
        "применяй BMAD + FMA/A3, оставляй воспроизводимые шаги и краткий handoff.\n"
        f"Ключевые обязанности:\n{resp}"
    )
