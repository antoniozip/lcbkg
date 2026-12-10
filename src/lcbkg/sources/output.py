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


def write_dataset(
    out_dir: Path,
    records: dict[str, list[BaseModel]],
    quarantine: list[Quarantined],
    coverage: dict[str, Any],
) -> list[Path]:
    """Write canonical JSONL per record type, adapter quarantine and coverage.

    Refuses an existing non-empty directory (adapter output is never overwritten). Files
    are written to a temporary sibling directory that is renamed into place at the end,
    so a crash never leaves a partial dataset at ``out_dir``.

    Raises:
        OutputError: if ``out_dir`` exists and is not empty, or a record type is unknown.
    """
    if out_dir.exists() and (not out_dir.is_dir() or any(out_dir.iterdir())):
        raise OutputError(f"refusing to write into existing non-empty path: {out_dir}")
    unknown = set(records) - set(FILES)
    if unknown:
        raise OutputError(f"unknown record types: {sorted(unknown)}")
    out_dir.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(dir=out_dir.parent, prefix=f".{out_dir.name}.partial-"))
    try:
        names = []
        for record_type, items in sorted(records.items()):
            names.append(FILES[record_type])
            write_lf(staging / FILES[record_type], render_records(record_type, items))
        write_lf(staging / ADAPTER_QUARANTINE, render_quarantine(quarantine))
        text = json.dumps(coverage, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
        write_lf(staging / COVERAGE, text)
        if out_dir.exists():
            out_dir.rmdir()  # empty, checked above
        staging.rename(out_dir)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return [out_dir / n for n in (*names, ADAPTER_QUARANTINE, COVERAGE)]
