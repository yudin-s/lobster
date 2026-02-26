from pathlib import Path

from lobster.agent_runtime import AgentRuntime
from lobster.docker_exec import DockerCommandExecutor
from lobster.events import EventLogger
from lobster.security import ExecutionPolicy


class _StubLLM:
    def __init__(self, content: str, available: bool = True) -> None:
        self.content = content
        self.available = available

    def is_available(self) -> bool:
        return self.available

    def complete(self, system_prompt: str, user_prompt: str) -> str:
        return self.content


class _Role:
    name = "implementer"
    purpose = "implementation"
    assignment = "build app"
    responsibilities = ["code"]
    specialization_tags = ["implementation"]
    default_terminal_commands = ["echo fallback"]
    terminal_command_modes: dict[str, str] = {}
    default_python_snippets: list[str] = []
    default_web_queries: list[str] = []


def _runtime(tmp_path: Path, llm: _StubLLM | None) -> AgentRuntime:
    workdir = tmp_path / "w"
    return AgentRuntime(
        ai_art_dir=workdir / "ai_art",
        output_dir=workdir / "output",
        executor=DockerCommandExecutor(workdir=workdir, image=None, timeout_sec=2),
        policy=ExecutionPolicy(),
        llm=llm,  # type: ignore[arg-type]
        event_logger=EventLogger(workdir / "ai_art" / "runtime" / "events.jsonl", "test"),
    )


def test_action_plan_generation_and_merge(tmp_path: Path) -> None:
    llm = _StubLLM(
        '{"terminal_commands": ["echo hi"], "interactive_commands": [], "python_snippets": [], "web_queries": ["abc"]}'
    )
    runtime = _runtime(tmp_path, llm)
    role = _Role()

    plan = runtime._plan_actions_with_llm(role, "goal")
    assert plan["terminal_commands"] == ["echo hi"]
    merged = runtime._merge_unique(plan["terminal_commands"], role.default_terminal_commands, limit=5)
    assert merged == ["echo hi", "echo fallback"]


def test_action_plan_fallback_on_invalid_json(tmp_path: Path) -> None:
    llm = _StubLLM("not-json")
    runtime = _runtime(tmp_path, llm)
    role = _Role()
    plan = runtime._plan_actions_with_llm(role, "goal")
    assert plan["terminal_commands"] == []


def test_action_plan_parses_fenced_json(tmp_path: Path) -> None:
    llm = _StubLLM(
        """
        Вот план:
        ```json
        {
          "terminal_commands": ["echo hello"],
          "interactive_commands": [],
          "python_snippets": [],
          "web_queries": ["pvc cup manufacturing line"]
        }
        ```
        """
    )
    runtime = _runtime(tmp_path, llm)
    role = _Role()
    plan = runtime._plan_actions_with_llm(role, "goal")
    assert plan["terminal_commands"] == ["echo hello"]
    assert plan["web_queries"] == ["pvc cup manufacturing line"]


def test_normalize_command_tracks_cwd_and_next_flags(tmp_path: Path) -> None:
    runtime = _runtime(tmp_path, None)
    cwd, cmd = runtime._normalize_command("mkdir -p nextjs && cd nextjs", ".")
    assert cwd == "nextjs"
    assert cmd == "mkdir -p nextjs"

    cwd, cmd = runtime._normalize_command("npx create-next-app .", cwd)
    assert "mkdir -p nextjs && cd nextjs &&" in cmd
    assert "--yes" in cmd
    assert "--tailwind" in cmd


def test_goal_bootstrap_commands_for_next_nest() -> None:
    role = _Role()
    commands = AgentRuntime._goal_bootstrap_commands(
        "Сделать гостевую книгу на Next.js и Nest.js",
        role,  # type: ignore[arg-type]
    )
    assert len(commands) == 3


def test_goal_bootstrap_python_snippets_for_next_nest() -> None:
    role = _Role()
    snippets = AgentRuntime._goal_bootstrap_python_snippets(
        "Сделать гостевую книгу на Next.js и Nest.js",
        role,  # type: ignore[arg-type]
    )
    assert len(snippets) == 1
    assert "entries.controller.ts" in snippets[0]
    assert "Guestbook" in snippets[0]


def test_goal_bootstrap_python_snippets_for_pvc_line() -> None:
    role = _Role()
    snippets = AgentRuntime._goal_bootstrap_python_snippets(
        "Исследуй и спроектируй линию для производства ПВХ стаканчиков",
        role,  # type: ignore[arg-type]
    )
    assert len(snippets) == 1
    assert "ai_art/specs/pvc_cup_line.md" in snippets[0]
    assert "ai_art/diagrams/pvc_cup_line.svg" in snippets[0]
    assert "<svg" in snippets[0]


def test_ensure_runtime_dependencies_wraps_node_commands() -> None:
    cmd = AgentRuntime._ensure_runtime_dependencies("npx create-next-app@15.2.0 app/frontend --yes")
    assert ".tooling/node/bin" in cmd
    assert "platform.machine()" in cmd
    assert "node-v20.19.0-linux-%s" in cmd
