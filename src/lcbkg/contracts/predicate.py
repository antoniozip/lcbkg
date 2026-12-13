"""Predicate definitions and registry (AGENTS.md 6; PLAN.md 2.3).

Every predicate used by a query or projection must be defined here with explicit
semantics. Nothing is inferred from a predicate's name. ``symmetric``/``transitive`` are
recorded properties only; no inference uses them in schema 0.1.0.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator

from lcbkg.contracts.base import (
    CanonicalModel,
    Curie,
    NonEmptyStr,
    SchemaVersion,
    SourceRecordRef,
    invariant_error,
)
from lcbkg.contracts.io import read_jsonl
from lcbkg.contracts.vocab import (
    Directness,
    EntityType,
    MappingRelation,
    PredicateFamily,
    ReviewStatus,
    VariableKind,
)


class PredicateMapping(CanonicalModel):
    """Mapping of a project predicate to an external relation (e.g. a RO term)."""

    relation: MappingRelation
    target_id: Curie


class PredicateDefinition(CanonicalModel):
    """Semantics of one predicate."""

    schema_version: SchemaVersion
    predicate_id: Curie
    label: NonEmptyStr
    definition: NonEmptyStr
    family: PredicateFamily
    causal_sign: Literal[-1, 1] | None = Field(
        default=None,
        description="Intrinsic sign of a causal predicate (+1 positive, -1 negative); null "
        "when the sign is carried only by assertion qualifiers.",
    )
    domain_types: tuple[EntityType, ...] = Field(
        min_length=1, description="Allowed subject entity types."
    )
    range_types: tuple[EntityType, ...] = Field(
        min_length=1, description="Allowed object entity types."
    )
    implied_directness: Directness | None = Field(
        default=None,
        description="Directness implied by a causal predicate (direct or indirect); null when "
        "the predicate leaves directness open.",
    )
    allowed_object_variables: tuple[VariableKind, ...] = Field(
        default=(),
        description="Affected object variables a causal predicate admits; empty means "
        "unconstrained. A single value is used when an assertion leaves it unknown.",
    )
    symmetric: bool = False
    transitive: bool = False
    scope_note: str | None = Field(
        default=None, description="Project usage note (curation guidance, not a definition)."
    )
    definition_source: SourceRecordRef | None = Field(
        default=None,
        description="Record the label/definition were copied from (e.g. the pinned RO term); "
        "null for project-local predicates.",
    )
    mappings: tuple[PredicateMapping, ...] = ()
    examples: tuple[str, ...] = ()
    counterexamples: tuple[str, ...] = ()
    review_status: ReviewStatus = ReviewStatus.UNREVIEWED

    @model_validator(mode="after")
    def _sign_only_for_causal(self) -> PredicateDefinition:
        if self.causal_sign is not None and self.family is not PredicateFamily.CAUSAL:
            raise invariant_error(
                "sign_on_noncausal_predicate", "causal_sign is only allowed for causal predicates"
            )
        if self.family is PredicateFamily.CAUSAL and self.symmetric:
            raise invariant_error("symmetric_causal_predicate", "causal predicates are directed")
        causal = self.family is PredicateFamily.CAUSAL
        if not causal and (self.implied_directness or self.allowed_object_variables):
            raise invariant_error(
                "implied_qualifier_on_noncausal_predicate",
                "implied_directness/allowed_object_variables are only allowed for causal "
                "predicates",
            )
        if self.implied_directness is Directness.UNKNOWN:
            raise invariant_error(
                "implied_directness_unknown", "use null instead of 'unknown' for implied_directness"
            )
        return self


class PredicateRegistry:
    """Lookup of predicate definitions by identifier."""

    def __init__(self, definitions: list[PredicateDefinition]) -> None:
        self._by_id: dict[str, PredicateDefinition] = {}
        for definition in definitions:
            if definition.predicate_id in self._by_id:
                raise ValueError(f"duplicate predicate definition: {definition.predicate_id}")
            self._by_id[definition.predicate_id] = definition

    @classmethod
    def load(cls, path: Path) -> PredicateRegistry:
        """Load definitions from a JSONL file (fails on the first invalid line)."""
        return cls(read_jsonl(path, PredicateDefinition))

    def get(self, predicate_id: str) -> PredicateDefinition | None:
        """Definition of a predicate, or ``None`` if undefined."""
        return self._by_id.get(predicate_id)

    def by_label(self, label: str) -> PredicateDefinition:
        """The single definition with this exact label (adapters never hard-code RO ids).

        Raises:
            KeyError: if no definition, or more than one, has the label.
        """
        found = [d for d in self._by_id.values() if d.label == label]
        if len(found) != 1:
            raise KeyError(f"expected one predicate labelled {label!r}, found {len(found)}")
        return found[0]

    def __iter__(self) -> Iterator[PredicateDefinition]:
        """Definitions in identifier order."""
        return iter([self._by_id[k] for k in sorted(self._by_id)])

    def __len__(self) -> int:
        return len(self._by_id)
