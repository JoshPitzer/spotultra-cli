import json
from copy import deepcopy

import pytest
from pbip_test_support import published_tree

from spotultra.commands.design.templates.library import loading as library_loading
from spotultra.commands.design.templates.preview import assembly as preview_assembly
from spotultra.core import pbip
from spotultra.core.catalog import content as catalog_content
from spotultra.core.catalog import records as catalog_records
from spotultra.core.model import tmdl
from spotultra.core.report import writer
from spotultra.core.report.fields import Fields


def test_shared_preview_feedback_supports_detailed_numeric_analysis_and_existing_filters(catalog_root):
    model, bound = library_loading.load(catalog_root)
    assert model.name == "SpotUltra Template Preview Semantic Model"
    feedback = model.table("Customer Feedback")
    assert feedback is not None
    columns = {column.name: column for column in feedback.columns}
    assert columns["Response ID"].type == "int64"
    assert columns["Response ID"].hidden and columns["Response ID"].summarize == "none"
    assert columns["Support Plan"].type == columns["Channel"].type == "string"
    assert columns["Resolution Hours"].type == columns["Satisfaction Score"].type == "double"
    measures = {measure.name: measure for table in model.tables for measure in table.measures}
    assert measures["Average Satisfaction Score"].expr == "AVERAGE('Customer Feedback'[Satisfaction Score])"
    assert measures["Average Satisfaction Score"].format == "0.0"
    relations = {
        (relation.from_column, relation.to_table, relation.to_column)
        for relation in model.relationships
        if relation.from_table == "Customer Feedback" and relation.active
    }
    assert relations == {(name, name, name) for name in ("Date", "Customer", "Region", "Product")}
    assert all(model.table(name) is not None for name in ("Sales", "Date", "Customer", "Region", "Product"))
    assert bound.vocabulary["key_influencers"]["roles"]["expand"] == "Details"


@pytest.mark.parametrize("expand_in_template", [True, False])
def test_catalog_key_influencers_uses_each_response_as_an_observation(catalog_root, tmp_path, expand_in_template):
    template = catalog_content.read_report_template(catalog_records.report_template_dir(catalog_root))
    if not expand_in_template:
        template["visuals"]["key_influencers"]["roles"].pop("expand")
    before = deepcopy(template)
    model, bound = library_loading.load(catalog_root, template["visuals"], template["rules"]["slicers"]["modes"])
    library = preview_assembly.template_library(template, bound)
    report = preview_assembly.gallery(model, bound, library, "visuals:key_influencers")
    built = writer.write(report, model, tmp_path, library, "powerbi://example/Test", outline=True)
    visuals = [json.loads(path.read_text())["visual"] for path in published_tree(built["folder"], tmp_path).glob("definition/pages/*/visuals/*/visual.json")]
    matches = [visual for visual in visuals if visual["visualType"] == "keyDriversVisual"]
    assert len(matches) == 1
    state = matches[0]["query"]["queryState"]
    fields = Fields(model)
    target = state["Target"]["projections"]
    details = state["Details"]["projections"]
    explanations = state["ExplainBy"]["projections"]
    assert len(target) == len(details) == 1
    assert target[0]["field"] == fields.ref("Average Satisfaction Score").field()
    assert "Measure" in target[0]["field"]
    assert details[0]["field"] == fields.ref("Customer Feedback[Response ID]").field()
    assert "Column" in details[0]["field"]
    assert [projection["field"] for projection in explanations] == [
        fields.ref(f"Customer Feedback[{name}]").field() for name in ("Support Plan", "Channel", "Resolution Hours")
    ]
    assert all(projection["field"] not in (target[0]["field"], details[0]["field"]) for projection in explanations)
    assert template == before
    assert built["warnings"] == []


def test_feedback_analysis_deploys_within_the_one_shared_preview_model(catalog_root, tmp_path):
    model, _ = library_loading.load(catalog_root)
    output = tmdl.write(model, tmp_path / "build")
    assert list((tmp_path / "build").iterdir()) == [output]
    assert pbip.identify(output) == ("SemanticModel", model.name)
    definition = published_tree(output, tmp_path) / "definition"
    assert "ref table 'Customer Feedback'" in (definition / "model.tmdl").read_text()
    feedback = (definition / "tables" / "Customer Feedback.tmdl").read_text()
    assert "table 'Customer Feedback'" in feedback
    assert "column 'Response ID'" in feedback
    assert "partition 'Customer Feedback' = m\n\t\tmode: import" in feedback
    measures = (definition / "tables" / "_Measures.tmdl").read_text()
    assert "measure 'Average Satisfaction Score' = AVERAGE('Customer Feedback'[Satisfaction Score])" in measures
    relationships = (definition / "relationships.tmdl").read_text()
    for name in ("Date", "Customer", "Region", "Product"):
        assert f"fromColumn: 'Customer Feedback'.{name}\n\ttoColumn: {name}.{name}" in relationships
