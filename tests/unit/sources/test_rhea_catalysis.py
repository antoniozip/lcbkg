"""Rhea catalysis rows to `capable of` assertions on the release-143 fixture (S2-03a)."""

from __future__ import annotations

import inspect
from pathlib import Path

import pytest
from rhea_support import FIXTURES, PROTEINS, chemistry, proteins, snapshot

from lcbkg.contracts import Entity, MappingRecord
from lcbkg.contracts.base import SCHEMA_VERSION, SourceRecordRef
from lcbkg.contracts.canonical import canonical_dict
from lcbkg.contracts.predicate import PredicateRegistry
from lcbkg.contracts.vocab import EntityType, MappingMethod, MappingRelation, OntologicalLevel
from lcbkg.sources import rhea_catalysis
from lcbkg.sources.rhea import RheaResult, normalize_reactions
from lcbkg.sources.rhea_catalysis import add_catalysis
from lcbkg.sources.rhea_rdf import parse_rhea_rdf
from lcbkg.sources.signor_entities import Identity
from lcbkg.validate.prefixes import PrefixRegistry

PREDICATES = Path(__file__).resolve().parents[3] / "ontologies/predicates/lcbkg_predicates.jsonl"
DIRECTIONS = (FIXTURES / "rhea_directions_mini.tsv").read_text(encoding="utf-8")
CATALYSIS = (FIXTURES / "rhea2uniprot_mini.tsv").read_text(encoding="utf-8")


def _run(
    directions: str = DIRECTIONS, catalysis: str = CATALYSIS, identity: Identity | None = None
) -> RheaResult:
    parse = parse_rhea_rdf((FIXTURES / "rhea_mini.rdf").read_bytes())
    predicates = PredicateRegistry.load(PREDICATES)
    result = normalize_reactions(
        parse,
        snapshot("rhea_mini.rdf", "Rhea"),
        chemistry=chemistry(parse),
        registry=PrefixRegistry.load(),
        predicates=predicates,
    )
    add_catalysis(
        result,
        directions,
        catalysis,
        snapshot("rhea_directions_mini.tsv", "Rhea-directions"),
        snapshot("rhea2uniprot_mini.tsv", "Rhea-UniProt-SwissProt"),
        proteins=identity or proteins(),
        predicates=predicates,
    )
    return result


@pytest.fixture(scope="module")
def result() -> RheaResult:
    return _run()


def _pairs(result: RheaResult) -> set[tuple[str, str]]:
    return {(a.subject_id, a.object_id) for a in result.assertions}


def test_rows_collapse_to_one_assertion_per_protein_and_master(result: RheaResult) -> None:
    assert _pairs(result) == {
        ("uniprot:Q9TXD8", "rhea:10660"),
        ("uniprot:O97959", "rhea:10736"),
        ("uniprot:Q9NY64", "rhea:17629"),
    }
    (assertion,) = [a for a in result.assertions if a.object_id == "rhea:10660"]
    (evidence,) = [e for e in result.evidence if e.evidence_id == assertion.evidence_ids[0]]
    assert [(a.name, a.value) for a in evidence.source_annotations] == [("DIRECTION", "LR,RL,UN")]
    assert evidence.source.source_name == "Rhea-UniProt-SwissProt"
    assert evidence.source.record_id == "RHEA:10660|Q9TXD8"
    assert evidence.source.raw_record_pointer == "rhea2uniprot_mini.tsv:2"


def test_predicate_resolved_by_label(result: RheaResult) -> None:
    capable = PredicateRegistry.load(PREDICATES).by_label("capable of").predicate_id
    assert {a.predicate_id for a in result.assertions} == {capable}
    assert "RO:" not in inspect.getsource(rhea_catalysis)


def test_taxon_from_protein_and_qualifiers(result: RheaResult) -> None:
    for assertion in result.assertions:
        accession = assertion.subject_id.partition(":")[2]
        assert assertion.context.taxon_id == PROTEINS[accession]
        q = assertion.qualifiers
        assert (q.epistemic_status.value, q.sign, q.directness.value, q.negated) == (
            "imported_curated",
            None,
            "unknown",
            False,
        )


def test_master_mismatch_quarantined(result: RheaResult) -> None:
    (item,) = [q for q in result.quarantine if q.record_type == "assertion"]
    assert item.reason_codes == ("master_mismatch",)
    assert item.location == "rhea2uniprot_mini.tsv:11"
    assert ("uniprot:Q9NY64", "rhea:10660") not in _pairs(result)


