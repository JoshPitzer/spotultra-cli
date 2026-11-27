import re

import pytest

from spotultra.core import library, mcode, project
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
        source = project.resolve_source(project.Project(project_dir, "P", "W", {"template": name, "params": params}), templates=library.sources())
        assert source["expressions"]["Source"] == template["source_m"].strip(), name
        assert set(template.get("parameters") or {}) <= set(source["expressions"]), name
        row = {k: "x" for k in mcode.PLACEHOLDER.findall(source["table_m"])}
        model = models.profiling("P Discovery", source, None, [row], [project.fill(source["table_m"], row)])
        assert not any(mcode.PLACEHOLDER.search(m) for m in model.expressions.values()), name


def test_parameters_are_m_parameters(project_dir):
    proj = project.Project(
        project_dir, "P", "W", {"parameters": {"Url": {}}, "params": {"Url": 'a"b'}, "source_m": "Web.Contents(Url)", "list_m": "L", "table_m": "T"}
    )
    source = project.resolve_source(proj, templates=library.sources())
    assert source["expressions"]["Url"] == '"a""b" meta [IsParameterQuery = true, Type = "Text", IsParameterQueryRequired = true]'
    assert source["expressions"]["Source"] == "Web.Contents(Url)"


def test_missing_parameter_is_reported(project_dir):
    proj = project.Project(project_dir, "P", "W", {"parameters": {"Url": {}}, "source_m": "S", "list_m": "L", "table_m": "T"})
    with pytest.raises(ProjectError, match="needs params:\nUrl"):
        project.resolve_source(proj, templates=library.sources())


def test_discovery_is_one_fixed_shape_model(project_dir):
    proj = project.Project(project_dir, "P", "W", {"source_m": "Src", "list_m": "L", "table_m": 'Source{[Name = "{{Name}}"]}[Data]', "freshness_m": "F"})
    source = project.resolve_source(proj, templates=library.sources())
    model = models.profiling("P Discovery", source, 10, [{"Name": "a"}], [project.fill(source["table_m"], {"Name": "a"})])
    assert [t.name for t in model.tables] == ["_Tables", "_Freshness", "_Schema", "_Rows", "_Values", "_Times", "_Pairs"]
    assert set(model.expressions) == {"Source", "SourceItem0", *GENERATED}
    assert model.expressions["SourceItem0"] == 'Source{[Name = "a"]}[Data]'
    assert [c.name for c in model.table("_Values").columns] == ["Item", "__row", "Column", "Value", "Kind", "Failed", "Message"]
    assert "Table.FirstN(t, 10)" in model.expressions["SampledTable"]


def test_profile_summary_uses_numeric_range_for_numeric_columns():
    listed = {0: {"Name": "T"}}
    schema = [{"Item": 0, "Name": "Id", "Position": 0, "TypeName": "Int64.Type"}, {"Item": 0, "Name": "Code", "Position": 1, "TypeName": "Text.Type"}]
    stats = [
        {"Item": 0, "Column": "Id", "nonblank": 3, "distinct": 3, "min": "1", "max": "9", "nmin": 1, "nmax": 10},
        {"Item": 0, "Column": "Code", "nonblank": 2, "distinct": 2, "min": "A", "max": "B", "nmin": None, "nmax": None},
    ]
    [t] = profile.summarize(listed, schema, [{"Item": 0, "Rows": 3}], stats, {})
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
    from visual_test_support import template_rules

    from spotultra.core.model import spec
    from spotultra.errors import SpecError

    with pytest.raises(SpecError, match=r"not found: write model\.yaml"):
        spec.load(tmp_path / "model.yaml", rules=template_rules())


def test_unknown_model_keys_are_located(tmp_path):
    import pytest

    from spotultra.core.model import spec
    from spotultra.errors import SpecError

    (tmp_path / "model.yaml").write_text("name: M\ntables:\n  T: {m: 'x', columns: {A: string}}\nexpression:\n  F: 'x'\n")
    from visual_test_support import template_rules

    with pytest.raises(SpecError, match=r"model.yaml:4:1: model: unknown keys \['expression'\]"):
        spec.load(tmp_path / "model.yaml", rules=template_rules())


