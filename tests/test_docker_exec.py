from pathlib import Path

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
