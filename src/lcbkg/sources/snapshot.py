"""Pinned source snapshots: config, fetch, verification and manifests (AGENTS.md 7).

Layout: ``<raw_root>/<resource-lowercase>/<release>/`` holds the data file, a
``RETRIEVED_AT`` record (UTC ISO 8601) and, if the download was redirected,
``RESOLVED_URL``. Snapshots are immutable:

* ``fetch`` runs under an exclusive lock, downloads to a unique temporary file with a
  size cap, verifies SHA-256 and size, makes it read-only and publishes it with a
  hard link (which cannot replace an existing file); it never overwrites.
* Incomplete states (data file without ``RETRIEVED_AT``, or ``RETRIEVED_AT`` without
  data file) are reported, never repaired automatically.
* ``read_verified_text`` hashes and decodes the same bytes it returns, so adapters
  never parse a file that changed after verification. Symlinks are rejected.
* Nothing is invented: missing retrieval time or any mismatch is an error.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import os
import tempfile
import tomllib
import urllib.request
from pathlib import Path

from pydantic import Field

from lcbkg.contracts import SourceManifest
from lcbkg.contracts.base import SCHEMA_VERSION, CanonicalModel
from lcbkg.contracts.manifest import FileChecksum, LicenseInfo
from lcbkg.contracts.vocab import Redistribution
from lcbkg.sources.obo import OboSyntaxError, parse_text

RETRIEVED_AT = "RETRIEVED_AT"
RESOLVED_URL = "RESOLVED_URL"
LOCK = ".fetch.lock"
CHUNK = 1 << 20
SAFE_NAME = r"^[A-Za-z0-9][A-Za-z0-9._-]*$"


class SnapshotError(RuntimeError):
    """A snapshot is missing, altered, incomplete or inconsistent with its config."""


class SourceConfig(CanonicalModel):
    """Pinned description of one official source release."""

    resource: str = Field(pattern=SAFE_NAME)
    release: str = Field(pattern=SAFE_NAME, description="Official release id (never invented).")
    url: str = Field(pattern=r"^(https?|file)://\S+$")
    file_name: str = Field(pattern=SAFE_NAME)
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
    """Directory of a snapshot; guaranteed to lie under ``raw_root``.

    Raises:
        SnapshotError: if the resolved directory escapes ``raw_root``.
    """
    directory = raw_root / config.resource.lower() / config.release
    root = raw_root.resolve()
    if root not in directory.resolve().parents:
        raise SnapshotError(f"snapshot directory escapes raw root: {directory}")
    return directory


def _data_path(config: SourceConfig, raw_root: Path) -> Path:
    path = snapshot_dir(config, raw_root) / config.file_name
    if path.is_symlink():
        raise SnapshotError(f"snapshot must not be a symlink: {path}")
    return path


def _check_bytes(config: SourceConfig, data: bytes, origin: str) -> None:
    if len(data) != config.size_bytes:
        raise SnapshotError(f"{origin}: size {len(data)} != pinned {config.size_bytes}")
    digest = hashlib.sha256(data).hexdigest()
    if digest != config.sha256:
        raise SnapshotError(f"{origin}: sha256 {digest} != pinned {config.sha256}")


def _declared_version(text: str, origin: str) -> str | None:
    try:
        return parse_text(text).header_value("data-version")
    except OboSyntaxError as exc:
        raise SnapshotError(f"{origin}: unreadable OBO header: {exc}") from exc


def read_verified_text(config: SourceConfig, raw_root: Path) -> str:
    """Read the snapshot once, verify those exact bytes, and return them decoded.

    Raises:
        SnapshotError: if absent, incomplete, altered, undecodable or of another version.
    """
    path = _data_path(config, raw_root)
    if not path.is_file():
        raise SnapshotError(f"snapshot not found: {path} (run `lcbkg source fetch`)")
    if not (path.parent / RETRIEVED_AT).is_file():
        raise SnapshotError(f"incomplete snapshot (no {RETRIEVED_AT}): {path.parent}")
    data = path.read_bytes()
    _check_bytes(config, data, str(path))
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise SnapshotError(f"{path}: not UTF-8: {exc}") from exc
    if config.data_version is not None:
        found = _declared_version(text, str(path))
        if found != config.data_version:
            raise SnapshotError(f"{path}: data-version {found!r} != {config.data_version!r}")
    return text


def verify_snapshot(config: SourceConfig, raw_root: Path) -> Path:
    """Verify a snapshot (see :func:`read_verified_text`) and return its path."""
    read_verified_text(config, raw_root)
    return _data_path(config, raw_root)


def _download(config: SourceConfig, directory: Path) -> tuple[Path, str]:
    """Download to a unique temp file with a size cap; return ``(path, final_url)``."""
    handle, name = tempfile.mkstemp(dir=directory, prefix=".download-")
    tmp = Path(name)
    digest = hashlib.sha256()
    size = 0
    try:
        with (
            os.fdopen(handle, "wb") as out,
            urllib.request.urlopen(config.url, timeout=120) as response,
        ):
            final_url = str(response.geturl())
            while chunk := response.read(CHUNK):
                size += len(chunk)
                if size > config.size_bytes:
                    raise SnapshotError(f"download exceeds pinned size {config.size_bytes}")
                digest.update(chunk)
                out.write(chunk)
        if (digest.hexdigest(), size) != (config.sha256, config.size_bytes):
            raise SnapshotError(
                f"download does not match pin: sha256 {digest.hexdigest()}, size {size} "
                f"(expected {config.sha256}, {config.size_bytes}); not kept"
            )
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return tmp, final_url


def _publish(tmp: Path, target: Path) -> None:
    tmp.chmod(0o444)
    try:
        os.link(tmp, target)  # fails if target exists: never overwrites
    finally:
        tmp.unlink(missing_ok=True)


def _write_record(directory: Path, name: str, text: str) -> None:
    handle, tmp_name = tempfile.mkstemp(dir=directory, prefix=f".{name}-")
    with os.fdopen(handle, "w", encoding="utf-8") as out:
        out.write(text)
    _publish(Path(tmp_name), directory / name)


def fetch(config: SourceConfig, raw_root: Path, *, allow_file_url: bool = False) -> Path:
    """Download the pinned release if absent, verify it, and freeze it.

    Raises:
        SnapshotError: on verification failure, an incomplete or locked snapshot, or a
            ``file://`` URL without ``allow_file_url``.
    """
    if config.url.startswith("file://") and not allow_file_url:
        raise SnapshotError("file:// URLs are only allowed for tests (allow_file_url)")
    directory = snapshot_dir(config, raw_root)
    target = _data_path(config, raw_root)
    if target.exists():
        return verify_snapshot(config, raw_root)
    if (directory / RETRIEVED_AT).exists():
        raise SnapshotError(f"stale {RETRIEVED_AT} without data file in {directory}; inspect")
    directory.mkdir(parents=True, exist_ok=True)
    try:
        lock = os.open(directory / LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as exc:
        raise SnapshotError(f"another fetch holds {directory / LOCK} (remove if stale)") from exc
    try:
        retrieved = dt.datetime.now(dt.UTC).replace(microsecond=0)
        tmp, final_url = _download(config, directory)
        _publish(tmp, target)
        if final_url != config.url:
            _write_record(directory, RESOLVED_URL, final_url + "\n")
        _write_record(directory, RETRIEVED_AT, retrieved.isoformat().replace("+00:00", "Z") + "\n")
    finally:
        os.close(lock)
        (directory / LOCK).unlink(missing_ok=True)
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
    verify_snapshot(config, raw_root)
    directory = snapshot_dir(config, raw_root)
    urls = [config.url]
    resolved = directory / RESOLVED_URL
    if resolved.is_file():
        urls.append(resolved.read_text(encoding="utf-8").strip())
    return SourceManifest(
        schema_version=SCHEMA_VERSION,
        resource=config.resource,
        release=config.release,
        declared_version=config.data_version,
        snapshot_id=f"{config.resource.lower()}-{config.release}-{config.sha256[:12]}",
        retrieval_timestamp=retrieved_at(config, raw_root),
        urls=tuple(urls),
        files=(
            FileChecksum(path=config.file_name, sha256=config.sha256, size_bytes=config.size_bytes),
        ),
        license=LicenseInfo(
            license_id=config.license_id,
            terms_url=config.terms_url,
            redistribution=config.redistribution,
        ),
        adapter_version=adapter_version,
        taxon_coverage=config.taxon_coverage,
        citation=config.citation,
        limitations=config.limitations,
    )
