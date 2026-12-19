"""Build configuration and build manifest contracts (PLAN.md 7, 12; gate G2).

``build_manifest.json`` must be byte-identical for identical pinned inputs, configuration
and code. Wall-clock run metadata is kept out of it (``build_run.json``).
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import Field, SerializerFunctionWrapHandler, model_serializer, model_validator

from lcbkg.contracts.base import CanonicalModel, NonEmptyStr, SchemaVersion, invariant_error
from lcbkg.contracts.manifest import FileChecksum


class BuildConfig(CanonicalModel):
    """Resolved build configuration. Paths are recorded exactly as configured."""

    input: NonEmptyStr | None = Field(
        default=None, description="Input dataset directory (JSONL per record type)."
    )
    inputs: tuple[NonEmptyStr, ...] = Field(
        default=(),
        description="Several input dataset directories validated together as one dataset "
        "(e.g. identity + relation sources); exclusive with 'input'.",
    )
    release: bool = Field(
        default=False, description="Release mode: reject example: ids and synthetic evidence."
    )
    emit_rdf: bool = Field(default=True, description="Write canonical N-Triples (graph.nt).")
    shacl: bool = Field(default=True, description="Validate the RDF projection with SHACL.")
    expected_quarantine: dict[str, NonEmptyStr] = Field(
        default_factory=dict,
        description="Reviewed quarantine reason codes a release may carry, each with its "
        "justification (ADR 0014). Any other code blocks release_ready. Omitted when empty.",
    )

    @model_validator(mode="after")
    def _one_input_form(self) -> BuildConfig:
        if (self.input is None) == (not self.inputs):
            raise ValueError("set exactly one of 'input' or 'inputs'")
        if len(set(self.inputs)) != len(self.inputs):
            raise ValueError("'inputs' must not repeat a directory")
        return self

    @model_serializer(mode="wrap")
    def _omit_unused_input_form(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        # Keep single-input manifests byte-identical to those written before 'inputs'.
        data: dict[str, Any] = handler(self)
        if data.get("input") is None:
            data.pop("input", None)
        if not data.get("inputs"):
            data.pop("inputs", None)
        if not data.get("expected_quarantine"):  # keeps pre-ADR-0014 manifests byte-identical
            data.pop("expected_quarantine", None)
        return data

    def input_dirs(self) -> tuple[str, ...]:
        """Configured input directories, in order."""
        return (self.input,) if self.input is not None else self.inputs


class SourceSnapshotRef(CanonicalModel):
    """A source snapshot consumed by the build."""

    resource: NonEmptyStr
    snapshot_id: NonEmptyStr
    release: str | None = None
    manifest_sha256: str = Field(
        pattern=r"^[0-9a-f]{64}$", description="Hash of the canonical manifest record."
    )


class PrefixRegistryRef(CanonicalModel):
    """Pinned prefix registry used for validation and RDF expansion."""

    version: NonEmptyStr
    files: tuple[FileChecksum, ...] = Field(min_length=1)


class CodeVersion(CanonicalModel):
    """Code and dependency state of the build."""

    package_version: NonEmptyStr
    git_commit: str | None = Field(default=None, pattern=r"^[0-9a-f]{40}$")
    git_dirty: bool | None = Field(
        default=None, description="True if tracked files had uncommitted changes."
    )
    lockfile_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


class RecordCount(CanonicalModel):
    """Numerator/denominator accounting for one record type."""

    record_type: NonEmptyStr
    input: int = Field(ge=0)
    accepted: int = Field(ge=0)
    quarantined: int = Field(ge=0)

    @model_validator(mode="after")
    def _accounting(self) -> RecordCount:
        if self.input != self.accepted + self.quarantined:
            raise invariant_error("count_mismatch", "input must equal accepted + quarantined")
        return self


class ReasonCount(CanonicalModel):
    """Number of quarantined records carrying a reason code."""

    code: NonEmptyStr
    count: int = Field(ge=1)


class BuildManifest(CanonicalModel):
    """Deterministic description of a canonical store build."""

    schema_version: SchemaVersion
    build_kind: Literal["lcbkg-canonical-store"] = "lcbkg-canonical-store"
    content_hash: str = Field(
        pattern=r"^[0-9a-f]{64}$",
        description="SHA-256 over the canonical JSON list of accepted-record files and their "
        "hashes. Independent of input order, run time and code revision.",
    )
    config: BuildConfig
    config_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    inputs: tuple[FileChecksum, ...]
    outputs: tuple[FileChecksum, ...] = Field(min_length=1)
    source_snapshots: tuple[SourceSnapshotRef, ...] = ()
    prefix_registry: PrefixRegistryRef
    code: CodeVersion
    counts: tuple[RecordCount, ...] = Field(min_length=1)
    reason_codes: tuple[ReasonCount, ...] = ()
    unexpected_reason_codes: tuple[ReasonCount, ...] | None = Field(
        default=None,
        description="reason_codes not listed in config.expected_quarantine (ADR 0014). "
        "Written only when the config lists expected codes; absent (None) in other and "
        "pre-ADR-0014 manifests, where every reason code counts as unexpected.",
    )
    warnings: tuple[str, ...] = ()
    shacl_conforms: bool | None = None
    release_ready: bool = Field(
        description="True only for release-mode builds passing SHACL whose quarantine "
        "carries only reviewed expected reason codes (ADR 0014)."
    )

    def unexpected_codes(self) -> tuple[ReasonCount, ...]:
        """Reason codes outside ``config.expected_quarantine`` (derived, never trusted)."""
        expected = self.config.expected_quarantine
        return tuple(r for r in self.reason_codes if r.code not in expected)

    @model_validator(mode="after")
    def _release_ready_is_earned(self) -> BuildManifest:
        unexpected = self.unexpected_codes()
        recorded = self.unexpected_reason_codes
        if recorded is not None and recorded != unexpected:
            raise invariant_error(
                "unexpected_reason_codes_mismatch",
                "unexpected_reason_codes must list the reason_codes outside expected_quarantine",
            )
        if not self.release_ready:
            return self
        if not self.config.release or unexpected or self.shacl_conforms is not True:
            raise invariant_error(
                "release_ready_unearned",
                "release_ready requires release mode, SHACL conformance and a quarantine "
                "made only of expected reason codes",
            )
        return self

    @model_serializer(mode="wrap")
    def _omit_empty_unexpected(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        data: dict[str, Any] = handler(self)
        if data.get("unexpected_reason_codes") is None:  # pre-ADR-0014 manifests unchanged
            data.pop("unexpected_reason_codes", None)
        return data
