from spotultra.core.catalog import packaged as catalog_packaged
from spotultra.core.model import spec as model_spec
from spotultra.core.report.fields import Fields
from spotultra.core.report.theme import Theme
from spotultra.core.report.visuals.factory import VisualFactory


def _factory(project_dir, layout=None):
    template = catalog_packaged.shipped_report_template()
    if layout:
        template["styles"]["navigation"]["objects"]["layout"] = [{"properties": layout}]
    model, _ = model_spec.load(project_dir / "model.yaml", rules=template["rules"])
    theme = Theme.from_data(template["theme"], template["layout"], power_bi=template["power-bi-theme"], styles=template["styles"])
    return VisualFactory(theme, Fields(model), template["visuals"], template["rules"])
