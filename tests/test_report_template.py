import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
import yaml
from catalog_test_support import BOUND_MODEL, REPORT_PROJECT, WORKSPACE, install_data_folder

from spotultra import config
from spotultra.cli import app
from spotultra.cli import parser as cli_parser
from spotultra.commands.design.templates import assignments as template_assignments
from spotultra.commands.design.templates import report_template
from spotultra.commands.develop import guide as guide_cmd
from spotultra.core import settings
from spotultra.core.catalog import install as catalog_install
from spotultra.core.catalog import layout as catalog_layout
from spotultra.core.catalog import packaged as catalog_packaged
from spotultra.core.catalog import records as catalog_records
from spotultra.core.catalog import roots as catalog_roots
from spotultra.core.catalog import templates as catalog_templates
from spotultra.errors import ProjectError, SpecError


def _record(folder: Path) -> dict:
    return json.loads((folder / catalog_layout.TEMPLATE_RECORD).read_text())


def _files(folder: Path) -> dict:
    return {kind: (folder / f"{kind}.yaml").read_text() for kind in catalog_layout.TEMPLATE_FILES}


@pytest.fixture
def at_catalog(catalog_root: Path, monkeypatch) -> Path:
    monkeypatch.chdir(catalog_root)
    return catalog_root


def test_listing_names_the_default_and_new_copies_it_under_a_new_guid(at_catalog):
    root = at_catalog
    default = catalog_records.report_template_dir(root)
    listed = report_template.run(None, None)
    assert [(t["name"], t["default"]) for t in listed] == [(catalog_layout.DEFAULT_TEMPLATE, True)]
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
    assert catalog_records.report_template_dir(root) == default
    assert "report-template set" in made["next"] and folder.name in made["next"]
    assert [(t["name"], t["default"]) for t in report_template.run(None, None)] == [(catalog_layout.DEFAULT_TEMPLATE, True), ("Halverson house style", False)]
    with pytest.raises(ProjectError, match="already called 'halverson HOUSE style'"):
        report_template.run("new", None, name="halverson HOUSE style")
    with pytest.raises(ProjectError, match="name the template"):
        report_template.run("new", None, name="  ")


def test_new_can_copy_another_template_and_become_the_default(at_catalog):
    root = at_catalog
    first = report_template.run("new", None, name="First")
    first_dir = catalog_templates.locate_report_template(root, "first")
    (first_dir / "rules.yaml").write_text((first_dir / "rules.yaml").read_text().replace("views: 8", "views: 5"))
    second = report_template.run("new", None, name="Second", source="First", default=True)
    second_dir = catalog_templates.locate_report_template(root, second["report_template"])
    assert second["from"] == first["report_template"] and second["default"] is True
    assert _files(second_dir) == _files(first_dir) and "views: 5" in (second_dir / "rules.yaml").read_text()
    assert catalog_records.report_template_dir(root) == second_dir
    assert settings.report_template(catalog_roots.catalog_root())["rules"]["limits"]["views"] == 5
    unknown = r"no report template is called 'Third'; `spotultra report-template` lists them; known:\nSecond \("
    with pytest.raises(ProjectError, match=unknown) as missing:
        catalog_templates.locate_report_template(root, "Third")
    assert f"First ({first['report_template']})" in str(missing.value)
    assert f"Second ({second['report_template']})" in str(missing.value)
    assert f"{catalog_layout.DEFAULT_TEMPLATE} (" in str(missing.value)


def test_a_unique_id_prefix_names_a_template_and_a_shared_prefix_is_refused(at_catalog, monkeypatch):
    root = at_catalog
    house = report_template.run("new", None, name="House")
    home = catalog_templates.locate_report_template(root, house["report_template"])
    assert catalog_templates.locate_report_template(root, house["report_template"][:8]) == home
    assert [t["report_template"] for t in report_template.run("check", house["report_template"][:8])] == [house["report_template"]]
    with pytest.raises(ProjectError, match="no report template is called 'zzzzzzzz'"):
        catalog_templates.locate_report_template(root, "zzzzzzzz")
    shared = [{"report_template": "abcd1111", "name": "One"}, {"report_template": "abcd2222", "name": "Two"}]
    monkeypatch.setattr(catalog_records, "report_templates", lambda _root: shared)
    with pytest.raises(ProjectError, match=r"'abcd' begins several report template ids; give more of the id, or the name:\nOne \(abcd1111\)\nTwo \(abcd2222\)"):
        catalog_templates.locate_report_template(root, "abcd")
    assert catalog_templates.locate_report_template(root, "abcd1").name == "abcd1111"
    assert catalog_templates.locate_report_template(root, "two").name == "abcd2222"


