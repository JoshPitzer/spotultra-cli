import json
import uuid
from pathlib import Path

import pytest
import yaml

from spotultra import cli
from spotultra.commands import report_template
from spotultra.core import catalog, settings
from spotultra.errors import ProjectError, SpecError


def _record(folder: Path) -> dict:
    return json.loads((folder / catalog.TEMPLATE_RECORD).read_text())


def _files(folder: Path) -> dict:
    return {kind: (folder / f"{kind}.yaml").read_text() for kind in catalog.TEMPLATE_FILES}


@pytest.fixture
def at_catalog(catalog_root: Path, monkeypatch) -> Path:
    monkeypatch.chdir(catalog_root)
    return catalog_root


def test_listing_names_the_default_and_new_copies_it_under_a_new_guid(at_catalog):
    root = at_catalog
    default = catalog.report_template_dir(root)
    listed = report_template.run(None, None)
    assert [(t["name"], t["default"]) for t in listed] == [(catalog.DEFAULT_TEMPLATE, True)]
    made = report_template.run("new", None, name="Halverson house style")
    folder = default.parent / made["report_template"]
    assert uuid.UUID(folder.name) and folder != default and made["from"] == default.name and made["default"] is False
    assert _files(folder) == _files(default)
    record = _record(folder)
    assert record == {
        "report_template": folder.name,
        "name": "Halverson house style",
        "created_utc": record["created_utc"],
        "modified_utc": record["created_utc"],
    }
    assert catalog.report_template_dir(root) == default
    assert "report-template set" in made["next"] and folder.name in made["next"]
    assert [(t["name"], t["default"]) for t in report_template.run(None, None)] == [(catalog.DEFAULT_TEMPLATE, True), ("Halverson house style", False)]
    with pytest.raises(ProjectError, match="already called 'halverson HOUSE style'"):
        report_template.run("new", None, name="halverson HOUSE style")
    with pytest.raises(ProjectError, match="name the template"):
        report_template.run("new", None, name="  ")


def test_new_can_copy_another_template_and_become_the_default(at_catalog):
    root = at_catalog
    first = report_template.run("new", None, name="First")
    first_dir = catalog.locate_report_template(root, "first")
    (first_dir / "rules.yaml").write_text((first_dir / "rules.yaml").read_text().replace("views: 8", "views: 5"))
    second = report_template.run("new", None, name="Second", source="First", default=True)
    second_dir = catalog.locate_report_template(root, second["report_template"])
    assert second["from"] == first["report_template"] and second["default"] is True
    assert _files(second_dir) == _files(first_dir) and "views: 5" in (second_dir / "rules.yaml").read_text()
    assert catalog.report_template_dir(root) == second_dir
    assert settings.report_template_here()["rules"]["limits"]["views"] == 5
    with pytest.raises(ProjectError, match=r"no report template is called 'Third'; known: Second \(\w{8}…\), First \(\w{8}…\), spotultra-default"):
        catalog.locate_report_template(root, "Third")


def test_set_writes_only_the_files_it_changes_and_moves_the_modified_time(at_catalog, monkeypatch):
    root = at_catalog
    folder = catalog.report_template_dir(root)
    before = _files(folder)
    monkeypatch.setattr(catalog, "_now", lambda: "2030-01-02T03:04:05Z")
    result = report_template.run(
        "set",
        catalog.DEFAULT_TEMPLATE,
        values=[
            "theme.colors.accent=#112233",
            "rules.limits.views=6",
            'theme.data_colors=["#112233", "#445566"]',
            "theme.fonts.text=10pt",
            "rules.labels.default=false",
        ],
    )
    assert result["changed"] == ["theme.colors.accent", "theme.data_colors", "theme.fonts.text", "rules.limits.views", "rules.labels.default"]
    assert result["files"] == ["theme.yaml", "rules.yaml"] and result["modified_utc"] == "2030-01-02T03:04:05Z"
    after = _files(folder)
    assert after["visuals"] == before["visuals"] and after["styles"] == before["styles"] and after["power-bi-theme"] == before["power-bi-theme"]
    theme, rules = yaml.safe_load(after["theme"]), yaml.safe_load(after["rules"])
    assert theme["colors"]["accent"] == "#112233" and theme["data_colors"] == ["#112233", "#445566"] and theme["fonts"]["text"] == "10pt"
    assert rules["limits"]["views"] == 6 and rules["labels"]["default"] is False
    assert theme["layout"]["fit"]["inner"] == yaml.safe_load(before["theme"])["layout"]["fit"]["inner"]
    assert after["theme"].startswith("# theme.yaml, maintained by `spotultra report-template set`")
    assert _record(folder)["modified_utc"] == "2030-01-02T03:04:05Z"
    read = settings.report_template_here()
    assert read["theme"]["colors"]["accent"] == "#112233" and read["rules"]["limits"]["views"] == 6
    monkeypatch.setattr(catalog, "_now", lambda: "2031-01-01T00:00:00Z")
    unchanged = report_template.run("set", None, values=["rules.limits.views=6"])
    assert unchanged["files"] == [] and _record(folder)["modified_utc"] == "2030-01-02T03:04:05Z"


