from pathlib import Path

from lobster.cli import _default_blackbox_workdir, _write_blackbox_manifest


def test_default_blackbox_workdir_has_prefix() -> None:
    path = _default_blackbox_workdir("Собрать guestbook")
    assert path.name == "workdir"


def test_write_blackbox_manifest(tmp_path: Path) -> None:
    workdir = tmp_path / "work"
    (workdir / "ai_art" / "specs").mkdir(parents=True)
    (workdir / "output").mkdir(parents=True)
    (workdir / "app" / "frontend" / "app").mkdir(parents=True)
    (workdir / "app" / "backend" / "src").mkdir(parents=True)

    (workdir / "ai_art" / "specs" / "analyst_initial_assignment.md").write_text("ok", encoding="utf-8")
    (workdir / "output" / "agent_runtime_report.md").write_text("ok", encoding="utf-8")
    (workdir / "app" / "frontend" / "package.json").write_text("{}", encoding="utf-8")
    (workdir / "app" / "backend" / "package.json").write_text("{}", encoding="utf-8")
    (workdir / "app" / "frontend" / "app" / "page.tsx").write_text("ok", encoding="utf-8")
    (workdir / "app" / "backend" / "src" / "entries.controller.ts").write_text("ok", encoding="utf-8")

    report = workdir / "output" / "run_report.md"
    report.write_text("# report", encoding="utf-8")

    manifest = _write_blackbox_manifest(workdir, "goal", report)
    assert manifest.exists()
    text = manifest.read_text(encoding="utf-8")
    assert '"mode": "black-box"' in text
    assert '"success": true' in text
