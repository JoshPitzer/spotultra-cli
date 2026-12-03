import json
import os
import shutil
from pathlib import Path

import pytest
import yaml
from catalog_test_support import install_data_folder

from spotultra import __version__, config
from spotultra.cli import app
from spotultra.commands.setup.catalog import command as catalog_cmd
from spotultra.core.catalog import install as catalog_install
from spotultra.errors import ConfigError, ProjectError, ServiceError
from spotultra.exchange import client, layout

PROBE = layout.names()["doctor_report"]["probe"]
RUN_UNKNOWN = {"run_id": PROBE["run_id"], "step": 1, "status": "failed", "error": {"code": "run_unknown", "message": "not the current run"}}


class _Mcp:
    def __init__(self, reply=None, failure: Exception | None = None):
        self.reply, self.failure, self.calls = reply if reply is not None else RUN_UNKNOWN, failure, []

    def call(self, tool: str, arguments: dict) -> dict:
        self.calls.append((tool, arguments))
        if self.failure is not None:
            raise self.failure
        return self.reply


def _serve(monkeypatch, mcp: _Mcp) -> _Mcp:
    monkeypatch.setattr(client, "connect", lambda mark=None: mcp)
    return mcp


def _doctor(capsys) -> tuple[dict, int]:
    code = 0
    try:
        app.main(["doctor", "--json"])
    except SystemExit as stop:
        code = stop.code
    return json.loads(capsys.readouterr().out), code


def _states(report: dict) -> dict:
    return {name: check["state"] for name, check in report["checks"].items()}


def _no_settings(tmp_path: Path, monkeypatch) -> Path:
    home = tmp_path / "dot"
    monkeypatch.setenv("SPOTULTRA_AUTH_HOME", str(home))
    monkeypatch.delenv("SPOTULTRA_MCP_DATA_ROOT", raising=False)
    monkeypatch.delenv("SPOTULTRA_CONFIG", raising=False)
    return home / "settings.yaml"


def _mcp_data_folder(tmp_path: Path) -> Path:
    data = tmp_path / "spotultra-data"
    (data / "catalog").mkdir(parents=True)
    return data


def test_doctor_passes_when_set_up_and_the_mcp_answers_the_local_probe(tmp_path, monkeypatch, capsys):
    data = install_data_folder(tmp_path, monkeypatch)
    catalog_install.create()
    _serve(monkeypatch, _Mcp())
    report, code = _doctor(capsys)
    assert code == 0
    assert report["ready"] is True
    assert _states(report) == {"data_folder": "pass", "catalog": "pass", "tenant": "pass", "mcp": "pass"}
    assert report["checks"]["data_folder"]["path"] == str(data.resolve())
    assert "stopped" not in report


def test_doctor_probe_is_a_status_read_of_a_synthetic_run_that_never_reaches_the_tenant(tmp_path, monkeypatch, capsys):
    install_data_folder(tmp_path, monkeypatch)
    catalog_install.create()
    mcp = _serve(monkeypatch, _Mcp())
    _doctor(capsys)
    assert mcp.calls == [
        ("read_status", {"subject": {"kind": "template-preview"}, "run_id": PROBE["run_id"], "step": 1, "hold_seconds": 1}),
    ]


def test_doctor_fails_with_the_client_reason_when_no_mcp_is_running(tmp_path, monkeypatch, capsys):
    install_data_folder(tmp_path, monkeypatch)
    catalog_install.create()
    report, code = _doctor(capsys)
    assert code == 1
    assert report["ready"] is False
    assert report["stopped"] == "not ready"
    assert _states(report)["mcp"] == "fail"
    assert report["checks"]["mcp"]["reachable"] is False
    assert "no live Spotultra MCP endpoint record was found" in report["checks"]["mcp"]["problem"]


def test_doctor_reports_a_refused_connection_and_an_unexpected_answer(tmp_path, monkeypatch, capsys):
    install_data_folder(tmp_path, monkeypatch)
    catalog_install.create()
    _serve(monkeypatch, _Mcp(failure=ServiceError("the CLI could not connect to the local Spotultra MCP endpoint: denied")))
    report, code = _doctor(capsys)
    assert (code, _states(report)["mcp"]) == (1, "fail")
    assert report["checks"]["mcp"]["problem"].endswith("endpoint: denied")
    _serve(monkeypatch, _Mcp(reply={"status": "completed", "values": {}}))
    report, code = _doctor(capsys)
    assert (code, _states(report)["mcp"]) == (1, "fail")
    assert report["checks"]["mcp"]["reachable"] is True
    assert "answered the connection check unexpectedly" in report["checks"]["mcp"]["problem"]


