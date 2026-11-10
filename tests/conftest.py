import textwrap
from pathlib import Path

import pytest

from spotultra.core import catalog

MODEL = """
name: Shop
expressions:
  Root: '"https://example.invalid/data" meta [IsParameterQuery=true, Type="Text", IsParameterQueryRequired=true]'
tables:
  Customer:
    m: '#table(type table [Id = number, Segment = text, SegmentSort = number], {{1, "A", 1}})'
    columns:
      Id: int64 hidden
      Segment: {type: string, sort_by: SegmentSort}
      SegmentSort: int64 hidden
  Order:
    m: '#table(type table [Id = number, CustomerId = number, Amount = number, Shipped = date], {})'
    columns:
      Id: int64
      CustomerId: int64 hidden
      Amount: decimal
      Shipped: date
measures:
  - {name: Revenue, expr: "SUM(Order[Amount])", format: "\\\\$#,0", folder: Sales}
  - {name: Orders, expr: "COUNTROWS(Order)"}
relationships:
  - Order[CustomerId] -> Customer[Id]
"""

REPORT = """
name: Shop Report
banner: Revenue
pages:
  - name: Overview
    filters: ["Customer[Segment] in A, B"]
    slicers: ['Order[Shipped]', 'Customer[Segment] "Segment"']
    figures: [Revenue, {Orders: Order count}]
    visuals:
      - bar: Revenue by segment
        category: Customer[Segment]
        values: [Revenue]
        sort: Revenue desc
      - table: Orders
        values: Order[Id], Revenue
        filters: ["Order[Id] not in 0"]
        width: 2
  - name: Detail
    drillthrough: Customer[Segment]
    hidden: true
    visuals:
      - matrix: Heat
        rows: Customer[Segment]
        values: [Orders]
        heatmap: true
"""


PLAIN_NAMES = 'semantic_model: "{name}"\nreport: "{name}"\ndiscovery: "{name} Discovery"\nprobe: "{name} Probe"\n'


@pytest.fixture(autouse=True)
def no_catalog_in_reach(tmp_path_factory, monkeypatch) -> Path:
    away = tmp_path_factory.mktemp("cwd")
    monkeypatch.chdir(away)
    monkeypatch.setenv("SPOTULTRA_AUTH_HOME", str(away / "dot"))
    monkeypatch.delenv("SPOTULTRA_CATALOG", raising=False)
    return away


def template_rules() -> dict:
    import yaml

    return yaml.safe_load((catalog.settings_source() / catalog.REPORT_TEMPLATES_DIR / catalog.DEFAULT_TEMPLATE / "rules.yaml").read_text())


@pytest.fixture
def catalog_root(tmp_path: Path, monkeypatch) -> Path:
    monkeypatch.setenv("SPOTULTRA_AUTH_HOME", str(tmp_path / "dot"))
    monkeypatch.delenv("SPOTULTRA_CATALOG", raising=False)
    root = Path(catalog.create(tmp_path, "tenant")["catalog"])
    catalog.naming_path(root).write_text(PLAIN_NAMES)
    return root


@pytest.fixture
def workbench(catalog_root: Path) -> Path:
    return catalog_root / catalog.PROJECTS_DIR / catalog.SEMANTIC_MODELS_DIR


@pytest.fixture
def project_dir(workbench: Path) -> Path:
    folder = workbench / "00000000-0000-4000-8000-000000000001"
    folder.mkdir()
    (folder / "spotultra.yaml").write_text("name: Shop\nworkspace: Test\n")
    (folder / "model.yaml").write_text(textwrap.dedent(MODEL))
    return folder


@pytest.fixture
def report_dir(catalog_root: Path) -> Path:
    folder = catalog_root / catalog.PROJECTS_DIR / catalog.INTERACTIVE_REPORTS_DIR / "00000000-0000-4000-8000-000000000002"
    folder.mkdir()
    (folder / "spotultra.yaml").write_text("name: Shop Report\nworkspace: Test\nmodel: Shop\n")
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
