from pathlib import Path

from lobster.settings import load_settings


def test_load_settings_typed(tmp_path: Path) -> None:
    cfg = tmp_path / "settings.yaml"
    cfg.write_text(
        """
        goal: test
        paths:
          workdir: /tmp/demo
          hardlink_sources: [a, b]
        runtime:
          command_timeout_sec: 0
          docker_pids_limit: 0
          runtime_report_max_bytes: 10
          memory_max_bytes: 1
        policy:
          unrestricted_in_docker: false
          allow_python: true
        """,
        encoding="utf-8",
    )

    settings = load_settings(cfg)
    assert settings.goal == "test"
    assert settings.paths.workdir == "/tmp/demo"
    assert settings.runtime.command_timeout_sec == 1
    assert settings.runtime.docker_pids_limit == 1
    assert settings.runtime.runtime_report_max_bytes == 4096
    assert settings.runtime.memory_max_bytes == 4096
    assert settings.policy.allow_python is True


def test_load_settings_extends_and_deep_merge(tmp_path: Path) -> None:
    base = tmp_path / "base.yaml"
    base.write_text(
        """
        goal: base-goal
        paths:
          workdir: /tmp/base
        runtime:
          command_timeout_sec: 55
          docker_network: none
        policy:
          allow_python: false
          deny_command_patterns: ["*rm*"]
        """,
        encoding="utf-8",
    )

    child = tmp_path / "child.yaml"
    child.write_text(
        """
        extends: ./base.yaml
        runtime:
          command_timeout_sec: 15
        policy:
          allow_python: true
        """,
        encoding="utf-8",
    )

    settings = load_settings(child)
    assert settings.goal == "base-goal"
    assert settings.paths.workdir == "/tmp/base"
    assert settings.runtime.command_timeout_sec == 15
    assert settings.runtime.docker_network == "none"
    assert settings.policy.allow_python is True
    assert settings.policy.deny_command_patterns == ["*rm*"]
