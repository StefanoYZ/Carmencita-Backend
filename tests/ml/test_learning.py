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
    assert model["algorithm"] == "supervised-cart-packing-v2"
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


def test_repeated_features_reuse_neighbors_without_changing_layout_or_inputs(monkeypatch):
    source = groups(40)
    model = learning.train_neighbors(source)
    cargo = [{**source[0]["packages"][0], "shipment_id":i+1} for i in range(8)]
    before = learning.digest(dict(model=model,cargo=cargo))
    original = learning.nsmallest
    calls = []
    def counted(*args,**kwargs):
        calls.append(True)
        return original(*args,**kwargs)
    monkeypatch.setattr(learning, "nsmallest", counted)
    baseline = learning.predict(model,source[0]["truck"],cargo,seconds=30,reuse_neighbors=False)
    assert len(calls) == 8
    calls.clear()
    optimized = learning.predict(model,source[0]["truck"],cargo,seconds=30)
    assert len(calls) == 1 and optimized == baseline and len(optimized) == 8
    assert learning.digest(dict(model=model,cargo=cargo)) == before
    # A different invocation/model never inherits request-local cached neighbors.
    learning.predict(model,source[0]["truck"],cargo,seconds=30)
    assert len(calls) == 2


def test_neighbor_reuse_preserves_base_orientations_and_distinct_features():
    source = groups(40)
    model = learning.train_neighbors(source)
    sample = model["examples"][0]
    model["examples"] = [{**sample, "orientation":code} for code in learning.physics.ORIENTATIONS]
    cargo = [{**source[0]["packages"][0], "shipment_id":i+1, "base_orientation":base}
             for i,base in enumerate(("LARGO_ANCHO","LARGO_ALTO","ANCHO_ALTO",None))]
    baseline = learning.predict(model,source[0]["truck"],cargo,seconds=30,reuse_neighbors=False)
    optimized = learning.predict(model,source[0]["truck"],cargo,seconds=30)
    assert optimized == baseline and len(optimized) == len(cargo)
    for package in cargo:
        package["weight_kg"] = str(package["shipment_id"])
    assert learning.predict(model,source[0]["truck"],cargo,seconds=30) == learning.predict(
        model,source[0]["truck"],cargo,seconds=30,reuse_neighbors=False)