def test_catalysis_accounting_adds_up(result: RheaResult) -> None:
    c = result.coverage["catalysis"]
    assert c == {
        "input": 11,
        "collapsed": 7,
        "assertions": 3,
        "filtered_protein_not_in_store": 2,
        "filtered_reaction_not_imported": 1,
        "quarantined": 1,
    }
    assert c["input"] == (
        c["collapsed"]
        + c["filtered_protein_not_in_store"]
        + c["filtered_reaction_not_imported"]
        + c["quarantined"]
    )


def test_row_order_does_not_change_output(result: RheaResult) -> None:
    header, *rows = CATALYSIS.splitlines()
    shuffled = "\n".join([header, *reversed(rows)]) + "\n"
    again = _run(catalysis=shuffled)
    assert [a.assertion_id for a in again.assertions] == [a.assertion_id for a in result.assertions]

    def content(r: object) -> str:  # evidence minus its id and line pointer
        d = canonical_dict(r)  # type: ignore[arg-type]
        d.pop("evidence_id", None)
        d["source"].pop("raw_record_pointer", None)
        return str(d)

    # Line numbers legitimately follow the file; everything else must not depend on order.
    assert sorted(map(content, again.evidence)) == sorted(map(content, result.evidence))


def test_unknown_reaction_id_quarantined() -> None:
    out = _run(catalysis=CATALYSIS + "77777\tLR\t77776\tQ9NY64\n")
    codes = [q.reason_codes for q in out.quarantine if q.record_type == "assertion"]
    assert ("unknown_reaction_id",) in codes


@pytest.mark.parametrize(
    ("directions", "catalysis"),
    [
        ("WRONG\tHEADER\n", CATALYSIS),
        (DIRECTIONS, "RHEA_ID\tMASTER_ID\tID\n"),
    ],
)
def test_bad_header_raises(directions: str, catalysis: str) -> None:
    with pytest.raises(ValueError, match="header"):
        _run(directions, catalysis)


SYN = SourceRecordRef(source_name="synthetic", source_version="0", record_id="t")


def _identity_with(secondary: str, primary: str, obsolete: str) -> Identity:
    """Fixture proteins plus a secondary accession and one obsolete entry (synthetic)."""
    obsolete_entity = Entity(
        schema_version=SCHEMA_VERSION,
        entity_id=f"uniprot:{obsolete}",
        entity_type=EntityType.PROTEIN,
        ontological_level=OntologicalLevel.CLASS,
        taxon_id="NCBITaxon:9606",
        sources=(SYN,),
        obsolete=True,
    )
    entities = [*proteins().entities.values(), obsolete_entity]
    mapping = MappingRecord(
        schema_version=SCHEMA_VERSION,
        mapping_id="example:m-sec",
        subject_id=f"uniprot:{primary}",
        relation=MappingRelation.EXACT,
        object_id=f"uniprot:{secondary}",
        method=MappingMethod.SOURCE_SECONDARY_ID,
        mapping_version="0",
        source=SYN,
    )
    return Identity.from_records(entities, [mapping])


def test_cited_secondary_accession_is_kept() -> None:
    identity = _identity_with("P0SEC1", "Q9NY64", "P0OBS1")
    out = _run(catalysis=CATALYSIS + "17629\tUN\t17629\tP0SEC1\n", identity=identity)
    (assertion,) = [a for a in out.assertions if a.object_id == "rhea:17629"]
    assert assertion.subject_id == "uniprot:Q9NY64"
    (evidence,) = [e for e in out.evidence if e.evidence_id == assertion.evidence_ids[0]]
    notes = dict((a.name, a.value) for a in evidence.source_annotations)
    assert notes["cited_accessions"] == "P0SEC1,Q9NY64"


def test_obsolete_or_ambiguous_protein_is_quarantined_not_filtered() -> None:
    identity = _identity_with("P0SEC1", "Q9NY64", "P0OBS1")
    out = _run(catalysis=CATALYSIS + "17629\tUN\t17629\tP0OBS1\n", identity=identity)
    codes = [q.reason_codes for q in out.quarantine if q.record_type == "assertion"]
    assert ("unresolved_identifier",) in codes
    assert out.coverage["catalysis"]["filtered_protein_not_in_store"] == 2  # unchanged
    assert out.coverage["catalysis"]["quarantined"] == 2
