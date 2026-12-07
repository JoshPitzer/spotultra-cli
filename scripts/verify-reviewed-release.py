"""Verify and copy the exact reviewed release files before registry publication."""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import tomllib

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--component", choices=["mcp", "cli"], required=True)
parser.add_argument("--artifacts", type=Path, required=True)
parser.add_argument("--publish-dir", type=Path, required=True)
parser.add_argument("--tag", default=os.environ.get("GITHUB_REF_NAME", ""))
args = parser.parse_args()
root = Path(__file__).resolve().parents[1]
assert re.fullmatch(r"v0\.[1-9]\d*\.\d+", args.tag), "A beta release tag is required."
if args.component == "mcp":
    package = json.loads((root / "packages/spotultra-mcp/package.json").read_text())
    version = package["version"]
    repository = "spotultra-mcp"
    paths = ["packages/spotultra-mcp", "tooling/build.json", "scripts/bundle.mjs"]
    expected = {f"spotultra-mcp-{version}.tgz"}
else:
    version = tomllib.loads((root / "pyproject.toml").read_text())["project"]["version"]
    repository = "spotultra-cli"
    paths = ["src", "setup.py", "pyproject.toml", "README.md", "LICENSE", "NOTICE", "release-corpus.json"]
    expected = {f"spotultra-{version}-py3-none-any.whl", f"spotultra-{version}.tar.gz"}
assert args.tag == "v" + version, "Tag differs from package identity."
manifest = json.loads((args.artifacts / "RELEASE-MANIFEST.json").read_text())
source = manifest["sources"][repository]["commit"]
subprocess.run(["git", "merge-base", "--is-ancestor", source, "HEAD"], cwd=root, check=True)
subprocess.run(["git", "diff", "--quiet", source, "HEAD", "--", *paths], cwd=root, check=True)
files = [item for item in manifest["packages"] if item["component"] == args.component]
assert {item["filename"] for item in files} == expected
args.publish_dir.mkdir(exist_ok=True)
assert not any(args.publish_dir.iterdir()), "Publish directory must be empty."
for item in files:
    assert item["version"] == version
    path = args.artifacts / item["filename"]
    assert path.name == item["filename"] and path.is_file()
    assert path.stat().st_size == item["bytes"]
    assert hashlib.sha256(path.read_bytes()).hexdigest() == item["sha256"], path.name
    shutil.copyfile(path, args.publish_dir / path.name)
    print("Reviewed artifact verified:", path.name)
