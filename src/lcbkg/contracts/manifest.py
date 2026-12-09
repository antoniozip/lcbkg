"""Source snapshot manifests (AGENTS.md 7, PLAN.md 4)."""

from __future__ import annotations

import datetime as dt

from pydantic import Field, field_validator

from lcbkg.contracts.base import CanonicalModel, Curie, NonEmptyStr, SchemaVersion, invariant_error
from lcbkg.contracts.vocab import Redistribution


class FileChecksum(CanonicalModel):
    """A file in a snapshot with its SHA-256 digest."""

    path: NonEmptyStr = Field(description="Path relative to the snapshot root.")
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    size_bytes: int = Field(ge=0)


class LicenseInfo(CanonicalModel):
    """Licensing and reuse terms of a source snapshot."""

    license_id: str | None = Field(default=None, description="SPDX identifier when one applies.")
    terms_url: str | None = None
    redistribution: Redistribution = Redistribution.UNKNOWN
    notes: str | None = None


class SourceManifest(CanonicalModel):
    """Describes an immutable source snapshot consumed by an adapter.

    ``release`` is the official upstream release and stays null when none exists;
    ``snapshot_id`` is always set (the release, or a dated content hash).
    """

    schema_version: SchemaVersion
    resource: NonEmptyStr
    release: str | None = None
    declared_version: str | None = Field(
        default=None,
        description="Version string declared inside the snapshot itself (e.g. OBO "
        "'data-version'), when it differs in kind from the release identifier.",
    )
    snapshot_id: NonEmptyStr
    retrieval_timestamp: dt.datetime
    urls: tuple[NonEmptyStr, ...] = Field(min_length=1)
    files: tuple[FileChecksum, ...] = Field(min_length=1)
    license: LicenseInfo
    adapter_version: NonEmptyStr
    mapping_version: str | None = None
    taxon_coverage: tuple[Curie, ...] = ()
    citation: str | None = None
    access_restrictions: str | None = None
    limitations: tuple[str, ...] = ()

    @field_validator("retrieval_timestamp")
    @classmethod
    def _timezone_aware(cls, value: dt.datetime) -> dt.datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise invariant_error(
                "timestamp_not_timezone_aware", "retrieval_timestamp must be timezone-aware"
            )
        return value

    @field_validator("files")
    @classmethod
    def _unique_paths(cls, value: tuple[FileChecksum, ...]) -> tuple[FileChecksum, ...]:
        paths = [f.path for f in value]
        if len(set(paths)) != len(paths):
            raise invariant_error(
                "duplicate_manifest_path", "file paths must be unique within a manifest"
            )
        return value
