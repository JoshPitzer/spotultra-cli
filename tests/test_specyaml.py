import pytest
from catalog_test_support import WORKSPACE
from exchange_test_support import replay
from visual_test_support import template_rules

from spotultra.commands.shared import state
from spotultra.commands.shared.publish import building, deployment
from spotultra.commands.shared.session import opening
from spotultra.core import checks, specyaml
from spotultra.core.model import spec as model_spec
from spotultra.errors import ProjectError, SpecError

OTHER_WORKSPACE = "00000000-0000-4000-8000-0000000000a2"
SOMEONE_ELSES = "00000000-0000-4000-8000-0000000000d1"
REPORT_ITEM = "00000000-0000-4000-8000-0000000000d2"


def _shape(model) -> dict:
    return {
        "tables": [{"Name": t.name} for t in model.tables],
        "columns": [
            {"Table": t.name, "Name": c.name, "DataType": c.type, "IsHidden": c.hidden, "SortByColumn": c.sort_by} for t in model.tables for c in t.columns
        ],
        "measures": [{"Table": t.name, "Name": m.name, "Expression": m.expr, "FormatString": m.format} for t in model.tables for m in t.measures],
        "relationships": [
            {"FromTable": r.from_table, "FromColumn": r.from_column, "ToTable": r.to_table, "ToColumn": r.to_column} for r in model.relationships
        ],
    }


def _deploy(tenant, project_dir, replace=None, approved=False):
    return replay(
        tenant, project_dir, lambda project, work: deployment.deploy_model(project, work, refresh=False, replace=replace), command="model", approved=approved
    )


def test_keys_and_scalars_keep_raw_text(tmp_path):
    path = tmp_path / "x.yaml"
    path.write_text("labels: {NO: Norway, ON: Ontario, 010: ten, 08: eight, 1: one, true: yes, null: none, Y: Yes}\nother: 1.50\n")
    data = specyaml.load(path)
    assert data["labels"] == {"NO": "Norway", "ON": "Ontario", "010": "ten", "08": "eight", "1": "one", "true": True, "null": "none", "Y": True}
    assert data["labels"].raw["true"] == "yes" and data["labels"].raw["Y"] == "Yes"
    assert specyaml.raw(data, "other") == "1.50" and data["other"] == 1.5
    assert data.marks["other"] == (2, 1)


def test_invalid_yaml_and_duplicate_keys_are_located(tmp_path):
    path = tmp_path / "bad.yaml"
    path.write_text("a: [1, 2\nb: 3\n")
    with pytest.raises(SpecError, match=r"bad\.yaml:\d+:\d+: invalid YAML"):
        specyaml.load(path)
    path.write_text("a: 1\nb: 2\na: 3\n")
    with pytest.raises(SpecError, match=r"bad\.yaml:3:1: duplicate key 'a'"):
        specyaml.load(path)


def test_model_reports_every_error_with_location_and_quoting_hint(project_dir):
    path = project_dir / "model.yaml"
    text = path.read_text()
    text = text.replace("Amount: decimal", "Amount: {type: decimal, desc: Invoiced, USD.}")
    text = text.replace("Shipped: date", "Shipped: {type: date, desc: Ship date, local time.}")
    path.write_text(text)
    lines = text.splitlines()
    with pytest.raises(SpecError) as e:
        model_spec.load(path, rules=template_rules())
    message = str(e.value)
    amount = next(i for i, line in enumerate(lines, 1) if "Amount:" in line)
    shipped = next(i for i, line in enumerate(lines, 1) if "Shipped:" in line)
    assert f"model.yaml:{amount}:" in message and f"model.yaml:{shipped}:" in message
    assert "Order[Amount]: unknown keys ['USD.']" in message and "Order[Shipped]: unknown keys ['local time.']" in message
    assert message.count("quote that value") == 2 and "'desc' value" in message


def test_model_collects_errors_across_tables_measures_and_relationships(project_dir):
    path = project_dir / "model.yaml"
    text = path.read_text().replace("SegmentSort: int64 hidden", "SegmentSort: int65 hidden").replace("Order[CustomerId] ->", "Order[CustomerId] =>")
    path.write_text(text.replace('{name: Orders, expr: "COUNTROWS(Order)"}', '{name: Orders, exp: "COUNTROWS(Order)"}'))
    with pytest.raises(SpecError) as e:
        model_spec.load(path, rules=template_rules())
    message = str(e.value)
    assert "unknown type int65" in message and "needs name and expr" in message and "relationship 'Order[CustomerId] =>" in message
    assert len(message.splitlines()) == 3


