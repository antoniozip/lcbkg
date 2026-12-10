"""Class-level ontology axioms (ADR 0008).

Ontology axioms are kept apart from :class:`~lcbkg.contracts.Assertion`: they state
what holds for *all* instances of a class (e.g. every mitochondrion is part of some
cytoplasm), not an evidence-backed claim in a biological context. They therefore never
enter causal projections, even when the relation is a regulation relation.
"""

from __future__ import annotations

from pydantic import Field, model_validator

from lcbkg.contracts.base import (
    CanonicalModel,
    Curie,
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
