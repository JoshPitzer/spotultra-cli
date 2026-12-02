import argparse
import json

import pytest
import yaml
from text_test_support import ENCODING

from spotultra.cli import app
from spotultra.cli import parser as cli_parser
from spotultra.commands.setup import capabilities
from spotultra.errors import ProjectError


def _commands():
    found = next(a for a in cli_parser.build()._actions if isinstance(a, argparse._SubParsersAction))
    return set(found.choices)


def _walk(folder, key, path=()):
    entries = yaml.safe_load((folder / capabilities.INDEX_FILE).read_text(encoding=ENCODING))[key]
    files = {p.stem for p in folder.glob("*.yaml")} - {"index"}
    folders = {p.name for p in folder.iterdir() if p.is_dir()}
    assert files | folders == set(entries) and not files & folders, folder
    for name, entry in entries.items():
        assert entry.get("does") and "\n" not in entry["does"], (*path, name)
        if name in folders:
            yield (*path, name), None
            yield from _walk(folder / name, capabilities.LEVEL_KEY, (*path, name))
        else:
            yield (*path, name), yaml.safe_load((folder / f"{name}.yaml").read_text(encoding=ENCODING))


def test_every_entry_has_its_file_or_folder_and_every_command_and_related_path_exists():
    nodes = dict(_walk(capabilities.home(), capabilities.TOP_KEY))
    commands = _commands()
    for path, leaf in nodes.items():
        opened = capabilities.run(list(path))
        assert opened["capability"] == " ".join(path) and opened["does"]
        if leaf is None:
            assert opened[capabilities.LEVEL_KEY] and not set(opened) & set(capabilities.LEAF_KEYS)
            continue
        assert set(leaf) <= set(capabilities.LEAF_KEYS) and (leaf.get("run") or leaf.get("more")), path
        assert capabilities.LEVEL_KEY not in opened and {key: opened[key] for key in leaf} == leaf
        for line in leaf.get("run", []):
            assert line.split()[0] == "spotultra" and line.split()[1] in commands, (path, line)
        for other in leaf.get("related", []):
            assert tuple(other.split()) in nodes, (path, other)


def test_the_top_level_is_the_categories_and_nothing_below_them():
    top = capabilities.run()
    assert [c["name"] for c in top["categories"]] == ["setup", "requirements", "sources", "develop", "design", "operate"] == capabilities.names()
    assert all(c["title"] and c["does"] for c in top["categories"])
    assert top["spotultra"] and "spotultra capabilities <category>" in top["next"] and "`spotultra catalog`" in top["start"]
    assert list(top) == ["spotultra", "categories", "start", "next"]


def test_a_level_lists_only_its_own_subcategories():
    design = capabilities.run(["design"])
    assert design["title"] == "Design" and [s["name"] for s in design["subcategories"]] == ["templates", "visuals"]
    assert "spotultra capabilities design <name>" in design["next"] and "from-image" not in json.dumps(design)
    templates = capabilities.run(["design", "templates"])
    assert "from-image" in [s["name"] for s in templates["subcategories"]] and "spotultra example" not in json.dumps(templates)
    leaf = capabilities.run(["design templates from-image"])
    assert leaf == capabilities.run(["design", "templates", "from-image"]) and leaf["run"][0] == "spotultra example --file <image>"
    assert capabilities.run(["develop", "hardening"])["run"] == ["spotultra workflow production"]


def test_an_unknown_name_lists_what_that_level_holds():
    with pytest.raises(ProjectError, match="`spotultra capabilities` lists them:\nsetup\nrequirements"):
        capabilities.run(["convert"])
    with pytest.raises(ProjectError, match="`spotultra capabilities design` lists them:\ntemplates\nvisuals"):
        capabilities.run(["design", "nope"])
    with pytest.raises(ProjectError, match="`spotultra capabilities operate query` is the last level"):
        capabilities.run(["operate", "query", "more"])


@pytest.mark.parametrize("flag", ["-h", "--help"])
def test_help_prints_the_top_level_and_not_the_command_list(capsys, flag):
    app.main([])
    bare = capsys.readouterr().out
    with pytest.raises(SystemExit) as stopped:
        app.main([flag])
    out = capsys.readouterr().out
    assert stopped.value.code == 0 and out == bare and "usage:" not in out and "report-template" not in out
    with pytest.raises(SystemExit):
        app.main(["--json", flag])
    assert json.loads(capsys.readouterr().out) == capabilities.run()
    with pytest.raises(SystemExit):
        app.main(["query", flag])
    assert capsys.readouterr().out.startswith("usage: spotultra query")


def test_the_command_takes_the_path_as_words(capsys):
    app.main(["capabilities", "operate", "query", "--json"])
    assert json.loads(capsys.readouterr().out) == capabilities.run(["operate", "query"])
    with pytest.raises(SystemExit) as stopped:
        app.main(["capabilities", "nope"])
    assert stopped.value.code == 2 and "nothing here is called 'nope'" in capsys.readouterr().err
