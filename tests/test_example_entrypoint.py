import json
import socket

import pytest
from PIL import Image

from spotultra import cli
from spotultra.commands import catalog as catalog_cmd
from spotultra.service import auth


def test_example_guidance_and_ingestion_do_not_start_catalog_or_sign_in(catalog_root, tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(catalog_root)
    monkeypatch.setattr(catalog_cmd, "report", lambda *a: pytest.fail("local image processing must not start the build workflow"))
    monkeypatch.setattr(auth, "status", lambda: pytest.fail("local image processing must not inspect sign-in"))
    monkeypatch.setattr(auth, "_app", lambda: pytest.fail("local image processing must not create an authentication client"))
    with pytest.raises(SystemExit) as stopped:
        cli.main(["--help"])
    assert stopped.value.code == 0 and "spotultra example --steps" in " ".join(capsys.readouterr().out.split())
    with monkeypatch.context() as guidance:
        guidance.setattr("spotultra.core.catalog.resolve", lambda *a: pytest.fail("image workflow guidance must work before a catalog is resolved"))
        cli.main(["example", "--steps"])
    assert capsys.readouterr().out.startswith("# Processing an example report image")
    shared = tmp_path / "image.png"
    Image.new("RGB", (64, 48), "white").save(shared)
    cli.main(["example", "--file", str(shared), "--json"])
    result = json.loads(capsys.readouterr().out)
    assert result["pending"][0] == "canvas-content" and result["captured"] == []
    assert f"spotultra example {result['example']} canvas" in result["next"]


def test_catalog_report_reads_local_state_with_network_disabled(catalog_root, monkeypatch, capsys):
    monkeypatch.chdir(catalog_root)
    monkeypatch.setenv("SPOTULTRA_AUTH_PROVIDER", "msal")
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: pytest.fail("the catalog report must not resolve network addresses"))
    monkeypatch.setattr(auth, "_app", lambda: pytest.fail("the catalog report must not construct an authentication client"))
    home = auth._home()
    before = {path.name: (path.read_bytes(), path.stat().st_mtime_ns) for path in home.iterdir()}
    cli.main(["catalog", "--json"])
    result = json.loads(capsys.readouterr().out)
    assert result["state"]["catalog"] == str(catalog_root) and result["state"]["signed_in"] is None
    assert {path.name: (path.read_bytes(), path.stat().st_mtime_ns) for path in home.iterdir()} == before
