from __future__ import annotations

import json
import subprocess
from pathlib import Path

from lobster.agent_runtime import AgentRuntime
from lobster.models import AgentRole
from lobster.security import ExecutionPolicy
from lobster.web_search import WebSearchResult


class FakeSearcher:
    def search(self, query: str, limit: int = 5) -> WebSearchResult:
        return WebSearchResult(query=query, items=[])


class FakeExecutor:
    def __init__(self) -> None:
        self.image = None
        self.input_calls: list[tuple[str, str]] = []

    def run(self, command: str, *, non_interactive: bool = True) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(
            args=["sh", "-lc", command],
            returncode=124,
            stdout="Enter your choice:",
            stderr="interactive-input-required: waiting for input",
        )

    def run_with_input(self, command: str, input_text: str) -> subprocess.CompletedProcess[str]:
        self.input_calls.append((command, input_text))
        return subprocess.CompletedProcess(
            args=["sh", "-lc", command],
            returncode=0,
            stdout="done",
            stderr="",
        )

    def run_python(self, code: str) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(args=["python3", "-c", code], returncode=0, stdout="", stderr="")


def _build_role() -> AgentRole:
    return AgentRole(
        name="test-role",
        purpose="test",
        raci="R",
        responsibilities=["test"],
        assignment="run interactive command",
        system_prompt="test",
        specialization_tags=["test"],
        default_terminal_commands=["read value"],
        default_python_snippets=[],
        default_web_queries=[],
    )


def test_execute_role_actions_creates_input_request(tmp_path: Path) -> None:
    runtime = AgentRuntime(
        ai_art_dir=tmp_path / "ai_art",
        output_dir=tmp_path / "output",
        executor=FakeExecutor(),
        policy=ExecutionPolicy(unrestricted_in_docker=False, allow_python=False),
    )
    runtime.searcher = FakeSearcher()

    result = runtime.execute_role_actions(_build_role(), "goal")
    terminal_records = [item for item in result["actions"] if item.get("type") == "terminal"]
    assert terminal_records
    assert terminal_records[0].get("needs_input") is True
    request_id = terminal_records[0].get("input_request_id")
    assert request_id

    request_file = runtime.input_requests_dir / f"{request_id}.json"
    assert request_file.exists()
    payload = json.loads(request_file.read_text(encoding="utf-8"))
    assert payload["status"] == "pending"
    assert payload["command"] == "read value"


def test_resolve_input_request_replays_command_with_input(tmp_path: Path) -> None:
    executor = FakeExecutor()
    runtime = AgentRuntime(
        ai_art_dir=tmp_path / "ai_art",
        output_dir=tmp_path / "output",
        executor=executor,
        policy=ExecutionPolicy(unrestricted_in_docker=False, allow_python=False),
    )

    request_id = runtime._create_input_request(
        role_name="test-role",
        command="read value",
        stdout="Enter your choice:",
        stderr="interactive-input-required: waiting for input",
    )

    result = runtime.resolve_input_request(request_id, "1\n")
    assert result["status"] == "resolved"
    assert executor.input_calls == [("read value", "1\n")]

    request_file = runtime.input_requests_dir / f"{request_id}.json"
    payload = json.loads(request_file.read_text(encoding="utf-8"))
    assert payload["status"] == "resolved"
    assert payload["attempts"]
