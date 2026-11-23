import hashlib
import json
import re

from ... import config
from .semantic import Model, RefreshPolicy, Table

FORMAT_PATH = ("formats", "tmdl.yaml")
LANGUAGE_PATH = ("languages", "m.yaml")
RANGE_PATH = ("model", "refresh.yaml")
PARAMETER_PATH = ("project", "spec-keys.yaml")
KEY = "refresh_policy"


def _words() -> dict:
    return config.data(*FORMAT_PATH)[KEY]


def _range() -> dict:
    return config.data(*LANGUAGE_PATH)["range"]


def names() -> tuple[str, str]:
    found = _range()
    return found["start"], found["end"]


def granularities() -> list[str]:
    return list(_words()["granularities"])


def refers(m: str) -> set[str]:
    pattern = _range()["reference"]
    return {n for n in names() if re.search(pattern.format(name=re.escape(n)), m or "")}


def expressions() -> dict[str, str]:
    keys, held = config.data(*PARAMETER_PATH)["source"], config.data(*RANGE_PATH)["range"]
    kind = keys["types"][held["type"]]
    return {
        name: keys["parameter"].format(literal=kind["literal"].format(**held[bound]), type=held["type"])
        for bound, name in zip(("start", "end"), names(), strict=True)
    }


def keyword() -> str:
    return _words()["object"]


def properties(p: RefreshPolicy) -> dict:
    words = _words()
    named, grains = words["properties"], words["granularities"]
    return {
        **words["fixed"],
        named["mode"]: words["modes"]["hybrid" if p.hybrid else "import"],
        named["rolling_granularity"]: grains[p.rolling_granularity],
        named["rolling_periods"]: p.rolling_periods,
        named["incremental_granularity"]: grains[p.incremental_granularity],
        named["incremental_periods"]: p.incremental_periods,
        named["offset"]: p.offset,
    }


def assigned(t: Table) -> dict[str, str]:
    named = _words()["expressions"]
    polling = {named["polling"]: t.policy.polling} if t.policy and t.policy.polling else {}
    return {**polling, named["source"]: t.m}


def features(model: Model) -> dict[str, bool]:
    held = [t.policy for t in model.tables if t.policy]
    return {"import_refresh_policy": bool(held), "hybrid_refresh_policy": any(p.hybrid for p in held)}


def fingerprints(model: Model) -> dict[str, str]:
    return {t.name: _fingerprint(t) for t in model.tables if t.policy}


def _fingerprint(t: Table) -> str:
    read = [[c.name, c.type, c.source or c.name] for c in t.columns if not c.expr]
    return hashlib.sha256(json.dumps([t.m, read]).encode()).hexdigest()
