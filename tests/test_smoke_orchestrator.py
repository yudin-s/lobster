from pathlib import Path

from lobster.orchestrator import LocalOrchestrator, OrchestratorConfig


def test_orchestrator_smoke(tmp_path: Path) -> None:
    config = OrchestratorConfig(
        goal="smoke run",
        workdir=tmp_path,
        execute_agent_actions=False,
        command_timeout_sec=15,
    )
    report = LocalOrchestrator(config).run()

    assert report.exists()
    assert (tmp_path / "ai_art" / "state.json").exists()
    assert (tmp_path / "ai_art" / "runtime" / "events.jsonl").exists()
    assert (tmp_path / "ai_art" / "specs" / "effective_roles_catalog.json").exists()
    assert (tmp_path / "ai_art" / "specs" / "analyst_initial_assignment.md").exists()
