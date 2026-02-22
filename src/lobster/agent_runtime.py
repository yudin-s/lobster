"""Runtime-исполнитель действий ролей: terminal/python/web-search и отчётность."""

from __future__ import annotations

import json
import time
import uuid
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
    input_requests_dir: Path = field(init=False)
    searcher: WebSearcher = field(init=False)

    def __post_init__(self) -> None:
        self.runtime_dir = self.ai_art_dir / "runtime"
        self.runtime_dir.mkdir(parents=True, exist_ok=True)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.input_requests_dir = self.runtime_dir / "input_requests"
        self.input_requests_dir.mkdir(parents=True, exist_ok=True)
        self.searcher = WebSearcher(cache_dir=self.runtime_dir / "web_search" / "cache")

    def _emit(self, event: str, **payload: object) -> None:
        if self.event_logger:
            self.event_logger.emit(event, **payload)

    def _create_input_request(self, role_name: str, command: str, stdout: str, stderr: str) -> str:
        request_id = str(uuid.uuid4())
        payload = {
            "request_id": request_id,
            "status": "pending",
            "role": role_name,
            "command": command,
            "prompt_stdout": stdout[:4000],
            "prompt_stderr": stderr[:4000],
            "created_at": time.time(),
            "attempts": [],
        }
        request_file = self.input_requests_dir / f"{request_id}.json"
        request_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return request_id

    def resolve_input_request(self, request_id: str, input_text: str) -> dict:
        request_file = self.input_requests_dir / f"{request_id}.json"
        if not request_file.exists():
            raise FileNotFoundError(f"Input request not found: {request_id}")

        payload = json.loads(request_file.read_text(encoding="utf-8"))
        if payload.get("status") != "pending":
            raise ValueError(f"Input request is not pending: {request_id}")

        command = str(payload.get("command", ""))
        role_name = str(payload.get("role", "interactive-role"))
        docker_mode = self.executor.image is not None
        if not self.policy.is_terminal_allowed(command, docker_mode=docker_mode):
            blocked = {
                "type": "terminal",
                "command": command,
                "returncode": 126,
                "stdout": "",
                "stderr": "blocked-by-policy",
            }
            payload["status"] = "blocked"
            payload.setdefault("attempts", []).append(blocked)
            request_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            self._append_runtime_report(f"{role_name}:input:{request_id}", [blocked])
            self._emit("terminal_input_blocked", role=role_name, request_id=request_id)
            return {"request_id": request_id, "status": "blocked", "result": blocked}

        started = time.monotonic()
        res = self.executor.run_with_input(command, input_text)
        duration_ms = int((time.monotonic() - started) * 1000)
        still_needs_input = res.returncode == 124 and "interactive-input-required" in ((res.stderr or "").lower())
        result = {
            "type": "terminal",
            "command": command,
            "duration_ms": duration_ms,
            "returncode": res.returncode,
            "needs_input": still_needs_input,
            "stdout": (res.stdout or "").strip()[:4000],
            "stderr": (res.stderr or "").strip()[:4000],
        }

        payload.setdefault("attempts", []).append(result)
        payload["status"] = "pending" if still_needs_input else "resolved"
        payload["resolved_at"] = time.time()
        request_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

        self._append_runtime_report(f"{role_name}:input:{request_id}", [result])
        self._emit(
            "terminal_input_resolved",
            role=role_name,
            request_id=request_id,
            returncode=res.returncode,
            needs_input=still_needs_input,
        )
        return {
            "request_id": request_id,
            "status": payload["status"],
            "result": result,
            "request_file": str(request_file),
        }

    def execute_role_actions(self, role: AgentRole, goal: str) -> dict:
        records: list[dict] = []
        docker_mode = self.executor.image is not None
        self._emit("role_actions_started", role=role.name, docker_mode=docker_mode)

        for command in role.default_terminal_commands:
            command_mode = role.terminal_command_modes.get(command, "non-interactive")
            non_interactive = command_mode != "interactive"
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
            res = self.executor.run(command, non_interactive=non_interactive)
            duration_ms = int((time.monotonic() - started) * 1000)
            self._emit("terminal_executed", role=role.name, command=command, returncode=res.returncode)
            needs_input = res.returncode == 124 and "interactive-input-required" in ((res.stderr or "").lower())
            request_id = ""
            if needs_input:
                request_id = self._create_input_request(
                    role_name=role.name,
                    command=command,
                    stdout=(res.stdout or ""),
                    stderr=(res.stderr or ""),
                )
                self._emit("terminal_input_requested", role=role.name, command=command)
            records.append(
                {
                    "type": "terminal",
                    "command": command,
                    "duration_ms": duration_ms,
                    "returncode": res.returncode,
                    "needs_input": needs_input,
                    "input_request_id": request_id,
                    "agent_follow_up": (
                        "Команда потребовала интерактивный ввод; используйте stdout/stderr и передайте требуемые "
                        f"кнопки/строки для повторного запуска (request_id={request_id})."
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
                if rec.get("input_request_id"):
                    lines.append(f"  - input_request_id: {rec['input_request_id']}")
                if rec.get("agent_follow_up"):
                    lines.append(f"  - follow_up: {rec['agent_follow_up']}")
            if rec.get("error"):
                lines.append(f"  - error: {rec['error'][:300]}")
        lines.append("")

        with report.open("a", encoding="utf-8") as stream:
            if report.stat().st_size == 0:
                stream.write("# Agent Runtime Report\n\n")
            stream.write("\n".join(lines) + "\n")
