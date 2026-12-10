"""Content-derived identifiers for project-minted records (ADR 0002).

A minted identifier is ``lcbkg:<kind>-<first 32 hex of SHA-256>`` over the canonical JSON
of the record without its own identifier, ``schema_version`` and the identity-neutral
fields listed in :data:`IDENTITY_EXCLUDED`. Consequences:

* Identical content yields the identical identifier on every build (PLAN.md gate G2).
* Adding evidence to an assertion or event does not change its identifier.
* Any change to subject, predicate, object, context or qualifiers yields a new identifier;
  corrections are new records (supersession links are future work, ADR 0002).

Entities are not minted: they keep their upstream identifiers.
"""

from __future__ import annotations

from typing import TypeVar

from pydantic import BaseModel

from lcbkg.contracts import RECORD_TYPES
from lcbkg.contracts.canonical import canonical_dict, content_hash
from lcbkg.contracts.introspect import ID_FIELDS

R = TypeVar("R", bound=BaseModel)

MINTED_PREFIX = "lcbkg"
HASH_LENGTH = 32

#: Short kind code per mintable record type.
KINDS: dict[str, str] = {
    "assertion": "a",
    "evidence": "e",
    "reaction_event": "r",
    "mapping": "m",
    "model_assumption": "x",
    "ontology_relation": "o",
}

#: Fields that never contribute to identity, besides the id field and schema_version.
IDENTITY_EXCLUDED: dict[str, frozenset[str]] = {
    "assertion": frozenset({"evidence_ids"}),
    "reaction_event": frozenset({"evidence_ids"}),
    # Re-retrieving the same pinned source record on another day is the same evidence.
    "evidence": frozenset({"retrieval_date"}),
    "mapping": frozenset(),
    "model_assumption": frozenset(),
    "ontology_relation": frozenset(),
}


def record_type_of(record: BaseModel) -> str:
    """Return the record type key of a top-level record."""
    for name, model in RECORD_TYPES.items():
        if type(record) is model:
            return name
    raise TypeError(f"not a top-level record: {type(record).__name__}")


def mint_id(record: BaseModel) -> str:
    """Compute the content-derived identifier of a mintable record."""
    rtype = record_type_of(record)
    if rtype not in KINDS:
        raise TypeError(f"record type '{rtype}' keeps upstream identifiers; not minted")
    exclude = IDENTITY_EXCLUDED[rtype] | {ID_FIELDS[rtype], "schema_version"}
    digest = content_hash(canonical_dict(record, exclude=frozenset(exclude)))
    return f"{MINTED_PREFIX}:{KINDS[rtype]}-{digest[:HASH_LENGTH]}"


def with_minted_id(record: R) -> R:
    """Return a copy of ``record`` whose identifier is its minted identifier."""
    id_field = ID_FIELDS[record_type_of(record)]
    return record.model_validate({**record.model_dump(), id_field: mint_id(record)})


def is_minted(identifier: str) -> bool:
    """True if the identifier is in the project-minted namespace."""
    return identifier.startswith(f"{MINTED_PREFIX}:")
