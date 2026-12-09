"""Local canonical store: deterministic JSONL files (PLAN.md 3.1, task S1-02).

Layout of a store directory (it is itself a valid input dataset directory):

* ``<record files>.jsonl`` (names from ``lcbkg.validate.dataset.FILES``): accepted
  records, one canonical JSON object per line, sorted by identifier (manifests by
  ``resource``/``snapshot_id``). Lists inside records are sorted; null and empty fields
  are omitted (see ``lcbkg.contracts.canonical``).
* ``quarantine.jsonl``: rejected records with reason codes, sorted.
* ``graph.nt``: optional canonical N-Triples projection (derived, not hashed as content).
* ``build_manifest.json``: deterministic build manifest; ``build_run.json``: run metadata.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from pydantic import BaseModel

from lcbkg.contracts import SourceManifest
from lcbkg.contracts.build import BuildManifest
from lcbkg.contracts.canonical import canonical_dict, canonical_json
from lcbkg.contracts.introspect import ID_FIELDS
from lcbkg.contracts.manifest import FileChecksum
from lcbkg.validate.dataset import FILES, Dataset, Quarantined, load_dataset

QUARANTINE_FILE = "quarantine.jsonl"
GRAPH_FILE = "graph.nt"
MANIFEST_FILE = "build_manifest.json"
RUN_FILE = "build_run.json"


class StoreIntegrityError(RuntimeError):
    """A store file is missing or does not match its recorded hash."""


def file_checksum(path: Path, name: str | None = None) -> FileChecksum:
    """SHA-256 and size of a file, recorded under ``name`` (default: file name)."""
    data = path.read_bytes()
    return FileChecksum(
        path=name or path.name, sha256=hashlib.sha256(data).hexdigest(), size_bytes=len(data)
    )


def write_lf(path: Path, text: str) -> None:
    """Write UTF-8 text with LF line endings on every platform."""
    path.write_bytes(text.encode("utf-8"))


def _sort_key(record_type: str, record: BaseModel) -> tuple[str, str]:
    """Primary key (identifier) plus the canonical JSON as a deterministic tie-break."""
    body = canonical_json(canonical_dict(record))
    id_field = ID_FIELDS.get(record_type)
    if id_field:
        return str(getattr(record, id_field)), body
    if isinstance(record, SourceManifest):
        return f"{record.resource}\x00{record.snapshot_id}", body
    return body, body


def render_records(record_type: str, records: list[BaseModel]) -> str:
    """Canonical JSONL text for records of one type."""
    ordered = sorted(records, key=lambda r: _sort_key(record_type, r))
    return "".join(canonical_json(canonical_dict(r)) + "\n" for r in ordered)


def render_quarantine(items: list[Quarantined]) -> str:
    """JSONL text for quarantined records, sorted; ``raw`` is kept verbatim (keys sorted)."""
    lines = sorted(canonical_json(q.model_dump(mode="json")) for q in items)
    return "".join(line + "\n" for line in lines)


def write_records(directory: Path, dataset: Dataset) -> list[FileChecksum]:
    """Write all record files (empty types produce empty files); return their checksums."""
    sums = []
    for record_type, name in FILES.items():
        path = directory / name
        write_lf(path, render_records(record_type, dataset.of(record_type)))
        sums.append(file_checksum(path))
    return sums


def content_hash_of(files: list[FileChecksum]) -> str:
    """Content hash over accepted-record files (name + sha256), order independent."""
    entries = sorted(({"path": f.path, "sha256": f.sha256} for f in files), key=str)
    return hashlib.sha256(canonical_json(entries).encode("utf-8")).hexdigest()


def expected_outputs(manifest: BuildManifest) -> set[str]:
    """Exact set of hashed files a store built with ``manifest.config`` must contain."""
    names = {*FILES.values(), QUARANTINE_FILE}
    if manifest.config.emit_rdf:
        names.add(GRAPH_FILE)
    return names


def read_manifest(directory: Path) -> BuildManifest:
    """Read and validate ``build_manifest.json`` of a store."""
    path = directory / MANIFEST_FILE
    if not path.exists():
        raise StoreIntegrityError(f"not a canonical store (no {MANIFEST_FILE}): {directory}")
    try:
        return BuildManifest.model_validate_json(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise StoreIntegrityError(f"invalid {MANIFEST_FILE}: {exc}") from exc


def _line_count(path: Path) -> int:
    return len(path.read_bytes().splitlines())


def verify_store(directory: Path) -> BuildManifest:
    """Check a store against its manifest.

    Checks: exact output file set (no missing, unlisted or path-escaping entries; no
    foreign files in the directory), per-file SHA-256 and size, content hash, and
    record counts against actual line counts.

    Raises:
        StoreIntegrityError: on any mismatch.
    """
    manifest = read_manifest(directory)
    listed = [o.path for o in manifest.outputs]
    expected = expected_outputs(manifest)
    if set(listed) != expected or len(listed) != len(expected):
        raise StoreIntegrityError(
            f"manifest outputs {sorted(listed)} != expected {sorted(expected)}"
        )
    present = {p.name for p in directory.iterdir()}
    foreign = present - expected - {MANIFEST_FILE, RUN_FILE}
    if foreign:
        raise StoreIntegrityError(f"unexpected files in store: {sorted(foreign)}")
    for entry in manifest.outputs:
        path = directory / entry.path
        if not path.is_file():
            raise StoreIntegrityError(f"missing store file: {entry.path}")
        actual = file_checksum(path)
        if (actual.sha256, actual.size_bytes) != (entry.sha256, entry.size_bytes):
            raise StoreIntegrityError(f"checksum mismatch: {entry.path}")
    record_files = [o for o in manifest.outputs if o.path in set(FILES.values())]
    if content_hash_of(record_files) != manifest.content_hash:
        raise StoreIntegrityError("content hash mismatch")
    for count in manifest.counts:
        lines = _line_count(directory / FILES[count.record_type])
        if lines != count.accepted:
            raise StoreIntegrityError(f"{count.record_type}: {lines} lines != {count.accepted}")
    quarantined = sum(c.quarantined for c in manifest.counts)
    if _line_count(directory / QUARANTINE_FILE) != quarantined:
        raise StoreIntegrityError("quarantine line count does not match manifest counts")
    return manifest


def load_store(directory: Path) -> Dataset:
    """Verify a store and load its accepted records.

    Raises:
        StoreIntegrityError: if verification fails or a stored record no longer validates.
    """
    verify_store(directory)
    dataset, quarantine = load_dataset(directory)
    if quarantine:
        raise StoreIntegrityError(f"{len(quarantine)} stored records failed validation")
    return dataset
