import json
import types
from pathlib import Path

import pytest
from PIL import Image
from test_header_stage_to_template import _cli, _record, _stage
from test_preview import Service

from spotultra.cli import app
from spotultra.commands.design.templates import preview_compare
from spotultra.commands.design.templates.preview import deploy as preview_deploy
from spotultra.core.catalog import install as catalog_install
from spotultra.core.catalog import layout as catalog_layout
from spotultra.core.catalog import roots as catalog_roots
from spotultra.errors import ServiceError
from spotultra.service import capture
from spotultra.service.capture import document
from spotultra.service.capture.session import Session

SECRET = "secret-access-token"
ADDRESS = "https://app.example.test/reportEmbed?reportId=r1"


@pytest.mark.parametrize(("system", "recorded"), [("Darwin", "macos"), ("Windows", "windows"), ("Linux", "linux"), ("Plan9", "plan9")])
def test_catalog_init_records_the_operating_system_it_ran_on(tmp_path, monkeypatch, system, recorded):
    monkeypatch.setenv("SPOTULTRA_AUTH_HOME", str(tmp_path / "dot"))
    monkeypatch.setattr(catalog_roots.platform, "system", lambda: system)
    root = Path(catalog_install.create(tmp_path, "tenant")["catalog"])
    assert catalog_roots.read(root)["os"] == recorded


def test_the_capture_page_ships_its_script_and_never_holds_the_token():
    page = document.html((1280, 720))
    assert "{{" not in page and "width:1280px;height:720px" in page and "powerbi-client" in page
    assert "<script src" not in page and SECRET not in page
    assert "report.config.accessToken = ''" in page
    call = document.start(SECRET, ADDRESS, "r1", "p1")
    assert call.startswith("capture(") and json.dumps(SECRET) in call and '"page": "p1"' in call


@pytest.mark.parametrize(
    ("scheme", "host", "allowed"),
    [
        ("https", "app.example.test", True),
        ("HTTPS", "APP.example.test", True),
        ("about", "", True),
        ("https", "evil.example.test", False),
        ("https", "app.example.test.evil.test", False),
        ("http", "app.example.test", False),
        ("data", "", False),
        ("blob", "", False),
        ("file", "", False),
    ],
)
def test_the_report_frame_may_only_load_the_embed_host(scheme, host, allowed):
    assert document.frame_allowed(scheme, host, document.embed_host(ADDRESS)) is allowed


@pytest.mark.parametrize("address", ["http://app.example.test/reportEmbed", "data:text/html,x", ""])
def test_an_insecure_embed_address_is_refused(address):
    with pytest.raises(ServiceError, match="secure embed address"):
        document.embed_host(address)


@pytest.mark.parametrize("recorded", [None, "windows", "linux"])
def test_capture_names_the_operating_systems_it_supports(tmp_path, recorded):
    assert not capture.available(recorded)
    with pytest.raises(ServiceError, match="supported: macos"):
        capture.page(recorded, SECRET, ADDRESS, "r1", "p1", (10, 10), tmp_path / "page.png")


def test_capture_hands_the_page_to_the_module_for_the_recorded_operating_system(tmp_path, monkeypatch):
    seen = {}

    def engine(name):
        seen["module"] = name
        return types.SimpleNamespace(page=lambda *given: seen.setdefault("given", given) and {"file": str(given[5])})

    monkeypatch.setattr(capture, "import_module", engine)
    out = tmp_path / "page.png"
    assert capture.page("macos", SECRET, ADDRESS, "r1", "p1", (10, 20), out) == {"file": str(out)}
    assert seen["module"].endswith("capture.macos")
    assert seen["given"] == (SECRET, ADDRESS, "r1", "p1", (10, 20), out, 3.0, 90.0)


class Engine:
    def __init__(self):
        self.ran, self.scheduled, self.stopped, self.snapshots = [], [], 0, 0

    def run(self, script):
        self.ran.append(script)

    def later(self, seconds, action):
        self.scheduled.append((seconds, action))

    def snapshot(self, done):
        self.snapshots += 1
        done([20, 10], None)

    def stop(self):
        self.stopped += 1


def _session():
    engine = Engine()
    return Session(SECRET, ADDRESS, "r1", "p1", 3.0, engine), engine


def test_the_session_passes_the_token_once_and_captures_once_after_the_page_settles(tmp_path):
    session, engine = _session()
    session.message("rendered-not")
    session.message("ready")
    session.message("ready")
    assert engine.ran == [document.start(SECRET, ADDRESS, "r1", "p1")] and session.call is None
    session.message("loaded")
    session.message("error visual one failed")
    session.message("rendered")
    session.message("rendered")
    assert [seconds for seconds, _ in engine.scheduled] == [3.0] and engine.snapshots == 0
    engine.scheduled[0][1]()
    engine.scheduled[0][1]()
    session.expire()
    assert engine.snapshots == 1 and engine.stopped == 1
    assert session.outcome(tmp_path / "p.png", 4.26) == {
        "file": str(tmp_path / "p.png"),
        "pixels": [20, 10],
        "seconds": 4.3,
        "blocked": [],
        "errors": ["visual one failed"],
    }


