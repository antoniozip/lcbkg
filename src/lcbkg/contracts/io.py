"""JSON Lines reading for canonical records."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel, ValidationError

M = TypeVar("M", bound=BaseModel)


class RecordError(ValueError):
    """A JSONL line that is not valid JSON or fails contract validation."""

    def __init__(self, path: Path, line_no: int, message: str) -> None:
        super().__init__(f"{path}:{line_no}: {message}")
        self.path = path
        self.line_no = line_no


def iter_jsonl(path: Path, model: type[M]) -> Iterator[M]:
    """Yield validated records from a JSONL file; blank lines are not allowed.

    Raises:
        RecordError: on the first malformed or invalid line (never skips silently).
    """
    with path.open(encoding="utf-8") as handle:
        for line_no, line in enumerate(handle, start=1):
            if not line.strip():
                raise RecordError(path, line_no, "blank line")
            try:
                yield model.model_validate(json.loads(line))
            except json.JSONDecodeError as exc:
                raise RecordError(path, line_no, f"invalid JSON: {exc.msg}") from exc
            except ValidationError as exc:
                raise RecordError(path, line_no, str(exc)) from exc


def read_jsonl(path: Path, model: type[M]) -> list[M]:
    """Read and validate all records of a JSONL file."""
    return list(iter_jsonl(path, model))