@pytest.mark.parametrize(
    "given",
    [
        {"source_m": 'Sql.Database("srv.example.invalid", "Sales")', "list_m": "Source", "table_m": 'Source{[Schema = "dbo", Item = "{{Name}}"]}[Data]'},
        {"source_m": 'Json.Document(Web.Contents("https://example.invalid/api"))', "list_m": "L", "table_m": 'Record.Field(Source, "{{Name}}")'},
        {"source_m": 'AzureStorage.DataLake("https://acct.dfs.core.windows.net/fs")', "list_m": "Source", "table_m": 'Source{[Name = "{{Name}}"]}[Content]'},
        {"source_m": 'Snowflake.Databases("acct.snowflakecomputing.com", "WH")', "list_m": "Source", "table_m": 'Source{[Name = "{{Name}}"]}[Data]'},
        {"source_m": 'OData.Feed("https://example.invalid/odata")', "list_m": "Source", "table_m": 'Source{[Name = "{{Name}}"]}[Data]', "params": {}},
        {"source_m": '#table(type table [Name = text], {{"T"}})', "list_m": "Source", "table_m": "Source"},
    ],
)
def test_source_file_without_parameters_needs_none(project_dir, given):
    source = project.resolve_source(project.Project(project_dir, "P", "W", project.given_source(given)), templates=library.sources())
    assert source["expressions"] == {"Source": given["source_m"]}
    assert source["table_m"] == given["table_m"]


def test_source_file_parameters_replace_the_templates(project_dir):
    given = {
        "parameters": {"Account": {}, "Warehouse": {"default": "WH"}},
        "params": {"Account": "acct"},
        "source_m": "Snowflake.Databases(Account, Warehouse)",
        "list_m": "Source",
        "table_m": 'Source{[Name = "{{Name}}"]}[Data]',
    }
    source = project.resolve_source(project.Project(project_dir, "P", "W", project.given_source(given)), templates=library.sources())
    assert set(source["expressions"]) == {"Account", "Warehouse", "Source"}
    templated = {"template": "custom", "params": {}}
    with pytest.raises(ProjectError, match="needs params:\nSourceUrl"):
        project.resolve_source(project.Project(project_dir, "P", "W", templated), templates=library.sources())


@pytest.mark.parametrize(
    ("m_type", "value", "written"),
    [
        ("Text", 'a"b', '"a""b"'),
        ("Number", "-1.5", "-1.5"),
        ("Number", "0x1F", "0x1F"),
        ("Logical", "TRUE", "true"),
        ("Logical", False, "false"),
        ("Date", "2024-02-29", "#date(2024, 2, 29)"),
        ("DateTime", "2024-01-05T08:30", "#datetime(2024, 1, 5, 8, 30, 0)"),
        ("DateTime", "2024-01-05 13:45:30.25", "#datetime(2024, 1, 5, 13, 45, 30.25)"),
        ("DateTimeZone", "2024-01-05T13:45:30-05:30", "#datetimezone(2024, 1, 5, 13, 45, 30, -5, -30)"),
        ("DateTimeZone", "2024-01-05T00:00:00Z", "#datetimezone(2024, 1, 5, 0, 0, 0, 0, 0)"),
        ("Time", "07:05:09", "#time(7, 5, 9)"),
        ("Duration", "1.02:03:04", "#duration(1, 2, 3, 4)"),
        ("Duration", "-00:30", "#duration(-0, -0, -30, -0)"),
        ("Binary", "AQID", '#binary("AQID")'),
        ("Any", "42", "42"),
        ("Any", "true", "true"),
        ("Any", "2024-01-05", "#date(2024, 1, 5)"),
        ("Any", "Sales", '"Sales"'),
    ],
)
def test_parameter_is_written_as_a_literal_of_its_type(project_dir, m_type, value, written):
    proj = project.Project(
        project_dir, "P", "W", {"parameters": {"P": {"type": m_type}}, "params": {"P": value}, "source_m": "S(P)", "list_m": "L", "table_m": "T"}
    )
    expression = project.resolve_source(proj, templates=library.sources())["expressions"]["P"]
    assert expression == f'{written} meta [IsParameterQuery = true, Type = "{m_type}", IsParameterQueryRequired = true]'


def test_parameter_default_is_written_as_its_type(project_dir):
    proj = project.Project(project_dir, "P", "W", {"parameters": {"Rows": {"type": "Number", "default": 100}}, "source_m": "S", "list_m": "L", "table_m": "T"})
    assert project.resolve_source(proj, templates=library.sources())["expressions"]["Rows"].startswith("100 meta")


@pytest.mark.parametrize(
    ("m_type", "value"),
    [
        ("Number", "12:30"),
        ("Logical", "yes"),
        ("Date", "2023-02-29"),
        ("Date", "05/01/2024"),
        ("DateTime", "2024-01-05"),
        ("DateTimeZone", "2024-01-05T10:00"),
        ("Time", "25:00"),
        ("Duration", "1 day"),
        ("Binary", "not base64!"),
    ],
)
def test_parameter_value_invalid_for_its_type_is_refused(project_dir, m_type, value):
    proj = project.Project(
        project_dir, "P", "W", {"parameters": {"P": {"type": m_type}}, "params": {"P": value}, "source_m": "S", "list_m": "L", "table_m": "T"}
    )
    with pytest.raises(ProjectError, match=rf"source param P: '{re.escape(value)}' is not a valid {m_type}; write "):
        project.resolve_source(proj, templates=library.sources())


