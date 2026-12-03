import argparse
import re
import string

import pytest

from spotultra import config, datafiles, help
from spotultra.cli import app
from spotultra.cli import parser as cli_parser
from spotultra.cli import reference as cli_reference
from spotultra.errors import ConfigError

SHARED = {"help", "project", "json"}


def _subparsers():
    found = next(a for a in cli_parser.build()._actions if isinstance(a, argparse._SubParsersAction))
    return found.choices


def _filled_from(template: str, text: str) -> bool:
    pattern = "".join(re.escape(literal) + (".+" if field is not None else "") for literal, field, _, _ in string.Formatter().parse(template))
    return re.fullmatch(pattern, text, re.DOTALL) is not None


def test_every_command_has_a_help_file_and_every_file_a_command():
    assert set(_subparsers()) == set(help.commands())
    for name in help.commands():
        assert help.command(name).get("help"), name


def test_every_argument_takes_its_help_from_data():
    options = help.root().get("options") or {}
    for name, command in _subparsers().items():
        declared = set(help.command(name).get("arguments") or {})
        for action in command._actions:
            flag = action.dest.replace("_", "-")
            if (
                action.dest in SHARED
                or (action.dest in ("model", "replace") and action.help == help.option(action.dest))
                or (flag in options and action.help == help.option(flag))
            ):
                continue
            key = max(action.option_strings, key=len) if action.option_strings else (action.dest if action.dest in declared else action.metavar)
            assert _filled_from(help.argument(name, key), action.help), (name, key)
            declared.discard(key)
        assert not declared, (name, declared)


def test_shared_options_and_groups_come_from_data():
    root = cli_parser.build()
    assert root.description == help.root()["description"]
    assert next(a for a in root._actions if a.dest == "json").help == help.option("json")
    assert {
        "about",
        "capabilities",
        "mcp-discovery",
        "catalog",
        "doctor",
        "requirement",
        "data-source",
        "connection",
        "report-template",
        "example",
        "visual-catalog",
        "workspaces",
    } == cli_reference.CATALOG_COMMANDS
    with pytest.raises(ConfigError, match="no help for argument --nope"):
        help.argument("ship", "--nope")
    with pytest.raises(ConfigError, match="no help for option nope"):
        help.option("nope")


def test_help_files_ship_with_the_package():
    assert (config.data_root().joinpath(*datafiles.HELP_SPOTULTRA)).is_file()
    assert len(list((config.data_root().joinpath(*datafiles.HELP_COMMANDS_FOLDER)).glob("*.yaml"))) == len(help.commands())


def test_check_help_explains_when_it_reads_the_deployed_model(capsys):
    with pytest.raises(SystemExit) as exit_info:
        app.main(["check", "-h"])
    assert exit_info.value.code == 0
    output = capsys.readouterr().out
    assert "model specs locally" in output and "report fields against the live model" in output


def test_init_name_help_states_the_requirement_refusal_and_the_fallbacks():
    text = help.argument("init", "--name")
    assert "with --requirement, the requirement's name, and init refuses when it has none" in text
    assert "without --requirement, the --directory folder's name, or the project's GUID with --in-catalog" in text
    assert "overview name" not in text
