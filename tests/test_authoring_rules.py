import re
import string
from pathlib import Path

import yaml
from conftest import MODEL_PROJECT, WORKSPACE

from spotultra import config, datafiles
from spotultra.commands.develop import check, guide
from spotultra.commands.shared.publish import loading
from spotultra.commands.shared.session import opening
from spotultra.core import authoring
from spotultra.core.catalog import records as catalog_records

PACKAGE = Path(__file__).resolve().parents[1] / "src" / "spotultra"
CHECKED = ["core/model", "core/report", "core/dax.py", "core/checks.py", "core/specyaml.py", "commands/develop/check.py"]
SPEC = config.data(*datafiles.AUTHORING_RULES)
LIST_CHARS = {"model": 1100, "report": 700, "checks": 60}


def _groups() -> list[str]:
    return list(SPEC["shown"])


def _rules(group: str) -> list:
    return [rule for held in authoring.statements(group).values() for rule in held]


def _text(rule) -> str:
    return rule[SPEC["rule"]] if isinstance(rule, dict) else rule


def test_every_check_message_has_a_statement_or_a_reason():
    assert authoring.uncovered() == []
    assert authoring.stale() == []
    assert authoring.doubled() == []
    assert authoring.unknown_reasons() == []


def test_every_message_file_and_section_the_check_code_reads_is_in_scope():
    scoped = {entry["file"]: entry.get("sections") for entry in SPEC["scope"]}
    used = re.compile(r"datafiles\.(MESSAGES_\w+)\)(?:\[\"(\w+)\"\])?")
    paths = [p for part in CHECKED for p in ([PACKAGE / part] if part.endswith(".py") else sorted((PACKAGE / part).rglob("*.py")))]
    missing = []
    for path in paths:
        for name, section in used.findall(path.read_text()):
            if name not in scoped or (scoped[name] is not None and section not in scoped[name]):
                missing.append(f"{path.relative_to(PACKAGE)}: {name} {section}")
    assert missing == []


def test_statements_fill_their_limits_from_the_template_check_reads(project_dir, catalog_root):
    _settings(project_dir)
    project = opening.open_project(project_dir)
    folder = catalog_records.report_template_dir(catalog_root)
    for group in _groups():
        for rule in _rules(group):
            for _, field, _, _ in string.Formatter().parse(_text(rule)):
                if not field:
                    continue
                namespace, *path = re.findall(r"\w+", field)
                if namespace == "core_limits":
                    continue
                file = folder / f"{namespace}.yaml"
                held = yaml.safe_load(file.read_text())
                node = held
                for part in path[:-1]:
                    node = node[part]
                bumped = node[path[-1]] + 1 if isinstance(node[path[-1]], int | float) else f"{node[path[-1]]}Changed"
                node[path[-1]] = bumped
                original = file.read_text()
                file.write_text(yaml.safe_dump(held, sort_keys=False))
                try:
                    assert str(bumped) in guide.rules_section(group, project), field
                finally:
                    file.write_text(original)


def test_a_conditional_statement_follows_its_condition(project_dir, catalog_root):
    _settings(project_dir)
    project = opening.open_project(project_dir)
    folder = catalog_records.report_template_dir(catalog_root)
    conditional = [(group, rule) for group in _groups() for rule in _rules(group) if isinstance(rule, dict) and rule.get(SPEC["when"])]
    assert conditional
    for group, rule in conditional:
        shown = _text(rule).format(**_values(project))
        namespace, *path = rule[SPEC["when"]]
        file = folder / f"{namespace}.yaml"
        original = file.read_text()
        held = yaml.safe_load(original)
        node = held
        for part in path[:-1]:
            node = node[part]
        for value in (True, False):
            node[path[-1]] = value
            file.write_text(yaml.safe_dump(held, sort_keys=False))
            try:
                assert (shown in guide.rules_section(group, project)) is value
            finally:
                file.write_text(original)


def test_each_list_is_printed_once_and_the_guide_points_to_it(project_dir):
    _settings(project_dir)
    project = opening.open_project(project_dir)
    for leaf, groups in SPEC["leaves"].items():
        text = guide.leaf(guide.section_name(leaf), project)
        assert text.count(SPEC["heading"]) == len(groups)
    for leaf, command in SPEC["pointers"].items():
        pointed = guide.leaf(guide.section_name(leaf), project)
        printed = guide.leaf(guide.section_name(leaf), project, rules=True)
        assert SPEC["pointer"].format(command=command) in pointed and SPEC["heading"] not in pointed
        assert printed.count(SPEC["heading"]) == 1 and SPEC["pointer"].format(command=command) not in printed


def test_each_list_stays_within_its_size(project_dir):
    _settings(project_dir)
    project = opening.open_project(project_dir)
    assert {group: len(guide.rules_section(group, project)) <= LIST_CHARS[group] for group in _groups()} == dict.fromkeys(_groups(), True)


def test_a_measure_reading_a_column_outside_every_function_is_refused(project_dir):
    _settings(project_dir)
    project = opening.open_project(project_dir)
    model, _, _, _ = loading.parse_model(project)
    table = next(t for t in model.tables if t.columns and not t.hidden)
    column = table.columns[0]
    reference = config.data(*datafiles.LANGUAGES_DAX)["references"]["member"].format(table=f"'{table.name}'", column=column.name)
    for expr, refused in ((reference, True), (f"COUNTROWS(FILTER('{table.name}', {reference} <> BLANK()))", False)):
        errors, warnings = [], []
        check._resolve(model, "", "", expr, errors, warnings, False)
        assert bool(errors) is refused, expr
        errors = []
        check._resolve(model, "", "", expr, errors, warnings, True)
        assert not errors


def _values(project) -> dict:
    _, template, layout = guide._template(project, None)
    return {"layout": layout, "rules": template["rules"], "core_limits": config.data(*datafiles.EXCHANGE_LAYOUT)["core_limits"]}


def _settings(project_dir):
    (project_dir / "spotultra.yaml").write_text(
        f"project: {MODEL_PROJECT}\nname: Shop\nworkspace: {WORKSPACE}\nsource: {{template: adls-csv, params: {{SourceUrl: u}}}}\n"
    )
