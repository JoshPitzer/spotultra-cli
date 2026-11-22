import json
from pathlib import Path

import pytest
from conftest import install_data_folder

from spotultra.cli import parser as cli_parser
from spotultra.cli import reference as cli_reference
from spotultra.commands.requirements import datasource as datasource_cmd
from spotultra.commands.setup import catalog as catalog_cmd
from spotultra.core import datasource, extracted, raw
from spotultra.core.catalog import layout as catalog_layout
from spotultra.core.catalog import mapping as catalog_mapping
from spotultra.errors import ProjectError, SpecError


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
    assert sorted(p.name for p in home.iterdir()) == sorted([datasource.RECORD_FILE, raw.RAW_DIR, datasource.EXTRACTED_DIR])
    assert sorted(p.name for p in (home / datasource.EXTRACTED_DIR).iterdir()) == sorted(datasource.EXTRACTED_KINDS)
    for kind in datasource.EXTRACTED_KINDS:
        assert (home / datasource.EXTRACTED_DIR / kind / f"{kind}.yaml").read_text() == "[]\n"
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
            "items": 0,
            "connections": 0,
        }
    ]
    for clash in ("Halverson CRM", "crm", "DYNAMICS"):
        with pytest.raises(ProjectError, match="already names data source"):
            datasource_cmd.run("new", None, clash, "files", None, None, None, None)
    with pytest.raises(ProjectError, match=r"needs the user's answers. The user names the data source. Ask them what it is called and what kind it is"):
        datasource_cmd.run("new", None, None, None, None, None, None, None)
    with pytest.raises(
        ProjectError, match=r"needs --name, what the user calls this data source.*Never name a source from a requirement or a connection yourself"
    ):
        datasource_cmd.run("new", None, "  ", "files", None, None, None, None)
    with pytest.raises(ProjectError, match=r"needs --kind, the kind the user says it is.*\(for example relational, files, api, static, streaming\)"):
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
    with pytest.raises(ProjectError, match="exactly one of --file"):
        datasource_cmd.run("add", "CRM", None, None, None, None, None, None)
    with pytest.raises(ProjectError, match="exactly one of --file"):
        datasource_cmd.run("add", "CRM", None, None, None, None, str(doc), "words")


def test_cli_parses_data_source_commands_and_keeps_them_out_of_the_guide():
    args = cli_parser.build().parse_args(
        ["data-source", "new", "--name", "Halverson CRM", "--kind", "relational", "--alias", "CRM", "--alias", "Dynamics", "--about", "x"]
    )
    assert (args.action, args.name, args.kind, args.alias, args.about) == ("new", "Halverson CRM", "relational", ["CRM", "Dynamics"], "x")
    args = cli_parser.build().parse_args(["data-source", "add", "CRM", "--file", "/tmp/x.md"])
    assert (args.action, args.data_source, args.file) == ("add", "CRM", "/tmp/x.md")
    assert cli_parser.build().parse_args(["data-source"]).action is None
    assert cli_parser.build().parse_args(["data-source", "new", "--name", "x", "--kind", "spreadsheet on a share"]).kind == "spreadsheet on a share"
    assert cli_parser.build().parse_args(["data-source", "new", "--name", "x", "--kind", "static", "--no-connection"]).no_connection is True
    assert cli_parser.build().parse_args(["data-source", "new", "--name", "x", "--kind", "static"]).no_connection is False
    assert "spotultra data-source" not in cli_reference.text()


def test_check_validates_source_items_and_writes_json(root, tmp_path):
    created = datasource_cmd.run("new", None, "Halverson CRM", "relational", ["CRM"], None, None, None)
    home = Path(created["path"])
    doc = tmp_path / "dictionary.md"
    doc.write_text("Account: one row per account, key CRMCustomerID. AccountStatusCode: ACT Active, INA Inactive, DOR Dormant, HLD On Hold.\n")
    sha = datasource_cmd.run("add", "CRM", None, None, None, None, str(doc), None)["sha256"]
    empty = datasource_cmd.run("check", "CRM", None, None, None, None, None, None)
    assert empty["total"] == 0 and empty["data_source"] == created["data_source"] and empty["items"] == dict.fromkeys(datasource.EXTRACTED_KINDS, 0)
    (home / extracted.EXTRACTED_DIR / "entities" / "entities.yaml").write_text(f"""- id: E-ACCOUNT
  object: Account
  text: One row per CRM account, identified by CRMCustomerID.
  sources: [{{sha256: {sha}, where: "Account"}}]
""")
    (home / extracted.EXTRACTED_DIR / "codes" / "codes.yaml").write_text(f"""- id: CS-ACCOUNT-STATUS
  object: Account.AccountStatusCode
  text: "ACT Active, INA Inactive, DOR Dormant, HLD On Hold"
  labels: {{ACT: Active, INA: Inactive, DOR: Dormant, HLD: On Hold}}
  sources: [{{sha256: {sha[:12]}}}]
- id: CS-ACCOUNT-STATUS
  text: duplicate id
  sources: [{{sha256: nope}}]
""")
    with pytest.raises(SpecError) as failure:
        datasource_cmd.run("check", created["data_source"], None, None, None, None, None, None)
    assert "codes.yaml:6:3: id 'CS-ACCOUNT-STATUS' is already used in codes.yaml:1:3" in str(failure.value)
    assert "codes.yaml:8:14: sha256 nope… is not in raw/manifest.json" in str(failure.value)
    text = (home / extracted.EXTRACTED_DIR / "codes" / "codes.yaml").read_text()
    (home / extracted.EXTRACTED_DIR / "codes" / "codes.yaml").write_text(text.split("- id: CS-ACCOUNT-STATUS\n  text: duplicate")[0])
    result = datasource_cmd.run("check", "crm", None, None, None, None, None, None)
    assert result["total"] == 2 and result["items"]["entities"] == 1 and result["items"]["codes"] == 1
    codes = json.loads((home / extracted.EXTRACTED_DIR / "codes" / "codes.json").read_text())
    assert codes["kind"] == "codes" and codes["items"][0]["object"] == "Account.AccountStatusCode" and codes["items"][0]["labels"]["DOR"] == "Dormant"
    assert datasource_cmd.run(None, None, None, None, None, None, None, None)[0]["items"] == 2
