"""Identifier mapping records (AGENTS.md 6)."""

from __future__ import annotations

from pydantic import Field, model_validator

from lcbkg.contracts.base import (
    CanonicalModel,
    Curie,
    NonEmptyStr,
    SchemaVersion,
    SourceRecordRef,
    invariant_error,
)
from lcbkg.contracts.vocab import MappingMethod, MappingRelation


class MappingRecord(CanonicalModel):
    """A mapping between two identifiers, or an unresolved mapping with candidates.

    Only a justified ``exact`` mapping may be used to merge records, and the original
    identifiers are always preserved. ``exact`` mappings therefore require a source
    record or an explicit justification.
    """

    schema_version: SchemaVersion
    mapping_id: Curie
    subject_id: Curie
    relation: MappingRelation
    object_id: Curie | None = None
    candidate_ids: tuple[Curie, ...] = Field(
        default=(), description="Ambiguous candidates, only for 'unresolved' mappings."
    )
    method: MappingMethod
    mapping_version: NonEmptyStr
    source: SourceRecordRef | None = None
    justification: str | None = None

    @model_validator(mode="after")
    def _object_matches_relation(self) -> MappingRecord:
        if self.relation is MappingRelation.UNRESOLVED:
            if self.object_id is not None:
                raise invariant_error(
                    "unresolved_mapping_has_object",
                    "unresolved mapping must not have object_id; use candidate_ids",
                )
            if self.subject_id in self.candidate_ids:
                raise invariant_error(
                    "candidate_is_subject", "candidate_ids must not contain subject_id"
                )
            if len(set(self.candidate_ids)) != len(self.candidate_ids):
                raise invariant_error(
                    "duplicate_candidate", "candidate_ids must not contain duplicates"
                )
        else:
            if self.object_id is None:
                raise invariant_error(
                    "mapping_object_required",
                    f"relation '{self.relation.value}' requires object_id",
                )
            if self.candidate_ids:
                raise invariant_error(
                    "candidates_on_resolved_mapping",
                    "candidate_ids are only allowed for unresolved mappings",
                )
            if self.object_id == self.subject_id:
                raise invariant_error("self_mapping", "subject_id and object_id must differ")
        return self

    @model_validator(mode="after")
    def _provenance_requirements(self) -> MappingRecord:
        sourced = {MappingMethod.SOURCE_XREF, MappingMethod.SOURCE_SECONDARY_ID}
        if self.method in sourced and self.source is None:
            raise invariant_error(
                "source_xref_without_source", f"method '{self.method.value}' requires source"
            )
        justified = bool(self.justification and self.justification.strip())
        if self.relation is MappingRelation.EXACT and self.source is None and not justified:
            raise invariant_error(
                "exact_mapping_without_provenance", "exact mapping requires source or justification"
            )
        return self

    @model_validator(mode="after")
    def _lexical_never_exact(self) -> MappingRecord:
        # Display-name similarity alone never establishes identity (AGENTS.md 2).
        if self.method is MappingMethod.LEXICAL_MATCH and self.relation is MappingRelation.EXACT:
            raise invariant_error(
                "lexical_exact_mapping", "lexical_match cannot produce an 'exact' identity mapping"
            )
        return self
