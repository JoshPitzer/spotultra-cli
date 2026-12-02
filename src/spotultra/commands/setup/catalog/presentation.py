import yaml

from .... import config, datafiles, textfiles, yamltext
from ....core.catalog import roots as catalog_roots
from ....exchange import layout
from .briefing import brief
from .inventory import state
from .planning import plan


def steps() -> str:
    return textfiles.read(config.data_root().joinpath(*datafiles.CATALOG_STEPS))


def next_texts() -> dict:
    return yamltext.read(config.data_root().joinpath(*datafiles.CATALOG_NEXT)) or {}


def _text(key: str, context: dict) -> str:
    texts = next_texts()
    words = {
        "undocumented": "",
        "requirement": "",
        "title": "",
        "project": "",
        "data_source": "",
        "connections": "",
        "model": "",
        "workspace": "",
        "model_name": "",
        "tenant": _tenant(),
        **{k: v for k, v in context.items() if isinstance(v, str)},
    }
    return str(texts.get(key, key)).format(**words)


def _tenant() -> str:
    return catalog_roots.tenant(required=False) or layout.texts()["catalog_placeholders"]["tenant"]


def report(as_json: bool = False):
    found = state()
    key, context = plan(found)
    following = _text(key, context)
    names = layout.names()
    report_keys = names["catalog_report"]
    if key in ("no_project", "no_report_project"):
        found[report_keys["next_project"]] = context["next_project"]
    if key == "build":
        found[report_keys["build"]] = {report_keys["project"]: context["project"], report_keys["requirement"]: context["requirement"]}
    handoff = brief(found, context) if key == "build" else None
    if as_json:
        return {
            report_keys["instructions"]: steps(),
            report_keys["state"]: found,
            names["result"]["next"]: following,
            **({report_keys["brief"]: handoff} if handoff else {}),
        }
    texts = config.data(*datafiles.MESSAGES_SETUP)["catalog"]
    text = texts["report"].format(
        steps=steps(), state=yaml.safe_dump(found, sort_keys=False, allow_unicode=True, width=names["output"]["yaml_width"]), next=following
    )
    return text + (texts["brief"].format(brief=handoff) if handoff else "")
