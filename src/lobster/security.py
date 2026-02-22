"""Политики безопасности исполнения terminal-команд и Python-сниппетов."""

from __future__ import annotations

import fnmatch
import re
from dataclasses import dataclass, field


@dataclass(slots=True)
class ExecutionPolicy:
    unrestricted_in_docker: bool = False
    terminal_deny_patterns: list[str] = field(
        default_factory=lambda: [
            "*rm -rf /*",
            "*mkfs*",
            "*dd if=* of=/dev/*",
            "*:(){ :|:& };:*",
            "*shutdown*",
            "*reboot*",
        ]
    )
    terminal_allow_patterns: list[str] = field(default_factory=list)
    allow_python: bool = False
    python_deny_patterns: list[str] = field(
        default_factory=lambda: [
            r"\bimport\s+subprocess\b",
            r"\bfrom\s+subprocess\s+import\b",
            r"\bimport\s+socket\b",
            r"\bfrom\s+socket\s+import\b",
            r"\bos\.system\(",
            r"\beval\(",
            r"\bexec\(",
            r"__import__\(",
        ]
    )
    python_allow_patterns: list[str] = field(default_factory=list)

    @staticmethod
    def _safe_regex_match(pattern: str, value: str) -> bool:
        try:
            return re.search(pattern, value, flags=re.IGNORECASE) is not None
        except re.error:
            return False

    def is_terminal_allowed(self, command: str, docker_mode: bool) -> bool:
        if docker_mode and self.unrestricted_in_docker:
            return True
        if any(fnmatch.fnmatch(command, pattern) for pattern in self.terminal_deny_patterns):
            return False
        if self.terminal_allow_patterns and not any(
            fnmatch.fnmatch(command, pattern) for pattern in self.terminal_allow_patterns
        ):
            return False
        return True

    def is_python_allowed(self, snippet: str, docker_mode: bool) -> bool:
        if docker_mode and self.unrestricted_in_docker:
            return True
        if not self.allow_python:
            return False
        if any(self._safe_regex_match(pattern, snippet) for pattern in self.python_deny_patterns):
            return False
        if self.python_allow_patterns and not any(
            self._safe_regex_match(pattern, snippet) for pattern in self.python_allow_patterns
        ):
            return False
        return True
