"""Rhea reaction normalization on the release-143 fixture (S2-03a)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
from rhea_support import FIXTURES, OBSOLETE, SECONDARY, chemistry, chemistry_records, snapshot

from lcbkg.contracts import Evidence, ReactionEvent
from lcbkg.contracts.canonical import canonical_dict
from lcbkg.contracts.predicate import PredicateRegistry
from lcbkg.contracts.vocab import BalanceStatus, EventType, OntologyAxiomType, ReactionDirection
from lcbkg.sources.output import write_dataset
from lcbkg.sources.rhea import RheaResult, normalize_reactions
from lcbkg.sources.rhea_rdf import RheaParse, parse_rhea_rdf
from lcbkg.validate.checks import validate_dataset
from lcbkg.validate.dataset import load_dataset
from lcbkg.validate.prefixes import PrefixRegistry

PREDICATES = Path(__file__).resolve().parents[3] / "ontologies/predicates/lcbkg_predicates.jsonl"


@pytest.fixture(scope="module")
def parse() -> RheaParse:
    return parse_rhea_rdf((FIXTURES / "rhea_mini.rdf").read_bytes())


def _run(parse: RheaParse) -> RheaResult:
    return normalize_reactions(
        parse,
        snapshot("rhea_mini.rdf", "Rhea"),
        chemistry=chemistry(parse),
        registry=PrefixRegistry.load(),
        predicates=PredicateRegistry.load(PREDICATES),
    )


@pytest.fixture(scope="module")
def result(parse: RheaParse) -> RheaResult:
    return _run(parse)


def _event(result: RheaResult, rhea_id: str) -> ReactionEvent:
    (event,) = [e for e in result.events if e.event_id == f"rhea:{rhea_id}"]
    return event


def _evidence(result: RheaResult, event: ReactionEvent) -> Evidence:
    (eid,) = event.evidence_ids
    (evidence,) = [e for e in result.evidence if e.evidence_id == eid]
    return evidence


def test_simple_reaction_event(result: RheaResult) -> None:
    event = _event(result, "14685")
    assert event.event_type is EventType.BIOCHEMICAL_REACTION
    assert event.direction is ReactionDirection.UNKNOWN
    assert event.balance_status is BalanceStatus.BALANCED
    assert canonical_dict(event.context) == canonical_dict(type(event.context)())
    roles = {(p.entity_id, p.role.value, p.stoichiometry) for p in event.participants}
    assert roles == {
        ("CHEBI:13193", "reactant", 1),
        ("CHEBI:15734", "reactant", 1),
        ("CHEBI:17499", "product", 1),
        ("CHEBI:17478", "product", 1),
    }
    assert event.epistemic_status.value == "imported_curated"


def test_evidence_carries_pubmed_citations(result: RheaResult) -> None:
    evidence = _evidence(result, _event(result, "13621"))
    assert evidence.publication_ids == ("pubmed:8534970", "pubmed:8611744", "pubmed:9063973")
    assert (evidence.source.source_name, evidence.source.record_id) == ("Rhea", "RHEA:13621")
    assert evidence.source.source_version == "143"
    assert evidence.license_id == "CC-BY-4.0"


def test_secondary_chebi_rewritten_with_cited_id(result: RheaResult) -> None:
    cited, primary = SECONDARY
    event = _event(result, "10736")
    ids = {p.entity_id for p in event.participants}
    assert primary in ids and cited not in ids
    notes = {(a.name, a.value) for a in _evidence(result, event).source_annotations}
    assert (f"cited_id:{primary}|product", cited) in notes


def test_obsolete_chebi_quarantines_reaction(result: RheaResult) -> None:
    assert "rhea:50240" not in {e.event_id for e in result.events}
    (item,) = [q for q in result.quarantine if q.record_id == "rhea:50240"]
    assert item.reason_codes == ("unresolved_identifier",)
    assert OBSOLETE in item.messages[0] and "obsolete" in item.messages[0]


def test_symbolic_coefficient_unknown_balance_and_annotation(result: RheaResult) -> None:
    event = _event(result, "20157")
    assert event.balance_status is BalanceStatus.UNKNOWN
    two_n = [p for p in event.participants if p.entity_id == "rheacomp:14399"]
    assert two_n and two_n[0].stoichiometry is None
    notes = {(a.name, a.value) for a in _evidence(result, event).source_annotations}
    assert ("coefficient:rheacomp:14399|reactant", "2n") in notes


def test_transport_event_sides(result: RheaResult) -> None:
    event = _event(result, "17629")
    assert event.event_type is EventType.TRANSPORT
    sides = {(p.entity_id, p.role.value, p.location_side) for p in event.participants}
    assert sides == {("CHEBI:16551", "reactant", "in"), ("CHEBI:16551", "product", "out")}
    assert all(p.compartment_id is None for p in event.participants)


def test_generic_compound_entity_and_has_part(result: RheaResult) -> None:
    (entity,) = [e for e in result.entities if e.entity_id == "rheacomp:9863"]
    assert entity.entity_type.value == "chemical_entity"
    assert entity.label == "L-seryl-[protein]" and entity.taxon_id is None
    assert entity.sources[0].record_id == "GENERIC:9863"
    has_part = PredicateRegistry.load(PREDICATES).by_label("has part").predicate_id
    (rel,) = [r for r in result.relations if r.subject_id == "rheacomp:9863"]
    assert (rel.axiom_type, rel.relation_id, rel.object_id) == (
        OntologyAxiomType.EXISTENTIAL_RESTRICTION,
        has_part,
        "CHEBI:29999",
    )


def test_polymer_entity_xref(result: RheaResult) -> None:
    (entity,) = [e for e in result.entities if e.entity_id == "rheacomp:14708"]
    assert entity.xrefs == ("CHEBI:140774",)
    assert not [r for r in result.relations if r.subject_id == "rheacomp:14708"]


def test_compounds_of_quarantined_reactions_not_emitted(result: RheaResult) -> None:
    assert "rheacomp:12583" not in {e.entity_id for e in result.entities}  # only in 50240


def test_preliminary_and_obsolete_filtered_and_counted(result: RheaResult) -> None:
    ids = {e.event_id for e in result.events}
    assert not {"rhea:42428", "rhea:10308"} & ids
    counts = result.coverage["reactions"]
    assert (counts["filtered_preliminary"], counts["filtered_obsolete"]) == (1, 1)


def test_accounting_adds_up(result: RheaResult) -> None:
    c = result.coverage["reactions"]
    assert c["input"] == 10
    assert c["input"] == (
        c["accepted"] + c["filtered_preliminary"] + c["filtered_obsolete"] + c["quarantined"]
    )
    assert c["accepted"] == len(result.events) == 7
    assert result.coverage["hierarchy_links_not_imported"] == 1
    assert result.coverage["chemistry"]["secondary"] >= 1


def test_parse_problems_are_quarantined(parse: RheaParse) -> None:
    broken = replace(parse, problems=[("99990", "unknown_coefficient_property")])
    out = _run(broken)
    assert out.coverage["reactions"]["input"] == 11
    assert out.coverage["reactions"]["quarantined"] == 2
    (item,) = [q for q in out.quarantine if q.record_id == "rhea:99990"]
    assert item.reason_codes == ("unknown_coefficient_property",)


@pytest.mark.parametrize(
    ("stated", "symbolic", "expected"),
    [
        (True, False, BalanceStatus.BALANCED),
        (True, True, BalanceStatus.UNKNOWN),
        (False, False, BalanceStatus.UNBALANCED),
        (None, False, BalanceStatus.UNKNOWN),
    ],
)
def test_balance_mapping(parse: RheaParse, stated, symbolic, expected) -> None:
    base = next(r for r in parse.reactions if r.rhea_id == "14685")
    parts = base.participants
    if symbolic:
        parts = (replace(parts[0], coefficient="N"), *parts[1:])
    changed = replace(parse, reactions=[replace(base, is_balanced=stated, participants=parts)])
    (event,) = _run(changed).events
    assert event.balance_status is expected


def test_output_is_deterministic(parse: RheaParse, result: RheaResult) -> None:
    again = _run(parse)
    for name in ("events", "entities", "relations", "evidence"):
        first = [canonical_dict(r) for r in getattr(result, name)]
        assert first == [canonical_dict(r) for r in getattr(again, name)]
    assert [e.event_id for e in result.events] == sorted(e.event_id for e in result.events)


def test_output_with_chemistry_passes_validation(
    parse: RheaParse, result: RheaResult, tmp_path: Path
) -> None:
    entities, mappings = chemistry_records(parse)
    out = tmp_path / "combined"
    records = {
        "entity": [*entities, *result.entities],
        "mapping": list(mappings),
        "reaction_event": list(result.events),
        "ontology_relation": list(result.relations),
        "evidence": list(result.evidence),
    }
    write_dataset(out, records, [], {})  # type: ignore[arg-type]
    dataset, quarantine = load_dataset(out)
    report = validate_dataset(dataset, PrefixRegistry.load(), prior_quarantine=quarantine)
    assert report.quarantined == []


def test_annotations_name_role_and_side(parse: RheaParse) -> None:
    """Same compound on both sides with symbolic coefficients: annotations stay distinct."""
    base = next(r for r in parse.reactions if r.rhea_id == "17629")
    parts = tuple(replace(p, coefficient="N" if p.side == "L" else "2n") for p in base.participants)
    out = _run(replace(parse, reactions=[replace(base, participants=parts)]))
    (event,) = out.events
    notes = {(a.name, a.value) for a in _evidence(out, event).source_annotations}
    assert notes == {
        ("coefficient:CHEBI:16551|reactant|in", "N"),
        ("coefficient:CHEBI:16551|product|out", "2n"),
    }


def test_unknown_status_is_quarantined_not_filtered(parse: RheaParse) -> None:
    base = next(r for r in parse.reactions if r.rhea_id == "14685")
    out = _run(replace(parse, reactions=[replace(base, status="unknown")]))
    assert out.events == []
    assert out.coverage["reactions"]["filtered_preliminary"] == 0
    assert out.coverage["reactions"]["quarantined"] == 1
    assert out.quarantine[0].reason_codes == ("unknown_status",)


def test_participant_kind_counts(result: RheaResult) -> None:
    assert result.coverage["participants_by_compound_kind"] == {
        "generic_polynucleotide": 2,
        "generic_polypeptide": 4,
        "polymer": 4,
        "small_molecule": 12,
    }
