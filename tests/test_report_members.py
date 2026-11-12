import json
from copy import deepcopy
from pathlib import Path

import pytest
from conftest import template_rules

from spotultra.commands.develop import check
from spotultra.commands.shared import publish, report_members, target
from spotultra.core import settings
from spotultra.core.catalog import packaged as catalog_packaged
from spotultra.core.catalog import records as catalog_records
from spotultra.core.catalog import roots as catalog_roots
from spotultra.core.model import spec as model_spec
from spotultra.core.model.semantic import Column, Measure, Model, Table
from spotultra.core.project import load
from spotultra.core.report import palette
from spotultra.errors import ServiceError, SpecError


def _slot(colours=None, kind="donut"):
    return {
        "role": "visual",
        "x": 24,
        "y": 80,
        "width": 600,
        "height": 300,
        "visual": {
            "kind": "chart",
            "visual": kind,
            "palette": colours if colours is not None else ["#112233", "#AABBCC"],
            "objects": {},
            "container": {},
            "gradient": False,
            "heatmap": False,
            "databars": [],
        },
    }


def _template(colours=None):
    shipped = catalog_packaged.shipped_report_template()
    return {
        "layout": {"slots": [_slot(colours)]},
        "visuals": {name: deepcopy(shipped["visuals"][name]) for name in ("donut", "line", "treemap")},
        "visual_authoring": shipped["visual_authoring"],
    }


def _model():
    return Model(
        "Members",
        [Table("Group's Table", "", [Column("Category] Label"), Column("Series")], [Measure("First", "1"), Measure("Second", "2")])],
    )


def _spec(visual=None):
    visual = visual or {"donut": "Panel", "category": "Group's Table[Category] Label]", "values": "First"}
    return {"name": "Report", "pages": [{"name": "One", "visuals": [deepcopy(visual)]}, {"name": "Two", "visuals": [deepcopy(visual)]}]}


def test_required_members_are_deduplicated_and_queries_escape_identifiers():
    spec, model, template = _spec(), _model(), _template()
    original = deepcopy((spec, model, template))
    queries = []

    def execute(query):
        queries.append(query)
        return [{"value": "A"}, {"value": "B"}, {"value": None}]

    required = report_members.required(spec, model, template)
    assert len(required) == 1 and palette.key(required[0]) == "Group's Table[Category] Label]"
    members = report_members.resolve(spec, model, template, execute)
    assert len(queries) == 1
    assert queries[0] == ("EVALUATE SELECTCOLUMNS(VALUES('Group''s Table'[Category]] Label]), \"value\", 'Group''s Table'[Category]] Label]) ORDER BY [value]")
    assert members == {"Group's Table[Category] Label]": ["A", "B", None]}
    assert (spec, model, template) == original


@pytest.mark.parametrize("colours", [[], ["#112233"]])
def test_no_query_is_needed_for_empty_or_one_colour_palettes(colours):
    def execute(query):
        pytest.fail("one colour must stay an offline formatting choice")

    assert report_members.resolve(_spec(), _model(), _template(colours), execute) == {}


def test_multiple_measure_palettes_do_not_request_category_members():
    spec = _spec({"line": "Panel", "category": "Group's Table[Category] Label]", "values": ["First", "Second"]})
    assert report_members.required(spec, _model(), _template()) == []


def test_series_takes_precedence_and_labelled_fields_resolve():
    spec = _spec({"line": "Panel", "category": "Group's Table[Category] Label]", "values": [{"First": "Caption"}], "series": "Group's Table[Series]"})
    required = report_members.required(spec, _model(), _template())
    assert [palette.key(ref) for ref in required] == ["Group's Table[Series]"]


def test_treemap_palette_resolves_group_members_once_without_querying_details():
    model, template = _model(), _template()
    template["layout"]["slots"] = [_slot(kind="treemap")]
    spec = _spec({"treemap": "Panel", "group": "Group's Table[Category] Label]", "details": "Group's Table[Series]", "values": "First"})
    before = deepcopy((model, template, spec))
    queries = []

    def execute(query):
        queries.append(query)
        return [{"value": "A"}, {"value": "B"}]

    members = report_members.resolve(spec, model, template, execute)
    assert queries == ["EVALUATE SELECTCOLUMNS(VALUES('Group''s Table'[Category]] Label]), \"value\", 'Group''s Table'[Category]] Label]) ORDER BY [value]"]
    assert members == {"Group's Table[Category] Label]": ["A", "B"]}
    assert (model, template, spec) == before


@pytest.mark.parametrize("rows", [None, {}, [None], [{"other": "A"}]])
def test_malformed_bound_model_member_rows_are_reported(rows):
    with pytest.raises(ServiceError, match="did not return typed value rows"):
        report_members.resolve(_spec(), _model(), _template(), lambda query: rows)


def _configured(project_dir, report_dir, colours=None):
    folder = catalog_records.report_template_dir(catalog_roots.root_of(project_dir))
    settings.set_values(folder, {"layout": {"slots": [_slot(colours)]}})
    model = model_spec.load(project_dir / "model.yaml", rules=template_rules())[0]
    (report_dir / "report.yaml").write_text(
        "name: Shop Report\npages:\n  - name: One\n    visuals:\n      - donut: Current caption\n        category: Customer[Segment]\n        values: Revenue\n"
    )
    return model, settings.report_template_in(folder)