def test_the_session_locks_the_page_and_keeps_the_report_frame_on_the_embed_host():
    session, _ = _session()
    assert session.navigation("about", "", True) is True
    assert session.navigation("https", "app.example.test", False) is True
    assert session.navigation("about", "", False) is True
    assert session.navigation("https", "evil.example.test", True) is False
    assert session.navigation("about", "", True) is False
    assert session.navigation("data", "", False) is False
    assert session.navigation("https", "evil.example.test", False) is False
    assert session.navigation("https", "app.example.test", None) is False
    assert session.blocked == ["https://evil.example.test", "about:", "data:", "https://evil.example.test", "https://app.example.test"]


def test_a_page_that_never_renders_or_cannot_be_captured_fails_with_what_power_bi_reported(tmp_path):
    session, engine = _session()
    session.message("error TokenExpired")
    session.expire()
    session.captured([1, 1], None)
    assert engine.stopped == 1
    with pytest.raises(ServiceError, match="did not finish rendering in time: TokenExpired"):
        session.outcome(tmp_path / "p.png", 90)
    failed, _ = _session()
    failed.captured(None, "the rendered page could not be captured: reason")
    with pytest.raises(ServiceError, match="could not be captured: reason"):
        failed.outcome(tmp_path / "p.png", 1)
    with pytest.raises(ServiceError, match="secure embed address"):
        Session(SECRET, "http://app.example.test/x", "r1", "p1", 3.0, Engine())


def _previewed(catalog_root, tmp_path, monkeypatch, capsys):
    identity, stage, _ = _stage(catalog_root, tmp_path, monkeypatch, capsys)
    _record(capsys, identity)
    _cli(capsys, "example", identity, "review")
    made = _cli(capsys, "report-template", "new", "--name", "Captured", "--example", identity)
    service = Service()
    monkeypatch.setattr(preview_deploy, "fabric", service)
    monkeypatch.setattr(preview_deploy, "powerbi", service)
    _cli(capsys, "report-template", "preview", made["report_template"])
    return made["report_template"], stage


def test_compare_without_a_screenshot_captures_the_deployed_page(catalog_root, tmp_path, monkeypatch, capsys):
    template, stage = _previewed(catalog_root, tmp_path, monkeypatch, capsys)
    source = Image.open(stage / "canvas-content.png").convert("RGB")
    asked = {}

    def page(recorded, token, address, report, page_name, size, out):
        asked.update(os=recorded, token=token, address=address, page=page_name, size=tuple(size))
        source.resize((size[0] * 2, size[1] * 2)).save(out)
        return {"file": str(out), "pixels": [size[0] * 2, size[1] * 2], "seconds": 1.5, "blocked": ["data:"], "errors": []}

    monkeypatch.setattr(preview_compare.capture, "page", page)
    monkeypatch.setattr(preview_compare.powerbi, "report", lambda workspace, report: {"embedUrl": ADDRESS})
    monkeypatch.setattr(preview_compare.auth, "token", lambda audience: SECRET)
    result = _cli(capsys, "report-template", "compare", template, "--page", "Mix")
    assert asked == {"os": catalog_roots.host_os(), "token": SECRET, "address": ADDRESS, "page": result["page_id"], "size": source.size}
    shot = result["screenshot"]
    assert shot["size"] == list(source.size) and shot["canvas_box"] == [0, 0, *source.size]
    assert shot["capture"] == {"seconds": 1.5, "blocked": ["data:"], "errors": []} and "SpotUltra captured" in shot["association"]
    saved = Path(shot["file"])
    assert saved.is_file() and saved.is_relative_to(catalog_root.resolve()) and saved.name == f"{result['page_id']}.png"
    assert SECRET not in json.dumps(result) and SECRET not in Path(result["evidence"]).read_text()
    with pytest.raises(SystemExit) as invalid:
        app.main(["report-template", "compare", template, "--canvas-box", "0,0,10,10"])
    assert invalid.value.code == 2 and "supplied --screenshot" in capsys.readouterr().err


def test_compare_where_capture_is_unavailable_hands_the_user_the_link(catalog_root, tmp_path, monkeypatch, capsys):
    template, _ = _previewed(catalog_root, tmp_path, monkeypatch, capsys)
    marker = catalog_root / catalog_layout.SCAFFOLD_FILE
    marker.write_text(json.dumps({**json.loads(marker.read_text()), "os": "windows"}))
    monkeypatch.setattr(preview_compare.capture, "page", lambda *given: pytest.fail("capture must not run"))
    monkeypatch.setattr(preview_compare.powerbi, "report_url", lambda workspace, report: f"link-to-{report}")
    with pytest.raises(SystemExit) as refused:
        app.main(["report-template", "compare", template])
    message = capsys.readouterr().err
    assert refused.value.code == 2 and "operating system: windows" in message and "link-to-" in message
    assert "--screenshot" in message and "browser of your own" in message
