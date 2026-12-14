"""Reactome entity normalization on the release-98 fixtures (S2-04a).

The UniProt identity used here is synthetic test data built from the fixture's own
accessions (one human accession made secondary, one left out).
"""

from __future__ import annotations

import datetime as dt
import hashlib
from pathlib import Path

import pytest

from lcbkg.contracts import Entity, MappingRecord, SourceManifest
from lcbkg.contracts.base import SCHEMA_VERSION, SourceRecordRef
from lcbkg.contracts.canonical import canonical_dict
from lcbkg.contracts.manifest import FileChecksum, LicenseInfo
from lcbkg.contracts.vocab import (
    EntityType,
    MappingMethod,
    MappingRelation,
    OntologicalLevel,
    Redistribution,
)
from lcbkg.sources.output import write_dataset
from lcbkg.sources.reactome import ReactomeEntities, ReactomeSnapshot, normalize_entities
from lcbkg.sources.reactome_biopax import BioPaxDoc, parse_biopax
from lcbkg.sources.signor_entities import Identity
from lcbkg.sources.snapshot import SourceConfig
from lcbkg.validate.checks import validate_dataset
from lcbkg.validate.dataset import load_dataset
from lcbkg.validate.prefixes import PrefixRegistry

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "reactome"
SYN = SourceRecordRef(source_name="synthetic", source_version="0", record_id="t")
SECONDARY = ("Q9UBK2", "P9ZZZ1")  # PPARGC1A made a secondary id of a synthetic primary
MISSING = "Q16539"  # left out of the identity on purpose (if cited)


def _snapshot() -> ReactomeSnapshot:
    config = SourceConfig(
        resource="Reactome",
        release="98",
        url="file:///biopax.zip",
        file_name="biopax.zip",
        sha256="0" * 64,
        size_bytes=1,
        license_id="CC0-1.0",
    )
    manifest = SourceManifest(
        schema_version=SCHEMA_VERSION,
        resource="Reactome",
        release="98",
        snapshot_id="reactome-98-test",
        retrieval_timestamp=dt.datetime(2099, 1, 2, tzinfo=dt.UTC),
        urls=(config.url,),
        files=(FileChecksum(path="biopax.zip", sha256="0" * 64, size_bytes=1),),
        license=LicenseInfo(license_id="CC0-1.0", redistribution=Redistribution.PERMITTED),
        adapter_version="reactome/test",
    )
    return ReactomeSnapshot(config, manifest)


def _doc(name: str) -> BioPaxDoc:
    with (FIXTURES / name).open("rb") as handle:
        return parse_biopax(handle)


def _protein(acc: str, taxon: str) -> Entity:
    return Entity(
        schema_version=SCHEMA_VERSION,
        entity_id=f"uniprot:{acc}",
        entity_type=EntityType.PROTEIN,
        ontological_level=OntologicalLevel.CLASS,
        taxon_id=taxon,
        sources=(SYN,),
    )


def _identity(*docs: BioPaxDoc) -> tuple[Identity, list[Entity], list[MappingRecord]]:
    accs: dict[str, str] = {}
    for doc in docs:
        for ref in doc.of("ProteinReference"):
            taxon = doc.taxon(ref)
            for acc in doc.xrefs(ref, "UniProt"):
                if taxon:
                    accs[acc] = taxon
    cited, primary = SECONDARY
    entities = [_protein(a, t) for a, t in sorted(accs.items()) if a not in (cited, MISSING)]
    entities.append(_protein(primary, "NCBITaxon:9606"))
    mapping = MappingRecord(
        schema_version=SCHEMA_VERSION,
        mapping_id="example:m-sec",
        subject_id=f"uniprot:{primary}",
        relation=MappingRelation.EXACT,
        object_id=f"uniprot:{cited}",
        method=MappingMethod.SOURCE_SECONDARY_ID,
        mapping_version="0",
        source=SYN,
    )
    return Identity.from_records(entities, [mapping]), entities, [mapping]


@pytest.fixture(scope="module")
def human() -> ReactomeEntities:
    doc = _doc("Homo_sapiens_mini.owl")
    identity, _, _ = _identity(doc)
    return normalize_entities(
        doc, "Homo_sapiens.owl", _snapshot(), proteins=identity, registry=PrefixRegistry.load()
    )


@pytest.fixture(scope="module")
def mouse() -> ReactomeEntities:
    doc = _doc("Mus_musculus_mini.owl")
    identity, _, _ = _identity(doc)
    return normalize_entities(
        doc, "Mus_musculus.owl", _snapshot(), proteins=identity, registry=PrefixRegistry.load()
    )


