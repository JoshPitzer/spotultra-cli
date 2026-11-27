import json
from pathlib import Path

import pytest

from spotultra.cli import parser as cli_parser
from spotultra.commands.sources import profile_source
from spotultra.core import settings as catalog_settings
from spotultra.core.catalog import install as catalog_install
from spotultra.core.catalog import layout as catalog_layout
from spotultra.core.catalog import packaged as catalog_packaged
from spotultra.core.kit import request as kit_request
from spotultra.core.profiling import entries, files, names, resolve, validate
from spotultra.errors import ProjectError, SpecError


def _run_settings() -> dict:
    return kit_request.flat_settings(catalog_settings.discovery())


def _home(root: Path) -> Path:
    return root / catalog_layout.PROFILING_DIR


def _shipped(root: Path) -> Path:
    return _home(root) / catalog_layout.PROFILING_SHIPPED_DIR


def _user(root: Path) -> Path:
    return _home(root) / catalog_layout.PROFILING_USER_DIR


def _write(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data))


def _add_user(root: Path, name: str, source: dict, kind: str | None = None, entry: dict | None = None) -> None:
    _write(_user(root) / f"{name}.json", source)
    if kind:
        manifest = json.loads((_user(root) / "manifest.json").read_text())
        manifest["connectors"][kind] = entry or {"source": name, "slot": {"type": "MySqlSource"}, "structure": "tabular", "proven": False}
        _write(_user(root) / "manifest.json", manifest)


def test_init_writes_profiling_from_the_package_and_force_leaves_user_alone(catalog_root):
    package = catalog_packaged.profiling_source()
    assert (_home(catalog_root) / "README.md").read_text() == (package / "README.md").read_text()
    shipped = sorted(p.name for p in (package / "shipped").iterdir())
    assert sorted(p.name for p in _shipped(catalog_root).iterdir()) == shipped and "manifest.json" in shipped
    assert json.loads((_user(catalog_root) / "manifest.json").read_text()) == {"connectors": {}}
    (_home(catalog_root) / "README.md").write_text("changed")
    (_shipped(catalog_root) / "tsql.json").write_text("{}")
    (_shipped(catalog_root) / "stray.json").write_text("{}")
    _add_user(catalog_root, "mine", {"extends": "ansi", "name": "mine"}, "Mine")
    user_before = {p.name: p.read_text() for p in _user(catalog_root).iterdir()}
    catalog_install.create(force=True)
    assert (_home(catalog_root) / "README.md").read_text() == (package / "README.md").read_text()
    assert sorted(p.name for p in _shipped(catalog_root).iterdir()) == shipped
    assert (_shipped(catalog_root) / "tsql.json").read_text() == (package / "shipped" / "tsql.json").read_text()
    assert {p.name: p.read_text() for p in _user(catalog_root).iterdir()} == user_before


def test_shipped_files_hold_no_proven_and_every_entry_names_a_file_and_a_slot(catalog_root):
    folder = _shipped(catalog_root)
    for name in files.sources(folder):
        assert "proven" not in json.loads(files.source_path(folder, name).read_text()), name
        result, problems = validate.source(catalog_root, name, _run_settings())
        assert problems == [] and result["questions"], name
    connectors = files.connectors(folder)
    assert connectors and validate.entries(catalog_root, folder) == []
    assert all(e["proven"] is False and (isinstance(e.get("slot"), dict) or isinstance(e.get("files"), list)) for e in connectors.values())


def _bound_paths(binding, keys):
    if isinstance(binding, dict):
        if keys["path"] in binding:
            yield binding[keys["path"]]
        for inner in (binding.get(keys["with"]) or {}).values():
            yield from _bound_paths(inner, keys)


def test_render_rules_name_only_keys_of_the_structure():
    keys = names.keys()
    for style in names.rules()["styles"].values():
        named = set(style["questions"]) | ({style["suffix"]} if "suffix" in style else set())
        for binding in [*style["placeholders"].values(), *(b for own in style["questions"].values() for b in own.values())]:
            named |= set(_bound_paths(binding, keys))
        assert named <= set(style["required"]) | set(style["optional"]), named - set(style["required"]) - set(style["optional"])


