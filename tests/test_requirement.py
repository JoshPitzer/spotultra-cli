import hashlib
import json
from pathlib import Path

import pytest
from conftest import install_data_folder

from spotultra.cli import app as cli_app
from spotultra.cli import parser as cli_parser
from spotultra.cli import reference as cli_reference
from spotultra.commands.requirements import datasource as datasource_cmd
from spotultra.commands.requirements import requirement as requirement_cmd
from spotultra.commands.setup import catalog as catalog_cmd
from spotultra.core import requirement
from spotultra.core.catalog import layout as catalog_layout
from spotultra.errors import ProjectError, SpecError


@pytest.fixture
def root(tmp_path, monkeypatch):
    install_data_folder(tmp_path, monkeypatch)
    created = Path(catalog_cmd.init()["catalog"])
    monkeypatch.chdir(created)
    return created


def _yaml(home: Path, kind: str, text: str, name: str | None = None) -> Path:
    path = home / requirement.EXTRACTED_DIR / kind / (name or f"{kind}.yaml")
    path.write_text(text)
    return path


def test_new_creates_the_requirement_structure(root):
    result = requirement_cmd.run("new", None, None, None)
    home = Path(result["path"])
    assert home.parent == root / catalog_layout.REQUIREMENTS_DIR and len(result["requirement"]) == 36
    assert sorted(p.name for p in home.iterdir()) == sorted(
        [requirement.RAW_DIR, requirement.EXTRACTED_DIR, requirement.PROJECTS_FILE, requirement.FEEDBACK_DIR]
    )
    assert json.loads((home / requirement.RAW_DIR / requirement.MANIFEST_FILE).read_text()) == {"documents": []}
    assert json.loads((home / requirement.PROJECTS_FILE).read_text()) == {catalog_layout.SEMANTIC_MODELS_DIR: [], catalog_layout.INTERACTIVE_REPORTS_DIR: []}
    assert sorted(p.name for p in (home / requirement.EXTRACTED_DIR).iterdir()) == sorted(requirement.KINDS)
    for kind in requirement.KINDS:
        assert [p.name for p in (home / requirement.EXTRACTED_DIR / kind).iterdir()] == [f"{kind}.yaml"]
        assert (home / requirement.EXTRACTED_DIR / kind / f"{kind}.yaml").read_text() == "[]\n"
    assert list((home / requirement.FEEDBACK_DIR).iterdir()) == []
    assert "requirement add" in result["next"]
    assert requirement_cmd.run(None, None, None, None) == [
        {"requirement": result["requirement"], "name": None, "about": None, "documents": 0, "items": 0, "projects": 0}
    ]


def test_add_text_through_the_cli_prints_the_stored_item(root, capsys):
    rid = requirement_cmd.run("new", None, None, None)["requirement"]
    cli_app.main(["requirement", "add", rid, "--text", "we need pipeline by stage"])
    assert hashlib.sha256(b"we need pipeline by stage").hexdigest() in capsys.readouterr().out


