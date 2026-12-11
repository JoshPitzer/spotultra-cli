import json
import textwrap

import pytest

from spotultra.commands.shared.publish import loading
from spotultra.core.project import load
from spotultra.errors import SpecError


def project(project_dir, model: str, project: str, profile: list):
    (project_dir / "spotultra.yaml").write_text(project)
    (project_dir / "model.yaml").write_text(textwrap.dedent(model).lstrip("\n"))
    folder = project_dir / ".spotultra" / "discovery"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "profile.json").write_text(json.dumps({"tables": profile}))
    return load(project_dir)


def built(project_dir, model: str, project_text: str, profile: list):
    return loading.load_model(project(project_dir, model, project_text, profile))


def errors(project_dir, model: str, project_text: str, profile: list) -> list[str]:
    with pytest.raises(SpecError) as e:
        built(project_dir, model, project_text, profile)
    return str(e.value).splitlines()
