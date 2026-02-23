import json
from pathlib import Path

from lobster.raci import derive_roles_from_goal


class _StubLLM:
    def __init__(self, response: str, available: bool = True) -> None:
        self.response = response
        self.available = available

    def is_available(self) -> bool:
        return self.available

    def complete(self, system_prompt: str, user_prompt: str) -> str:
        return self.response


def _write_catalog(tmp_path: Path) -> tuple[Path, Path]:
    roles_json = tmp_path / "roles.json"
    roles_json.write_text(
        json.dumps(
            {
                "roles": [
                    {
                        "slug": "orchestrator",
                        "kind": "base",
                        "name": "orchestrator",
                        "raci": "A",
                        "purpose": "coord",
                        "assignment_template": "{goal}",
                        "responsibilities": ["coord"],
                        "tags": ["coordination"],
                        "keywords": [],
                    },
                    {
                        "slug": "planner",
                        "kind": "base",
                        "name": "planner",
                        "raci": "R",
                        "purpose": "plan",
                        "assignment_template": "{goal}",
                        "responsibilities": ["plan"],
                        "tags": ["planning"],
                        "keywords": [],
                    },
                    {
                        "slug": "spec_front",
                        "kind": "specialized",
                        "name": "specialist_frontend_ui",
                        "raci": "R",
                        "purpose": "ui",
                        "assignment_template": "{goal}",
                        "responsibilities": ["ui"],
                        "tags": ["frontend", "ui"],
                        "keywords": ["frontend", "tailwind"],
                    },
                    {
                        "slug": "spec_backend",
                        "kind": "specialized",
                        "name": "specialist_backend_api",
                        "raci": "R",
                        "purpose": "api",
                        "assignment_template": "{goal}",
                        "responsibilities": ["api"],
                        "tags": ["backend", "api"],
                        "keywords": ["backend", "nest"],
                    },
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    roles_md = tmp_path / "roles.md"
    roles_md.write_text(
        """
```json
{"slug":"noop","kind":"specialized","name":"noop","raci":"R","purpose":"x","assignment_template":"x","responsibilities":[],"tags":[],"keywords":[]}
```
""",
        encoding="utf-8",
    )
    return roles_json, roles_md


def test_derive_roles_uses_llm_selected_specialists(tmp_path: Path) -> None:
    roles_json, roles_md = _write_catalog(tmp_path)
    llm = _StubLLM('{"slugs": ["spec_backend"]}')

    roles = derive_roles_from_goal(
        "Сделать гостевую книгу на Nest.js и Next.js",
        roles_json_path=roles_json,
        roles_md_path=roles_md,
        llm=llm,  # type: ignore[arg-type]
    )

    names = {role.name for role in roles}
    assert "specialist_backend_api" in names
    assert "specialist_frontend_ui" not in names


def test_derive_roles_fallbacks_when_llm_returns_invalid_json(tmp_path: Path) -> None:
    roles_json, roles_md = _write_catalog(tmp_path)
    llm = _StubLLM("not-json")

    roles = derive_roles_from_goal(
        "Сделать гостевую книгу на Nest.js и Next.js с Tailwind",
        roles_json_path=roles_json,
        roles_md_path=roles_md,
        llm=llm,  # type: ignore[arg-type]
    )

    names = {role.name for role in roles}
    assert "specialist_backend_api" in names
    assert "specialist_frontend_ui" in names
