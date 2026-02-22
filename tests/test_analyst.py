from lobster.analyst import AnalystAgent


def test_analyst_builds_initial_assignment() -> None:
    analyst = AnalystAgent(mode="ultra-thinking")
    result = analyst.build_initial_assignment(
        "Собрать backend api, покрыть тестами и подготовить deploy",
        ["specs/context_spec.md", "memory/agent_memory.md"],
    )

    assert "Собрать backend api" in result.original_goal
    assert "Версия задания v1" in result.refined_goal
    assert "Ultra Thinking Decomposition" in result.assignment_markdown
    assert "Refined Goal" in result.assignment_markdown
