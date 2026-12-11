import ast
import re
import tokenize
from fnmatch import fnmatchcase
from io import StringIO
from pathlib import Path

from text_test_support import read_utf8

SOURCE = Path(__file__).resolve().parents[1] / "src"
PACKAGE = SOURCE / "spotultra"
ADAPTERS = SOURCE / "spotultra_source_adapters"
ADAPTER_RUNTIME = f"{ADAPTERS.name}.runtime"
PACKAGE_DATA = PACKAGE / "data"
COMMANDS_MAY = {
    "config",
    "datafiles",
    "yamltext",
    "textfiles",
    "errors",
    "exchange",
    "core.library",
    "core.check_rules",
    "core.catalog",
    "core.visual_vocabulary",
    "core.storage",
    "core.design",
    "core.raw",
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
    "core.profiling",
    "core.kit",
}
DEPENDS_ON = {
    ADAPTERS.name: set(),
    ADAPTER_RUNTIME: set(),
    f"{ADAPTERS.name}.bindings": {"profiling_resources"},
    f"{ADAPTERS.name}.drivers": set(),
    "errors": set(),
    "datafiles": set(),
    "profiling_resources": {"datafiles"},
    "textfiles": set(),
    "yamltext": {"textfiles"},
    "config": {"datafiles", "errors", "textfiles", "yamltext"},
    "help": {"config", "datafiles", "errors", "yamltext"},
    "core.dax": {"config", "datafiles", "errors"},
    "core.pbip": {"config", "datafiles", "core.storage"},
    "core.specyaml": {"config", "datafiles", "errors", "textfiles"},
    "core.mcode": {"config", "datafiles", "errors"},
    "core.checks": {"config", "datafiles", "errors", "core.specyaml", "core.dax"},
    "core.connections": {"config", "datafiles"},
    "core.library": {"config", "datafiles", "errors", "yamltext"},
    "core.check_rules": {"config", "datafiles"},
    "core.visual_vocabulary": {"config", "datafiles", "errors", "yamltext", "core.catalog"},
    "core.catalog": {"config", "datafiles", "errors", "profiling_resources", "textfiles", "yamltext", "core.storage"},
    "core.storage": {"config", "datafiles", "errors", "textfiles"},
    "core.profiling": {"config", "datafiles", "errors", "core.catalog", "core.storage", ADAPTER_RUNTIME},
    "core.kit": {"config", "datafiles", "errors", "core.library", ADAPTER_RUNTIME},
    "core.design": {"config", "datafiles", "errors"},
    "core.raw": {"config", "datafiles", "errors", "core.storage"},
    "core.datasource": {"config", "datafiles", "errors", "core.catalog", "core.raw"},
    "core.connection": {"config", "datafiles", "errors", "core.catalog", "core.raw"},
    "core.naming": {"config", "datafiles", "errors"},
    "core.settings": {"config", "datafiles", "errors", "textfiles", "yamltext", "core.catalog", "core.report"},
    "core.requirement": {"config", "datafiles", "errors", "core.catalog", "core.raw", "core.datasource"},
    "core.project": {"config", "datafiles", "errors", "textfiles", "yamltext", "core.library", "core.mcode"},
    "core.model": {"config", "datafiles", "errors", "textfiles", "core.dax", "core.specyaml", "core.mcode", "core.pbip", "core.storage"},
    "core.report": {"config", "datafiles", "errors", "textfiles", "core.dax", "core.model", "core.specyaml", "core.pbip", "core.storage"},
    "core.discovery": {"config", "datafiles", "core.library", "core.dax", "core.model", "core.project", "core.mcode"},
    "exchange": {"config", "datafiles", "errors", "textfiles", "core.catalog", "core.project", "core.pbip", "core.storage"},
    "commands.shared": COMMANDS_MAY,
    "commands.requirements": COMMANDS_MAY,
    "commands.operate": COMMANDS_MAY | {"commands.shared"},
    "commands.develop": COMMANDS_MAY | {"commands.shared", "commands.operate"},
    "commands.sources": COMMANDS_MAY | {"commands.shared", "commands.develop", ADAPTER_RUNTIME},
    "commands.setup": COMMANDS_MAY | {"commands.shared", "commands.sources", "__version__"},
    "commands.design.example": COMMANDS_MAY,
    "commands.design.templates": COMMANDS_MAY | {"commands.shared", "commands.design.example"},
    "commands.design.visuals": COMMANDS_MAY | {"commands.design.example", "commands.design.templates"},
    "cli": {
        "config",
        "datafiles",
        "errors",
        "help",
        "textfiles",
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
SHIPPED_DATA_ONLY = {unit for unit in DEPENDS_ON if unit.startswith("core.") and unit not in ("core.catalog", "core.library")} | {"cli"}
SHIPPED_DATA_READERS = {"data", "listed", "now", "stamp", "parse"}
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
        if PACKAGE_DATA in path.parents:
            continue
        parts = list(path.relative_to(PACKAGE).with_suffix("").parts)
        if parts[-1] in ("__init__", "__main__"):
            continue
        yield path, parts


def _first_party_modules():
    for path, parts in _modules():
        yield path, [PACKAGE.name, *parts]
    for path in sorted(ADAPTERS.rglob("*.py")):
        yield path, list(path.relative_to(SOURCE).with_suffix("").parts)


def _first_party_unit(parts: list[str]) -> str:
    package, *module = parts
    if package == PACKAGE.name:
        return _unit(module) if module else package
    if not module or module == ["__init__"]:
        return package
    return ".".join(parts[:2])


def _imported_units(path: Path, parts: list[str]) -> set[str]:
    first_party = {PACKAGE.name, ADAPTERS.name}
    found = set()
    for node in ast.walk(ast.parse(read_utf8(path))):
        if isinstance(node, ast.Import):
            for alias in node.names:
                target = alias.name.split(".")
                if target[0] in first_party:
                    found.add(_first_party_unit(target))
        elif isinstance(node, ast.ImportFrom):
            base = parts[:-node.level] if node.level else []
            if node.module:
                base += node.module.split(".")
            if not base or base[0] not in first_party:
                continue
            targets = [[*base, alias.name] for alias in node.names] if SOURCE.joinpath(*base).is_dir() else [base]
            found.update(_first_party_unit(target) for target in targets)
    return found


def test_import_table_documents_every_governed_unit():
    architecture = read_utf8(PACKAGE.parents[1] / "docs" / "internals" / "architecture.md")
    table = architecture.split("| Unit | May import |", 1)[1].split("\n\n", 1)[0]
    assert set(re.findall(r"^\| `([^`]+)` \|", table, re.MULTILINE)) == set(DEPENDS_ON)


def _test_import_violations(folder, patterns, ignored):
    files = [
        path for path in folder.rglob("*.py") if not any(fnmatchcase(part, pattern) for part in path.relative_to(folder).parts[:-1] for pattern in ignored)
    ]
    forbidden = set()
    for path in files:
        if path.name != "conftest.py" and not any(path.match(pattern) for pattern in patterns):
            continue
        root = path.parent
        while (root / "__init__.py").is_file():
            root = root.parent
        for base in (folder, folder.parent, root):
            forbidden.add(".".join(path.relative_to(base).with_suffix("").parts))

    violations = []
    for path in files:
        for node in ast.walk(ast.parse(read_utf8(path))):
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                prefix = node.module or ""
                if node.level:
                    parent = path.parents[node.level - 1]
                    if not parent.is_relative_to(folder):
                        continue
                    prefix = ".".join((*parent.relative_to(folder.parent).parts, *([prefix] if prefix else [])))
                modules = [prefix, *(f"{prefix}.{alias.name}" for alias in node.names)]
            else:
                continue
            violations.extend((path.relative_to(folder).as_posix(), node.lineno, module) for module in modules if module in forbidden)
    return violations


def test_test_support_does_not_depend_on_test_suites_or_fixture_discovery(pytestconfig):
    assert not _test_import_violations(Path(__file__).parent, pytestconfig.getini("python_files"), pytestconfig.getini("norecursedirs"))


def test_nested_peer_imports_and_neutral_helpers(tmp_path, pytestconfig):
    package = tmp_path / "features"
    package.mkdir()
    (package / "__init__.py").touch()
    (package / "model_test.py").write_text("def fixture_value(): return 1\n")
    (package / "helpers.py").write_text("def model_test(): return 1\n")
    consumer = package / "test_consumer.py"
    consumer.write_text("def test_example():\n    from .helpers import model_test\n    assert model_test() == 1\n")
    args = (tmp_path, pytestconfig.getini("python_files"), pytestconfig.getini("norecursedirs"))
    assert _test_import_violations(*args) == []
    consumer.write_text("def test_example():\n    from . import model_test\n    assert model_test.fixture_value() == 1\n")
    assert _test_import_violations(*args) == [("features/test_consumer.py", 2, f"{tmp_path.name}.features.model_test")]


def test_every_module_is_assigned_to_a_unit():
    assert {_first_party_unit(parts) for _, parts in _first_party_modules()} <= set(DEPENDS_ON)


def test_units_depend_only_on_declared_units():
    violations = []
    for path, parts in _first_party_modules():
        unit = _first_party_unit(parts)
        extra = _imported_units(path, parts) - DEPENDS_ON[unit] - {unit}
        if extra:
            violations.append(f"{path.relative_to(SOURCE)} ({unit}) imports {sorted(extra)}")
    assert not violations, violations


def _config_uses(path: Path, parts: list[str]) -> set[str]:
    package = parts[:-1]
    tree = ast.parse(read_utf8(path))
    aliases, used = set(), set()
    direct = False
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == f"{PACKAGE.name}.config":
                    if alias.asname:
                        aliases.add(alias.asname)
                    else:
                        direct = True
        if not isinstance(node, ast.ImportFrom):
            continue
        if node.level:
            module = package[: len(package) - (node.level - 1)] + (node.module.split(".") if node.module else [])
        elif node.module and (node.module == "spotultra" or node.module.startswith("spotultra.")):
            module = node.module.split(".")[1:]
        else:
            continue
        if module == []:
            aliases |= {alias.asname or alias.name for alias in node.names if alias.name == "config"}
        elif module == ["config"]:
            used |= {alias.name for alias in node.names}
    for node in ast.walk(tree):
        if not isinstance(node, ast.Attribute):
            continue
        owner = node.value
        if isinstance(owner, ast.Name) and owner.id in aliases:
            used.add(node.attr)
        if direct and isinstance(owner, ast.Attribute) and owner.attr == "config" and isinstance(owner.value, ast.Name) and owner.value.id == PACKAGE.name:
            used.add(node.attr)
    return used


def test_core_and_cli_read_only_the_shipped_data_from_config():
    violations = []
    for path, parts in _modules():
        if _unit(parts) in SHIPPED_DATA_ONLY:
            extra = _config_uses(path, parts) - SHIPPED_DATA_READERS
            if extra:
                violations.append(f"{path.relative_to(PACKAGE)} uses config.{sorted(extra)}")
    assert not violations, violations


def test_protected_modules_do_not_read_the_process_environment():
    for path, parts in _modules():
        if _unit(parts) not in SHIPPED_DATA_ONLY:
            continue
        tree = ast.parse(read_utf8(path))
        os_names = {alias.asname or alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names if alias.name == "os"}
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module == "os":
                assert not {alias.name for alias in node.names} & {"getenv", "environ", "environb", "getenvb"}, path
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id in os_names:
                assert node.attr not in {"getenv", "environ", "environb", "getenvb"}, path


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
        assert not read_utf8(path).strip(), path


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
        for node in ast.walk(ast.parse(read_utf8(path))):
            if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and ast.get_docstring(node):
                offenders.append(f"{path.name}: docstring")
        offenders += [
            f"{path.name}:{token.start[0]}: {token.string[:40]}"
            for token in tokenize.generate_tokens(StringIO(read_utf8(path)).readline)
            if token.type == tokenize.COMMENT
        ]
    assert not offenders, offenders


def test_no_ids_or_service_urls_in_code():
    pattern = re.compile(r"(?:https?|powerbi)://[^\s\"'{]+|[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
    found = []
    for path in PACKAGE.rglob("*.py"):
        found += [f"{path.name}: {m}" for m in pattern.findall(read_utf8(path)) if m not in FORMAT_IDENTIFIERS]
    assert not found, found
