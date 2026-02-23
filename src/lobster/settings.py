"""Типизированная загрузка YAML-настроек с поддержкой extends и deep-merge."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(slots=True)
class PathsSettings:
    workdir: str | None = None
    hardlink_sources: list[str] = field(default_factory=list)


@dataclass(slots=True)
class CatalogSettings:
    roles_json: str | None = None
    roles_md: str | None = None


@dataclass(slots=True)
class RuntimeSettings:
    docker_image: str | None = None
    execute_agent_actions: bool = True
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


@dataclass(slots=True)
class PolicySettings:
    unrestricted_in_docker: bool = False
    allow_command_patterns: list[str] = field(default_factory=list)
    deny_command_patterns: list[str] = field(default_factory=list)
    allow_python: bool = False
    python_allow_patterns: list[str] = field(default_factory=list)
    python_deny_patterns: list[str] = field(default_factory=list)


@dataclass(slots=True)
class AnalystSettings:
    enabled: bool = True
    mode: str = "ultra-thinking"


@dataclass(slots=True)
class LLMSettings:
    enabled: bool = False
    provider: str = "openai-compatible"
    model: str | None = None
    base_url: str | None = None
    api_key_env: str | None = None
    timeout_sec: int = 120
    temperature: float = 0.2
    max_tokens: int = 1600
    context_window_tokens: int = 8192
    cpu_threads: int | None = None


@dataclass(slots=True)
class ObservabilitySettings:
    terminal_trace: bool = False
    trace_show_payload: bool = False
    trace_payload_max_chars: int = 400


@dataclass(slots=True)
class AppSettings:
    goal: str | None = None
    paths: PathsSettings = field(default_factory=PathsSettings)
    catalog: CatalogSettings = field(default_factory=CatalogSettings)
    runtime: RuntimeSettings = field(default_factory=RuntimeSettings)
    policy: PolicySettings = field(default_factory=PolicySettings)
    analyst: AnalystSettings = field(default_factory=AnalystSettings)
    llm: LLMSettings = field(default_factory=LLMSettings)
    observability: ObservabilitySettings = field(default_factory=ObservabilitySettings)


def default_settings_path() -> Path:
    project_root = Path(__file__).resolve().parents[2]
    return project_root / "config" / "settings.yaml"


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _deep_merge(base: dict[str, Any], overlay: dict[str, Any]) -> dict[str, Any]:
    merged: dict[str, Any] = dict(base)
    for key, value in overlay.items():
        if key in merged and isinstance(merged[key], dict) and isinstance(value, dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def _load_raw_settings(path: Path, visited: set[Path] | None = None) -> dict[str, Any]:
    try:
        import yaml
    except ImportError as exc:
        raise RuntimeError("PyYAML is required. Install dependencies: pip install -e .") from exc

    resolved = path.expanduser().resolve()
    if visited is None:
        visited = set()
    if resolved in visited:
        raise ValueError(f"Circular settings extends detected: {resolved}")
    visited.add(resolved)

    if not resolved.exists():
        return {}

    payload = yaml.safe_load(resolved.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        return {}

    extends_value = payload.get("extends")
    current = dict(payload)
    current.pop("extends", None)

    if not extends_value:
        return current

    extends_items = extends_value if isinstance(extends_value, list) else [extends_value]
    merged_base: dict[str, Any] = {}
    for item in extends_items:
        base_path = Path(str(item))
        if not base_path.is_absolute():
            base_path = (resolved.parent / base_path).resolve()
        base_payload = _load_raw_settings(base_path, visited=visited)
        merged_base = _deep_merge(merged_base, base_payload)

    return _deep_merge(merged_base, current)


def _as_str_or_none(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _as_list_str(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item) for item in value]


def _validate_runtime(runtime: RuntimeSettings) -> RuntimeSettings:
    if runtime.command_timeout_sec < 1:
        runtime.command_timeout_sec = 1
    if runtime.docker_pids_limit is not None and runtime.docker_pids_limit < 1:
        runtime.docker_pids_limit = 1
    if runtime.runtime_report_max_bytes < 4096:
        runtime.runtime_report_max_bytes = 4096
    if runtime.memory_max_bytes < 4096:
        runtime.memory_max_bytes = 4096
    return runtime


def _validate_llm(llm: LLMSettings) -> LLMSettings:
    if llm.timeout_sec < 5:
        llm.timeout_sec = 5
    if llm.max_tokens < 128:
        llm.max_tokens = 128
    if llm.context_window_tokens < 2048:
        llm.context_window_tokens = 2048
    if llm.cpu_threads is not None and llm.cpu_threads < 1:
        llm.cpu_threads = 1
    if llm.temperature < 0:
        llm.temperature = 0.0
    if llm.temperature > 2:
        llm.temperature = 2.0
    return llm


def _validate_observability(observability: ObservabilitySettings) -> ObservabilitySettings:
    if observability.trace_payload_max_chars < 80:
        observability.trace_payload_max_chars = 80
    return observability


def _from_dict(payload: dict[str, Any]) -> AppSettings:
    paths_data = _as_dict(payload.get("paths"))
    catalog_data = _as_dict(payload.get("catalog"))
    runtime_data = _as_dict(payload.get("runtime"))
    policy_data = _as_dict(payload.get("policy"))
    analyst_data = _as_dict(payload.get("analyst"))
    llm_data = _as_dict(payload.get("llm"))
    observability_data = _as_dict(payload.get("observability"))

    app = AppSettings(
        goal=_as_str_or_none(payload.get("goal")),
        paths=PathsSettings(
            workdir=_as_str_or_none(paths_data.get("workdir") or payload.get("workdir")),
            hardlink_sources=_as_list_str(paths_data.get("hardlink_sources")),
        ),
        catalog=CatalogSettings(
            roles_json=_as_str_or_none(catalog_data.get("roles_json")),
            roles_md=_as_str_or_none(catalog_data.get("roles_md")),
        ),
        runtime=_validate_runtime(
            RuntimeSettings(
                docker_image=_as_str_or_none(runtime_data.get("docker_image")),
                execute_agent_actions=bool(runtime_data.get("execute_agent_actions", True)),
                command_timeout_sec=int(runtime_data.get("command_timeout_sec", 60)),
                docker_cpus=_as_str_or_none(runtime_data.get("docker_cpus")),
                docker_memory=_as_str_or_none(runtime_data.get("docker_memory")),
                docker_pids_limit=(
                    int(runtime_data["docker_pids_limit"])
                    if runtime_data.get("docker_pids_limit") is not None
                    else None
                ),
                docker_network=_as_str_or_none(runtime_data.get("docker_network")),
                docker_read_only=bool(runtime_data.get("docker_read_only", False)),
                docker_user=_as_str_or_none(runtime_data.get("docker_user")),
                docker_cap_drop_all=bool(runtime_data.get("docker_cap_drop_all", True)),
                runtime_report_max_bytes=int(runtime_data.get("runtime_report_max_bytes", 262_144)),
                memory_max_bytes=int(runtime_data.get("memory_max_bytes", 262_144)),
            )
        ),
        policy=PolicySettings(
            unrestricted_in_docker=bool(policy_data.get("unrestricted_in_docker", False)),
            allow_command_patterns=_as_list_str(policy_data.get("allow_command_patterns")),
            deny_command_patterns=_as_list_str(policy_data.get("deny_command_patterns")),
            allow_python=bool(policy_data.get("allow_python", False)),
            python_allow_patterns=_as_list_str(policy_data.get("python_allow_patterns")),
            python_deny_patterns=_as_list_str(policy_data.get("python_deny_patterns")),
        ),
        analyst=AnalystSettings(
            enabled=bool(analyst_data.get("enabled", True)),
            mode=_as_str_or_none(analyst_data.get("mode")) or "ultra-thinking",
        ),
        llm=_validate_llm(
            LLMSettings(
                enabled=bool(llm_data.get("enabled", False)),
                provider=_as_str_or_none(llm_data.get("provider")) or "openai-compatible",
                model=_as_str_or_none(llm_data.get("model")),
                base_url=_as_str_or_none(llm_data.get("base_url")),
                api_key_env=_as_str_or_none(llm_data.get("api_key_env")),
                timeout_sec=int(llm_data.get("timeout_sec", 120)),
                temperature=float(llm_data.get("temperature", 0.2)),
                max_tokens=int(llm_data.get("max_tokens", 1600)),
                context_window_tokens=int(llm_data.get("context_window_tokens", 8192)),
                cpu_threads=(
                    int(llm_data["cpu_threads"])
                    if llm_data.get("cpu_threads") is not None
                    else None
                ),
            )
        ),
        observability=_validate_observability(
            ObservabilitySettings(
                terminal_trace=bool(observability_data.get("terminal_trace", False)),
                trace_show_payload=bool(observability_data.get("trace_show_payload", False)),
                trace_payload_max_chars=int(observability_data.get("trace_payload_max_chars", 400)),
            )
        ),
    )
    return app


def load_settings(path: Path | None) -> AppSettings:
    if path is None:
        path = default_settings_path()

    payload = _load_raw_settings(path)
    if not payload:
        return AppSettings()
    return _from_dict(payload)
