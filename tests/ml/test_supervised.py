from copy import deepcopy
import json
import math

import pytest

from app.modules.ml import evaluation, learning, supervised
from test_learning import groups


def labelled(count=60):
    source = groups(count)
    for i, group in enumerate(source):
        group["packages"][0]["length_cm"] = "20" if i % 2 else "10"
        group["positions"][0]["orientation_code"] = "WLH" if i % 2 else "LWH"
        group["positions"][0]["position_x_cm"] = "50" if i % 2 else "0"
    return source


def test_training_fits_nonconstant_tree_and_json_predictions_depend_on_labels():
    source = labelled()
    model = learning.train(source)
    assert "feature" in model["tree"] and "examples" not in model
    assert model["selection"]["validationUsed"]
    restored = json.loads(json.dumps(model, allow_nan=False))
    for group in source[:2]:
        prediction = learning.predict(restored, group["truck"], group["packages"])
        assert prediction[0]["orientation_code"] == group["positions"][0]["orientation_code"]
        vector = supervised.features(group["truck"], group["packages"])[1]
        assert supervised.infer(restored["tree"], vector)[0] * 100 == float(group["positions"][0]["position_x_cm"])
        assert evaluation.layout_metrics(group["truck"], group["packages"], prediction)[2] == 0
    changed = deepcopy(source)
    for group in changed:
        group["positions"][0]["orientation_code"] = "WLH" if group["positions"][0]["orientation_code"] == "LWH" else "LWH"
    other = learning.train(changed)
    assert other["tree"] != model["tree"]
    assert learning.predict(other, source[0]["truck"], source[0]["packages"]) != learning.predict(
        model, source[0]["truck"], source[0]["packages"])


def test_cart_learns_the_expected_minimum_sse_split_not_a_fixed_rule():
    samples = [([float(i)], [0.0 if i < 3 else 1.0]) for i in range(6)]
    tree = supervised.fit(samples, 1)
    assert tree["feature"] == 0 and tree["threshold"] == 2.5
    assert supervised.loss(tree, samples) == 0
    assert tree["left"]["samples"] == 3 and tree["right"]["samples"] == 3
    reversed_labels = [(x, [1 - y[0]]) for x, y in samples]
    other = supervised.fit(reversed_labels, 1)
    assert supervised.infer(other, [1.5]) == [1.0]
    assert supervised.infer(other, [4.5]) == [0.0]


def test_adjacent_float_features_never_create_empty_children():
    lower = 0.1
    upper = math.nextafter(lower, math.inf)
    samples = [([lower], [0.0])] * 3 + [([upper], [1.0])] * 3
    tree = supervised.fit(samples, 6)
    assert tree["threshold"] < upper and supervised.loss(tree, samples) == 0


def test_test_labels_never_affect_training_or_validation_selection():
    source = labelled()
    model = learning.train(source)
    _, _, holdout = learning.split_groups(source)
    for group in holdout:
        group["positions"][0]["position_x_cm"] = "30"
        group["positions"][0]["orientation_code"] = "WLH"
    assert learning.train(source) == model
    assert learning.train(list(reversed(source))) == model
    training, validation, testing = learning.split_groups(source)
    assert set(model["trainingGroupHashes"]) == {g["groupKey"] for g in training}
    assert set(model["validationGroupHashes"]) == {g["groupKey"] for g in validation}
    assert not set(model["trainingGroupHashes"]) & {g["groupKey"] for g in testing}


def test_unknown_model_fails_closed_and_previous_model_remains_explicit():
    source = groups(10)
    reference = learning.train_neighbors(source)
    assert learning.predict(reference, source[0]["truck"], source[0]["packages"])
    with pytest.raises(ValueError):
        learning.predict({"algorithm": "unsupported"}, source[0]["truck"], source[0]["packages"])


@pytest.mark.parametrize("field,value", [("length_cm", "NaN"), ("width_cm", "0"), ("weight_kg", "-1")])
def test_training_rejects_invalid_features(field, value):
    source = groups(10)
    for g in source:
        g["packages"][0][field] = value
    with pytest.raises(ValueError):
        learning.train(source)


def test_duplicate_orders_invalid_labels_and_cross_dataset_evaluation_are_rejected():
    source = labelled()
    with pytest.raises(ValueError):
        learning.train([*source, source[0]])
    invalid = deepcopy(source)
    for group in invalid:
        group["positions"][0]["position_x_cm"] = "1000"
    with pytest.raises(ValueError):
        learning.train(invalid)
    model = learning.train(source)
    different = deepcopy(source)
    training, _, _ = learning.split_groups(different)
    training[0]["packages"][0]["weight_kg"] = "2"
    with pytest.raises(ValueError):
        learning.evaluate(model, different, representative_reviewed=False)


def test_safe_inference_handles_unseen_base_and_never_mutates_inputs():
    source = labelled()
    model = learning.train(source)
    cargo = deepcopy(source[0]["packages"])
    cargo[0]["base_orientation"] = "LARGO_ALTO"
    before = learning.digest([model, cargo])
    output = learning.predict(model, source[0]["truck"], cargo)
    assert len(output) == 1
    assert evaluation.layout_metrics(source[0]["truck"], cargo, output)[2] == 0
    assert learning.digest([model, cargo]) == before


def test_paired_evaluation_cannot_authorize_deletion_or_fake_real_acceptance():
    source = labelled(200)
    model = learning.train(source)
    count, metrics, result = learning.evaluate(model, source, representative_reviewed=False)
    assert count == 30 and result == "INCONCLUSIVE"
    assert set(metrics["comparisons"]) == {"model", "previous_neighbors", "untrained_search"}
    assert len(metrics["paired_orders"]) == count
    assert metrics["replacement_eligible"] is False
    assert metrics["legacy_application_comparison"] == "NOT_RUN"
    assert metrics["manual_corrections"] is None


def test_manual_baseline_is_separate_from_labels_and_volume_not_fabricated():
    source = groups(200)
    for group in source:
        group["packages"].append({**group["packages"][0], "shipment_id": 2})
        group["manualPositions"] = deepcopy(group["positions"])
        group["positions"].append({**group["positions"][0], "shipment_id": 2, "position_x_cm": "10"})
    model = learning.train(source)
    count, metrics, result = learning.evaluate(model, source, representative_reviewed=True)
    # Formula regression only; fixtures do not get imported/activated as real data.
    assert count == 30 and metrics["relative_volume_improvement"] == 1
    assert metrics["physical_violations"] == 0 and result == "ACCEPTED"
    assert metrics["replacement_eligible"] is False


def test_incomplete_holdout_is_inconclusive():
    source = labelled(200)
    model = learning.train(source)
    count, metrics, result = evaluation.evaluate(model, source, representative_reviewed=True, seconds=0)
    assert count == 0 and result == "INCONCLUSIVE"
    assert metrics["evaluated_all_test_orders"] is False