def test_report_errors_are_located_and_collected(project_dir, report_dir, tenant):
    path = report_dir / "report.yaml"
    path.write_text(path.read_text().replace("sort: Revenue desc", "sort: Revenue desc\n        colour: red").replace("values: [Orders]", "values: [Profit]"))
    model = model_spec.load(project_dir / "model.yaml", rules=template_rules())[0]
    with pytest.raises(SpecError) as e:
        replay(tenant, report_dir, lambda project, work: building.build_report(project, work, model=model), command="report")
    message = str(e.value)
    assert "report.yaml:" in message and "unknown keys ['colour']" in message and "unknown measure 'Profit'" in message


def test_checks_report_unknown_keys_with_hint(tmp_path):
    path = tmp_path / "checks.yaml"
    path.write_text(
        '- {name: rows, dax: "COUNTROWS(T)", expect: 3, source: structural}\n- {name: won value, about 16M, dax: "[Won]", source: structural}\n- {dax: "1"}\n'
    )
    with pytest.raises(SpecError) as e:
        checks.load(path)
    message = str(e.value)
    assert "checks.yaml:2:3: check 'won value': unknown keys ['about 16M']" in message and "quote that value" in message
    assert "checks.yaml:3:3: each check needs name and dax" in message


def test_an_item_the_project_did_not_deploy_needs_replace_and_approval(project_dir, tenant):
    with pytest.raises(ProjectError, match="did not author"):
        _deploy(tenant, project_dir, replace={"semantic_model": SOMEONE_ELSES})
    assert [call for call in tenant.calls if call[0] == "deploy_item"] == []
    item = _deploy(tenant, project_dir, replace={"semantic_model": SOMEONE_ELSES}, approved=True)
    assert item["created"] is False and item["id"] == SOMEONE_ELSES
    assert tenant.calls[0] == ("deploy_item", {"workspace": WORKSPACE, "type": "SemanticModel", "item": SOMEONE_ELSES})
    recorded = state.item(opening.open_project(project_dir), "semantic_model")
    assert recorded["item_id"] == SOMEONE_ELSES and recorded["workspace_id"] == WORKSPACE and len(recorded["definition_sha256"]) == 64


def test_item_recorded_in_state_is_replaced_silently(project_dir, tenant):
    first = _deploy(tenant, project_dir)
    assert first["created"] is True
    tenant.calls.clear()
    assert _deploy(tenant, project_dir)["created"] is False
    assert tenant.calls[0] == ("deploy_item", {"workspace": WORKSPACE, "type": "SemanticModel", "item": first["id"]})
    settings = project_dir / "spotultra.yaml"
    settings.write_text(settings.read_text().replace(WORKSPACE, OTHER_WORKSPACE))
    tenant.calls.clear()
    again = _deploy(tenant, project_dir)
    assert tenant.calls[0] == ("deploy_item", {"workspace": OTHER_WORKSPACE, "type": "SemanticModel"}) and again["created"] is True


def test_deploy_report_reports_created(project_dir, report_dir, tenant):
    tenant.shape = _shape(model_spec.load(project_dir / "model.yaml", rules=template_rules())[0])
    project = opening.open_project(report_dir)
    state.record(project, "report", name="Shop Report", workspace_id=WORKSPACE, item_id=REPORT_ITEM)
    result = replay(tenant, report_dir, lambda project, work: deployment.deploy_report(project, work), command="report")
    assert result["created"] is False and result["id"] == REPORT_ITEM
    assert ("deploy_item", {"workspace": WORKSPACE, "type": "Report", "item": REPORT_ITEM}) in tenant.calls


@pytest.mark.parametrize(
    ("raw", "got", "status"),
    [
        ('"00123"', "00123", "pass"),
        ("'010'", "010", "pass"),
        ('"1.50"', 1.5, "pass"),
        ("010", 10, "pass"),
        ("1.50", 1.5, "pass"),
        ("ON", "ON", "pass"),
        ("true", True, "pass"),
        ("NO", False, "FAIL"),
    ],
)
def test_check_expect_is_raw_text_unless_numeric(tmp_path, raw, got, status):
    path = tmp_path / "checks.yaml"
    path.write_text(f"- {{name: c, dax: '1', expect: {raw}, source: structural}}\n")
    assert checks.evaluate(checks.load(path)[0], got)["status"] == status


def test_measure_names_stay_literal(project_dir):
    path = project_dir / "model.yaml"
    path.write_text(path.read_text().replace("{name: Orders,", "{name: NO,").replace("{name: Revenue,", "{name: 010,"))
    model, _ = model_spec.load(path, rules=template_rules())
    assert [m.name for m in model.table("_Measures").measures if m.zero_for is None] == ["010", "NO"]


