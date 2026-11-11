import hashlib
import json
from pathlib import Path

import pytest

from spotultra import cli, config
from spotultra.commands import extract, session
from spotultra.core import catalog
from spotultra.service import fabric

FIRST = "11111111-1111-4111-8111-111111111111"
SECOND = "22222222-2222-4222-8222-222222222222"


def _hashes(folder):
    return {str(path): hashlib.sha256(path.read_bytes()).hexdigest() for path in folder.rglob("*") if path.is_file()}


def test_auth_tenant_cli_updates_the_catalog_setting_only(catalog_root, monkeypatch, capsys):
    monkeypatch.chdir(catalog_root)
    marker = catalog_root / catalog.SCAFFOLD_FILE
    before = json.loads(marker.read_text())
    source = config.data_root() / "config/settings.yaml"
    shipped = source.read_bytes()
    monkeypatch.setattr(session.auth, "status", lambda: {"tenant_id": config.get("tenant", "id")})
    cli.main(["auth", "tenant", SECOND, "--json"])
    result = json.loads(capsys.readouterr().out)
    assert result["tenant_id"] == SECOND
    assert json.loads(marker.read_text()) == {**before, "tenant_id": SECOND}
    assert source.read_bytes() == shipped


def test_cli_uses_the_selected_catalog_tenant_without_leaking_its_scope(catalog_root, monkeypatch, capsys):
    monkeypatch.chdir(catalog_root)
    monkeypatch.setenv("SPOTULTRA_TENANT_ID", SECOND)
    monkeypatch.setattr(session, "status", lambda: {"tenant_id": config.get("tenant", "id")})
    expected = catalog.read(catalog_root)["tenant_id"]
    home = Path(config.get("auth", "home")).expanduser()
    before = _hashes(home)
    cli.main(["auth", "status", "--json"])
    assert json.loads(capsys.readouterr().out)["tenant_id"] == expected
    assert config.get("tenant", "id") == SECOND
    assert _hashes(home) == before


def test_tenant_id_is_not_silently_accepted_on_other_auth_actions(catalog_root, monkeypatch, capsys):
    monkeypatch.chdir(catalog_root)
    monkeypatch.setattr(session, "status", lambda: pytest.fail("invalid action arguments must be refused"))
    with pytest.raises(SystemExit) as stopped:
        cli.main(["auth", "status", SECOND, "--json"])
    assert stopped.value.code == 2
    assert "auth tenant" in capsys.readouterr().err


def test_my_workspace_cache_is_separate_for_each_tenant(monkeypatch):
    monkeypatch.setattr(fabric, "_personal", {})
    calls = []

    def workspaces():
        tenant = config.get("tenant", "id")
        calls.append(tenant)
        return [{"id": tenant + "-workspace", "type": "Personal"}]

    monkeypatch.setattr(fabric, "workspaces", workspaces)
    for tenant in (FIRST, SECOND, FIRST):
        with config.scope({"tenant": {"id": tenant}}):
            assert fabric.personal_workspace_id() == tenant + "-workspace"
    assert calls == [FIRST, SECOND]


def test_parallel_definition_download_preserves_the_active_tenant(tmp_path, monkeypatch):
    seen = []

    def definition(*args):
        seen.append(config.get("tenant", "id"))
        return {"parts": [{"path": "metadata.json", "payload": "e30="}]}

    monkeypatch.setattr(extract.fabric, "definition", definition)
    with config.scope({"tenant": {"id": SECOND}}):
        extract._save("workspace", {"Report": ["report"], "SemanticModel": ["model"]}, tmp_path, "Download")
    assert seen == [SECOND, SECOND]
