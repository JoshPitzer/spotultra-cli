import json

import pytest

from spotultra.core.project import load
from spotultra.errors import ProjectError, SpecError
from spotultra.workflows import pipeline, remediation

MODEL_BRIEF = """
requirement: Fleet utilisation
entities:
  Vehicle: {source: vehicle, grain: one vehicle, key: [VehicleID], scope: active vehicles, columns: [VehicleID, Class, Depot]}
  Trip: {source: trip, grain: one completed trip, key: [TripID], scope: null, columns: [TripID, VehicleID, StartedAt, Distance]}
measures:
  - {name: Trip Count, formula: count of trips, grain: Trip, date_basis: "Trip[StartedAt]", unit: count, source: requirement}
  - {name: Distance, formula: sum of trip distance, grain: Trip, date_basis: "Trip[StartedAt]", unit: km, source: documentation}
code_sets:
  Class: {values: {H: Heavy, L: Light}, groups: {road: [H, L]}}
dates: {basis: local depot time}
freshness: {as_of: latest StartedAt in the data, evidence: profile.md}
control_totals:
  - {name: vehicles, expect: 120, where: fleet register, expression: count of vehicles}
decisions:
  - {about: StartedAt time zone, decision: treat as local, evidence: hours fall between 05 and 22}
questions: []
"""
REPORT_BRIEF = """
requirement: Fleet utilisation
audiences: [operations]
pages:
  - {name: Overview, questions: [how far did the fleet drive], measures: [Trip Count, Distance], dimensions: ["Vehicle[Class]"]}
banner: {as_of: true}
"""


def _write(project_dir, brief_model=MODEL_BRIEF, brief_report=REPORT_BRIEF):
    (project_dir / "brief").mkdir(exist_ok=True)
    if brief_model is not None:
        (project_dir / "brief" / "model-brief.yaml").write_text(brief_model)
    (project_dir / "brief" / "report-brief.yaml").write_text(brief_report)
    return load(project_dir)


def test_plan_lists_every_role_once_and_names_its_done_criterion():
    text = pipeline.plan()
    for role in pipeline.ROLES:
        assert text.count(f"| {role} |") == 1
    assert "remediation.json" in text and "never by the agent" in text and "One agent" in text
    assert "analyst" not in text and "model-owner" not in text


def test_role_prints_instruction_and_rejects_unknown():
    assert pipeline.role("tester").startswith("# Role: tester") and "spotultra edit" in pipeline.role("tester")
    assert pipeline.role("modeler").startswith("# Role: modeler") and "checks.yaml" in pipeline.role("modeler")
    with pytest.raises(ProjectError, match="unknown role"):
        pipeline.role("analyst")


def test_brief_check_validates_report_pages_against_model_yaml(project_dir):
    model_yaml = (project_dir / "model.yaml").read_text()
    (project_dir / "model.yaml").unlink()
    result = pipeline.brief_check(_write(project_dir))
    assert result == {
        "model_brief": {"entities": 2, "measures": 2, "control_totals": 1, "decisions": 1, "questions": 0},
        "report_brief": {"pages": 1, "measures_checked_against": "model-brief.yaml"},
    }
    (project_dir / "model.yaml").write_text(model_yaml)
    (project_dir / "brief" / "model-brief.yaml").unlink()
    result = pipeline.brief_check(_write(project_dir, brief_model=None, brief_report=REPORT_BRIEF.replace("Trip Count, Distance", "Revenue, Orders")))
    assert result == {"report_brief": {"pages": 1, "measures_checked_against": "model.yaml"}}
    with pytest.raises(SpecError, match=r"measure 'Trip Count' is not in model\.yaml"):
        pipeline.brief_check(_write(project_dir, brief_model=None))


@pytest.mark.parametrize(
    ("model", "report", "message"),
    [
        (MODEL_BRIEF.replace("grain: one vehicle, ", ""), REPORT_BRIEF, "entity Vehicle: needs grain"),
        (MODEL_BRIEF.replace("source: requirement}", "source: guess}"), REPORT_BRIEF, "source is requirement or documentation"),
        (MODEL_BRIEF.replace("where: fleet register, ", ""), REPORT_BRIEF, "needs name, expect and where"),
        (MODEL_BRIEF, REPORT_BRIEF.replace("Distance]", "Revenue]"), "measure 'Revenue' is not in model-brief.yaml"),
        (MODEL_BRIEF, REPORT_BRIEF.replace("questions: [how far did the fleet drive], ", ""), "page Overview: needs questions"),
        ("requirement: x\n", REPORT_BRIEF, "entities: a mapping"),
    ],
)
def test_brief_check_reports_gaps(project_dir, model, report, message):
    (project_dir / "model.yaml").unlink()
    with pytest.raises(SpecError, match=message):
        pipeline.brief_check(_write(project_dir, model, report))


def test_brief_check_needs_the_report_brief(project_dir):
    (project_dir / "brief").mkdir()
    with pytest.raises(SpecError, match=r"report-brief\.yaml: missing"):
        pipeline.brief_check(load(project_dir))


def test_dictionary_lists_visible_objects_only(project_dir):
    text = (project_dir / "model.yaml").read_text().replace("      Amount: decimal\n", "      Amount: {type: decimal, desc: Invoiced amount}\n")
    (project_dir / "model.yaml").write_text(text)
    result = pipeline.dictionary(load(project_dir))
    dictionary = (project_dir / "dictionary.md").read_text()
    assert result["tables"] == 2 and result["measures"] == 2
    assert "| Amount | decimal | Invoiced amount |" in dictionary and "| Revenue |" in dictionary and "Order[CustomerId] -> Customer[Id]" in dictionary
    assert "CustomerId |" not in dictionary and "SegmentSort" not in dictionary and "#table" not in dictionary


def test_remediation_assigns_owner_by_kind_and_source(project_dir):
    result = {
        "model": {"model": "M", "refresh": {"status": "Failed", "error": "bad M"}},
        "checks": {
            "column_errors": {"T[C]": "boom"},
            "measure_errors": {},
            "failed": [
                {"name": "doc total", "status": "FAIL", "got": 1, "expect": 2, "source": "documentation", "owner": "tester"},
                {"name": "scope rule", "status": "FAIL", "got": 1, "expect": 2, "source": "requirement", "owner": "modeler"},
                {"name": "broken dax", "status": "error", "detail": "SYNTAXERROR", "source": "requirement", "owner": "modeler"},
            ],
        },
        "verify": {"visuals": {"errors": ["Page / card [X]: bad"]}},
    }
    summary = remediation.build(result)
    kinds = [(f["kind"], f["owner"]) for f in summary["failures"]]
    assert kinds == [
        ("refresh", "tester"),
        ("column", "tester"),
        ("check", "tester"),
        ("check", "modeler"),
        ("check-error", "tester"),
        ("visual", "report-builder"),
    ]
    assert summary["owned"] == {"tester": 4, "modeler": 1, "report-builder": 1}
    saved = remediation.save(load(project_dir), project_dir / "evidence", summary)
    assert json.loads(saved.read_text())["owned"]["tester"] == 4 and (project_dir / ".spotultra" / "remediation.json").exists()
