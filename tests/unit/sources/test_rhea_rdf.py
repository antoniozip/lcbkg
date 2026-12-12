"""Rhea RDF parser on the offline fixture cut from release 143 (S2-03a)."""

from __future__ import annotations

import random
from pathlib import Path

import pytest
from rdflib import Graph

from lcbkg.sources.rhea_rdf import RheaParse, RheaReaction, parse_rhea_rdf, seed_chebi_ids

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "rhea" / "rhea_mini.rdf"


@pytest.fixture(scope="module")
def parsed() -> RheaParse:
    return parse_rhea_rdf(FIXTURE.read_bytes())


def _reaction(parsed: RheaParse, rhea_id: str) -> RheaReaction:
    (found,) = [r for r in parsed.reactions if r.rhea_id == rhea_id]
    return found


def test_all_masters_parsed_in_id_order(parsed: RheaParse) -> None:
    ids = [r.rhea_id for r in parsed.reactions]
    assert ids == sorted(ids, key=int)
    assert set(ids) == {
        "10308", "10660", "10672", "10736", "13621", "14685", "17629", "20157", "42428", "50240",
    }  # fmt: skip
    assert parsed.problems == []


def test_parses_simple_reaction(parsed: RheaParse) -> None:
    r = _reaction(parsed, "10736")
    assert (r.status, r.is_transport, r.is_balanced) == ("Approved", False, True)
    assert len(r.citations) == 8 and all(c.isdigit() for c in r.citations)
    assert r.equation == "a primary alcohol + NAD(+) = an aldehyde + NADH + H(+)"
    sides = {(p.side, p.compound.accession, p.coefficient) for p in r.participants}
    assert sides == {
        ("L", "CHEBI:57540", "1"),
        ("L", "CHEBI:15734", "1"),
        ("R", "CHEBI:57945", "1"),
        ("R", "CHEBI:15378", "1"),
        ("R", "CHEBI:17478", "1"),
    }
    nad = next(p.compound for p in r.participants if p.compound.accession == "CHEBI:57540")
    assert (nad.kind, nad.name, nad.chebi, nad.number) == (
        "SmallMolecule",
        "NAD(+)",
        "CHEBI:57540",
        "57540",
    )


def test_symbolic_coefficients_are_kept_as_stated(parsed: RheaParse) -> None:
    n = {p.compound.accession: p.coefficient for p in _reaction(parsed, "50240").participants}
    assert n["CHEBI:132151"] == "N"
    two_n = {p.compound.accession: p.coefficient for p in _reaction(parsed, "20157").participants}
    assert two_n["GENERIC:14399"] == "2n" and two_n["POLYMER:12871"] == "1"


def test_transport_locations(parsed: RheaParse) -> None:
    r = _reaction(parsed, "17629")
    assert r.is_transport is True
    assert {(p.side, p.compound.accession, p.location) for p in r.participants} == {
        ("L", "CHEBI:16551", "in"),
        ("R", "CHEBI:16551", "out"),
    }


def test_non_transport_has_no_location(parsed: RheaParse) -> None:
    assert all(p.location is None for p in _reaction(parsed, "10736").participants)


def test_generic_compound_has_reactive_parts_and_no_chebi(parsed: RheaParse) -> None:
    left = next(p.compound for p in _reaction(parsed, "10660").participants if p.side == "L")
    assert (left.accession, left.kind, left.number) == (
        "GENERIC:9863",
        "GenericPolypeptide",
        "9863",
    )
    assert left.chebi is None and left.reactive_parts == ("CHEBI:29999",)
    dna = next(p.compound for p in _reaction(parsed, "10672").participants if p.side == "L")
    assert dna.kind == "GenericPolynucleotide" and dna.reactive_parts == ("CHEBI:65263",)


def test_polymer_carries_underlying_chebi(parsed: RheaParse) -> None:
    left = next(p.compound for p in _reaction(parsed, "13621").participants if p.side == "L")
    assert (left.accession, left.kind, left.chebi, left.reactive_parts) == (
        "POLYMER:14708",
        "Polymer",
        "CHEBI:140774",
        (),
    )