def test_shipped_entries_hold_only_the_required_and_optional_keys(catalog_root):
    required, optional = set(names.rules()["entry"]["required"]), set(names.rules()["entry"]["optional"])
    routes = [set(keys) for keys in names.rules()["entry"]["routes"].values()]
    assert all(set(entry) - required - optional in routes and required <= set(entry) for entry in files.connectors(_shipped(catalog_root)).values())
    assert validate.entries(catalog_root, _shipped(catalog_root)) == []


def test_force_rewrites_shipped_in_place_without_removing_the_folder(catalog_root, monkeypatch):
    shipped = _shipped(catalog_root)
    marker = shipped.stat().st_ino
    removed = []
    monkeypatch.setattr("shutil.rmtree", lambda path, *a, **k: removed.append(path))
    catalog_install.create(force=True)
    assert shipped.stat().st_ino == marker and removed == []


def test_listing_shows_both_manifests_and_a_user_entry_wins(catalog_root):
    _add_user(catalog_root, "mine", {"extends": "tsql", "name": "mine"}, "SQL")
    rows = [r for r in entries.listing(catalog_root) if r["connection_type"] == "SQL"]
    assert [(r["origin"], r["file"], r["in_use"]) for r in rows] == [("user", "mine", True), ("shipped", "tsql", False)]
    assert entries.entry(catalog_root, "SQL")[0] == "user" and entries.entry(catalog_root, "MySql")[0] == "shipped"
    assert entries.entry(catalog_root, "Nothing") is None
    assert profile_source.run(None, None) == entries.listing(catalog_root)


def test_extends_reaches_shipped_through_user_and_a_file_may_extend_its_own_shipped_name(catalog_root):
    _add_user(catalog_root, "base", {"extends": "mysql", "name": "base", "query_suffix": " -- base"})
    _add_user(catalog_root, "child", {"extends": "base", "name": "child"})
    _add_user(catalog_root, "tsql", {"extends": "tsql", "sampling_clause": ""})
    merged, owns = resolve.chain(catalog_root, "child")
    assert [p.stem for p, _ in owns] == ["child", "base", "mysql", "ansi"] and owns[0][0].parent == _user(catalog_root)
    assert merged["query_suffix"] == " -- base" and merged["identifier"]["template"] == "`{text}`" and "extends" not in merged
    merged, owns = resolve.chain(catalog_root, "tsql")
    assert [p.parent.name for p, _ in owns[:2]] == ["user", "shipped"] and merged["sampling_clause"] == ""


def test_extends_problems_name_the_file(catalog_root):
    _add_user(catalog_root, "a", {"extends": "b"})
    _add_user(catalog_root, "b", {"extends": "a"})
    _add_user(catalog_root, "lost", {"extends": "nowhere"})
    with pytest.raises(ProjectError, match=r"b\.json: extends: extends 'a', which extends it back"):
        resolve.chain(catalog_root, "a")
    with pytest.raises(ProjectError, match=r"lost\.json: extends: no source file 'nowhere'"):
        resolve.chain(catalog_root, "lost")


def test_check_renders_questions_for_a_made_up_table_with_the_files_quoting(catalog_root):
    _add_user(catalog_root, "mine", {"extends": "tsql", "name": "mine"}, "SQL")
    [result] = profile_source.run("check", "mine")
    assert result["ok"] and result["chain"] == ["mine", "tsql", "ansi"]
    questions = result["questions"]
    assert questions["row_count_query"] == "SELECT COUNT_BIG(*) AS row_count FROM [sales].[orders] OPTION (MAXDOP 1, MAX_GRANT_PERCENT = 5)"
    assert "COUNT_BIG(*) AS m0" in questions["measure_query"] and "N'rows'" in questions["measure_query"]
    assert "[amount] AS m0" in questions["top_values_table_query"] and "r.rn <= 5" in questions["top_values_table_query"]
    assert "p.[customer_id] = c.[customer_id]" in questions["orphan_query"]
    assert all("{" not in text for text in questions.values())


