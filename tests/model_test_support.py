import json
import textwrap

from text_test_support import ENCODING

from spotultra.core.project import load

SQL_PROJECT = "name: Shop\nworkspace: W\nsource: {template: sql, params: {Server: srv, Database: db}}\n"


def _project(project_dir, model: str, project: str = SQL_PROJECT, profile: list[dict] | None = None):
    (project_dir / "spotultra.yaml").write_text(project)
    (project_dir / "model.yaml").write_text(textwrap.dedent(model), encoding=ENCODING)
    if profile is not None:
        folder = project_dir / ".spotultra" / "discovery"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "profile.json").write_text(json.dumps({"tables": profile}))
    return load(project_dir)
