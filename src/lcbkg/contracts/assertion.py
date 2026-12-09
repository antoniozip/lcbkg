"""Contextualized assertion records (PLAN.md 2.1, 2.4)."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, StrictBool, field_validator, model_validator

from lcbkg.contracts.base import (
    CanonicalModel,
    Curie,
    InferenceRecord,
    SchemaVersion,
    invariant_error,
    require_evidence_for_status,
)
from lcbkg.contracts.vocab import Directness, EpistemicStatus, VariableKind


class Context(CanonicalModel):
    """Biological and experimental context. ``None`` means unknown, never universal."""

    taxon_id: Curie | None = None
    cell_type_id: Curie | None = None
    compartment_id: Curie | None = None
    tissue_id: Curie | None = None
    biological_state_id: Curie | None = None
    intervention_id: Curie | None = None
    time: str | None = Field(
        default=None,
        description="Free-text temporal qualifier as stated by the source. Structured time "
        "representation is an open question in ADR 0003.",
    )


class Qualifiers(CanonicalModel):
    """Assertion qualifiers. Sign, directness and epistemic status are independent fields.

    ``sign`` is the direction of effect on the affected variable (+1 increase, -1 decrease);
    ``None`` means unknown or not applicable. It is not a negated finding: an explicit
    "no effect"/"does not regulate" result is expressed with ``negated=True``.
    ``object_variable`` is optional in schema 0.1.0 because many sources do not state it;
    see ADR 0003 for the deferred requirement.
    """

    sign: Literal[-1, 1] | None = None
    directness: Directness = Directness.UNKNOWN
    epistemic_status: EpistemicStatus
    negated: StrictBool = Field(
        default=False, description="True for an explicitly reported negative finding."
    )
    subject_variable: VariableKind | None = None
    object_variable: VariableKind | None = None

    @field_validator("sign", mode="before")
    @classmethod
    def _sign_must_be_int(cls, value: object) -> object:
        # Reject booleans and strings that lax validation would coerce to +/-1.
        if value is not None and (isinstance(value, bool) or not isinstance(value, int)):
            raise invariant_error("sign_not_integer", "sign must be the integer 1, -1 or null")
        return value


class Assertion(CanonicalModel):
    """``a = (subject, predicate, object, context, qualifiers, evidence[])``.

    The assertion identifier is distinct from evidence identifiers. Assertions with
    different contexts are different assertions.
    """

    schema_version: SchemaVersion
    assertion_id: Curie
    subject_id: Curie
    predicate_id: Curie
    object_id: Curie
    context: Context = Field(default_factory=Context)
    qualifiers: Qualifiers
    evidence_ids: tuple[Curie, ...] = ()
    inference: InferenceRecord | None = None

    @model_validator(mode="after")
    def _evidence_matches_epistemic_status(self) -> Assertion:
        require_evidence_for_status(
            self.qualifiers.epistemic_status, self.evidence_ids, self.inference is not None
        )
        return self

    @model_validator(mode="after")
    def _no_self_premise(self) -> Assertion:
        if self.inference and self.assertion_id in self.inference.premise_ids:
            raise invariant_error("self_premise", "an inferred assertion cannot be its own premise")
        return self