def test_a_placeholder_naming_a_run_setting_is_bound_and_any_other_fails(catalog_root):
    settings = {**names.rules()["settings"], **_run_settings()}
    assert not set(names.rules()["settings"]) & set(_run_settings())
    query = " ".join(f"{{{name}}}" for name in settings)
    _add_user(catalog_root, "tuned", {"extends": "ansi", "name": "tuned", "metadata": {"facts": {"query": query}}, "query_suffix": " -- {sample_rows}"})
    [result] = validate.check(catalog_root, _run_settings(), "tuned")
    assert result["questions"]["metadata.facts.query"] == " ".join(str(value) for value in settings.values()) + f" -- {settings['sample_rows']}"
    _add_user(catalog_root, "untuned", {"extends": "ansi", "name": "untuned", "query_suffix": " -- {not_a_setting}"})
    with pytest.raises(SpecError, match=r"untuned\.json: row_count_query: \{not_a_setting\} has nothing to fill it"):
        validate.check(catalog_root, _run_settings(), "untuned")


def test_check_renders_a_source_that_is_not_sql(catalog_root):
    _add_user(catalog_root, "service", {"extends": "odata", "name": "service"})
    [result] = validate.check(catalog_root, _run_settings())
    assert result["questions"]["row_count.path"] == "Orders/$count"
    assert result["questions"]["aggregate.query"] == "$apply=aggregate($count as m0)"


def test_check_reports_each_problem_by_file_and_path(catalog_root):
    _add_user(
        catalog_root,
        "bare",
        {"name": "bare", "description": "d", "style": "sql", "metadata": {"tables": {}}, "proven": True, "orphan_query": "SELECT {child_not_null}"},
    )
    _add_user(catalog_root, "odd", {"extends": "ansi", "style": "csv"})
    _add_user(catalog_root, "loose", {"extends": "ansi", "row_count_query": "SELECT {foo} FROM {table} WHERE {bar}"})
    _add_user(catalog_root, "broken", {"extends": "ansi", "row_count_query": "SELECT { FROM {table}"})
    _add_user(catalog_root, "fine", {"extends": "mysql"}, "Bad", {"source": "missing", "slot": [], "proven": "no"})
    with pytest.raises(SpecError) as error:
        validate.check(catalog_root, _run_settings())
    text = str(error.value)
    for expected in (
        "bare.json: proven: belongs in manifest.json",
        "bare.json: identifier.template: required, a string",
        "bare.json: orphan_query: {child_not_null} is filled from not_null, which the file lacks",
        "bare.json: metadata.tables.query: required, a string",
        "odd.json: style: style 'csv' is not one SpotUltra knows",
        "loose.json: row_count_query: {foo} has nothing to fill it",
        "loose.json: row_count_query: {bar} has nothing to fill it",
        "broken.json: row_count_query: cannot be rendered",
        "manifest.json: connectors.Bad.slot: should be a mapping",
        "manifest.json: connectors.Bad.proven: should be a boolean",
        "manifest.json: connectors.Bad.source: no source file 'missing'",
    ):
        assert expected in text, expected
    with pytest.raises(ProjectError, match="holds no source file 'nope'"):
        validate.check(catalog_root, _run_settings(), "nope")


def test_check_refuses_a_structure_no_manifest_defines_and_a_kind_the_kit_does_not_keep(catalog_root):
    manifest = {"structures": {"lean": {"tables": {"holds": "rows"}, "documents": {"holds": "pages"}, "columns": {"holds": 3}}}, "connectors": {}}
    _write(_user(catalog_root) / "manifest.json", manifest)
    _add_user(catalog_root, "mine", {"extends": "mysql", "name": "mine"}, "Mine", {"source": "mine", "slot": {}, "structure": "flat", "proven": False})
    _add_user(catalog_root, "lean", {"extends": "mysql", "name": "lean"}, "Lean", {"source": "lean", "slot": {}, "structure": "lean", "proven": False})
    with pytest.raises(SpecError) as error:
        validate.check(catalog_root, _run_settings())
    text, user = str(error.value), _user(catalog_root) / "manifest.json"
    assert f"{user}: connectors.Mine.structure: names the structure 'flat', which no manifest defines under structures:" in text
    assert f"{user}: structures.lean.documents: the profiling kit keeps no kind of fact 'documents'" in text
    assert f"{user}: structures.lean.columns.holds: should be a string" in text
    assert "structures.lean.tables" not in text


