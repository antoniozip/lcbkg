"""Canonical JSON form and content hashing of records (ADR 0001, ADR 0002).

Canonical form rules (schema 0.1.0):

* JSON mode dump of the validated model (enums as values, dates as ISO 8601).
* Fields whose value is ``null`` or an empty list are omitted (they mean "unknown"/"none"
  and are indistinguishable from absence).
* Every list is sorted by the canonical JSON of its items: no tuple field in schema 0.1.0
  carries semantic order.
* ``-0.0`` is normalized to ``0.0``.
* Serialization: UTF-8, ``sort_keys``, separators ``(",", ":")``, NaN/inf forbidden.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from pydantic import BaseModel


def _normalize(value: Any) -> Any:
    if isinstance(value, dict):
        out = {k: _normalize(v) for k, v in value.items()}
        return {k: v for k, v in out.items() if v is not None and v != []}
    if isinstance(value, list):
        items = [_normalize(v) for v in value]
        return sorted(items, key=canonical_json)
    if isinstance(value, float) and value == 0.0:
        return 0.0  # -0.0 and 0.0 are the same quantity
    return value


def canonical_dict(record: BaseModel, *, exclude: frozenset[str] = frozenset()) -> dict[str, Any]:
    """Canonical dictionary of ``record`` without the top-level fields in ``exclude``."""
    data = record.model_dump(mode="json", exclude=set(exclude))
    normalized: dict[str, Any] = _normalize(data)
    return normalized


def canonical_json(value: Any) -> str:
    """Deterministic compact JSON text."""
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )


def content_hash(value: Any) -> str:
    """SHA-256 hex digest of the canonical JSON of ``value`` (a dict or a record)."""
    data = canonical_dict(value) if isinstance(value, BaseModel) else value
    return hashlib.sha256(canonical_json(data).encode("utf-8")).hexdigest()
