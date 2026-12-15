"""Opt-in Reactome competency questions on the S2-04c store (ADR 0013).

Expected values were measured on 2026-12-14 on ``data/releases/energy-stress-s2-04c``
(docs/reports/s2-04-reactome.md). Pathway membership is curated structure: it does not
establish that a protein is active in the pathway in a given cell.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest

from lcbkg.contracts.predicate import PredicateRegistry
from lcbkg.query.commands import load_input
from lcbkg.query.pathways import pathways_for

pytestmark = [pytest.mark.integration, pytest.mark.slow, pytest.mark.scientific]

REPO = Path(__file__).resolve().parents[2]
#: ``LCBKG_CQ_STORE`` runs the questions on another store built from the same inputs
#: (e.g. release lcbkg-2026.12.0); relative paths resolve against the repository.
STORE = REPO / os.environ.get("LCBKG_CQ_STORE", "data/releases/energy-stress-s2-04c")
PREDICATES = REPO / "ontologies" / "predicates" / "lcbkg_predicates.jsonl"
HUMAN, MOUSE = "NCBITaxon:9606", "NCBITaxon:10090"
AMPK = "reactome:R-HSA-380961"  # AMPK heterotrimer [cytosol]
ALPHA_SET = "reactome:R-HSA-381845"  # AMPK alpha [cytosol]
LKB1_AMPK_MTOR = "reactome:R-HSA-380972"  # Energy dependent regulation of mTOR by LKB1-AMPK


@pytest.fixture(scope="module")
def world() -> dict[str, Any]:
    if not (STORE / "build_manifest.json").is_file():
        pytest.skip("S2-04c store not built")
    dataset, _ = load_input(STORE)
    registry = PredicateRegistry.load(PREDICATES)
    return {
        "dataset": dataset,
        "registry": registry,
        "entities": {e.entity_id: e for e in dataset.of("entity")},
    }


def _objects(world: dict[str, Any], subject: str, label: str) -> list[str]:
    pid = world["registry"].by_label(label).predicate_id
    return sorted(
        a.object_id
        for a in world["dataset"].of("assertion")
        if a.subject_id == subject and a.predicate_id == pid
    )


def test_ampk_heterotrimer_components_are_cytosolic_subunit_sets(world: dict[str, Any]) -> None:
    entities = world["entities"]
    assert entities[AMPK].entity_type.value == "protein_complex"
    assert entities[AMPK].taxon_id == HUMAN
    parts = _objects(world, AMPK, "has component")
    assert {entities[p].label for p in parts} == {
        "AMPK alpha [cytosol]",
        "AMPK beta [cytosol]",
        "AMPK gamma [cytosol]",
    }
    assert {entities[p].entity_type.value for p in parts} == {"protein_family"}
    members = _objects(world, ALPHA_SET, "has member")
    assert [(entities[m].label, entities[m].xrefs) for m in members] == [
        ("PRKAA2 [cytosol]", ("uniprot:P54646",)),
        ("PRKAA1 [cytosol]", ("uniprot:Q13131",)),
    ]


@pytest.mark.parametrize("protein", ["uniprot:Q13131", "uniprot:P54646"])
def test_ampk_alpha_reaches_the_lkb1_ampk_mtor_pathway(world: dict[str, Any], protein: str) -> None:
    out = pathways_for(
        world["dataset"],
        protein,
        predicates=world["registry"],
        taxon_id=HUMAN,
        expand=frozenset(),
    )
    path = out["matched_entities"][AMPK]["path"]
    assert path[0] == protein and path[-2:] == [ALPHA_SET, AMPK]
    assert out["matched_entities"][path[1]]["via"] == "xref"
    (pathway,) = [p for p in out["pathways"] if p["pathway"] == LKB1_AMPK_MTOR]
    assert pathway["direct"] is True
    assert pathway["label"] == "Energy dependent regulation of mTOR by LKB1-AMPK"
    assert "reactome:R-HSA-380927" in pathway["via_reactions"]
    assert out["caveats"]


def test_inferred_mouse_event_is_absent_and_curated_mouse_events_keep_their_taxon(
    world: dict[str, Any],
) -> None:
    events = [r for r in world["dataset"].of("reaction_event")]
    assert "reactome:R-MMU-68610" not in {r.event_id for r in events}  # computationally inferred
    mouse = [r for r in events if r.event_id.startswith("reactome:R-MMU-")]
    assert len(mouse) == 1194
    assert {r.context.taxon_id for r in mouse} == {MOUSE}


def test_pathways_containing_amp_reactions(world: dict[str, Any]) -> None:
    """Plan CQ: pathways with AMP reactions include the LKB1-AMPK-mTOR pathway."""
    out = pathways_for(
        world["dataset"],
        "CHEBI:16027",  # adenosine 5'-monophosphate; Reactome cites its conjugate forms
        predicates=world["registry"],
        taxon_id=HUMAN,
        expand=frozenset({"conjugates"}),
    )
    by_id = {p["pathway"]: p for p in out["pathways"]}
    assert LKB1_AMPK_MTOR in by_id
    assert by_id[LKB1_AMPK_MTOR]["direct"] is True
    assert {r["context_taxon_id"] for r in out["reactions"]} <= {HUMAN, None}
    print("AMP pathways", out["counts"], by_id[LKB1_AMPK_MTOR])
