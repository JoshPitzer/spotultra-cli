import sys
from pathlib import Path

from .... import config, datafiles, textfiles
from ....core import connection as core_connection
from ....core import library, project, requirement
from ....core.catalog import layout as catalog_layout
from ....core.catalog import mapping as catalog_mapping
from ....core.catalog import roots as catalog_roots
from ....exchange import layout
from ...sources.connection import summaries


def brief(found: dict, context: dict) -> str | None:
    folder = context.get("project")
    if not folder:
        return None
    names = layout.names()
    root = Path(found[names["catalog_report"]["catalog"]])
    settings = project.settings(Path(folder))
    config_keys = spec = library.spec_keys()[project.PROJECT_FILE]
    project_id = settings.get(config_keys["project"])
    rid = settings.get(spec["requirement"]) or context.get("requirement")
    home = root / catalog_layout.REQUIREMENTS_DIR / rid if rid else None
    ids = settings.get(spec["data_sources"]) or (requirement.named_sources(home) if home and home.is_dir() else [])
    mapping = catalog_mapping.mapping(root)
    tenant = catalog_roots.tenant(required=False)
    profiles = [
        core_connection.home(root, cid) / project.PROFILE_FILE
        for ds in ids
        for cid in catalog_mapping.usable_connections(root, ds, tenant, mapping)
        if summaries.profiled(root, cid)
    ]
    report_project = (
        bool(settings.get(config_keys["model"])) or (root / catalog_layout.PROJECTS_DIR / catalog_layout.INTERACTIVE_REPORTS_DIR / str(project_id)).is_dir()
    )
    return (
        textfiles.read(config.data_root().joinpath(*(datafiles.CATALOG_BRIEF_REPORT if report_project else datafiles.CATALOG_BRIEF)))
        .format(
            requirement_path=str(home) if home else "(none)",
            source_paths=", ".join(f"`{root / catalog_layout.DATA_SOURCES_DIR / ds}`" for ds in ids) or "(none)",
            profile_paths=", ".join(f"`{p}`" for p in profiles) or "(none yet)",
            project_folder=folder,
            spotultra=str(Path(sys.argv[0]).resolve()),
            model=settings.get(config_keys["model"]) or "(see spotultra.yaml)",
            workspace=settings.get(config_keys["model_workspace"]) or settings.get(config_keys["workspace"]) or "(see spotultra.yaml)",
        )
    )
