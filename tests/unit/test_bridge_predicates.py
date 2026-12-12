"""RO bridge predicates from material entities to processes (S2-02f, ADR 0011 decision 3)."""

from __future__ import annotations

from pathlib import Path

import pytest

from lcbkg.contracts.predicate import PredicateRegistry
from lcbkg.contracts.vocab import EntityType, PredicateFamily, VariableKind

REGISTRY = (
    Path(__file__).resolve().parents[2] / "ontologies" / "predicates" / "lcbkg_predicates.jsonl"
)
#: RO:0004032/RO:0004033 have no text definition in RO 2026-09-04 (only "positive/negative
#: form of" RO:0002264), so the bridge uses RO:0002264 with the direction in the sign.
BRIDGE = {"acts upstream of or within": "RO:0002264"}
MATERIAL = {
    EntityType.PROTEIN,
    EntityType.PROTEIN_ISOFORM,
    EntityType.PROTEOFORM,
    EntityType.PROTEIN_COMPLEX,
    EntityType.PROTEIN_FAMILY,
    EntityType.RNA,
}
#: RO defines the relation through "c enables f"; the registry never lets a chemical enable
#: a function, so chemicals are outside the bridge domain (ADR 0011 decision 3, review I-1).


@pytest.fixture(scope="module")
def registry() -> PredicateRegistry:
    return PredicateRegistry.load(REGISTRY)


@pytest.mark.scientific
@pytest.mark.parametrize("label", sorted(BRIDGE))
def test_bridge_predicates_resolved_from_ro(registry: PredicateRegistry, label: str) -> None:
    by_label = {d.label: d for d in registry}
    d = by_label[label]
    assert d.predicate_id == BRIDGE[label]
    assert d.family is PredicateFamily.CAUSAL
    assert d.causal_sign is None  # the direction is carried by each assertion's sign
    assert set(d.domain_types) == MATERIAL  # never a phenotype or a process as subject
    assert set(d.range_types) == {EntityType.BIOLOGICAL_PROCESS}
    assert set(d.allowed_object_variables) == {VariableKind.PROCESS_RATE}
    assert d.implied_directness is None