def _by_id(result: ReactomeEntities) -> dict[str, Entity]:
    return {e.entity_id: e for e in [*result.entities, *result.shared]}


def _reasons(result: ReactomeEntities) -> dict[str, str]:
    return {str(q.record_id): q.reason_codes[0] for q in result.quarantine}


def test_proteoform_with_modifications_and_uniprot_xrefs(human: ReactomeEntities) -> None:
    form = _by_id(human)["reactome:R-HSA-1592204"]
    assert form.entity_type is EntityType.PROTEOFORM
    assert form.taxon_id == "NCBITaxon:9606"
    assert form.label == "PPARGC1A [nucleoplasm] {MOD:00046,MOD:00047}"
    assert set(form.xrefs) == {"uniprot:Q9UBK2", "uniprot:P9ZZZ1"}  # cited + primary
    assert form.sources[0].record_id == "R-HSA-1592204"
    assert form.sources[0].raw_record_pointer == "biopax.zip:Homo_sapiens.owl#Protein2"


def test_uniprot_resolution_is_counted(human: ReactomeEntities) -> None:
    counts = human.coverage["uniprot"]
    assert counts["secondary"] >= 1 and counts["primary"] >= 1
    assert counts["not_attempted"] == 1  # the herpesvirus 8 K1 protein: viral, never resolved


def test_host_pathogen_complex_quarantined(human: ReactomeEntities) -> None:
    assert "reactome:R-HSA-9999077" not in _by_id(human)
    assert _reasons(human)["reactome:R-HSA-9999077"] == "complex_taxon_undetermined"


def test_chemical_only_set_is_a_shared_chemical(human: ReactomeEntities) -> None:
    chem = {e.entity_id: e for e in human.shared}["reactome:R-ALL-9674075"]
    assert chem.entity_type is EntityType.CHEMICAL_ENTITY and chem.taxon_id is None
    assert "reactome:R-ALL-9674075" not in {e.entity_id for e in human.entities}


def test_set_with_an_unsupported_member_is_blocked(human: ReactomeEntities) -> None:
    # "Extracellular matrix ligands": one member has no database id at all
    assert _reasons(human)["reactome:R-HSA-381946"] == "set_blocked"


def test_truly_mixed_set_quarantined() -> None:
    """A set of a protein form and ATP (built from fixture parts) mixes kinds."""
    from lcbkg.sources.reactome_biopax import Element

    doc = _doc("Homo_sapiens_mini.owl")
    xref = Element("UnificationXref", (("db", "Reactome"), ("id", "R-HSA-999999901")))
    mixed = Element(
        "PhysicalEntity",
        (("memberPhysicalEntity", "Protein2"), ("memberPhysicalEntity", "SmallMolecule1"),
         ("xref", "XrefMixed"), ("displayName", "synthetic mixed set")),
    )  # fmt: skip
    reaction = Element(
        "BiochemicalReaction",
        (("left", "PhysicalEntityMixed"), ("right", "Protein2"), ("displayName", "synthetic")),
    )
    doc.elements |= {"XrefMixed": xref, "PhysicalEntityMixed": mixed, "BRMixed": reaction}
    identity, _, _ = _identity(doc)
    result = normalize_entities(
        doc, "Homo_sapiens.owl", _snapshot(), proteins=identity, registry=PrefixRegistry.load()
    )
    assert _reasons(result)["reactome:R-HSA-999999901"] == "mixed_entity_set"


def test_set_of_complexes_is_a_complex_class(human: ReactomeEntities) -> None:
    """User decision 2026-12-13 (option A): homogeneous sets take their members' kind."""
    sets = [
        e
        for e in human.entities
        if e.entity_type is EntityType.PROTEIN_COMPLEX
        and e.sources[0].raw_record_pointer == "biopax.zip:Homo_sapiens.owl#Complex10833"
    ]
    assert len(sets) == 1 and sets[0].taxon_id == "NCBITaxon:9606"
    assert "mixed_entity_set" not in {
        q.reason_codes[0] for q in human.quarantine if "Complex10833" in q.location
    }


def test_protein_only_set_is_a_protein_family(human: ReactomeEntities) -> None:
    families = [e for e in human.entities if e.entity_type is EntityType.PROTEIN_FAMILY]
    assert families and all(f.taxon_id == "NCBITaxon:9606" for f in families)


def test_chebi_small_molecules_are_mapped_not_emitted(human: ReactomeEntities) -> None:
    assert human.chebi_ids  # e.g. ATP
    assert all(v.startswith("CHEBI:") for v in human.chebi_ids.values())
    emitted = _by_id(human)
    assert not [k for k in human.chebi_ids if f"reactome:{k}" in emitted]


