import yaml

from .... import config
from ....errors import ProjectError

TEXT_DIR = "example"
STEPS_FILE = "steps.md"
NEXT_FILE = "next.yaml"
OUTPUT_FILE = "output.yaml"
DESIGN_FILE = "design.yaml"
MESSAGES_DIR = "messages"
MESSAGES_FILE = "design.yaml"
HELP_PATH = ("help", "commands", "example.yaml")
RECORDS_FILE = "records.yaml"


def _messages() -> dict:
    return config.data(MESSAGES_DIR, MESSAGES_FILE)["example"]["texts"]


def guidance() -> dict:
    return yaml.safe_load((config.data_root() / TEXT_DIR / DESIGN_FILE).read_text())


def steps(topic: str) -> str:
    walkthrough = (config.data_root() / TEXT_DIR / STEPS_FILE).read_text()
    if topic == config.data(TEXT_DIR, RECORDS_FILE)["option_words"]["all"]:
        return walkthrough
    overview, *sections = walkthrough.split("\n## ")
    topics = dict(section.split("\n", 1) for section in sections)
    if topic == config.data(*HELP_PATH)["defaults"]["steps"]:
        return _messages()["topics"].format(overview=overview.rstrip(), topics=config.listed(topics))
    if topic not in topics:
        raise ProjectError(_messages()["unknown_topic"].format(topic=topic))
    return f"## {topic}\n{topics[topic].strip()}"


def brief(result: object, action: str | None, layer: str | None = None) -> object:
    if not isinstance(result, dict) or action in (None, "measure"):
        return result
    guide = yaml.safe_load((config.data_root() / TEXT_DIR / OUTPUT_FILE).read_text())
    kept = {name: value for name, value in result.items() if name not in guide["detail"]}
    short = layer.removeprefix("canvas-") if layer else None
    for name in guide["layer"] if short else ():
        held = result.get(name)
        own = next((held[key] for key in (short, f"canvas-{short}") if isinstance(held, dict) and key in held), None)
        if own is not None:
            kept[name] = {short: own}
    omitted = [name for name in result if name not in kept]
    if not omitted:
        return result
    return {**kept, "omitted": guide["note"].format(omitted=", ".join(omitted), example=result.get("example", "<example>"))}


def next_step(key: str, **values: str) -> str:
    texts = yaml.safe_load((config.data_root() / TEXT_DIR / NEXT_FILE).read_text()) or {}
    return texts[key].format(**values)


def following(
    key: str,
    example: str,
    stage: str,
    pending: list[str] | None = None,
    retry: str = "",
    unnamed: list[str] | None = None,
    untyped: list[str] | None = None,
    undecided: list[str] | None = None,
) -> str:
    return next_step(
        key,
        example=example,
        stage=stage,
        pending=", ".join(pending or []),
        retry=retry,
        unnamed="; ".join(unnamed or []),
        untyped="; ".join(untyped or []),
        undecided=", ".join(undecided or []),
    )
