"""Class-level ontology axioms (ADR 0008).

Ontology axioms are kept apart from :class:`~lcbkg.contracts.Assertion`: they state
what holds for *all* instances of a class (e.g. every mitochondrion is part of some
cytoplasm), not an evidence-backed claim in a biological context. They therefore never
enter causal projections, even when the relation is a regulation relation.
"""

from __future__ import annotations

from pydantic import Field, StrictBool, model_validator

from lcbkg.contracts.base import (
    CanonicalModel,
    Curie,
    NonEmptyStr,
    SchemaVersion,
    SourceRecordRef,
    invariant_error,
)
from lcbkg.contracts.vocab import OntologyAxiomType


class OntologyRelation(CanonicalModel):
    """One class-level axiom between two ontology classes."""

    schema_version: SchemaVersion
    ontology_relation_id: Curie
    subject_id: Curie
    axiom_type: OntologyAxiomType
    relation_id: Curie | None = Field(
        default=None,
        description="Relation of an existential restriction, resolved from the source's own "
        "relation definitions; null for subclass_of.",
    )
    relation_label: str | None = Field(
        default=None, description="Relation name as written in the source (e.g. 'part_of')."
    )
    object_id: Curie
    source: SourceRecordRef

    @model_validator(mode="after")
    def _relation_matches_axiom(self) -> OntologyRelation:
        restriction = self.axiom_type is OntologyAxiomType.EXISTENTIAL_RESTRICTION
        if restriction and self.relation_id is None:
            raise invariant_error(
                "restriction_without_relation", "existential_restriction requires relation_id"
            )
        if not restriction and (self.relation_id or self.relation_label):
            raise invariant_error(
                "relation_on_subclass_axiom", "subclass_of axioms carry no relation"
            )
        if self.subject_id == self.object_id:
            raise invariant_error("self_axiom", "subject_id and object_id must differ")
        return self


class RelationTerm(CanonicalModel):
    """One relation (OBO ``[Typedef]``) of a pinned relation ontology such as RO.

    A catalog entry, not a dataset record: it describes a relation as published by the
    source so that project predicates can be resolved against it by label. Logical
    characteristics are copied verbatim from the source and are documentation only; no
    inference uses them in schema 0.1.0.
    """

    schema_version: SchemaVersion
    relation_id: Curie
    label: NonEmptyStr
    definition: str | None = Field(default=None, description="Source text definition.")
    synonyms: tuple[str, ...] = Field(default=(), description="EXACT synonyms only.")
    obsolete: StrictBool = False
    replaced_by: tuple[Curie, ...] = ()
    parent_ids: tuple[Curie, ...] = Field(default=(), description="``is_a`` parents.")
    inverse_ids: tuple[Curie, ...] = Field(default=(), description="``inverse_of`` targets.")
    domain_ids: tuple[Curie, ...] = ()
    range_ids: tuple[Curie, ...] = ()
    transitive: StrictBool = False
    symmetric: StrictBool = False
    asymmetric: StrictBool = False
    functional: StrictBool = False
    source: SourceRecordRef

    @model_validator(mode="after")
    def _consistent(self) -> RelationTerm:
        if self.replaced_by and not self.obsolete:
            raise invariant_error(
                "replacement_on_active_entity", "replaced_by is only allowed on obsolete relations"
            )
        if self.relation_id in (*self.parent_ids, *self.replaced_by):
            raise invariant_error("self_axiom", "a relation cannot be its own parent/replacement")
        if self.symmetric and self.asymmetric:
            raise invariant_error("symmetric_and_asymmetric", "contradictory characteristics")
        return self
