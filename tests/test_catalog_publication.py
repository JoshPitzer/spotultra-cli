from pathlib import Path

import pytest

from spotultra.core import storage
from spotultra.core.catalog import examples as catalog_examples
from spotultra.core.catalog import layout as catalog_layout


def test_failed_manifest_commit_preserves_existing_entries_and_removes_only_the_new_raw(catalog_root, tmp_path, monkeypatch):
    first = tmp_path / "first.png"
    first.write_bytes(b"first-image")
    stored = catalog_examples.add_example(catalog_root, first)
    before = catalog_examples.example_raw(catalog_root, stored).read_bytes()
    second = tmp_path / "second.png"
    second.write_bytes(b"second-image")
    publish = storage.atomic_json

    def fail_manifest(path, data):
        if Path(path).name == catalog_layout.EXAMPLES_MANIFEST:
            raise OSError("manifest commit failed")
        publish(path, data)

    monkeypatch.setattr(storage, "atomic_json", fail_manifest)
    with pytest.raises(OSError, match="manifest commit failed"):
        catalog_examples.add_example(catalog_root, second)
    assert catalog_examples.examples(catalog_root) == [{key: value for key, value in stored.items() if key != "examples"}]
    assert catalog_examples.example_raw(catalog_root, stored).read_bytes() == before
    raw = catalog_examples.examples_home(catalog_root) / catalog_layout.EXAMPLES_RAW_DIR
    assert sorted(raw.iterdir()) == [catalog_examples.example_raw(catalog_root, stored)]


@pytest.mark.parametrize("failure", [OSError, KeyboardInterrupt])
def test_interruption_after_manifest_publication_never_removes_the_referenced_raw(catalog_root, tmp_path, monkeypatch, failure):
    source = tmp_path / "source.png"
    source.write_bytes(b"shared-image")
    publish = storage.atomic_json

    def interrupted(path, data):
        publish(path, data)
        if Path(path).name == catalog_layout.EXAMPLES_MANIFEST:
            raise failure("interrupted after commit")

    monkeypatch.setattr(storage, "atomic_json", interrupted)
    with pytest.raises(failure, match="interrupted after commit"):
        catalog_examples.add_example(catalog_root, source)
    listed = catalog_examples.examples(catalog_root)
    assert len(listed) == 1
    assert catalog_examples.example_raw(catalog_root, listed[0]).read_bytes() == source.read_bytes()
