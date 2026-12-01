"""Load the exact release corpus identity; never infer it from a moving branch."""

import json
import os
import re
from pathlib import Path

root = Path(__file__).resolve().parents[1]
pin = json.loads((root / "release-corpus.json").read_text())
if pin.get("repository") != "JoshPitzer/spotultra-corpus" or not re.fullmatch(r"[0-9a-f]{40}", pin.get("commit", "")):
    raise SystemExit("Invalid committed release corpus identity.")
requested = os.environ.get("CORPUS_REF", "")
if requested and requested != pin["commit"]:
    raise SystemExit("Requested corpus differs from release-corpus.json; review and commit the pin change first.")
if os.environ.get("GITHUB_ENV"):
    with open(os.environ["GITHUB_ENV"], "a", encoding="utf8") as target:
        target.write("CORPUS_REF=" + pin["commit"] + "\n")
print(pin["commit"])
