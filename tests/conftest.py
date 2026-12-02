import textwrap
from pathlib import Path

import pytest
from build_test_support import SOURCE_ROOT, unmet_build_requirements
from catalog_test_support import BOUND_MODEL, MODEL, MODEL_PROJECT, PLAIN_NAMES, REPORT, REPORT_PROJECT, WORKSPACE, install_data_folder, make_project
from exchange_test_support import Tenant

from spotultra.core.catalog import install as catalog_install
from spotultra.core.catalog import layout as catalog_layout
from spotultra.core.catalog import naming as catalog_naming


@pytest.fixture(autouse=True)
def no_catalog_in_reach(tmp_path_factory, monkeypatch) -> Path:
    away = tmp_path_factory.mktemp("cwd")
    monkeypatch.chdir(away)
    monkeypatch.setenv("SPOTULTRA_AUTH_HOME", str(away / "dot"))
    return away


@pytest.fixture
def package_source() -> Path:
    unmet = unmet_build_requirements()
    if unmet:
        pytest.fail(f"Building the package in this environment needs {', '.join(unmet)}. Install the development extra declared in pyproject.toml.")
    return SOURCE_ROOT


@pytest.fixture
def tenant(catalog_root: Path, monkeypatch) -> Tenant:
    from spotultra.exchange import client

    served = Tenant(catalog_root.parent)
    monkeypatch.setattr(client, "connect", lambda mark=None: served)
    return served


@pytest.fixture
def catalog_root(tmp_path: Path, monkeypatch) -> Path:
    install_data_folder(tmp_path, monkeypatch)
    root = Path(catalog_install.create()["catalog"])
    catalog_naming.naming_path(root).write_text(PLAIN_NAMES)
    return root


@pytest.fixture
def workbench(catalog_root: Path) -> Path:
    return catalog_root / catalog_layout.PROJECTS_DIR / catalog_layout.SEMANTIC_MODELS_DIR


@pytest.fixture
def project_dir(catalog_root: Path) -> Path:
    folder = make_project(catalog_root, catalog_layout.SEMANTIC_MODELS_DIR, MODEL_PROJECT, f"name: Shop\nworkspace: {WORKSPACE}\n")
    (folder / "model.yaml").write_text(textwrap.dedent(MODEL))
    return folder


@pytest.fixture
def report_dir(catalog_root: Path) -> Path:
    folder = make_project(
        catalog_root, catalog_layout.INTERACTIVE_REPORTS_DIR, REPORT_PROJECT, f"name: Shop Report\nworkspace: {WORKSPACE}\nmodel: {BOUND_MODEL}\n"
    )
    (folder / "report.yaml").write_text(textwrap.dedent(REPORT))
    return folder


@pytest.fixture
def client_capture():
    from spotultra.core.design import rendering

    def captured(canvas, regions, excludes=()):
        image = rendering.render(canvas, regions, list(excludes))
        assert rendering.inspect_layer(canvas, image, regions, list(excludes))["matches"]
        return image

    return captured
