"""Context matching for queries (AGENTS.md 8; ADR 0005).

Semantics for each context field the query specifies:

* record value equals query value -> match;
* record value is ``None`` (unknown) -> **strict**: no match (reason ``unknown:<field>``);
  **permissive**: match, labeled ``unknown:<field>``;
* record value differs -> no match (``incompatible:<field>``), in both modes.

Fields the query leaves unspecified impose no constraint. Ontology hierarchy expansion
(e.g. subclasses of a cell type) is not implemented in schema 0.1.0; values are compared
exactly and this is reported in every result.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from lcbkg.contracts import Context

CONTEXT_FIELDS: tuple[str, ...] = (
    "taxon_id",
    "cell_type_id",
    "compartment_id",
    "tissue_id",
    "biological_state_id",
    "intervention_id",
)


class ContextMode(StrEnum):
    """Strict excludes unknown context; permissive includes it with labels."""

    STRICT = "strict"
    PERMISSIVE = "permissive"


@dataclass(frozen=True)
class ContextQuery:
    """Requested context; ``None`` fields are unconstrained."""

    taxon_id: str | None = None
    cell_type_id: str | None = None
    compartment_id: str | None = None
    tissue_id: str | None = None
    biological_state_id: str | None = None
    intervention_id: str | None = None
    mode: ContextMode = ContextMode.STRICT

    def constraints(self) -> dict[str, str]:
        """The specified fields and their requested values."""
        return {f: v for f in CONTEXT_FIELDS if (v := getattr(self, f)) is not None}


@dataclass(frozen=True)
class ContextMatch:
    """Outcome of matching one record context against a query."""

    matched: bool
    reasons: tuple[str, ...]
    unknown_fields: tuple[str, ...]


def match_context(context: Context, query: ContextQuery) -> ContextMatch:
    """Match a record context against a query (exact values, no hierarchy expansion)."""
    reasons: list[str] = []
    unknown: list[str] = []
    for name, wanted in query.constraints().items():
        actual = getattr(context, name)
        if actual is None:
            unknown.append(name)
            if query.mode is ContextMode.STRICT:
                reasons.append(f"unknown:{name}")
        elif actual != wanted:
            reasons.append(f"incompatible:{name}")
    return ContextMatch(matched=not reasons, reasons=tuple(reasons), unknown_fields=tuple(unknown))
