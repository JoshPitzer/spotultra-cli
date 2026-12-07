import hashlib
import json
from pathlib import Path

import pytest
from catalog_test_support import install_data_folder

from spotultra import config, datafiles
from spotultra.cli import app as cli_app
from spotultra.cli import parser as cli_parser
from spotultra.cli import reference as cli_reference
from spotultra.commands.requirements import datasource as datasource_cmd
from spotultra.commands.requirements import requirement as requirement_cmd
from spotultra.commands.setup.catalog import command as catalog_cmd
from spotultra.core import requirement
from spotultra.core.catalog import layout as catalog_layout
from spotultra.errors import ProjectError

HASH = config.data(*datafiles.EXCHANGE_LAYOUT)["catalog_files"]["raw_hash_chars"]


@pytest.fixture
def root(tmp_path, monkeypatch):
    install_data_folder(tmp_path, monkeypatch)
    created = Path(catalog_cmd.init()["catalog"])
    monkeypatch.chdir(created)
    return created


def test_new_creates_the_requirement_structure(root):
    result = requirement_cmd.run("new", None, None, None, " Sales Analytics ")
    home = Path(result["path"])
    assert home.parent == root / catalog_layout.REQUIREMENTS_DIR and len(result["requirement"]) == 36
    assert sorted(p.name for p in home.iterdir()) == sorted([requirement.RECORD_FILE, requirement.RAW_DIR, requirement.PROJECTS_FILE, requirement.FEEDBACK_DIR])
    record = json.loads((home / requirement.RECORD_FILE).read_text())
    assert record == {"requirement": result["requirement"], "name": "Sales Analytics", "data_sources": [], "created_utc": record["created_utc"]}
    assert json.loads((home / requirement.RAW_DIR / requirement.MANIFEST_FILE).read_text()) == {"documents": []}
    assert json.loads((home / requirement.PROJECTS_FILE).read_text()) == {catalog_layout.SEMANTIC_MODELS_DIR: [], catalog_layout.INTERACTIVE_REPORTS_DIR: []}
    assert list((home / requirement.FEEDBACK_DIR).iterdir()) == []
    assert f"requirement add {result['requirement']}" in result["next"]
    assert requirement_cmd.run(None, None, None, None) == [{"requirement": result["requirement"], "name": "Sales Analytics", "documents": 0, "projects": 0}]


def test_new_needs_a_one_line_name(root):
    with pytest.raises(ProjectError, match="requirement new needs --name, what the deliverable is called"):
        requirement_cmd.run("new", None, None, None)
    with pytest.raises(ProjectError, match="one line of at most"):
        requirement_cmd.run("new", None, None, None, "Sales\nAnalytics")
    assert requirement.homes(root) == []


def test_set_changes_the_name_and_links_registered_data_sources(root):
    crm = datasource_cmd.run("new", None, "Halverson CRM", "relational", ["CRM"], None, None, None)["data_source"]
    erp = datasource_cmd.run("new", None, "Halverson ERP", "relational", None, None, None, None)["data_source"]
    rid = requirement_cmd.run("new", None, None, None, "Sales Analytics", ["crm"])["requirement"]
    home = root / catalog_layout.REQUIREMENTS_DIR / rid
    assert requirement.named_sources(home) == [crm] and requirement.name(home) == "Sales Analytics"
    result = requirement_cmd.run("set", rid, None, None, "CRM Sales Analytics", ["Halverson ERP", crm])
    assert result["name"] == "CRM Sales Analytics" and result["data_sources"] == [crm, erp]
    assert requirement.find(root, "crm sales analytics") == home
    with pytest.raises(ProjectError, match="no data source is called 'nope'"):
        requirement_cmd.run("set", rid, None, None, None, ["nope"])
    with pytest.raises(ProjectError, match="needs --name, --data-source or both"):
        requirement_cmd.run("set", rid, None, None)
    with pytest.raises(ProjectError, match="needs the requirement id"):
        requirement_cmd.run("set", None, None, None, "x")
    assert requirement.named_sources(home) == [crm, erp]


def test_add_text_through_the_cli_prints_the_stored_item(root, capsys):
    rid = requirement_cmd.run("new", None, None, None, "Sales Analytics")["requirement"]
    cli_app.main(["requirement", "add", rid, "--text", "we need pipeline by stage"])
    assert hashlib.sha256(b"we need pipeline by stage").hexdigest() in capsys.readouterr().out