def test_statuses_kept_not_dropped(parsed: RheaParse) -> None:
    assert _reaction(parsed, "42428").status == "Preliminary"
    assert _reaction(parsed, "42428").is_balanced is False
    obsolete = _reaction(parsed, "10308")
    assert obsolete.status == "Obsolete" and obsolete.participants == ()


def test_hierarchy_links_counted(parsed: RheaParse) -> None:
    assert parsed.hierarchy_links == 1  # 10736 is a specific instance of 14685


def test_seed_ids_cover_approved_only(parsed: RheaParse) -> None:
    seeds = seed_chebi_ids(parsed)
    assert {"CHEBI:57540", "CHEBI:140774", "CHEBI:29999", "CHEBI:16551"} <= seeds
    assert "CHEBI:57300" not in seeds  # only in Preliminary 42428
    assert all(s.startswith("CHEBI:") for s in seeds)


def test_parse_is_order_independent(parsed: RheaParse) -> None:
    graph = Graph().parse(FIXTURE, format="xml")
    triples = list(graph)
    random.Random(7).shuffle(triples)
    shuffled = Graph()
    for t in triples:
        shuffled.add(t)
    assert parse_rhea_rdf(shuffled.serialize(format="xml").encode()) == parsed


SYNTHETIC = """<?xml version="1.0"?>
<rdf:RDF xmlns:rh="http://rdf.rhea-db.org/"
  xmlns:rdfs="http://www.w3.org/2000/01/rdf-schema#"
  xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
 <rdf:Description rdf:about="http://rdf.rhea-db.org/99990">
  <rdfs:subClassOf rdf:resource="http://rdf.rhea-db.org/Reaction"/>
  <rh:status rdf:resource="http://rdf.rhea-db.org/Approved"/>
  <rh:side rdf:resource="http://rdf.rhea-db.org/99990_L"/>
  <rh:side rdf:resource="http://rdf.rhea-db.org/99990_R"/>
 </rdf:Description>
 <rdf:Description rdf:about="http://rdf.rhea-db.org/99990_L">
  <rh:contains2x rdf:resource="http://rdf.rhea-db.org/Participant_99990_compound_1"/>
 </rdf:Description>
 <rdf:Description rdf:about="http://rdf.rhea-db.org/Participant_99990_compound_1">
  <rh:compound rdf:resource="http://rdf.rhea-db.org/Compound_1"/>
 </rdf:Description>
 <rdf:Description rdf:about="http://rdf.rhea-db.org/Compound_1">
  <rh:accession>CHEBI:1</rh:accession>
  <rdfs:subClassOf rdf:resource="http://rdf.rhea-db.org/SmallMolecule"/>
 </rdf:Description>
 <rdf:Description rdf:about="http://rdf.rhea-db.org/99991">
  <rdfs:subClassOf rdf:resource="http://rdf.rhea-db.org/Reaction"/>
  <rh:status rdf:resource="http://rdf.rhea-db.org/Approved"/>
  <rh:side rdf:resource="http://rdf.rhea-db.org/99991_L"/>
 </rdf:Description>
 <rdf:Description rdf:about="http://rdf.rhea-db.org/99991_L">
  <rh:contains1 rdf:resource="http://rdf.rhea-db.org/Participant_99991_compound_2"/>
 </rdf:Description>
 <rdf:Description rdf:about="http://rdf.rhea-db.org/Participant_99991_compound_2">
  <rh:compound rdf:resource="http://rdf.rhea-db.org/Compound_2"/>
 </rdf:Description>
 <rdf:Description rdf:about="http://rdf.rhea-db.org/Compound_2">
  <rh:accession>X:2</rh:accession>
  <rdfs:subClassOf rdf:resource="http://rdf.rhea-db.org/Mystery"/>
 </rdf:Description>
</rdf:RDF>
"""


def test_malformed_records_are_problems_not_dropped() -> None:
    parse = parse_rhea_rdf(SYNTHETIC.encode())
    assert ("99990", "unknown_coefficient_property") in parse.problems
    assert ("99991", "missing_side") in parse.problems
    assert ("99991", "unknown_compound_class") in parse.problems
    assert [r.rhea_id for r in parse.reactions] == []  # problem reactions are not parsed
