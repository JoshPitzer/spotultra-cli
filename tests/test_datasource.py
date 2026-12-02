import json
from pathlib import Path

import pytest
from catalog_test_support import install_data_folder

from spotultra.cli import app as cli_app
from spotultra.cli import parser as cli_parser
from spotultra.cli import reference as cli_reference
from spotultra.commands.requirements import datasource as datasource_cmd
from spotultra.commands.setup.catalog import command as catalog_cmd
from spotultra.core import datasource, raw
from spotultra.core.catalog import layout as catalog_layout
from spotultra.core.catalog import mapping as catalog_mapping
from spotultra.errors import ProjectError


@pytest.fixture
def root(tmp_path, monkeypatch):
    install_data_folder(tmp_path, monkeypatch)
    created = Path(catalog_cmd.init()["catalog"])
    monkeypatch.chdir(created)
    return created


def test_new_registers_a_data_source_once(root):
    assert datasource_cmd.run(None, None, None, None, None, None, None, None) == []
    result = datasource_cmd.run("new", None, "Halverson CRM", "relational", ["CRM", " Dynamics "], "Customer relationships, leads, opportunities", None, None)
    home = Path(result["path"])
    assert home.parent == root / catalog_layout.DATA_SOURCES_DIR and len(result["data_source"]) == 36
    assert sorted(p.name for p in home.iterdir()) == sorted([datasource.RECORD_FILE, raw.RAW_DIR])
    record = json.loads((home / datasource.RECORD_FILE).read_text())
    assert record == {
        "data_source": result["data_source"],
        "name": "Halverson CRM",
        "aliases": ["CRM", "Dynamics"],
        "kind": "relational",
        "about": "Customer relationships, leads, opportunities",
        "created_utc": record["created_utc"],
    }
    assert json.loads((home / raw.RAW_DIR / raw.MANIFEST_FILE).read_text()) == {"documents": []}
    assert catalog_mapping.mapping(root) == {result["data_source"]: {"name": "Halverson CRM", "connections": {}}}
    assert "data-source add" in result["next"]
    assert datasource_cmd.run(None, None, None, None, None, None, None, None) == [
        {
            "data_source": result["data_source"],
            "name": "Halverson CRM",
            "kind": "relational",
            "aliases": "CRM, Dynamics",
            "documents": 0,
            "connections": 0,
        }
    ]
    for clash in ("Halverson CRM", "crm", "DYNAMICS"):
        with pytest.raises(ProjectError, match="already names data source"):
            datasource_cmd.run("new", None, clash, "files", None, None, None, None)
    with pytest.raises(ProjectError, match=r"needs --name and --kind. Take the data source.s name and kind .* from the requirement"):
        datasource_cmd.run("new", None, None, None, None, None, None, None)
    with pytest.raises(ProjectError, match=r"needs --name, what the data source is called.*Ask the user only when neither says"):
        datasource_cmd.run("new", None, "  ", "files", None, None, None, None)
    with pytest.raises(ProjectError, match=r"needs --kind, the kind it is.*\(for example relational, files, api, static, streaming\)"):
        datasource_cmd.run("new", None, "ERP", "  ", None, None, None, None)
    status = catalog_cmd.status()
    assert (
        status["counts"][catalog_layout.DATA_SOURCES_DIR] == 1 and status["counts"][f"{catalog_layout.DATA_SOURCES_DIR}/{catalog_layout.CONNECTIONS_DIR}"] == 0
    )


def test_kind_is_the_users_label_with_the_known_kinds_as_suggestions(root, capsys):
    entered = datasource_cmd.run("new", None, "Planning sheet", " entered in the model ", None, None, None, None)
    assert entered["kind"] == "entered in the model"
    assert json.loads((Path(entered["path"]) / datasource.RECORD_FILE).read_text())["kind"] == "entered in the model"
    assert datasource_cmd.run("new", None, "Halverson CRM", "relational", None, None, None, None)["kind"] == "relational"
    assert sorted(s["kind"] for s in datasource_cmd.run(None, None, None, None, None, None, None, None)) == ["entered in the model", "relational"]
    with pytest.raises(SystemExit) as exit_info:
        cli_parser.build().parse_args(["data-source", "-h"])
    assert exit_info.value.code == 0
    shown = capsys.readouterr().out
    suggestions = datasource_cmd.texts()["kinds"]
    assert len(suggestions) > 1
    for suggestion in suggestions:
        assert suggestion in datasource_cmd.ask() and suggestion in shown


