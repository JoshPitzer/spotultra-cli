import re

import pytest

from spotultra.core import library, project
from spotultra.core.discovery import models, profile
from spotultra.errors import ProjectError


def test_fill_escapes_quotes():
    assert project.fill('"{{a}}" & {{ b }}', {"a": 'x"y', "b": 1}) == '"x""y" & 1'


def test_fill_requires_values():
    with pytest.raises(ProjectError, match="missing template value: b"):
        project.fill("{{b}}", {})


def test_every_template_resolves(project_dir):
    for name, template in library.sources().items():
        params = {k: "x" for k in template.get("parameters") or {}}
        source = project.resolve_source(project.Project(project_dir, "P", "W", {"template": name, "params": params}))
        assert source["expressions"]["Source"] == template["source_m"].strip(), name
        assert set(template.get("parameters") or {}) <= set(source["expressions"]), name
        function = models.model("P Discovery", source, None).expressions["SourceTable"]
        assert not re.search(r"\{\{\s*[A-Za-z_]\w*\s*\}\}", function), name


def test_parameters_are_m_parameters(project_dir):
    proj = project.Project(
        project_dir, "P", "W", {"parameters": {"Url": {}}, "params": {"Url": 'a"b'}, "source_m": "Web.Contents(Url)", "list_m": "L", "table_m": "T"}
    )
    source = project.resolve_source(proj)
    assert source["expressions"]["Url"] == '"a""b" meta [IsParameterQuery = true, Type = "Text", IsParameterQueryRequired = true]'
    assert source["expressions"]["Source"] == "Web.Contents(Url)"


def test_missing_parameter_is_reported(project_dir):
    proj = project.Project(project_dir, "P", "W", {"parameters": {"Url": {}}, "source_m": "S", "list_m": "L", "table_m": "T"})
    with pytest.raises(ProjectError, match="needs params: Url"):
        project.resolve_source(proj)


def test_table_function_reads_navigation_keys_from_row():
    assert models.table_function('Source{[Schema = "{{Schema}}", Item = "{{Item}}"]}[Data]') == (
        '(row as record) as table =>\n    Source{[Schema = "" & Text.From(Record.Field(row, "Schema")) & "", '
        'Item = "" & Text.From(Record.Field(row, "Item")) & ""]}[Data]'
    )


def test_discovery_is_one_fixed_shape_model(project_dir):
    proj = project.Project(project_dir, "P", "W", {"source_m": "Src", "list_m": "L", "table_m": 'Source{[Name = "{{Name}}"]}[Data]', "freshness_m": "F"})
    model = models.model("P Discovery", project.resolve_source(proj), 10)
    assert [t.name for t in model.tables] == ["_Tables", "_Schema", "_Rows", "_Values", "_Times", "_Pairs", "_Freshness"]
    assert set(model.expressions) == {"Source", "SourceTables", "SourceTable", "SampledTable", "ValueKind", "IsDateTime", "ToDateTime"}
    assert [c.name for c in model.table("_Values").columns] == ["Table", "__row", "Column", "Value", "Kind"]
    assert "Table.FirstN(SourceTable(row), 10)" in model.expressions["SampledTable"]


def test_profile_summary_uses_numeric_range_for_numeric_columns():
    listed = [{"Name": "T"}]
    schema = [{"Table": "T", "Name": "Id", "Position": 0, "TypeName": "Int64.Type"}, {"Table": "T", "Name": "Code", "Position": 1, "TypeName": "Text.Type"}]
    stats = [
        {"Table": "T", "Column": "Id", "nonblank": 3, "distinct": 3, "min": "1", "max": "9", "nmin": 1, "nmax": 10},
        {"Table": "T", "Column": "Code", "nonblank": 2, "distinct": 2, "min": "A", "max": "B", "nmin": None, "nmax": None},
    ]
    [t] = profile.summarize(listed, schema, [{"Table": "T", "Rows": 3}], stats, {})
    assert (t["columns"][0]["min"], t["columns"][0]["max"], t["columns"][0]["blank"]) == (1, 10, 0)
    assert (t["columns"][1]["min"], t["columns"][1]["blank"]) == ("A", 1)


def test_cli_json_works_before_and_after_the_command():
    from spotultra.cli import parser as cli_parser

    assert cli_parser.build().parse_args(["--json", "check"]).json and cli_parser.build().parse_args(["check", "--json"]).json
    assert cli_parser.build().parse_args(["check"]).json is False


def test_project_yaml_error_is_located(tmp_path):
    import pytest

    from spotultra.core import project
    from spotultra.errors import ProjectError

    (tmp_path / "spotultra.yaml").write_text("name: x\nworkspace: W\n  sample_rows: 1\n")
    with pytest.raises(ProjectError, match=r"spotultra.yaml:3:\d+: invalid YAML"):
        project.load(tmp_path)


def test_missing_model_yaml_says_to_write_it(tmp_path):
    import pytest
    from conftest import template_rules

    from spotultra.core.model import spec
    from spotultra.errors import SpecError

    with pytest.raises(SpecError, match=r"not found: write model\.yaml"):
        spec.load(tmp_path / "model.yaml", rules=template_rules())


def test_unknown_model_keys_are_located(tmp_path):
    import pytest

    from spotultra.core.model import spec
    from spotultra.errors import SpecError

    (tmp_path / "model.yaml").write_text("name: M\ntables:\n  T: {m: 'x', columns: {A: string}}\nexpression:\n  F: 'x'\n")
    from conftest import template_rules

    with pytest.raises(SpecError, match=r"model.yaml:4:1: model: unknown keys \['expression'\]"):
        spec.load(tmp_path / "model.yaml", rules=template_rules())
