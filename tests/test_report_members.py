import json
from copy import deepcopy
from pathlib import Path

import pytest
from catalog_test_support import BOUND_MODEL, WORKSPACE
from exchange_test_support import replay
from pbip_test_support import published_tree
from visual_test_support import template_rules

from spotultra.commands.develop import check
from spotultra.commands.shared import report_members, state, target
from spotultra.commands.shared.publish import building, member_palette
from spotultra.commands.shared.session import opening
from spotultra.core import settings
from spotultra.core.catalog import packaged as catalog_packaged
from spotultra.core.catalog import records as catalog_records
from spotultra.core.catalog import roots as catalog_roots
from spotultra.core.model import spec as model_spec
from spotultra.core.model.semantic import Column, Measure, Model, Table
from spotultra.core.report import palette
from spotultra.core.report import writer as report_writer
from spotultra.errors import ServiceError, SpecError

MODEL_WORKSPACE = "00000000-0000-4000-8000-0000000000a2"
KNOWN_MODEL = "00000000-0000-4000-8000-0000000000b2"
QUERY = "EVALUATE SELECTCOLUMNS(VALUES('Group''s Table'[Category]] Label]), \"value\", 'Group''s Table'[Category]] Label]) ORDER BY [value]"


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
    required = report_members.required(spec, model, template)
    assert len(required) == 1 and palette.key(required[0]) == "Group's Table[Category] Label]"
    queries = report_members.queries(spec, model, template)
    assert len(queries) == 1
    assert queries[0] == ("Group's Table[Category] Label]", QUERY)
    members = report_members.values({key: [{"value": "A"}, {"value": "B"}, {"value": None}] for key, _ in queries})
    assert members == {"Group's Table[Category] Label]": ["A", "B", None]}
    assert (spec, model, template) == original


@pytest.mark.parametrize("colours", [[], ["#112233"]])
def test_no_query_is_needed_for_empty_or_one_colour_palettes(colours):
    assert report_members.queries(_spec(), _model(), _template(colours)) == []
    assert report_members.values({}) == {}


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
    queries = report_members.queries(spec, model, template)
    assert [query for _, query in queries] == [QUERY]
    members = report_members.values({key: [{"value": "A"}, {"value": "B"}] for key, _ in queries})
    assert members == {"Group's Table[Category] Label]": ["A", "B"]}
    assert (model, template, spec) == before


@pytest.mark.parametrize("rows", [None, {}, [None], [{"other": "A"}]])
def test_malformed_bound_model_member_rows_are_reported(rows):
    [(key, _)] = report_members.queries(_spec(), _model(), _template())
    with pytest.raises(ServiceError, match="did not return typed value rows"):
        report_members.values({key: rows})


def _configured(project_dir, report_dir, colours=None):
    folder = catalog_records.report_template_dir(catalog_roots.catalog_root())
    settings.set_values(folder, {"layout": {"slots": [_slot(colours)]}})
    model = model_spec.load(project_dir / "model.yaml", rules=template_rules())[0]
    (report_dir / "report.yaml").write_text(
        "name: Shop Report\npages:\n  - name: One\n    visuals:\n      - donut: Current caption\n        category: Customer[Segment]\n        values: Revenue\n"
    )
    return model, settings.report_template_in(folder)


def _native_palette(folder):
    path = next(published_tree(folder, Path(folder).parent).glob("definition/pages/*/visuals/*/visual.json"))
    return json.loads(path.read_text())["visual"]["objects"]["dataPoint"]


def _shape(model):
    return {
        "tables": [{"Name": t.name} for t in model.tables],
        "columns": [{"Table": t.name, "Name": c.name, "DataType": c.type} for t in model.tables for c in t.columns],
        "measures": [{"Table": t.name, "Name": m.name, "Expression": m.expr} for t in model.tables for m in t.measures],
        "relationships": [],
    }


def _queried(tenant):
    return [arguments for tool, arguments in tenant.calls if tool == "run_queries"]


