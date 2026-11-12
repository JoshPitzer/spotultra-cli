import re

import pytest
import yaml

from spotultra.commands.shared import publish
from spotultra.core import library, mcode
from spotultra.core.discovery import models
from spotultra.core.model import tmdl
from spotultra.core.project import Project, resolve_source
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
def test_every_template_round_trips_any_source_name(project_dir, template):
    project = _project(project_dir, template)
    source = resolve_source(project)
    keys = {"Name", *(source.get("list_columns") or [])}
    function = models.table_function(source["table_m"])
    assert all(f"Record.Field(row, {mcode.text(k)})" in function for k in mcode.PLACEHOLDER.findall(source["table_m"]))
    literals(function)
    for name in NAMES:
        mapping = {k: ("Sheet" if k == "Kind" else name) for k in keys}
        model = {"name": "M", "tables": {"T": {"source": mapping, "columns": {"C": {"from": name}}}}}
        (project_dir / "model.yaml").write_text(yaml.safe_dump(model, allow_unicode=True))
        built, _ = publish.load_model(project)
        m = built.table("T").m
        found = literals(m)
        assert name in found, (template, name)
        folder = tmdl.write(built, project_dir / "build")
        written = next((folder / "definition" / "tables").glob("*.tmdl")).read_text()
        for line in written.splitlines():
            assert not re.search(r'"[^"]*$', line) or line.count('"') % 2 == 0 or "///" in line, (template, name, line)


def test_placeholder_outside_a_literal_is_a_located_error(project_dir):
    project = Project(project_dir, "P", "W", {"source_m": "S", "list_m": "L", "table_m": "Source[{{Name}}]"})
    with pytest.raises(ProjectError, match=r"table_m line 1:8: placeholder \{\{Name\}\} is outside a text literal"):
        resolve_source(project)
    project.source["table_m"] = 'Source{[Name = #"{{Name}}"]}'
    with pytest.raises(ProjectError, match=r'inside #"\.\.\."'):
        resolve_source(project)
    project.source["table_m"] = '// {{Name}} in a comment\n/* {{Name}} */ Source{[Name = "{{Name}}"]}'
    assert resolve_source(project)


@pytest.mark.parametrize(
    ("params", "parameters", "message"),
    [
        ({"Url": ""}, {"Url": {}}, r"params \['Url'\] are empty"),
        ({"Source": "x"}, {"Source": {}}, r"reserved"),
        ({"N": "12:30"}, {"N": {"type": "Number"}}, "not an M number"),
    ],
)
def test_source_param_rules(project_dir, params, parameters, message):
    project = Project(
        project_dir, "P", "W", {"source_m": "S", "list_m": "L", "table_m": 'Source{[Name = "{{Name}}"]}', "params": params, "parameters": parameters}
    )
    with pytest.raises(ProjectError, match=message):
        resolve_source(project)


def test_number_params_accept_decimal_and_hex(project_dir):
    for value in ("1433", "-1.5", "1e3", "0x1F"):
        project = Project(
            project_dir, "P", "W", {"source_m": "S", "list_m": "L", "table_m": "T", "params": {"N": value}, "parameters": {"N": {"type": "Number"}}}
        )
        assert resolve_source(project)["expressions"]["N"].startswith(value + " meta")


def test_params_are_read_as_raw_text(project_dir):
    from spotultra.core.project import load

    (project_dir / "spotultra.yaml").write_text("name: P\nworkspace: W\nsource:\n  template: sql\n  params: {Server: 0123, Database: no}\n  sample_rows: 10\n")
    loaded = load(project_dir)
    assert loaded.source["params"] == {"Server": "0123", "Database": "no"} and loaded.source["sample_rows"] == 10
    assert '"0123" meta' in resolve_source(loaded)["expressions"]["Server"]


def test_table_file_names_are_stable_and_unique():
    names = ["Order Lines", "Sales", "sales", "Umsätze", " lead", "a/b", "a?b", "x" * 300]
    files = tmdl.file_names(names)
    assert files[0] == "Order Lines" and len({f.casefold() for f in files}) == len(files)
    assert all(len(f.encode()) < 120 for f in files) and files == tmdl.file_names(names)
    assert tmdl.file_names(["Sales"]) == ["Sales"]


def test_older_profile_rows_without_item_fall_back_to_name(project_dir):
    import json

    project = _project(project_dir, "excel-online")
    discovery = project_dir / ".spotultra" / "discovery"
    discovery.mkdir(parents=True)
    discovery.joinpath("profile.json").write_text(json.dumps({"tables": [{"name": "Sales", "source": {"Name": "Sales", "Kind": "Sheet"}}]}))
    (project_dir / "model.yaml").write_text("name: M\ntables:\n  T: {source: Sales, columns: {C: {}}}\n")
    m = publish.load_model(project)[0].table("T").m
    assert 'Source{[Name = "Sales", Kind = "Sheet"]}[Data]' in m
