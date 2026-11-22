import json

from conftest import Tenant, drive

from spotultra.commands.design.templates.preview import stored as preview_stored
from spotultra.core.catalog import content as catalog_content
from spotultra.exchange import layout as exchange_layout

TENANT_A = "00000000-0000-4000-8000-00000000000a"
TENANT_B = "00000000-0000-4000-8000-00000000000b"
WORKSPACE_A = "00000000-0000-4000-8000-0000000000a1"
WORKSPACE_B = "00000000-0000-4000-8000-0000000000b1"
WORKSPACE_FIRST = "00000000-0000-4000-8000-0000000000f1"
WORKSPACE_SECOND = "00000000-0000-4000-8000-0000000000f2"
EXISTING_MODEL = "00000000-0000-4000-8000-0000000000e1"
EXISTING_REPORT = "00000000-0000-4000-8000-0000000000e2"


def _home(root):
    return catalog_content.preview_dir(root)


def _state_path(root):
    return _home(root) / preview_stored.WORK_DIR / preview_stored.STATE_FILE


def _run_id(root) -> str:
    subject = exchange_layout.preview_subject(_home(root) / preview_stored.WORK_DIR)
    return json.loads(exchange_layout.run_file(subject).read_text())[exchange_layout.names()["run"]["run_id"]]


def _select(root, tenant_id):
    (root.parent / "tenant.json").write_text(json.dumps({"tenant_id": tenant_id}))


def _preview(tenant, capsys, *words):
    return drive(["report-template", "preview", *words], tenant, capsys)


def test_preview_ownership_and_hashes_are_stored_independently_for_each_tenant(catalog_root):
    _select(catalog_root, TENANT_A)
    first = {"workspace_id": WORKSPACE_A, "model_id": "model-a", "report_id": "report-a", "model_sha256": "first"}
    preview_stored.write(_home(catalog_root), first)
    _select(catalog_root, TENANT_B)
    assert preview_stored.read(_home(catalog_root)) == {}
    second = {"workspace_id": WORKSPACE_B, "model_id": "model-b", "report_id": "report-b", "model_sha256": "second"}
    preview_stored.write(_home(catalog_root), second)
    assert preview_stored.read(_home(catalog_root)) == second
    _select(catalog_root, TENANT_A)
    assert preview_stored.read(_home(catalog_root)) == first
    assert json.loads(_state_path(catalog_root).read_text()) == {"tenants": {TENANT_A: first, TENANT_B: second}}


def test_new_tenant_uses_its_own_workspace_and_returning_tenant_reuses_owned_model(catalog_root, tenant, capsys):
    _select(catalog_root, TENANT_A)
    code, first, _ = _preview(tenant, capsys, "--workspace", WORKSPACE_A)
    assert code == 0 and first["tenant_id"] == TENANT_A and first["workspace_id"] == WORKSPACE_A
    _select(catalog_root, TENANT_B)
    other = Tenant(catalog_root.parent)
    code, _, err = _preview(other, capsys)
    assert code == 2 and "--workspace" in err and other.calls == []
    code, second, _ = _preview(other, capsys, "--workspace", WORKSPACE_B)
    assert code == 0 and second["tenant_id"] == TENANT_B
    assert second["workspace_id"] != first["workspace_id"]
    assert second["model"]["id"] != first["model"]["id"]
    assert second["report"]["id"] != first["report"]["id"]
    assert all("item" not in arguments for tool, arguments in other.calls if tool == "deploy_item")
    _select(catalog_root, TENANT_A)
    tenant.calls.clear()
    code, restored, _ = _preview(tenant, capsys)
    assert code == 0 and restored["workspace_id"] == WORKSPACE_A
    assert restored["model"]["id"] == first["model"]["id"]
    assert restored["model"]["unchanged"] is True
    assert restored["report"]["id"] == first["report"]["id"]
    assert tenant.calls == [
        ("read_workspace", {"workspace": WORKSPACE_A}),
        ("deploy_item", {"workspace": WORKSPACE_A, "type": "Report", "item": first["report"]["id"]}),
    ]
    assert set(json.loads(_state_path(catalog_root).read_text())["tenants"]) == {TENANT_A, TENANT_B}


def test_unattributed_state_does_not_grant_ownership_and_requires_explicit_replacement(catalog_root, tenant, capsys):
    _select(catalog_root, TENANT_A)
    path = _state_path(catalog_root)
    path.parent.mkdir(parents=True)
    data = {"workspace_id": WORKSPACE_A, "model_id": EXISTING_MODEL, "report_id": EXISTING_REPORT}
    path.write_text(json.dumps(data))
    original = path.read_bytes()
    assert preview_stored.read(_home(catalog_root)) == {}
    code, _, err = _preview(tenant, capsys)
    assert code == 2 and "--workspace" in err and path.read_bytes() == original
    words = ["--workspace", WORKSPACE_A, "--replace", f"model={EXISTING_MODEL}", "--replace", f"report={EXISTING_REPORT}"]
    code, _, err = _preview(tenant, capsys, *words)
    assert code == 2 and "did not author" in err and EXISTING_MODEL in err
    assert tenant.calls == [] and path.read_bytes() == original
    code, _, err = _preview(tenant, capsys, *words, "--approved-by-user", "--authorized-by-user")
    assert code == 2 and "did not author" in err and EXISTING_REPORT in err
    assert [tool for tool, _ in tenant.calls] == ["deploy_item", "refresh_model", "read_workspace"]
    code, result, _ = _preview(tenant, capsys, *words, "--run-id", _run_id(catalog_root), "--approved-by-user")
    assert code == 0
    assert result["model"]["id"] == EXISTING_MODEL
    assert result["report"]["id"] == EXISTING_REPORT
    assert tenant.calls[0] == ("deploy_item", {"workspace": WORKSPACE_A, "type": "SemanticModel", "item": EXISTING_MODEL})
    assert tenant.calls[-1] == ("deploy_item", {"workspace": WORKSPACE_A, "type": "Report", "item": EXISTING_REPORT})
    recorded = json.loads(path.read_text())
    assert set(recorded) == {"tenants"}
    assert recorded["tenants"][TENANT_A]["model_id"] == EXISTING_MODEL


def test_gallery_uses_only_the_selected_tenants_saved_destination(catalog_root, tenant, capsys):
    _select(catalog_root, TENANT_A)
    preview_stored.write(_home(catalog_root), {"workspace_id": WORKSPACE_FIRST})
    gallery = ["visual-catalog", "preview", "--id", "visuals:bar"]
    assert drive(gallery, tenant, capsys)[1]["workspace_id"] == WORKSPACE_FIRST
    _select(catalog_root, TENANT_B)
    code, _, err = drive(gallery, Tenant(catalog_root.parent), capsys)
    assert code == 2 and "--workspace" in err
    assert drive([*gallery, "--workspace", WORKSPACE_SECOND], Tenant(catalog_root.parent), capsys)[1]["workspace_id"] == WORKSPACE_SECOND
    _select(catalog_root, TENANT_A)
    assert drive(gallery, tenant, capsys)[1]["workspace_id"] == WORKSPACE_FIRST
