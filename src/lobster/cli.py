"""CLI-точка входа: парсинг аргументов, профилей и запуск оркестратора."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

from lobster.agent_runtime import AgentRuntime
from lobster.docker_exec import DockerCommandExecutor
from lobster.events import EventLogger
from lobster.orchestrator import LocalOrchestrator, OrchestratorConfig
from lobster.raci import validate_role_catalog_files
from lobster.security import ExecutionPolicy
from lobster.settings import default_settings_path, load_settings


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="lobster-orchestrator",
        description="Local dynamic multi-agent orchestrator",
    )
    parser.add_argument("--settings", default=None, help="Путь к YAML-файлу настроек")
    parser.add_argument(
        "--black-box",
        action="store_true",
        help="Явно включить режим black-box (по умолчанию уже включен)",
    )
    parser.add_argument(
        "--classic-run",
        action="store_true",
        help="Отключить black-box и выполнить классический запуск",
    )
    parser.add_argument(
        "--profile",
        choices=["dev", "ci", "strict"],
        default=None,
        help="Профиль запуска с преднастроенными guardrails",
    )
    parser.add_argument("--goal", required=False, default=None, help="Основная цель запуска")
    parser.add_argument("--workdir", required=False, default=None, help="Рабочая директория с артефактами")
    parser.add_argument(
        "--no-analyst-prepass",
        action="store_true",
        help="Отключить pre-run агента-аналитика",
    )
    parser.add_argument(
        "--analyst-mode",
        choices=["ultra-thinking", "standard"],
        default=None,
        help="Режим аналитика перед запуском оркестратора",
    )
    parser.add_argument(
        "--docker-image",
        required=False,
        default=None,
        help="Docker image для изолированного запуска команд",
    )
    parser.add_argument(
        "--hardlink-source",
        action="append",
        default=None,
        help="Путь к вспомогательному проекту/папке для подключения в workdir через hardlink",
    )
    parser.add_argument(
        "--roles-json",
        default=None,
        help="Путь к JSON-каталогу ролей",
    )
    parser.add_argument(
        "--roles-md",
        default=None,
        help="Путь к Markdown-каталогу ролей (overlay)",
    )
    parser.add_argument(
        "--no-agent-actions",
        action="store_true",
        help="Отключить выполнение terminal/python действий агентами",
    )
    parser.add_argument(
        "--restricted-in-docker",
        action="store_true",
        help="Включить policy-ограничения даже при запуске через Docker",
    )
    parser.add_argument(
        "--allow-command-pattern",
        action="append",
        default=None,
        help="Шаблон разрешенных terminal-команд (fnmatch)",
    )
    parser.add_argument(
        "--deny-command-pattern",
        action="append",
        default=None,
        help="Шаблон запрещенных terminal-команд (fnmatch)",
    )
    parser.add_argument(
        "--allow-python",
        action="store_true",
        help="Разрешить выполнение Python-сниппетов агентами",
    )
    parser.add_argument(
        "--python-allow-pattern",
        action="append",
        default=None,
        help="Regex-паттерн разрешенного Python-сниппета",
    )
    parser.add_argument(
        "--python-deny-pattern",
        action="append",
        default=None,
        help="Regex-паттерн запрещенного Python-сниппета",
    )
    parser.add_argument(
        "--command-timeout-sec",
        type=int,
        default=None,
        help="Таймаут выполнения terminal/python-команд в секундах",
    )
    parser.add_argument("--docker-cpus", default=None, help="Ограничение CPU для Docker (например 1.0)")
    parser.add_argument("--docker-memory", default=None, help="Ограничение памяти для Docker (например 512m)")
    parser.add_argument("--docker-pids-limit", type=int, default=None, help="Лимит процессов в Docker")
    parser.add_argument("--docker-network", default=None, help="Docker network режим (например none)")
    parser.add_argument(
        "--docker-read-only",
        action="store_true",
        help="Запускать Docker-контейнер с read-only rootfs",
    )
    parser.add_argument("--docker-user", default=None, help="Пользователь в Docker-контейнере (uid:gid)")
    parser.add_argument("--runtime-report-max-bytes", type=int, default=None, help="Лимит размера output/agent_runtime_report.md")
    parser.add_argument("--memory-max-bytes", type=int, default=None, help="Лимит размера ai_art/memory/agent_memory.md")
    parser.add_argument(
        "--docker-keep-caps",
        action="store_true",
        help="Не удалять Linux capabilities в Docker (иначе --cap-drop ALL)",
    )
    parser.add_argument(
        "--validate-catalog",
        action="store_true",
        help="Провалидировать роли (JSON/MD) и завершить выполнение",
    )
    parser.add_argument(
        "--resolve-input-request",
        default=None,
        help="ID pending input-request для повторного запуска команды с интерактивным вводом",
    )
    parser.add_argument(
        "--input-text",
        default=None,
        help="Строка/кнопки интерактивного ввода для --resolve-input-request",
    )
    parser.add_argument(
        "--input-file",
        default=None,
        help="Файл с интерактивным вводом для --resolve-input-request",
    )
    return parser


def _slugify(text: str, max_len: int = 48) -> str:
    raw = text.strip().lower()
    raw = re.sub(r"[^a-zA-Z0-9а-яА-ЯёЁ]+", "-", raw)
    raw = re.sub(r"-+", "-", raw).strip("-")
    return (raw or "goal")[:max_len]


def _default_blackbox_workdir(goal: str) -> Path:
    project_root = Path(__file__).resolve().parents[2]
    return project_root / "workdir"


def _write_blackbox_manifest(workdir: Path, goal: str, report: Path) -> Path:
    output_dir = workdir / "output"
    output_dir.mkdir(parents=True, exist_ok=True)

    checks: dict[str, bool] = {
        "analyst_assignment": (workdir / "ai_art" / "specs" / "analyst_initial_assignment.md").exists(),
        "runtime_report": (output_dir / "agent_runtime_report.md").exists(),
        "frontend_package": (workdir / "app" / "frontend" / "package.json").exists(),
        "backend_package": (workdir / "app" / "backend" / "package.json").exists(),
        "frontend_page": (workdir / "app" / "frontend" / "app" / "page.tsx").exists(),
        "backend_entries_controller": (workdir / "app" / "backend" / "src" / "entries.controller.ts").exists(),
    }

    payload: dict[str, Any] = {
        "mode": "black-box",
        "goal": goal,
        "workdir": str(workdir),
        "report": str(report),
        "checks": checks,
        "success": all(checks.values()),
        "next_steps": {
            "frontend_build": "docker run --rm -v <workdir>:/workspace -w /workspace/app/frontend node:20-bookworm npm run build",
            "backend_build": "docker run --rm -v <workdir>:/workspace -w /workspace/app/backend node:20-bookworm npm run build",
        },
    }
    manifest = output_dir / "blackbox_result.json"
    manifest.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


def main() -> None:
    args = build_parser().parse_args()
    black_box_mode = not args.classic_run

    if black_box_mode and not args.settings:
        project_root = Path(__file__).resolve().parents[2]
        settings_path = (project_root / "config" / "settings" / "full_llm_docker.yaml").resolve()
    else:
        settings_path = Path(args.settings).expanduser().resolve() if args.settings else default_settings_path()
    settings = load_settings(settings_path)

    roles_json_value = args.roles_json or settings.catalog.roles_json
    roles_md_value = args.roles_md or settings.catalog.roles_md

    if args.validate_catalog:
        validate_role_catalog_files(
            roles_json_path=Path(roles_json_value).expanduser().resolve() if roles_json_value else None,
            roles_md_path=Path(roles_md_value).expanduser().resolve() if roles_md_value else None,
        )
        print("Role catalog validation: OK")
        return

    workdir_value = args.workdir or settings.paths.workdir
    if black_box_mode and not args.workdir:
        goal_for_path = args.goal or settings.goal or "goal"
        workdir_value = str(_default_blackbox_workdir(goal_for_path))
    if args.resolve_input_request:
        if not workdir_value:
            raise SystemExit("Workdir is required for --resolve-input-request.")
        input_text = args.input_text
        if args.input_file:
            input_text = Path(args.input_file).expanduser().resolve().read_text(encoding="utf-8")
        if input_text is None:
            raise SystemExit("Provide --input-text or --input-file with --resolve-input-request.")

        unrestricted_in_docker = (
            False if args.restricted_in_docker else settings.policy.unrestricted_in_docker
        )
        allow_patterns = args.allow_command_pattern
        if allow_patterns is None:
            allow_patterns = list(settings.policy.allow_command_patterns or [])
        deny_patterns = args.deny_command_pattern
        if deny_patterns is None:
            deny_patterns = list(settings.policy.deny_command_patterns or [])
        allow_python = True if args.allow_python else settings.policy.allow_python
        python_allow_patterns = args.python_allow_pattern
        if python_allow_patterns is None:
            python_allow_patterns = list(settings.policy.python_allow_patterns or [])
        python_deny_patterns = args.python_deny_pattern
        if python_deny_patterns is None:
            python_deny_patterns = list(settings.policy.python_deny_patterns or [])

        command_timeout_sec = args.command_timeout_sec
        if command_timeout_sec is None:
            command_timeout_sec = settings.runtime.command_timeout_sec

        docker_image = args.docker_image if args.docker_image is not None else settings.runtime.docker_image
        docker_cpus = args.docker_cpus if args.docker_cpus is not None else settings.runtime.docker_cpus
        docker_memory = args.docker_memory if args.docker_memory is not None else settings.runtime.docker_memory
        docker_pids_limit = args.docker_pids_limit
        if docker_pids_limit is None:
            docker_pids_limit = settings.runtime.docker_pids_limit
        docker_network = args.docker_network if args.docker_network is not None else settings.runtime.docker_network
        docker_read_only = True if args.docker_read_only else settings.runtime.docker_read_only
        docker_user = args.docker_user if args.docker_user is not None else settings.runtime.docker_user
        docker_cap_drop_all = False if args.docker_keep_caps else settings.runtime.docker_cap_drop_all

        profile = args.profile
        if profile == "ci":
            unrestricted_in_docker = False
            allow_python = False
            command_timeout_sec = min(command_timeout_sec, 30)
            docker_network = "none"
            docker_cap_drop_all = True
        elif profile == "strict":
            unrestricted_in_docker = False
            allow_python = False
            command_timeout_sec = min(command_timeout_sec, 30)
            docker_network = docker_network or "none"
            docker_read_only = True
            docker_cap_drop_all = True

        workdir = Path(workdir_value).expanduser().resolve()
        executor = DockerCommandExecutor(
            workdir,
            image=docker_image,
            timeout_sec=max(1, int(command_timeout_sec)),
            docker_cpus=str(docker_cpus) if docker_cpus else None,
            docker_memory=str(docker_memory) if docker_memory else None,
            docker_pids_limit=int(docker_pids_limit) if docker_pids_limit is not None else None,
            docker_network=str(docker_network) if docker_network else None,
            docker_read_only=docker_read_only,
            docker_user=str(docker_user) if docker_user else None,
            docker_cap_drop_all=docker_cap_drop_all,
        )
        policy = ExecutionPolicy(
            unrestricted_in_docker=unrestricted_in_docker,
            terminal_allow_patterns=list(allow_patterns),
            terminal_deny_patterns=list(deny_patterns) if deny_patterns else ExecutionPolicy().terminal_deny_patterns,
            allow_python=allow_python,
            python_allow_patterns=list(python_allow_patterns),
            python_deny_patterns=list(python_deny_patterns) if python_deny_patterns else ExecutionPolicy().python_deny_patterns,
        )
        runtime = AgentRuntime(
            ai_art_dir=workdir / "ai_art",
            output_dir=workdir / "output",
            executor=executor,
            policy=policy,
            event_logger=EventLogger(
                workdir / "ai_art" / "runtime" / "events.jsonl",
                "input-resolver",
                stream_to_stdout=settings.observability.terminal_trace,
                show_payload=settings.observability.trace_show_payload,
                payload_max_chars=settings.observability.trace_payload_max_chars,
            ),
            report_max_bytes=settings.runtime.runtime_report_max_bytes,
        )
        result = runtime.resolve_input_request(args.resolve_input_request, input_text)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return

    goal = args.goal or settings.goal
    if not goal:
        raise SystemExit("Goal is required. Set --goal or 'goal' in settings YAML.")
    if not workdir_value:
        raise SystemExit("Workdir is required. Set --workdir or 'paths.workdir' in settings YAML.")

    hardlink_values = args.hardlink_source
    if hardlink_values is None:
        hardlink_values = settings.paths.hardlink_sources or []

    docker_image = args.docker_image if args.docker_image is not None else settings.runtime.docker_image
    if black_box_mode and not docker_image:
        raise SystemExit(
            "Black-box mode requires Docker image in YAML (runtime.docker_image). "
            "Set it in config/settings/full_llm_docker.yaml or pass --settings with docker_image."
        )
    analyst_enabled = False if args.no_analyst_prepass else settings.analyst.enabled
    analyst_mode = args.analyst_mode or settings.analyst.mode
    execute_agent_actions = (
        False if args.no_agent_actions else settings.runtime.execute_agent_actions
    )

    unrestricted_in_docker = (
        False if args.restricted_in_docker else settings.policy.unrestricted_in_docker
    )
    allow_patterns = args.allow_command_pattern
    if allow_patterns is None:
        allow_patterns = list(settings.policy.allow_command_patterns or [])

    deny_patterns = args.deny_command_pattern
    if deny_patterns is None:
        deny_patterns = list(settings.policy.deny_command_patterns or [])

    allow_python = True if args.allow_python else settings.policy.allow_python
    python_allow_patterns = args.python_allow_pattern
    if python_allow_patterns is None:
        python_allow_patterns = list(settings.policy.python_allow_patterns or [])

    python_deny_patterns = args.python_deny_pattern
    if python_deny_patterns is None:
        python_deny_patterns = list(settings.policy.python_deny_patterns or [])

    command_timeout_sec = args.command_timeout_sec
    if command_timeout_sec is None:
        command_timeout_sec = settings.runtime.command_timeout_sec

    docker_cpus = args.docker_cpus if args.docker_cpus is not None else settings.runtime.docker_cpus
    docker_memory = args.docker_memory if args.docker_memory is not None else settings.runtime.docker_memory
    docker_pids_limit = args.docker_pids_limit
    if docker_pids_limit is None:
        docker_pids_limit = settings.runtime.docker_pids_limit

    docker_network = args.docker_network if args.docker_network is not None else settings.runtime.docker_network
    docker_read_only = True if args.docker_read_only else settings.runtime.docker_read_only
    docker_user = args.docker_user if args.docker_user is not None else settings.runtime.docker_user
    docker_cap_drop_all = False if args.docker_keep_caps else settings.runtime.docker_cap_drop_all
    runtime_report_max_bytes = args.runtime_report_max_bytes
    if runtime_report_max_bytes is None:
        runtime_report_max_bytes = settings.runtime.runtime_report_max_bytes
    memory_max_bytes = args.memory_max_bytes
    if memory_max_bytes is None:
        memory_max_bytes = settings.runtime.memory_max_bytes

    profile = args.profile
    if profile == "dev":
        pass
    elif profile == "ci":
        analyst_enabled = False
        execute_agent_actions = False
        unrestricted_in_docker = False
        allow_python = False
        command_timeout_sec = min(command_timeout_sec, 30)
        docker_network = "none"
        docker_cap_drop_all = True
    elif profile == "strict":
        unrestricted_in_docker = False
        allow_python = False
        command_timeout_sec = min(command_timeout_sec, 30)
        docker_network = docker_network or "none"
        docker_read_only = True
        docker_cap_drop_all = True

    config = OrchestratorConfig(
        goal=goal,
        workdir=Path(workdir_value).expanduser().resolve(),
        docker_image=docker_image,
        hardlink_sources=[Path(item).expanduser().resolve() for item in hardlink_values],
        roles_json_path=Path(roles_json_value).expanduser().resolve() if roles_json_value else None,
        roles_md_path=Path(roles_md_value).expanduser().resolve() if roles_md_value else None,
        execute_agent_actions=execute_agent_actions,
        unrestricted_in_docker=unrestricted_in_docker,
        terminal_allow_patterns=list(allow_patterns),
        terminal_deny_patterns=list(deny_patterns) if deny_patterns else None,
        allow_python=allow_python,
        python_allow_patterns=list(python_allow_patterns),
        python_deny_patterns=list(python_deny_patterns) if python_deny_patterns else None,
        command_timeout_sec=max(1, int(command_timeout_sec)),
        docker_cpus=str(docker_cpus) if docker_cpus else None,
        docker_memory=str(docker_memory) if docker_memory else None,
        docker_pids_limit=int(docker_pids_limit) if docker_pids_limit is not None else None,
        docker_network=str(docker_network) if docker_network else None,
        docker_read_only=docker_read_only,
        docker_user=str(docker_user) if docker_user else None,
        docker_cap_drop_all=docker_cap_drop_all,
        runtime_report_max_bytes=max(4096, int(runtime_report_max_bytes)),
        memory_max_bytes=max(4096, int(memory_max_bytes)),
        analyst_enabled=analyst_enabled,
        analyst_mode=analyst_mode,
        llm_enabled=settings.llm.enabled,
        llm_provider=settings.llm.provider,
        llm_model=settings.llm.model,
        llm_base_url=settings.llm.base_url,
        llm_api_key_env=settings.llm.api_key_env,
        llm_timeout_sec=max(5, int(settings.llm.timeout_sec)),
        llm_temperature=float(settings.llm.temperature),
        llm_max_tokens=max(128, int(settings.llm.max_tokens)),
        llm_context_window_tokens=max(2048, int(settings.llm.context_window_tokens)),
        llm_cpu_threads=(int(settings.llm.cpu_threads) if settings.llm.cpu_threads is not None else None),
        trace_terminal=settings.observability.terminal_trace,
        trace_show_payload=settings.observability.trace_show_payload,
        trace_payload_max_chars=max(80, int(settings.observability.trace_payload_max_chars)),
    )
    report = LocalOrchestrator(config).run()
    if black_box_mode:
        manifest = _write_blackbox_manifest(config.workdir, goal, report)
        print(f"Black-box run complete. Report: {report}")
        print(f"Black-box result: {manifest}")
    else:
        print(f"Run complete. Report: {report}")


if __name__ == "__main__":
    main()
