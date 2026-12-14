"""Predicate domain/range widened for Reactome membership (S2-04b, ADR 0013)."""

from __future__ import annotations

from pathlib import Path

from lcbkg.contracts.predicate import PredicateRegistry
from lcbkg.contracts.vocab import EntityType as T

PREDICATES = Path(__file__).resolve().parents[3] / "ontologies/predicates/lcbkg_predicates.jsonl"


def _get(label: str):  # type: ignore[no-untyped-def]
    return PredicateRegistry.load(PREDICATES).by_label(label)


def test_has_member_covers_reactome_sets() -> None:
    d = _get("has member")
    assert {T.PROTEIN_FAMILY, T.PROTEIN_COMPLEX, T.GENE, T.RNA, T.CHEMICAL_ENTITY} <= set(
        d.domain_types
    )
    assert {T.PROTEOFORM, T.PROTEIN_COMPLEX, T.PROTEIN_FAMILY, T.GENE, T.RNA,
            T.CHEMICAL_ENTITY} <= set(d.range_types)  # fmt: skip


def test_has_component_accepts_genes() -> None:
    assert T.GENE in _get("has component").range_types


def test_part_of_accepts_reactions() -> None:
    d = _get("part of")
    assert {T.REACTION, T.TRANSPORT_EVENT} <= set(d.domain_types)
    assert T.BIOLOGICAL_PROCESS in d.range_types