def test_cli_batch_keeps_order_reports_failures_and_can_be_retried(root, tmp_path, capsys):
    rid = requirement_cmd.run("new", None, None, None, "Sales Analytics")["requirement"]
    first, missing = tmp_path / "brief.md", tmp_path / "late.md"
    first.write_text("Brief")
    argv = ["requirement", "add", rid, "--json", "--text", "Note A", "--file", str(missing), "--file", str(first), "--text", "Note B", "--text", "Brief"]
    with pytest.raises(SystemExit) as stopped:
        cli_app.main(argv)
    assert stopped.value.code == 1
    result = json.loads(capsys.readouterr().out)
    assert [item["input"] for item in result["added"]] == [1, 3, 4]
    assert [item["input"] for item in result["already_held"]] == [5]
    assert [(item["input"], item["path"]) for item in result["failed"]] == [(2, str(missing))]
    manifest = Path(result["manifest"])
    entries = json.loads(manifest.read_text())["documents"]
    assert [entry["kind"] for entry in entries] == ["transcript", "document", "transcript"]
    assert [entry["sha256"] for entry in entries] == [item["sha256"] for item in result["added"]]
    missing.write_text("Delivered later")
    cli_app.main(argv)
    retry = json.loads(capsys.readouterr().out)
    assert [item["input"] for item in retry["added"]] == [2]
    assert [item["input"] for item in retry["already_held"]] == [1, 3, 4, 5]
    assert retry["failed"] == [] and len(json.loads(manifest.read_text())["documents"]) == 4


def test_a_raw_item_whose_short_name_is_taken_is_stored_under_its_whole_hash(root, tmp_path):
    rid = requirement_cmd.run("new", None, None, None, "Sales Analytics")["requirement"]
    home = root / catalog_layout.REQUIREMENTS_DIR / rid
    doc = tmp_path / "notes.md"
    doc.write_text("# Notes\n")
    sha = hashlib.sha256(doc.read_bytes()).hexdigest()
    (home / requirement.RAW_DIR / f"{sha[:HASH]}.md").write_text("another item that happens to share the start of its hash")
    entry = requirement_cmd.run("add", rid, str(doc), None)
    assert entry["file"] == f"raw/{sha}.md" and (home / entry["file"]).read_bytes() == doc.read_bytes()


def test_a_catalog_stored_under_whole_hash_names_still_refuses_the_same_content(root, tmp_path):
    rid = requirement_cmd.run("new", None, None, None, "Sales Analytics")["requirement"]
    home = root / catalog_layout.REQUIREMENTS_DIR / rid
    doc = tmp_path / "notes.md"
    doc.write_text("# Notes\n")
    sha = hashlib.sha256(doc.read_bytes()).hexdigest()
    manifest = home / requirement.RAW_DIR / requirement.MANIFEST_FILE
    (home / requirement.RAW_DIR / f"{sha}.md").write_bytes(doc.read_bytes())
    held = {"sha256": sha, "file": f"raw/{sha}.md", "kind": "document", "name": doc.name, "added_utc": "2026-01-01T00:00:00Z", "from": str(doc)}
    manifest.write_text(json.dumps({"documents": [held]}))
    with pytest.raises(ProjectError, match="identical content"):
        requirement_cmd.run("add", rid, str(doc), None)