def test_unknown_parameter_type_is_refused(project_dir):
    proj = project.Project(
        project_dir, "P", "W", {"parameters": {"P": {"type": "Decimal"}}, "params": {"P": "1"}, "source_m": "S", "list_m": "L", "table_m": "T"}
    )
    with pytest.raises(ProjectError, match=r"type Decimal is not a Power Query parameter type; use one of:\nText\nNumber"):
        project.resolve_source(proj, templates=library.sources())


GENERATED = [
    "SourceTables",
    "SourceItems",
    "SampledTable",
    "ForcedTable",
    "ItemSchema",
    "ItemRows",
    "ItemValues",
    "ItemTimes",
    "ItemPairs",
    "ValueKind",
    "ValueText",
    "IsDateTime",
    "ToDateTime",
]


@pytest.mark.parametrize("name", [*GENERATED, "SourceItem0", *(n.lower() for n in GENERATED)])
def test_parameter_may_take_a_generated_name(project_dir, name):
    proj = project.Project(
        project_dir,
        "P",
        "W",
        {"parameters": {name: {}}, "params": {name: "v"}, "source_m": f"Web.Contents({name})", "list_m": "Source", "table_m": 'Source{[Name = "{{Name}}"]}'},
    )
    source = project.resolve_source(proj, templates=library.sources())
    model = models.profiling("P Discovery", source, 10, [{"Name": "a"}], [project.fill(source["table_m"], {"Name": "a"})])
    names = [n for n in model.expressions if n not in {name, "Source"}]
    assert len(names) == len(GENERATED) + 1 and not {n.casefold() for n in names} & {name.casefold(), "source"}
    assert model.expressions[name].startswith('"v" meta')
    named, [item] = models.generated(source, 1)
    renamed = {**dict(zip(GENERATED, named.values(), strict=True)), "SourceItem0": item}
    assert set(renamed.values()) == set(names)
    clash = next((g for g in renamed if g.casefold() == name.casefold()), None)
    assert clash is None or renamed[clash] == (clash + "1" if clash in GENERATED else "SourceItem10")
    assert f"{renamed['SampledTable']}({renamed['SourceItem0']})" in model.expressions[renamed["SourceItems"]]
    assert f"Table.AddColumn({renamed['SourceTables']}, " in model.table("_Tables").m
    assert f"List.Transform({renamed['SourceItems']}, (r) =>" in model.table("_Schema").m
    assert f"try {renamed['ForcedTable']}({renamed['ItemSchema']}(r))" in model.table("_Schema").m
    assert f"{renamed['IsDateTime']}(T, _)" in model.expressions[renamed["ItemTimes"]]
    assert f"{renamed['ToDateTime']}(Record.Field(_, a))" in model.expressions[renamed["ItemPairs"]]
    assert f"{renamed['ValueKind']}(_)" in model.expressions[renamed["ItemValues"]]


def test_generated_names_avoid_names_the_source_uses(project_dir):
    table_m = 'let SourceItem0 = Source{[Name = "{{Name}}"]}[Data], SourceTables = SourceItem0 in SourceTables'
    proj = project.Project(project_dir, "P", "W", {"source_m": 'OData.Feed("https://example.invalid")', "list_m": "Source", "table_m": table_m})
    source = project.resolve_source(proj, templates=library.sources())
    model = models.profiling("P Discovery", source, None, [{"Name": "a"}, {"Name": "b"}], ["A", "B"])
    assert {"SourceItem10", "SourceItem11", "SourceTables1"} <= set(model.expressions)
    assert "SourceItem0" not in model.expressions and "SourceTables" not in model.expressions
    assert model.expressions["SampledTable"] == "(t as table) as table => t"
    assert "Table.AddColumn(SourceTables1, " in models.listing("P Discovery", source).table("_Tables").m


@pytest.mark.parametrize("name", ["Source", "source", "SOURCE"])
def test_source_stays_reserved(project_dir, name):
    proj = project.Project(project_dir, "P", "W", {"parameters": {name: {}}, "params": {name: "x"}, "source_m": "S", "list_m": "L", "table_m": "T"})
    with pytest.raises(ProjectError, match="are reserved: each would duplicate the model's `Source` expression"):
        project.resolve_source(proj, templates=library.sources())