def test_add_stores_raw_by_hash_and_refuses_duplicates(root, tmp_path):
    rid = requirement_cmd.run("new", None, None, None)["requirement"]
    home = root / catalog_layout.REQUIREMENTS_DIR / rid
    doc = tmp_path / "BR-01 Sales.MD"
    doc.write_text("# Sales analytics\nShow open pipeline by stage.\n")
    sha = hashlib.sha256(doc.read_bytes()).hexdigest()
    entry = requirement_cmd.run("add", rid, str(doc), None)
    assert (
        entry["sha256"] == sha
        and entry["file"] == f"raw/{sha}.md"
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
    assert spoken["kind"] == "transcript" and spoken["file"] == f"raw/{tsha}.transcript.md" and spoken["from"] == "conversation"
    assert (home / spoken["file"]).read_text() == words
    with pytest.raises(ProjectError, match="identical content"):
        requirement_cmd.run("add", rid, None, words)
    manifest = json.loads((home / requirement.RAW_DIR / requirement.MANIFEST_FILE).read_text())
    assert [d["sha256"] for d in manifest["documents"]] == [sha, tsha] and all(d["added_utc"].endswith("Z") for d in manifest["documents"])
    assert sorted(p.name for p in (home / requirement.RAW_DIR).iterdir()) == sorted([requirement.MANIFEST_FILE, f"{sha}.md", f"{tsha}.transcript.md"])
    with pytest.raises(ProjectError, match="exactly one of --file"):
        requirement_cmd.run("add", rid, str(doc), words)
    with pytest.raises(ProjectError, match="exactly one of --file"):
        requirement_cmd.run("add", rid, None, None)
    with pytest.raises(ProjectError, match="is not a file"):
        requirement_cmd.run("add", rid, str(tmp_path / "missing.md"), None)
    with pytest.raises(ProjectError, match="transcript is empty"):
        requirement_cmd.run("add", rid, None, "   ")
    with pytest.raises(ProjectError, match="needs the requirement id"):
        requirement_cmd.run("add", None, str(doc), None)
    with pytest.raises(ProjectError, match="not a requirement in this catalog"):
        requirement_cmd.run("add", "nope", str(doc), None)


def test_check_validates_items_and_writes_json(root, tmp_path):
    rid = requirement_cmd.run("new", None, None, None)["requirement"]
    home = root / catalog_layout.REQUIREMENTS_DIR / rid
    doc = tmp_path / "br.md"
    doc.write_text("Pipeline by stage; win rate by owner.\n")
    sha = requirement_cmd.run("add", rid, str(doc), None)["sha256"]
    empty = requirement_cmd.run("check", rid, None, None)
    assert empty["total"] == 0 and empty["items"] == dict.fromkeys(requirement.KINDS, 0)
    for kind in requirement.KINDS:
        assert json.loads((home / requirement.EXTRACTED_DIR / kind / f"{kind}.json").read_text())["items"] == []
    _yaml(
        home,
        "questions",
        f"""- id: Q1
  text: What is the open pipeline by sales stage?
  asked_by: Sales operations
  sources:
    - {{sha256: {sha}, where: "paragraph 1"}}
- id: Q2
  text: What is the win rate by owner?
  sources:
    - {{sha256: {sha[:12]}}}
""",
    )
    _yaml(
        home,
        "questions",
        f"""- id: Q3
  text: A question in a second file of the same kind.
  sources: [{{sha256: {sha}}}]
""",
        "more-questions.yaml",
    )
    _yaml(
        home,
        "objectives",
        f"""- id: O1
  text: Give sales leadership a weekly view of pipeline health.
  sources: [{{sha256: {sha}}}]
""",
    )
    result = requirement_cmd.run("check", rid, None, None)
    assert result["total"] == 4 and result["items"]["questions"] == 3 and result["items"]["objectives"] == 1
    questions = json.loads((home / requirement.EXTRACTED_DIR / "questions" / "questions.json").read_text())
    assert questions["kind"] == "questions" and [q["id"] for q in questions["items"]] == ["Q1", "Q2", "Q3"]
    assert questions["items"][0] == {
        "id": "Q1",
        "kind": "questions",
        "text": "What is the open pipeline by sales stage?",
        "sources": [{"sha256": sha, "where": "paragraph 1"}],
        "asked_by": "Sales operations",
    }
    assert requirement_cmd.run(None, None, None, None)[0]["items"] == 4


def test_check_reports_every_problem_with_position(root, tmp_path):
    rid = requirement_cmd.run("new", None, None, None)["requirement"]
    home = root / catalog_layout.REQUIREMENTS_DIR / rid
    doc = tmp_path / "br.md"
    doc.write_text("x\n")
    sha = requirement_cmd.run("add", rid, str(doc), None)["sha256"]
    _yaml(
        home,
        "rules",
        f"""- id: R1
  text: Default scope is active customer-like accounts.
  sources: [{{sha256: {sha}}}]
- id: R1
  text: duplicate id
  sources: [{{sha256: {sha}}}]
- id: R2
  text: ""
  sources: []
- text: no id, unknown hash
  sources: [{{sha256: deadbeef, where: 1, extra: 2}}]
- just a string
- id: R9
  kind: measure
  text: an authored key must not clobber the system kind
  sources: [{{sha256: {sha}}}]
""",
    )
    _yaml(home, "constraints", "key: not a list\n")
    _yaml(home, "acceptance", "- id: [bad\n")
    with pytest.raises(SpecError) as failure:
        requirement_cmd.run("check", rid, None, None)
    message = str(failure.value)
    assert "rules.yaml:4:3: id 'R1' is already used in rules.yaml:1:3" in message
    assert "rules.yaml:8:3: rules item needs a non-empty `text`" in message
    assert "rules.yaml:9:3: rules item 'R2' needs `sources`" in message
    assert "rules.yaml:10:3: rules item needs a non-empty `id`" in message
    assert "rules.yaml:11:14: sha256 deadbeef… is not in raw/manifest.json" in message
    assert "rules.yaml:12:3: each rules item is a mapping" in message
    assert "rules.yaml:14:3: `kind` is reserved (the item's kind is rules)" in message
    assert "constraints.yaml: expected a list of constraints items" in message
    assert "acceptance.yaml" in message and "invalid YAML" in message
    assert not (home / requirement.EXTRACTED_DIR / "rules" / "rules.json").exists()


def test_sources_items_may_link_a_registered_data_source(root, tmp_path):
    rid = requirement_cmd.run("new", None, None, None)["requirement"]
    home = root / catalog_layout.REQUIREMENTS_DIR / rid
    doc = tmp_path / "br.md"
    doc.write_text("Uses the CRM.\n")
    sha = requirement_cmd.run("add", rid, str(doc), None)["sha256"]
    crm = datasource_cmd.run("new", None, "Halverson CRM", "relational", ["CRM"], None, None, None)["data_source"]
    _yaml(
        home,
        "sources",
        f"""- id: SRC1
  text: The CRM is the system of record.
  data_source: {crm}
  sources: [{{sha256: {sha}}}]
- id: SRC2
  text: unknown link
  data_source: nope
  sources: [{{sha256: {sha}}}]
""",
    )
    _yaml(
        home,
        "rules",
        f"""- id: R1
  text: a rule must not link a data source
  data_source: {crm}
  sources: [{{sha256: {sha}}}]
""",
    )
    with pytest.raises(SpecError) as failure:
        requirement_cmd.run("check", rid, None, None)
    assert "sources.yaml:7:3: data source 'nope' is not in this catalog" in str(failure.value)
    assert "rules.yaml:3:3: `data_source` belongs on sources items only" in str(failure.value)
    _yaml(
        home,
        "sources",
        f"""- id: SRC1
  text: The CRM is the system of record.
  data_source: {crm}
  sources: [{{sha256: {sha}}}]
""",
    )
    _yaml(home, "rules", "[]\n")
    assert requirement_cmd.run("check", rid, None, None)["items"]["sources"] == 1
    assert json.loads((home / requirement.EXTRACTED_DIR / "sources" / "sources.json").read_text())["items"][0]["data_source"] == crm


def test_a_document_is_held_once_across_requirements_and_data_sources(root, tmp_path):
    rid = requirement_cmd.run("new", None, None, None)["requirement"]
    datasource_cmd.run("new", None, "Halverson CRM", "relational", None, None, None, None)
    doc = tmp_path / "dictionary.md"
    doc.write_text("Account: one row per account.\n")
    datasource_cmd.run("add", "Halverson CRM", None, None, None, None, str(doc), None)
    with pytest.raises(ProjectError, match="already held by data source Halverson CRM"):
        requirement_cmd.run("add", rid, str(doc), None)
    other = requirement_cmd.run("new", None, None, None)["requirement"]
    br = tmp_path / "br.md"
    br.write_text("the requirement\n")
    requirement_cmd.run("add", rid, str(br), None)
    with pytest.raises(ProjectError, match=f"already held by requirement {rid}"):
        requirement_cmd.run("add", other, str(br), None)
    with pytest.raises(ProjectError, match="already held by requirement"):
        datasource_cmd.run("add", "Halverson CRM", None, None, None, None, str(br), None)


def test_cli_parses_requirement_commands_and_keeps_them_out_of_the_guide():
    args = cli_parser.build().parse_args(["requirement", "add", "abc", "--file", "/tmp/x.md"])
    assert (args.action, args.id, args.file, args.text) == ("add", "abc", "/tmp/x.md", None)
    args = cli_parser.build().parse_args(["requirement", "add", "abc", "--text", "we need pipeline by stage"])
    assert args.text == "we need pipeline by stage"
    assert cli_parser.build().parse_args(["requirement"]).action is None
    assert cli_parser.build().parse_args(["requirement", "new"]).action == "new"
    assert cli_parser.build().parse_args(["requirement", "check", "abc"]).id == "abc"
    assert "spotultra requirement" not in cli_reference.text()


def test_overview_names_the_requirement_and_is_validated(root, tmp_path):
    rid = requirement_cmd.run("new", None, None, None)["requirement"]
    home = root / catalog_layout.REQUIREMENTS_DIR / rid
    plain = tmp_path / "ticket-export.txt"
    plain.write_text("PROJ-42 Build the sales dashboard\nReporter: J. Doe\n")
    sha = requirement_cmd.run("add", rid, str(plain), None)["sha256"]
    requirement_cmd.run("check", rid, None, None)
    listed = requirement_cmd.run(None, None, None, None)[0]
    assert listed["name"] is None and listed["about"] is None
    _yaml(
        home,
        "overview",
        f"""- id: OV1
  field: name
  text: Sales Dashboard
  sources: [{{sha256: {sha}, where: "summary line"}}]
- id: OV2
  field: summary
  text: One view of pipeline and activity for the sales team.
  sources: [{{sha256: {sha}}}]
- id: OV3
  field: sponsor
  text: J. Doe
  sources: [{{sha256: {sha}, where: "Reporter"}}]
""",
    )
    assert requirement_cmd.run("check", rid, None, None)["items"]["overview"] == 3
    listed = requirement_cmd.run(None, None, None, None)[0]
    assert listed["name"] == "Sales Dashboard" and listed["about"] == "One view of pipeline and activity for the sales team."
    assert requirement.overview(home) == {"name": "Sales Dashboard", "summary": "One view of pipeline and activity for the sales team.", "sponsor": "J. Doe"}
    assert requirement.find(root, "sales dashboard") == home and requirement.find(root, rid[:8]) == home
    _yaml(
        home,
        "overview",
        f"""- id: OV1
  text: no field
  sources: [{{sha256: {sha}}}]
- id: OV2
  field: name
  text: First
  sources: [{{sha256: {sha}}}]
- id: OV3
  field: name
  text: Second
  sources: [{{sha256: {sha}}}]
- id: OV4
  field: summary
  text: |
    A multi-line
    summary is fine.
  sources: [{{sha256: {sha}}}]
""",
    )
    _yaml(
        home,
        "rules",
        f"""- id: R1
  field: name
  text: a rule must not carry field
  sources: [{{sha256: {sha}}}]
""",
    )
    with pytest.raises(SpecError) as failure:
        requirement_cmd.run("check", rid, None, None)
    message = str(failure.value)
    assert "overview.yaml:1:3: overview item needs `field`" in message
    assert "overview.yaml:9:3: `field: name` is already given in overview.yaml:5:3; a requirement has one name" in message
    assert "rules.yaml:2:3: `field` belongs on overview items only" in message
    assert "overview.yaml:13" not in message
    _yaml(home, "rules", "[]\n")
    _yaml(
        home,
        "overview",
        f"""- id: OV1
  field: name
  text: |
    Two
    lines
  sources: [{{sha256: {sha}}}]
""",
    )
    with pytest.raises(SpecError, match=r"overview\.yaml:3:3: the name is one line of at most 100 characters"):
        requirement_cmd.run("check", rid, None, None)
    _yaml(home, "overview", f'- {{id: OV1, field: name, text: "{"x" * 101}", sources: [{{sha256: {sha}}}]}}\n')
    with pytest.raises(SpecError, match="at most 100 characters"):
        requirement_cmd.run("check", rid, None, None)


def test_check_creates_a_kind_folder_an_older_requirement_lacks(root, tmp_path):
    import shutil

    rid = requirement_cmd.run("new", None, None, None)["requirement"]
    home = root / catalog_layout.REQUIREMENTS_DIR / rid
    shutil.rmtree(home / requirement.EXTRACTED_DIR / "overview")
    result = requirement_cmd.run("check", rid, None, None)
    assert result["items"]["overview"] == 0 and (home / requirement.EXTRACTED_DIR / "overview" / "overview.json").is_file()
