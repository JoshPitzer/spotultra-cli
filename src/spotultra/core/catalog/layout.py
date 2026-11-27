from ... import config, datafiles

_FILES = config.data(*datafiles.EXCHANGE_LAYOUT)["catalog_files"]
SCAFFOLD_FILE = _FILES["scaffold"]
LOGOS_DIR = _FILES["logos"]
DEFAULT_LOGO_FILE = _FILES["default_logo"]
SCAFFOLD_VERSION = config.data(*datafiles.CATALOG_LIMITS)["scaffold_version"]
README_FILE = _FILES["readme"]
VISUAL_AUTHORING_FILE = _FILES["visual_authoring_index"]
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
INVENTORY_KEYS = tuple(
    config.data(*datafiles.EXCHANGE_LAYOUT)["records"][key] for key in ("workspace_id", "item_id", "deployed_at", "refreshed_at", "model_id")
)
INVENTORY_PROJECT = config.data(*datafiles.EXCHANGE_LAYOUT)["inventory"]["project"]
INVENTORY_KIND = config.data(*datafiles.EXCHANGE_LAYOUT)["inventory"]["kind"]
INVENTORY_NAME = config.data(*datafiles.EXCHANGE_LAYOUT)["records"]["name"]
SETTINGS_DIR = _FILES["settings"]
SETTINGS_SUFFIX = _FILES["settings_suffix"]
SETTINGS_README = _FILES["settings_readme"]
NAMING_FILE = _FILES["naming"]
DISCOVERY_FILE = _FILES["discovery"]
REPORT_TEMPLATES_DIR = _FILES["report_templates_dir"]
REPORT_TEMPLATES_FILE = _FILES["report_templates"]
PALETTE_BASELINE_FILE = _FILES["palette_baseline"]
TEMPLATE_RECORD = _FILES["template_record"]
DEFAULT_TEMPLATE = _FILES["default_template"]
TEMPLATE_FILES = tuple(_FILES["template_files"])
VISUALS_KIND = _FILES["visuals_kind"]
VISUAL_CATALOG_FILE = _FILES["visual_catalog"]
ASSETS_DIR = _FILES["assets"]
IMAGE_SUFFIXES = tuple(_FILES["image_suffixes"].values())
EXAMPLES_DIR = _FILES["examples"]
EXAMPLES_RAW_DIR = _FILES["examples_raw"]
EXAMPLES_STAGE_DIR = _FILES["examples_stage"]
EXAMPLES_MANIFEST = _FILES["examples_manifest"]
EXAMPLES_LOCKS_DIR = _FILES["examples_locks"]
EXAMPLE_SUFFIXES = tuple(_FILES["example_suffixes"].values())
PREVIEW_DIR = _FILES["preview"]
THEME_KIND = _FILES["theme_kind"]
STAND_INS_FILE = _FILES["stand_ins"]
NATIVE_INVENTORY_FILE = _FILES["native_inventory"]
NATIVE_EXTENSIONS_FILE = _FILES["native_extensions"]
PROFILING_DIR = _FILES["profiling"]
PROFILING_SHIPPED_DIR = _FILES["profiling_shipped"]
PROFILING_USER_DIR = _FILES["profiling_user"]
PROFILING_MANIFEST = _FILES["profiling_manifest"]
PROFILING_EXTENSION = _FILES["profiling_extension"]
PNG_SUFFIX = _FILES["image_suffixes"]["png"]
SVG_SUFFIX = _FILES["image_suffixes"]["svg"]
NAMING_KINDS = tuple(config.data(*datafiles.EXCHANGE_KINDS))
KIND_ROLES = config.data(*datafiles.EXCHANGE_LAYOUT)["naming_kinds"]
MODEL_KIND = KIND_ROLES["model"]
REPORT_KIND = KIND_ROLES["report"]
DISCOVERY_KIND = KIND_ROLES["discovery"]
PROBE_KIND = KIND_ROLES["probe"]
VISUAL_AUTHORING_CACHE = config.data(*datafiles.CATALOG_LIMITS)["visual_authoring_cache"]
MCP_SECTION = "mcp"
DATA_ROOT_KEY = "data_root"
CATALOG_KEY = "catalog"
TENANT_FILE_KEY = "tenant"
TENANT_KEY = "tenant_key"
REFUSALS_KEY = "refusals"
NOT_SET_UP = "not_set_up"
NO_DATA_ROOT = "no_data_root"
NO_CATALOG = "no_catalog"
NO_SCAFFOLD = "no_scaffold"
NO_TENANT = "no_tenant"


def exchange_names() -> dict:
    return config.data(*datafiles.EXCHANGE_LAYOUT)


def messages(section: str) -> dict:
    return config.data(*datafiles.MESSAGES_CORE_CATALOG)[section]


def not_found(path) -> str:
    return config.data(*datafiles.MESSAGES_COMMON)["files"]["not_found"].format(path=path)


def not_mapping(path) -> str:
    return config.data(*datafiles.MESSAGES_COMMON)["files"]["not_mapping"].format(path=path)


def invalid_json(path, error) -> str:
    return config.data(*datafiles.MESSAGES_COMMON)["files"]["invalid_json"].format(path=path, error=error)
