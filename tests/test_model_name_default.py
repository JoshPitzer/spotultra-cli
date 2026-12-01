import re
from pathlib import Path

import pytest
import yaml
from exchange_test_support import replay
from visual_test_support import template_rules

from spotultra.commands.develop import check
from spotultra.commands.develop import edit as edit_flow
from spotultra.commands.shared import catalog_context
from spotultra.commands.shared.publish import building, deployment, loading
from spotultra.commands.shared.session import opening
from spotultra.core import pbip
from spotultra.core.catalog import naming as catalog_naming
from spotultra.core.catalog import roots as catalog_roots
from spotultra.core.catalog.layout import MODEL_KIND
from spotultra.core.model import spec as model_spec
from spotultra.core.model.parsing import terms
from spotultra.errors import SpecError
from spotultra.exchange import layout


def _convention(catalog_root: Path) -> None:
    catalog_naming.naming_path(catalog_root).write_text(yaml.safe_dump(catalog_naming.naming_default()))


def _unnamed(project_dir: Path) -> Path:
    path = project_dir / "model.yaml"
    lead = f"{terms.keys()['name']}:"
    path.write_text("".join(line for line in path.read_text().splitlines(keepends=True) if not line.startswith(lead)))
    return path


def _expected(project) -> str:
    return catalog_context.item(MODEL_KIND, catalog_roots.catalog_root(), project.name, project.requirement)


def test_a_model_without_a_name_builds_deploys_and_checks_under_the_conventional_name(project_dir, catalog_root, tenant):
    _convention(catalog_root)
    _unnamed(project_dir)
    project = opening.open_project(project_dir)
    expected = _expected(project)
    assert expected != project.name and loading.model_name(project) == expected
    assert loading.load_model(project)[0].name == expected and loading.parse_model(project)[0].name == expected
    built = building.build_model(project)
    assert pbip.identify(Path(built[layout.names()["result"]["folder"]]))[1] == expected
    assert check.run(project, None)[layout.names()["result"]["model"]] == expected
    replay(tenant, project_dir, lambda found, work: deployment.deploy_all(found, work))
    assert list(tenant.items) == [expected]


def test_a_written_name_outside_the_convention_checks_and_deploys(project_dir, catalog_root, tenant):
    _convention(catalog_root)
    project = opening.open_project(project_dir)
    assert loading.load_model(project)[0].name == project.name
    assert project.name != _expected(project)
    assert check.run(project, None)["model"] == project.name
    replay(tenant, project_dir, lambda found, work: deployment.deploy_all(found, work))
    assert list(tenant.items) == [project.name]


def test_edit_checks_a_model_without_a_name_and_keeps_it_unwritten(project_dir, catalog_root):
    _convention(catalog_root)
    path = _unnamed(project_dir)
    found = opening.open_project(project_dir)
    ok = layout.names()["check_status"]["ok"]
    assert edit_flow.run(found, op="{set: {culture: en-GB}}").endswith(ok)
    edited = yaml.safe_load(path.read_text())
    assert terms.keys()["name"] not in edited and edited[terms.keys()["culture"]] == "en-GB"


def test_the_spec_takes_the_given_name_only_when_it_writes_none(project_dir):
    path = _unnamed(project_dir)
    refused = terms.texts()["model"]["name_tables"].format(path=path)
    with pytest.raises(SpecError, match=re.escape(refused)):
        model_spec.load(path, rules=template_rules())
    given = project_dir.name
    tableless = project_dir / "tableless.yaml"
    tableless.write_text(f"{terms.keys()['culture']}: en-GB\n")
    with pytest.raises(SpecError, match=re.escape(terms.texts()["model"]["tables_needed"].format(path=tableless))):
        model_spec.load(tableless, rules=template_rules(), name=given)
    assert model_spec.load(path, rules=template_rules(), name=given)[0].name == given
    assert model_spec.parse(path, rules=template_rules(), name=given)[0].name == given
    named = project_dir / "named.yaml"
    written = {terms.keys()["name"]: path.stem, **yaml.safe_load(path.read_text())}
    named.write_text(yaml.safe_dump(written, sort_keys=False))
    assert model_spec.load(named, rules=template_rules(), name=given)[0].name == path.stem
