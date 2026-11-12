import json

import pytest

from spotultra.commands.design.templates import report_template
from spotultra.commands.design.templates.preview import deploy as preview_deploy
from spotultra.commands.design.templates.preview import stored as preview_stored
from spotultra.core.catalog import content as catalog_content
from spotultra.errors import ProjectError


class PreviewService:
    def __init__(self):
        self.items = {}
        self.calls = []
        self.workspaces = []

    def workspace_id(self, name):
        tenant = preview_deploy.config.get("tenant", "id")
        self.workspaces.append((tenant, name))
        return name if name.startswith("workspace-") else f"workspace-{tenant}-{name}"

    def workspace_name(self, workspace):
        return workspace

    def find(self, workspace, kind, name):
        tenant = preview_deploy.config.get("tenant", "id")
        return self.items.get((tenant, workspace, kind))

    def deploy(self, workspace, kind, name, parts, existing):
        tenant = preview_deploy.config.get("tenant", "id")
        identity = existing or f"{tenant}-{kind}-{len(self.calls)}"
        self.calls.append((tenant, kind, workspace, existing))
        self.items[(tenant, workspace, kind)] = identity
        return {"id": identity}

    def refresh(self, workspace, identity):
        return {"status": "Completed"}

    def report_url(self, workspace, identity):
        return f"url/{workspace}/{identity}"


@pytest.fixture
def service(monkeypatch, catalog_root):
    fake = PreviewService()
    monkeypatch.setattr(preview_deploy, "fabric", fake)
    monkeypatch.setattr(preview_deploy, "powerbi", fake)
    monkeypatch.chdir(catalog_root)
    return fake


def _home(root):
    return catalog_content.preview_dir(root)


def _state_path(root):
    return _home(root) / preview_stored.WORK_DIR / preview_stored.STATE_FILE


def test_preview_ownership_and_hashes_are_stored_independently_for_each_tenant(catalog_root, monkeypatch):
    monkeypatch.setenv("SPOTULTRA_TENANT_ID", "tenant-a")
    first = {"workspace_id": "workspace-a", "model_id": "model-a", "report_id": "report-a", "model_sha256": "first"}
    preview_stored.write(_home(catalog_root), first)
    monkeypatch.setenv("SPOTULTRA_TENANT_ID", "tenant-b")
    assert preview_stored.read(_home(catalog_root)) == {}
    second = {"workspace_id": "workspace-b", "model_id": "model-b", "report_id": "report-b", "model_sha256": "second"}
    preview_stored.write(_home(catalog_root), second)
    assert preview_stored.read(_home(catalog_root)) == second
    monkeypatch.setenv("SPOTULTRA_TENANT_ID", "tenant-a")
    assert preview_stored.read(_home(catalog_root)) == first
    assert json.loads(_state_path(catalog_root).read_text()) == {"tenants": {"tenant-a": first, "tenant-b": second}}


def test_new_tenant_uses_its_own_workspace_and_returning_tenant_reuses_owned_model(service, catalog_root, monkeypatch):
    monkeypatch.setenv("SPOTULTRA_TENANT_ID", "tenant-a")
    first = report_template.run("preview", None, workspace="Design")
    first_workspace = first["workspace_id"]
    assert first["tenant_id"] == "tenant-a"
    monkeypatch.setenv("SPOTULTRA_TENANT_ID", "tenant-b")
    service.calls.clear()
    second = report_template.run("preview", None)
    assert service.workspaces[-1] == ("tenant-b", "My Workspace")
    assert second["tenant_id"] == "tenant-b"
    assert second["workspace_id"] != first_workspace
    assert second["model"]["id"] != first["model"]["id"]
    assert second["report"]["id"] != first["report"]["id"]
    assert all(existing is None for _, _, _, existing in service.calls)
    monkeypatch.setenv("SPOTULTRA_TENANT_ID", "tenant-a")
    service.calls.clear()
    restored = report_template.run("preview", None)
    assert service.workspaces[-1] == ("tenant-a", first_workspace)
    assert restored["model"]["id"] == first["model"]["id"]
    assert restored["model"]["unchanged"] is True
    assert restored["report"]["id"] == first["report"]["id"]
    assert [kind for _, kind, _, _ in service.calls] == ["Report"]
    assert set(json.loads(_state_path(catalog_root).read_text())["tenants"]) == {"tenant-a", "tenant-b"}


def test_unattributed_state_does_not_grant_ownership_and_requires_explicit_replacement(service, catalog_root, monkeypatch):
    monkeypatch.setenv("SPOTULTRA_TENANT_ID", "tenant-a")
    path = _state_path(catalog_root)
    path.parent.mkdir(parents=True)
    data = {"workspace_id": "workspace-tenant-a-My Workspace", "model_id": "existing-model", "report_id": "existing-report"}
    path.write_text(json.dumps(data))
    original = path.read_bytes()
    workspace = data["workspace_id"]
    service.items[("tenant-a", workspace, "SemanticModel")] = data["model_id"]
    service.items[("tenant-a", workspace, "Report")] = data["report_id"]
    assert preview_stored.read(_home(catalog_root)) == {}
    with pytest.raises(ProjectError, match="was not deployed by the template preview"):
        report_template.run("preview", None)
    assert service.calls == [] and path.read_bytes() == original
    result = report_template.run("preview", None, replace=True)
    assert result["model"]["id"] == data["model_id"]
    assert result["report"]["id"] == data["report_id"]
    recorded = json.loads(path.read_text())
    assert set(recorded) == {"tenants"}
    assert recorded["tenants"]["tenant-a"]["model_id"] == data["model_id"]


def test_gallery_uses_only_the_selected_tenants_saved_destination(service, catalog_root, monkeypatch):
    monkeypatch.setenv("SPOTULTRA_TENANT_ID", "tenant-a")
    preview_stored.write(_home(catalog_root), {"workspace_id": "workspace-first"})
    assert preview_deploy.catalog_preview("visuals:bar")["workspace_id"] == "workspace-first"
    monkeypatch.setenv("SPOTULTRA_TENANT_ID", "tenant-b")
    assert preview_deploy.catalog_preview("visuals:bar")["workspace_id"] == "workspace-tenant-b-My Workspace"
    assert preview_deploy.catalog_preview("visuals:bar", workspace="workspace-second")["workspace_id"] == "workspace-second"
    monkeypatch.setenv("SPOTULTRA_TENANT_ID", "tenant-a")
    assert preview_deploy.catalog_preview("visuals:bar")["workspace_id"] == "workspace-first"
