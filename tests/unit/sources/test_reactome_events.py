"""Reactome reaction events and membership on the release-98 fixtures (S2-04b).

The ChEBI identity is synthetic test data built from the fixture's own ChEBI ids, with
ADP(3-) (CHEBI:456216) made a secondary id of the synthetic primary CHEBI:900216.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from test_reactome import SYN, _doc, _identity, _snapshot

from lcbkg.contracts import Assertion, Entity, MappingRecord, ReactionEvent
from lcbkg.contracts.base import SCHEMA_VERSION
from lcbkg.contracts.canonical import canonical_dict
from lcbkg.contracts.predicate import PredicateRegistry
from lcbkg.contracts.vocab import (
    EntityType,
    EventType,
    MappingMethod,
    MappingRelation,
    OntologicalLevel,
    ReactionDirection,
)
from lcbkg.sources.reactome import chebi_seed_ids, normalize_entities
from lcbkg.sources.reactome_biopax import BioPaxDoc
from lcbkg.sources.reactome_events import ReactomeEvents, normalize_events
from lcbkg.sources.signor_entities import Identity
from lcbkg.validate.prefixes import PrefixRegistry

PREDICATES = Path(__file__).resolve().parents[3] / "ontologies/predicates/lcbkg_predicates.jsonl"
CHEM = frozenset({EntityType.CHEMICAL_ENTITY})
HUMAN = "NCBITaxon:9606"


def _chemistry(doc: BioPaxDoc, drop: str | None = None) -> Identity:
    def chem(curie: str) -> Entity:
        return Entity(
            schema_version=SCHEMA_VERSION,
            entity_id=curie,
            entity_type=EntityType.CHEMICAL_ENTITY,
            ontological_level=OntologicalLevel.CLASS,
            sources=(SYN,),
        )

    ids = (chebi_seed_ids(doc) - {"CHEBI:456216", drop}) | {"CHEBI:900216"}
    mapping = MappingRecord(
        schema_version=SCHEMA_VERSION,
        mapping_id="example:m-adp",
        subject_id="CHEBI:900216",
        relation=MappingRelation.EXACT,
        object_id="CHEBI:456216",
        method=MappingMethod.SOURCE_SECONDARY_ID,
        mapping_version="0",
        source=SYN,
    )
    return Identity.from_records([chem(c) for c in ids if c], [mapping], entity_types=CHEM)


def _run(name: str, drop: str | None = None, doc: BioPaxDoc | None = None) -> ReactomeEvents:
    doc = doc or _doc(name)
    name = name.replace("_mini", "")  # the species member name in the real zip
    proteins, _, _ = _identity(doc)
    registry = PrefixRegistry.load()
    entities = normalize_entities(doc, name, _snapshot(), proteins=proteins, registry=registry)
    return normalize_events(
        doc,
        name,
        entities,
        _snapshot(),
        chemistry=_chemistry(doc, drop),
        predicates=PredicateRegistry.load(PREDICATES),
    )


@pytest.fixture(scope="module")
def human() -> ReactomeEvents:
    return _run("Homo_sapiens_mini.owl")


@pytest.fixture(scope="module")
def mouse() -> ReactomeEvents:
    return _run("Mus_musculus_mini.owl")


def _event(result: ReactomeEvents, stable: str) -> ReactionEvent:
    (event,) = [e for e in result.events if e.event_id == f"reactome:{stable}"]
    return event


def _roles(event: ReactionEvent) -> set[tuple[str, str, Any, Any]]:
    return {
        (p.entity_id, p.role.value, p.compartment_id, p.stoichiometry) for p in event.participants
    }


def test_reaction_with_catalyst_and_activator(human: ReactomeEvents) -> None:
    event = _event(human, "R-HSA-200421")
    assert event.direction is ReactionDirection.LEFT_TO_RIGHT
    assert event.context.taxon_id == HUMAN
    roles = {p.role.value for p in event.participants}
    assert {"reactant", "product", "catalyst", "activator"} <= roles
    chem = {(e, r, c) for e, r, c, _ in _roles(event) if e.startswith("CHEBI:")}
    assert ("CHEBI:30616", "reactant", "GO:0005829") in chem  # ATP(4-) in the cytosol
    assert ("CHEBI:900216", "product", "GO:0005829") in chem  # ADP via the secondary id
    assert all(p.compartment_id and p.compartment_id.startswith("GO:") for p in event.participants)


def test_stated_and_unstated_stoichiometry(human: ReactomeEvents) -> None:
    roles = _roles(_event(human, "R-HSA-1592244"))
    assert ("CHEBI:30616", "reactant", "GO:0005654", 2) in roles  # stated: 2 ATP
    assert ("reactome:R-HSA-442481", "reactant", "GO:0005654", None) in roles  # not stated


def test_reaction_with_unavailable_participant_quarantined(human: ReactomeEvents) -> None:
    items = [q for q in human.quarantine if q.record_type == "reaction_event"]
    host = [q for q in items if "R-HSA-9999077" in q.messages[0]]
    assert host and host[0].reason_codes == ("participant_unavailable",)


def test_unknown_chebi_quarantines_reaction() -> None:
    result = _run("Homo_sapiens_mini.owl", drop="CHEBI:30616")
    assert "reactome:R-HSA-200421" not in {e.event_id for e in result.events}
    codes = {q.record_id: q.reason_codes for q in result.quarantine}
    assert codes["reactome:R-HSA-200421"] == ("unresolved_identifier",)
    assert result.coverage["chemistry"]["unresolved"] >= 1


def test_evidence_publications_and_no_names(human: ReactomeEvents) -> None:
    event = _event(human, "R-HSA-1592244")
    (evidence,) = [e for e in human.evidence if e.evidence_id == event.evidence_ids[0]]
    assert evidence.publication_ids == ("pubmed:19112161", "pubmed:21451146")
    assert evidence.source.record_id == "R-HSA-1592244"
    text = str(canonical_dict(evidence))
    assert "Authored" not in text and "Reviewed:" not in text


def test_transport_classification() -> None:
    from lcbkg.sources.reactome_biopax import Element

    doc = _doc("Homo_sapiens_mini.owl")
    reaction = Element(
        "BiochemicalReaction",
        (
            ("left", "SmallMolecule1"),
            ("right", "SmallMolecule29"),
            ("conversionDirection", "LEFT-TO-RIGHT"),
            ("xref", "XrefT"),
        ),
    )  # fmt: skip  -- ATP nucleoplasm -> ATP cytosol
    xref = Element("UnificationXref", (("db", "Reactome"), ("id", "R-HSA-999999902")))
    doc.elements |= {"BRT": reaction, "XrefT": xref}
    result = _run("Homo_sapiens_mini.owl", doc=doc)
    assert _event(result, "R-HSA-999999902").event_type is EventType.TRANSPORT
    assert _event(result, "R-HSA-200421").event_type is EventType.BIOCHEMICAL_REACTION


def test_accounting_adds_up(human: ReactomeEvents, mouse: ReactomeEvents) -> None:
    for result in (human, mouse):
        for cls, c in result.coverage["events"].items():
            assert c["curated"] == c["emitted"] + c["quarantined"], cls
    assert mouse.coverage["events"]["BiochemicalReaction"]["curated"] == 1


def test_deterministic(human: ReactomeEvents) -> None:
    again = _run("Homo_sapiens_mini.owl")
    for name in ("events", "evidence", "assertions"):
        assert [canonical_dict(r) for r in getattr(again, name)] == [
            canonical_dict(r) for r in getattr(human, name)
        ]


def _assertions(result: ReactomeEvents, label: str) -> list[Assertion]:
    pid = PredicateRegistry.load(PREDICATES).by_label(label).predicate_id
    return [a for a in result.assertions if a.predicate_id == pid]


def test_complex_components(human: ReactomeEvents) -> None:
    parts = {
        a.object_id
        for a in _assertions(human, "has component")
        if a.subject_id == "reactome:R-HSA-380961"
    }
    assert len(parts) >= 3  # AMPK heterotrimer: alpha, beta, gamma subunits


def test_chemical_set_members(human: ReactomeEvents) -> None:
    members = {
        a.object_id
        for a in _assertions(human, "has member")
        if a.subject_id == "reactome:R-ALL-9674075"
    }
    # type I PDGFR TKIs: Guide to Pharmacology-only drugs, so Reactome-local chemicals
    assert members == {"reactome:R-ALL-9616920", "reactome:R-ALL-9671491", "reactome:R-ALL-9674072"}


def test_reaction_part_of_pathway(human: ReactomeEvents) -> None:
    pairs = {(a.subject_id, a.object_id) for a in _assertions(human, "part of")}
    assert ("reactome:R-HSA-200421", "reactome:R-HSA-380972") in pairs


def test_membership_respects_predicate_types(human: ReactomeEvents) -> None:
    registry = PredicateRegistry.load(PREDICATES)
    assert human.assertions
    assert all(registry.get(a.predicate_id) is not None for a in human.assertions)
    assert all(a.evidence_ids for a in human.assertions)
    part_of = PredicateRegistry.load(PREDICATES).by_label("part of").predicate_id
    for a in human.assertions:  # complexes/sets: class-level, no context; pathways: species
        assert a.context.taxon_id == (HUMAN if a.predicate_id == part_of else None)


def test_unmapped_controls_are_counted() -> None:
    """Plan ruling 3: controls that are not imported are counted, never dropped silently."""
    from lcbkg.sources.reactome_biopax import Element

    doc = _doc("Homo_sapiens_mini.owl")
    doc.elements |= {
        "CatalysisNoType": Element(
            "Catalysis", (("controller", "Complex4468"), ("controlled", "BiochemicalReaction12174"))
        ),
        "ControlOfPathway": Element(
            "Control",
            (
                ("controlType", "ACTIVATION"),
                ("controller", "Protein2"),
                ("controlled", "Pathway1783"),
            ),
        ),
    }
    result = _run("Homo_sapiens_mini.owl", doc=doc)
    dropped = result.coverage["controls_not_imported"]
    assert dropped == {"control_type:Catalysis:<none>": 1, "target:Pathway": 1}


def test_part_of_drops_are_split_by_reason() -> None:
    from lcbkg.sources.reactome_biopax import Element

    doc = _doc("Homo_sapiens_mini.owl")
    pathway = doc.elements["Pathway1783"]
    doc.elements["Pathway1783"] = Element(
        pathway.tag, (*pathway.props, ("pathwayComponent", "BiochemicalReaction12178"))
    )  # FASL binds FAS: quarantined (host-pathogen inhibitor)
    result = _run("Homo_sapiens_mini.owl", doc=doc)
    assert result.coverage["links_dropped"]["part_of:reaction_quarantined"] == 1
