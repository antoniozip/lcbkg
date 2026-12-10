"""Context matching for queries (AGENTS.md 8; ADR 0005).

Semantics for each context field the query specifies:

* record value equals query value -> match;
* record value is ``None`` (unknown) -> **strict**: no match (reason ``unknown:<field>``);
  **permissive**: match, labeled ``unknown:<field>``;
* record value differs -> no match (``incompatible:<field>``), in both modes.

Fields the query leaves unspecified impose no constraint. Values are compared exactly
unless the query lists a field in ``expand``; then a
:class:`~lcbkg.query.hierarchy.ContextHierarchy` decides (descendants of the queried term
match and are labeled ``context_expanded``; broader terms are ``broader:<field>`` in strict
mode and labeled ``broader_context`` in permissive mode; record values the hierarchy cannot
place, e.g. obsolete or absent terms, are ``unresolved:<field>`` in both modes). Expansion
is never implicit.

:func:`merge_contexts` decides whether two *records* can share a context (used for path
joins, conflicts and contests): every field both specify must be equal or, for an
expanded field, one value must lie within the other.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

from lcbkg.contracts import Context

if TYPE_CHECKING:
    from lcbkg.query.hierarchy import ContextHierarchy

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
    expand: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        unknown = [f for f in self.expand if f not in CONTEXT_FIELDS]
        if unknown:
            raise ValueError(f"cannot expand unknown context fields: {unknown}")
        unset = [f for f in self.expand if getattr(self, f) is None]
        if unset:
            raise ValueError(f"expanded context fields must have a query value: {unset}")
        if len(set(self.expand)) != len(self.expand):
            raise ValueError("duplicate fields in expand")
        object.__setattr__(self, "expand", tuple(sorted(self.expand)))

    def constraints(self) -> dict[str, str]:
        """The specified fields and their requested values."""
        return {f: v for f in CONTEXT_FIELDS if (v := getattr(self, f)) is not None}


@dataclass(frozen=True)
class ContextMatch:
    """Outcome of matching one record context against a query."""

    matched: bool
    reasons: tuple[str, ...]
    unknown_fields: tuple[str, ...]
    expanded_fields: tuple[str, ...] = ()
    broader_fields: tuple[str, ...] = ()


def match_context(
    context: Context, query: ContextQuery, hierarchy: ContextHierarchy | None = None
) -> ContextMatch:
    """Match a record context against a query.

    Raises:
        ValueError: if the query expands a field but no hierarchy is given.
        HierarchyError: if an expanded query value is not a usable hierarchy term.
    """
    if query.expand and hierarchy is None:
        raise ValueError(f"expanding {list(query.expand)} requires a context hierarchy")
    for name in query.expand:
        assert hierarchy is not None
        hierarchy.check_query_term(name, getattr(query, name))
    reasons: list[str] = []
    unknown: list[str] = []
    expanded: list[str] = []
    broader: list[str] = []
    for name, wanted in query.constraints().items():
        actual = getattr(context, name)
        if actual is None:
            unknown.append(name)
            if query.mode is ContextMode.STRICT:
                reasons.append(f"unknown:{name}")
        elif actual == wanted:
            continue
        elif name not in query.expand or hierarchy is None:
            reasons.append(f"incompatible:{name}")
        else:
            relation = hierarchy.relate(name, actual, wanted)
            if relation == "narrower":
                expanded.append(name)
            elif relation == "broader":
                broader.append(name)
                if query.mode is ContextMode.STRICT:
                    reasons.append(f"broader:{name}")
            elif relation == "unresolved":
                reasons.append(f"unresolved:{name}")
            else:
                reasons.append(f"incompatible:{name}")
    return ContextMatch(
        matched=not reasons,
        reasons=tuple(reasons),
        unknown_fields=tuple(unknown),
        expanded_fields=tuple(expanded),
        broader_fields=tuple(broader),
    )


def merge_contexts(
    first: dict[str, str],
    second: dict[str, str],
    expand: tuple[str, ...] = (),
    hierarchy: ContextHierarchy | None = None,
) -> tuple[dict[str, str] | None, bool]:
    """Combined context of two records, or ``None`` if they cannot share a context.

    Fields specified by only one record are kept (unknown is not a contradiction). For a
    field in ``expand``, differing values are compatible when one lies within the other;
    the more specific value is kept. The flag reports whether such a hierarchy join was
    needed.
    """
    merged = dict(first)
    joined = False
    for name, value in second.items():
        previous = merged.setdefault(name, value)
        if previous == value:
            continue
        if hierarchy is None or name not in expand:
            return None, False
        relation = hierarchy.relate(name, value, previous)
        if relation == "narrower":
            merged[name] = value
        elif relation != "broader":
            return None, False
        joined = True
    return merged, joined
