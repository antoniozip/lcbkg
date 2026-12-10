"""Opt-in: compartment hierarchy from the real pinned GO release (``-m integration``).

Terms are addressed by their exact GO labels, never by identifiers written by hand; the
followed relation ("part of") comes from the committed predicate registry, so the test
also checks that RO's "part of" is the relation GO's own ``part_of`` typedef resolves to.
Skipped when the GO snapshot is absent.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from lcbkg.contracts.predicate import PredicateRegistry
from lcbkg.contracts.vocab import EntityType
from lcbkg.query.hierarchy import ContextHierarchy, HierarchyError
from lcbkg.sources.go import ADAPTER_VERSION, normalize_go
from lcbkg.sources.snapshot import (
    SnapshotError,
    build_manifest,
    load_source_config,
    read_verified_text,
)
from lcbkg.validate.prefixes import PrefixRegistry

pytestmark = [pytest.mark.integration, pytest.mark.slow]

REPO = Path(__file__).resolve().parents[2]
FIELD = "compartment_id"


@pytest.fixture(scope="module")
def go() -> tuple[ContextHierarchy, dict[str, str], dict[str, str]]:
    config = load_source_config(REPO / "configs" / "sources" / "go.toml")
    raw = REPO / "data" / "raw"
    try:
        text = read_verified_text(config, raw)
    except SnapshotError as exc:
        if "not found" in str(exc):
            pytest.skip("GO snapshot not present")
        raise
    result = normalize_go(
        text, config, PrefixRegistry.load(), build_manifest(config, raw, ADAPTER_VERSION)
    )
    registry = PredicateRegistry.load(REPO / "ontologies/predicates/lcbkg_predicates.jsonl")
    part_of = {d.predicate_id for d in registry if d.label == "part of"}
    assert len(part_of) == 1
    hierarchy = ContextHierarchy.from_records(result.entities, result.relations, frozenset(part_of))
    active: dict[str, list[str]] = {}
    obsolete: dict[str, str] = {}
    for e in result.entities:
        if e.entity_type is EntityType.CELLULAR_COMPONENT and e.label:
            if e.obsolete:
                obsolete.setdefault(e.label, e.entity_id)
            else:
                active.setdefault(e.label, []).append(e.entity_id)
    unique = {label: ids[0] for label, ids in active.items() if len(ids) == 1}
    return hierarchy, unique, obsolete


def test_closure_accounting(go: tuple[ContextHierarchy, dict[str, str], dict[str, str]]) -> None:
    summary = go[0].summary()
    (relation_id,) = summary["followed_relation_ids"]
    assert summary["terms"] == {"cellular_component": 4600}
    assert summary["obsolete_terms"] == 523
    assert summary["axioms_used"] == {relation_id: 1802, "subclass_of": 4696}
    assert summary["axioms_skipped"] == {
        "outside_expandable_types": 58016,
        "relation_not_followed": 9120,
    }
    assert summary["sources"] == ["GO@2026-08-05"]


@pytest.mark.parametrize(
    ("record", "query", "expected"),
    [
        ("mitochondrial matrix", "mitochondrion", "narrower"),
        ("mitochondrial inner membrane", "mitochondrion", "narrower"),
        ("mitochondrion", "cytoplasm", "narrower"),
        ("mitochondrion", "organelle", "narrower"),  # is_a
        ("cytosol", "cytoplasm", "narrower"),
        ("nucleoplasm", "nucleus", "narrower"),
        ("cytoplasm", "mitochondrion", "broader"),
        ("mitochondrion", "mitochondrial matrix", "broader"),
        ("mitochondrial intermembrane space", "mitochondrial matrix", None),  # siblings
        ("nucleus", "cytoplasm", None),
        ("nucleus", "mitochondrion", None),
        ("cytosol", "mitochondrion", None),
    ],
)
def test_known_compartment_relations(
    go: tuple[ContextHierarchy, dict[str, str], dict[str, str]],
    record: str,
    query: str,
    expected: str | None,
) -> None:
    hierarchy, ids, _ = go
    assert hierarchy.relate(FIELD, ids[record], ids[query]) == expected


def test_no_cycles_among_compartment_terms(
    go: tuple[ContextHierarchy, dict[str, str], dict[str, str]],
) -> None:
    hierarchy, ids, _ = go
    assert all(t not in hierarchy.ancestors(t) for t in ids.values())


def test_obsolete_compartment_cannot_be_queried(
    go: tuple[ContextHierarchy, dict[str, str], dict[str, str]],
) -> None:
    hierarchy, _, obsolete = go
    term = next(iter(sorted(obsolete.values())))
    with pytest.raises(HierarchyError, match="obsolete"):
        hierarchy.check_query_term(FIELD, term)
