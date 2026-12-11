from collections.abc import Callable
from dataclasses import dataclass

from PIL import Image

from .... import config, datafiles
from .controls import checks as control_checks
from .controls import design as control_design
from .controls import styles as control_styles
from .figures import checks as figure_checks
from .figures import design as figure_design
from .figures import styles as figure_styles
from .headers import checks as header_checks
from .headers import design as header_design
from .headers import styles as header_styles
from .slicers import checks as slicer_checks
from .slicers import design as slicer_design
from .slicers import styles as slicer_styles
from .visuals import checks as visual_checks
from .visuals import design as visual_design
from .visuals import styles as visual_styles


@dataclass(frozen=True)
class Kind:
    validate: Callable[[dict, object, dict, dict | None, dict | None], list[dict]]
    suggest: Callable[[dict, dict, dict | None], dict]
    materialize: Callable[[dict, Image.Image, dict, dict | None, dict | None], list[dict]]
    fingerprint: Callable[[dict, dict | None, dict | None], str]
    problems: Callable[[dict, dict, dict | None, dict | None], list[str]]
    styles: str
    source: str


def kinds() -> dict[str, Kind]:
    records = config.data(*datafiles.EXAMPLE_RECORDS)
    designs, keys = records["designs"], records["target"]
    return {
        designs["header"]: Kind(
            lambda entry, given, modes, registry, authoring: header_design.validate(entry, given),
            lambda entry, modes, registry: header_design.suggest(entry),
            lambda entry, layer, modes, registry, authoring: header_styles.materialize(entry, layer),
            lambda entry, registry, authoring: header_checks.fingerprint(entry),
            lambda entry, modes, registry, authoring: header_checks.problems(entry),
            keys["header_visuals"],
            keys["header_visuals_source"],
        ),
        designs["figure"]: Kind(
            lambda entry, given, modes, registry, authoring: figure_design.validate(entry, given),
            lambda entry, modes, registry: figure_design.suggest(entry),
            lambda entry, layer, modes, registry, authoring: figure_styles.materialize(entry, layer),
            lambda entry, registry, authoring: figure_checks.fingerprint(entry),
            lambda entry, modes, registry, authoring: figure_checks.problems(entry),
            keys["figure_styles"],
            keys["figure_styles_source"],
        ),
        designs["control"]: Kind(
            lambda entry, given, modes, registry, authoring: control_design.validate(entry, given),
            lambda entry, modes, registry: control_design.suggest(entry),
            lambda entry, layer, modes, registry, authoring: control_styles.materialize(entry, layer),
            lambda entry, registry, authoring: control_checks.fingerprint(entry),
            lambda entry, modes, registry, authoring: control_checks.problems(entry),
            keys["control_visuals"],
            keys["control_visuals_source"],
        ),
        designs["slicer"]: Kind(
            lambda entry, given, modes, registry, authoring: slicer_design.validate(entry, given, modes),
            lambda entry, modes, registry: slicer_design.suggest(entry, modes),
            lambda entry, layer, modes, registry, authoring: slicer_styles.materialize(entry, layer, modes),
            lambda entry, registry, authoring: slicer_checks.fingerprint(entry),
            lambda entry, modes, registry, authoring: slicer_checks.problems(entry, modes),
            keys["slicer_styles"],
            keys["slicer_styles_source"],
        ),
        designs["visual"]: Kind(
            lambda entry, given, modes, registry, authoring: visual_design.validate(entry, given, registry, authoring),
            lambda entry, modes, registry: visual_design.suggest(entry, registry),
            lambda entry, layer, modes, registry, authoring: visual_styles.materialize(entry, layer, registry, authoring),
            lambda entry, registry, authoring: visual_checks.fingerprint(entry, registry, authoring),
            lambda entry, modes, registry, authoring: visual_checks.problems(entry, registry, authoring),
            keys["visual_styles"],
            keys["visual_styles_source"],
        ),
    }
