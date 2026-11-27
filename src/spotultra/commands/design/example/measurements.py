import hashlib
import json

from .... import config, datafiles
from ....core.report import slots


def layer_elements(entry: dict) -> list[dict]:
    keys = config.data(*datafiles.EXAMPLE_RECORDS)
    found = {}
    for region in entry.get(keys["target"]["elements"], []):
        for item in region[keys["element_group"]["items"]]:
            found.setdefault(tuple(item[keys["element"]["box"]]), item)
    return [found[box] for box in slots.reading_order(list(found))]


def fingerprint(entry: dict, *, include_names: bool = False) -> str:
    keys = config.data(*datafiles.EXAMPLE_RECORDS)
    element = keys["element"]
    looked = (element["box"], element["fill"], element["around"], element["outline"], element["ink"])
    measured = [
        {
            **{key: item[key] for key in looked if key in item},
            "parts": [{key: part[key] for key in looked if key in part} for part in item.get(element["parts"], [])],
        }
        for item in layer_elements(entry)
    ]
    source = {"design": entry.get(keys["target"]["design"]), "elements": measured}
    if include_names:
        source["names"] = entry.get(keys["target"]["names"])
    return hashlib.sha256(json.dumps(source, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