def test_add_resolves_id_name_or_alias_and_refuses_unknown_names(root, tmp_path):
    created = datasource_cmd.run("new", None, "Halverson CRM", "relational", ["CRM"], None, None, None)
    home = Path(created["path"])
    doc = tmp_path / "CRM Data Dictionary.md"
    doc.write_text("Account: one row per account.\n")
    entry = datasource_cmd.run("add", "crm", None, None, None, None, str(doc), None)
    assert entry["kind"] == "document" and entry["name"] == doc.name and (home / entry["file"]).read_bytes() == doc.read_bytes()
    spoken = datasource_cmd.run("add", created["data_source"], None, None, None, None, None, "Account status DOR means dormant, per the CRM admin.")
    assert spoken["kind"] == "transcript" and spoken["from"] == "conversation"
    second = tmp_path / "codes.md"
    second.write_text("ACT Active\n")
    assert datasource_cmd.run("add", "Halverson CRM", None, None, None, None, str(second), None)["name"] == "codes.md"
    assert len(json.loads((home / raw.RAW_DIR / raw.MANIFEST_FILE).read_text())["documents"]) == 3
    assert datasource_cmd.run(None, None, None, None, None, None, None, None)[0]["documents"] == 3
    with pytest.raises(ProjectError, match="identical content"):
        datasource_cmd.run("add", "CRM", None, None, None, None, str(doc), None)
    with pytest.raises(ProjectError, match=r"no data source is called 'ERP'; a new one is a deliberate step: .*; known:\nHalverson CRM "):
        datasource_cmd.run("add", "ERP", None, None, None, None, str(doc), None)
    with pytest.raises(ProjectError, match="name the data source"):
        datasource_cmd.run("add", None, None, None, None, None, str(doc), None)
    with pytest.raises(ProjectError, match="at least one --file"):
        datasource_cmd.run("add", "CRM", None, None, None, None, None, None)
    mixed = datasource_cmd.run("add", "CRM", None, None, None, None, str(doc), "words")
    assert [item["input"] for item in mixed["already_held"]] == [1]
    assert [item["input"] for item in mixed["added"]] == [2]


def test_cli_parses_data_source_commands_and_keeps_them_out_of_the_guide():
    args = cli_parser.build().parse_args(
        ["data-source", "new", "--name", "Halverson CRM", "--kind", "relational", "--alias", "CRM", "--alias", "Dynamics", "--about", "x"]
    )
    assert (args.action, args.name, args.kind, args.alias, args.about) == ("new", "Halverson CRM", "relational", ["CRM", "Dynamics"], "x")
    args = cli_parser.build().parse_args(["data-source", "add", "CRM", "--file", "/tmp/x.md", "--file", "/tmp/docs"])
    assert (args.action, args.data_source, args.inputs) == ("add", "CRM", [("file", "/tmp/x.md"), ("file", "/tmp/docs")])
    assert cli_parser.build().parse_args(["data-source"]).action is None
    assert cli_parser.build().parse_args(["data-source", "new", "--name", "x", "--kind", "spreadsheet on a share"]).kind == "spreadsheet on a share"
    assert cli_parser.build().parse_args(["data-source", "new", "--name", "x", "--kind", "static", "--no-connection"]).no_connection is True
    assert cli_parser.build().parse_args(["data-source", "new", "--name", "x", "--kind", "static"]).no_connection is False
    assert "spotultra data-source" not in cli_reference.text()


