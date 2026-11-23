from datetime import datetime, timezone

from ... import config

EXCHANGE_NAMES = ("exchange", "layout.yaml")
KINDS_NAMES = ("exchange", "kinds.yaml")
LIMITS_PATH = ("catalog", "limits.yaml")
_FILES = config.data(*EXCHANGE_NAMES)["catalog_files"]
SCAFFOLD_FILE = _FILES["scaffold"]
LOGOS_DIR = "_logos"
DEFAULT_LOGO_FILE = "default-logo.json"
SCAFFOLD_VERSION = 1
README_FILE = _FILES["readme"]
TEMPLATE_FILE = "catalog.md"
VISUAL_AUTHORING_FILE = "visual-authoring/index.yaml"
INVENTORY_FILE = _FILES["inventory"]
DATA_SOURCES_DIR = _FILES["data_sources"]
CONNECTIONS_DIR = _FILES["connections"]
MAPPING_FILE = _FILES["mapping"]
DATA_SOURCE_FILE = _FILES["data_source"]
REQUIREMENTS_DIR = _FILES["requirements"]
PROJECTS_DIR = _FILES["projects"]
SEMANTIC_MODELS_DIR = _FILES["semantic_models"]
INTERACTIVE_REPORTS_DIR = _FILES["interactive_reports"]
DIRS = (
    f"{DATA_SOURCES_DIR}/{CONNECTIONS_DIR}",
    REQUIREMENTS_DIR,
    f"{PROJECTS_DIR}/{SEMANTIC_MODELS_DIR}",
    f"{PROJECTS_DIR}/{INTERACTIVE_REPORTS_DIR}",
)
INVENTORY_KEYS = tuple(config.data(*EXCHANGE_NAMES)["records"][key] for key in ("workspace_id", "item_id", "deployed_at", "refreshed_at", "model_id"))
INVENTORY_PROJECT = config.data(*EXCHANGE_NAMES)["inventory"]["project"]
INVENTORY_KIND = config.data(*EXCHANGE_NAMES)["inventory"]["kind"]
INVENTORY_NAME = config.data(*EXCHANGE_NAMES)["records"]["name"]
SETTINGS_DIR = _FILES["settings"]
SETTINGS_SOURCE_DIR = "settings"
SETTINGS_README = "README.md"
NAMING_FILE = "naming-conventions.yaml"
REPORT_TEMPLATES_DIR = "report-templates"
REPORT_TEMPLATES_FILE = _FILES["report_templates"]
PALETTE_BASELINE_FILE = _FILES["palette_baseline"]
TEMPLATE_RECORD = _FILES["template_record"]
DEFAULT_TEMPLATE = "spotultra-default"
TEMPLATE_FILES = ("theme", "layout", "visuals", "rules", "power-bi-theme", "styles")
VISUALS_KIND = "visuals"
VISUAL_CATALOG_FILE = "visual-catalog.yaml"
ASSETS_DIR = _FILES["assets"]
IMAGE_SUFFIXES = tuple(_FILES["image_suffixes"].values())
EXAMPLES_DIR = _FILES["examples"]
EXAMPLES_RAW_DIR = _FILES["examples_raw"]
EXAMPLES_STAGE_DIR = _FILES["examples_stage"]
EXAMPLES_MANIFEST = _FILES["examples_manifest"]
EXAMPLES_LOCKS_DIR = _FILES["examples_locks"]
EXAMPLE_SUFFIXES = tuple(_FILES["example_suffixes"].values())
PREVIEW_DIR = "preview"
NAMING_KINDS = tuple(config.data(*KINDS_NAMES))
VISUAL_AUTHORING_CACHE = config.data(*LIMITS_PATH)["visual_authoring_cache"]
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
CLI_MESSAGES = ("messages", "cli.yaml")
DESIGN_MESSAGES = ("messages", "design.yaml")


def exchange_names() -> dict:
    return config.data(*EXCHANGE_NAMES)


def messages(section: str) -> dict:
    return config.data(*MESSAGES_PATH)[section]


def not_found(path) -> str:
    return config.data(*DESIGN_MESSAGES)["templates"]["assignments"]["not_found"].format(path=path)


def not_mapping(path) -> str:
    return config.data(*CLI_MESSAGES)["help"]["not_mapping"].format(path=path)


def json_indent() -> int:
    return exchange_names()["output"]["json_indent"]


def now() -> str:
    times = exchange_names()["time_format"]
    return datetime.now(timezone.utc).isoformat(timespec=times["record_timespec"]).replace(times["utc_offset"], times["utc_suffix"])