def test_check_collects_model_and_checks_errors_in_one_run_and_report_errors_in_its_project(project_dir, report_dir, tenant):
    from spotultra.commands.develop import check

    good = model_spec.load(project_dir / "model.yaml", rules=template_rules())[0]
    path = project_dir / "model.yaml"
    path.write_text(path.read_text().replace("Amount: decimal", "Amount: decmal"))
    (project_dir / "checks.yaml").write_text("- {name: a, dax: 'Foo[Bar]', source: structural}\n- {dax: '1'}\n")
    with pytest.raises(SpecError) as e:
        check.run(opening.open_project(project_dir), None)
    lines = str(e.value).splitlines()
    assert any("decmal" in m and m.startswith("model.yaml:") for m in lines)
    assert any(m.startswith("checks.yaml:2:3:") for m in lines) and any("Foo" in m and m.startswith("checks.yaml:1:3:") for m in lines)
    report = report_dir / "report.yaml"
    report.write_text(report.read_text().replace("values: [Orders]", "values: [Orderz]"))
    with pytest.raises(SpecError) as e:
        replay(tenant, report_dir, lambda project, work: check.run(project, work, good), command="check")
    assert any("Orderz" in m and m.startswith("report.yaml:") for m in str(e.value).splitlines())


@pytest.mark.parametrize(("raw", "status"), [("0", "pass"), ("'0'", "pass"), ("0.0", "pass"), ("1", "FAIL"), ("''", "pass"), ("x", "FAIL")])
def test_a_blank_result_compares_as_zero_or_empty_text(tmp_path, raw, status):
    path = tmp_path / "checks.yaml"
    path.write_text(f"- {{name: c, dax: '1', expect: {raw}, source: structural}}\n")
    result = checks.evaluate(checks.load(path)[0], None)
    assert (result["status"], result["got"], result["detail"]) == (status, None, "got: BLANK")


def test_a_blank_result_without_an_expectation_passes_with_no_detail():
    assert checks.evaluate({"name": "c"}, None) == {"name": "c", "status": "pass", "got": None, "expect": None}


@pytest.mark.parametrize(
    ("line", "message"),
    [
        ('- {name: x, column: "T[C]", source: structural}', "needs in: \\[values\\] or between:"),
        ('- {name: x, column: "T[C]", in: [], source: structural}', "non-empty list"),
        ('- {name: x, column: "T[C]", between: [1], source: structural}', "between: must be \\[low, high\\]"),
        ('- {name: x, column: "T[C]", in: [1], expect: 2, source: structural}', "apply to dax checks"),
        ('- {name: x, dax: "1", by: "T[C]", in: [1], source: structural}', "not with by:"),
        ('- {name: x, dax: "1", between: [1], source: structural}', "between: must be \\[low, high\\]"),
        ('- {name: x, dax: "1", by: "nope", source: structural}', "by must be Table\\[Column\\]"),
        ("- {name: x, column: C, in: [1], source: structural}", "column must be Table\\[Column\\]"),
        ("- {name: x}", "each check needs name and dax"),
    ],
)
def test_check_shapes_are_validated(tmp_path, line, message):
    path = tmp_path / "checks.yaml"
    path.write_text(line + "\n")
    with pytest.raises(SpecError, match=message):
        checks.load(path)


def test_field_parses_quoted_and_plain_tables():
    assert checks.field("'Sales Order'[Amount]") == ("Sales Order", "Amount")
    assert checks.field("Order[Amount]") == ("Order", "Amount")
    assert checks.field("Order") is None


def test_flow_list_with_bracketed_fields_gets_a_hint(tmp_path):
    path = tmp_path / "report.yaml"
    path.write_text("values: [Account[Account Name], Revenue]\n")
    with pytest.raises(SpecError, match="cannot hold Table\\[Column\\] items unquoted"):
        specyaml.load(path)


@pytest.mark.parametrize(
    ("check", "got", "status"),
    [
        ({"name": "c", "dax": "1", "between": [0.2, 0.6]}, 0.4, "pass"),
        ({"name": "c", "dax": "1", "between": [0.2, 0.6]}, 0.7, "FAIL"),
        ({"name": "c", "dax": "1", "between": [0.2, 0.6]}, None, "FAIL"),
        ({"name": "c", "dax": "1", "in": [1, 2]}, 2, "pass"),
        ({"name": "c", "dax": "1", "in": ["Current", "Stale"]}, "Stale", "pass"),
        ({"name": "c", "dax": "1", "in": ["Current", "Stale"]}, "Old", "FAIL"),
    ],
)
def test_scalar_dax_checks_take_between_and_in(check, got, status):
    result = checks.evaluate(check, got)
    assert result["status"] == status and result["got"] == got
    assert result["expect"].startswith("between [0.2, 0.6]" if "between" in check else "in:\n")


@pytest.mark.parametrize(
    ("line", "message"),
    [
        ('- {name: x, column: "T[C]", between: [1, 2], blank: true, source: structural}', "blank: true \\(allow BLANK\\) applies to column checks with in:"),
        ('- {name: x, dax: "1", blank: true, source: structural}', "blank: applies to column checks with in:"),
    ],
)
def test_blank_key_is_only_for_in_checks(tmp_path, line, message):
    path = tmp_path / "checks.yaml"
    path.write_text(line + "\n")
    with pytest.raises(SpecError, match=message):
        checks.load(path)
