"""Shared primitives for canonical records: base model, CURIE type, source references."""

from __future__ import annotations

from typing import Annotated, Final, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic_core import PydanticCustomError

from lcbkg.contracts.vocab import EVIDENCE_REQUIRED_STATUSES, EpistemicStatus

#: Schema version written by this package. 0.2.0 (S2-03a, ADR 0012) adds the optional
#: ``Participant.location_side``; records declaring 0.1.0 remain readable (read
#: compatibility) as long as they do not use fields introduced later.
SCHEMA_VERSION: Final = "0.2.0"

SchemaVersion = Literal["0.1.0", "0.2.0"]

#: Compact URI ``prefix:local_id``. Syntactic check only (IRI-unsafe characters such as
#: ``<>"{}|\\^`` and whitespace are rejected); strings such as
#: ``http://x.org/a`` also match. Prefix validity against a pinned registry is checked in
#: validation (S1-01). The ``example`` prefix is reserved for illustrations.
#: Characters that cannot appear unescaped in an IRI are excluded from local ids.
CURIE_PATTERN = r"^[A-Za-z][A-Za-z0-9_.\-]*:[^\s<>\"{}|\\^`]+$"

Curie = Annotated[
    str,
    Field(
        pattern=CURIE_PATTERN,
        description="Compact URI (prefix:local_id).",
        examples=["NCBITaxon:9606", "GO:0005737"],
    ),
]

NonEmptyStr = Annotated[str, Field(min_length=1)]


def invariant_error(code: str, message: str) -> PydanticCustomError:
    """Build a contract violation whose pydantic error ``type`` is the stable ``code``.

    Codes are part of the data contract (quarantine reason codes); never rename them
    without a schema version bump.
    """
    return PydanticCustomError(code, message.replace("{", "{{").replace("}", "}}"))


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

    @model_validator(mode="after")
    def _no_duplicate_list_values(self) -> CanonicalModel:
        # Lists are sets semantically (order and multiplicity are not preserved in RDF).
        for name in type(self).model_fields:
            value = getattr(self, name)
            if isinstance(value, tuple) and len(value) > 1:
                keys = [v.model_dump_json() if isinstance(v, BaseModel) else repr(v) for v in value]
                if len(set(keys)) != len(keys):
                    raise invariant_error("duplicate_value", f"{name} must not contain duplicates")
        return self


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
        raise invariant_error(
            "evidence_required",
            f"epistemic_status '{status.value}' requires at least one evidence_id",
        )
    if status is EpistemicStatus.INFERRED and not has_inference:
        raise invariant_error(
            "inference_required", "epistemic_status 'inferred' requires an inference record"
        )
    if status is not EpistemicStatus.INFERRED and has_inference:
        raise invariant_error(
            "inference_not_allowed",
            "inference record is only allowed for epistemic_status 'inferred'",
        )
    if len(set(evidence_ids)) != len(evidence_ids):
        raise invariant_error("duplicate_evidence_id", "evidence_ids must not contain duplicates")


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
            raise invariant_error("duplicate_premise", "premise_ids must not contain duplicates")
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
