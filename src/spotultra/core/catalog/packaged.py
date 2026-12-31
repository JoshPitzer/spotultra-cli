from pathlib import Path

import yaml

from ... import config, datafiles, yamltext
from ...errors import ProjectError
from . import content, layout


def settings_source() -> Path:
    path = config.data_root().joinpath(*datafiles.SETTINGS_FOLDER)
    if not path.is_dir():
        raise ProjectError(layout.not_found(path))
    return path


def report_templates_source() -> Path:
    return config.resource(*datafiles.REPORT_TEMPLATES_FOLDER)


def preview_source() -> Path:
    return config.resource(*datafiles.PREVIEW_FOLDER)


def visual_authoring_source() -> Path:
    return config.resource(*datafiles.VISUAL_AUTHORING_FOLDER)


def profiling_source() -> Path:
    return config.resource(*datafiles.PROFILING_FOLDER)


def catalog_vocabulary() -> dict:
    path = preview_source() / layout.VISUAL_CATALOG_FILE
    try:
        data = yamltext.read(path)
    except (OSError, yaml.YAMLError) as e:
        raise ProjectError(layout.messages("packaged")["unreadable"].format(path=path, error=e)) from None
    vocabulary = data.get("vocabulary") if isinstance(data, dict) else None
    if not isinstance(vocabulary, dict) or not vocabulary:
        raise ProjectError(layout.messages("packaged")["no_vocabulary"].format(path=path))
    return vocabulary


def shipped_report_template() -> dict:
    return content.read_report_template(report_templates_source() / layout.DEFAULT_TEMPLATE, visuals=catalog_vocabulary())