def test_set_refuses_a_bad_value_and_writes_nothing(at_catalog):
    root = at_catalog
    folder = catalog.report_template_dir(root)
    before, record = _files(folder), _record(folder)
    with pytest.raises(SpecError, match=r"refused, nothing written:\n.*theme\.yaml: `colors\.accent` must be a colour") as e:
        report_template.run("set", None, values=["theme.colors.accent=blue", "rules.limits.views=6"])
    assert str(folder / "theme.yaml") in str(e.value)
    assert _files(folder) == before and _record(folder) == record
    with pytest.raises(SpecError, match=r"rules\.yaml: `limits\.nope` is not a key of `limits`"):
        report_template.run("set", None, values=["rules.limits.nope=1"])
    with pytest.raises(SpecError, match=r"styles\.yaml: `wording\.open_button` may use only \{name\}"):
        report_template.run("set", None, values=["styles.wording.open_button=Open {page}"])
    with pytest.raises(SpecError, match="colours: not a template file; a path starts with one of theme, visuals, rules, power-bi-theme, styles"):
        report_template.run("set", None, values=["colours.accent=#112233"])
    with pytest.raises(ProjectError, match=r"a value is written <file>\.<path>=<value>"):
        report_template.run("set", None, values=["theme.colors.accent"])
    with pytest.raises(ProjectError, match=r"a value is written <file>\.<path>=<value>"):
        report_template.run("set", None, values=["theme=#112233"])
    with pytest.raises(ProjectError, match="not both and not neither"):
        report_template.run("set", None)
    with pytest.raises(ProjectError, match="not both and not neither"):
        report_template.run("set", None, values=["rules.limits.views=6"], file="x.yaml")
    with pytest.raises(ProjectError, match=r"theme\.colors is already set to a value by an earlier --value"):
        report_template.run("set", None, values=["theme.colors=#112233", "theme.colors.accent=#112233"])
    assert _files(folder) == before


def test_set_takes_a_file_of_values_and_merges_it_deep(at_catalog, tmp_path):
    values = tmp_path / "house.yaml"
    values.write_text(
        yaml.safe_dump(
            {
                "theme": {"name": "Halverson", "colors": {"accent": "#112233"}, "layout": {"fit": {"inner": 40}}},
                "styles": {"wording": {"open_button": "See {name}"}},
            },
            sort_keys=False,
        )
    )
    result = report_template.run("set", catalog.DEFAULT_TEMPLATE, file=str(values))
    assert result["changed"] == ["theme.name", "theme.colors.accent", "theme.layout.fit.inner", "styles.wording.open_button"]
    assert result["files"] == ["theme.yaml", "styles.yaml"]
    read = settings.report_template_here()
    assert read["theme"]["name"] == "Halverson" and read["theme"]["layout"]["fit"]["inner"] == 40 and read["theme"]["layout"]["fit"]["pt_px"] == 1.333
    assert read["styles"]["wording"]["open_button"] == "See {name}" and read["styles"]["wording"]["back_button"]
    values.write_text("- not a mapping\n")
    with pytest.raises(ProjectError, match="expected a mapping of template files"):
        report_template.run("set", None, file=str(values))
    values.write_text("theme: 1\n")
    with pytest.raises(SpecError, match=r"theme: a template file holds a mapping; give a path into it, such as theme\.<key>=<value>"):
        report_template.run("set", None, file=str(values))
    with pytest.raises(ProjectError, match="not found"):
        report_template.run("set", None, file=str(tmp_path / "missing.yaml"))


