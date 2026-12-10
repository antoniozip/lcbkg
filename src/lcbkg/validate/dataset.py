"""Dataset loading and per-record quarantine (PLAN.md Phase 1, gate G1).

A dataset directory contains one JSONL file per record type (see :data:`FILES`).
Malformed or invalid lines are never skipped silently: each becomes a
:class:`Quarantined` item with stable reason codes and a ``file:line`` location.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from lcbkg.contracts import RECORD_TYPES
from lcbkg.contracts.base import CanonicalModel
from lcbkg.contracts.introspect import ID_FIELDS

#: JSONL file name per record type inside a dataset directory.
FILES: dict[str, str] = {
    "entity": "entities.jsonl",
    "evidence": "evidence.jsonl",
    "assertion": "assertions.jsonl",
    "reaction_event": "reactions.jsonl",
    "mapping": "mappings.jsonl",
    "model_assumption": "assumptions.jsonl",
    "source_manifest": "manifests.jsonl",
    "ontology_relation": "ontology_relations.jsonl",
}


class Quarantined(CanonicalModel):
    """A rejected input record with machine-readable reasons."""

    record_type: str
    record_id: str | None = None
    location: str = Field(description="file:line of the raw record")
    reason_codes: tuple[str, ...] = Field(min_length=1)
    messages: tuple[str, ...] = Field(min_length=1)
    raw: dict[str, Any] | None = Field(default=None, description="Raw record if JSON-parsable.")


@dataclass
class LoadedRecord:
    """A validated record with its source location."""

    record_type: str
    record: BaseModel
    location: str

    @property
    def record_id(self) -> str | None:
        """Identifier of the record; source manifests use ``resource@snapshot_id``."""
        id_field = ID_FIELDS.get(self.record_type)
        if id_field:
            return str(getattr(self.record, id_field))
        resource = getattr(self.record, "resource", None)
        snapshot = getattr(self.record, "snapshot_id", None)
        return f"{resource}@{snapshot}" if resource and snapshot else None


@dataclass
class Dataset:
    """Records grouped by type, in input order."""

    records: dict[str, list[LoadedRecord]] = field(
        default_factory=lambda: {name: [] for name in FILES}
    )

    def of(self, record_type: str) -> list[BaseModel]:
        """Records of one type."""
        return [item.record for item in self.records[record_type]]

    def count(self) -> int:
        """Total number of records."""
        return sum(len(items) for items in self.records.values())


def _error_codes(exc: ValidationError) -> tuple[tuple[str, ...], tuple[str, ...]]:
    errors = exc.errors(include_url=False)
    codes = tuple(sorted({str(e["type"]) for e in errors}))
    messages = tuple(
        f"{'.'.join(str(p) for p in e['loc']) or '<record>'}: {e['msg']}" for e in errors
    )
    return codes, messages


def _id_of(record_type: str, raw: Any) -> str | None:
    if not isinstance(raw, dict):
        return None
    id_field = ID_FIELDS.get(record_type)
    if id_field and isinstance(raw.get(id_field), str):
        return str(raw[id_field])
    if record_type == "source_manifest":
        resource, snapshot = raw.get("resource"), raw.get("snapshot_id")
        if isinstance(resource, str) and isinstance(snapshot, str):
            return f"{resource}@{snapshot}"
    return None


def _reject_constant(name: str) -> Any:
    # NaN/Infinity are not JSON; accepting them would turn into null downstream.
    raise ValueError(f"non-standard JSON constant {name}")


def load_dataset(directory: Path) -> tuple[Dataset, list[Quarantined]]:
    """Load every known JSONL file in ``directory``; missing files count as empty."""
    dataset = Dataset()
    quarantined: list[Quarantined] = []
    for record_type, name in FILES.items():
        path = directory / name
        if not path.exists():
            continue
        model = RECORD_TYPES[record_type]
        with path.open(encoding="utf-8") as handle:
            for line_no, line in enumerate(handle, start=1):
                location = f"{name}:{line_no}"
                if not line.strip():
                    quarantined.append(
                        Quarantined(
                            record_type=record_type,
                            location=location,
                            reason_codes=("blank_line",),
                            messages=("blank line",),
                        )
                    )
                    continue
                try:
                    raw = json.loads(line, parse_constant=_reject_constant)
                except (json.JSONDecodeError, ValueError) as exc:
                    message = exc.msg if isinstance(exc, json.JSONDecodeError) else str(exc)
                    quarantined.append(
                        Quarantined(
                            record_type=record_type,
                            location=location,
                            reason_codes=("json_invalid",),
                            messages=(message,),
                        )
                    )
                    continue
                try:
                    record = model.model_validate(raw)
                except ValidationError as exc:
                    codes, messages = _error_codes(exc)
                    quarantined.append(
                        Quarantined(
                            record_type=record_type,
                            record_id=_id_of(record_type, raw),
                            location=location,
                            reason_codes=codes,
                            messages=messages,
                            raw=raw if isinstance(raw, dict) else None,
                        )
                    )
                    continue
                dataset.records[record_type].append(LoadedRecord(record_type, record, location))
    return dataset, quarantined
