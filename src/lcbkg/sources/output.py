"""Writing adapter output as a dataset directory (input for ``lcbkg build``)."""

from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from lcbkg.store.canonical import render_quarantine, render_records, write_lf
from lcbkg.validate.dataset import FILES, Quarantined

ADAPTER_QUARANTINE = "adapter_quarantine.jsonl"
COVERAGE = "coverage.json"


class OutputError(RuntimeError):
    """The output directory is unsafe to write."""


def write_staged(out_dir: Path, files: dict[str, str]) -> list[Path]:
    """Write ``{file name: text}`` into a new directory atomically.

    Refuses an existing non-empty directory (adapter output is never overwritten). Files
    are written to a temporary sibling directory that is renamed into place at the end,
    so a crash never leaves partial output at ``out_dir``.

    Raises:
        OutputError: if ``out_dir`` exists and is not empty, or a file name is unsafe.
    """
    if out_dir.exists() and (not out_dir.is_dir() or any(out_dir.iterdir())):
        raise OutputError(f"refusing to write into existing non-empty path: {out_dir}")
    if any(Path(name).name != name or name.startswith(".") for name in files):
        raise OutputError(f"unsafe output file names: {sorted(files)}")
    out_dir.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(dir=out_dir.parent, prefix=f".{out_dir.name}.partial-"))
    try:
        for name, text in files.items():
            write_lf(staging / name, text)
        if out_dir.exists():
            out_dir.rmdir()  # empty, checked above
        staging.rename(out_dir)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return [out_dir / name for name in files]


def _report_files(quarantine: list[Quarantined], coverage: dict[str, Any]) -> dict[str, str]:
    return {
        ADAPTER_QUARANTINE: render_quarantine(quarantine),
        COVERAGE: json.dumps(coverage, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
    }


def write_dataset(
    out_dir: Path,
    records: dict[str, list[BaseModel]],
    quarantine: list[Quarantined],
    coverage: dict[str, Any],
) -> list[Path]:
    """Write canonical JSONL per record type, adapter quarantine and coverage atomically.

    Raises:
        OutputError: see :func:`write_staged`, or a record type is unknown.
    """
    unknown = set(records) - set(FILES)
    if unknown:
        raise OutputError(f"unknown record types: {sorted(unknown)}")
    files = {FILES[t]: render_records(t, items) for t, items in sorted(records.items())}
    return write_staged(out_dir, files | _report_files(quarantine, coverage))


def write_catalog(
    out_dir: Path,
    artifacts: dict[str, str],
    quarantine: list[Quarantined],
    coverage: dict[str, Any],
) -> list[Path]:
    """Write pre-rendered catalog files plus adapter quarantine and coverage atomically."""
    return write_staged(out_dir, artifacts | _report_files(quarantine, coverage))
