from ..... import config, datafiles
from .....core import visual_vocabulary
from .....core.report import fields as report_fields
from .....errors import ProjectError

NUMERIC = report_fields.numeric_types()
DATETIME = config.data(*datafiles.FORMATS_TMDL)["data_types"]["datetime"]
VALUES_ROLE = config.data(*datafiles.FORMATS_PBIR)["visual_roles"]["values"]
RANGE_MODES = tuple(config.data(*datafiles.FORMATS_PBIR)["slicer_mode_values"]["range"])
RELATIVE_MODES = tuple(config.data(*datafiles.FORMATS_PBIR)["slicer_mode_values"]["relative"])
FIELD_TYPES = config.data(*datafiles.REPORT_SLOTS)["field_types"]
CATALOG_FILE = visual_vocabulary.CATALOG_FILE


def mode_identity(value) -> tuple[str, str | None]:
    if isinstance(value, dict) and value.get("visual"):
        return value["visual"], None
    native = value.get("mode") if isinstance(value, dict) else value
    return "slicer", str(native).casefold() if native else None


def field_type(ref) -> str:
    if ref.type == DATETIME:
        return FIELD_TYPES["date"]
    return FIELD_TYPES["number"] if ref.type in NUMERIC else FIELD_TYPES["text"]


def definition_kind(definition: dict, vocabulary: dict) -> str:
    names = [name for name in definition if name in vocabulary]
    if len(names) != 1:
        raise ProjectError(config.data(*datafiles.MESSAGES_DESIGN)["templates"]["library"]["one_kind"])
    return names[0]


def pattern(name: str) -> str:
    return config.data(*datafiles.REPORT_PATTERNS)[name]
