import json
from pathlib import Path

import pytest
from pbip_test_support import published_tree, stored_layout

from spotultra.core import pbip, storage
from spotultra.core.model import tmdl
from spotultra.core.model.semantic import Column, Model, Table
from spotultra.errors import ProjectError

SOURCE_M = 'let\n    Source = Sql.Database("srv", "db")\nin\n    Source'
LONG = "definition/pages/" + "p01_" + "a" * 46 + "/visuals/" + "v01_" + "b" * 46 + "/visual.json"


def _files() -> dict[str, bytes]:
    return {"definition.pbir": b"{}", LONG: b'{"visual": 1}', "StaticResources/RegisteredResources/logo.png": b"\x89PNG"}


def test_an_item_round_trips_through_short_names_and_its_parts_list(tmp_path):
    folder = storage.write_item(tmp_path / "Report", _files(), "Report", "Sales Report")
    assert storage.read_item(folder) == ("Report", "Sales Report", _files())
    assert pbip.identify(folder) == ("Report", "Sales Report")
    assert pbip.files(folder) == _files()


def test_stored_paths_stay_one_level_deep_and_short_however_long_the_published_path(tmp_path):
    folder = storage.write_item(tmp_path / "Report", _files(), "Report", "Sales Report")
    stored = stored_layout(folder)
    assert len(LONG) > 120
    assert max(len(name) for name in stored) <= len("0000.") + 8
    assert all(p.parent == folder for p in folder.iterdir())


def test_stored_names_keep_a_plain_suffix_and_drop_an_unusual_one(tmp_path):
    folder = storage.write_item(tmp_path / "Item", {"a/b.tmdl": b"1", "c/d.json": b"2", "e/f.not-plain": b"3", "g/noext": b"4"})
    listed = {entry["path"]: entry["file"] for entry in json.loads((folder / "parts.json").read_text())["parts"]}
    assert listed == {"a/b.tmdl": "0001.tmdl", "c/d.json": "0002.json", "e/f.not-plain": "0003", "g/noext": "0004"}


def test_a_payload_list_without_type_or_name_lists_only_the_parts(tmp_path):
    folder = storage.write_item(tmp_path / "Report", {"definition.pbir": b"{}"})
    assert set(json.loads((folder / "parts.json").read_text())) == {"parts"}
    assert storage.read_item(folder) == (None, None, {"definition.pbir": b"{}"})


def test_writing_an_item_again_replaces_every_earlier_file(tmp_path):
    folder = storage.write_item(tmp_path / "Report", _files(), "Report", "Sales Report")
    storage.write_item(folder, {"definition.pbir": b"{}"}, "Report", "Sales Report")
    assert sorted(p.name for p in folder.iterdir()) == ["0001.pbir", "parts.json"]
    assert pbip.files(folder) == {"definition.pbir": b"{}"}


@pytest.mark.parametrize("path", ["../escape.json", "/absolute.json", "back\\slash.json", "a//b.json", "./here.json", ""])
def test_a_published_path_that_could_leave_the_item_is_refused_when_written(tmp_path, path):
    with pytest.raises(ProjectError):
        storage.write_item(tmp_path / "Report", {path: b"{}"}, "Report", "Sales Report")


@pytest.mark.parametrize(
    "parts",
    [
        [{"path": "../escape.json", "file": "0001.json"}],
        [{"path": "a.json", "file": "0001.json"}, {"path": "a.json", "file": "0001.json"}],
        [{"path": "a.json", "file": "missing.json"}],
        [{"path": "a.json", "file": "../0001.json"}],
        [{"path": "a.json"}],
        [{"path": "a.json", "file": "0001.json"}, {"path": "b.json", "file": "0001.json"}],
        [{"path": "a.json", "file": "parts.json"}],
        ["0001.json"],
    ],
)
def test_a_damaged_parts_list_is_refused_when_read(tmp_path, parts):
    folder = tmp_path / "Report"
    folder.mkdir()
    (folder / "0001.json").write_bytes(b"{}")
    (folder / "parts.json").write_text(json.dumps({"type": "Report", "name": "Sales", "parts": parts}))
    with pytest.raises(ProjectError):
        pbip.files(folder)


def test_a_parts_list_that_is_not_an_object_is_refused_with_the_rebuild_message(tmp_path):
    folder = tmp_path / "Report"
    folder.mkdir()
    (folder / "parts.json").write_text("[1, 2]")
    with pytest.raises(ProjectError, match=r"not a JSON object.*build it again"):
        pbip.identify(folder)


@pytest.mark.parametrize(
    ("manifest", "said"),
    [
        ({"type": "Report", "name": "", "parts": []}, "type and name"),
        ({"type": "Report", "name": "Sales"}, "list of objects"),
        ({"parts": [{"path": "a.json", "file": "0001.json"}, {"path": "a.json", "file": "0002.json"}]}, "listed twice"),
        ({"parts": [{"path": "../a.json", "file": "0001.json"}]}, "not a relative path"),
    ],
)
def test_a_damaged_parts_list_says_what_is_wrong(tmp_path, manifest, said):
    folder = tmp_path / "Report"
    folder.mkdir()
    (folder / "parts.json").write_text(json.dumps(manifest))
    with pytest.raises(ProjectError, match=said):
        pbip.files(folder)


@pytest.mark.parametrize("name", ["", 5, ["Sales"]])
def test_an_item_name_that_is_empty_or_not_text_is_refused_when_built_not_after(tmp_path, name):
    with pytest.raises(ProjectError, match="non-empty text"):
        pbip.store(tmp_path, "report", name, {"definition.pbir": b"{}"})
    assert not (tmp_path / "Report").exists()


def test_the_same_published_path_added_twice_is_refused_rather_than_overwritten():
    files = storage.ItemFiles()
    files.add(Path("definition") / "report.json", b"{}")
    with pytest.raises(ProjectError):
        files.add("definition/report.json", b"{}")


def test_a_missing_parts_list_names_the_folder_and_asks_for_a_rebuild(tmp_path):
    folder = tmp_path / "Report"
    folder.mkdir()
    with pytest.raises(ProjectError, match=r"parts\.json"):
        pbip.identify(folder)


def test_an_unknown_item_type_is_not_identified(tmp_path):
    folder = storage.write_item(tmp_path / "Item", {"a.json": b"{}"}, "Spreadsheet", "Sales")
    with pytest.raises(ValueError):
        pbip.identify(folder)


def test_the_model_builder_stores_its_item_under_its_type_with_the_model_name_in_the_list(tmp_path):
    model = Model("Sales Model", [Table("Orders", SOURCE_M, [Column("Id", "int64")])])
    folder = tmdl.write(model, tmp_path)
    assert folder == pbip.folder(tmp_path, "semantic_model") == tmp_path / "SemanticModel"
    assert pbip.identify(folder) == ("SemanticModel", "Sales Model")
    tree = published_tree(folder, tmp_path / "tree")
    assert (tree / "definition" / "tables" / "Orders.tmdl").is_file()
    assert Path(tree).name == "SemanticModel"
