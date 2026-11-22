from datetime import datetime, timezone

from ... import config

EXCHANGE_NAMES = ("exchange", "layout.yaml")
SCAFFOLD_FILE = "scaffold.json"
LOGOS_DIR = "_logos"
DEFAULT_LOGO_FILE = "default-logo.json"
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
INVENTORY_PROJECT = config.data(*EXCHANGE_NAMES)["inventory"]["project"]
INVENTORY_KIND = config.data(*EXCHANGE_NAMES)["inventory"]["kind"]
INVENTORY_NAME = config.data(*EXCHANGE_NAMES)["records"]["name"]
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
MCP_SECTION = "mcp"
DATA_ROOT_KEY = "data_root"
CATALOG_KEY = "catalog"
TENANT_FILE_KEY = "tenant"
TENANT_KEY = "tenant_key"
EXCHANGE_TEXTS = ("exchange", "instructions.yaml")
REFUSALS_KEY = "refusals"
NOT_SET_UP = "not_set_up"
NO_DATA_ROOT = "no_data_root"
NO_CATALOG = "no_catalog"
NO_SCAFFOLD = "no_scaffold"
NO_TENANT = "no_tenant"
MESSAGES_PATH = ("messages", "core", "catalog.yaml")


def exchange_names() -> dict:
    return config.data(*EXCHANGE_NAMES)


def messages(section: str) -> dict:
    return config.data(*MESSAGES_PATH)[section]


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
