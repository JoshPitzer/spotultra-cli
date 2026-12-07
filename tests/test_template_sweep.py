import re

import pytest
import yaml
from pbip_test_support import published_tree
from text_test_support import ENCODING

from spotultra.commands.shared.publish import loading, navigation
from spotultra.core import library, mcode
from spotultra.core.discovery import models
from spotultra.core.model import tmdl
from spotultra.core.project import Project, fill, resolve_source
from spotultra.errors import ProjectError

NAMES = [
    "Order Lines",
    'Say "Hi"',
    "O'Brien",
    "a#(lf)b",
    "Sales #(EU)",
    "a]b",
    "a\nb",
    "a\r\nb",
    "line sep",
    "Umsätze",
    "each",
    "let",
    " lead",
    "trail ",
    "x" * 300,
]


def literals(m: str) -> list[str]:
    found, i = [], 0
    while i < len(m):
        if m.startswith("//", i):
            i = m.find("\n", i) if "\n" in m[i:] else len(m)
        elif m[i] == '"' or m.startswith('#"', i):
            i += 2 if m[i] == "#" else 1
            out = []
            while True:
                ch = m[i]
                assert ch not in "\r\n  \u0085", f"raw line break inside a literal: {m!r}"
                if ch == '"' and m[i + 1 : i + 2] == '"':
                    out.append('"')
                    i += 2
                elif ch == '"':
                    i += 1
                    break
                elif m.startswith("#(", i):
                    j = m.index(")", i)
                    code = m[i + 2 : j]
                    out.append({"#": "#", "cr": "\r", "lf": "\n", "tab": "\t"}.get(code) or chr(int(code, 16)))
                    i = j + 1
                else:
                    out.append(ch)
                    i += 1
            found.append("".join(out))
        else:
            i += 1
    return found


def test_m_text_escapes_round_trip():
    for name in [*NAMES, "#(", "##(", "\x00\x1f\x7f\u0085 "]:
        assert literals(mcode.text(name)) == [name]


def _project(project_dir, template):
    declared = library.sources()[template].get("parameters") or {}
    params = {k: "1" if (v or {}).get("type") == "Number" else "p" for k, v in declared.items()}
    return Project(project_dir, "P", "W", {"template": template, "params": params})


@pytest.mark.parametrize("template", sorted(library.sources()))
def test_every_template_round_trips_any_source_name(project_dir, tmp_path, template):
    project = _project(project_dir, template)
    source = resolve_source(project, library.sources())
    keys = {"Name", *(source.get("list_columns") or [])}
    rows = [{k: ("Sheet" if k == "Kind" else name) for k in keys} for name in NAMES]
    discovery = models.profiling("D", source, None, rows, [navigation.model_source(project)["navigate"](row) for row in rows])
    _, items = models.generated(source, len(rows))
    for name, item in zip(NAMES, items, strict=True):
        assert name in literals(discovery.expressions[item]) and not mcode.PLACEHOLDER.search(discovery.expressions[item]), (template, name)
    literals(discovery.expressions[models.generated(source)[0]["items"]])
    for name in NAMES:
        mapping = {k: ("Sheet" if k == "Kind" else name) for k in keys}
        model = {"name": "M", "tables": {"T": {"source": mapping, "columns": {"C": {"from": name}}}}}
        (project_dir / "model.yaml").write_text(yaml.safe_dump(model, allow_unicode=True), encoding=ENCODING)
        built, _ = loading.load_model(project)
        m = built.table("T").m
        found = literals(m)
        assert name in found, (template, name)
        folder = tmdl.write(built, project_dir / "build")
        written = next((published_tree(folder, tmp_path) / "definition" / "tables").glob("*.tmdl")).read_text()
        for line in written.splitlines():
            assert not re.search(r'"[^"]*$', line) or line.count('"') % 2 == 0 or "///" in line, (template, name, line)