def test_a_project_reads_the_template_it_names(at_catalog, project_dir, report_dir, capsys, monkeypatch):
    house = report_template.run("new", None, name="House")
    report_template.run("set", "House", values=["theme.name=House", "rules.limits.views=3"])
    assert settings.report_template(catalog_roots.catalog_root())["theme"]["name"] == "SpotUltra"
    for reference in ("House", house["report_template"]):
        chosen = settings.report_template(catalog_roots.catalog_root(), chosen=reference)
        assert chosen["theme"]["name"] == "House" and settings.rules(catalog_roots.catalog_root(), chosen=reference)["limits"]["views"] == 3
        assert settings.template_dir(catalog_roots.catalog_root(), reference).name == house["report_template"]
    with pytest.raises(ProjectError, match="no report template is called 'Loft'"):
        settings.report_template(catalog_roots.catalog_root(), chosen="Loft")
    (report_dir / "spotultra.yaml").write_text(
        f"project: {REPORT_PROJECT}\nname: Shop Report\nworkspace: {WORKSPACE}\nmodel: {BOUND_MODEL}\nreport_template: House\n"
    )
    guide = guide_cmd.run(str(report_dir), "report")
    assert "House (project selection)" in guide and "Page slots: 4 figures, 4 visuals, 3 slicers." in guide
    assert "Visual slot styles in order: chart/column, chart/bar, chart/donut, chart/line." in guide
    for reference in ("House", house["report_template"][:8]):
        app.main(["guide", "report", "--report-template", reference])
        named = capsys.readouterr().out
        assert "House (named template)" in named and "Page slots: 4 figures, 4 visuals, 3 slicers." in named
        assert "## report.yaml" not in named
    with monkeypatch.context() as outside:
        elsewhere = report_dir / "unrelated"
        elsewhere.mkdir()
        outside.chdir(elsewhere)
        app.main(["guide", "report", "-p", str(report_dir), "--report-template", "House"])
    assert "House (named template)" in capsys.readouterr().out
    app.main(["guide", "report", "-p", str(report_dir)])
    assert "House (project selection)" in capsys.readouterr().out
    default_guide = guide_cmd.run(section="report")
    assert f"{catalog_layout.DEFAULT_TEMPLATE} (catalog default)" in default_guide and "Page slots: 4 figures" in default_guide


def test_report_guide_before_catalog_selection(monkeypatch, tmp_path):
    guide = guide_cmd.run(section="report")
    assert "## report.yaml" in guide and "Select a catalog" in guide
    with pytest.raises(ProjectError, match="the SpotUltra CLI is not set up"):
        guide_cmd.run(section="report", report_template="House")
    with pytest.raises(ProjectError, match="guide report --report-template"):
        guide_cmd.run(section="model", report_template="House")
    install_data_folder(tmp_path, monkeypatch)
    assert "Select a catalog" in guide_cmd.run(section="report")
    with pytest.raises(ProjectError, match="has no scaffold yet"):
        guide_cmd.run(section="report", report_template="House")