def test_real_report_build_resolves_members_against_its_bound_model(project_dir, report_dir, tenant):
    model, _ = _configured(project_dir, report_dir)
    settings_file = report_dir / "spotultra.yaml"
    settings_file.write_text(settings_file.read_text() + f"model_workspace: {MODEL_WORKSPACE}\n")
    tenant.shape = _shape(model)
    tenant.query = lambda query: [{"value": "A"}, {"value": "B"}]
    built = replay(tenant, report_dir, lambda project, work: building.build_report(project, work), command="report")
    assert _queried(tenant) == [{"workspace": MODEL_WORKSPACE, "item": BOUND_MODEL}]
    entries = _native_palette(built["folder"])
    assert [entry["selector"]["data"][0]["scopeId"]["Comparison"]["Right"]["Literal"]["Value"] for entry in entries if "selector" in entry] == ["'A'", "'B'"]


def test_model_target_resolution_uses_its_known_deployed_model_id(project_dir, report_dir, tenant, monkeypatch):
    model, template = _configured(project_dir, report_dir)
    state.record(opening.open_project(project_dir), "semantic_model", item_id=KNOWN_MODEL, workspace_id=WORKSPACE, name="Shop")
    monkeypatch.setattr(target, "resolve", lambda *args: pytest.fail("the known target must not be rediscovered"))
    tenant.query = lambda query: [{"value": "A"}]
    spec = report_writer.load(report_dir / "report.yaml")
    replay(tenant, project_dir, lambda project, work: member_palette.report_palette_members(project, spec, model, template, work, None), command="report")
    assert _queried(tenant) == [{"workspace": WORKSPACE, "item": KNOWN_MODEL}]


def test_report_build_reuses_a_resolved_cross_workspace_model_target(project_dir, report_dir, tenant, monkeypatch):
    model, _ = _configured(project_dir, report_dir)
    bound = target.ModelTarget(MODEL_WORKSPACE, KNOWN_MODEL)
    monkeypatch.setattr(target, "resolve", lambda *args: pytest.fail("the resolved target must not be rediscovered"))
    tenant.query = lambda query: [{"value": "A"}]
    replay(tenant, report_dir, lambda project, work: building.build_report(project, work, model=model, bound=bound), command="report")
    assert _queried(tenant) == [{"workspace": bound.workspace_id, "item": bound.model_id}]


def test_build_without_member_requirement_keeps_its_offline_path(project_dir, report_dir, tenant, monkeypatch):
    model, _ = _configured(project_dir, report_dir, ["#112233"])
    monkeypatch.setattr(target, "resolve", lambda *args: pytest.fail("one colour needs no model lookup"))
    tenant.query = lambda query: pytest.fail("one colour needs no member query")
    built = replay(tenant, report_dir, lambda project, work: building.build_report(project, work, model=model), command="report")
    assert built["pages"] == 1 and tenant.calls == []


def test_missing_deployed_model_has_an_actionable_palette_error(project_dir, report_dir, tenant):
    model, template = _configured(project_dir, report_dir)
    spec = {"pages": [{"visuals": [{"donut": "Panel", "category": "Customer[Segment]", "values": "Revenue"}]}]}
    with pytest.raises(ServiceError, match=r"panel palettes.*deploy and refresh the semantic model first"):
        replay(tenant, project_dir, lambda project, work: member_palette.report_palette_members(project, spec, model, template, work, None), command="report")
    assert tenant.calls == []


def test_report_check_resolves_palette_members_and_collects_service_errors(project_dir, report_dir, tenant):
    model, _ = _configured(project_dir, report_dir)
    tenant.query = lambda query: [{"value": "A"}, {"value": "B"}]
    assert replay(tenant, report_dir, lambda project, work: check.run(project, work, shape=model), command="check")["report"]["pages"] == 1
    assert _queried(tenant) == [{"workspace": WORKSPACE, "item": BOUND_MODEL}]

    def denied(query):
        raise Exception("no model query permission")

    tenant.query = denied
    with pytest.raises(SpecError, match="no model query permission"):
        replay(tenant, report_dir, lambda project, work: check.run(project, work, shape=model), command="check")


def test_project_layout_override_is_used_for_member_requirements(project_dir, report_dir, tenant):
    model, template = _configured(project_dir, report_dir, ["#112233"])
    queries = []
    tenant.query = lambda query: queries.append(query) or [{"value": "A"}]
    spec = {"pages": [{"visuals": [{"donut": "Panel", "category": "Customer[Segment]", "values": "Revenue"}]}]}

    def members(project, work):
        project.theme = {"layout": {"slots": [_slot()]}}
        return member_palette.report_palette_members(project, spec, model, template, work, target.resolve(project))

    assert replay(tenant, report_dir, members, command="check") == {"Customer[Segment]": ["A"]}
    assert len(queries) == 1
