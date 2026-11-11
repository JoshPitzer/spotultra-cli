import ast
from pathlib import Path

import pytest

DESIGN = Path(__file__).resolve().parents[1] / "src" / "spotultra" / "core" / "design"
PREFIX = "spotultra.core.design."
DEPENDS_ON = {
    "constants": set(),
    "geometry": {"constants"},
    "shades": {"constants"},
    "framing": {"constants", "geometry", "shades"},
    "margins": {"constants", "framing", "geometry", "shades"},
    "backing": {"constants", "shades"},
    "measure": {"backing", "constants", "framing", "geometry", "margins", "shades"},
    "rendering": {"constants"},
    "elements": {"constants", "geometry", "measure", "shades"},
}


def _modules():
    return {".".join(path.relative_to(DESIGN).with_suffix("").parts): path for path in DESIGN.rglob("*.py") if path.name != "__init__.py"}


def _imports(source: str, package: str, modules: set[str]) -> set[str]:
    found = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names if alias.name in modules)
        elif isinstance(node, ast.ImportFrom):
            parts = package.split(".")[: len(package.split(".")) - node.level + 1] if node.level else []
            base = ".".join(parts + (node.module.split(".") if node.module else []))
            for alias in node.names:
                target = f"{base}.{alias.name}"
                if target in modules:
                    found.add(target)
                elif base in modules:
                    found.add(base)
    return found


def _cycle(graph: dict[str, set[str]]) -> list[str]:
    visited = set()
    active = []

    def visit(name):
        if name in active:
            return [*active[active.index(name) :], name]
        if name in visited:
            return []
        active.append(name)
        for dependency in sorted(graph[name]):
            if cycle := visit(dependency):
                return cycle
        active.pop()
        visited.add(name)
        return []

    return next((cycle for name in sorted(graph) if (cycle := visit(name))), [])


def _graph() -> dict[str, set[str]]:
    modules = _modules()
    names = {PREFIX + name for name in modules}
    return {
        name: {dependency.removeprefix(PREFIX) for dependency in _imports(path.read_text(), (PREFIX + name).rsplit(".", 1)[0], names)}
        for name, path in modules.items()
    }


def test_every_design_module_has_an_explicit_dependency_contract():
    assert set(_modules()) == set(DEPENDS_ON)


def test_design_modules_import_only_their_declared_dependencies():
    violations = {name: sorted(dependencies - DEPENDS_ON[name]) for name, dependencies in _graph().items() if dependencies - DEPENDS_ON[name]}
    assert not violations, violations


def test_design_dependency_graph_and_declared_contract_are_acyclic():
    assert not (cycle := _cycle(DEPENDS_ON)), cycle
    assert not (cycle := _cycle(_graph())), cycle


def test_design_imports_are_static_and_package_initializers_are_empty():
    violations = []
    for path in DESIGN.rglob("*.py"):
        tree = ast.parse(path.read_text())
        if path.name == "__init__.py":
            assert not tree.body, path
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)) and node not in tree.body:
                violations.append(f"{path.relative_to(DESIGN)}:{node.lineno}: nested import")
            if isinstance(node, ast.Name) and node.id == "__import__":
                violations.append(f"{path.relative_to(DESIGN)}:{node.lineno}: dynamic import")
    assert not violations, violations


@pytest.mark.parametrize(
    "source",
    [
        "from ..shades import colour_distance",
        "from .. import shades",
        "from spotultra.core.design.shades import colour_distance",
        "import spotultra.core.design.shades as shades",
    ],
)
def test_dependency_resolution_includes_relative_absolute_and_module_imports(source):
    assert _imports(source, "spotultra.core.design.measure", {PREFIX + "shades"}) == {PREFIX + "shades"}


def test_dependency_cycle_check_detects_upward_and_self_imports():
    assert _cycle({"foundation": {"roles"}, "roles": {"foundation"}}) == ["foundation", "roles", "foundation"]
    assert _cycle({"foundation": {"foundation"}}) == ["foundation", "foundation"]
    assert _cycle({"foundation": set(), "roles": {"foundation"}}) == []
