from datetime import datetime, timezone

CATALOG_DIR = "spotultra-catalog"
SCAFFOLD_FILE = "scaffold.json"
LOGOS_DIR = "_logos"
DEFAULT_LOGO_FILE = "default-logo.json"
HOST_SYSTEMS = {"Darwin": "macos", "Windows": "windows", "Linux": "linux"}
SCAFFOLD_VERSION = 1
README_FILE = "README.md"
TEMPLATE_FILE = "catalog.md"
VISUAL_AUTHORING_FILE = "visual-authoring/index.yaml"
INVENTORY_FILE = "inventory.json"
DATA_SOURCES_DIR = "data-sources"
CONNECTIONS_DIR = "connections"
MAPPING_FILE = "mapping.json"
REQUIREMENTS_DIR = "requirements"
PROJECTS_DIR = "projects"
SEMANTIC_MODELS_DIR = "semantic-models"
INTERACTIVE_REPORTS_DIR = "interactive-reports"
DIRS = (
    f"{DATA_SOURCES_DIR}/{CONNECTIONS_DIR}",
    REQUIREMENTS_DIR,
    f"{PROJECTS_DIR}/{SEMANTIC_MODELS_DIR}",
    f"{PROJECTS_DIR}/{INTERACTIVE_REPORTS_DIR}",
)
INVENTORY_KEYS = ("workspace_id", "item_id", "deployed_at", "refreshed_at", "model_id")
SETTINGS_DIR = "_settings"
SETTINGS_SOURCE_DIR = "settings"
SETTINGS_README = "README.md"
NAMING_FILE = "naming-conventions.yaml"
REPORT_TEMPLATES_DIR = "report-templates"
REPORT_TEMPLATES_FILE = "report-templates.json"
PALETTE_BASELINE_FILE = "palette-baseline.yaml"
TEMPLATE_RECORD = "report-template.json"
DEFAULT_TEMPLATE = "spotultra-default"
TEMPLATE_FILES = ("theme", "layout", "visuals", "rules", "power-bi-theme", "styles")
VISUALS_KIND = "visuals"
VISUAL_CATALOG_FILE = "visual-catalog.yaml"
ASSETS_DIR = "assets"
IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".svg")
EXAMPLES_DIR = "_processing/_images"
EXAMPLES_RAW_DIR = "_raw"
EXAMPLES_STAGE_DIR = "_stage"
EXAMPLES_MANIFEST = "manifest.json"
EXAMPLES_LOCKS_DIR = "_locks"
EXAMPLE_SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".webp")
PREVIEW_DIR = "preview"
NAMING_KINDS = ("semantic_model", "report", "discovery", "probe")
POINTER_FILE = "catalog.json"
KNOWN_KEY = "known"
CATALOG_ENV = "SPOTULTRA_CATALOG"
ASK = (
    "ask the user where the SpotUltra catalog should go and run `spotultra catalog init --chosen-by-user <location>`, "
    "or set SPOTULTRA_CATALOG to an existing one"
)


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
