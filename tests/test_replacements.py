import pytest
from exchange_test_support import drive

from spotultra.commands.shared.publish import replacing
from spotultra.errors import ProjectError

MODEL = "00000000-0000-4000-8000-0000000000d1"
REPORT = "00000000-0000-4000-8000-0000000000d2"


def test_replacements_normalizes_the_supported_mapping():
    assert replacing.replacements(None) == {}
    assert replacing.replacements([]) == {}
    assert replacing.replacements([f"semantic_model={MODEL}", f"report= {REPORT} "]) == {"semantic_model": MODEL, "report": REPORT}


@pytest.mark.parametrize("values", [
    ["report"], ["unknown=" + MODEL], ["report=not-a-guid"], ["report=" + MODEL + "=extra"],
    ["report=" + MODEL, "report=" + REPORT], ["report=" + MODEL, "report=" + MODEL],
])
def test_invalid_or_duplicate_replacements_are_refused(values):
    with pytest.raises(ProjectError, match="--replace"):
        replacing.replacements(values)


@pytest.mark.parametrize("command", [["ship"], ["model", "deploy"], ["deploy"]])
def test_duplicate_replacements_are_refused_by_model_command_entry_points(project_dir, tenant, capsys, command):
    code, _, err = drive([*command, "-p", str(project_dir), "--replace", f"semantic_model={MODEL}", "--replace", f"semantic_model={MODEL}"], tenant, capsys)
    assert code == 2 and "--replace" in err
    assert not tenant.calls


def test_custom_replacement_kinds_remain_scoped_to_the_caller():
    assert replacing.replacements([f"preview={MODEL}"], ("preview",)) == {"preview": MODEL}
    with pytest.raises(ProjectError):
        replacing.replacements([f"report={REPORT}"], ("preview",))
