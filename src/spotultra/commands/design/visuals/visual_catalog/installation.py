from pathlib import Path

from .....core import storage
from .....core.catalog import content as catalog_content
from .....core.catalog import install as catalog_install
from .....core.catalog import layout as catalog_layout
from .....core.catalog import packaged as catalog_packaged
from .....core.catalog import records as catalog_records
from .....core.project import REPORT_FILE
from .....errors import ProjectError
from .....exchange import layout
from ...templates.library import loading, references, terms
from . import common

MANAGED_FILES = (
    loading.MODEL_FILE,
    terms.CATALOG_FILE,
    loading.INVENTORY_FILE,
    loading.EXTENSIONS_FILE,
    REPORT_FILE,
)


def install(root: Path) -> dict:
    messages, keys = common.messages(), common.keys()
    source, home = catalog_packaged.settings_source() / catalog_layout.PREVIEW_DIR, catalog_content.preview_dir(root)
    for name in MANAGED_FILES:
        if not (source / name).is_file():
            raise ProjectError(messages["incomplete"].format(path=source / name))
    template = catalog_content.read_report_template(catalog_records.report_template_dir(root), authoring=False)
    model, library, _, warnings = loading.context(source, template["visuals"], template["rules"]["slicers"]["modes"])
    references.report(loading.mapping(source / REPORT_FILE), library)
    if (home / loading.MODEL_FILE).is_file():
        current = loading.mapping(home / loading.MODEL_FILE)
        if current.get("name") != model.name:
            raise ProjectError(messages["model_renamed"])
    files = {name: (source / name).read_bytes() for name in MANAGED_FILES}
    authoring_source = source.parent / catalog_layout.VISUAL_AUTHORING_FILE
    authoring_files = {str(authoring_source.relative_to(source.parent)): authoring_source.read_bytes()}
    for filename in loading.mapping(authoring_source)["visuals"].values():
        path = authoring_source.parent / filename
        authoring_files[str(path.relative_to(source.parent))] = path.read_bytes()
    assets = loading.mapping(source / loading.EXTENSIONS_FILE).get("assets", {})
    if not isinstance(assets, dict):
        raise ProjectError(messages["assets_mapping"])
    for name, entry in assets.items():
        if not isinstance(name, str) or not isinstance(entry, dict) or not isinstance(entry.get("file"), str):
            raise ProjectError(messages["asset_files"])
        relative = Path(entry["file"])
        path = source / relative
        if relative.is_absolute() or ".." in relative.parts or not path.resolve().is_relative_to(source.resolve()):
            raise ProjectError(messages["asset_place"])
        if not path.is_file():
            raise ProjectError(messages["asset_missing"].format(path=path))
        files[str(relative)] = path.read_bytes()
    authoring_home = catalog_install.migrate_visual_authoring(root)
    installed = []
    for name, data in files.items():
        destination = home / name
        if destination.is_file() and destination.read_bytes() == data:
            continue
        storage.atomic_write(destination, data)
        installed.append(name)
    for name, data in authoring_files.items():
        destination = authoring_home.parent / name
        if not destination.is_file() or destination.read_bytes() != data:
            storage.atomic_write(destination, data)
            installed.append(str(destination.relative_to(root)))
    shown = keys["listing"]
    return {
        shown["catalog"]: str(root),
        keys["summary"]["model_name"]: model.name,
        shown["installed"]: installed,
        **common.summary(library),
        layout.names()["result"]["warnings"]: warnings,
        shown["ok"]: True,
    }
