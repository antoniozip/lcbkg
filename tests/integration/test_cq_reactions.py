"""Opt-in reaction competency question on the S2-04c store (ADR 0012, ADR 0013).

"Which reactions involve AMP, and which enzymes catalyse them?" on
``data/releases/energy-stress-s2-04c``. Chemicals are addressed by their ChEBI labels.
The Rhea answers are those measured on the S2-03c store on 2026-12-13
(docs/reports/s2-03-rhea-chebi.md), selected with ``source == "rhea"``; the store now
also holds Reactome reactions (measured 2026-12-14, docs/reports/s2-04-reactome.md).
Rhea reactions have unknown direction and context: these are candidate reactions, not
reactions shown to run in a human cell.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest

from lcbkg.contracts.predicate import PredicateRegistry
from lcbkg.query.commands import load_input
from lcbkg.query.lookup import EntityIndex
from lcbkg.query.reactions import CAVEATS, ReactionQueryError, reactions_for

pytestmark = [pytest.mark.integration, pytest.mark.slow, pytest.mark.scientific]

REPO = Path(__file__).resolve().parents[2]
#: ``LCBKG_CQ_STORE`` runs the questions on another store built from the same inputs
#: (e.g. release lcbkg-2026.12.0); relative paths resolve against the repository.
STORE = REPO / os.environ.get("LCBKG_CQ_STORE", "data/releases/energy-stress-s2-04c")
PREDICATES = REPO / "ontologies" / "predicates" / "lcbkg_predicates.jsonl"
HUMAN = "NCBITaxon:9606"


@pytest.fixture(scope="module")
def world() -> dict[str, Any]:
    if not (STORE / "build_manifest.json").is_file():
        pytest.skip("S2-04c store not built")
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


def _rhea(out: dict[str, Any]) -> list[dict[str, Any]]:
    return [r for r in out["reactions"] if r["source"] == "rhea"]


def _counts(reactions: list[dict[str, Any]]) -> dict[str, int]:
    return {
        "reactions": len(reactions),
        "with_catalyst": sum(1 for r in reactions if r["catalysts"]),
    }


def test_neutral_amp_matches_no_rhea_reaction_without_expansion(world: dict[str, Any]) -> None:
    amp = world["chem"]("adenosine 5'-monophosphate")  # the form SIGNOR cites
    out = _query(world, amp)
    assert _counts(_rhea(out)) == {"reactions": 0, "with_catalyst": 0}
    assert all(r["caveats"] == list(CAVEATS) for r in _rhea(out))


def test_conjugate_expansion_reaches_the_ph73_form(world: dict[str, Any]) -> None:
    amp = world["chem"]("adenosine 5'-monophosphate")
    amp2 = world["chem"]("adenosine 5'-monophosphate(2-)")  # Rhea's pH 7.3 species
    out = _query(world, amp, expand=frozenset({"conjugates"}))
    assert _counts(_rhea(out)) == {"reactions": 626, "with_catalyst": 148}
    assert all(r["caveats"] == list(CAVEATS) for r in _rhea(out))
    matches = [m for r in _rhea(out) for m in r["matches"]]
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
        for r in _rhea(out)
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
    assert len(_rhea(everyone)) == len(_rhea(human))  # Rhea reactions kept (no event taxon)
    taxa = {c["taxon_id"] for r in _rhea(human) for c in r["catalysts"]}
    assert taxa == {HUMAN}
    assert len({c["taxon_id"] for r in _rhea(everyone) for c in r["catalysts"]}) > 1


def test_reactome_amp_reactions_by_species(world: dict[str, Any]) -> None:
    amp = world["chem"]("adenosine 5'-monophosphate")
    everyone = _query(world, amp, expand=frozenset({"conjugates"}), taxon_id=None)
    human = _query(world, amp, expand=frozenset({"conjugates"}))
    reactome = [r for r in everyone["reactions"] if r["source"] == "reactome"]
    reactome_human = [r for r in human["reactions"] if r["source"] == "reactome"]
    assert (len(reactome), len(reactome_human)) == (107, 98)
    assert {r["context_taxon_id"] for r in reactome_human} == {HUMAN}
    assert all(r["direction"] != "unknown" for r in reactome_human)
    assert not [c for r in reactome_human for c in r["caveats"] if "direction unknown" in c]


def test_protein_query_rejected(world: dict[str, Any]) -> None:
    ak1 = "uniprot:P00568"  # a catalyst found above; a protein is not a reaction participant here
    with pytest.raises(ReactionQueryError, match="not a chemical entity"):
        _query(world, ak1)
