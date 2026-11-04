import json

import pytest
from conftest import template_rules

from spotultra.commands import publish
from spotultra.core import checks, specyaml
from spotultra.core.model import spec as model_spec
from spotultra.core.project import load
from spotultra.errors import ProjectError, SpecError


def _xmla_only(original):
    return lambda section, key: "powerbi://example" if key == "powerbi_xmla" else original(section, key)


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


def test_report_errors_are_located_and_collected(project_dir, report_dir):
    path = report_dir / "report.yaml"
    path.write_text(
        path.read_text().replace("sort: Revenue desc", "sort: Revenue desc\n            colour: red").replace("values: [Orders]", "values: [Profit]")
    )
    with pytest.raises(SpecError) as e:
        publish.build_report(load(report_dir), model=model_spec.load(project_dir / "model.yaml", rules=template_rules())[0])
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


class _Fabric:
    def __init__(self, existing=None):
        self.existing, self.deployed = existing, []

    def find(self, workspace, item_type, name):
        return self.existing

    def deploy(self, workspace, item_type, name, parts, existing):
        self.deployed.append((item_type, name, existing))
        return {"type": item_type, "name": name, "id": existing or "new-id", "created": existing is None}


def _stub(monkeypatch, fabric):
    monkeypatch.setattr(publish, "fabric", fabric)


def test_same_named_item_not_deployed_from_project_needs_replace(project_dir, monkeypatch):
    fabric = _Fabric(existing="someone-elses")
    _stub(monkeypatch, fabric)
    project = load(project_dir)
    folder = publish.build_model(project)["folder"]
    with pytest.raises(ProjectError, match="pass --replace"):
        publish.deploy_folder("ws", folder, project)
    assert fabric.deployed == []
    item = publish.deploy_folder("ws", folder, project, replace=True)
    assert item["created"] is False and fabric.deployed == [("SemanticModel", "Shop", "someone-elses")]
    recorded = json.loads((project_dir / ".spotultra" / "state.json").read_text())["SemanticModel:Shop"]
    assert recorded["item_id"] == "someone-elses" and recorded["workspace_id"] == "ws" and len(recorded["definition_sha256"]) == 64


def test_item_recorded_in_state_is_replaced_silently(project_dir, monkeypatch):
    fabric = _Fabric()
    _stub(monkeypatch, fabric)
    project = load(project_dir)
    folder = publish.build_model(project)["folder"]
    assert publish.deploy_folder("ws", folder, project)["created"] is True
    fabric.existing = "new-id"
    assert publish.deploy_folder("ws", folder, project)["created"] is False
    fabric.existing = "new-id"
    with pytest.raises(ProjectError):
        publish.deploy_folder("other-ws", folder, project)


def test_deploy_report_reports_created(project_dir, report_dir, monkeypatch):
    fabric = _Fabric(existing="report-id")
    fabric.workspace_id = lambda w: "ws"
    fabric.workspace_name = lambda w: "Test"
    fabric.find = lambda ws, item_type, name: "model-id" if item_type == "SemanticModel" else "report-id"
    _stub(monkeypatch, fabric)
    monkeypatch.setattr(publish.target, "fabric", fabric)
    monkeypatch.setattr(publish.target, "read_shape", lambda found: model_spec.load(project_dir / "model.yaml", rules=template_rules())[0])
    monkeypatch.setattr(publish.config, "get", _xmla_only(publish.config.get))
    monkeypatch.setattr(publish.powerbi, "report_url", lambda w, r: "url")
    project = load(report_dir)
    publish.state.record(project, "Report", "Shop Report", workspace_id="ws", item_id="report-id")
    result = publish.deploy_report(project)
    assert result["created"] is False and result["id"] == "report-id"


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


def test_banner_error_is_located(project_dir, report_dir):
    path = report_dir / "report.yaml"
    path.write_text(path.read_text().replace("banner: Revenue", "banner: Nonexistent"))
    with pytest.raises(SpecError) as e:
        publish.build_report(load(report_dir), model=model_spec.load(project_dir / "model.yaml", rules=template_rules())[0])
    assert str(e.value).startswith("report.yaml:3:1: unknown measure 'Nonexistent'")


def test_check_collects_model_and_checks_errors_in_one_run_and_report_errors_in_its_project(project_dir, report_dir):
    from spotultra.commands import check

    good = model_spec.load(project_dir / "model.yaml", rules=template_rules())[0]
    path = project_dir / "model.yaml"
    path.write_text(path.read_text().replace("Amount: decimal", "Amount: decmal"))
    (project_dir / "checks.yaml").write_text("- {name: a, dax: 'Foo[Bar]', source: structural}\n- {dax: '1'}\n")
    with pytest.raises(SpecError) as e:
        check.run(load(project_dir))
    lines = str(e.value).splitlines()
    assert any("decmal" in m and m.startswith("model.yaml:") for m in lines)
    assert any(m.startswith("checks.yaml:2:3:") for m in lines) and any("Foo" in m and m.startswith("checks.yaml:1:3:") for m in lines)
    report = report_dir / "report.yaml"
    report.write_text(report.read_text().replace("values: [Orders]", "values: [Orderz]"))
    with pytest.raises(SpecError) as e:
        check.run(load(report_dir), good)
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
    assert result["expect"].startswith("between" if "between" in check else "in")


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
