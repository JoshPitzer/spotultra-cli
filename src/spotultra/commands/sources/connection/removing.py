import sys
from pathlib import Path

from .... import config
from ....core import connection, raw
from ....core.catalog.layout import DISCOVERY_KIND, MAPPING_FILE, PROBE_KIND
from ....errors import ProjectError
from ....exchange import layout
from ...shared import target
from . import kit_kept, messages, temporary, tenant_work


def remove(root: Path, connection_id: str, work: target.Work) -> dict:
    folder = connection.home(root, connection_id)
    record = folder / connection.RECORD_FILE
    texts, shown = messages.texts(), layout.names()["result"]
    if not record.is_file() and not connection.mapped(root, connection_id):
        raise ProjectError(texts["remove_unknown"].format(connection=connection_id, mapping=MAPPING_FILE))
    holder = tenant_work.holder(folder)
    deleted, forgotten = [], []
    for kind in (PROBE_KIND, DISCOVERY_KIND):
        found = target.own(holder, kind)
        if found is None:
            continue
        done = temporary.delete(holder, work, found)
        print(
            texts["removed_temporary" if done else "forgotten_temporary"].format(kind=kind, model=found.model_id, workspace=found.workspace_id), file=sys.stderr
        )
        (deleted if done else forgotten).append(found.model_id)
    left = kit_kept.left(root, connection_id, raw.read_json(record) if record.is_file() else {})
    had_folder = folder.is_dir()
    names = connection.forget(root, connection_id)
    mapping = (
        texts["removed_mapped"].format(names=config.listed(names), mapping=MAPPING_FILE) if names else texts["removed_unmapped"].format(mapping=MAPPING_FILE)
    )
    place = texts["removed_folder"].format(folder=folder) if had_folder else texts["removed_no_folder"].format(mapping=MAPPING_FILE)
    return {
        shown["connection"]: connection_id,
        shown["data_source"]: names,
        shown["deleted"]: deleted,
        **({shown["forgotten"]: forgotten} if forgotten else {}),
        **({shown["removed_folders"]: str(folder)} if had_folder else {}),
        **({shown["left_items"]: left} if left else {}),
        shown["next"]: texts["next_removed"].format(mapping=mapping, folder=place),
    }
