import json
from pathlib import Path

import pytest
import yaml
from catalog_test_support import install_data_folder

from spotultra.cli import app
from spotultra.commands.setup import doctor
from spotultra.commands.setup.catalog import command as catalog_cmd
from spotultra.core.catalog import install as catalog_install
from spotultra.errors import ProjectError, ServiceError
from spotultra.exchange import client

RUN_UNKNOWN = {"run_id": doctor.PROBE_RUN, "step": 1, "status": "failed", "error": {"code": "run_unknown", "message": "not the current run"}}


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
        ("read_status", {"subject": {"kind": "template-preview"}, "run_id": doctor.PROBE_RUN, "step": 1, "hold_seconds": 1}),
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
    settings.write_text("mcp:\n  data_root: /old/place\n  hold_seconds: 30\nnaming:\n  style: plain\n")
    data = _mcp_data_folder(tmp_path)
    catalog_cmd.run("init", False, data_root=str(data))
    assert yaml.safe_load(settings.read_text()) == {"mcp": {"data_root": str(data.resolve()), "hold_seconds": 30}, "naming": {"style": "plain"}}
    assert not list(settings.parent.glob("*.tmp"))


def test_init_with_data_root_accepts_a_leading_tilde(tmp_path, monkeypatch):
    settings = _no_settings(tmp_path, monkeypatch)
    monkeypatch.setenv("HOME", str(tmp_path))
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
