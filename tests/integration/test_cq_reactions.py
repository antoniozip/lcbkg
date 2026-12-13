"""Opt-in reaction competency question on the S2-03c store (ADR 0012).

"Which reactions involve AMP, and which enzymes catalyse them?" on
``data/releases/energy-stress-s2-03c``. Chemicals are addressed by their ChEBI labels;
expected values were measured on 2026-12-13 from the pinned inputs
(docs/reports/s2-03-rhea-chebi.md).
Rhea reactions have unknown direction and context: these are candidate reactions, not
reactions shown to run in a human cell.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from lcbkg.contracts.predicate import PredicateRegistry
from lcbkg.query.commands import load_input
from lcbkg.query.lookup import EntityIndex
from lcbkg.query.reactions import CAVEATS, ReactionQueryError, reactions_for

pytestmark = [pytest.mark.integration, pytest.mark.slow, pytest.mark.scientific]

REPO = Path(__file__).resolve().parents[2]
STORE = REPO / "data" / "releases" / "energy-stress-s2-03c"
PREDICATES = REPO / "ontologies" / "predicates" / "lcbkg_predicates.jsonl"
HUMAN = "NCBITaxon:9606"


@pytest.fixture(scope="module")
def world() -> dict[str, Any]:
    if not (STORE / "build_manifest.json").is_file():
        pytest.skip("S2-03c store not built")
    dataset, _ = load_input(STORE)
    index = EntityIndex(dataset)

    def chem(label: str) -> str:
        hits = [h for h in index.lookup(label).hits if h.label == label]
        assert len(hits) == 1 and hits[0].entity_type == "chemical_entity", (label, hits)
        return hits[0].entity_id

    capable = PredicateRegistry.load(PREDICATES).by_label("capable of").predicate_id
    return {"dataset": dataset, "index": index, "chem": chem, "capable": capable}


def _query(world: dict[str, Any], chemical: str, **kw: Any) -> dict[str, Any]:
    kw.setdefault("expand", frozenset())
    kw.setdefault("taxon_id", HUMAN)
    return reactions_for(world["dataset"], chemical, capable_of=world["capable"], **kw)


def test_neutral_amp_matches_no_rhea_reaction_without_expansion(world: dict[str, Any]) -> None:
    amp = world["chem"]("adenosine 5'-monophosphate")  # the form SIGNOR cites
    out = _query(world, amp)
    assert out["counts"] == {"reactions": 0, "with_catalyst": 0}
    assert out["caveats"] == list(CAVEATS)


def test_conjugate_expansion_reaches_the_ph73_form(world: dict[str, Any]) -> None:
    amp = world["chem"]("adenosine 5'-monophosphate")
    amp2 = world["chem"]("adenosine 5'-monophosphate(2-)")  # Rhea's pH 7.3 species
    out = _query(world, amp, expand=frozenset({"conjugates"}))
    assert out["counts"] == {"reactions": 626, "with_catalyst": 148}
    matches = [m for r in out["reactions"] for m in r["matches"]]
    assert {m["via"] for m in matches} == {"conjugate"}
    assert {m["entity_id"] for m in matches} == {amp2}
    assert (
        out["expanded_ids"][amp2]["path"][0] == amp
        and out["expanded_ids"][amp2]["path"][-1] == amp2
    )


def test_adenylate_kinase_reaction_with_human_catalysts(world: dict[str, Any]) -> None:
    labels = {"ATP(4-)", "adenosine 5'-monophosphate(2-)", "ADP(3-)"}
    amp = world["chem"]("adenosine 5'-monophosphate")
    out = _query(world, amp, expand=frozenset({"conjugates"}))
    (reaction,) = [
        r
        for r in out["reactions"]
        if {p["label"] for p in r["participants"]} == labels and len(r["participants"]) == 3
    ]
    assert reaction["event_id"] == "rhea:12973"
    assert reaction["direction"] == "unknown"
    stoich = {p["label"]: (p["role"], p["stoichiometry"]) for p in reaction["participants"]}
    assert stoich["ADP(3-)"] == ("product", 2.0)  # side R, coefficient 2; no direction implied
    catalysts = reaction["catalysts"]
    assert len(catalysts) == 8 and all(c["taxon_id"] == HUMAN for c in catalysts)
    assert all("denylate kinase" in (c["label"] or "") for c in catalysts)
    assert all(c["evidence_ids"] for c in catalysts)
    assert reaction["publication_ids"]


def test_taxon_filter_is_strict(world: dict[str, Any]) -> None:
    amp = world["chem"]("adenosine 5'-monophosphate")
    everyone = _query(world, amp, expand=frozenset({"conjugates"}), taxon_id=None)
    human = _query(world, amp, expand=frozenset({"conjugates"}))
    assert everyone["counts"]["reactions"] == human["counts"]["reactions"]  # reactions kept
    taxa = {c["taxon_id"] for r in human["reactions"] for c in r["catalysts"]}
    assert taxa == {HUMAN}
    assert len({c["taxon_id"] for r in everyone["reactions"] for c in r["catalysts"]}) > 1


def test_protein_query_rejected(world: dict[str, Any]) -> None:
    ak1 = "uniprot:P00568"  # a catalyst found above; a protein is not a reaction participant here
    with pytest.raises(ReactionQueryError, match="not a chemical entity"):
        _query(world, ak1)
