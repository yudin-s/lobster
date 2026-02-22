from pathlib import Path
from subprocess import TimeoutExpired

from lobster.docker_exec import DockerCommandExecutor


def test_local_run_uses_shell_and_timeout(monkeypatch) -> None:
    captured = {}

    def fake_run(cmd, **kwargs):
        captured["cmd"] = cmd
        captured["kwargs"] = kwargs

        class Result:
            returncode = 0
            stdout = "ok"
            stderr = ""

        return Result()

    monkeypatch.setattr("subprocess.run", fake_run)

    executor = DockerCommandExecutor(workdir=Path("/tmp"), timeout_sec=33)
    executor.run("echo hi | cat")

    assert captured["cmd"] == ["sh", "-lc", "echo hi | cat"]
    assert captured["kwargs"]["timeout"] == 33


def test_docker_run_includes_hardening_flags(monkeypatch) -> None:
    captured = {}

    def fake_run(cmd, **kwargs):
        captured["cmd"] = cmd

        class Result:
            returncode = 0
            stdout = "ok"
            stderr = ""

        return Result()

    monkeypatch.setattr("subprocess.run", fake_run)

    executor = DockerCommandExecutor(
        workdir=Path("/tmp/work"),
        image="python:3.11-slim",
        timeout_sec=30,
        docker_cpus="1.0",
        docker_memory="512m",
        docker_pids_limit=128,
        docker_network="none",
        docker_cap_drop_all=True,
    )
    executor.run("pwd")

    cmd = captured["cmd"]
    assert "--cpus" in cmd
    assert "--memory" in cmd
    assert "--pids-limit" in cmd
    assert "--network" in cmd
    assert "--cap-drop" in cmd


def test_timeout_returns_interactive_input_guidance(monkeypatch) -> None:
    def fake_run(*args, **kwargs):
        raise TimeoutExpired(
            cmd=args[0],
            timeout=kwargs.get("timeout", 1),
            output="Prompt: enter value",
            stderr="Waiting for input",
        )

    monkeypatch.setattr("subprocess.run", fake_run)

    executor = DockerCommandExecutor(workdir=Path("/tmp"), timeout_sec=1)
    result = executor.run("read x")

    assert result.returncode == 124
    assert "Prompt: enter value" in (result.stdout or "")
    assert "interactive-input-required" in (result.stderr or "")


def test_prompt_detection_flags_interactive_without_timeout(monkeypatch) -> None:
    def fake_run(cmd, **kwargs):
        class Result:
            args = cmd
            returncode = 1
            stdout = "Password:"
            stderr = ""

        return Result()

    monkeypatch.setattr("subprocess.run", fake_run)

    executor = DockerCommandExecutor(workdir=Path("/tmp"), timeout_sec=10)
    result = executor.run("sudo something", non_interactive=True)

    assert result.returncode == 124
    assert "Password:" in (result.stdout or "")
    assert "interactive-input-required" in (result.stderr or "")