def test_doctor_without_a_recorded_data_folder_skips_the_checks_that_need_it(tmp_path, monkeypatch, capsys):
    settings = _no_settings(tmp_path, monkeypatch)
    mcp = _serve(monkeypatch, _Mcp())
    report, code = _doctor(capsys)
    assert code == 1
    assert _states(report) == {"data_folder": "fail", "catalog": "skipped", "tenant": "skipped", "mcp": "skipped"}
    assert report["checks"]["data_folder"]["settings"] == str(settings)
    assert "mcp.data_root" in report["checks"]["data_folder"]["problem"]
    assert mcp.calls == []


def test_doctor_names_a_missing_catalog_scaffold_and_a_missing_tenant(tmp_path, monkeypatch, capsys):
    data = install_data_folder(tmp_path, monkeypatch, tenant=None)
    _serve(monkeypatch, _Mcp())
    report, code = _doctor(capsys)
    assert code == 1
    assert _states(report) == {"data_folder": "pass", "catalog": "fail", "tenant": "fail", "mcp": "pass"}
    assert "spotultra catalog init" in report["checks"]["catalog"]["problem"]
    assert str(data / "tenant.json") in report["checks"]["tenant"]["problem"]
    assert "spotultra-mcp tenant set --tenant" in report["checks"]["tenant"]["problem"]


def test_doctor_prints_readable_text_without_json(tmp_path, monkeypatch, capsys):
    install_data_folder(tmp_path, monkeypatch)
    catalog_install.create()
    _serve(monkeypatch, _Mcp())
    app.main(["doctor"])
    out = capsys.readouterr().out
    assert "ready: True" in out
    assert "state: pass" in out


def test_init_with_data_root_records_the_folder_in_new_settings_and_writes_the_catalog(tmp_path, monkeypatch):
    settings = _no_settings(tmp_path, monkeypatch)
    data = _mcp_data_folder(tmp_path)
    result = catalog_cmd.run("init", False, data_root=str(data))
    assert yaml.safe_load(settings.read_text()) == {"mcp": {"data_root": str(data.resolve())}}
    assert result["data_root"] == str(data.resolve())
    assert result["settings"] == str(settings)
    assert result["catalog"] == str(data.resolve() / "catalog")
    assert (data / "catalog" / "scaffold.json").is_file()


def test_init_with_data_root_keeps_the_other_settings_and_replaces_an_old_folder(tmp_path, monkeypatch):
    settings = _no_settings(tmp_path, monkeypatch)
    settings.parent.mkdir(parents=True)
    settings.write_text("# kept\nmcp:\n  data_root: /old/place  # where\n  hold_seconds: 30\nnaming:\n  style: plain\n")
    data = _mcp_data_folder(tmp_path)
    catalog_cmd.run("init", False, data_root=str(data))
    assert yaml.safe_load(settings.read_text()) == {"mcp": {"data_root": str(data.resolve()), "hold_seconds": 30}, "naming": {"style": "plain"}}
    assert settings.read_text().startswith("# kept\n") and "  # where\n" in settings.read_text()
    assert not list(settings.parent.glob("*.tmp"))


def test_recorded_setting_is_read_back_when_the_write_keeps_the_modification_time(tmp_path, monkeypatch):
    settings = _no_settings(tmp_path, monkeypatch)
    settings.parent.mkdir(parents=True)
    settings.write_text("naming:\n  style: plain\n")
    assert config.get("naming", "style") == "plain"
    before = settings.stat().st_mtime_ns
    config.record("naming", "style", "fancy")
    os.utime(settings, ns=(before, before))
    assert config.get("naming", "style") == "fancy"


@pytest.mark.parametrize(
    ("text", "kept", "others"),
    [
        ("# kept\nmcp:\n  data_root: |\n    /old/place\n  hold_seconds: 30\n", "# kept\n", {"hold_seconds": 30}),
        ("# kept\nmcp:  # empty\nnaming:\n  style: plain\n", "  # empty\nnaming:\n", {}),
        ("# kept\nmcp: {hold_seconds: 30}  # inline\n", "  # inline\n", {"hold_seconds": 30}),
        ("{mcp: {hold_seconds: 30}}\n", "", {"hold_seconds": 30}),
    ],
)
def test_init_with_data_root_rewrites_any_mcp_section_layout(tmp_path, monkeypatch, text, kept, others):
    settings = _no_settings(tmp_path, monkeypatch)
    settings.parent.mkdir(parents=True)
    settings.write_text(text)
    data = _mcp_data_folder(tmp_path)
    catalog_cmd.run("init", False, data_root=str(data))
    assert yaml.safe_load(settings.read_text())["mcp"] == {**others, "data_root": str(data.resolve())}
    assert kept in settings.read_text()


