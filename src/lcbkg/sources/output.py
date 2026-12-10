"""Writing adapter output as a dataset directory (input for ``lcbkg build``)."""

from __future__ import annotations

import json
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

    Refuses an existing non-empty directory (adapter output is never overwritten).

    Raises:
        OutputError: if ``out_dir`` exists and is not empty, or a record type is unknown.
    """
    if out_dir.exists() and any(out_dir.iterdir()):
        raise OutputError(f"refusing to write into non-empty directory: {out_dir}")
    unknown = set(records) - set(FILES)
    if unknown:
        raise OutputError(f"unknown record types: {sorted(unknown)}")
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for record_type, items in sorted(records.items()):
        path = out_dir / FILES[record_type]
        write_lf(path, render_records(record_type, items))
        written.append(path)
    write_lf(out_dir / ADAPTER_QUARANTINE, render_quarantine(quarantine))
    text = json.dumps(coverage, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    write_lf(out_dir / COVERAGE, text)
    return [*written, out_dir / ADAPTER_QUARANTINE, out_dir / COVERAGE]
