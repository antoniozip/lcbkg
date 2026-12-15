"""Deterministic build: input dataset -> validated canonical store + manifest (S1-02).

Determinism contract (PLAN.md gate G2): for identical input bytes, configuration,
prefix registry and code, ``build_manifest.json`` and every record file are
byte-identical (all files are written with LF endings). ``content_hash`` depends only
on the accepted records' canonical form, so it also ignores input record order, JSON
whitespace/key order and code revision. The manifest records ``config.input`` exactly as
configured; use relative paths for machine-independent manifests. Run metadata
(timestamps) lives only in ``build_run.json``.
"""

from __future__ import annotations

import datetime as dt
import itertools
import json
import shutil
import subprocess
import tomllib
from collections import Counter
from pathlib import Path

from lcbkg import __version__
from lcbkg.contracts import SourceManifest
from lcbkg.contracts.base import SCHEMA_VERSION
from lcbkg.contracts.build import (
    BuildConfig,
    BuildManifest,
    CodeVersion,
    PrefixRegistryRef,
    ReasonCount,
    RecordCount,
    SourceSnapshotRef,
)
from lcbkg.contracts.canonical import canonical_dict, canonical_json, content_hash
from lcbkg.store.canonical import (
    GRAPH_FILE,
    MANIFEST_FILE,
    QUARANTINE_FILE,
    RUN_FILE,
    content_hash_of,
    file_checksum,
    render_quarantine,
    write_lf,
    write_records,
)
from lcbkg.validate.checks import ValidationPolicy, ValidationReport, validate_dataset
from lcbkg.validate.dataset import FILES, Dataset, LoadedRecord, Quarantined, load_dataset
from lcbkg.validate.prefixes import DEFAULT_DIR, PrefixRegistry

REPO_ROOT = Path(__file__).resolve().parents[3]


class BuildError(RuntimeError):
    """The build could not run (bad config, unsafe output directory, missing input)."""


def load_config(path: Path) -> BuildConfig:
    """Load a TOML build config (``[build]`` table)."""
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise BuildError(f"cannot read config {path}: {exc}") from exc
    if "build" not in data:
        raise BuildError(f"{path}: missing [build] table")
    return BuildConfig.model_validate(data["build"])


def _is_lcbkg_checkout() -> bool:
    """True only when REPO_ROOT is this project's source tree (editable install)."""
    pyproject = REPO_ROOT / "pyproject.toml"
    try:
        project = tomllib.loads(pyproject.read_text(encoding="utf-8")).get("project", {})
    except (OSError, tomllib.TOMLDecodeError):
        return False
    return bool(project.get("name") == "lcbkg")


