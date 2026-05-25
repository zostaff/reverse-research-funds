"""tracked_entities registry tests."""

from __future__ import annotations

from reverse_quant.tracked_entities import load_registry, seed_path


def test_seed_loads():
    entities = load_registry()
    assert len(entities) >= 1
    e = entities[0]
    assert e.id
    assert e.name


def test_all_ciks_zero_pads():
    entities = load_registry()
    for e in entities:
        for cik in e.all_ciks():
            assert len(cik) == 10
            assert cik.isdigit()


def test_seed_path_resolves_to_yaml():
    p = seed_path()
    assert p.exists()
    assert p.name == "seed_entities.yaml"
