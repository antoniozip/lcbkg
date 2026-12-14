"""Where protein families are allowed in the predicate registry (ADR 0010, decision 4)."""

from __future__ import annotations

from pathlib import Path

import pytest

from lcbkg.contracts.predicate import PredicateRegistry
from lcbkg.contracts.vocab import EntityType, PredicateFamily

REGISTRY = (
    Path(__file__).resolve().parents[2] / "ontologies" / "predicates" / "lcbkg_predicates.jsonl"
)

#: Predicates that accept a protein family as subject and object (ADR 0010).
FAMILY_PREDICATES = frozenset(
    {
        "directly positively regulates activity of",
        "directly positively regulates quantity of",
        "directly negatively regulates activity of",
        "directly negatively regulates quantity of",
        "indirectly positively regulates activity of",
        "indirectly positively regulates quantity of",
        "indirectly negatively regulates activity of",
        "indirectly negatively regulates quantity of",
        "directly regulates activity of",
        "regulates activity of",
        "regulates quantity of",
        "causally influences",
        "molecularly interacts with",
    }
)

#: Material-entity-to-process bridges (ADR 0011): families as subject, never as object.
BRIDGE_PREDICATES = frozenset({"acts upstream of or within"})


@pytest.fixture(scope="module")
def registry() -> PredicateRegistry:
    return PredicateRegistry.load(REGISTRY)


@pytest.mark.scientific
def test_family_allowed_exactly_where_adr_says(registry: PredicateRegistry) -> None:
    for d in registry:
        in_domain = EntityType.PROTEIN_FAMILY in d.domain_types
        in_range = EntityType.PROTEIN_FAMILY in d.range_types
        assert in_domain == (d.label in FAMILY_PREDICATES | {"has member"} | BRIDGE_PREDICATES), (
            d.label
        )
        # ADR 0013: nested Reactome sets make a family a member of another set
        assert in_range == (d.label in FAMILY_PREDICATES | {"has component", "has member"}), d.label


@pytest.mark.scientific
def test_has_member_resolved_from_ro(registry: PredicateRegistry) -> None:
    (d,) = [d for d in registry if d.label == "has member"]
    assert d.predicate_id == "RO:0002351"
    assert d.family is PredicateFamily.TAXONOMY_STRUCTURE
    # ADR 0010 (SIGNOR families), widened by ADR 0013 for Reactome sets typed by member kind
    assert EntityType.PROTEIN_FAMILY in d.domain_types
    assert {EntityType.PROTEIN, EntityType.PROTEIN_ISOFORM} <= set(d.range_types)
