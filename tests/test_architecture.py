import ast
import re
import tokenize
from io import StringIO
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1] / "src" / "spotultra"
COMMANDS_MAY = {
    "config",
    "errors",
    "exchange",
    "core.library",
    "core.catalog",
    "core.visual_vocabulary",
    "core.storage",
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
}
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
    "core.visual_vocabulary": {"errors", "core.catalog"},
    "core.catalog": {"config", "errors", "core.storage"},
    "core.storage": {"errors"},
    "core.design": {"errors"},
    "core.raw": {"errors"},
    "core.extracted": {"errors", "core.raw", "core.specyaml"},
    "core.datasource": {"errors", "core.catalog", "core.raw", "core.extracted"},
    "core.connection": {"errors", "core.catalog", "core.raw"},
    "core.naming": {"errors", "core.catalog"},
    "core.settings": {"errors", "core.catalog", "core.report"},
    "core.requirement": {"errors", "core.catalog", "core.specyaml", "core.raw", "core.datasource", "core.extracted"},
    "core.project": {"errors", "core.library", "core.mcode"},
    "core.model": {"errors", "core.dax", "core.specyaml", "core.mcode", "core.storage"},
    "core.report": {"errors", "core.dax", "core.model", "core.specyaml", "core.storage"},
    "core.discovery": {"core.library", "core.dax", "core.model", "core.project", "core.mcode"},
    "exchange": {"config", "errors", "core.catalog", "core.project", "core.pbip", "core.storage"},
    "commands.shared": COMMANDS_MAY,
    "commands.requirements": COMMANDS_MAY,
    "commands.operate": COMMANDS_MAY | {"commands.shared"},
    "commands.develop": COMMANDS_MAY | {"commands.shared", "commands.operate"},
    "commands.sources": COMMANDS_MAY | {"commands.shared", "commands.develop"},
    "commands.setup": COMMANDS_MAY | {"commands.shared", "commands.sources"},
    "commands.design.example": COMMANDS_MAY,
    "commands.design.templates": COMMANDS_MAY | {"commands.shared", "commands.design.example"},
    "commands.design.visuals": COMMANDS_MAY | {"commands.design.example", "commands.design.templates"},
    "cli": {
        "errors",
        "help",
        "commands.shared",
        "commands.requirements",
        "commands.operate",
        "commands.develop",
        "commands.sources",
        "commands.setup",
        "commands.design.example",
        "commands.design.templates",
        "commands.design.visuals",
    },
}
FORMAT_IDENTIFIERS = {
    "https://developer.microsoft.com/json-schemas/fabric/item/report/definition",
    "00000000-0000-0000-0000-000000000000",
}


def _unit(parts: list[str]) -> str:
    if parts[0] == "core" and len(parts) > 1:
        return ".".join(parts[:2])
    if parts[0] == "commands" and len(parts) > 1:
        return ".".join(parts[:3] if parts[1] == "design" else parts[:2])
    return parts[0]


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
        if isinstance(node, ast.Import):
            found |= {_unit(alias.name.split(".")[1:]) for alias in node.names if alias.name.startswith("spotultra.")}
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = package[: len(package) - (node.level - 1)] + (node.module.split(".") if node.module else [])
            elif node.module and (node.module == "spotultra" or node.module.startswith("spotultra.")):
                base = node.module.split(".")[1:]
            else:
                continue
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


def test_command_units_form_a_hierarchy_without_cycles():
    graph = {unit: {other for other in allowed if other.startswith("commands.")} for unit, allowed in DEPENDS_ON.items() if unit.startswith("commands.")}
    settled: set[str] = set()
    while len(settled) < len(graph):
        ready = {unit for unit, needs in graph.items() if unit not in settled and needs <= settled}
        assert ready, sorted(set(graph) - settled)
        settled |= ready


def test_command_folders_hold_only_packages_and_initializers_are_empty():
    commands = PACKAGE / "commands"
    assert [path.name for path in commands.glob("*.py")] == ["__init__.py"]
    assert [path.name for path in (commands / "design").glob("*.py")] == ["__init__.py"]
    for path in [*commands.rglob("__init__.py"), PACKAGE / "cli" / "__init__.py"]:
        assert not path.read_text().strip(), path


def test_cli_registry_follows_the_capability_categories():
    from spotultra.cli import registry
    from spotultra.commands.setup import capabilities

    assert list(registry.CATEGORIES) == capabilities.names()
    for category, modules in registry.CATEGORIES.items():
        for module in modules:
            assert module.__name__.split(".")[2] == category, module.__name__
            assert callable(module.register) and callable(module.invoke), module.__name__


def test_no_comments_or_docstrings():
    offenders = []
    for path in PACKAGE.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and ast.get_docstring(node):
                offenders.append(f"{path.name}: docstring")
        offenders += [
            f"{path.name}:{token.start[0]}: {token.string[:40]}"
            for token in tokenize.generate_tokens(StringIO(path.read_text()).readline)
            if token.type == tokenize.COMMENT
        ]
    assert not offenders, offenders


def test_no_ids_or_service_urls_in_code():
    pattern = re.compile(r"(?:https?|powerbi)://[^\s\"'{]+|[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
    found = []
    for path in PACKAGE.rglob("*.py"):
        found += [f"{path.name}: {m}" for m in pattern.findall(path.read_text()) if m not in FORMAT_IDENTIFIERS]
    assert not found, found
