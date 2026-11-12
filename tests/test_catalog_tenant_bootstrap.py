import json
from pathlib import Path

import pytest
from PIL import Image

from spotultra import config
from spotultra.cli import app
from spotultra.commands.setup import catalog as catalog_cmd
from spotultra.core.catalog import examples as catalog_examples
from spotultra.core.catalog import layout as catalog_layout
from spotultra.core.catalog import roots as catalog_roots
from spotultra.errors import ProjectError

FIRST = "a1111111-bbbb-4ccc-8ddd-eeeeeeeeeeee"
SECOND = "22222222-2222-4222-8222-222222222222"


def _create(location, monkeypatch, cached=None, **kwargs):
    monkeypatch.setattr(catalog_cmd.auth, "default_tenant", lambda: cached, raising=False)
    return Path(catalog_cmd.init(str(location), chosen_by_user=True, **kwargs)["catalog"])


def test_local_catalog_and_image_processing_need_no_selected_tenant(tmp_path, monkeypatch, capsys):
    with config.scope({"tenant": {"id": None}}):
        root = _create(tmp_path, monkeypatch)
    assert catalog_roots.read(root)["tenant_id"] is None
    source = tmp_path / "source.png"
    Image.new("RGB", (80, 60), "white").save(source)
    monkeypatch.setenv(catalog_layout.CATALOG_ENV, str(root))
    app.main(["example", "--file", str(source), "--json"])
    result = json.loads(capsys.readouterr().out)
    assert len(catalog_examples.examples(root)) == 1
    assert result["example"] == catalog_examples.examples(root)[0]["example"]
    assert catalog_roots.read(root)["tenant_id"] is None


def test_explicit_tenant_is_canonicalized_without_cached_sign_in(tmp_path, monkeypatch):
    monkeypatch.setattr(catalog_cmd.auth, "default_tenant", lambda: pytest.fail("explicit tenant must not inspect cached sign-in"), raising=False)
    root = Path(catalog_cmd.init(str(tmp_path), chosen_by_user=True, tenant_id=FIRST.upper())["catalog"])
    assert catalog_roots.read(root)["tenant_id"] == FIRST


def test_cached_default_tenant_seeds_a_new_catalog(tmp_path, monkeypatch):
    with config.scope({"tenant": {"id": None}}):
        root = _create(tmp_path, monkeypatch, cached=FIRST)
    assert catalog_roots.read(root)["tenant_id"] == FIRST


def test_scoped_tenant_takes_precedence_over_cached_default(tmp_path, monkeypatch):
    monkeypatch.setattr(catalog_cmd.auth, "default_tenant", lambda: pytest.fail("scoped tenant should already be selected"), raising=False)
    with config.scope({"tenant": {"id": SECOND}}):
        root = Path(catalog_cmd.init(str(tmp_path), chosen_by_user=True)["catalog"])
    assert catalog_roots.read(root)["tenant_id"] == SECOND


@pytest.mark.parametrize("tenant_id", ["", "not-a-guid", "https://example.test/?ctid=bad", 123, {}])
def test_invalid_explicit_tenant_is_refused_before_catalog_write(tmp_path, tenant_id):
    with pytest.raises(ProjectError, match="GUID"):
        catalog_cmd.init(str(tmp_path), chosen_by_user=True, tenant_id=tenant_id)
    assert not (tmp_path / catalog_layout.CATALOG_DIR).exists()


def test_init_router_passes_explicit_tenant_and_other_actions_refuse_it(tmp_path, capsys):
    app.main(["catalog", "init", "--chosen-by-user", str(tmp_path), "--tenant", FIRST, "--json"])
    result = json.loads(capsys.readouterr().out)
    marker = Path(result["catalog"]) / catalog_layout.SCAFFOLD_FILE
    before = marker.read_bytes()
    assert json.loads(before)["tenant_id"] == FIRST
    with pytest.raises(ProjectError, match="catalog init"):
        catalog_cmd.run("status", str(marker.parent), None, False, tenant_id=SECOND)
    assert marker.read_bytes() == before


@pytest.mark.parametrize(
    "status",
    [
        {"provider": "azcli", "signed_in": False, "tenant_id": FIRST, "user": "cached@example.test"},
        {"provider": "azcli", "signed_in": True, "tenant_id": SECOND, "user": "other@example.test"},
        {"provider": "azcli", "signed_in": False, "tenant_id": FIRST, "user": None},
    ],
)
def test_catalog_report_does_not_treat_provider_or_another_tenant_as_signed_in(tmp_path, monkeypatch, status):
    root = _create(tmp_path, monkeypatch, tenant_id=FIRST)
    monkeypatch.setenv(catalog_layout.CATALOG_ENV, str(root))
    monkeypatch.setattr(catalog_cmd.auth, "status", lambda: status)
    found = catalog_cmd.state()
    assert found["signed_in"] is None
    assert catalog_cmd.plan(found)[0] == "not_signed_in"


def test_catalog_report_accepts_cached_identity_for_its_selected_tenant(tmp_path, monkeypatch):
    root = _create(tmp_path, monkeypatch, tenant_id=FIRST)
    monkeypatch.setenv(catalog_layout.CATALOG_ENV, str(root))
    monkeypatch.setattr(catalog_cmd.auth, "status", lambda: {"provider": "azcli", "signed_in": True, "tenant_id": FIRST, "user": "selected@example.test"})
    found = catalog_cmd.state()
    assert found["signed_in"] == "selected@example.test"
    assert catalog_cmd.plan(found)[0] == "no_requirement"
