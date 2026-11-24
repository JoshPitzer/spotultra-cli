import yaml

from .... import config, datafiles
from ....errors import ProjectError


def _messages() -> dict:
    return config.data(*datafiles.MESSAGES_DESIGN)["example"]["texts"]


def guidance() -> dict:
    return yaml.safe_load((config.data_root().joinpath(*datafiles.EXAMPLE_DESIGN)).read_text())


def steps(topic: str) -> str:
    walkthrough = (config.data_root().joinpath(*datafiles.EXAMPLE_STEPS)).read_text()
    if topic == config.data(*datafiles.EXAMPLE_RECORDS)["option_words"]["all"]:
        return walkthrough
    overview, *sections = walkthrough.split("\n## ")
    topics = dict(section.split("\n", 1) for section in sections)
    if topic == config.data(*datafiles.HELP_COMMANDS_EXAMPLE)["defaults"]["steps"]:
        return _messages()["topics"].format(overview=overview.rstrip(), topics=config.listed(topics))
    if topic not in topics:
        raise ProjectError(_messages()["unknown_topic"].format(topic=topic))
    return f"## {topic}\n{topics[topic].strip()}"


def brief(result: object, action: str | None, layer: str | None = None) -> object:
    if not isinstance(result, dict) or action in (None, "measure"):
        return result
    guide = yaml.safe_load((config.data_root().joinpath(*datafiles.EXAMPLE_OUTPUT)).read_text())
    kept = {name: value for name, value in result.items() if name not in guide["detail"]}
    prefix = config.data(*datafiles.EXAMPLE_RECORDS)["target_prefix"]
    short = layer.removeprefix(prefix) if layer else None
    for name in guide["layer"] if short else ():
        held = result.get(name)
        own = next((held[key] for key in (short, f"{prefix}{short}") if isinstance(held, dict) and key in held), None)
        if own is not None:
            kept[name] = {short: own}
    omitted = [name for name in result if name not in kept]
    if not omitted:
        return result
    return {**kept, "omitted": guide["note"].format(omitted=", ".join(omitted), example=result.get("example", "<example>"))}


def next_step(key: str, **values: str) -> str:
    texts = yaml.safe_load((config.data_root().joinpath(*datafiles.EXAMPLE_NEXT)).read_text()) or {}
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
