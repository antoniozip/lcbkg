"""Registry groundwork for Rhea (S2-03a): local prefix, predicate ranges, typed identity.

Identity records are synthetic (``example`` source); CHEBI/uniprot ids are syntactic only.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from lcbkg.contracts import Entity
from lcbkg.contracts.base import SCHEMA_VERSION, SourceRecordRef
from lcbkg.contracts.mapping import MappingRecord
from lcbkg.contracts.predicate import PredicateRegistry
from lcbkg.contracts.vocab import (
    EntityType,
    MappingMethod,
    MappingRelation,
    OntologicalLevel,
)
from lcbkg.sources.signor_entities import Identity
from lcbkg.validate.prefixes import PrefixRegistry

REPO = Path(__file__).resolve().parents[3]
PREDICATES = REPO / "ontologies" / "predicates" / "lcbkg_predicates.jsonl"
SRC = SourceRecordRef(source_name="synthetic", source_version="0", record_id="r1")
CHEM = frozenset({EntityType.CHEMICAL_ENTITY})


def _entity(curie: str, etype: EntityType, *, obsolete: bool = False) -> Entity:
    taxon = "NCBITaxon:9606" if etype is EntityType.PROTEIN else None
    return Entity(
        schema_version=SCHEMA_VERSION,
        entity_id=curie,
        entity_type=etype,
        ontological_level=OntologicalLevel.CLASS,
        taxon_id=taxon,
        sources=(SRC,),
        obsolete=obsolete,
    )


def _secondary(primary: str, secondary: str) -> MappingRecord:
    return MappingRecord(
        schema_version=SCHEMA_VERSION,
        mapping_id=f"example:m-{secondary.split(':')[1]}",
        subject_id=primary,
        relation=MappingRelation.EXACT,
        object_id=secondary,
        method=MappingMethod.SOURCE_SECONDARY_ID,
        mapping_version="0",
        source=SRC,
    )


def test_rheacomp_curie_is_valid_and_release_allowed() -> None:
    registry = PrefixRegistry.load()
    assert registry.check("rheacomp:10594", release=True) is None
    issue = registry.check("rheacomp:GENERIC_10594")
    assert issue is not None and issue.code == "local_id_pattern_mismatch"


def test_by_label_finds_one_definition() -> None:
    registry = PredicateRegistry.load(PREDICATES)
    assert registry.by_label("capable of").label == "capable of"
    with pytest.raises(KeyError):
        registry.by_label("no such relation")


def test_capable_of_accepts_reaction_objects() -> None:
    capable = PredicateRegistry.load(PREDICATES).by_label("capable of")
    assert {EntityType.REACTION, EntityType.TRANSPORT_EVENT} <= set(capable.range_types)
    assert EntityType.PROTEIN in capable.domain_types


def test_has_part_accepts_chemical_subjects() -> None:
    has_part = PredicateRegistry.load(PREDICATES).by_label("has part")
    assert EntityType.CHEMICAL_ENTITY in has_part.domain_types
    assert EntityType.CHEMICAL_ENTITY in has_part.range_types


def test_identity_indexes_requested_types_only() -> None:
    entities = [
        _entity("CHEBI:1", EntityType.CHEMICAL_ENTITY),
        _entity("uniprot:P00001", EntityType.PROTEIN),
    ]
    identity = Identity.from_records(entities, [], entity_types=CHEM)
    assert identity.resolve("CHEBI:1").how == "primary"
    assert identity.resolve("uniprot:P00001").how == "unresolved"


def test_identity_secondary_chemical_resolves_to_primary() -> None:
    identity = Identity.from_records(
        [_entity("CHEBI:1", EntityType.CHEMICAL_ENTITY)],
        [_secondary("CHEBI:1", "CHEBI:2")],
        entity_types=CHEM,
    )
    resolution = identity.resolve("CHEBI:2")
    assert resolution.how == "secondary"
    assert resolution.entity is not None and resolution.entity.entity_id == "CHEBI:1"


def test_identity_obsolete_entity_does_not_resolve() -> None:
    identity = Identity.from_records(
        [_entity("CHEBI:1", EntityType.CHEMICAL_ENTITY, obsolete=True)], [], entity_types=CHEM
    )
    resolution = identity.resolve("CHEBI:1")
    assert resolution.how == "obsolete"
    assert resolution.entity is None


def test_identity_default_is_unchanged_for_proteins() -> None:
    entities = [
        _entity("CHEBI:1", EntityType.CHEMICAL_ENTITY),
        _entity("uniprot:P00001", EntityType.PROTEIN),
    ]
    identity = Identity.from_records(entities, [])
    assert identity.resolve("uniprot:P00001").how == "primary"
    assert identity.resolve("CHEBI:1").how == "unresolved"
