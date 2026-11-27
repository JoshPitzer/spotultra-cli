from spotultra.core.catalog import content as catalog_content
from spotultra.core.catalog import layout as catalog_layout
from spotultra.core.catalog import packaged as catalog_packaged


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
