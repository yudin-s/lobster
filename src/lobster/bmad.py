"""Хранилище BMAD-спеков и индексов контекста/задач/каталогов ролей."""

from __future__ import annotations

import json
from pathlib import Path

from lobster.models import AgentRole, SessionContext, TaskCard


class BmadStore:
    def __init__(self, ai_art_dir: Path) -> None:
        self.ai_art_dir = ai_art_dir
        self.specs_dir = self.ai_art_dir / "specs"
        self.specs_dir.mkdir(parents=True, exist_ok=True)
        self.index_file = self.specs_dir / "INDEX.md"
        if not self.index_file.exists():
            self.index_file.write_text("# BMAD Specs Index\n\n", encoding="utf-8")

    def write_context_spec(self, session: SessionContext, roles: list[AgentRole]) -> Path:
        path = self.specs_dir / "context_spec.md"
        role_blocks: list[str] = []
        for role in roles:
            tags = ", ".join(role.specialization_tags) if role.specialization_tags else "general"
            role_blocks.extend(
                [
                    f"### {role.name}",
                    f"- RACI: {role.raci}",
                    f"- Purpose: {role.purpose}",
                    f"- Assignment: {role.assignment}",
                    f"- Specialization tags: {tags}",
                    "- System prompt:",
                    "```",
                    role.system_prompt,
                    "```",
                    "",
                ]
            )
        path.write_text(
            "\n".join(
                [
                    "# Context Spec",
                    "",
                    f"- Goal: {session.goal}",
                    f"- Workdir: {session.workdir}",
                    f"- AI Art Dir: {session.ai_art_dir}",
                    f"- Output Dir: {session.output_dir}",
                    "",
                    "## RACI Roles",
                    *role_blocks,
                    "",
                ]
            ),
            encoding="utf-8",
        )
        self._append_index(path, "Контекст, роли и зоны ответственности")
        return path

    def write_task_spec(self, task: TaskCard, sequence: int) -> Path:
        slug = f"task_{sequence:02d}_{task.owner}.md"
        path = self.specs_dir / slug
        path.write_text(
            "\n".join(
                [
                    f"# {task.title}",
                    "",
                    f"- Owner: {task.owner}",
                    f"- Created: {task.created_at}",
                    "",
                    "## FMA",
                    f"- Focus: {task.focus}",
                    f"- Measure: {task.measure}",
                    f"- Act: {task.act}",
                    "",
                    "## A3",
                    f"- Background: {task.a3_background}",
                    f"- Current: {task.a3_current}",
                    f"- Target: {task.a3_target}",
                    f"- Analysis: {task.a3_analysis}",
                    f"- Countermeasures: {task.a3_countermeasures}",
                    f"- Plan: {task.a3_plan}",
                    f"- Follow-up: {task.a3_follow_up}",
                    "",
                ]
            ),
            encoding="utf-8",
        )
        self._append_index(path, f"Task spec for role {task.owner}")
        return path

    def _append_index(self, file_path: Path, description: str) -> None:
        line = f"- [{file_path.name}]({file_path.name}) — {description}\n"
        existing = self.index_file.read_text(encoding="utf-8")
        if line in existing:
            return
        with self.index_file.open("a", encoding="utf-8") as stream:
            stream.write(line)

    def write_effective_roles_catalog(self, payload: dict) -> tuple[Path, Path]:
        json_path = self.specs_dir / "effective_roles_catalog.json"
        md_path = self.specs_dir / "effective_roles_catalog.md"

        json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

        lines = [
            "# Effective Roles Catalog",
            "",
            f"- Source JSON: {payload.get('source_json', 'default')}",
            f"- Source MD: {payload.get('source_md', 'default')}",
            "",
        ]
        for role in payload.get("roles", []):
            tags = ", ".join(role.get("tags", [])) if role.get("tags") else "general"
            lines.extend(
                [
                    f"## {role.get('name', role.get('slug', 'role'))}",
                    f"- slug: {role.get('slug', 'n/a')}",
                    f"- kind: {role.get('kind', 'n/a')}",
                    f"- raci: {role.get('raci', 'R')}",
                    f"- tags: {tags}",
                    "",
                ]
            )
        md_path.write_text("\n".join(lines), encoding="utf-8")

        self._append_index(json_path, "Merged role catalog in JSON")
        self._append_index(md_path, "Merged role catalog in Markdown")
        return json_path, md_path