def _git(*args: str) -> str | None:
    try:
        out = subprocess.run(
            ["git", *args], cwd=REPO_ROOT, capture_output=True, text=True, check=True, timeout=10
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip()


def code_version() -> CodeVersion:
    """Package version, git commit/dirty state and lockfile hash (``None`` if unknown).

    Git and lockfile fields are recorded only for an lcbkg source checkout; otherwise a
    surrounding unrelated repository could be reported. ``git_dirty`` covers any tracked
    file in the checkout.
    """
    if not _is_lcbkg_checkout():
        return CodeVersion(package_version=__version__)
    commit = _git("rev-parse", "HEAD")
    status = _git("status", "--porcelain", "--untracked-files=no")
    lock = REPO_ROOT / "uv.lock"
    return CodeVersion(
        package_version=__version__,
        git_commit=commit if commit and len(commit) == 40 else None,
        git_dirty=None if status is None else bool(status),
        lockfile_sha256=file_checksum(lock).sha256 if lock.exists() else None,
    )


def _registry_ref(registry: PrefixRegistry) -> PrefixRegistryRef:
    names = ("bioregistry_subset.json", "local_prefixes.json")
    files = tuple(file_checksum(DEFAULT_DIR / n) for n in names if (DEFAULT_DIR / n).exists())
    return PrefixRegistryRef(version=registry.version, files=files)


def _ignored_inputs(input_dir: Path) -> list[str]:
    known = set(FILES.values())
    return [
        f"ignored input file (not a record file): {p.name}"
        for p in sorted(input_dir.iterdir())
        if p.is_file() and p.name not in known
    ]


def _counts(report: ValidationReport) -> tuple[RecordCount, ...]:
    out = []
    for rtype in FILES:
        accepted = len(report.accepted.records[rtype])
        quarantined = sum(1 for q in report.quarantined if q.record_type == rtype)
        out.append(
            RecordCount(
                record_type=rtype,
                input=accepted + quarantined,
                accepted=accepted,
                quarantined=quarantined,
            )
        )
    return tuple(out)


STAGING_MARKER = ".lcbkg-staging"
STORE_NAMES = frozenset({*FILES.values(), QUARANTINE_FILE, GRAPH_FILE, MANIFEST_FILE, RUN_FILE})


def _check_output(output: Path, input_dir: Path) -> None:
    """Refuse output locations that could destroy user data."""
    if output.is_symlink():
        raise BuildError(f"output must not be a symlink: {output}")
    if output.exists() and not output.is_dir():
        raise BuildError(f"output exists and is not a directory: {output}")
    if output.resolve() == input_dir.resolve():
        raise BuildError("output directory must differ from the input directory")
    if output.exists() and any(output.iterdir()):
        if not (output / MANIFEST_FILE).exists():
            raise BuildError(
                f"refusing to overwrite non-empty directory without manifest: {output}"
            )
        foreign = sorted(p.name for p in output.iterdir() if p.name not in STORE_NAMES)
        if foreign:
            raise BuildError(f"refusing to replace store containing foreign files: {foreign}")


def _sibling(output: Path, suffix: str) -> Path:
    return output.with_name(output.name + suffix)


def _prepare_staging(output: Path) -> Path:
    """Create a fresh staging directory; only remove a previous one we created."""
    staging = _sibling(output, ".partial")
    if staging.exists():
        if not (staging / STAGING_MARKER).exists():
            raise BuildError(f"refusing to remove unrecognized directory: {staging}")
        shutil.rmtree(staging)
    staging.mkdir(parents=True)
    write_lf(staging / STAGING_MARKER, "lcbkg build staging directory\n")
    return staging


def _swap_into_place(staging: Path, output: Path) -> None:
    """Replace ``output`` by ``staging`` via renames; restore the old store on failure."""
    (staging / STAGING_MARKER).unlink()
    backup = _sibling(output, ".old")
    if backup.exists():
        raise BuildError(f"stale backup from an interrupted build, inspect and remove: {backup}")
    had_old = output.exists()
    if had_old:
        output.rename(backup)
    try:
        staging.rename(output)
    except OSError:
        if had_old:
            backup.rename(output)
        raise
    if had_old:
        shutil.rmtree(backup)


def build(config: BuildConfig, output: Path, *, base_dir: Path | None = None) -> BuildManifest:
    """Validate the configured input and write a canonical store to ``output``.

    ``base_dir`` resolves a relative ``config.input`` (default: current directory).
    The output may be absent, empty, or a previous store containing only store files;
    it is replaced by renames at the end, and restored if the final swap fails.

    Raises:
        BuildError: on missing input or unsafe output location.
    """
    started = dt.datetime.now(dt.UTC)
    code_ref = code_version()  # the code that runs, before any later change to the checkout
    inputs = [((base_dir or Path.cwd()) / name, name) for name in config.input_dirs()]
    for input_dir, _ in inputs:
        if not input_dir.is_dir():
            raise BuildError(f"input directory not found: {input_dir}")
    resolved = [d.resolve() for d, _ in inputs]
    if len(set(resolved)) != len(resolved):
        raise BuildError(f"inputs name the same directory more than once: {config.input_dirs()}")
    for a, b in itertools.permutations(resolved, 2):
        if a in b.parents:
            raise BuildError(f"input {b} is nested inside input {a}")
    if output.name in ("", ".", ".."):
        output = output.resolve()
    for input_dir, _ in inputs:
        _check_output(output, input_dir)
    registry = PrefixRegistry.load()
    dataset, quarantine = _load_inputs(inputs)
    report = validate_dataset(
        dataset, registry, ValidationPolicy(release=config.release), prior_quarantine=quarantine
    )

    staging = _prepare_staging(output)
    try:
        manifest = _write_store(staging, inputs, config, report, registry, started, code_ref)
        _swap_into_place(staging, output)
    except BaseException:
        if staging.exists():
            shutil.rmtree(staging)
        raise
    return manifest


def _load_inputs(inputs: list[tuple[Path, str]]) -> tuple[Dataset, list[Quarantined]]:
    """Load one or several dataset directories as one dataset.

    With several inputs, record and quarantine locations are prefixed with the configured
    directory, so every record stays traceable to its input.
    """
    if len(inputs) == 1:
        return load_dataset(inputs[0][0])
    combined = Dataset()
    prior: list[Quarantined] = []
    for directory, name in inputs:
        dataset, quarantine = load_dataset(directory)
        for record_type, items in dataset.records.items():
            combined.records[record_type] += [
                LoadedRecord(i.record_type, i.record, f"{name}/{i.location}") for i in items
            ]
        prior += [q.model_copy(update={"location": f"{name}/{q.location}"}) for q in quarantine]
    return combined, prior


def _write_store(
    staging: Path,
    input_dirs: list[tuple[Path, str]],
    config: BuildConfig,
    report: ValidationReport,
    registry: PrefixRegistry,
    started: dt.datetime,
    code_ref: CodeVersion,
) -> BuildManifest:
    record_sums = write_records(staging, report.accepted)
    write_lf(staging / QUARANTINE_FILE, render_quarantine(report.quarantined))
    outputs = [*record_sums, file_checksum(staging / QUARANTINE_FILE)]

    shacl_conforms: bool | None = None
    if config.emit_rdf or config.shacl:
        from lcbkg.store.rdf import serialize, to_graph

        graph = to_graph(report.accepted, registry)
        if config.shacl:
            from lcbkg.validate.shacl import shacl_validate

            shacl_conforms, _ = shacl_validate(graph)
        if config.emit_rdf:
            write_lf(staging / GRAPH_FILE, serialize(graph))
            outputs.append(file_checksum(staging / GRAPH_FILE))

    single = len(input_dirs) == 1
    inputs = sorted(
        (
            file_checksum(directory / name, None if single else f"{label}/{name}")
            for directory, label in input_dirs
            for name in FILES.values()
            if (directory / name).exists()
        ),
        key=lambda f: f.path,
    )
    ignored = [
        w if single else f"{label}: {w}"
        for directory, label in input_dirs
        for w in _ignored_inputs(directory)
    ]
    snapshots = sorted(
        (
            SourceSnapshotRef(
                resource=m.resource,
                snapshot_id=m.snapshot_id,
                release=m.release,
                manifest_sha256=content_hash(m),
            )
            for m in report.accepted.of("source_manifest")
            if isinstance(m, SourceManifest)
        ),
        key=lambda s: (s.resource, s.snapshot_id),
    )
    reasons = Counter(code for q in report.quarantined for code in q.reason_codes)
    counts = _counts(report)
    reason_counts = tuple(ReasonCount(code=c, count=n) for c, n in sorted(reasons.items()))
    unexpected = tuple(r for r in reason_counts if r.code not in config.expected_quarantine)
    release_ready = config.release and not unexpected and shacl_conforms is True
    manifest = BuildManifest(
        schema_version=SCHEMA_VERSION,
        content_hash=content_hash_of(record_sums),
        config=config,
        config_sha256=content_hash(canonical_dict(config)),
        inputs=tuple(inputs),
        outputs=tuple(sorted(outputs, key=lambda f: f.path)),
        source_snapshots=tuple(snapshots),
        prefix_registry=_registry_ref(registry),
        code=code_ref,
        counts=counts,
        reason_codes=reason_counts,
        unexpected_reason_codes=unexpected if config.expected_quarantine else None,
        warnings=tuple(sorted({*report.warnings, *ignored})),
        shacl_conforms=shacl_conforms,
        release_ready=release_ready,
    )
    manifest_text = json.dumps(
        manifest.model_dump(mode="json"), indent=2, sort_keys=True, ensure_ascii=False
    )
    write_lf(staging / MANIFEST_FILE, manifest_text + "\n")
    run = {
        "started_at": started.isoformat(),
        "finished_at": dt.datetime.now(dt.UTC).isoformat(),
        "content_hash": manifest.content_hash,
        "note": "Run metadata; excluded from content hashes.",
    }
    write_lf(staging / RUN_FILE, canonical_json(run) + "\n")
    return manifest