@pytest.mark.parametrize(
    ("table_m", "values", "filled"),
    [
        ('Source{[Name = "{{Name}}"]}[Data]', {"Name": 'Say "Hi"'}, 'Source{[Name = "Say ""Hi"""]}[Data]'),
        ('Source{[Id = "{{Id}}"]}[Data]', {"Id": 7}, 'Source{[Id = "7"]}[Data]'),
        ("Source{{{Index}}}[Data]", {"Index": 3}, "Source{3}[Data]"),
        ("Source{{{Index}}}[Data]", {"Index": "3"}, 'Source{"3"}[Data]'),
        ("Table.FirstN(Source{[Name = {{Name}}]}[Data], {{Rows}})", {"Name": "a\nb", "Rows": 2.5}, 'Table.FirstN(Source{[Name = "a#(000A)b"]}[Data], 2.5)'),
        ("if {{On}} then Source else null", {"On": True}, "if true then Source else null"),
        ('Source[#"{{Name}}"]', {"Name": 'Order "Lines"'}, 'Source[#"Order ""Lines"""]'),
        ('Source[#"{{Id}}"]', {"Id": 12}, 'Source[#"12"]'),
        ('// {{Name}}\n/* {{Name}} */ Source{[Name = "{{Name}}"]}', {"Name": "T"}, '// T\n/* T */ Source{[Name = "T"]}'),
    ],
)
def test_placeholders_are_filled_for_their_position(project_dir, table_m, values, filled):
    project = Project(project_dir, "P", "W", {"source_m": "S", "list_m": "L", "table_m": table_m, "freshness_m": table_m})
    source = resolve_source(project, library.sources())
    assert fill(source["table_m"], values) == filled
    assert fill(source["freshness_m"], values) == filled


def test_placeholder_value_that_is_no_m_value_is_refused():
    with pytest.raises(ProjectError, match=r"placeholder Rows: 'nan' cannot be written as an M Number"):
        fill("Table.FirstN(Source, {{Rows}})", {"Rows": float("nan")})


@pytest.mark.parametrize(
    ("params", "parameters", "message"),
    [
        ({"Url": ""}, {"Url": {}}, r"params are empty; give each a value:\nUrl"),
        ({"Source": "x"}, {"Source": {}}, r"reserved"),
        ({"N": "12:30"}, {"N": {"type": "Number"}}, r"source param N: '12:30' is not a valid Number"),
        ({"Source": "x"}, {"source": {}}, r"reserved"),
    ],
)
def test_source_param_rules(project_dir, params, parameters, message):
    project = Project(
        project_dir, "P", "W", {"source_m": "S", "list_m": "L", "table_m": 'Source{[Name = "{{Name}}"]}', "params": params, "parameters": parameters}
    )
    with pytest.raises(ProjectError, match=message):
        resolve_source(project, library.sources())


def test_number_params_accept_decimal_and_hex(project_dir):
    for value in ("1433", "-1.5", "1e3", "0x1F"):
        project = Project(
            project_dir, "P", "W", {"source_m": "S", "list_m": "L", "table_m": "T", "params": {"N": value}, "parameters": {"N": {"type": "Number"}}}
        )
        assert resolve_source(project, library.sources())["expressions"]["N"].startswith(value + " meta")


def test_params_are_read_as_raw_text(project_dir):
    from spotultra.core.project import load

    (project_dir / "spotultra.yaml").write_text("name: P\nworkspace: W\nsource:\n  template: sql\n  params: {Server: 0123, Database: no}\n  sample_rows: 10\n")
    loaded = load(project_dir)
    assert loaded.source["params"] == {"Server": "0123", "Database": "no"} and loaded.source["sample_rows"] == 10
    assert '"0123" meta' in resolve_source(loaded, library.sources())["expressions"]["Server"]


def test_table_file_names_are_stable_and_unique():
    names = ["Order Lines", "Sales", "sales", "Umsätze", " lead", "a/b", "a?b", "x" * 300]
    files = tmdl.file_names(names)
    assert files[0] == "Order Lines" and len({f.casefold() for f in files}) == len(files)
    assert files[-1] == names[-1]
    assert files == tmdl.file_names(names)
    assert tmdl.file_names(["Sales"]) == ["Sales"]


def test_older_profile_rows_without_item_fall_back_to_name(project_dir):
    import json

    project = _project(project_dir, "excel-online")
    discovery = project_dir / ".spotultra" / "discovery"
    discovery.mkdir(parents=True)
    discovery.joinpath("profile.json").write_text(json.dumps({"tables": [{"name": "Sales", "source": {"Name": "Sales", "Kind": "Sheet"}}]}))
    (project_dir / "model.yaml").write_text("name: M\ntables:\n  T: {source: Sales, columns: {C: {}}}\n")
    m = loading.load_model(project)[0].table("T").m
    assert 'Source{[Name = "Sales", Kind = "Sheet"]}[Data]' in m
