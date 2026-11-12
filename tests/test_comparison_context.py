import json

import pytest
from test_header_stage_to_template import TITLE, _cli, _record, _stage
from test_preview import Service

from spotultra import config
from spotultra.commands.design.example import staging as example_staging
from spotultra.commands.design.templates import comparison_context
from spotultra.commands.design.templates.preview import deploy as preview_deploy
from spotultra.commands.design.templates.preview import stored as preview_stored
from spotultra.core.catalog import content as catalog_content
from spotultra.core.catalog import layout as catalog_layout
from spotultra.core.catalog import roots as catalog_roots
from spotultra.core.catalog import templates as catalog_templates
from spotultra.errors import ProjectError


def test_comparison_traces_review_and_exact_deployed_native_children(catalog_root, tmp_path, monkeypatch, capsys):
    identity, stage, _ = _stage(catalog_root, tmp_path, monkeypatch, capsys)
    _record(capsys, identity)
    _cli(capsys, "example", identity, "review")
    made = _cli(capsys, "report-template", "new", "--name", "Reviewed header", "--example", identity)
    service = Service()
    monkeypatch.setattr(preview_deploy, "fabric", service)
    monkeypatch.setattr(preview_deploy, "powerbi", service)
    ref = made["report_template"]
    _cli(capsys, "report-template", "preview", ref)
    with config.scope({"tenant": {"id": catalog_roots.read(catalog_root)["tenant_id"]}}):
        actual = comparison_context.load(catalog_root, ref, page="Mix")
        assert actual["provenance"]["stage"] == actual["provenance"]["deployment"] == "verified"
        assert actual["provenance"]["raw_sha256"] == made["example_source"]["raw_sha256"]
        assert actual["page"] == "Mix" and actual["size"] == [500, 200]
        assert actual["warnings"] == actual["unmatched_source"] == []
        assert actual["source_canvas"].getpixel((TITLE[0], TITLE[1])) == (252, 253, 254)
        title = next(item for item in actual["components"] if item["role"] == "title")
        assert title["source_box"] == TITLE and title["mapping"] == "exact"
        header = next(item for item in actual["components"] if item["role"] == "header")
        assert sorted(item["type"] for item in header["emitted"]) == ["image", "shape", "textbox", "textbox"]
        assert header["mapping"] == "exact" and len(header["design"]["items"]) == 3
        with pytest.raises(ProjectError, match="choose a page"):
            comparison_context.load(catalog_root, ref, page="No such page")
        marker = stage / example_staging.STAGE_FILE
        original = marker.read_bytes()
        marker.write_bytes(original + b" ")
        with pytest.raises(ProjectError, match="stage differs from the promoted"):
            comparison_context.load(catalog_root, ref)
        marker.write_bytes(original)
        known = preview_stored.read(catalog_content.preview_dir(catalog_root))
        folder = catalog_content.preview_dir(catalog_root) / preview_stored.WORK_DIR / preview_stored.BUILD_DIR / known["report_build"]["folder"]
        page = folder / "definition" / "pages" / actual["page_id"] / "page.json"
        page.write_text(page.read_text() + " ")
        with pytest.raises(ProjectError, match="local preview build differs"):
            comparison_context.load(catalog_root, ref)


def test_legacy_source_must_be_explicit_and_geometry_only(catalog_root, tmp_path, monkeypatch, capsys):
    identity, _, _ = _stage(catalog_root, tmp_path, monkeypatch, capsys)
    _record(capsys, identity)
    _cli(capsys, "example", identity, "review")
    made = _cli(capsys, "report-template", "new", "--name", "Older template", "--example", identity)
    ref = made["report_template"]
    service = Service()
    monkeypatch.setattr(preview_deploy, "fabric", service)
    monkeypatch.setattr(preview_deploy, "powerbi", service)
    _cli(capsys, "report-template", "preview", ref)
    path = catalog_templates.locate_report_template(catalog_root, ref) / catalog_layout.TEMPLATE_RECORD
    record = json.loads(path.read_text())
    del record["example_source"]
    path.write_text(json.dumps(record))
    with config.scope({"tenant": {"id": catalog_roots.read(catalog_root)["tenant_id"]}}):
        home = catalog_content.preview_dir(catalog_root)
        known = preview_stored.read(home)
        del known["report_build"]
        preview_stored.write(home, known)
        with pytest.raises(ProjectError, match="--example"):
            comparison_context.load(catalog_root, ref)
        actual = comparison_context.load(catalog_root, ref, source=identity)
        assert actual["provenance"]["stage"] == actual["provenance"]["deployment"] == "unverified"
        assert all(item["mapping"] == "geometry_only" for item in actual["components"])