def test_a_users_own_structure_survives_init_force_and_serves_the_user_entries_that_name_it(catalog_root):
    manifest = {"structures": {"lean": {"tables": {"holds": "rows"}, "columns": {"holds": "types"}}}, "connectors": {}}
    _write(_user(catalog_root) / "manifest.json", manifest)
    _add_user(catalog_root, "mine", {"extends": "mysql", "name": "mine"}, "Mine", {"source": "mine", "slot": {}, "structure": "lean", "proven": False})
    before = (_user(catalog_root) / "manifest.json").read_text()
    catalog_install.create(force=True)
    assert (_user(catalog_root) / "manifest.json").read_text() == before
    assert entries.contents(catalog_root, entries.entry(catalog_root, "Mine")[1]) == ["tables", "columns"]
    assert entries.contents(catalog_root, entries.entry(catalog_root, "SQL")[1]) == ["tables", "columns", "keys", "relationships", "values"]
    validate.check(catalog_root, _run_settings())


def test_check_refuses_an_empty_structure_and_one_that_shadows_a_shipped_one(catalog_root):
    manifest = {"structures": {"tabular": {"tables": {"holds": "rows"}}, "bare": {}}, "connectors": {}}
    _write(_user(catalog_root) / "manifest.json", manifest)
    _add_user(catalog_root, "mine", {"extends": "mysql", "name": "mine"}, "Mine", {"source": "mine", "slot": {}, "structure": "tabular", "proven": False})
    with pytest.raises(SpecError) as error:
        validate.check(catalog_root, _run_settings())
    text, user = str(error.value), _user(catalog_root) / "manifest.json"
    shadow = f"{user}: structures.tabular: is also the name of a structure in {_shipped(catalog_root) / 'manifest.json'}"
    assert text.count(shadow) == 1 and f"{user}: structures.bare: names no content folder" in text


def test_proven_needs_the_users_approval_and_records_the_user_entry(catalog_root):
    _add_user(catalog_root, "mine", {"extends": "mysql", "name": "mine"}, "MariaDb")
    with pytest.raises(ProjectError, match="only the user's acceptance makes it proven"):
        profile_source.run("proven", "MariaDb")
    with pytest.raises(ProjectError, match="no entry for connection type 'SQL'"):
        profile_source.run("proven", "SQL", approved=True)
    with pytest.raises(ProjectError, match="connection type"):
        profile_source.run("proven", None, approved=True)
    result = profile_source.run("proven", "MariaDb", approved=True)
    entry = json.loads((_user(catalog_root) / "manifest.json").read_text())["connectors"]["MariaDb"]
    assert entry["proven"] is True and entry["proven_utc"] == result["proven_utc"] and result["file"] == "mine"
    assert "proven" not in json.loads((_user(catalog_root) / "mine.json").read_text())


def test_proven_refuses_an_entry_whose_file_has_problems(catalog_root):
    _add_user(catalog_root, "mine", {"extends": "ansi", "style": "csv"}, "Odd")
    with pytest.raises(SpecError, match="style 'csv'"):
        profile_source.run("proven", "Odd", approved=True)
    assert json.loads((_user(catalog_root) / "manifest.json").read_text())["connectors"]["Odd"]["proven"] is False


def test_cli_parses_profile_source():
    parser = cli_parser.build()
    args = parser.parse_args(["profile-source", "proven", "MariaDb", "--approved-by-user"])
    assert (args.action, args.name, args.approved_by_user) == ("proven", "MariaDb", True)
    assert parser.parse_args(["profile-source"]).action is None
    with pytest.raises(SystemExit):
        parser.parse_args(["profile-source", "remove"])


@pytest.mark.parametrize(("group", "member"), [("elements", "entity_set"), ("attributes", "referenced_property"), ("namespaces", "edm")])
def test_odata_check_reports_a_missing_parser_mapping(catalog_root, group, member):
    source = json.loads((_shipped(catalog_root) / "odata.json").read_text())
    del source[group][member]
    _add_user(catalog_root, "custom-odata", dict(source, name="custom-odata"))
    with pytest.raises(SpecError, match=rf"{group}\.{member}: required"):
        validate.check(catalog_root, _run_settings(), "custom-odata")


