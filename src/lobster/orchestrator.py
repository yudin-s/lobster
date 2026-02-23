"""Ядро orchestration-цикла: роли, задачи, память, рантайм и итоговый отчёт."""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from pathlib import Path

from lobster.analyst import AnalystAgent
from lobster.agent_runtime import AgentRuntime
from lobster.bmad import BmadStore
from lobster.docker_exec import DockerCommandExecutor
from lobster.events import EventLogger
from lobster.frameworks import build_fma_a3_task
from lobster.linker import hardlink_tree
from lobster.llm import LLMClient, LLMConfig
from lobster.memory import MemoryManager
from lobster.models import SessionContext
from lobster.raci import derive_roles_from_goal, load_effective_role_catalog
from lobster.security import ExecutionPolicy


@dataclass(slots=True)
class OrchestratorConfig:
    goal: str
    workdir: Path
    docker_image: str | None = None
    hardlink_sources: list[Path] | None = None
    roles_json_path: Path | None = None
    roles_md_path: Path | None = None
    execute_agent_actions: bool = True
    unrestricted_in_docker: bool = True
    terminal_allow_patterns: list[str] | None = None
    terminal_deny_patterns: list[str] | None = None
    allow_python: bool = False
    python_allow_patterns: list[str] | None = None
    python_deny_patterns: list[str] | None = None
    command_timeout_sec: int = 60
    docker_cpus: str | None = None
    docker_memory: str | None = None
    docker_pids_limit: int | None = None
    docker_network: str | None = None
    docker_read_only: bool = False
    docker_user: str | None = None
    docker_cap_drop_all: bool = True
    runtime_report_max_bytes: int = 262_144
    memory_max_bytes: int = 262_144
    analyst_enabled: bool = True
    analyst_mode: str = "ultra-thinking"
    llm_enabled: bool = False
    llm_provider: str = "openai-compatible"
    llm_model: str | None = None
    llm_base_url: str | None = None
    llm_api_key_env: str | None = None
    llm_timeout_sec: int = 120
    llm_temperature: float = 0.2
    llm_max_tokens: int = 1600
    llm_context_window_tokens: int = 8192
    llm_cpu_threads: int | None = None
    trace_terminal: bool = False
    trace_show_payload: bool = False
    trace_payload_max_chars: int = 400