def test_cli_mixed_intake_keeps_folder_members_and_notes_in_order(root, tmp_path, capsys):
    created = datasource_cmd.run("new", None, "CRM", "relational", None, None, None, None)
    folder = tmp_path / "docs"
    folder.mkdir()
    (folder / "a.md").write_text("First note")
    (folder / "b.md").write_text("Dictionary")
    (folder / "c.md").write_text("Schema")
    (folder / ".hidden").write_text("Hidden")
    missing = tmp_path / "glossary.md"
    args = ["data-source", "add", "CRM", "--json", "--text", "First note", "--file", str(folder), "--file", str(missing), "--text", "Last note"]
    with pytest.raises(SystemExit) as stopped:
        cli_app.main(args)
    assert stopped.value.code == 1
    result = json.loads(capsys.readouterr().out)
    assert [item["input"] for item in result["added"]] == [1, 2, 2, 4]
    assert [item["path"] for item in result["added"] if item["option"] == "file"] == [str(folder / "b.md"), str(folder / "c.md")]
    assert [(item["input"], item["path"]) for item in result["already_held"]] == [(2, str(folder / "a.md"))]
    assert [(item["input"], item["path"]) for item in result["failed"]] == [(3, str(missing))]
    home = Path(created["path"])
    assert [(home / entry["file"]).read_text() for entry in raw.manifest(home)["documents"]] == ["First note", "Dictionary", "Schema", "Last note"]

    missing.write_text("Glossary")
    cli_app.main(args)
    retry = json.loads(capsys.readouterr().out)
    assert [item["input"] for item in retry["added"]] == [3]
    assert [item["input"] for item in retry["already_held"]] == [1, 2, 2, 2, 4]
    assert retry["failed"] == [] and len(raw.manifest(home)["documents"]) == 5


def test_add_stores_a_folder_and_several_files_in_one_call(root, tmp_path):
    from spotultra.commands.requirements import requirement as requirement_cmd

    created = datasource_cmd.run("new", None, "Halverson CRM", "relational", ["CRM"], None, None, None)
    home = Path(created["path"])
    docs = tmp_path / "crm"
    (docs / "entities").mkdir(parents=True)
    (docs / "entities" / "account.md").write_text("Account: one row per account.\n")
    (docs / "entities" / "opportunity.md").write_text("Opportunity: one row per deal.\n")
    (docs / "codes.md").write_text("Stage codes: QUAL, DEV, PROP, NEG, CW, CL.\n")
    (docs / "copy-of-codes.md").write_text("Stage codes: QUAL, DEV, PROP, NEG, CW, CL.\n")
    (docs / ".hidden").write_text("not documentation\n")
    loose = tmp_path / "glossary.md"
    loose.write_text("Open pipeline: stages QUAL to NEG.\n")
    rid = requirement_cmd.run("new", None, None, None, "Sales Analytics")["requirement"]
    requirement_cmd.run("add", rid, str(docs / "entities" / "opportunity.md"), None)
    result = datasource_cmd.run("add", "CRM", None, None, None, None, [str(docs), str(loose)], None)
    assert result["added"] == 3 and result["manifest"] == str(home / raw.RAW_DIR / raw.MANIFEST_FILE)
    assert [line.partition(": ")[0] for line in result["already_held"]] == [str(docs / "copy-of-codes.md"), str(docs / "entities" / "opportunity.md")]
    assert "this raw/" in result["already_held"][0] and f"requirement {rid}" in result["already_held"][1]
    names = [d["name"] for d in json.loads((home / raw.RAW_DIR / raw.MANIFEST_FILE).read_text())["documents"]]
    assert names == ["codes.md", "account.md", "glossary.md"]
    again = datasource_cmd.run("add", "CRM", None, None, None, None, [str(docs)], None)
    assert again["added"] == 0 and len(again["already_held"]) == 4
    (tmp_path / "empty").mkdir()
    with pytest.raises(ProjectError, match="holds no files"):
        datasource_cmd.run("add", "CRM", None, None, None, None, [str(tmp_path / "empty")], None)
    with pytest.raises(ProjectError, match="is not a file"):
        datasource_cmd.run("add", "CRM", None, None, None, None, [str(tmp_path / "missing")], None)
