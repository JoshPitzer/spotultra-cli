import json
import re
import shutil
from pathlib import Path

from spotultra.core import pbip

STORED_NAME = re.compile(r"\d{4}(\.[A-Za-z0-9]{1,8})?")


def stored_layout(folder: Path) -> list[str]:
    folder = Path(folder)
    entries = sorted(p.name for p in folder.iterdir())
    assert all(p.is_file() for p in folder.iterdir()), f"{folder} holds a subfolder"
    listed = sorted(entry["file"] for entry in json.loads((folder / "parts.json").read_text())["parts"])
    assert entries == sorted([*listed, "parts.json"]), f"{folder} does not hold exactly parts.json and its listed files"
    assert all(STORED_NAME.fullmatch(name) for name in listed), f"{folder} holds a stored name outside the short form"
    return listed


def published_tree(folder: Path, tmp: Path) -> Path:
    stored_layout(folder)
    root = Path(tmp) / "published" / Path(folder).name
    assert not Path(folder).resolve().is_relative_to(root.resolve()), f"{root} would overwrite the stored item {folder}"
    if root.exists():
        shutil.rmtree(root)
    for path, data in pbip.files(Path(folder)).items():
        target = root.joinpath(*path.split("/"))
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    return root
