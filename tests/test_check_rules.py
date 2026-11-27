import ast
import re
import string
from pathlib import Path

import yaml
from catalog_test_support import MODEL_PROJECT, WORKSPACE

from spotultra import config, datafiles
from spotultra.commands.develop import guide
from spotultra.commands.shared.session import opening
from spotultra.core import check_rules
from spotultra.core.catalog import records as catalog_records
from spotultra.core.model.parsing import terms
from spotultra.errors import SpecError

PACKAGE = Path(__file__).resolve().parents[1] / "src" / "spotultra"
ENTRY = PACKAGE / "commands" / "develop" / "check.py"
SPEC = config.data(*datafiles.CHECK_RULES)
LIST_CHARS = {"model": 1450, "report": 700, "checks": 40}
USES = re.compile(r"datafiles\.(MESSAGES_\w+)\)(?:\[\"(\w+)\"\])?")


def _module(parts: list[str]) -> Path | None:
    path = PACKAGE.joinpath(*parts)
    return next((p for p in (path.with_suffix(".py"), path / "__init__.py") if p.is_file()), None)


def _imports(path: Path) -> set[Path]:
    package = list(path.relative_to(PACKAGE).parts[:-1])
    found = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.ImportFrom) and (node.level or (node.module or "").startswith("spotultra")):
            given = (node.module or "").split(".")
            base = [p for p in (package[: len(package) - node.level + 1] + given if node.level else given[1:]) if p]
            found |= {m for alias in node.names if (m := _module([*base, alias.name]) or _module(base))}
        elif isinstance(node, ast.Import):
            found |= {m for alias in node.names if alias.name.startswith("spotultra.") and (m := _module(alias.name.split(".")[1:]))}
    return found


def _reached() -> set[Path]:
    seen, todo = set(), [ENTRY]
    while todo:
        path = todo.pop()
        if path not in seen:
            seen.add(path)
            todo += _imports(path) - seen
    return seen


def _groups() -> list[str]:
    return list(SPEC["shown"])


def _text(rule) -> str:
    return rule[SPEC["rule"]] if isinstance(rule, dict) else rule


def _project(project_dir):
    (project_dir / "spotultra.yaml").write_text(
        f"project: {MODEL_PROJECT}\nname: Shop\nworkspace: {WORKSPACE}\nsource: {{template: adls-csv, params: {{SourceUrl: u}}}}\n"
    )
    return opening.open_project(project_dir)


def _values(project) -> dict:
    _, template, layout = guide._template(project, None)
    return {"layout": layout, "rules": template["rules"], "core_limits": config.data(*datafiles.EXCHANGE_LAYOUT)["core_limits"], "modes": terms.mode_lists()}


def test_every_check_message_has_a_statement_or_a_reason():
    assert check_rules.uncovered() == []
    assert check_rules.stale() == []
    assert check_rules.doubled() == []
    assert check_rules.unknown_reasons() == []
    assert check_rules.dangling() == []


def test_every_message_file_and_section_the_check_code_reaches_is_in_scope():
    files = {name: getattr(datafiles, name) for name in dir(datafiles) if name.startswith("MESSAGES_")}
    scoped = dict(check_rules.scoped())
    reached = _reached()
    assert len(reached) > 1
    missing = []
    for path in reached:
        for name, section in USES.findall(path.read_text()):
            sections = scoped.get(files[name], ())
            if sections == () or (sections is not None and section not in sections):
                missing.append(f"{path.relative_to(PACKAGE)}: {name} {section}")
    assert missing == []


def test_statements_fill_their_limits_from_the_template_check_reads(project_dir, catalog_root):
    project = _project(project_dir)
    folder = catalog_records.report_template_dir(catalog_root)
    for group in _groups():
        for rule in check_rules.statements(group):
            for _, field, _, _ in string.Formatter().parse(_text(rule)):
                if not field:
                    continue
                namespace, *path = re.findall(r"\w+", field)
                file = folder / f"{namespace}.yaml"
                if not file.is_file():
                    continue
                original = file.read_text()
                held = yaml.safe_load(original)
                node = held
                for part in path[:-1]:
                    node = node[part]
                given = node[path[-1]]
                changed = given + 1 if isinstance(given, int | float) else f"{given}Changed"
                try:
                    text, shown = _rendered(file, held, node, path[-1], changed, group, project, given)
                    assert shown in text, field
                finally:
                    file.write_text(original)


def _rendered(file, held, node, key, changed, group, project, given) -> tuple[str, str]:
    node[key] = changed
    file.write_text(yaml.safe_dump(held, sort_keys=False))
    try:
        return guide.rules_section(group, project), str(changed)
    except SpecError as e:
        allowed = [line.strip() for line in str(e).splitlines()[1:] if line.strip() and line.strip() != str(given)]
        assert allowed, e
        return _rendered(file, held, node, key, allowed[0], group, project, given)


def test_a_conditional_statement_follows_its_condition(project_dir, catalog_root):
    project = _project(project_dir)
    folder = catalog_records.report_template_dir(catalog_root)
    conditional = [(g, r) for g in _groups() for r in check_rules.statements(g) if isinstance(r, dict) and r.get(SPEC["when"])]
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


def test_each_list_is_printed_once_and_reprinted_without_tenant_work(project_dir):
    project = _project(project_dir)
    for leaf in {*SPEC["leaves"], *SPEC["pointers"]}:
        section = guide.section_name(leaf)
        text = guide.leaf(section, project)
        reprinted = guide.run(str(project_dir), section, rules=True)
        assert reprinted.count(SPEC["heading"]) == len(check_rules.shown_by(leaf)) and reprinted
        if leaf in SPEC["pointers"]:
            assert check_rules.pointer(section) in text and SPEC["heading"] not in text
            assert guide.leaf(section, project, rules=True).count(SPEC["heading"]) == 1
        else:
            assert text.count(SPEC["heading"]) == len(check_rules.groups(leaf))


def test_each_list_stays_within_its_size(project_dir):
    project = _project(project_dir)
    sizes = {group: len(guide.rules_section(group, project)) for group in _groups()}
    assert all(sizes[group] <= LIST_CHARS[group] for group in _groups()), sizes
