import yaml

from .. import config
from ..errors import ConfigError, ProjectError

FILE = "capabilities.yaml"


def _data() -> dict:
    path = config.data_root() / FILE
    try:
        data = yaml.safe_load(path.read_text())
    except (OSError, yaml.YAMLError) as e:
        raise ConfigError(f"{path}: cannot read the capabilities: {e}") from None
    if not isinstance(data, dict) or not isinstance(data.get("capabilities"), dict) or not data["capabilities"]:
        raise ConfigError(f"{path}: expected an intro and a capabilities mapping")
    return data


def names() -> list[str]:
    return list(_data()["capabilities"])


def run(name: str | None = None, choice: str | None = None) -> dict:
    if name and choice is None and len(name.split()) == 2:
        name, choice = name.split()
    data = _data()
    found = data["capabilities"]
    if name is None:
        return {
            "spotultra": data["intro"],
            "capabilities": [{"name": key, "does": entry["does"]} for key, entry in found.items()],
            "not_supported": list(data.get("not_supported") or []),
            "next": data["next"]["capabilities"],
        }
    if name not in found:
        raise ProjectError(f"no capability is called {name!r}; `spotultra capabilities` lists them: {', '.join(found)}")
    entry = found[name]
    choices = entry["choices"]
    if choice is None:
        return {
            "capability": name,
            "does": entry["does"],
            "about": entry["about"],
            "choices": [{"name": key, "does": item["does"]} for key, item in choices.items()],
            "next": data["next"]["capability"].format(name=name),
        }
    if choice not in choices:
        raise ProjectError(f"{name} has no choice called {choice!r}; `spotultra capabilities {name}` lists them: {', '.join(choices)}")
    item = choices[choice]
    return {"capability": name, "choice": choice, **{key: item[key] for key in ("does", "ask", "run", "more", "related") if key in item}}
