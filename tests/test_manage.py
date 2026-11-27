import pytest
from catalog_test_support import WORKSPACE
from exchange_test_support import replay

from spotultra.cli import parser as cli_parser
from spotultra.commands.operate import remove_model as remove_model_cmd
from spotultra.commands.shared import state
from spotultra.commands.shared.session import opening
from spotultra.errors import ProjectError

PROBE = "00000000-0000-4000-8000-0000000000e1"
OTHER = "00000000-0000-4000-8000-0000000000e2"


def test_cli_parses_the_query():
    assert cli_parser.build().parse_args(["query", 'ROW("v", 1)']).dax == 'ROW("v", 1)'


def test_remove_model_deletes_only_explicit_resolved_model(project_dir, tenant):
    result = replay(tenant, project_dir, lambda project, work: remove_model_cmd.run(project, work, PROBE), command="remove-model", approved=True)
    assert tenant.calls == [("delete_model", {"workspace": WORKSPACE, "item": PROBE})]
    assert result == {"workspace_id": WORKSPACE, "model_id": PROBE, "requested_model": PROBE, "deleted": True}


def test_remove_model_requires_explicit_model(project_dir, tenant):
    with pytest.raises(SystemExit):
        cli_parser.build().parse_args(["remove-model", "-p", "project"])
    assert cli_parser.build().parse_args(["remove-model", "--model", PROBE]).model == PROBE
    with pytest.raises(ProjectError):
        replay(tenant, project_dir, lambda project, work: remove_model_cmd.run(project, work, " "), command="remove-model")
    assert tenant.calls == []


def test_remove_model_forgets_the_deleted_item(project_dir, tenant):
    project = opening.open_project(project_dir)
    state.record(project, "probe", name="Probe", workspace_id=WORKSPACE, item_id=PROBE, deployed_at="2026-01-01T00:00:00Z")
    state.record(project, "semantic_model", name="Other", workspace_id=WORKSPACE, item_id=OTHER, deployed_at="2026-01-01T00:00:00Z")
    result = replay(tenant, project_dir, lambda project, work: remove_model_cmd.run(project, work, PROBE), command="remove-model")
    assert result["deleted"] is True and result["forgotten"] == 2
    assert "item_id" not in state.item(project, "probe") and state.item(project, "semantic_model")["item_id"] == OTHER