def test_set_writes_only_the_files_it_changes_and_moves_the_modified_time(at_catalog, monkeypatch):
    root = at_catalog
    folder = catalog_records.report_template_dir(root)
    before = _files(folder)
    monkeypatch.setattr(config, "now", lambda: "2030-01-02T03:04:05Z")
    result = report_template.run(
        "set",
        catalog_layout.DEFAULT_TEMPLATE,
        values=[
            "theme.colors.accent=#112233",
            "rules.limits.views=6",
            'theme.data_colors=["#112233", "#445566"]',
            "theme.fonts.text=10pt",
            "rules.labels.default=false",
        ],
    )
    assert result["changed"] == ["theme.data_colors", "theme.colors.accent", "theme.fonts.text", "rules.labels.default", "rules.limits.views"]
    assert result["files"] == ["theme.yaml", "rules.yaml"] and result["modified_utc"] == "2030-01-02T03:04:05Z"
    after = _files(folder)
    assert after["visuals"] == before["visuals"] and after["styles"] == before["styles"] and after["power-bi-theme"] == before["power-bi-theme"]
    theme, rules = yaml.safe_load(after["theme"]), yaml.safe_load(after["rules"])
    assert theme["colors"]["accent"] == "#112233" and theme["data_colors"] == ["#112233", "#445566"] and theme["fonts"]["text"] == "10pt"
    assert rules["limits"]["views"] == 6 and rules["labels"]["default"] is False
    assert after["layout"] == before["layout"]
    assert after["theme"].startswith("# theme.yaml, maintained by `spotultra report-template set`")
    assert _record(folder)["modified_utc"] == "2030-01-02T03:04:05Z"
    read = settings.report_template(catalog_roots.catalog_root())
    assert read["theme"]["colors"]["accent"] == "#112233" and read["rules"]["limits"]["views"] == 6
    monkeypatch.setattr(config, "now", lambda: "2031-01-01T00:00:00Z")
    unchanged = report_template.run("set", catalog_layout.DEFAULT_TEMPLATE, values=["rules.limits.views=6", "theme.colors.accent=#112233"])
    assert unchanged["changed"] == [] and unchanged["files"] == [] and _record(folder)["modified_utc"] == "2030-01-02T03:04:05Z"
    partly = report_template.run("set", catalog_layout.DEFAULT_TEMPLATE, values=["rules.limits.views=6", "rules.limits.strip_max=5"])
    assert partly["changed"] == ["rules.limits.strip_max"] and partly["files"] == ["rules.yaml"]


def test_set_refuses_a_bad_value_and_writes_nothing(at_catalog):
    root = at_catalog
    folder = catalog_records.report_template_dir(root)
    before, record = _files(folder), _record(folder)
    name = catalog_layout.DEFAULT_TEMPLATE
    with pytest.raises(SpecError, match=r"refused, nothing written:\n.*theme\.yaml: `colors\.accent` must be a colour") as e:
        report_template.run("set", name, values=["theme.colors.accent=blue", "rules.limits.views=6"])
    assert str(folder / "theme.yaml") in str(e.value)
    assert _files(folder) == before and _record(folder) == record
    with pytest.raises(SpecError, match=r"rules\.yaml: `limits\.nope` is not a key of `limits`"):
        report_template.run("set", name, values=["rules.limits.nope=1"])
    with pytest.raises(SpecError, match=r"styles\.yaml: `wording\.open_button` may use only:\n\{name\}"):
        report_template.run("set", name, values=["styles.wording.open_button=Open {page}"])
    with pytest.raises(SpecError, match="not a template file:\ncolours\na path starts with one of:\ntheme\nlayout\nvisuals\nrules\npower-bi-theme\nstyles"):
        report_template.run("set", name, values=["colours.accent=#112233"])
    for path in (
        "layout.fit.inner=.inf",
        "theme.fonts.card_value=.inf",
        "rules.grid_cost.min_columns=.nan",
        "layout.fit.units.currency_min_digits=.nan",
    ):
        with pytest.raises(SpecError, match="must be a number"):
            report_template.run("set", name, values=[path])
    with pytest.raises(ProjectError, match=r"a value is written <file>\.<path>=<value>"):
        report_template.run("set", name, values=["theme.colors.accent"])
    with pytest.raises(ProjectError, match=r"a value is written <file>\.<path>=<value>"):
        report_template.run("set", name, values=["theme=#112233"])
    with pytest.raises(ProjectError, match="not both and not neither"):
        report_template.run("set", name)
    with pytest.raises(ProjectError, match="not both and not neither"):
        report_template.run("set", name, values=["rules.limits.views=6"], file="x.yaml")
    with pytest.raises(ProjectError, match=r"theme\.colors is already set to a value by an earlier --value"):
        report_template.run("set", name, values=["theme.colors=#112233", "theme.colors.accent=#112233"])
    with pytest.raises(ProjectError, match=r"theme\.colors is already set by an earlier --value; give each path once"):
        report_template.run("set", name, values=["theme.colors.accent=#112233", 'theme.colors={ink: "#000000"}'])
    with pytest.raises(ProjectError, match=r"rules\.limits\.views is already set by an earlier --value"):
        report_template.run("set", name, values=["rules.limits.views=6", "rules.limits.views=7"])
    with pytest.raises(ProjectError, match="report-template set names the template: its id or name"):
        report_template.run("set", None, values=["rules.limits.views=6"])
    with pytest.raises(ProjectError, match="report-template default names the template"):
        report_template.run("default", "")
    assert _files(folder) == before and _record(folder) == record