def test_pathway_entity(human: ReactomeEntities) -> None:
    pathway = _by_id(human)["reactome:R-HSA-380972"]
    assert pathway.entity_type is EntityType.BIOLOGICAL_PROCESS
    assert pathway.label == "Energy dependent regulation of mTOR by LKB1-AMPK"
    assert pathway.taxon_id is None


def test_mouse_inferred_event_entities_not_emitted(mouse: ReactomeEntities) -> None:
    assert mouse.coverage["events"]["BiochemicalReaction"] == {"curated": 1, "inferred": 1}
    assert mouse.coverage["entities"]["Protein"]["only_inferred_use"] > 0
    assert all(e.taxon_id in (None, "NCBITaxon:10090") for e in mouse.entities)
    assert mouse.coverage["uniprot"]["not_attempted"] == 0  # mouse is resolved too


def test_accounting_adds_up(human: ReactomeEntities, mouse: ReactomeEntities) -> None:
    for result in (human, mouse):
        for cls, c in result.coverage["entities"].items():
            parts = c["emitted"] + c["chebi_mapped"] + c["quarantined"]
            parts += c["only_inferred_use"] + c["unused"]
            assert c["input"] == parts, cls


def test_no_person_names_in_output(human: ReactomeEntities) -> None:
    text = " ".join(str(canonical_dict(e)) for e in [*human.entities, *human.shared])
    assert "Authored" not in text and "Reviewed" not in text


def test_output_validates(tmp_path: Path) -> None:
    doc = _doc("Homo_sapiens_mini.owl")
    identity, entities, mappings = _identity(doc)
    result = normalize_entities(
        doc, "Homo_sapiens.owl", _snapshot(), proteins=identity, registry=PrefixRegistry.load()
    )
    out = tmp_path / "ds"
    records = {"entity": [*entities, *result.entities, *result.shared], "mapping": list(mappings)}
    write_dataset(out, records, [], {})  # type: ignore[arg-type]
    dataset, quarantine = load_dataset(out)
    report = validate_dataset(dataset, PrefixRegistry.load(), prior_quarantine=quarantine)
    assert report.quarantined == []


def test_deterministic(human: ReactomeEntities) -> None:
    doc = _doc("Homo_sapiens_mini.owl")
    identity, _, _ = _identity(doc)
    again = normalize_entities(
        doc, "Homo_sapiens.owl", _snapshot(), proteins=identity, registry=PrefixRegistry.load()
    )
    assert [canonical_dict(e) for e in again.entities] == [
        canonical_dict(e) for e in human.entities
    ]
    assert (
        hashlib.sha256(str(again.coverage).encode()).hexdigest()
        == hashlib.sha256(str(human.coverage).encode()).hexdigest()
    )


def test_chebi_mapped_counted_apart_from_emitted(human: ReactomeEntities) -> None:
    small = human.coverage["entities"]["SmallMolecule"]
    assert small["chebi_mapped"] >= 1
    written = sum(
        1
        for e in [*human.entities, *human.shared]
        if "SmallMolecule" in (e.sources[0].raw_record_pointer or "")
    )
    assert small["emitted"] == written  # "emitted" means an entity record was written


def test_chebi_molecule_without_stable_id_is_quarantined() -> None:
    from lcbkg.sources.reactome_biopax import Element

    doc = _doc("Homo_sapiens_mini.owl")
    molecule = Element("SmallMolecule", (("entityReference", "SmallMoleculeReference1"),))
    reaction = Element(
        "BiochemicalReaction", (("left", "SmallMoleculeNoId"), ("right", "Protein2"))
    )
    doc.elements |= {"SmallMoleculeNoId": molecule, "BRNoId": reaction}
    identity, _, _ = _identity(doc)
    result = normalize_entities(
        doc, "Homo_sapiens.owl", _snapshot(), proteins=identity, registry=PrefixRegistry.load()
    )
    assert _reasons(result)["SmallMoleculeNoId"] == "missing_stable_id"


def test_obsolete_uniprot_counted_as_obsolete() -> None:
    doc = _doc("Homo_sapiens_mini.owl")
    _, entities, mappings = _identity(doc)
    stale = [
        e.model_copy(update={"obsolete": True}) if e.entity_id == "uniprot:P54646" else e
        for e in entities
    ]
    result = normalize_entities(
        doc,
        "Homo_sapiens.owl",
        _snapshot(),
        proteins=Identity.from_records(stale, mappings),
        registry=PrefixRegistry.load(),
    )
    assert result.coverage["uniprot"]["obsolete"] >= 1
