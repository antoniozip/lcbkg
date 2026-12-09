"""Model assumption records (AGENTS.md 9, PLAN.md Phase 4).

Only the assumption record is defined in S0-02; the full model intermediate representation
(MIR) is a Phase 4 deliverable (ADR 0006).
"""

from __future__ import annotations

from pydantic import Field, StrictBool, model_validator

from lcbkg.contracts.base import CanonicalModel, Curie, NonEmptyStr, SchemaVersion, invariant_error
from lcbkg.contracts.vocab import AssumptionType, ReviewStatus


class ModelAssumption(CanonicalModel):
    """An explicit assumption used when compiling or simulating a model."""

    schema_version: SchemaVersion
    assumption_id: Curie
    assumption_type: AssumptionType
    statement: NonEmptyStr
    applies_to: tuple[NonEmptyStr, ...] = Field(
        min_length=1, description="Identifiers of model elements (variables, rules, parameters)."
    )
    rationale: NonEmptyStr
    supporting_assertion_ids: tuple[Curie, ...] = ()
    is_illustrative: StrictBool = Field(
        description="True when the value/rule is assumed for illustration, not measured or fitted."
    )
    review_status: ReviewStatus = ReviewStatus.UNREVIEWED

    @model_validator(mode="after")
    def _review_status_is_project_level(self) -> ModelAssumption:
        if self.review_status is ReviewStatus.SOURCE_CURATED:
            raise invariant_error(
                "assumption_source_curated",
                "assumptions are project-authored; 'source_curated' is not valid",
            )
        return self

    @model_validator(mode="after")
    def _non_illustrative_needs_support(self) -> ModelAssumption:
        if not self.is_illustrative and not self.supporting_assertion_ids:
            raise invariant_error(
                "unsupported_non_illustrative_assumption",
                "non-illustrative assumptions require supporting_assertion_ids",
            )
        return self
