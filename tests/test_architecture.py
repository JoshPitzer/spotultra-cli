import ast
import re
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1] / "src" / "spotultra"
DEPENDS_ON = {
    "errors": set(),
    "config": {"errors"},
    "help": {"config", "errors"},
    "core.dax": {"errors"},
    "core.pbip": set(),
    "core.specyaml": {"errors"},
    "core.mcode": {"errors"},
    "core.checks": {"errors", "core.specyaml", "core.dax"},
    "core.connections": set(),
    "core.library": {"config", "errors"},
    "core.catalog": {"config", "errors"},
    "core.design": {"errors"},
    "core.raw": {"errors"},
    "core.extracted": {"errors", "core.raw", "core.specyaml"},
    "core.datasource": {"errors", "core.catalog", "core.raw", "core.extracted"},
    "core.connection": {"errors", "core.catalog", "core.raw"},
    "core.naming": {"errors", "core.catalog"},
    "core.settings": {"errors", "core.catalog", "core.report"},
    "core.requirement": {"errors", "core.catalog", "core.specyaml", "core.raw", "core.datasource", "core.extracted"},
    "core.project": {"errors", "core.library", "core.mcode"},
    "core.model": {"errors", "core.dax", "core.specyaml", "core.mcode"},
    "core.report": {"errors", "core.dax", "core.model", "core.specyaml"},
    "core.discovery": {"core.library", "core.dax", "core.model", "core.project", "core.mcode"},
    "core.summary": set(),
    "service": {"config", "errors"},
    "commands": {
        "config",
        "errors",
        "service",
        "core.library",
        "core.catalog",
        "core.design",
        "core.raw",
        "core.extracted",
        "core.datasource",
        "core.connection",
        "core.naming",
        "core.settings",
        "core.requirement",
        "core.project",
        "core.dax",
        "core.mcode",
        "core.pbip",
        "core.checks",
        "core.specyaml",
        "core.connections",
        "core.model",
        "core.report",
        "core.discovery",
        "core.summary",
    },
    "cli": {"errors", "commands", "help"},
}
FORMAT_IDENTIFIERS = {"https://developer.microsoft.com/json-schemas/fabric/item/report/definition", "00000000-0000-0000-0000-000000000000"}


def _unit(parts: list[str]) -> str:
    return ".".join(parts[:2]) if parts[0] == "core" and len(parts) > 1 else parts[0]


def _modules():
    for path in sorted(PACKAGE.rglob("*.py")):
        parts = list(path.relative_to(PACKAGE).with_suffix("").parts)
        if parts[-1] in ("__init__", "__main__"):
            continue
        yield path, parts


def _imported_units(path: Path, parts: list[str]) -> set[str]:
    package = parts[:-1]
    found = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.ImportFrom) and node.level:
            base = package[: len(package) - (node.level - 1)] + (node.module.split(".") if node.module else [])
            targets = [[*base, a.name] for a in node.names] if PACKAGE.joinpath(*base).is_dir() else [base]
            found |= {_unit(t) for t in targets if t}
    return found


def test_every_module_is_assigned_to_a_unit():
    assert {_unit(parts) for _, parts in _modules()} <= set(DEPENDS_ON)


def test_units_depend_only_on_declared_units():
    violations = []
    for path, parts in _modules():
        unit = _unit(parts)
        extra = _imported_units(path, parts) - DEPENDS_ON[unit] - {unit}
        if extra:
            violations.append(f"{path.relative_to(PACKAGE)} ({unit}) imports {sorted(extra)}")
    assert not violations, violations


def test_no_comments_or_docstrings():
    offenders = []
    for path in PACKAGE.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, (ast.Module, ast.FunctionDef, ast.ClassDef)) and ast.get_docstring(node):
                offenders.append(f"{path.name}: docstring")
        offenders += [f"{path.name}: {line.strip()[:40]}" for line in path.read_text().splitlines() if line.lstrip().startswith("#")]
    assert not offenders, offenders


def test_no_ids_or_service_urls_in_code():
    pattern = re.compile(r"(?:https?|powerbi)://[^\s\"'{]+|[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
    found = []
    for path in PACKAGE.rglob("*.py"):
        found += [f"{path.name}: {m}" for m in pattern.findall(path.read_text()) if m not in FORMAT_IDENTIFIERS]
    assert not found, found