class LocalOrchestrator:
    def __init__(self, config: OrchestratorConfig) -> None:
        self.config = config
        self.ai_art_dir = config.workdir / "ai_art"
        self.output_dir = config.workdir / "output"
        self.links_dir = config.workdir / "linked_projects"
        self.ai_art_dir.mkdir(parents=True, exist_ok=True)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.links_dir.mkdir(parents=True, exist_ok=True)
        self.preexisting_artifacts = self._scan_files(self.ai_art_dir)
        self._materialize_hardlinks()

        self.session_id = str(uuid.uuid4())
        self.event_logger = EventLogger(
            self.ai_art_dir / "runtime" / "events.jsonl",
            session_id=self.session_id,
            stream_to_stdout=config.trace_terminal,
            show_payload=config.trace_show_payload,
            payload_max_chars=config.trace_payload_max_chars,
        )

        self.memory = MemoryManager(
            self.ai_art_dir,
            event_logger=self.event_logger,
            max_markdown_bytes=config.memory_max_bytes,
        )
        self.bmad = BmadStore(self.ai_art_dir)
        self.llm = LLMClient(
            LLMConfig(
                enabled=config.llm_enabled,
                provider=config.llm_provider,
                model=config.llm_model,
                base_url=config.llm_base_url,
                api_key_env=config.llm_api_key_env,
                timeout_sec=config.llm_timeout_sec,
                temperature=config.llm_temperature,
                max_tokens=config.llm_max_tokens,
                context_window_tokens=config.llm_context_window_tokens,
                cpu_threads=config.llm_cpu_threads,
                debug=config.trace_terminal,
                debug_max_chars=config.trace_payload_max_chars,
            )
            ,
            debug_hook=lambda event, payload: self.event_logger.emit(event, **payload),
        )
        self.analyst = AnalystAgent(mode=config.analyst_mode, llm=self.llm)
        self.executor = DockerCommandExecutor(
            config.workdir,
            image=config.docker_image,
            timeout_sec=config.command_timeout_sec,
            docker_cpus=config.docker_cpus,
            docker_memory=config.docker_memory,
            docker_pids_limit=config.docker_pids_limit,
            docker_network=config.docker_network,
            docker_read_only=config.docker_read_only,
            docker_user=config.docker_user,
            docker_cap_drop_all=config.docker_cap_drop_all,
        )
        policy = ExecutionPolicy(
            unrestricted_in_docker=config.unrestricted_in_docker,
            terminal_allow_patterns=list(config.terminal_allow_patterns or []),
            terminal_deny_patterns=list(config.terminal_deny_patterns or ExecutionPolicy().terminal_deny_patterns),
            allow_python=config.allow_python,
            python_allow_patterns=list(config.python_allow_patterns or []),
            python_deny_patterns=list(config.python_deny_patterns or ExecutionPolicy().python_deny_patterns),
        )
        self.runtime = AgentRuntime(
            self.ai_art_dir,
            self.output_dir,
            self.executor,
            policy,
            llm=self.llm,
            event_logger=self.event_logger,
            report_max_bytes=config.runtime_report_max_bytes,
        )

    def _materialize_hardlinks(self) -> None:
        sources = self.config.hardlink_sources or []
        for source in sources:
            target = self.links_dir / source.name
            hardlink_tree(source.resolve(), target)

    def run(self) -> Path:
        self.event_logger.emit("run_started", goal=self.config.goal, workdir=str(self.config.workdir))
        existing_artifacts = list(self.preexisting_artifacts)
        effective_goal = self.config.goal
        analyst_file: Path | None = None

        if self.config.analyst_enabled:
            analyst_result = self.analyst.build_initial_assignment(self.config.goal, existing_artifacts)
            effective_goal = analyst_result.refined_goal
            analyst_file = self.bmad.write_analyst_assignment(analyst_result.assignment_markdown)
            self.memory.append_markdown_memory(
                section_title="analyst-initial-assignment",
                content=analyst_result.assignment_markdown[:4000],
            )
            self.event_logger.emit(
                "analyst_assignment_created",
                mode=self.config.analyst_mode,
                file=str(analyst_file),
            )

        session = SessionContext(
            goal=effective_goal,
            workdir=str(self.config.workdir),
            ai_art_dir=str(self.ai_art_dir),
            output_dir=str(self.output_dir),
            existing_artifacts=existing_artifacts,
            metadata={"original_goal": self.config.goal, "analyst_enabled": self.config.analyst_enabled},
        )

        if existing_artifacts:
            self._analyze_previous_run(existing_artifacts)

        role_defs = load_effective_role_catalog(
            roles_json_path=self.config.roles_json_path,
            roles_md_path=self.config.roles_md_path,
        )
        self.bmad.write_effective_roles_catalog(
            {
                "source_json": str(self.config.roles_json_path) if self.config.roles_json_path else "config/roles_catalog.json",
                "source_md": str(self.config.roles_md_path) if self.config.roles_md_path else "config/roles_catalog.md",
                "roles": [
                    {
                        "slug": item.slug,
                        "kind": item.kind,
                        "name": item.name,
                        "raci": item.raci,
                        "purpose": item.purpose,
                        "tags": item.tags,
                        "keywords": item.keywords,
                        "terminal_command_modes": item.terminal_command_modes,
                    }
                    for item in role_defs
                ],
            }
        )

        roles = derive_roles_from_goal(
            effective_goal,
            existing_artifacts,
            roles_json_path=self.config.roles_json_path,
            roles_md_path=self.config.roles_md_path,
            llm=self.llm,
        )
        self.bmad.write_context_spec(session, roles)

        for idx, role in enumerate(roles):
            task = build_fma_a3_task(effective_goal, role, idx, llm=self.llm)
            self.bmad.write_task_spec(task, idx + 1)
            self.memory.append_markdown_memory(
                section_title=f"task:{task.owner}:{idx + 1}",
                content=(
                    f"{task.title}\n"
                    f"Focus: {task.focus}\n"
                    f"Assignment: {role.assignment}\n"
                    f"Specialization: {', '.join(role.specialization_tags) or 'general'}\n"
                    f"Plan: {task.a3_plan}"
                ),
            )
            if self.config.execute_agent_actions:
                self.runtime.execute_role_actions(role, effective_goal)

        mem0_status = self.memory.try_mem0_store(
            messages=[
                {
                    "role": "system",
                    "content": "Orchestrator session state",
                },
                {
                    "role": "user",
                    "content": effective_goal,
                },
            ]
        )

        health = self.executor.run("pwd")
        report_file = self.output_dir / "run_report.md"
        report_file.write_text(
            "\n".join(
                [
                    "# Run Report",
                    "",
                    f"- Original goal: {self.config.goal}",
                    f"- Effective goal: {effective_goal}",
                    f"- Workdir: {self.config.workdir}",
                    f"- Existing artifacts: {len(existing_artifacts)}",
                    f"- Roles created: {len(roles)}",
                    f"- Analyst enabled: {self.config.analyst_enabled}",
                    f"- Analyst mode: {self.config.analyst_mode}",
                    f"- Analyst file: {analyst_file if analyst_file else 'disabled'}",
                    f"- LLM enabled: {self.config.llm_enabled}",
                    f"- LLM provider: {self.config.llm_provider}",
                    f"- LLM model: {self.config.llm_model or 'not-set'}",
                    f"- LLM base_url: {self.config.llm_base_url or 'not-set'}",
                    f"- LLM available: {self.llm.is_available()}",
                    f"- Terminal trace: {self.config.trace_terminal}",
                    f"- Trace payloads: {self.config.trace_show_payload}",
                    f"- Mem0 status: {mem0_status}",
                    f"- Command rc: {health.returncode}",
                    "",
                    "## Command stdout",
                    "```",
                    (health.stdout or "").strip(),
                    "```",
                    "",
                    "## Command stderr",
                    "```",
                    (health.stderr or "").strip(),
                    "```",
                ]
            ),
            encoding="utf-8",
        )

        state_file = self.ai_art_dir / "state.json"
        state_file.write_text(
            json.dumps(
                {
                    "session_id": self.session_id,
                    "goal": effective_goal,
                    "original_goal": self.config.goal,
                    "analyst": {
                        "enabled": self.config.analyst_enabled,
                        "mode": self.config.analyst_mode,
                        "file": str(analyst_file) if analyst_file else None,
                    },
                    "llm": {
                        "enabled": self.config.llm_enabled,
                        "provider": self.config.llm_provider,
                        "model": self.config.llm_model,
                        "base_url": self.config.llm_base_url,
                        "available": self.llm.is_available(),
                        "context_window_tokens": self.config.llm_context_window_tokens,
                        "cpu_threads": self.config.llm_cpu_threads,
                    },
                    "workdir": str(self.config.workdir),
                    "existing_artifacts": existing_artifacts,
                    "roles": [
                        {
                            "name": role.name,
                            "raci": role.raci,
                            "purpose": role.purpose,
                            "assignment": role.assignment,
                            "specialization_tags": role.specialization_tags,
                            "default_terminal_commands": role.default_terminal_commands,
                            "terminal_command_modes": role.terminal_command_modes,
                            "default_python_snippets_count": len(role.default_python_snippets),
                        }
                        for role in roles
                    ],
                    "mem0_status": mem0_status,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

        self.event_logger.emit("run_completed", roles=len(roles), existing_artifacts=len(existing_artifacts))

        return report_file

    def _scan_files(self, root: Path) -> list[str]:
        if not root.exists():
            return []

        artifacts: list[str] = []
        for path in root.rglob("*"):
            if path.is_file():
                artifacts.append(str(path.relative_to(root)))
        return sorted(artifacts)

    def _analyze_previous_run(self, artifacts: list[str]) -> None:
        summary = self.ai_art_dir / "previous_artifacts_summary.md"
        lines = [
            "# Previous Artifacts Summary",
            "",
            "Найдены артефакты от предыдущих сессий. Они загружены в текущий контекст:",
            "",
        ]
        lines.extend(f"- {item}" for item in artifacts)
        summary.write_text("\n".join(lines) + "\n", encoding="utf-8")

        memory_excerpt = self.memory.read_markdown_memory()
        self.memory.append_markdown_memory(
            section_title="resume-context",
            content=f"Возобновление по {len(artifacts)} артефактам.\n\n{memory_excerpt[:2000]}",
        )
