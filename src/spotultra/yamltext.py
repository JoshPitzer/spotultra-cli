from pathlib import Path

import yaml

from . import textfiles

LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


def load(text: str):
    return yaml.load(text, Loader=LOADER)


def read(path: Path):
    return load(textfiles.read(path))
