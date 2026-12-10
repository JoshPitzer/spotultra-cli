import ast
from pathlib import Path

import pytest
from text_test_support import read_utf8

SOURCE = Path(__file__).resolve().parents[1] / "src" / "spotultra"
PACKAGES = {
    "commands.develop.evidence": {
        "messages": set(),
        "collection": {"messages"},
        "rendering": {"messages"},
        "publication": {"messages", "rendering"},
        "command": {"collection", "publication"},
    },
    "commands.design.visuals.visual_catalog": {
        "common": set(),
        "inspection": {"common"},
        "installation": {"common"},
        "command": {"common", "inspection", "installation"},
    },
    "core.design": {
        "constants": set(),
        "framing.loading": {"constants", "shades"},
        "framing.boxes": {"constants"},
        "geometry": {"constants"},
        "rendering": {"constants"},
        "shades": {"constants"},
        "backing": {"constants", "shades"},
        "framing.surround": {"constants", "shades"},
        "margins.sides": {"constants", "shades"},
        "framing.frames": {"constants", "framing.surround", "shades"},
        "framing.rounding": {"constants", "framing.boxes", "shades"},
        "margins.surfaces": {"framing.boxes", "framing.rounding", "shades"},
        "elements": {"constants", "geometry", "measure", "shades"},
        "margins.painting": {"constants", "geometry", "margins.sides", "shades"},
        "framing.canvas": {"constants", "framing.frames", "framing.surround", "geometry", "shades"},
        "framing.cleanup": {"constants", "framing.boxes", "framing.frames", "framing.rounding", "shades"},
        "measure": {"backing", "constants", "framing.cleanup", "framing.frames", "geometry", "margins.background", "shades"},
        "margins.background": {"constants", "framing.boxes", "framing.rounding", "geometry", "margins.painting", "margins.sides", "margins.surfaces", "shades"},
    },
    "core.catalog": {
        "layout": set(),
        "examples": {"layout"},
        "inventory": {"layout"},
        "records": {"layout"},
        "content": {"layout", "records"},
        "logos": {"layout", "packaged", "records"},
        "mapping": {"layout"},
        "naming": {"layout", "packaged"},
        "packaged": {"content", "layout"},
        "roots": {"inventory", "layout"},
        "templates": {"content", "layout", "records"},
        "install": {"content", "layout", "logos", "packaged", "records", "roots"},
    },
    "core.kit": {
        "names": set(),
        "notebook": {"names"},
        "request": {"names"},
        "reach": {"names"},
        "result": {"names"},
        "pipeline": {"names"},
    },
    "core.profiling": {
        "names": set(),
        "files": {"names"},
        "paths": {"names"},
        "render": {"names", "paths"},
        "resolve": {"files", "names"},
        "entries": {"files", "names"},
        "protocol": set(),
        "validate": {"entries", "files", "names", "paths", "protocol", "render", "resolve"},
        "record": {"files", "names", "validate"},
    },
    "core.model": {
        "editing.lookup": set(),
        "parsing.terms": set(),
        "semantic": set(),
        "references": {"semantic"},
        "declare": {"semantic"},
        "editing.yaml_text": {"parsing.terms"},
        "policy": {"semantic"},
        "tmdl": {"policy", "semantic"},
        "editing.changes": {"editing.lookup", "parsing.terms"},
        "editing.references": {"editing.lookup", "parsing.terms"},
        "editing.relationships": {"editing.references", "parsing.terms"},
        "parsing.column_spec": {"parsing.terms", "semantic"},
        "parsing.member_spec": {"parsing.terms", "semantic"},
        "parsing.model_checks": {"parsing.terms", "semantic"},
        "parsing.storage_checks": {"parsing.terms", "semantic"},
        "shape": {"declare", "semantic"},
        "edit": {"editing.changes", "editing.relationships", "editing.renames", "parsing.terms"},
        "editing.renames": {"declare", "editing.lookup", "editing.references", "parsing.terms"},
        "parsing.policy_spec": {"declare", "parsing.terms", "policy", "semantic"},
        "parsing.table_spec": {"declare", "parsing.column_spec", "parsing.member_spec", "parsing.policy_spec", "parsing.terms", "semantic"},
        "spec": {
            "declare",
            "parsing.member_spec",
            "parsing.model_checks",
            "parsing.policy_spec",
            "parsing.storage_checks",
            "parsing.table_spec",
            "parsing.terms",
            "semantic",
        },
    },
    "core.report": {
        "controls": set(),
        "cost": set(),
        "layout": set(),
        "page.context": set(),
        "page.keys": set(),
        "pbir": set(),
        "query": set(),
        "template.objects": set(),
        "template.options": set(),
        "template.scalars": set(),
        "theme": set(),
        "authoring": {"pbir"},
        "fields": {"pbir"},
        "figure_components": {"controls", "layout"},
        "headers": {"pbir"},
        "text_metrics": {"pbir"},
        "palette": {"fields", "pbir"},
        "regions": {"layout", "slots", "template.scalars"},
        "template.text_runs": {"template.scalars", "theme"},
        "visuals.chrome": {"pbir", "visuals.base"},
        "visuals.base": {"fields", "pbir", "theme"},
        "visuals.controls": {"pbir", "theme", "visuals.base"},
        "visuals.slicers": {"fields", "pbir", "theme", "visuals.base"},
        "visuals.styling": {"fields", "pbir", "visuals.base"},
        "navigation": {"controls", "layout", "pbir", "text_metrics"},
        "page.figures": {"fields", "layout", "page.base", "regions"},
        "template.files": {"regions", "template.options", "template.scalars", "theme"},
        "template.rules": {"template.objects", "template.options", "template.scalars", "theme"},
        "template.slot_data": {"template.objects", "template.options", "template.scalars", "theme"},
        "visuals.cards": {"fields", "pbir", "theme", "visuals.base"},
        "figure_render": {"headers", "layout", "pbir", "slots", "text_metrics"},
        "page.body": {"fields", "layout", "page.base", "page.keys", "pbir"},
        "page.chrome": {"fields", "layout", "page.base", "pbir", "regions"},
        "slots": {"controls", "figure_components", "headers", "layout", "navigation"},
        "template.slot_content": {"headers", "template.objects", "template.scalars", "template.text_runs", "theme"},
        "template.styles": {"regions", "template.objects", "template.scalars", "template.text_runs", "theme"},
        "page.base": {"fields", "layout", "page.context", "pbir", "regions", "visuals.factory"},
        "page.header_slots": {"headers", "layout", "page.base", "slots", "text_metrics", "theme"},
        "page.slicers": {"headers", "layout", "page.base", "regions", "text_metrics", "theme"},
        "visuals.factory": {"visuals.cards", "visuals.chrome", "visuals.controls", "visuals.data", "visuals.slicers", "visuals.styling"},
        "page.control_slots": {"controls", "headers", "layout", "navigation", "page.base", "pbir", "slots"},
        "page.slotted": {"fields", "figure_render", "layout", "page.base", "pbir", "slots", "text_metrics", "theme"},
        "template.validation": {
            "regions",
            "template.files",
            "template.rules",
            "template.slot_content",
            "template.slot_data",
            "template.styles",
            "template.text_runs",
            "theme",
        },
        "writer": {"fields", "page.context", "page.keys", "page.page_writer", "pbir", "regions", "theme", "visuals.factory"},
        "page.page_writer": {
            "fields",
            "page.body",
            "page.chrome",
            "page.control_slots",
            "page.figures",
            "page.header_slots",
            "page.keys",
            "page.slicers",
            "page.slotted",
        },
        "visuals.data": {"authoring", "cost", "fields", "palette", "pbir", "slots", "template.files", "template.options", "theme", "visuals.base"},
    },
    "commands.design.example": {
        "measurements": set(),
        "controls.design": {"measurements"},
        "figures.samples": set(),
        "headers.design": {"measurements"},
        "layout": set(),
        "navigation": set(),
        "slicers.design": {"measurements"},
        "texts": set(),
        "visuals.samples": set(),
        "controls.checks": {"controls.design", "measurements"},
        "controls.styles": {"controls.design"},
        "cutouts": {"staging"},
        "figures.components": {"figures.samples"},
        "figures.styles": {"figures.design"},
        "headers.styles": {"headers.design"},
        "slicers.checks": {"slicers.design", "measurements"},
        "slicers.styles": {"slicers.design"},
        "staging": set(),
        "transaction": {"staging"},
        "visuals.content": {"visuals.samples"},
        "figures.checks": {"figures.design", "measurements"},
        "figures.design": {"measurements", "figures.components", "figures.samples"},
        "headers.checks": {"headers.design", "headers.styles", "measurements"},
        "palette": {"choices", "staging"},
        "visuals.design": {"measurements", "visuals.content", "visuals.samples"},
        "visuals.styles": {"visuals.design", "visuals.samples"},
        "refine": {"choices", "cutouts", "staging"},
        "visuals.checks": {"measurements", "visuals.design", "visuals.samples", "visuals.styles"},
        "review": {"readiness", "staging", "transaction", "warning"},
        "warning": {"cutouts", "figures.design", "layout", "staging", "texts"},
        "canvas": {"layers", "layout", "navigation", "staging", "texts", "transaction"},
        "choices": {"controls.design", "figures.design", "headers.design", "navigation", "slicers.design", "visuals.design"},
        "ruler": {"cutouts", "figures.design", "readiness", "staging", "transaction", "warning"},
        "command": {"canvas", "layers", "review", "ruler", "staging", "state", "texts"},
        "arrangement": {"choices", "headers.styles", "layout", "navigation", "palette", "readiness", "staging", "transaction"},
        "state": {"choices", "palette", "readiness", "staging", "texts", "transaction", "visuals.design", "warning"},
        "readiness": {
            "choices",
            "controls.checks",
            "figures.checks",
            "headers.checks",
            "headers.styles",
            "layout",
            "navigation",
            "slicers.checks",
            "staging",
            "visuals.checks",
        },
        "layers": {
            "choices",
            "controls.checks",
            "controls.styles",
            "cutouts",
            "figures.checks",
            "figures.styles",
            "headers.checks",
            "headers.styles",
            "layout",
            "navigation",
            "refine",
            "slicers.checks",
            "slicers.styles",
            "staging",
            "transaction",
            "visuals.checks",
            "visuals.styles",
            "warning",
        },
    },
    "commands.design.templates": {
        "assignments": set(),
        "colours": set(),
        "comparison_evidence": set(),
        "library.terms": set(),
        "preview.stored": set(),
        "comparison_context": {"preview.stored"},
        "from_example": {"colours"},
        "library.references": {"library.catalog"},
        "library.validation": {"library.terms"},
        "command": {"preview_compare", "report_template"},
        "library.appearance": {"library.catalog", "library.terms"},
        "library.catalog": {"library.terms", "library.validation"},
        "library.loading": {"library.catalog", "library.terms"},
        "library.selection": {"library.catalog", "library.terms"},
        "preview.assembly": {"library.catalog", "library.selection"},
        "preview_compare": {"comparison_context", "comparison_evidence"},
        "report_template": {"assignments", "from_example", "preview.deploy"},
        "preview.deploy": {"library.appearance", "library.loading", "library.references", "preview.assembly", "preview.stored"},
    },
    "commands.shared.session": {
        "inputs": set(),
        "output": set(),
        "project_records": set(),
        "run_ids": set(),
        "vocabulary": set(),
        "authorization": {"project_records"},
        "command_run": {"authorization"},
        "opening": {"project_records"},
        "run_log": {"opening", "run_ids"},
    },
    "commands.shared.publish": {
        "deploying": set(),
        "invocation": set(),
        "member_palette": set(),
        "navigation": set(),
        "planning": set(),
        "refreshing": set(),
        "removal": set(),
        "replacing": set(),
        "bind_refresh": {"refreshing"},
        "loading": {"navigation"},
        "building": {"loading", "member_palette"},
        "deployment": {"bind_refresh", "building", "deploying", "loading", "refreshing"},
    },
    "commands.setup.catalog": {
        "command": {"presentation"},
        "presentation": {"inventory", "planning", "briefing"},
        "inventory": set(),
        "planning": set(),
        "briefing": set(),
    },
    "commands.develop.init": {
        "given": set(),
        "profiles": set(),
        "sources": {"given", "profiles"},
        "command": {"sources"},
    },
    "commands.sources.connection": {
        "context": set(),
        "messages": set(),
        "summaries": set(),
        "tenant_work": set(),
        "identity": {"messages"},
        "temporary": {"messages"},
        "kit_kept": {"kit_route", "kit_state", "messages"},
        "removing": {"kit_kept", "messages", "temporary", "tenant_work"},
        "probing": {"context", "identity", "messages", "temporary"},
        "kit_state": set(),
        "kit_items": {"kit_state", "messages"},
        "kit_passes": {"kit_items", "messages"},
        "kit_relationships": set(),
        "kit_profile": {"context", "messages"},
        "kit_source": {"kit_relationships", "kit_items", "kit_passes", "kit_profile", "kit_state", "messages"},
        "kit_route": {"kit_relationships", "context", "identity", "kit_items", "kit_passes", "kit_profile", "kit_source", "kit_state", "messages"},
        "discovering": {"context", "identity", "kit_route", "messages", "probing", "temporary"},
        "command": {"discovering", "messages", "probing", "removing", "summaries", "tenant_work"},
    },
}
packages = pytest.mark.parametrize("package", list(PACKAGES))


