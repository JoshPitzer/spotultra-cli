import hashlib
import shutil
from pathlib import Path

import pytest

from spotultra.commands.design.visuals.visual_catalog import installation
from spotultra.core import settings, visual_vocabulary
from spotultra.core.catalog import content, install, layout
from spotultra.errors import ProjectError


def hashes(home):
    return {str(p.relative_to(home)): hashlib.sha256(p.read_bytes()).hexdigest() for p in home.rglob("*") if p.is_file()}


def legacy_dir(root):
    return root / layout.SETTINGS_DIR / Path(layout.VISUAL_AUTHORING_FILE).parent


def test_authoring_uses_catalog_capabilities(catalog_root):
    home = content.visual_authoring_dir(catalog_root)
    assert home == catalog_root / "capabilities" / "interactive-reports" / "visual-authoring"
    assert (home / "index.yaml").is_file()
    assert not legacy_dir(catalog_root).exists()
    assert settings.report_template(catalog_root)["visual_authoring"]
    assert visual_vocabulary.read(catalog_root).authoring


def test_catalog_init_migrates_customized_capabilities_without_rewriting(catalog_root):
    home = content.visual_authoring_dir(catalog_root)
    target = home / "treemap.yaml"
    target.write_text(target.read_text().replace("Treemap", "Custom Treemap"))
    before = hashes(home)
    home.rename(legacy_dir(catalog_root))
    result = install.create()
    assert hashes(home) == before
    assert not legacy_dir(catalog_root).exists()
    assert str(home / "index.yaml") in result["added"]
    install.create()
    assert hashes(home) == before


def test_catalog_init_refuses_two_authoring_directories(catalog_root):
    home = content.visual_authoring_dir(catalog_root)
    shutil.copytree(home, legacy_dir(catalog_root))
    before = hashes(home)
    with pytest.raises(ProjectError, match="Visual authoring definitions exist in both"):
        install.create(force=True)
    assert hashes(home) == hashes(legacy_dir(catalog_root)) == before


def test_explicit_visual_catalog_install_migrates_the_old_directory(catalog_root):
    home = content.visual_authoring_dir(catalog_root)
    before = hashes(home)
    home.rename(legacy_dir(catalog_root))
    assert installation.install(catalog_root)["ok"]
    assert hashes(home) == before
    assert not legacy_dir(catalog_root).exists()
