import pytest

from spotultra.core.report import text_metrics


@pytest.mark.parametrize(
    ("top", "bottom", "size", "lines", "limit", "expected"),
    [
        (841, 857, "11pt", 1, 864, (839, 859)),
        (100, 140, "11pt", 1, 864, (100, 140)),
        (850, 862, "11pt", 1, 864, (844, 864)),
        (2, 10, "11pt", 1, 864, (0, 20)),
        (100, 116, "11pt", 2, 864, (88, 128)),
    ],
)
def test_header_text_gets_a_full_line_of_height_around_its_glyphs_within_the_page(top, bottom, size, lines, limit, expected):
    assert text_metrics.line_height("11pt") == 20
    assert text_metrics.line_room(top, bottom, size, lines, limit) == expected