def test_set_takes_a_file_of_values_and_merges_it_deep(at_catalog, tmp_path):
    values = tmp_path / "house.yaml"
    values.write_text(
        yaml.safe_dump(
            {
                "theme": {"name": "Halverson", "colors": {"accent": "#112233"}},
                "layout": {"fit": {"inner": 40}},
                "styles": {"wording": {"open_button": "See {name}"}},
            },
            sort_keys=False,
        )
    )
    result = report_template.run("set", catalog_layout.DEFAULT_TEMPLATE, file=str(values))
    assert result["changed"] == ["theme.name", "theme.colors.accent", "layout.fit.inner", "styles.wording.open_button"]
    assert result["files"] == ["theme.yaml", "layout.yaml", "styles.yaml"]
    read = settings.report_template(catalog_roots.catalog_root())
    assert read["theme"]["name"] == "Halverson" and read["layout"]["fit"]["inner"] == 40 and read["layout"]["fit"]["pt_px"] == 1.333
    assert read["styles"]["wording"]["open_button"] == "See {name}" and read["styles"]["wording"]["back_button"]
    values.write_text("- not a mapping\n")
    with pytest.raises(ProjectError, match="expected a mapping of template files"):
        report_template.run("set", catalog_layout.DEFAULT_TEMPLATE, file=str(values))
    values.write_text("theme: 1\n")
    with pytest.raises(SpecError, match=r"a template file holds a mapping; give a path into it, such as theme\.<key>=<value>:\ntheme"):
        report_template.run("set", catalog_layout.DEFAULT_TEMPLATE, file=str(values))
    values.write_bytes(b"\xff\xfe\x00theme")
    with pytest.raises(ProjectError, match="not readable as YAML"):
        report_template.run("set", catalog_layout.DEFAULT_TEMPLATE, file=str(values))
    values.write_text("theme: [\n")
    with pytest.raises(ProjectError, match="not readable as YAML"):
        report_template.run("set", catalog_layout.DEFAULT_TEMPLATE, file=str(values))
    with pytest.raises(ProjectError, match="not found"):
        report_template.run("set", catalog_layout.DEFAULT_TEMPLATE, file=str(tmp_path / "missing.yaml"))
    shipped = catalog_packaged.shipped_report_template()
    values.write_text(yaml.safe_dump({kind: shipped[kind] for kind in catalog_layout.TEMPLATE_FILES}))
    again = report_template.run("set", catalog_layout.DEFAULT_TEMPLATE, file=str(values))
    assert again["changed"] == ["theme.name", "theme.colors.accent", "layout.fit.inner", "styles.wording.open_button"] and again["files"] == [
        "theme.yaml",
        "layout.yaml",
        "styles.yaml",
    ]
    assert report_template.run("set", catalog_layout.DEFAULT_TEMPLATE, file=str(values)) == {**again, "changed": [], "files": []}


