"""Pinned source snapshots: config, fetch, verification and manifests (AGENTS.md 7).

A snapshot lives at ``<raw_root>/<resource-lowercase>/<release>/<file_name>`` with a
``RETRIEVED_AT`` file (UTC ISO 8601). Snapshots are immutable: ``fetch`` never
overwrites, verifies SHA-256 and size before keeping a download, and makes files
read-only. ``build_manifest`` never invents metadata: a missing retrieval time or any
hash/size/version mismatch is an error.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import shutil
import stat
import tomllib
import urllib.request
from pathlib import Path

from pydantic import Field

from lcbkg.contracts import SourceManifest
from lcbkg.contracts.base import SCHEMA_VERSION, CanonicalModel, NonEmptyStr
from lcbkg.contracts.manifest import FileChecksum, LicenseInfo
from lcbkg.contracts.vocab import Redistribution
from lcbkg.sources.obo import parse_lines

RETRIEVED_AT = "RETRIEVED_AT"
CHUNK = 1 << 20


class SnapshotError(RuntimeError):
    """A snapshot is missing, altered, or inconsistent with its config."""


class SourceConfig(CanonicalModel):
    """Pinned description of one official source release."""

    resource: NonEmptyStr
    release: NonEmptyStr = Field(description="Official release identifier (never invented).")
    url: NonEmptyStr
    file_name: NonEmptyStr = Field(pattern=r"^[A-Za-z0-9._-]+$")
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    size_bytes: int = Field(ge=1)
    data_version: str | None = Field(
        default=None, description="Expected OBO 'data-version' header, if the format has one."
    )
    license_id: str | None = None
    terms_url: str | None = None
    redistribution: Redistribution = Redistribution.UNKNOWN
    citation: str | None = None
    taxon_coverage: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()


def load_source_config(path: Path) -> SourceConfig:
    """Load a ``[source]`` table from a TOML file."""
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    if "source" not in data:
        raise SnapshotError(f"{path}: missing [source] table")
    return SourceConfig.model_validate(data["source"])


def snapshot_dir(config: SourceConfig, raw_root: Path) -> Path:
    """Directory of a snapshot."""
    return raw_root / config.resource.lower() / config.release


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def obo_data_version(path: Path) -> str | None:
    """Read the ``data-version`` header of an OBO file (header only)."""
    with path.open(encoding="utf-8") as handle:
        return parse_lines(iter(handle)).header_value("data-version")


def verify_snapshot(config: SourceConfig, raw_root: Path) -> Path:
    """Check presence, size, SHA-256 and (for OBO) ``data-version``; return the file path.

    Raises:
        SnapshotError: on any mismatch.
    """
    path = snapshot_dir(config, raw_root) / config.file_name
    if not path.is_file():
        raise SnapshotError(f"snapshot not found: {path} (run `lcbkg source fetch`)")
    size = path.stat().st_size
    if size != config.size_bytes:
        raise SnapshotError(f"{path}: size {size} != pinned {config.size_bytes}")
    digest = _sha256(path)
    if digest != config.sha256:
        raise SnapshotError(f"{path}: sha256 {digest} != pinned {config.sha256}")
    if config.data_version is not None:
        found = obo_data_version(path)
        if found != config.data_version:
            raise SnapshotError(f"{path}: data-version {found!r} != {config.data_version!r}")
    return path


def fetch(config: SourceConfig, raw_root: Path) -> Path:
    """Download the pinned release if absent, verify it, and make it read-only.

    An existing snapshot is verified, never re-downloaded or overwritten.

    Raises:
        SnapshotError: if the download or an existing file fails verification.
    """
    directory = snapshot_dir(config, raw_root)
    target = directory / config.file_name
    if target.exists():
        return verify_snapshot(config, raw_root)
    directory.mkdir(parents=True, exist_ok=True)
    partial = directory / (config.file_name + ".partial")
    retrieved = dt.datetime.now(dt.UTC).replace(microsecond=0)
    try:
        with urllib.request.urlopen(config.url, timeout=120) as response, partial.open("wb") as out:
            shutil.copyfileobj(response, out, CHUNK)
        digest, size = _sha256(partial), partial.stat().st_size
        if (digest, size) != (config.sha256, config.size_bytes):
            raise SnapshotError(
                f"download does not match pin: sha256 {digest}, size {size} "
                f"(expected {config.sha256}, {config.size_bytes}); not kept"
            )
        partial.rename(target)
    finally:
        partial.unlink(missing_ok=True)
    (directory / RETRIEVED_AT).write_text(retrieved.isoformat().replace("+00:00", "Z") + "\n")
    for path in (target, directory / RETRIEVED_AT):
        path.chmod(path.stat().st_mode & ~(stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))
    return verify_snapshot(config, raw_root)


def retrieved_at(config: SourceConfig, raw_root: Path) -> dt.datetime:
    """Recorded retrieval time of a snapshot.

    Raises:
        SnapshotError: if the record is missing or not a timezone-aware timestamp.
    """
    path = snapshot_dir(config, raw_root) / RETRIEVED_AT
    if not path.is_file():
        raise SnapshotError(f"missing {RETRIEVED_AT} for {config.resource} {config.release}")
    text = path.read_text(encoding="utf-8").strip().replace("Z", "+00:00")
    try:
        value = dt.datetime.fromisoformat(text)
    except ValueError as exc:
        raise SnapshotError(f"{path}: invalid timestamp {text!r}") from exc
    if value.tzinfo is None:
        raise SnapshotError(f"{path}: timestamp lacks a timezone")
    return value


def build_manifest(config: SourceConfig, raw_root: Path, adapter_version: str) -> SourceManifest:
    """Build the ``SourceManifest`` of a verified local snapshot."""
    path = verify_snapshot(config, raw_root)
    limitations = list(config.limitations)
    if config.data_version:
        limitations.append(f"File header data-version: {config.data_version}.")
    return SourceManifest(
        schema_version=SCHEMA_VERSION,
        resource=config.resource,
        release=config.release,
        snapshot_id=f"{config.resource.lower()}-{config.release}-{config.sha256[:12]}",
        retrieval_timestamp=retrieved_at(config, raw_root),
        urls=(config.url,),
        files=(FileChecksum(path=path.name, sha256=config.sha256, size_bytes=config.size_bytes),),
        license=LicenseInfo(
            license_id=config.license_id,
            terms_url=config.terms_url,
            redistribution=config.redistribution,
        ),
        adapter_version=adapter_version,
        taxon_coverage=config.taxon_coverage,
        citation=config.citation,
        limitations=tuple(limitations),
    )