@pytest.mark.parametrize("fault", ["object_type", "misspelled_catalog", "wrong_answer", "blank_path"])
def test_odata_requires_a_usable_catalog_question_and_parser_configuration(catalog_root, fault):
    source = json.loads((_shipped(catalog_root) / "odata.json").read_text())
    if fault == "object_type":
        del source["object_type"]
    elif fault == "misspelled_catalog":
        source["metadata"]["unrecognized"] = source["metadata"].pop("odata_metadata")
    elif fault == "wrong_answer":
        source["metadata"]["odata_metadata"]["answer"] = "parquet"
    else:
        source["metadata"]["odata_metadata"]["path"] = " "
    _add_user(catalog_root, "custom-odata", dict(source, name="custom-odata"))
    with pytest.raises(SpecError, match=r"object_type|metadata\.odata_metadata"):
        validate.check(catalog_root, _run_settings(), "custom-odata")


@pytest.mark.parametrize("question", ["tables", "columns"])
def test_sql_requires_a_nonempty_query_for_each_core_catalog_answer(catalog_root, question):
    resolved, _ = resolve.chain(catalog_root, "tsql")
    resolved["metadata"]["misspelled"] = resolved["metadata"].pop(question)
    _add_user(catalog_root, "custom-sql", dict(resolved, name="custom-sql"))
    with pytest.raises(SpecError, match=rf"metadata\.{question}\.query"):
        validate.check(catalog_root, _run_settings(), "custom-sql")
    resolved["metadata"][question] = {"query": " "}
    _add_user(catalog_root, "custom-sql", dict(resolved, name="custom-sql"))
    with pytest.raises(SpecError, match=rf"metadata\.{question}\.query"):
        validate.check(catalog_root, _run_settings(), "custom-sql")


@pytest.mark.parametrize(("base", "definitions"), [("odata", "aggregate_methods"), ("tsql", "measures")])
def test_measures_by_class_resolve_against_the_selected_style(catalog_root, base, definitions):
    _add_user(catalog_root, "ours", {"name": "ours", "extends": base, "measures_by_class": {"numeric": ["typo"]}})
    with pytest.raises(SpecError, match=rf"measures_by_class\.numeric.*typo.*{definitions}"):
        validate.check(catalog_root, _run_settings(), "ours")
    _add_user(catalog_root, "ours", {"name": "ours", "extends": base, "measures_by_class": {"numeric": ["distinct"]}})
    assert validate.check(catalog_root, _run_settings(), "ours")[0]["ok"]


def test_sampling_requires_a_read_template_only_when_enabled(catalog_root):
    resolved, _ = resolve.chain(catalog_root, "tsql")
    sample = resolved["reads"].pop("sample")

    def check():
        _add_user(catalog_root, "sample-test", dict(resolved, name="sample-test"))
        return validate.check(catalog_root, _run_settings(), "sample-test")[0]["ok"]

    with pytest.raises(SpecError, match=r"reads\.sample.*sampling_clause"):
        check()
    clause = resolved["sampling_clause"]
    resolved["sampling_clause"] = ""
    assert check()
    resolved["sampling_clause"] = clause
    resolved["reads"]["sample"] = sample
    assert check()


@pytest.mark.parametrize(("path", "template"), [("sampling_clause", "SAMPLE {typo}"), ("sample", "{table} {sample_clause}"), ("capped", "{table} {limit}")])
def test_sql_read_templates_can_only_use_inputs_supplied_by_the_planner(catalog_root, path, template):
    overrides = {path: template} if path == "sampling_clause" else {"reads": {path: template}}
    _add_user(catalog_root, "custom-read", {"name": "custom-read", "extends": "tsql", **overrides})
    with pytest.raises(SpecError, match=path):
        validate.check(catalog_root, _run_settings(), "custom-read")


@pytest.mark.parametrize(
    ("path", "fragment"),
    [
        ("reads.sample", "{table}"),
        ("reads.sample", "{table} /* {rows} */"),
        ("reads.capped", "{table}"),
        ("measure_query", "SELECT 1"),
        ("top_values_table_query", "SELECT 1"),
    ],
)
def test_configured_bounded_queries_must_use_the_selected_read(catalog_root, path, fragment):
    name = path.split(".")[-1]
    override = {"reads": {name: fragment}} if path.startswith("reads.") else {name: fragment}
    _add_user(catalog_root, "invalid", dict(override, extends="tsql", name="invalid"))
    with pytest.raises(SpecError, match=path):
        validate.check(catalog_root, _run_settings(), "invalid")