def _native_palette(folder):
    path = next(Path(folder).glob("definition/pages/*/visuals/*/visual.json"))
    return json.loads(path.read_text())["visual"]["objects"]["dataPoint"]


def test_real_report_build_resolves_members_against_its_bound_model(project_dir, report_dir, monkeypatch):
    model, _ = _configured(project_dir, report_dir)
    calls = []
    bound = target.ModelTarget("model-workspace", "model-id", "Shop")
    monkeypatch.setattr(publish.target, "resolve", lambda project: bound)

    def execute(workspace, model_id, query):
        calls.append((workspace, model_id, query))
        return [{"value": "A"}, {"value": "B"}]

    monkeypatch.setattr(publish.powerbi, "execute_dax", execute)
    built = publish.build_report(load(report_dir), model=model)
    assert [(workspace, model_id) for workspace, model_id, _ in calls] == [("model-workspace", "model-id")]
    entries = _native_palette(built["folder"])
    assert [entry["selector"]["data"][0]["scopeId"]["Comparison"]["Right"]["Literal"]["Value"] for entry in entries if "selector" in entry] == ["'A'", "'B'"]


def test_model_target_resolution_uses_its_known_deployed_model_id(project_dir, report_dir, monkeypatch):
    model, template = _configured(project_dir, report_dir)
    monkeypatch.setattr(publish.fabric, "workspace_id", lambda workspace: "model-workspace")
    monkeypatch.setattr(publish.target, "resolve", lambda *args: pytest.fail("the known target must not be rediscovered"))
    calls = []
    monkeypatch.setattr(publish.powerbi, "execute_dax", lambda workspace, identity, query: calls.append((workspace, identity)) or [{"value": "A"}])
    spec = publish.report_writer.load(report_dir / "report.yaml")
    publish.report_palette_members(load(project_dir), spec, model, template, model_id="known-model")
    assert calls == [("model-workspace", "known-model")]


def test_report_build_reuses_a_resolved_cross_workspace_model_target(project_dir, report_dir, monkeypatch):
    model, _ = _configured(project_dir, report_dir)
    bound = target.ModelTarget("different-model-workspace", "known-model", "Shop")
    monkeypatch.setattr(publish.target, "resolve", lambda *args: pytest.fail("the resolved target must not be rediscovered"))
    calls = []
    monkeypatch.setattr(publish.powerbi, "execute_dax", lambda workspace, identity, query: calls.append((workspace, identity)) or [{"value": "A"}])
    publish.build_report(load(report_dir), model=model, model_id=bound.model_id, bound=bound)
    assert calls == [(bound.workspace_id, bound.model_id)]


def test_build_without_member_requirement_keeps_its_offline_path(project_dir, report_dir, monkeypatch):
    model, _ = _configured(project_dir, report_dir, ["#112233"])
    monkeypatch.setattr(publish.target, "resolve", lambda *args: pytest.fail("one colour needs no model lookup"))
    monkeypatch.setattr(publish.powerbi, "execute_dax", lambda *args: pytest.fail("one colour needs no member query"))
    built = publish.build_report(load(report_dir), model=model)
    assert built["pages"] == 1


def test_missing_deployed_model_has_an_actionable_palette_error(project_dir, report_dir, monkeypatch):
    model, template = _configured(project_dir, report_dir)
    project = load(project_dir)

    def missing(*args):
        raise ServiceError("semantic model not found: Shop")

    monkeypatch.setattr(publish.target, "resolve", missing)
    with pytest.raises(ServiceError, match=r"panel palettes.*deploy and refresh the semantic model first"):
        publish.report_palette_members(
            project, {"pages": [{"visuals": [{"donut": "Panel", "category": "Customer[Segment]", "values": "Revenue"}]}]}, model, template
        )


def test_report_check_resolves_palette_members_and_collects_service_errors(project_dir, report_dir, monkeypatch):
    model, _ = _configured(project_dir, report_dir)
    monkeypatch.setattr(publish.target, "resolve", lambda project: target.ModelTarget("model-workspace", "model-id", "Shop"))
    monkeypatch.setattr(publish.powerbi, "execute_dax", lambda *args: [{"value": "A"}, {"value": "B"}])
    assert check.run(load(report_dir), shape=model)["report"]["pages"] == 1

    def denied(*args):
        raise ServiceError("no model query permission")

    monkeypatch.setattr(publish.powerbi, "execute_dax", denied)
    with pytest.raises(SpecError, match="no model query permission"):
        check.run(load(report_dir), shape=model)


def test_project_layout_override_is_used_for_member_requirements(project_dir, report_dir, monkeypatch):
    model, template = _configured(project_dir, report_dir, ["#112233"])
    project = load(report_dir)
    project.theme = {"layout": {"slots": [_slot()]}}
    monkeypatch.setattr(publish.target, "resolve", lambda project: target.ModelTarget("model-workspace", "model-id", "Shop"))
    queries = []
    monkeypatch.setattr(publish.powerbi, "execute_dax", lambda workspace, identity, query: queries.append(query) or [{"value": "A"}])
    spec = {"pages": [{"visuals": [{"donut": "Panel", "category": "Customer[Segment]", "values": "Revenue"}]}]}
    assert publish.report_palette_members(project, spec, model, template) == {"Customer[Segment]": ["A"]}
    assert len(queries) == 1
