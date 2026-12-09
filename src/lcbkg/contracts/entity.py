"""Entity records (PLAN.md 2.2)."""

from __future__ import annotations

from pydantic import Field, model_validator

from lcbkg.contracts.base import (
    CanonicalModel,
    Curie,
    SchemaVersion,
    SourceRecordRef,
    invariant_error,
)
from lcbkg.contracts.vocab import SPECIES_QUALIFIED_TYPES, EntityType, OntologicalLevel


class Entity(CanonicalModel):
    """A biological or contextual entity.

    Identity is ``entity_id`` plus ``entity_type`` and (for molecular entities) ``taxon_id``.
    ``label`` and ``synonyms`` are display data only and never establish identity.
    ``xrefs`` are cross-references as asserted by the source; they are not identity merges
    (identity mappings are separate ``MappingRecord`` items).
    """

    schema_version: SchemaVersion
    entity_id: Curie
    entity_type: EntityType
    ontological_level: OntologicalLevel
    taxon_id: Curie | None = Field(
        default=None,
        description="Required for species-qualified molecular entity types; null otherwise "
        "means not species-specific or unknown, never a default organism.",
    )
    label: str | None = None
    synonyms: tuple[str, ...] = ()
    xrefs: tuple[Curie, ...] = ()
    sources: tuple[SourceRecordRef, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _species_qualified_types_need_taxon(self) -> Entity:
        if self.entity_type in SPECIES_QUALIFIED_TYPES and self.taxon_id is None:
            msg = f"entity_type '{self.entity_type.value}' is species-qualified; taxon_id required"
            raise invariant_error("taxon_required", msg)
        return self

    @model_validator(mode="after")
    def _xrefs_exclude_self(self) -> Entity:
        if self.entity_id in self.xrefs:
            raise invariant_error("self_xref", "xrefs must not contain the entity's own entity_id")
        return self
