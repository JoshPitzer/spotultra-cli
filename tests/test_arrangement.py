from spotultra.core.catalog import packaged as catalog_packaged
from spotultra.core.report import regions, theme
from spotultra.core.report.template import validation as template_validation


def _problems(layout: dict) -> list[str]:
    shipped = catalog_packaged.shipped_report_template()
    return [p for kind, p in template_validation.template_problems({**shipped, "layout": theme.merged(shipped["layout"], layout)}) if kind == "layout"]


def test_the_layout_is_validated_by_name():
    shipped = catalog_packaged.shipped_report_template()
    assert template_validation.template_problems(shipped) == []
    assert _problems({"regions": {"header": {"side": "sideways"}}}) == ["`regions.header.side` must be one of:\ntop\nbottom"]
    assert _problems({"regions": {"figures": {"style": "tiles"}}}) == ["`regions.figures.style` must be one of:\npanels\nstrip"]
    assert _problems({"regions": {"slicers": {"overflow": "scroll", "fill": "yes"}}}) == [
        "`regions.slicers.overflow` must be one of:\nwrap\nrefuse",
        "`regions.slicers.fill` must be true or false",
    ]
    assert _problems({"regions": {"header": {"right": ["slicers", "clock"]}}}) == [
        "`regions.header.right`: `clock` is not a word the writer places:\ntitle\nlogo\ncompany\nnavigation\nslicers\nbanner\nopen\nback"
    ]
    assert _problems({"regions": {"footer": {"left": ["banner", "title"]}}}) == [
        "`regions.footer.left`: `title` is already placed in header",
    ]
    assert _problems({"regions": {"header": {"left": ["title", "banner"]}, "footer": {"left": []}}}) == [
        "`regions.header` holds two of these, which both take the width the other items leave; keep one:\ntitle\nbanner"
    ]
    assert _problems({"regions": {"header": {"capacity": 0}}}) == [
        "`regions.header.capacity` must be a whole number above zero: how many slicers the header holds"
    ]
    assert _problems({"order": ["header", "figures"]}) == [
        "`order` must list each once, the order the regions are carved from the canvas:\nheader\nheadline\nfigures\nslicers\nfooter"
    ]
    assert _problems({"regions": {"slicers": "none"}}) == [
        "`regions.header` lists slicers, which take their width and height from the slicers region, and it is none"
    ]
    assert _problems({"regions": {"header": {"right": []}, "slicers": "none", "footer": "none", "headline": "none", "figures": "none"}}) == []
    assert _problems({"regions": {"body": "none"}}) == ["`regions.body` must be a mapping"]
    assert _problems({"regions": {"header": {"background": "grey"}}}) == [
        "`regions.header.background` must be one of:\nnone\na colour such as #E9EDF3\na slot such as {{colors.band}}"
    ]
    assert _problems({"regions": {"header": {"background": "{{colors.nope}}"}}}) == ["regions.header.background: slot {{colors.nope}} names no theme value"]
    assert _problems({"regions": {"header": {"background": "{{fonts.grid}}"}}}) == ["regions.header.background: `{{fonts.grid}}` is not a colour"]
    assert _problems({"regions": {"body": {"row_fill_min": 2}}}) == ["`regions.body.row_fill_min` must be between 0 and 1"]
    assert _problems({"regions": {"figures": {"min_width": 0}}}) == ["`regions.figures.min_width` must be above zero"]
    assert "navigation" in theme.STYLE_KINDS and "band" in theme.STYLE_KINDS and set(regions.REGION_KEYS) == set(regions.REGION_NAMES)
