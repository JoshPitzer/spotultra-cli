import textwrap
from pathlib import Path

import pytest

from spotultra.core.catalog import content as catalog_content
from spotultra.core.catalog import install as catalog_install
from spotultra.core.catalog import layout as catalog_layout
from spotultra.core.catalog import naming as catalog_naming
from spotultra.core.catalog import packaged as catalog_packaged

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
    monkeypatch.setenv("AZURE_CONFIG_DIR", str(away / "azure"))
    monkeypatch.delenv("SPOTULTRA_CATALOG", raising=False)
    return away


def template_rules() -> dict:
    import yaml

    return yaml.safe_load(
        (catalog_packaged.settings_source() / catalog_layout.REPORT_TEMPLATES_DIR / catalog_layout.DEFAULT_TEMPLATE / "rules.yaml").read_text()
    )


def preview_model():
    from spotultra.core.model import spec

    return spec.load(catalog_packaged.settings_source() / "preview" / "model.yaml", rules=template_rules())[0]


def prebound_catalog(root=None, registry=None, modes=None):
    import yaml

    from spotultra.commands.design.templates.library.catalog import Catalog
    from spotultra.core.model import spec

    home = catalog_content.preview_dir(root) if root is not None else catalog_packaged.settings_source() / "preview"
    data = yaml.safe_load((home / "visual-catalog.yaml").read_text())
    model = spec.load(home / "model.yaml", rules=data["model_rules"])[0]
    return model, Catalog.read(home / "visual-catalog.yaml", model, registry or data["vocabulary"], modes or data["modes"])


def staged_text(box, *, bold=False, background=False):
    return {
        "box": list(box),
        "alignment": "left",
        "typography": {
            "fontFamily": "sans-serif",
            "fontSize": "12pt",
            "fontWeight": "bold" if bold else "normal",
            "transform": "none",
            "character_spacing": "",
        },
        **({"background": list(box), "outline": None} if background else {}),
    }


def staged_slicer(box, mode=None, *, layout=None, field_type="text"):
    return {
        "box": list(box),
        "mode": mode,
        "field_type": field_type,
        "surface": {"background": list(box), "border": None, "radius": 0, "shadow": False, "padding": 0},
        "header": None,
        "items": {"box": list(box), "text": staged_text(box), "radius": 0},
        "slider": None,
        **({"layout": dict(layout)} if layout is not None else {}),
    }


def staged_visual(box, kind="chart"):
    return {
        "box": list(box),
        "kind": kind,
        "visual": {"chart": "bar", "grid": "table", "plain": "scatter"}[kind],
        "palette": [],
        "surface": {"background": list(box), "border": None, "radius": 0, "shadow": False, "padding": 0},
        "title": None,
        "subtitle": None,
        "chart": {"marks": {"transparency": 0, "border": False, "gradient": False}, "axis": None, "legend": None, "labels": None} if kind == "chart" else None,
        "grid": {
            "header": staged_text(box, bold=True, background=True),
            "values": staged_text(box, background=True),
            "alternate": None,
            "total": None,
            "lines": {"horizontal": None, "vertical": None, "width": 0},
            "heatmap": False,
            "columns": [],
        }
        if kind == "grid"
        else None,
    }


@pytest.fixture
def catalog_root(tmp_path: Path, monkeypatch) -> Path:
    monkeypatch.setenv("SPOTULTRA_AUTH_HOME", str(tmp_path / "dot"))
    monkeypatch.delenv("SPOTULTRA_CATALOG", raising=False)
    root = Path(catalog_install.create(tmp_path, "tenant")["catalog"])
    catalog_naming.naming_path(root).write_text(PLAIN_NAMES)
    return root


@pytest.fixture
def workbench(catalog_root: Path) -> Path:
    return catalog_root / catalog_layout.PROJECTS_DIR / catalog_layout.SEMANTIC_MODELS_DIR


@pytest.fixture
def project_dir(workbench: Path) -> Path:
    folder = workbench / "00000000-0000-4000-8000-000000000001"
    folder.mkdir()
    (folder / "spotultra.yaml").write_text("name: Shop\nworkspace: Test\n")
    (folder / "model.yaml").write_text(textwrap.dedent(MODEL))
    return folder


@pytest.fixture
def report_dir(catalog_root: Path) -> Path:
    folder = catalog_root / catalog_layout.PROJECTS_DIR / catalog_layout.INTERACTIVE_REPORTS_DIR / "00000000-0000-4000-8000-000000000002"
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