def test_scalar_values_are_read_as_yaml_but_a_colour_stays_text():
    assert report_template.scalar("#112233", "x") == "#112233"
    assert report_template.scalar("40", "x") == 40
    assert report_template.scalar("1.5", "x") == 1.5
    assert report_template.scalar("true", "x") is True
    assert report_template.scalar("9pt", "x") == "9pt"
    assert report_template.scalar('"9"', "x") == "9"
    assert report_template.scalar("[a, b]", "x") == ["a", "b"]
    assert report_template.scalar("{mode: Basic}", "x") == {"mode": "Basic"}
    assert report_template.scalar("null", "x") is None
    assert report_template.scalar("", "x") == ""
    with pytest.raises(ProjectError, match="not valid YAML"):
        report_template.scalar("[a", "x")


def test_default_switches_the_template_every_read_uses(at_catalog):
    root = at_catalog
    original = catalog.report_template_dir(root)
    made = report_template.run("new", None, name="House")
    report_template.run("set", "House", values=["rules.limits.views=3"])
    assert settings.report_template_here()["rules"]["limits"]["views"] == 8
    switched = report_template.run("default", "house")
    assert switched == {"default": made["report_template"], "name": "House"}
    assert catalog.report_template_dir(root) != original and settings.report_template_here()["rules"]["limits"]["views"] == 3
    assert json.loads(catalog.report_templates_index(root).read_text()) == {"default": made["report_template"]}
    report_template.run("default", catalog.DEFAULT_TEMPLATE)
    assert catalog.report_template_dir(root) == original


def test_check_validates_one_or_every_template_and_names_the_problems(at_catalog):
    root = at_catalog
    made = report_template.run("new", None, name="Broken")
    folder = catalog.locate_report_template(root, "Broken")
    checked = report_template.run("check", None)
    assert [(t["name"], t["ok"], t["problems"]) for t in checked] == [(catalog.DEFAULT_TEMPLATE, True, []), ("Broken", True, [])]
    rules = yaml.safe_load((folder / "rules.yaml").read_text())
    del rules["limits"]["views"]
    (folder / "rules.yaml").write_text(yaml.safe_dump(rules))
    assert report_template.run("check", catalog.DEFAULT_TEMPLATE)[0]["ok"] is True
    with pytest.raises(SpecError, match=rf"Broken \({made['report_template']}\): .*rules\.yaml: `limits\.views` is missing"):
        report_template.run("check", None)
    with pytest.raises(SpecError, match=r"`limits\.views` is missing"):
        report_template.run("check", "Broken")
    with pytest.raises(SpecError, match=r"`limits\.views` is missing"):
        report_template.run("set", "Broken", values=["rules.limits.strip_max=4"])
    (folder / "styles.yaml").unlink()
    with pytest.raises(SpecError, match=r"styles\.yaml is missing: the report template is incomplete"):
        report_template.run("check", "Broken")


def test_the_record_is_checked_when_read(at_catalog):
    root = at_catalog
    folder = catalog.report_template_dir(root)
    (folder / catalog.TEMPLATE_RECORD).write_text(json.dumps({"report_template": "other", "name": "x"}))
    with pytest.raises(ProjectError, match=f"expected a record with `report_template` {folder.name} and a `name`"):
        catalog.report_templates(root)
    (folder / catalog.TEMPLATE_RECORD).write_text("{")
    with pytest.raises(ProjectError, match="unreadable report template record"):
        catalog.report_templates(root)


def test_cli_parses_report_template_commands():
    parser = cli.parser()
    args = parser.parse_args(["report-template"])
    assert args.action is None and args.report_template is None and args.value == [] and args.file is None
    args = parser.parse_args(["report-template", "new", "--name", "House", "--from", "spotultra-default", "--default"])
    assert (args.action, args.name, args.source, args.default) == ("new", "House", "spotultra-default", True)
    args = parser.parse_args(["report-template", "set", "House", "--value", "theme.colors.accent=#112233", "--value", "rules.limits.views=6"])
    assert (args.action, args.report_template, args.value) == ("set", "House", ["theme.colors.accent=#112233", "rules.limits.views=6"])
    args = parser.parse_args(["report-template", "set", "House", "-f", "house.yaml"])
    assert args.file == "house.yaml"
    assert parser.parse_args(["report-template", "default", "House"]).action == "default"
    assert parser.parse_args(["report-template", "check"]).report_template is None
    with pytest.raises(SystemExit):
        parser.parse_args(["report-template", "remove", "House"])
