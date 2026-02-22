from pathlib import Path

import pytest

from lobster.raci import validate_role_catalog_files


def test_validate_catalog_ok(tmp_path: Path) -> None:
    roles_json = tmp_path / "roles.json"
    roles_json.write_text(
        '{"roles":[{"slug":"orchestrator","kind":"base","name":"orchestrator","raci":"A","purpose":"x","assignment_template":"x","responsibilities":[],"tags":[],"keywords":[]}]}',
        encoding="utf-8",
    )
    roles_md = tmp_path / "roles.md"
    roles_md.write_text(
        """
```json
{"slug":"spec","kind":"specialized","name":"spec","raci":"R","purpose":"x","assignment_template":"x","responsibilities":[],"tags":[],"keywords":[]}
```
""",
        encoding="utf-8",
    )

    validate_role_catalog_files(roles_json_path=roles_json, roles_md_path=roles_md)


def test_validate_catalog_fails_on_missing_fields(tmp_path: Path) -> None:
    roles_json = tmp_path / "roles.json"
    roles_json.write_text('{"roles":[{"slug":"broken"}]}', encoding="utf-8")
    roles_md = tmp_path / "roles.md"
    roles_md.write_text("```json\n{}\n```", encoding="utf-8")

    with pytest.raises(ValueError):
        validate_role_catalog_files(roles_json_path=roles_json, roles_md_path=roles_md)
