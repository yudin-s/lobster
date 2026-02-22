from pathlib import Path

from lobster.raci import load_effective_role_catalog


def test_parse_terminal_interactive_modes(tmp_path: Path) -> None:
    roles_json = tmp_path / "roles.json"
    roles_json.write_text(
        """
        {
          "roles": [
            {
              "slug": "orchestrator",
              "kind": "base",
              "name": "orchestrator",
              "raci": "A",
              "purpose": "x",
              "assignment_template": "x",
              "responsibilities": [],
              "tags": [],
              "keywords": [],
              "default_terminal_commands": [
                "ls -la",
                {"command": "python manage.py createsuperuser", "interactive_mode": "interactive"}
              ]
            }
          ]
        }
        """,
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

    roles = load_effective_role_catalog(roles_json_path=roles_json, roles_md_path=roles_md)
    orchestrator = next(item for item in roles if item.slug == "orchestrator")
    assert "python manage.py createsuperuser" in orchestrator.default_terminal_commands
    assert orchestrator.terminal_command_modes["python manage.py createsuperuser"] == "interactive"
    assert orchestrator.terminal_command_modes.get("ls -la") is None
