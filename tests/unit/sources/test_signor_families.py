"""SIGNOR protein family resolution on synthetic fixtures (S2-02e, ADR 0010)."""

from __future__ import annotations

from pathlib import Path

import pytest

from lcbkg.contracts import Entity, MappingRecord
from lcbkg.contracts.base import SCHEMA_VERSION, SourceRecordRef
from lcbkg.contracts.vocab import EntityType, MappingMethod, MappingRelation, OntologicalLevel
from lcbkg.sources.signor_entities import Identity, ListEntry, read_entity_list
from lcbkg.sources.signor_families import FamilyResult, build_families

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "signor" / "families_mini.csv"
HUMAN, MOUSE = "NCBITaxon:9606", "NCBITaxon:10090"


def _protein(curie: str, taxon: str, kind: EntityType = EntityType.PROTEIN) -> Entity:
    return Entity(
        schema_version=SCHEMA_VERSION,
        entity_id=curie,
        entity_type=kind,
        ontological_level=OntologicalLevel.CLASS,
        taxon_id=taxon,
        label=f"synthetic {curie}",
        sources=(SourceRecordRef(source_name="synthetic", source_version="0", record_id=curie),),
    )


def _secondary(subject: str, secondary: str) -> MappingRecord:
    return MappingRecord(
        schema_version=SCHEMA_VERSION,
        mapping_id=f"example:sec-{subject.partition(':')[2]}-{secondary.partition(':')[2]}",
        subject_id=subject,
        relation=MappingRelation.EXACT,
        object_id=secondary,
        method=MappingMethod.SOURCE_SECONDARY_ID,
        mapping_version="synthetic",
        source=SourceRecordRef(source_name="synthetic", source_version="0", record_id=subject),
    )


IDENTITY = Identity.from_records(
    [
        _protein("uniprot:Q9ZZZ1", HUMAN),
        _protein("uniprot:Q9ZZZ7", HUMAN),
        _protein("uniprot.isoform:Q9ZZZ1-2", HUMAN, EntityType.PROTEIN_ISOFORM),
        _protein("uniprot:P9ZZZ6", MOUSE),
    ],
    [
        _secondary("uniprot:Q9ZZZ1", "uniprot:Q9ZZZ2"),
        _secondary("uniprot:Q9ZZZ1", "uniprot:Q9ZZZ3"),
        _secondary("uniprot:P9ZZZ6", "uniprot:Q9ZZZ3"),  # claimed twice: ambiguous
    ],
)


@pytest.fixture(scope="module")
def families() -> tuple[FamilyResult, list[str]]:
    entries, conflicts = read_entity_list(FIXTURE.read_text())
    return build_families(entries, IDENTITY), conflicts


@pytest.mark.scientific
def test_family_taxa_and_rejections(families: tuple[FamilyResult, list[str]]) -> None:
    out, conflicts = families
    assert conflicts == ["SIGNOR-PF6"]
    assert out.taxa == {"SIGNOR-PF1": HUMAN, "SIGNOR-PF4": HUMAN}
    assert {k: v[0] for k, v in out.rejected.items()} == {
        "SIGNOR-PF2": "family_taxon_undetermined",
        "SIGNOR-PF3": "family_taxon_undetermined",
        "SIGNOR-PF5": "family_taxon_undetermined",
    }
    assert "Q0ZZZ9 (unresolved_identifier)" in out.rejected["SIGNOR-PF2"][1]
    assert "Q9ZZZ3 (ambiguous_secondary_accession)" in out.rejected["SIGNOR-PF5"][1]
    assert "NCBITaxon:10090" in out.rejected["SIGNOR-PF3"][1]
    assert out.listed == {f"SIGNOR-PF{i}" for i in range(1, 6)}


@pytest.mark.scientific
def test_family_members_resolved(families: tuple[FamilyResult, list[str]]) -> None:
    out, _ = families
    assert set(out.members) == {"SIGNOR-PF1", "SIGNOR-PF4"}
    assert [m.curie for m in out.members["SIGNOR-PF1"]] == ["uniprot:Q9ZZZ1", "uniprot:Q9ZZZ7"]
    assert [m.curie for m in out.members["SIGNOR-PF4"]] == [
        "uniprot:Q9ZZZ1",
        "uniprot.isoform:Q9ZZZ1-2",
    ]
    assert out.member_problems == []


@pytest.mark.scientific
def test_non_uniprot_member_blocks() -> None:
    entry = ListEntry("SIGNOR-PF9", "with chemical", "Q9ZZZ1, CHEBI:15422", 2)
    out = build_families({"SIGNOR-PF9": entry}, IDENTITY)
    assert out.taxa == {}
    code, detail = out.rejected["SIGNOR-PF9"]
    assert code == "family_taxon_undetermined"
    assert "CHEBI:15422 (unresolved_identifier)" in detail


def test_duplicate_member_after_resolution_is_reported() -> None:
    entry = ListEntry("SIGNOR-PF8", "dup via secondary", "Q9ZZZ1, Q9ZZZ2", 2)
    out = build_families({"SIGNOR-PF8": entry}, IDENTITY)
    assert [m.curie for m in out.members["SIGNOR-PF8"]] == ["uniprot:Q9ZZZ1"]
    assert out.member_problems == [("SIGNOR-PF8", "Q9ZZZ2", "duplicate_member")]
