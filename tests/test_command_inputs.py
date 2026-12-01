from argparse import Namespace
from shutil import copytree
from unittest.mock import Mock

import pytest
import yaml

from spotultra.commands.shared import catalog_context
from spotultra.commands.shared.publish import building, loading
from spotultra.commands.shared.session import command_run, opening
from spotultra.commands.sources import profile_source
from spotultra.commands.sources.connection import kit_route
from spotultra.core import library, project, settings
from spotultra.core.catalog import layout, naming, records, roots
from spotultra.core.discovery import probe
from spotultra.core.kit import request
from spotultra.core.model.semantic import Model
from spotultra.errors import ProjectError, SpecError
from spotultra.exchange import instructions, runs


def test_explicit_catalog_governs_naming_build_and_discovery_settings(catalog_root, report_dir, tmp_path, monkeypatch):
    loaded = opening.open_project(report_dir)
    other = tmp_path / "other"
    copytree(catalog_root / layout.SETTINGS_DIR, other / layout.SETTINGS_DIR)
    patterns = naming.naming(other)
    patterns[layout.REPORT_KIND] = "Other {name}"
    naming.naming_path(other).write_text(yaml.safe_dump(patterns))
    template = records.report_template_dir(other)
    theme_file = template / "theme.yaml"
    theme_file.write_text(yaml.safe_dump({**yaml.safe_load(theme_file.read_text()), "name": "Other theme"}))
    path = other / layout.SETTINGS_DIR / layout.DISCOVERY_FILE
    conf = yaml.safe_load(path.read_text())
    conf["profiling"]["budget"]["max_inventory_objects"] = 37
    path.write_text(yaml.safe_dump(conf))
    monkeypatch.setattr(roots, "catalog_root", lambda *args, **kwargs: other)
    assert catalog_context.item(layout.REPORT_KIND, other, loaded.name) == "Other " + loaded.name
    assert settings.report_template(other)["theme"]["name"] == "Other theme"
    assert settings.report_template(catalog_context.root(loaded))["theme"]["name"] != "Other theme"

    monkeypatch.setattr(roots, "catalog_root", lambda *args, **kwargs: pytest.fail("explicit catalog required"))
    assert loading.model_name(loaded) == loaded.name
    monkeypatch.setattr(
        building.report_writer, "write", lambda spec, model, folder, template, *args, **kwargs: {"folder": folder, "theme": template["theme"]["name"]}
    )
    assert building.build_report(loaded, None, model=Model("Model", []), members={})["theme"] != "Other theme"
    monkeypatch.setattr(profile_source.record, "proven", lambda root, kind, values: values)
    assert profile_source.proven(other, "test", True)["max_inventory_objects"] == 37
    assert profile_source.proven(catalog_root, "test", True)["max_inventory_objects"] != 37


def test_project_resolves_named_inline_and_multiple_sources_from_supplied_catalog(tmp_path, monkeypatch):
    source = {"source_m": "Rows", "list_m": "Rows", "table_m": "Rows"}
    templates = {"supplied": source}
    monkeypatch.setattr(library, "sources", lambda: pytest.fail("unexpected library read"))
    first = project.Project(tmp_path, "A", "", source={"template": "supplied"})
    assert project.resolve_source(first, templates)["table_m"] == "Rows"
    first.sources = {"a": first.source, "b": source}
    resolved = project.resolve_sources(first, templates)
    assert {name: result["table_m"] for name, result in resolved.items()} == {"a": "Rows", "b": "Rows"}
    first.source = {"template": "missing"}
    with pytest.raises(ProjectError, match="supplied"):
        project.resolve_source(first, templates)


