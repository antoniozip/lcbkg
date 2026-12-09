"""Shared primitives for canonical records: base model, CURIE type, source references."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from lcbkg.contracts.vocab import EVIDENCE_REQUIRED_STATUSES, EpistemicStatus

#: Schema version of every record type in this package.
SCHEMA_VERSION = "0.1.0"

SchemaVersion = Literal["0.1.0"]

#: Compact URI ``prefix:local_id``. This is a syntactic check only: strings such as
#: ``http://x.org/a`` also match. Prefix validity against a pinned registry is checked in
#: validation (S1-01). The ``example`` prefix is reserved for illustrations.
Curie = Annotated[
    str,
    Field(
        pattern=r"^[A-Za-z][A-Za-z0-9_.\-]*:[^\s]+$",
        description="Compact URI (prefix:local_id).",
        examples=["NCBITaxon:9606", "GO:0005737"],
    ),
]

NonEmptyStr = Annotated[str, Field(min_length=1)]


class CanonicalModel(BaseModel):
    """Base for all canonical records: immutable, closed-world field set."""

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        use_enum_values=False,
        validate_default=True,
        # NaN/inf would serialize to JSON null and silently become "unknown".
        allow_inf_nan=False,
    )


def require_evidence_for_status(
    status: EpistemicStatus,
    evidence_ids: tuple[str, ...],
    has_inference: bool,
) -> None:
    """Shared epistemic-status invariants for assertions and events.

    Raises:
        ValueError: if curated/observed items lack evidence, inferred items lack an
            inference record, non-inferred items carry one, or evidence ids repeat.
    """
    if status in EVIDENCE_REQUIRED_STATUSES and not evidence_ids:
        raise ValueError(f"epistemic_status '{status.value}' requires at least one evidence_id")
    if status is EpistemicStatus.INFERRED and not has_inference:
        raise ValueError("epistemic_status 'inferred' requires an inference record")
    if status is not EpistemicStatus.INFERRED and has_inference:
        raise ValueError("inference record is only allowed for epistemic_status 'inferred'")
    if len(set(evidence_ids)) != len(evidence_ids):
        raise ValueError("evidence_ids must not contain duplicates")


class InferenceRecord(BaseModel):
    """How a derived assertion or event was inferred."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    rule_id: NonEmptyStr = Field(description="Identifier of the documented inference rule.")
    premise_ids: tuple[Curie, ...] = Field(
        min_length=1, description="Identifiers of the premise assertions or events."
    )

    @model_validator(mode="after")
    def _unique_premises(self) -> InferenceRecord:
        if len(set(self.premise_ids)) != len(self.premise_ids):
            raise ValueError("premise_ids must not contain duplicates")
        return self


class SourceRecordRef(CanonicalModel):
    """Pointer to the original upstream record an item was derived from."""

    source_name: NonEmptyStr = Field(description="Upstream resource name, e.g. 'SIGNOR'.")
    source_version: NonEmptyStr = Field(
        description="Release identifier, or dated content-hashed snapshot id when the source "
        "has no official version. Never invented."
    )
    record_id: NonEmptyStr = Field(description="Identifier of the original upstream record.")
    raw_record_pointer: str | None = Field(
        default=None,
        description="Location of the raw record inside the snapshot (file path + line/offset).",
    )
