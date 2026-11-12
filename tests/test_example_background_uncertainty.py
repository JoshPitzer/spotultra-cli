from spotultra.commands.design.example import warning as example_warning


def test_background_sampling_uncertainty_survives_layer_coverage():
    record = {
        "targets": {
            "canvas-content": {"status": "captured", "box": [10, 20, 110, 100]},
            "canvas-background": {"status": "captured", "sampling_uncertainty": [{"rows": [0, 2]}, {"rows": [77, 80]}]},
            "canvas-header": {"status": "captured", "chosen": True, "regions": [[0, 0, 100, 80]]},
        }
    }
    result = example_warning.projection(record)
    assert len(result["warnings"]) == 2
    assert result["resolved_warnings"] == []
    assert [detail["regions"] for detail in result["warning_details"]] == [[[0, 0, 100, 2]], [[0, 77, 100, 80]]]
    assert all(detail["code"] == "ambiguous-background-samples" for detail in result["warning_details"])
    record["targets"]["canvas-background"]["sampling_uncertainty"] = []
    assert example_warning.projection(record)["warnings"] == []


def test_normal_background_has_no_synthetic_sampling_warning():
    record = {"targets": {"canvas-content": {"status": "captured", "box": [0, 0, 1, 1]}, "canvas-background": {"status": "captured"}}}
    assert example_warning.projection(record) == {"warnings": [], "resolved_warnings": [], "warning_details": []}
