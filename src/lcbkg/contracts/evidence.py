"""Evidence records (PLAN.md 2.4)."""

from __future__ import annotations

import datetime as dt

from pydantic import Field, model_validator

from lcbkg.contracts.assertion import Context
from lcbkg.contracts.base import (
    CanonicalModel,
    Curie,
    NonEmptyStr,
    SchemaVersion,
    SourceRecordRef,
    invariant_error,
)
from lcbkg.contracts.vocab import ExtractionMethod, ReviewStatus, UncertaintyKind

#: Extraction methods whose output was not curated by the upstream source.
NOT_SOURCE_CURATED_METHODS: frozenset[ExtractionMethod] = frozenset(
    {
        ExtractionMethod.TEXT_MINING,
        ExtractionMethod.LLM_EXTRACTION,
        ExtractionMethod.MODEL_PREDICTION,
        ExtractionMethod.SYNTHETIC_FIXTURE,
    }
)


class Uncertainty(CanonicalModel):
    """Reported uncertainty. Ranges/intervals use ``lower``/``upper``; others use ``value``."""

    kind: UncertaintyKind
    value: float | None = None
    lower: float | None = None
    upper: float | None = None

    @model_validator(mode="after")
    def _shape_matches_kind(self) -> Uncertainty:
        interval = self.kind in {UncertaintyKind.RANGE, UncertaintyKind.CONFIDENCE_INTERVAL_95}
        if interval:
            if self.lower is None or self.upper is None:
                raise invariant_error(
                    "uncertainty_bounds_missing",
                    f"uncertainty kind '{self.kind.value}' requires lower and upper",
                )
            if self.lower > self.upper:
                raise invariant_error(
                    "uncertainty_bounds_inverted", "uncertainty lower bound exceeds upper bound"
                )
        elif self.value is None:
            raise invariant_error(
                "uncertainty_value_missing", f"uncertainty kind '{self.kind.value}' requires value"
            )
        elif self.kind is not UncertaintyKind.OTHER and self.value < 0:
            raise invariant_error(
                "uncertainty_negative", f"uncertainty kind '{self.kind.value}' must be non-negative"
            )
        return self


class QuantitativeMeasurement(CanonicalModel):
    """A measured quantity exactly as reported; no unit conversion is implied."""

    quantity: NonEmptyStr = Field(description="What was measured, as stated by the source.")
    value: float
    unit: str | None = Field(
        default=None, description="Unit as reported (UCUM preferred); null if unreported."
    )
    uncertainty: Uncertainty | None = None
    sample_size: int | None = Field(default=None, ge=1)
    method: str | None = None


class SourceScore(CanonicalModel):
    """A score reported by the upstream source. Never computed or invented by the project."""

    name: NonEmptyStr
    value: float
    scale_description: NonEmptyStr


class SourceAnnotation(CanonicalModel):
    """A source field kept verbatim on evidence (e.g. SIGNOR ``MECHANISM``).

    Annotations record what the source states; they carry no project semantics and are
    never used for inference. ``name`` is the source's own field name.
    """

    name: NonEmptyStr = Field(description="Source field name, e.g. 'MECHANISM'.")
    value: NonEmptyStr = Field(description="Source value as stated (identifiers normalized).")


class Evidence(CanonicalModel):
    """A traceable piece of support for one or more assertions.

    Publication metadata stays empty when the source does not supply it.
    """

    schema_version: SchemaVersion
    evidence_id: Curie
    source: SourceRecordRef
    retrieval_date: dt.date
    publication_ids: tuple[Curie, ...] = ()
    evidence_type_id: Curie | None = Field(
        default=None, description="Evidence & Conclusion Ontology (ECO) term when available."
    )
    experimental_method: str | None = None
    context: Context = Field(default_factory=Context)
    extraction_method: ExtractionMethod
    review_status: ReviewStatus = ReviewStatus.UNREVIEWED
    license_id: str | None = None
    measurements: tuple[QuantitativeMeasurement, ...] = ()
    source_scores: tuple[SourceScore, ...] = ()
    supporting_text: str | None = Field(
        default=None,
        description="Evidence text quoted by the source (e.g. a curator-selected sentence); "
        "verbatim, never generated.",
    )
    source_annotations: tuple[SourceAnnotation, ...] = Field(
        default=(),
        description="Source fields kept verbatim (mechanism, residue, experimental system, "
        "original effect labels); not interpreted.",
    )

    @model_validator(mode="after")
    def _machine_generated_not_source_curated(self) -> Evidence:
        if (
            self.extraction_method in NOT_SOURCE_CURATED_METHODS
            and self.review_status is ReviewStatus.SOURCE_CURATED
        ):
            method = self.extraction_method.value
            raise invariant_error(
                "uncurated_evidence_marked_source_curated",
                f"'{method}' evidence cannot be marked source_curated",
            )
        return self