def test_a_value_that_yaml_cannot_read_is_text_so_slots_and_placeholders_need_no_quoting(at_catalog):
    name = catalog_layout.DEFAULT_TEMPLATE
    result = report_template.run(
        "set",
        name,
        values=[
            "power-bi-theme.foreground={{colors.ink}}",
            "rules.prior_year.name={measure} Prior Year (PY)",
            "styles.wording.open_button_label={name}",
            "theme.fonts.family='Segoe UI', wf_segoe-ui_normal, helvetica, arial, sans-serif",
            'rules.model.key_suffix=" Key"',
        ],
    )
    assert result["changed"] == ["rules.prior_year.name"] and result["files"] == ["rules.yaml"]
    read = settings.report_template(catalog_roots.catalog_root())
    assert read["power-bi-theme"]["foreground"] == "{{colors.ink}}" and read["rules"]["prior_year"]["name"] == "{measure} Prior Year (PY)"
    assert read["styles"]["wording"]["open_button_label"] == "{name}" and read["rules"]["model"]["key_suffix"] == " Key"
    with pytest.raises(SpecError, match=r"power-bi-theme\.yaml: foreground: slot \{\{colors\.nope\}\} names no theme value"):
        report_template.run("set", name, values=["power-bi-theme.foreground={{colors.nope}}"])


def test_scalar_values_are_read_as_yaml_and_what_yaml_cannot_read_is_text():
    assert template_assignments.scalar("#112233") == "#112233"
    assert template_assignments.scalar("40") == 40
    assert template_assignments.scalar("1.5") == 1.5
    assert template_assignments.scalar("true") is True
    assert template_assignments.scalar("9pt") == "9pt"
    assert template_assignments.scalar('"9"') == "9"
    assert template_assignments.scalar("[a, b]") == ["a", "b"]
    assert template_assignments.scalar("{mode: Basic}") == {"mode": "Basic"}
    assert template_assignments.scalar("{name}") == "{name}"
    assert template_assignments.scalar("{{colors.ink}}") == "{{colors.ink}}"
    assert template_assignments.scalar("{measure} Prior Year") == "{measure} Prior Year"
    assert template_assignments.scalar("[a") == "[a"
    assert template_assignments.scalar("null") is None
    assert template_assignments.scalar("") == ""


def test_default_switches_the_template_every_read_uses(at_catalog):
    root = at_catalog
    original = catalog_records.report_template_dir(root)
    made = report_template.run("new", None, name="House")
    report_template.run("set", "House", values=["rules.limits.views=3"])
    assert settings.report_template(catalog_roots.catalog_root())["rules"]["limits"]["views"] == 8
    switched = report_template.run("default", "house")
    assert switched == {"default": made["report_template"], "name": "House"}
    assert catalog_records.report_template_dir(root) != original and settings.report_template(catalog_roots.catalog_root())["rules"]["limits"]["views"] == 3
    assert json.loads(catalog_records.report_templates_index(root).read_text()) == {"default": made["report_template"]}
    report_template.run("default", catalog_layout.DEFAULT_TEMPLATE)
    assert catalog_records.report_template_dir(root) == original


def test_check_validates_one_or_every_template_and_names_the_problems(at_catalog):
    root = at_catalog
    made = report_template.run("new", None, name="Broken")
    folder = catalog_templates.locate_report_template(root, "Broken")
    checked = report_template.run("check", None)
    assert [(t["name"], t["ok"], t["problems"]) for t in checked] == [(catalog_layout.DEFAULT_TEMPLATE, True, []), ("Broken", True, [])]
    rules = yaml.safe_load((folder / "rules.yaml").read_text())
    del rules["limits"]["views"]
    (folder / "rules.yaml").write_text(yaml.safe_dump(rules))
    assert report_template.run("check", catalog_layout.DEFAULT_TEMPLATE)[0]["ok"] is True
    with pytest.raises(SpecError, match=rf"Broken \({made['report_template']}\): .*rules\.yaml: `limits\.views` is missing"):
        report_template.run("check", None)
    with pytest.raises(SpecError, match=r"`limits\.views` is missing"):
        report_template.run("check", "Broken")
    with pytest.raises(SpecError, match=r"`limits\.views` is missing"):
        report_template.run("set", "Broken", values=["rules.limits.strip_max=4"])
    (folder / "styles.yaml").unlink()
    with pytest.raises(SpecError, match=r"styles\.yaml is missing: the report template is incomplete"):
        report_template.run("check", "Broken")