def test_init_with_data_root_accepts_a_leading_tilde(tmp_path, monkeypatch):
    settings = _no_settings(tmp_path, monkeypatch)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    _mcp_data_folder(tmp_path)
    catalog_cmd.run("init", False, data_root="~/spotultra-data")
    assert yaml.safe_load(settings.read_text())["mcp"]["data_root"] == str((tmp_path / "spotultra-data").resolve())


def test_init_with_data_root_refuses_a_folder_the_mcp_did_not_prepare_and_records_nothing(tmp_path, monkeypatch):
    settings = _no_settings(tmp_path, monkeypatch)
    with pytest.raises(ProjectError, match="is not a folder"):
        catalog_cmd.run("init", False, data_root=str(tmp_path / "missing"))
    bare = tmp_path / "bare"
    bare.mkdir()
    with pytest.raises(ProjectError, match="has no `catalog` folder"):
        catalog_cmd.run("init", False, data_root=str(bare))
    assert not settings.exists()


def test_init_with_data_root_refuses_when_an_override_would_hide_it(tmp_path, monkeypatch):
    settings = _no_settings(tmp_path, monkeypatch)
    data = _mcp_data_folder(tmp_path)
    monkeypatch.setenv("SPOTULTRA_MCP_DATA_ROOT", str(tmp_path / "elsewhere"))
    with pytest.raises(ProjectError, match="SPOTULTRA_MCP_DATA_ROOT sets the data folder"):
        catalog_cmd.run("init", False, data_root=str(data))
    assert not settings.exists()
    monkeypatch.setenv("SPOTULTRA_MCP_DATA_ROOT", str(data))
    catalog_cmd.run("init", False, data_root=str(data))
    assert settings.is_file()
    monkeypatch.delenv("SPOTULTRA_MCP_DATA_ROOT")
    override = tmp_path / "override.yaml"
    override.write_text(f"mcp:\n  data_root: {tmp_path / 'elsewhere'}\n")
    monkeypatch.setenv("SPOTULTRA_CONFIG", str(override))
    with pytest.raises(ProjectError, match=r"override\.yaml sets the data folder"):
        catalog_cmd.run("init", False, data_root=str(data))


def test_data_root_belongs_to_init_alone(tmp_path, monkeypatch):
    _no_settings(tmp_path, monkeypatch)
    data = _mcp_data_folder(tmp_path)
    for action in ("status", None):
        with pytest.raises(ProjectError, match="use it with `spotultra catalog init`"):
            catalog_cmd.run(action, False, data_root=str(data))


def test_init_with_data_root_runs_from_the_command_line(tmp_path, monkeypatch, capsys):
    settings = _no_settings(tmp_path, monkeypatch)
    data = _mcp_data_folder(tmp_path)
    app.main(["catalog", "init", "--data-root", str(data), "--json"])
    result = json.loads(capsys.readouterr().out)
    assert result["data_root"] == str(data.resolve())
    assert yaml.safe_load(settings.read_text())["mcp"]["data_root"] == str(data.resolve())


def _symlink(link: Path, target: Path) -> None:
    try:
        link.symlink_to(target)
    except OSError as error:
        pytest.skip(f"this system cannot create symbolic links: {error}")


def test_doctor_reports_the_package_version(tmp_path, monkeypatch, capsys):
    install_data_folder(tmp_path, monkeypatch)
    catalog_install.create()
    _serve(monkeypatch, _Mcp())
    report, _ = _doctor(capsys)
    assert report["version"] == __version__


def test_doctor_names_a_recorded_data_folder_that_was_since_deleted(tmp_path, monkeypatch, capsys):
    data = install_data_folder(tmp_path, monkeypatch)
    catalog_install.create()
    shutil.rmtree(data)
    mcp = _serve(monkeypatch, _Mcp())
    report, code = _doctor(capsys)
    assert code == 1
    assert _states(report) == {"data_folder": "fail", "catalog": "skipped", "tenant": "skipped", "mcp": "skipped"}
    assert report["checks"]["data_folder"]["problem"] == f"the recorded data folder {data.resolve()} is not a folder"
    assert mcp.calls == []


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("mcp: [unclosed\n", "cannot read the CLI settings"),
        ("- mcp\n", "expected the CLI settings to map each section name to a mapping"),
        ("mcp: [1]\n", "expected the CLI settings to map each section name to a mapping"),
    ],
)
def test_a_malformed_settings_file_stops_every_command_and_is_left_as_it_was(tmp_path, monkeypatch, text, message):
    settings = _no_settings(tmp_path, monkeypatch)
    settings.parent.mkdir(parents=True)
    settings.write_text(text)
    data = _mcp_data_folder(tmp_path)
    with pytest.raises(ConfigError, match=message):
        config.settings()
    with pytest.raises(ConfigError, match=message):
        catalog_cmd.run("init", False, data_root=str(data))
    assert settings.read_text() == text


