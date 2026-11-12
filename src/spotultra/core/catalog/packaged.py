from pathlib import Path

import yaml

from ... import config
from ...errors import ProjectError
from . import content, layout


def settings_source() -> Path:
    path = config.data_root() / layout.SETTINGS_SOURCE_DIR
    if not path.is_dir():
        raise ProjectError(f"shipped settings missing: {path}")
    return path


def catalog_vocabulary() -> dict:
    path = settings_source() / layout.PREVIEW_DIR / layout.VISUAL_CATALOG_FILE
    try:
        data = yaml.safe_load(path.read_text())
    except (OSError, yaml.YAMLError) as e:
        raise ProjectError(f"{path}: cannot read the shipped visual catalog: {e}") from None
    vocabulary = data.get("vocabulary") if isinstance(data, dict) else None
    if not isinstance(vocabulary, dict) or not vocabulary:
        raise ProjectError(f"{path}: the visual catalog declares no vocabulary for the default report template")
    return vocabulary


def shipped_report_template() -> dict:
    return content.read_report_template(settings_source() / layout.REPORT_TEMPLATES_DIR / layout.DEFAULT_TEMPLATE, visuals=catalog_vocabulary())