def test_new_refuses_an_id_as_a_name_and_an_invalid_source_and_leaves_no_orphan(at_catalog):
    root = at_catalog
    default = catalog_records.report_template_dir(root)
    templates = default.parent
    with pytest.raises(ProjectError, match=f"'{default.name}' is an id, not a name"):
        report_template.run("new", None, name=default.name)
    with pytest.raises(ProjectError, match="is an id, not a name"):
        report_template.run("new", None, name=str(uuid.uuid4()).upper())
    made = report_template.run("new", None, name="Broken")
    folder = templates / made["report_template"]
    (folder / "styles.yaml").unlink()
    before = sorted(p.name for p in templates.iterdir())
    with pytest.raises(ProjectError, match=r"styles\.yaml is missing: the report template is incomplete"):
        report_template.run("new", None, name="Child", source="Broken")
    assert sorted(p.name for p in templates.iterdir()) == before
    (folder / "styles.yaml").write_text((default / "styles.yaml").read_text())
    rules = yaml.safe_load((folder / "rules.yaml").read_text())
    rules["limits"]["views"] = 0
    (folder / "rules.yaml").write_text(yaml.safe_dump(rules))
    with pytest.raises(
        SpecError, match=rf"Broken \({folder.name}\) cannot be copied until it is valid:\n.*rules\.yaml: `limits\.views` must be a whole number"
    ):
        report_template.run("new", None, name="Child", source="Broken", default=True)
    assert sorted(p.name for p in templates.iterdir()) == before and catalog_records.report_template_dir(root) == default


def test_a_forced_init_rewrites_the_shipped_template_by_name_and_keeps_the_user_default(at_catalog, tmp_path):
    root = at_catalog
    shipped = catalog_records.report_template_dir(root)
    made = report_template.run("new", None, name="House", default=True)
    house = shipped.parent / made["report_template"]
    report_template.run("set", "House", values=["theme.colors.ink=#000000"])
    report_template.run("set", catalog_layout.DEFAULT_TEMPLATE, values=["theme.colors.ink=#000001"])
    created = _record(shipped)["created_utc"]
    catalog_install.create(force=True)
    listed = report_template.run(None, None)
    assert [(t["name"], t["default"], t["report_template"]) for t in listed] == [
        ("House", True, house.name),
        (catalog_layout.DEFAULT_TEMPLATE, False, shipped.name),
    ]
    assert settings.report_template(catalog_roots.catalog_root())["theme"]["colors"]["ink"] == "#000000"
    assert yaml.safe_load((shipped / "theme.yaml").read_text())["colors"]["ink"] == "#111318"
    assert _record(shipped)["created_utc"] == created
    (shipped / catalog_layout.TEMPLATE_RECORD).unlink()
    catalog_install.create(force=True)
    listed = report_template.run(None, None)
    assert [(t["name"], t["default"]) for t in listed] == [("House", True), (catalog_layout.DEFAULT_TEMPLATE, False)] and listed[1][
        "report_template"
    ] != shipped.name
    catalog_records.report_templates_index(root).write_text('{"default": "gone"}\n')
    catalog_install.create(force=True)
    assert catalog_records.report_template_dir(root).name == listed[1]["report_template"]


def test_the_record_is_checked_when_read(at_catalog):
    root = at_catalog
    folder = catalog_records.report_template_dir(root)
    (folder / catalog_layout.TEMPLATE_RECORD).write_text(json.dumps({"report_template": "other", "name": "x"}))
    with pytest.raises(ProjectError, match=f"expected a record with `report_template` {folder.name} and a `name`"):
        catalog_records.report_templates(root)
    (folder / catalog_layout.TEMPLATE_RECORD).write_text("{")
    with pytest.raises(ProjectError, match="unreadable report template record"):
        catalog_records.report_templates(root)


def test_cli_parses_report_template_commands():
    parser = cli_parser.build()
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