def _home(package: str) -> Path:
    return SOURCE.joinpath(*package.split("."))


def _prefix(package: str) -> str:
    return f"spotultra.{package}."


def _modules(package: str):
    home = _home(package)
    return {".".join(path.relative_to(home).with_suffix("").parts): path for path in home.rglob("*.py") if path.name != "__init__.py"}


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


def _graph(package: str) -> dict[str, set[str]]:
    modules = _modules(package)
    prefix = _prefix(package)
    names = {prefix + name for name in modules}
    return {
        name: {dependency.removeprefix(prefix) for dependency in _imports(read_utf8(path), (prefix + name).rsplit(".", 1)[0], names)}
        for name, path in modules.items()
    }


@packages
def test_every_design_module_has_an_explicit_dependency_contract(package):
    assert set(_modules(package)) == set(PACKAGES[package])


@packages
def test_design_modules_import_only_their_declared_dependencies(package):
    declared = PACKAGES[package]
    violations = {name: sorted(dependencies - declared[name]) for name, dependencies in _graph(package).items() if dependencies - declared[name]}
    assert not violations, violations


@packages
def test_design_dependency_graph_and_declared_contract_are_acyclic(package):
    assert not (cycle := _cycle(PACKAGES[package])), cycle
    assert not (cycle := _cycle(_graph(package))), cycle


@packages
def test_design_imports_are_static_and_package_initializers_are_empty(package):
    DESIGN = _home(package)
    violations = []
    for path in DESIGN.rglob("*.py"):
        tree = ast.parse(read_utf8(path))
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
    prefix = _prefix("core.design")
    assert _imports(source, "spotultra.core.design.measure", {prefix + "shades"}) == {prefix + "shades"}


def test_dependency_cycle_check_detects_upward_and_self_imports():
    assert _cycle({"foundation": {"roles"}, "roles": {"foundation"}}) == ["foundation", "roles", "foundation"]
    assert _cycle({"foundation": {"foundation"}}) == ["foundation", "foundation"]
    assert _cycle({"foundation": set(), "roles": {"foundation"}}) == []
