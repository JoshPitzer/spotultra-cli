import json
import socket
from pathlib import Path

import pytest
import yaml
from PIL import Image

from spotultra import config
from spotultra.cli import app
from spotultra.commands.setup import catalog as catalog_cmd
from spotultra.core import visual_vocabulary
from spotultra.core.catalog import content as catalog_content
from spotultra.core.catalog import layout as catalog_layout
from spotultra.core.catalog import records as catalog_records
from spotultra.core.catalog import roots as catalog_roots
from spotultra.service import auth


def test_walkthrough_topics_fit_client_output_and_keep_complete_reference(capsys, monkeypatch):
    monkeypatch.setattr(catalog_roots, "resolve", lambda *a, **kw: pytest.fail("walkthrough must work before catalog selection"))
    app.main(["example", "--steps"])
    overview = capsys.readouterr().out
    assert len(overview.encode()) <= 2048 and "--steps all" in overview
    topics = overview.split("Topics: ")[-1].strip().split(", ")
    assert {"canvas", "layers", "controls", "databars", "review", "compare"} <= set(topics)
    app.main(["example", "--steps", "all"])
    full = capsys.readouterr().out
    for topic in topics:
        app.main(["example", "--steps", topic])
        section = capsys.readouterr().out
        assert len(section.encode()) <= 2048 and section.strip().split("\n", 1)[1].strip() in full
        if topic == "databars":
            columns = json.loads(section.split("```json\n")[1].split("\n```", 1)[0])
            assert columns[0]["index"] == 1 and columns[0]["type"] == "number"
            assert "zero-based" in section and "--layer chart-area --design" in section
        if topic == "compare":
            assert "report the suspected defect" in section[:512]
    with pytest.raises(SystemExit) as stopped:
        app.main(["example", "--steps", "missing-topic"])
    assert stopped.value.code == 2 and "example --steps" in capsys.readouterr().err


def test_example_guidance_and_ingestion_do_not_start_catalog_or_sign_in(catalog_root, tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(catalog_root)
    monkeypatch.setattr(catalog_cmd, "report", lambda *a: pytest.fail("local image processing must not start the build workflow"))
    monkeypatch.setattr(auth, "status", lambda: pytest.fail("local image processing must not inspect sign-in"))
    monkeypatch.setattr(auth, "_run", lambda *a, **k: pytest.fail("local image processing must not start authentication processes"))
    monkeypatch.setattr(auth, "token", lambda *a: pytest.fail("local image processing must not acquire tokens"))
    with pytest.raises(SystemExit) as stopped:
        app.main(["--help"])
    assert stopped.value.code == 0 and "spotultra capabilities <category>" in capsys.readouterr().out
    with monkeypatch.context() as guidance:
        guidance.setattr("spotultra.core.catalog.roots.resolve", lambda *a: pytest.fail("image workflow guidance must work before a catalog is resolved"))
        app.main(["example", "--steps"])
    assert capsys.readouterr().out.startswith("# Processing an example report image")
    shared = tmp_path / "image.png"
    Image.new("RGB", (64, 48), "white").save(shared)
    app.main(["example", "--file", str(shared), "--json"])
    result = json.loads(capsys.readouterr().out)
    assert result["pending"][0] == "canvas-content" and result["captured"] == []
    assert f"spotultra example {result['example']} canvas" in result["next"]


def test_catalog_report_reads_local_state_with_network_disabled(catalog_root, monkeypatch, capsys):
    monkeypatch.chdir(catalog_root)
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: pytest.fail("the catalog report must not resolve network addresses"))
    monkeypatch.setattr(auth, "_run", lambda *a, **k: pytest.fail("the catalog report must not run authentication processes"))
    monkeypatch.setattr(auth, "token", lambda *a: pytest.fail("the catalog report must not acquire tokens"))
    home = Path(config.get("auth", "home")).expanduser()
    before = {path.name: (path.read_bytes(), path.stat().st_mtime_ns) for path in home.iterdir()}
    app.main(["catalog", "--json"])
    result = json.loads(capsys.readouterr().out)
    assert result["state"]["catalog"] == str(catalog_root) and result["state"]["signed_in"] is None
    assert {path.name: (path.read_bytes(), path.stat().st_mtime_ns) for path in home.iterdir()} == before


def test_staging_shares_one_catalog_read_per_command_without_preview_bindings(catalog_root, tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(catalog_root)
    preview = catalog_content.preview_dir(catalog_root)
    for name in ("model.yaml", "native-inventory.yaml", "report.yaml"):
        (preview / name).unlink()
    reads = []
    definitions = visual_vocabulary.definitions
    authoring = catalog_content.read_visual_authoring

    def read_definitions(path, **kwargs):
        reads.append(path)
        return definitions(path, **kwargs)

    def read_authoring(folder):
        reads.append(folder)
        return authoring(folder)

    monkeypatch.setattr(visual_vocabulary, "definitions", read_definitions)
    monkeypatch.setattr(catalog_content, "read_visual_authoring", read_authoring)

    def run(*args):
        reads.clear()
        app.main(["example", *args, "--json"])
        result = json.loads(capsys.readouterr().out)
        assert reads == [preview / visual_vocabulary.CATALOG_FILE, catalog_root / catalog_layout.SETTINGS_DIR]
        return result

    image = tmp_path / "input.png"
    for colour in ("white", "red"):
        Image.new("RGB", (64, 48), colour).save(image)
        identity = run("--file", str(image))["example"]
    assert len(run()["examples"]) == 2
    run(identity, "canvas", "--box", "0,0,64,48")
    run(identity, "background")
    brief = run(identity, "layers", "--layer", "header", "--box", "0,0,32,24")
    assert "canvas-header" not in brief["pending"] and "visual_kinds" not in brief and "visual_kinds" in brief["omitted"]
    assert list(brief["elements"]) == ["header"] and list(brief["design_choices"]) == ["header"]
    result = run(identity, "render", "--full")
    assert "legacy_card" in result["visual_kinds"]
    assert "relative" in result["slicer_modes"]
    rules_path = catalog_records.report_template_dir(catalog_root) / "rules.yaml"
    rules = yaml.safe_load(rules_path.read_text())
    rules["slicers"]["modes"]["region_menu"] = "Dropdown"
    rules_path.write_text(yaml.safe_dump(rules))
    assert "region_menu" in run(identity)["slicer_modes"]
