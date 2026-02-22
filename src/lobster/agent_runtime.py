"""Runtime-исполнитель действий ролей: terminal/python/web-search и отчётность."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path

from lobster.docker_exec import DockerCommandExecutor
from lobster.events import EventLogger
from lobster.models import AgentRole
from lobster.security import ExecutionPolicy
from lobster.web_search import WebSearcher


@dataclass(slots=True)
class AgentRuntime:
    ai_art_dir: Path
    output_dir: Path
    executor: DockerCommandExecutor
    policy: ExecutionPolicy
    event_logger: EventLogger | None = None
    report_max_bytes: int = 262_144
    runtime_dir: Path = field(init=False)
    searcher: WebSearcher = field(init=False)

    def __post_init__(self) -> None:
        self.runtime_dir = self.ai_art_dir / "runtime"
        self.runtime_dir.mkdir(parents=True, exist_ok=True)
        self.searcher = WebSearcher(cache_dir=self.runtime_dir / "web_search" / "cache")

    def _emit(self, event: str, **payload: object) -> None:
        if self.event_logger:
            self.event_logger.emit(event, **payload)

    def execute_role_actions(self, role: AgentRole, goal: str) -> dict:
        records: list[dict] = []
        docker_mode = self.executor.image is not None
        self._emit("role_actions_started", role=role.name, docker_mode=docker_mode)

        for command in role.default_terminal_commands:
            if not self.policy.is_terminal_allowed(command, docker_mode=docker_mode):
                self._emit("terminal_blocked", role=role.name, command=command)
                records.append(
                    {
                        "type": "terminal",
                        "command": command,
                        "returncode": 126,
                        "stdout": "",
                        "stderr": "blocked-by-policy",
                    }
                )
                continue
            started = time.monotonic()
            res = self.executor.run(command)
            duration_ms = int((time.monotonic() - started) * 1000)
            self._emit("terminal_executed", role=role.name, command=command, returncode=res.returncode)
            needs_input = res.returncode == 124 and "interactive-input-required" in ((res.stderr or "").lower())
            if needs_input:
                self._emit("terminal_input_requested", role=role.name, command=command)
            records.append(
                {
                    "type": "terminal",
                    "command": command,
                    "duration_ms": duration_ms,
                    "returncode": res.returncode,
                    "needs_input": needs_input,
                    "agent_follow_up": (
                        "Команда могла ожидать интерактивный ввод; используйте stdout/stderr и передайте требуемые "
                        "кнопки/строки для повторного запуска."
                        if needs_input
                        else ""
                    ),
                    "stdout": (res.stdout or "").strip()[:4000],
                    "stderr": (res.stderr or "").strip()[:4000],
                }
            )

        snippets = list(role.default_python_snippets)
        if not snippets:
            snippets = [
                (
                    "from pathlib import Path\n"
                    "import json\n"
                    f"p=Path('ai_art/runtime/{role.name}_auto.json')\n"
                    "p.parent.mkdir(parents=True, exist_ok=True)\n"
                    f"p.write_text(json.dumps({{'role': '{role.name}', 'goal': {goal!r}}}, ensure_ascii=False, indent=2), encoding='utf-8')"
                )
            ]

        for snippet in snippets:
            if not self.policy.is_python_allowed(snippet=snippet, docker_mode=docker_mode):
                self._emit("python_blocked", role=role.name)
                records.append(
                    {
                        "type": "python",
                        "snippet": snippet[:400],
                        "returncode": 126,
                        "stdout": "",
                        "stderr": "blocked-by-policy-python",
                    }
                )
                continue
            started = time.monotonic()
            res = self.executor.run_python(snippet)
            duration_ms = int((time.monotonic() - started) * 1000)
            self._emit("python_executed", role=role.name, returncode=res.returncode)
            records.append(
                {
                    "type": "python",
                    "snippet": snippet[:400],
                    "duration_ms": duration_ms,
                    "returncode": res.returncode,
                    "stdout": (res.stdout or "").strip()[:4000],
                    "stderr": (res.stderr or "").strip()[:4000],
                }
            )

        queries = list(role.default_web_queries)
        if not queries:
            queries = [f"{goal} {role.name}"]

        web_dir = self.runtime_dir / "web_search"
        web_dir.mkdir(parents=True, exist_ok=True)
        web_file = web_dir / f"{role.name}.md"
        web_lines = [f"# Web Search Results: {role.name}", ""]
        for query in queries[:3]:
            started = time.monotonic()
            result = self.searcher.search(query)
            duration_ms = int((time.monotonic() - started) * 1000)
            self._emit(
                "web_search_executed",
                role=role.name,
                query=query,
                items=len(result.items),
                has_error=bool(result.error),
                duration_ms=duration_ms,
            )
            records.append(
                {
                    "type": "web-search",
                    "query": query,
                    "duration_ms": duration_ms,
                    "items": len(result.items),
                    "error": result.error or "",
                }
            )
            web_lines.append(f"## Query: {query}")
            if result.error:
                web_lines.append(f"- Error: {result.error}")
                web_lines.append("")
                continue
            if not result.items:
                web_lines.append("- No results")
                web_lines.append("")
                continue
            for item in result.items:
                web_lines.append(f"- [{item['title']}]({item['url']})")
            web_lines.append("")
        web_file.write_text("\n".join(web_lines), encoding="utf-8")

        role_runtime_file = self.runtime_dir / f"{role.name}.json"
        role_runtime_file.write_text(
            json.dumps(
                {
                    "role": role.name,
                    "assignment": role.assignment,
                    "goal": goal,
                    "actions": records,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

        self._append_runtime_report(role.name, records)
        self._emit("role_actions_completed", role=role.name, steps=len(records))
        return {"role": role.name, "actions": records, "file": str(role_runtime_file)}

    def _append_runtime_report(self, role_name: str, records: list[dict]) -> None:
        report = self.output_dir / "agent_runtime_report.md"
        if report.exists() and report.stat().st_size > self.report_max_bytes:
            report.write_text("# Agent Runtime Report\n\n", encoding="utf-8")

        lines = [f"## {role_name}", ""]
        for idx, rec in enumerate(records, start=1):
            lines.append(f"- Step {idx}: {rec.get('type', 'unknown')} rc={rec.get('returncode', 'n/a')}")
            if rec.get("command"):
                lines.append(f"  - command: `{rec['command']}`")
            if rec.get("query"):
                lines.append(f"  - query: {rec['query']}")
            if rec.get("stderr"):
                lines.append(f"  - stderr: {rec['stderr'][:300]}")
            if rec.get("needs_input"):
                lines.append("  - needs_input: true")
                if rec.get("agent_follow_up"):
                    lines.append(f"  - follow_up: {rec['agent_follow_up']}")
            if rec.get("error"):
                lines.append(f"  - error: {rec['error'][:300]}")
        lines.append("")

        with report.open("a", encoding="utf-8") as stream:
            if report.stat().st_size == 0:
                stream.write("# Agent Runtime Report\n\n")
            stream.write("\n".join(lines) + "\n")