def test_add_stores_raw_by_hash_and_refuses_duplicates(root, tmp_path):
    rid = requirement_cmd.run("new", None, None, None, "Sales Analytics")["requirement"]
    home = root / catalog_layout.REQUIREMENTS_DIR / rid
    doc = tmp_path / "BR-01 Sales.MD"
    doc.write_text("# Sales analytics\nShow open pipeline by stage.\n")
    sha = hashlib.sha256(doc.read_bytes()).hexdigest()
    entry = requirement_cmd.run("add", rid, str(doc), None)
    assert (
        entry["sha256"] == sha
        and entry["file"] == f"raw/{sha[:HASH]}.md"
        and entry["kind"] == "document"
        and entry["name"] == doc.name
        and entry["from"] == str(doc.resolve())
    )
    assert (home / entry["file"]).read_bytes() == doc.read_bytes()
    copy = tmp_path / "renamed-copy.md"
    copy.write_bytes(doc.read_bytes())
    with pytest.raises(ProjectError, match=f"already in raw/ as {doc.name}.*identical content"):
        requirement_cmd.run("add", rid, str(copy), None)
    words = "We need to see which deals close in the next 30, 60 and 90 days."
    spoken = requirement_cmd.run("add", rid, None, words)
    tsha = hashlib.sha256(words.encode()).hexdigest()
    assert spoken["kind"] == "transcript" and spoken["file"] == f"raw/{tsha[:HASH]}.transcript.md" and spoken["from"] == "conversation"
    assert (home / spoken["file"]).read_text() == words
    with pytest.raises(ProjectError, match="identical content"):
        requirement_cmd.run("add", rid, None, words)
    manifest = json.loads((home / requirement.RAW_DIR / requirement.MANIFEST_FILE).read_text())
    assert [d["sha256"] for d in manifest["documents"]] == [sha, tsha] and all(d["added_utc"].endswith("Z") for d in manifest["documents"])
    assert sorted(p.name for p in (home / requirement.RAW_DIR).iterdir()) == sorted(
        [requirement.MANIFEST_FILE, f"{sha[:HASH]}.md", f"{tsha[:HASH]}.transcript.md"]
    )
    duplicate_batch = requirement_cmd.run("add", rid, str(doc), words)
    assert [item["input"] for item in duplicate_batch["already_held"]] == [1, 2]
    with pytest.raises(ProjectError, match="at least one --file"):
        requirement_cmd.run("add", rid, None, None)
    with pytest.raises(ProjectError, match="is not a file"):
        requirement_cmd.run("add", rid, str(tmp_path / "missing.md"), None)
    with pytest.raises(ProjectError, match="transcript is empty"):
        requirement_cmd.run("add", rid, None, "   ")
    with pytest.raises(ProjectError, match="needs the requirement id"):
        requirement_cmd.run("add", None, str(doc), None)
    with pytest.raises(ProjectError, match="not a requirement in this catalog"):
        requirement_cmd.run("add", "nope", str(doc), None)


def test_a_document_is_held_once_across_requirements_and_data_sources(root, tmp_path):
    rid = requirement_cmd.run("new", None, None, None, "Sales Analytics")["requirement"]
    datasource_cmd.run("new", None, "Halverson CRM", "relational", None, None, None, None)
    doc = tmp_path / "dictionary.md"
    doc.write_text("Account: one row per account.\n")
    datasource_cmd.run("add", "Halverson CRM", None, None, None, None, str(doc), None)
    with pytest.raises(ProjectError, match="already held by data source Halverson CRM"):
        requirement_cmd.run("add", rid, str(doc), None)
    other = requirement_cmd.run("new", None, None, None, "Marketing Analytics")["requirement"]
    br = tmp_path / "br.md"
    br.write_text("the requirement\n")
    requirement_cmd.run("add", rid, str(br), None)
    with pytest.raises(ProjectError, match=f"already held by requirement {rid}"):
        requirement_cmd.run("add", other, str(br), None)
    with pytest.raises(ProjectError, match="already held by requirement"):
        datasource_cmd.run("add", "Halverson CRM", None, None, None, None, str(br), None)


def test_cli_parses_requirement_commands_and_keeps_them_out_of_the_guide():
    args = cli_parser.build().parse_args(["requirement", "add", "abc", "--file", "/tmp/x.md"])
    assert (args.action, args.id, args.inputs) == ("add", "abc", [("file", "/tmp/x.md")])
    args = cli_parser.build().parse_args(["requirement", "add", "abc", "--text", "we need pipeline by stage"])
    assert args.inputs == [("text", "we need pipeline by stage")]
    assert cli_parser.build().parse_args(["requirement"]).action is None
    args = cli_parser.build().parse_args(["requirement", "new", "--name", "Sales Analytics", "--data-source", "CRM"])
    assert (args.action, args.name, args.data_source) == ("new", "Sales Analytics", ["CRM"])
    args = cli_parser.build().parse_args(["requirement", "set", "abc", "--data-source", "CRM", "--data-source", "ERP"])
    assert (args.action, args.id, args.data_source) == ("set", "abc", ["CRM", "ERP"])
    assert "spotultra requirement" not in cli_reference.text()
