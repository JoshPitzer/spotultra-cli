import hashlib
import shutil

import pytest

from spotultra import config
from spotultra.commands.design.templates import report_template
from spotultra.core import settings
from spotultra.core.catalog import install, layout, records
from spotultra.errors import ProjectError


def hashes(home):
    return {str(p.relative_to(home)): hashlib.sha256(p.read_bytes()).hexdigest() for p in home.rglob("*") if p.is_file()}


def test_templates_use_data_folder_and_keep_catalog_authoring(catalog_root):
    home = records.report_templates_dir(catalog_root)
    assert home == catalog_root.parent / "_templates" / "interactive-reports"
    assert not (catalog_root / layout.SETTINGS_DIR / layout.REPORT_TEMPLATES_DIR).exists()
    template = settings.report_template(catalog_root)
    assert template["visual_authoring"]
    assert report_template.check(catalog_root, None)[0]["ok"]
    assert records.report_template_dir(catalog_root).parent == home


def test_catalog_init_migrates_legacy_templates_byte_for_byte(catalog_root):
    home = records.report_templates_dir(catalog_root)
    made = report_template.run("new", None, name="Custom", default=True)
    (home / made["report_template"] / "assets" / "mark.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg"/>')
    before = hashes(home)
    legacy = catalog_root / layout.SETTINGS_DIR / layout.REPORT_TEMPLATES_DIR
    home.rename(legacy)
    result = install.create()
    assert not legacy.exists()
    assert hashes(home) == before
    assert records.report_template_dir(catalog_root).name == made["report_template"]
    assert str(home / layout.REPORT_TEMPLATES_FILE) in result["added"]
    assert report_template.check(catalog_root, None)
    install.create()
    assert hashes(home) == before


def test_catalog_init_refuses_to_merge_two_template_stores(catalog_root):
    home = records.report_templates_dir(catalog_root)
    legacy = catalog_root / layout.SETTINGS_DIR / layout.REPORT_TEMPLATES_DIR
    shutil.copytree(home, legacy)
    before = hashes(home)
    with pytest.raises(ProjectError, match="Report templates exist in both"):
        install.create(force=True)
    assert hashes(home) == hashes(legacy) == before


def test_templates_find_authoring_in_a_configured_catalog_name(catalog_root):
    renamed = catalog_root.with_name("custom-catalog")
    catalog_root.rename(renamed)
    with config.scope({"mcp": {"catalog": renamed.name}}):
        assert settings.report_template(renamed)["visual_authoring"]
        assert report_template.check(renamed, None)[0]["ok"]
