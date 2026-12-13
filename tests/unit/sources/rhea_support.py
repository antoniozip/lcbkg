"""Shared builders for the Rhea adapter tests (S2-03a).

The chemistry and protein identities built here are synthetic test data: they make the
fixture's ChEBI ids and UniProt accessions resolvable, with three deliberate twists
(``CHEBI:15378`` is a secondary id of the synthetic primary ``CHEBI:900001``,
``CHEBI:132151`` is obsolete, ``A0A7U2MMF3`` is absent from the protein identity).
"""

from __future__ import annotations

import datetime as dt
import hashlib
from pathlib import Path

from lcbkg.contracts import Entity, MappingRecord, SourceManifest
from lcbkg.contracts.base import SCHEMA_VERSION, SourceRecordRef
from lcbkg.contracts.manifest import FileChecksum, LicenseInfo
from lcbkg.contracts.vocab import (
    EntityType,
    MappingMethod,
    MappingRelation,
    OntologicalLevel,
    Redistribution,
)
from lcbkg.sources.rhea import RheaSnapshot
from lcbkg.sources.rhea_rdf import RheaParse, seed_chebi_ids
from lcbkg.sources.signor_entities import Identity
from lcbkg.sources.snapshot import SourceConfig

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "rhea"
SYNTH = SourceRecordRef(source_name="synthetic", source_version="0", record_id="test")
CHEM = frozenset({EntityType.CHEMICAL_ENTITY})
SECONDARY = ("CHEBI:15378", "CHEBI:900001")  # (cited secondary, synthetic primary)
OBSOLETE = "CHEBI:132151"
PROTEINS = {"O97959": "NCBITaxon:9913", "Q9NY64": "NCBITaxon:9606", "Q9TXD8": "NCBITaxon:6239"}


def snapshot(name: str, resource: str) -> RheaSnapshot:
    data = (FIXTURES / name).read_bytes()
    config = SourceConfig(
        resource=resource,
        release="143",
        url=(FIXTURES / name).as_uri(),
        file_name=name,
        sha256=hashlib.sha256(data).hexdigest(),
        size_bytes=len(data),
        license_id="CC-BY-4.0",
    )
    manifest = SourceManifest(
        schema_version=SCHEMA_VERSION,
        resource=resource,
        release="143",
        snapshot_id=f"{resource.lower()}-143-{config.sha256[:12]}",
        retrieval_timestamp=dt.datetime(2099, 1, 2, tzinfo=dt.UTC),
        urls=(config.url,),
        files=(FileChecksum(path=name, sha256=config.sha256, size_bytes=len(data)),),
        license=LicenseInfo(license_id="CC-BY-4.0", redistribution=Redistribution.PERMITTED),
        adapter_version="rhea/test",
    )
    return RheaSnapshot(config, manifest)


def _entity(curie: str, etype: EntityType, taxon: str | None = None, obsolete: bool = False):
    return Entity(
        schema_version=SCHEMA_VERSION,
        entity_id=curie,
        entity_type=etype,
        ontological_level=OntologicalLevel.CLASS,
        taxon_id=taxon,
        sources=(SYNTH,),
        obsolete=obsolete,
    )


def chemistry(parse: RheaParse) -> Identity:
    """Every ChEBI id the fixture cites, with the twists described in the module doc."""
    entities, mappings = chemistry_records(parse)
    return Identity.from_records(entities, mappings, entity_types=CHEM)


def chemistry_records(parse: RheaParse) -> tuple[list[Entity], list[MappingRecord]]:
    """The synthetic ChEBI entities and secondary-id mapping behind :func:`chemistry`."""
    cited, primary = SECONDARY
    ids = (seed_chebi_ids(parse) - {cited}) | {primary}
    entities = [_entity(c, EntityType.CHEMICAL_ENTITY, obsolete=c == OBSOLETE) for c in ids]
    mapping = MappingRecord(
        schema_version=SCHEMA_VERSION,
        mapping_id="example:m-1",
        subject_id=primary,
        relation=MappingRelation.EXACT,
        object_id=cited,
        method=MappingMethod.SOURCE_SECONDARY_ID,
        mapping_version="0",
        source=SYNTH,
    )
    return entities, [mapping]


def proteins() -> Identity:
    entities = [_entity(f"uniprot:{a}", EntityType.PROTEIN, t) for a, t in PROTEINS.items()]
    return Identity.from_records(entities, [])