def test_probe_and_request_use_supplied_definitions(monkeypatch):
    definition = {**library.probe(), "table": "Inventory", "formats": {"file": "synthetic"}, "delta_marker": "marker"}
    templates = {"chosen": {"connection": {"type": "Store", "format": "synthetic"}}}
    monkeypatch.setattr(library, "probe", lambda: pytest.fail("unexpected probe definition read"))
    monkeypatch.setattr(library, "sources", lambda: pytest.fail("unexpected source library read"))
    assert probe.model("test", {}, definition).tables[0].name == "Inventory"
    assert probe.summarize([], definition)["datasets"] == []
    mixed = {"format": "synthetic", "mixed": True, "formats": {"synthetic": 1, "other": 1}}
    chosen, reason = probe.choose_template("Store", mixed, templates)
    assert chosen == "chosen" and "other" in reason
    assert probe.choose_template("Store", mixed, {**templates, "second": templates["chosen"]})[0] is None
    assert probe.choose_template("Other", mixed, templates)[0] is None
    result = request.body("r", "w", "l", "s", "Files/s", {"budget": {}, "options": {}}, {}, True, probe=definition)
    assert result["datasets"] == {"delta_marker": "marker", "delta_format": definition["delta_format"], "formats": {"file": "synthetic"}}


@pytest.mark.parametrize("authorized", [False, True])
@pytest.mark.parametrize("approved", [False, True])
@pytest.mark.parametrize("with_project", [False, True])
def test_command_namespace_becomes_plain_exchange_options(tmp_path, authorized, approved, with_project):
    folder = tmp_path if with_project else None
    argv = ["connection", "probe"]
    args = Namespace(**{instructions.dest("authorized"): authorized, instructions.dest("approved"): approved, instructions.ARGV: argv})
    actual = command_run.options(args, folder)
    assert actual == runs.Options(authorized, approved, argv, folder)
    assert actual.argv is not argv
    assert command_run.options(Namespace(), None) == runs.Options(False, False, [], None)


def test_database_source_validation_receives_the_selected_catalog_budget(catalog_root, tmp_path, monkeypatch):
    selected = copytree(catalog_root, tmp_path / "selected")
    path = selected / layout.SETTINGS_DIR / layout.DISCOVERY_FILE
    discovery = yaml.safe_load(path.read_text())
    discovery["profiling"]["budget"]["sample_seed"] = 987
    path.write_text(yaml.safe_dump(discovery))
    assert settings.discovery(catalog_root)["profiling"]["budget"]["sample_seed"] != 987
    work = Mock()
    work.round.return_value = [None]
    work.decide.return_value = True
    validation = Mock(return_value=(None, ["fixture diagnostic from database validation"]))
    monkeypatch.setattr(kit_route.validate, "source", validation)
    stored = {"connection": {"connectionDetails": {"type": "SQL", "path": "sample"}}}
    with pytest.raises(SpecError, match="fixture diagnostic from database validation"):
        kit_route.discover(selected, "test", stored, "workspace", True, work)
    root, filename, budget = validation.call_args.args
    assert root == selected and filename and budget["sample_seed"] == 987
    assert work.round.call_count == 1

    path.unlink()
    with pytest.raises(SpecError, match=r"discovery\.yaml") as missing:
        kit_route.discover(selected, "test", stored, "workspace", True, work)
    assert str(path) in str(missing.value)


@pytest.mark.parametrize("existing", [False, True])
def test_profile_publication_restores_the_previous_files_if_a_later_write_fails(project_dir, tmp_path, monkeypatch, existing):
    from spotultra.commands.sources import publication

    loaded = opening.open_project(project_dir)
    into = tmp_path / "model.draft.yaml"
    work = tmp_path / "discovery"
    work.mkdir()
    outputs = [into, loaded.path("profile.md"), work / "profile.json"]
    if existing:
        for path in outputs:
            path.write_text(path.name)
    original = publication.storage.atomic_text

    def write(path, value):
        if path == outputs[-1]:
            raise OSError("fixture write failure")
        original(path, value)

    monkeypatch.setattr(publication.storage, "atomic_text", write)
    monkeypatch.setattr(publication.draft, "model_yaml", lambda *args: "new draft")
    with pytest.raises(OSError, match="fixture write failure"):
        publication.write(loaded, {}, work, {"tables": [], "joins": []}, lambda line: None, into, model_name="name", rules={}, listed_values=100)
    for path in outputs:
        if existing:
            assert path.read_text() == path.name
        else:
            assert not path.exists()