def test_a_failed_catalog_init_keeps_the_recorded_folder_and_a_rerun_completes(tmp_path, monkeypatch):
    settings = _no_settings(tmp_path, monkeypatch)
    data = _mcp_data_folder(tmp_path)
    create = catalog_install.create

    def failing(force: bool = False):
        raise ProjectError("disk full")

    monkeypatch.setattr(catalog_install, "create", failing)
    with pytest.raises(ProjectError, match="disk full"):
        catalog_cmd.run("init", False, data_root=str(data))
    assert yaml.safe_load(settings.read_text())["mcp"]["data_root"] == str(data.resolve())
    assert not (data / "catalog" / "scaffold.json").exists()
    monkeypatch.setattr(catalog_install, "create", create)
    assert catalog_cmd.run("init", False)["catalog"] == str(data.resolve() / "catalog")
    assert (data / "catalog" / "scaffold.json").is_file()


def test_init_with_data_root_writes_through_a_linked_settings_file(tmp_path, monkeypatch):
    settings = _no_settings(tmp_path, monkeypatch)
    settings.parent.mkdir(parents=True)
    kept = tmp_path / "dotfiles" / "settings.yaml"
    kept.parent.mkdir()
    kept.write_text("# managed elsewhere\nmcp:\n  hold_seconds: 30  # longer\n")
    os.chmod(kept, 0o600)
    mode = kept.stat().st_mode
    _symlink(settings, kept)
    data = _mcp_data_folder(tmp_path)
    result = catalog_cmd.run("init", False, data_root=str(data))
    assert result["settings"] == str(settings) and settings.is_symlink() and settings.resolve() == kept.resolve()
    assert kept.read_text() == f"# managed elsewhere\nmcp:\n  hold_seconds: 30  # longer\n  data_root: {data.resolve()}\n"
    assert kept.stat().st_mode == mode
    assert not list(kept.parent.glob("*.tmp")) and not list(settings.parent.glob("*.tmp"))


def test_init_with_data_root_refuses_a_link_to_a_missing_settings_file(tmp_path, monkeypatch):
    settings = _no_settings(tmp_path, monkeypatch)
    settings.parent.mkdir(parents=True)
    missing = tmp_path / "dotfiles" / "settings.yaml"
    _symlink(settings, missing)
    data = _mcp_data_folder(tmp_path)
    with pytest.raises(ConfigError, match=r"is a link to .*, which is not a file"):
        catalog_cmd.run("init", False, data_root=str(data))
    assert settings.is_symlink() and not missing.exists()


@pytest.mark.parametrize(
    ("text", "problem"),
    [(None, "cannot read the CLI settings"), ("mcp: [unclosed\n", "cannot read the CLI settings"), ("- mcp\n", "map each section name to a mapping")],
)
def test_an_unusable_spotultra_config_file_stops_every_command(tmp_path, monkeypatch, capsys, text, problem):
    override = tmp_path / "override.yaml"
    if text is not None:
        override.write_text(text)
    _stops_every_command(tmp_path, monkeypatch, capsys, override, problem)


def test_an_unreadable_spotultra_config_file_stops_every_command(tmp_path, monkeypatch, capsys):
    override = tmp_path / "override.yaml"
    override.write_text("mcp:\n  hold_seconds: 30\n")
    os.chmod(override, 0)
    try:
        if os.access(override, os.R_OK):
            pytest.skip("this system lets the test user read a file without read permission")
        _stops_every_command(tmp_path, monkeypatch, capsys, override, "cannot read the CLI settings")
    finally:
        os.chmod(override, 0o600)


def _stops_every_command(tmp_path: Path, monkeypatch, capsys, override: Path, problem: str) -> None:
    _no_settings(tmp_path, monkeypatch)
    data = _mcp_data_folder(tmp_path)
    monkeypatch.setenv("SPOTULTRA_CONFIG", str(override))
    with pytest.raises(ConfigError, match=f"SPOTULTRA_CONFIG is set.*{problem}"):
        config.settings()
    with pytest.raises(ConfigError, match=f"SPOTULTRA_CONFIG is set.*{problem}"):
        catalog_cmd.run("init", False, data_root=str(data))
    with pytest.raises(SystemExit) as stopped:
        app.main(["catalog", "status"])
    assert stopped.value.code != 0 and str(override) in capsys.readouterr().err
