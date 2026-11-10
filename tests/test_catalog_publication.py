import json
from pathlib import Path

import pytest

from spotultra.core import catalog, storage


def test_failed_manifest_commit_preserves_existing_entries_and_removes_only_the_new_raw(catalog_root, tmp_path, monkeypatch):
    first = tmp_path / "first.png"
    first.write_bytes(b"first-image")
    stored = catalog.add_example(catalog_root, first)
    before = catalog.example_raw(catalog_root, stored).read_bytes()
    second = tmp_path / "second.png"
    second.write_bytes(b"second-image")
    publish = storage.atomic_json

    def fail_manifest(path, data):
        if Path(path).name == catalog.EXAMPLES_MANIFEST:
            raise OSError("manifest commit failed")
        publish(path, data)

    monkeypatch.setattr(storage, "atomic_json", fail_manifest)
    with pytest.raises(OSError, match="manifest commit failed"):
        catalog.add_example(catalog_root, second)
    assert catalog.examples(catalog_root) == [{key: value for key, value in stored.items() if key != "examples"}]
    assert catalog.example_raw(catalog_root, stored).read_bytes() == before
    raw = catalog.examples_home(catalog_root) / catalog.EXAMPLES_RAW_DIR
    assert sorted(raw.iterdir()) == [catalog.example_raw(catalog_root, stored)]


def test_failed_pointer_commit_keeps_old_roots_and_releases_transaction(catalog_root, tmp_path, monkeypatch):
    location = tmp_path / "second"
    location.mkdir()
    second = Path(catalog.create(location, "tenant")["catalog"])
    pointer = catalog._pointer_path()
    catalog.remember(catalog_root)
    before = pointer.read_bytes()
    publish = storage.atomic_json

    def fail_pointer(path, data):
        if Path(path) == pointer:
            raise OSError("pointer commit failed")
        publish(path, data)

    monkeypatch.setattr(storage, "atomic_json", fail_pointer)
    with pytest.raises(OSError, match="pointer commit failed"):
        catalog.remember(second)
    assert pointer.read_bytes() == before
    monkeypatch.setattr(storage, "atomic_json", publish)
    catalog.remember(second)
    data = json.loads(pointer.read_text())
    assert {entry["catalog"] for entry in data[catalog.KNOWN_KEY]} == {str(catalog_root), str(second)}


@pytest.mark.parametrize("failure", [OSError, KeyboardInterrupt])
def test_interruption_after_manifest_publication_never_removes_the_referenced_raw(catalog_root, tmp_path, monkeypatch, failure):
    source = tmp_path / "source.png"
    source.write_bytes(b"shared-image")
    publish = storage.atomic_json

    def interrupted(path, data):
        publish(path, data)
        if Path(path).name == catalog.EXAMPLES_MANIFEST:
            raise failure("interrupted after commit")

    monkeypatch.setattr(storage, "atomic_json", interrupted)
    with pytest.raises(failure, match="interrupted after commit"):
        catalog.add_example(catalog_root, source)
    listed = catalog.examples(catalog_root)
    assert len(listed) == 1
    assert catalog.example_raw(catalog_root, listed[0]).read_bytes() == source.read_bytes()
