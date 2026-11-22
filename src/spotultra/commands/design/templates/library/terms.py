from ..... import config
from .....core import visual_vocabulary
from .....errors import ProjectError

NUMERIC = ("int64", "double", "decimal")
CATALOG_FILE = visual_vocabulary.CATALOG_FILE
MESSAGES_DIR = "messages"
MESSAGES_FILE = "design.yaml"


def mode_identity(value) -> tuple[str, str | None]:
    if isinstance(value, dict) and value.get("visual"):
        return value["visual"], None
    native = value.get("mode") if isinstance(value, dict) else value
    return "slicer", str(native).casefold() if native else None


def field_type(ref) -> str:
    return "date" if ref.type == "dateTime" else "number" if ref.type in NUMERIC else "text"


def definition_kind(definition: dict, vocabulary: dict) -> str:
    names = [name for name in definition if name in vocabulary]
    if len(names) != 1:
        raise ProjectError(config.data(MESSAGES_DIR, MESSAGES_FILE)["templates"]["library"]["one_kind"])
    return names[0]
