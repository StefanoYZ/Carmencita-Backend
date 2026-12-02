import json
from app.modules.ml import learning


def groups(count):
    return [dict(groupKey=f"synthetic-{i}",truck=dict(length_cm="100",width_cm="100",height_cm="100",load_capacity_kg="100"),
        packages=[dict(shipment_id=1,length_cm="10",width_cm="10",height_cm="10",weight_kg="1",fragility="BAJA",base_orientation="LARGO_ANCHO")],
        positions=[dict(shipment_id=1,position_x_cm="0",position_y_cm="0",position_z_cm="0",orientation_code="LWH")]) for i in range(count)]


def test_group_splits_are_disjoint_and_reproducible():
    source = groups(200)
    train, validation, testing = learning.split_groups(source)
    assert [len(train),len(validation),len(testing)] == [140,30,30]
    assert not ({g["groupKey"] for g in train} & {g["groupKey"] for g in testing})
    assert learning.split_groups(list(reversed(source))) == (train,validation,testing)


def test_supervised_labels_and_physical_prediction_do_not_fabricate_improvement():
    source = groups(200)
    model = learning.train(source)
    assert model["algorithm"] == "nearest-label-physical-search-v1"
    count, metrics, result = learning.evaluate(model,source,representative_reviewed=True)
    assert count == 30 and metrics["physical_violations"] == 0
    assert metrics["fit_ratio"] == 1 and metrics["relative_volume_improvement"] == 0
    assert result == "REJECTED"  # Matching a complete manual layout is NOT a 15 % improvement.
    _, _, inconclusive = learning.evaluate(model,source,representative_reviewed=False)
    assert inconclusive == "INCONCLUSIVE"
    assert "document" not in json.dumps(model)


def test_small_synthetic_dataset_never_becomes_accepted():
    source = groups(10)
    model = learning.train(source)
    count, _, result = learning.evaluate(model,source,representative_reviewed=True)
    assert count < 30 and result == "INCONCLUSIVE"


def test_acceptance_formula_on_explicit_synthetic_partial_manual_baseline():
    # Formula regression only, NOT evidence of real model or dataset acceptance.
    source = groups(200)
    for group in source:
        group["packages"].append({**group["packages"][0],"shipment_id":2})
    model = learning.train(source)
    count, metrics, result = learning.evaluate(model,source,representative_reviewed=True)
    assert count == 30 and metrics["physical_violations"] == 0
    assert metrics["relative_volume_improvement"] >= .15 and result == "ACCEPTED"