@pytest.mark.parametrize("action", ["new", "set"])
def test_failed_promotion_keeps_published_template_and_can_be_retried(at_catalog, monkeypatch, action):
    original = catalog_records.report_template_dir(at_catalog)
    source = {
        "size": (512, 320),
        "regions": {"title": [(5, 5, 90, 30)]},
        "example": "reviewed",
        "palette": [],
        "text_runs": {},
        "navigation": None,
        "colour": "#224466",
        "background": "reviewed.png",
        "assets": {"reviewed.png": b"reviewed bytes"},
    }
    monkeypatch.setattr(report_template.example_arrangement, "arrangement", lambda root, reference: source)
    args = (action, None) if action == "new" else (action, original.name)
    opts = {"name": "Review", "default": True} if action == "new" else {}
    before = {path.relative_to(original): path.read_bytes() for path in original.rglob("*") if path.is_file()}
    write = settings.write_values

    def fail_after_validating(*args, **kwargs):
        write(*args, **kwargs)
        assert catalog_records.report_templates(at_catalog) == initial
        raise OSError("injected write failure")

    initial = catalog_records.report_templates(at_catalog)
    with monkeypatch.context() as failure:
        failure.setattr(settings, "write_values", fail_after_validating)
        with pytest.raises(OSError, match="injected write failure"):
            report_template.run(*args, staged="reviewed", **opts)
    assert catalog_records.report_templates(at_catalog) == initial
    assert catalog_records.report_template_dir(at_catalog) == original
    assert {path.relative_to(original): path.read_bytes() for path in original.rglob("*") if path.is_file()} == before
    made = report_template.run(*args, staged="reviewed", **opts)
    published = catalog_templates.locate_report_template(at_catalog, made["report_template"])
    assert (published / catalog_layout.ASSETS_DIR / "reviewed.png").read_bytes() == b"reviewed bytes"
    assert catalog_records.report_template_dir(at_catalog) == published


def test_default_index_failure_rolls_back_new_template(at_catalog, monkeypatch):
    def fail(*args):
        raise OSError("injected default selection failure")

    previous = catalog_records.report_templates(at_catalog)
    with monkeypatch.context() as failure:
        failure.setattr(catalog_templates, "set_default_report_template", fail)
        with pytest.raises(OSError, match="injected default selection failure"):
            report_template.run("new", None, name="Review", default=True)
    assert catalog_records.report_templates(at_catalog) == previous
    assert report_template.run("new", None, name="Review", default=True)["default"]


def test_two_concurrent_creations_reserve_the_name_once(at_catalog):
    def create():
        try:
            return report_template.run("new", None, name="Same name")["report_template"]
        except ProjectError as error:
            assert "already called" in str(error)
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        attempts = [pool.submit(create) for _ in range(2)]
        created = [attempt.result() for attempt in attempts]
    assert sum(value is not None for value in created) == 1
    assert [item["report_template"] for item in catalog_records.report_templates(at_catalog) if item["name"] == "Same name"] == [
        value for value in created if value
    ]


def test_template_lookup_recovers_interrupted_publication_and_default_selection(at_catalog):
    previous = catalog_records.report_template_dir(at_catalog)
    made = report_template.run("new", None, name="Reviewed")
    folder = catalog_templates.locate_report_template(at_catalog, made["report_template"])
    index = catalog_records.report_templates_index(at_catalog)
    index.write_text(json.dumps({"default": previous.name, "pending_default": folder.name}))
    backup = folder.parent / f".{folder.name}.previous"
    journal = folder.parent / f".{folder.name}.pending"
    journal.write_bytes(folder.name.encode())
    folder.rename(backup)
    listed = report_template.run(None, None)
    assert listed[0]["report_template"] == folder.name and listed[0]["default"]
    assert json.loads(index.read_text()) == {"default": folder.name}
    assert folder.is_dir() and not backup.exists() and not journal.exists()


def test_new_template_copies_only_managed_contents(at_catalog):
    source = catalog_records.report_template_dir(at_catalog)
    (source / "notes.txt").write_text("private working notes")
    (source / ".ignored").symlink_to(source / "notes.txt")
    made = report_template.run("new", None, name="Reviewed")
    folder = catalog_templates.locate_report_template(at_catalog, made["report_template"])
    assert not (folder / "notes.txt").exists()
    assert not (folder / ".ignored").is_symlink()
