import pytest

from app.modules.ml import evaluation, experiment, learning, supervised
from app.modules.ml.benchmark_schema import BenchmarkInput, normalized_groups


def test_synthetic_experiment_has_valid_labels_and_independent_partitions():
    source = experiment.synthetic_groups()
    assert len(source) == 200
    assert len(supervised.rows(source)) > 900
    assert [len(p) for p in learning.split_groups(source)] == [140, 30, 30]
    assert learning.digest(source) == learning.digest(experiment.synthetic_groups())


@pytest.mark.parametrize("count", [20, 200])
def test_varied_synthetic_workloads_train_without_degenerate_float_splits(count):
    source = experiment.synthetic_groups(count)
    model = learning.train(source)
    assert model["algorithm"] == learning.ALGORITHM and model["trainingExamples"] > 0


def test_frontier_ranking_does_not_leave_regressed_centroid_gaps_in_tight_cases():
    source = experiment.synthetic_groups(200)
    model = learning.train(source)
    count, metrics, result = learning.evaluate(model, source, representative_reviewed=False)
    assert count == 30 and result == "INCONCLUSIVE"
    assert metrics["physical_violations"] == 0
    assert metrics["packages_placed"] == metrics["manual_packages_placed"]
    assert metrics["relative_volume_improvement"] == 0  # No invented advantage over complete manual loading.
    assert metrics["non_regression_against_references"] is True


def test_legacy_coordinate_and_orientation_mapping_uses_actual_dimensions():
    group = experiment.synthetic_groups(20)[0]
    p = group["packages"][0]
    converted = experiment.convert_legacy(group, [dict(
        shipment_id=1, position_x_cm="0", position_y_cm="0", position_z_cm="0",
        dimensions=[float(p["width_cm"]), float(p["length_cm"]), float(p["height_cm"])],
    )])
    assert converted[0]["orientation_code"] == "WLH"
    assert evaluation.layout_metrics(group["truck"], group["packages"], converted)[2] == 0
    with pytest.raises(ValueError):
        experiment.convert_legacy(group, [dict(shipment_id=1, dimensions=[999, 999, 999])])


def test_manual_protocol_has_strict_fields_and_synthetic_source():
    payload = BenchmarkInput.model_validate(dict(
        source="SYNTHETIC", protocol="offered-cargo-manual-v1", groups=experiment.synthetic_groups(20)))
    assert len(payload.groups) == 20
    data = payload.model_dump(by_alias=True, mode="json")
    data["groups"][0]["packages"][0]["phone"] = "forbidden"
    with pytest.raises(ValueError):
        BenchmarkInput.model_validate(data)


@pytest.mark.parametrize("problem", ["operational_id", "duplicate_group", "invalid_manual"])
def test_cli_and_api_share_canonical_geometry_and_identity_validation(problem):
    groups = experiment.synthetic_groups(20)
    if problem == "operational_id":
        groups[0]["packages"][0]["shipment_id"] = 99
    elif problem == "duplicate_group":
        groups[1]["groupKey"] = groups[0]["groupKey"]
    else:
        groups[0]["manualPositions"][0]["position_x_cm"] = "9999"
    payload = BenchmarkInput.model_validate(dict(source="SYNTHETIC", protocol="offered-cargo-manual-v1", groups=groups))
    with pytest.raises(ValueError):
        normalized_groups(payload)
