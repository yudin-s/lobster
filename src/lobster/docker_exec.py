"""Исполнение команд локально или в Docker с таймаутами и ограничениями."""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path


@dataclass(slots=True)
class DockerCommandExecutor:
    workdir: Path
    image: str | None = None
    timeout_sec: int = 60
    docker_cpus: str | None = None
    docker_memory: str | None = None
    docker_pids_limit: int | None = None
    docker_network: str | None = None
    docker_read_only: bool = False
    docker_user: str | None = None
    docker_cap_drop_all: bool = True
    interactive_prompt_patterns: list[str] | None = None

    def __post_init__(self) -> None:
        if self.interactive_prompt_patterns is None:
            self.interactive_prompt_patterns = [
                r"(?i)password\s*:",
                r"(?i)passphrase\s*:",
                r"(?i)enter\s+.*:",
                r"(?i)\[[yYnN]/[yYnN]\]",
                r"(?i)\(y/n\)",
                r"(?i)press\s+any\s+key",
                r"(?i)waiting\s+for\s+input",
            ]

    @staticmethod
    def _normalize_output(value: str | bytes | None) -> str:
        if value is None:
            return ""
        if isinstance(value, bytes):
            return value.decode("utf-8", errors="ignore")
        return value

    def _run_with_timeout(
        self,
        args: list[str],
        *,
        cwd: Path | None = None,
        input_text: str | None = None,
        non_interactive: bool = False,
    ) -> subprocess.CompletedProcess[str]:
        stdin_value: int | None = subprocess.DEVNULL if non_interactive and input_text is None else None
        try:
            result = subprocess.run(
                args,
                text=True,
                capture_output=True,
                check=False,
                timeout=self.timeout_sec,
                cwd=cwd,
                input=input_text,
                stdin=stdin_value,
            )
            if non_interactive and self._looks_interactive_prompt(result.stdout, result.stderr):
                guidance = (
                    "interactive-input-required: command prompt detected in non-interactive mode. "
                    "Use captured stdout/stderr to decide which keys/strings to send and rerun the command."
                )
                merged_stderr = "\n".join(part for part in [(result.stderr or "").strip(), guidance] if part)
                return subprocess.CompletedProcess(
                    args=result.args,
                    returncode=124,
                    stdout=result.stdout,
                    stderr=merged_stderr,
                )
            return result
        except subprocess.TimeoutExpired as exc:
            stdout = self._normalize_output(exc.stdout)
            stderr = self._normalize_output(exc.stderr)
            guidance = (
                "interactive-input-required: command exceeded timeout and may be waiting for input. "
                "Use captured stdout/stderr to decide which keys/strings to send and rerun the command."
            )
            merged_stderr = "\n".join(part for part in [stderr.strip(), guidance] if part)
            return subprocess.CompletedProcess(
                args=args,
                returncode=124,
                stdout=stdout,
                stderr=merged_stderr,
            )

    def _looks_interactive_prompt(self, stdout: str | None, stderr: str | None) -> bool:
        content = f"{stdout or ''}\n{stderr or ''}"[:8000]
        if not content.strip():
            return False
        patterns = self.interactive_prompt_patterns or []
        for pattern in patterns:
            try:
                if re.search(pattern, content):
                    return True
            except re.error:
                continue
        return False

    def _docker_base_cmd(self) -> list[str]:
        docker_cmd = [
            "docker",
            "run",
            "--rm",
            "-v",
            f"{self.workdir}:/workspace",
            "-w",
            "/workspace",
        ]
        if self.docker_cpus:
            docker_cmd.extend(["--cpus", self.docker_cpus])
        if self.docker_memory:
            docker_cmd.extend(["--memory", self.docker_memory])
        if self.docker_pids_limit is not None:
            docker_cmd.extend(["--pids-limit", str(self.docker_pids_limit)])
        if self.docker_network:
            docker_cmd.extend(["--network", self.docker_network])
        if self.docker_read_only:
            docker_cmd.append("--read-only")
        if self.docker_user:
            docker_cmd.extend(["--user", self.docker_user])
        if self.docker_cap_drop_all:
            docker_cmd.extend(["--cap-drop", "ALL"])
        return docker_cmd

    def run(self, command: str, *, non_interactive: bool = True) -> subprocess.CompletedProcess[str]:
        if self.image:
            docker_cmd = self._docker_base_cmd() + [self.image, "sh", "-lc", command]
            return self._run_with_timeout(docker_cmd, non_interactive=non_interactive)

        return self._run_with_timeout(["sh", "-lc", command], cwd=self.workdir, non_interactive=non_interactive)

    def run_with_input(self, command: str, input_text: str) -> subprocess.CompletedProcess[str]:
        if self.image:
            docker_cmd = self._docker_base_cmd() + [self.image, "sh", "-lc", command]
            return self._run_with_timeout(docker_cmd, input_text=input_text)

        return self._run_with_timeout(["sh", "-lc", command], cwd=self.workdir, input_text=input_text)

    def run_python(self, code: str) -> subprocess.CompletedProcess[str]:
        if self.image:
            docker_cmd = self._docker_base_cmd() + [self.image, "python3", "-c", code]
            return self._run_with_timeout(docker_cmd)

        return self._run_with_timeout(["python3", "-c", code], cwd=self.workdir)
