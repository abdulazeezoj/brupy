import sys
from pathlib import Path

import pytest
import questionary
import typer
from typer.testing import CliRunner

from brupy import __version__, cli, generator, postgen, prefs
from brupy.cli import app

runner = CliRunner()


def test_version():
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert __version__ in result.stdout


def test_help():
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    assert "brupy" in result.stdout.lower()


def test_new_non_interactive_happy_path(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(
        app,
        [
            "new",
            "my-api",
            "--framework",
            "fastapi",
            "--template",
            "hello-world",
            "--no-git",
            "--no-install",
            "--yes",
        ],
    )
    assert result.exit_code == 0, result.stdout
    assert (tmp_path / "my-api" / "pyproject.toml").is_file()
    assert (tmp_path / "my-api" / "src" / "my_api" / "main.py").is_file()
    assert not (tmp_path / "my-api" / "Dockerfile").exists()
    assert "Success!" in result.stdout
    assert "uv run fastapi dev src/my_api/main.py" in result.stdout


def test_new_flask_uses_flask_run_command(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(
        app,
        [
            "new",
            "my-api",
            "--framework",
            "flask",
            "--template",
            "hello-world",
            "--no-git",
            "--no-install",
            "--yes",
        ],
    )
    assert result.exit_code == 0, result.stdout
    assert (tmp_path / "my-api" / "src" / "my_api" / "main.py").is_file()
    assert "uv run flask --app src/my_api/main.py run" in result.stdout
    assert "fastapi dev" not in result.stdout


def test_new_with_docker_flag(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(
        app,
        [
            "new",
            "my-api",
            "--framework",
            "fastapi",
            "--template",
            "hello-world",
            "--docker",
            "--no-git",
            "--no-install",
            "--yes",
        ],
    )
    assert result.exit_code == 0, result.stdout
    assert (tmp_path / "my-api" / "Dockerfile").is_file()
    assert (tmp_path / "my-api" / ".dockerignore").is_file()


def test_new_docker_unsupported_warns_and_continues(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        generator.TemplateMeta, "supports_docker", property(lambda self: False)
    )

    result = runner.invoke(
        app,
        [
            "new",
            "my-api",
            "--framework",
            "fastapi",
            "--template",
            "hello-world",
            "--docker",
            "--no-git",
            "--no-install",
            "--yes",
        ],
    )
    assert result.exit_code == 0, result.stdout
    assert "doesn't support --docker yet" in result.stdout
    assert not (tmp_path / "my-api" / "Dockerfile").exists()


def test_bare_invocation_defaults_to_new(tmp_path: Path, monkeypatch):
    # Bare `brupy` defaults git-init and install to True (FR1); stub both
    # out so this test stays hermetic (no real subprocess/network calls)
    # while still verifying the defaults are wired through.
    monkeypatch.chdir(tmp_path)
    calls = []
    monkeypatch.setattr(postgen, "git_init", lambda target_dir: calls.append("git") or True)
    monkeypatch.setattr(
        postgen, "install_dependencies", lambda target_dir: calls.append("install") or True
    )

    result = runner.invoke(app, [])
    assert result.exit_code == 0, result.stdout
    assert (tmp_path / "my-app" / "pyproject.toml").is_file()
    assert not (tmp_path / "my-app" / "Dockerfile").exists()  # docker defaults off
    assert calls == ["git", "install"]


def test_run_new_interactive_full_flow(tmp_path: Path, monkeypatch, capsys):
    # Drives _run_new directly (bypassing CliRunner, which swaps out
    # sys.stdin for its own stream during invoke() and would clobber an
    # isatty() patch made beforehand) to exercise the fully-interactive
    # path: every prompt actually "asks", including the "Using uv..."
    # message that only prints when interactive.
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "stdin", type("FakeStdin", (), {"isatty": lambda self: True})())

    monkeypatch.setattr(
        questionary, "text", lambda *a, **k: type("Q", (), {"ask": lambda self: "my-api"})()
    )
    monkeypatch.setattr(
        questionary,
        "select",
        lambda *a, **k: type(
            "Q", (), {"ask": lambda self: next(c.value for c in k["choices"] if not c.disabled)}
        )(),
    )
    monkeypatch.setattr(
        questionary, "confirm", lambda *a, **k: type("Q", (), {"ask": lambda self: True})()
    )
    monkeypatch.setattr(postgen, "git_init", lambda target_dir: True)
    monkeypatch.setattr(postgen, "install_dependencies", lambda target_dir: True)

    cli._run_new(
        name=None,
        framework=None,
        template=None,
        option=[],
        docker=None,
        git=None,
        install=None,
        yes=False,
        force=False,
        remember=True,
    )

    out = capsys.readouterr().out
    assert "Using uv to manage dependencies." in out
    assert "Success!" in out
    assert (tmp_path / "my-api" / "Dockerfile").is_file()


def test_run_new_interactive_force_overwrite_confirmed_proceeds(
    tmp_path: Path, monkeypatch, capsys
):
    # Interactive + a non-empty target dir + no --force: the very first
    # confirm() prompt encountered (before framework/template/etc.) is
    # the overwrite question (see cli._run_new) — answering yes lets
    # generation proceed exactly as --force would have.
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "stdin", type("FakeStdin", (), {"isatty": lambda self: True})())
    (tmp_path / "my-api").mkdir()
    (tmp_path / "my-api" / "existing.txt").write_text("hi")

    monkeypatch.setattr(
        questionary, "text", lambda *a, **k: type("Q", (), {"ask": lambda self: "my-api"})()
    )
    monkeypatch.setattr(
        questionary,
        "select",
        lambda *a, **k: type(
            "Q", (), {"ask": lambda self: next(c.value for c in k["choices"] if not c.disabled)}
        )(),
    )
    monkeypatch.setattr(
        questionary, "confirm", lambda *a, **k: type("Q", (), {"ask": lambda self: True})()
    )
    monkeypatch.setattr(postgen, "git_init", lambda target_dir: True)
    monkeypatch.setattr(postgen, "install_dependencies", lambda target_dir: True)

    cli._run_new(
        name=None, framework=None, template=None, option=[], docker=None, git=None,
        install=None, yes=False, force=False, remember=True,
    )

    out = capsys.readouterr().out
    assert "Success!" in out
    assert (tmp_path / "my-api" / "pyproject.toml").is_file()
    assert (tmp_path / "my-api" / "existing.txt").is_file()  # untouched, not wiped


def test_run_new_interactive_force_overwrite_declined_aborts(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "stdin", type("FakeStdin", (), {"isatty": lambda self: True})())
    (tmp_path / "my-api").mkdir()
    (tmp_path / "my-api" / "existing.txt").write_text("hi")

    monkeypatch.setattr(
        questionary, "text", lambda *a, **k: type("Q", (), {"ask": lambda self: "my-api"})()
    )
    # The overwrite question is the first confirm() the interactive flow
    # reaches, before framework/template selection — declining it must
    # abort before any of those prompts ever fire.
    monkeypatch.setattr(
        questionary, "confirm", lambda *a, **k: type("Q", (), {"ask": lambda self: False})()
    )

    with pytest.raises(typer.Exit) as exc_info:
        cli._run_new(
            name=None, framework=None, template=None, option=[], docker=None, git=None,
            install=None, yes=False, force=False, remember=True,
        )
    assert exc_info.value.exit_code == 1
    assert not (tmp_path / "my-api" / "pyproject.toml").exists()


def test_new_reraises_typer_exit_unchanged(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        cli.prompts, "prompt_install", lambda *a, **k: (_ for _ in ()).throw(typer.Exit(7))
    )

    result = runner.invoke(
        app, ["new", "my-api", "--framework", "fastapi", "--template", "hello-world", "--yes"]
    )
    assert result.exit_code == 7


def test_new_unexpected_error_exits_2(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    def boom(*a, **k):
        raise RuntimeError("boom")

    monkeypatch.setattr(cli.generator, "render", boom)

    result = runner.invoke(
        app, ["new", "my-api", "--framework", "fastapi", "--template", "hello-world", "--yes"]
    )
    assert result.exit_code == 2
    assert "Unexpected error" in result.stdout
    assert "boom" in result.stdout


def test_new_existing_nonempty_directory_errors(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "my-api").mkdir()
    (tmp_path / "my-api" / "existing.txt").write_text("hi")

    result = runner.invoke(app, ["new", "my-api", "--framework", "fastapi", "--yes"])
    assert result.exit_code == 1
    assert "already exists" in result.stdout


def test_new_invalid_name_errors(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["new", "!!!", "--yes"])
    assert result.exit_code == 1


def test_new_unknown_framework_errors(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(
        app, ["new", "my-api", "--framework", "does-not-exist", "--yes"]
    )
    assert result.exit_code == 1
    assert "Unknown --framework" in result.stdout


def test_new_disabled_framework_errors(tmp_path: Path, monkeypatch):
    templates_dir = tmp_path / "templates"
    work_dir = tmp_path / "work"
    work_dir.mkdir()
    (templates_dir / "widget").mkdir(parents=True)
    (templates_dir / "widget" / "template.json").write_text(
        '{"id": "widget", "label": "Widget", "description": "d", "enabled": false}'
    )
    (templates_dir / "widget" / "basic").mkdir()
    (templates_dir / "widget" / "basic" / "template.json").write_text(
        '{"id": "basic", "label": "Basic", "description": "d", "enabled": true}'
    )
    monkeypatch.setattr(generator, "TEMPLATES_DIR", templates_dir)
    monkeypatch.chdir(work_dir)

    result = runner.invoke(app, ["new", "my-api", "--framework", "widget", "--yes"])
    assert result.exit_code == 1
    assert "isn't available yet" in result.stdout


def test_new_unknown_template_errors(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(
        app,
        [
            "new",
            "my-api",
            "--framework",
            "fastapi",
            "--template",
            "does-not-exist",
            "--yes",
        ],
    )
    assert result.exit_code == 1
    assert "Unknown --template" in result.stdout




def test_new_force_overwrites(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "my-api").mkdir()
    (tmp_path / "my-api" / "existing.txt").write_text("hi")

    result = runner.invoke(
        app,
        [
            "new",
            "my-api",
            "--framework",
            "fastapi",
            "--template",
            "hello-world",
            "--no-git",
            "--no-install",
            "--yes",
            "--force",
        ],
    )
    assert result.exit_code == 0, result.stdout
    assert (tmp_path / "my-api" / "pyproject.toml").is_file()


def test_new_rest_api_with_options(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(
        app,
        [
            "new",
            "my-api",
            "--framework",
            "fastapi",
            "--template",
            "rest-api",
            "--option",
            "database=none",
            "-o",
            "worker=none",
            "--no-git",
            "--no-install",
            "--yes",
        ],
    )
    assert result.exit_code == 0, result.stdout
    assert "Options: database=none, orm=none, migrations=False, worker=none," in (
        result.stdout
    )
    assert "broker=none," in result.stdout
    assert "redis=False" in result.stdout
    assert (
        tmp_path / "my-api" / "src" / "my_api" / "routes" / "v1" / "items.py"
    ).is_file()
    assert not (tmp_path / "my-api" / "src" / "my_api" / "db").exists()


def test_new_option_unknown_key_errors(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(
        app,
        [
            "new",
            "my-api",
            "--framework",
            "fastapi",
            "--template",
            "rest-api",
            "--option",
            "bogus=x",
            "--yes",
        ],
    )
    assert result.exit_code == 1
    assert "Unknown option" in result.stdout


def test_new_option_invalid_value_errors(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(
        app,
        [
            "new",
            "my-api",
            "--framework",
            "fastapi",
            "--template",
            "rest-api",
            "--option",
            "database=mysql",
            "--yes",
        ],
    )
    assert result.exit_code == 1
    assert "not a valid value" in result.stdout


def test_new_option_malformed_flag_errors(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(
        app,
        ["new", "my-api", "--framework", "fastapi", "--template", "hello-world", "-o", "config"],
    )
    assert result.exit_code == 1
    assert "key=value" in result.stdout


def test_new_remembers_choices_across_runs(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(
        app,
        [
            "new",
            "first-api",
            "--framework",
            "fastapi",
            "--template",
            "rest-api",
            "-o",
            "database=postgres",
            "-o",
            "orm=sqlalchemy",
            "--docker",
            "--no-git",
            "--no-install",
            "--yes",
        ],
    )
    assert result.exit_code == 0, result.stdout
    assert prefs.PREFS_FILE.is_file()

    # Second run supplies no framework/template/options at all — should
    # fall back to what was just remembered, not the template's own
    # hardcoded defaults (sqlite/sqlmodel/no docker).
    result2 = runner.invoke(
        app, ["new", "second-api", "--no-git", "--no-install", "--yes"]
    )
    assert result2.exit_code == 0, result2.stdout
    assert "Options: database=postgres, orm=sqlalchemy" in result2.stdout
    assert (tmp_path / "second-api" / "Dockerfile").is_file()


def test_new_no_remember_does_not_persist_or_read(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(
        app,
        [
            "new",
            "first-api",
            "--framework",
            "fastapi",
            "--template",
            "rest-api",
            "-o",
            "database=postgres",
            "--no-git",
            "--no-install",
            "--yes",
            "--no-remember",
        ],
    )
    assert result.exit_code == 0, result.stdout
    assert not prefs.PREFS_FILE.exists()

    result2 = runner.invoke(
        app,
        [
            "new",
            "second-api",
            "--framework",
            "fastapi",
            "--template",
            "rest-api",
            "--no-git",
            "--no-install",
            "--yes",
        ],
    )
    assert "Options: database=sqlite" in result2.stdout


def test_new_remembered_defaults_never_override_explicit_flags(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    runner.invoke(
        app,
        [
            "new",
            "first-api",
            "--framework",
            "fastapi",
            "--template",
            "rest-api",
            "-o",
            "database=postgres",
            "--no-git",
            "--no-install",
            "--yes",
        ],
    )
    result2 = runner.invoke(
        app,
        [
            "new",
            "second-api",
            "--framework",
            "fastapi",
            "--template",
            "rest-api",
            "-o",
            "database=sqlite",
            "--no-git",
            "--no-install",
            "--yes",
        ],
    )
    assert result2.exit_code == 0, result2.stdout
    assert "Options: database=sqlite" in result2.stdout


def test_new_stale_remembered_option_falls_back_to_template_default(tmp_path: Path, monkeypatch):
    # A remembered value that's no longer valid for an option (e.g. hand-
    # edited or from a since-changed template) must be ignored rather
    # than raising or silently corrupting generation.
    monkeypatch.chdir(tmp_path)
    prefs.save_prefs(
        {
            "last_framework": "fastapi",
            "last_templates": {"fastapi": "rest-api"},
            "templates": {
                "fastapi/rest-api": {
                    "options": {"database": "mysql"},
                    "docker": False,
                    "git_init": False,
                    "install": False,
                }
            },
        }
    )
    result = runner.invoke(app, ["new", "my-api", "--no-git", "--no-install", "--yes"])
    assert result.exit_code == 0, result.stdout
    assert "Options: database=sqlite" in result.stdout


def test_new_prints_options_summary_line(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(
        app,
        [
            "new",
            "my-api",
            "--framework",
            "fastapi",
            "--template",
            "hello-world",
            "--no-git",
            "--no-install",
            "--yes",
        ],
    )
    assert result.exit_code == 0, result.stdout
    assert "Options: config=False" in result.stdout


def test_list_templates_cmd_lists_real_frameworks_and_templates():
    result = runner.invoke(app, ["list-templates"])
    assert result.exit_code == 0, result.stdout
    assert "FastAPI" in result.stdout
    assert "Flask" in result.stdout
    assert "Hello World" in result.stdout
    assert "REST API" in result.stdout
    assert "brupy new my-api" in result.stdout


def test_list_templates_cmd_marks_disabled_entries(tmp_path: Path, monkeypatch):
    templates_dir = tmp_path / "templates"
    (templates_dir / "widget").mkdir(parents=True)
    (templates_dir / "widget" / "template.json").write_text(
        '{"id": "widget", "label": "Widget", "description": "d", "enabled": false}'
    )
    (templates_dir / "widget" / "basic").mkdir()
    (templates_dir / "widget" / "basic" / "template.json").write_text(
        '{"id": "basic", "label": "Basic", "description": "d", "enabled": false}'
    )
    monkeypatch.setattr(generator, "TEMPLATES_DIR", templates_dir)

    result = runner.invoke(app, ["list-templates"])
    assert result.exit_code == 0, result.stdout
    assert "Widget (coming soon)" in result.stdout
    assert "Basic (coming soon)" in result.stdout


def test_list_templates_cmd_reports_unexpected_error(monkeypatch):
    # A corrupt/malformed bundled template.json shouldn't surface as a
    # raw traceback — list-templates gets the same error contract as
    # every other command (_with_error_handling), not a bare exception.
    def _raise(*args, **kwargs):
        raise RuntimeError("malformed template.json")

    monkeypatch.setattr(generator, "list_frameworks", _raise)
    result = runner.invoke(app, ["list-templates"])

    assert result.exit_code == 2
    assert "Unexpected error" in result.stdout
    assert "malformed template.json" in result.stdout


def test_new_prints_update_notice_when_newer_version_available(
    tmp_path: Path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli.updatecheck, "check_for_update", lambda *, interactive: "99.0.0")
    result = runner.invoke(
        app,
        ["new", "my-api", "--framework", "fastapi", "--template", "hello-world", "--yes",
         "--no-git", "--no-install"],
    )
    assert result.exit_code == 0, result.stdout
    assert "A newer brupy is available: 99.0.0" in result.stdout


def test_new_no_update_notice_when_already_current(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli.updatecheck, "check_for_update", lambda *, interactive: None)
    result = runner.invoke(
        app,
        ["new", "my-api", "--framework", "fastapi", "--template", "hello-world", "--yes",
         "--no-git", "--no-install"],
    )
    assert result.exit_code == 0, result.stdout
    assert "newer brupy" not in result.stdout


def test_install_skill_cmd_project_scope(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["install-skill"])

    assert result.exit_code == 0, result.stdout
    assert "Installed" in result.stdout
    assert (tmp_path / ".agents/skills/brupy/SKILL.md").is_file()
    assert (tmp_path / ".claude/skills/brupy").is_symlink()


def test_install_skill_cmd_user_scope(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(cli.Path, "home", lambda: tmp_path)
    result = runner.invoke(app, ["install-skill", "--scope", "user"])

    assert result.exit_code == 0, result.stdout
    assert (tmp_path / ".agents/skills/brupy/SKILL.md").is_file()


def test_install_skill_cmd_refuses_existing_without_force(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    runner.invoke(app, ["install-skill"])
    result = runner.invoke(app, ["install-skill"])

    assert result.exit_code == 1
    assert "already exists" in result.stdout


def test_install_skill_cmd_force_overwrites(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    runner.invoke(app, ["install-skill"])
    result = runner.invoke(app, ["install-skill", "--force"])

    assert result.exit_code == 0, result.stdout
    assert "Installed" in result.stdout


def test_install_skill_cmd_reports_unexpected_error(tmp_path: Path, monkeypatch):
    # A plain OSError (e.g. disk full mid-copy) isn't a BrupyUserError —
    # install_skill_cmd must still fail gracefully, not with a raw
    # traceback, same contract as _run_new's top-level safety net.
    monkeypatch.chdir(tmp_path)

    def _raise(*args, **kwargs):
        raise OSError("no space left on device")

    monkeypatch.setattr(cli.skillinstall, "install", _raise)
    result = runner.invoke(app, ["install-skill"])

    assert result.exit_code == 2
    assert "Unexpected error" in result.stdout
