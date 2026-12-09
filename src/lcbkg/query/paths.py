"""Bounded signed path search over a causal projection (PLAN.md Phase 3).

Paths are *candidate mechanisms*, not validated causal chains:

* Search is breadth-first, so when ``max_paths`` truncates the result the shortest
  paths are kept; ``max_expansions`` bounds total work (``truncated`` reports either).
* Paths are simple (no repeated node).
* A path never chains edges whose specified context values differ (e.g. a human edge
  into a rat edge through a species-neutral node); such steps are pruned and counted.
  Unknown values next to specified ones are allowed only as the projection permits
  and are reported as caveats.
* The composed sign is the product of edge signs and is only reported when, at every
  join, the upstream edge's affected variable equals the downstream edge's subject
  variable; otherwise it is ``None`` with a caveat. It is never a net biological effect.
* Co-occurrence of the edges in one cell or at one time is not implied.
"""

from __future__ import annotations

import itertools
from collections import defaultdict, deque
from dataclasses import dataclass

from lcbkg.project.causal import CausalEdge, CausalProjection

MAX_LENGTH_LIMIT = 6
DEFAULT_MAX_EXPANSIONS = 100_000

_Frontier = tuple[str, tuple[str, ...], tuple[CausalEdge, ...], dict[str, str]]


@dataclass(frozen=True)
class CausalPath:
    """A simple directed path of included causal edges."""

    nodes: tuple[str, ...]
    edges: tuple[CausalEdge, ...]
    composed_sign: int | None
    disputed: bool
    caveats: tuple[str, ...]

    @property
    def assertion_ids(self) -> tuple[str, ...]:
        """Assertion identifiers along the path."""
        return tuple(e.assertion_id for e in self.edges)


@dataclass(frozen=True)
class PathResult:
    """Paths found plus search accounting."""

    source: str
    target: str
    max_length: int
    paths: tuple[CausalPath, ...]
    truncated: bool
    truncation_reason: str | None
    expansions: int
    pruned_mixed_context: int


def _merge_context(current: dict[str, str], edge: CausalEdge) -> dict[str, str] | None:
    merged = dict(current)
    for name, value in edge.context.items():
        if merged.setdefault(name, value) != value:
            return None
    return merged


def _make_path(
    nodes: tuple[str, ...], edges: tuple[CausalEdge, ...], disputed: set[str]
) -> CausalPath:
    caveats = ["composed sign is a product of edge signs, not a net effect"]
    resolved = True
    for i, (up, down) in enumerate(itertools.pairwise(edges)):
        if up.object_variable is None or up.object_variable != down.subject_variable:
            resolved = False
            caveats.append(
                f"variable mismatch at join {i + 1}: {up.object_variable} -> "
                f"{down.subject_variable}; composed sign unresolved"
            )
    sign: int | None = None
    if resolved:
        sign = 1
        for e in edges:
            sign *= e.sign
    flags = {f for e in edges for f in e.flags}
    if flags & {"inferred", "hypothesis"}:
        caveats.append("contains inferred or hypothetical edges")
    if "affected_variable_unknown" in flags:
        caveats.append("contains edges with unknown affected variable")
    if any(f.startswith("unknown_context") for f in flags):
        caveats.append("contains edges with unknown context")
    is_disputed = any(e.assertion_id in disputed for e in edges)
    if is_disputed:
        caveats.append("contains edges in conflict with or contested by other claims")
    return CausalPath(nodes, edges, sign, is_disputed, tuple(caveats))


def find_paths(
    projection: CausalProjection,
    source: str,
    target: str,
    *,
    max_length: int = 4,
    max_paths: int = 100,
    max_expansions: int = DEFAULT_MAX_EXPANSIONS,
) -> PathResult:
    """Enumerate simple signed paths from ``source`` to ``target``, shortest first.

    Raises:
        ValueError: on invalid bounds or ``source == target``.
    """
    if not 1 <= max_length <= MAX_LENGTH_LIMIT:
        raise ValueError(f"max_length must be in 1..{MAX_LENGTH_LIMIT}")
    if max_paths < 1 or max_expansions < 1:
        raise ValueError("max_paths and max_expansions must be >= 1")
    if source == target:
        raise ValueError("source and target must differ (cycles are not reported as paths)")
    outgoing: dict[str, list[CausalEdge]] = defaultdict(list)
    for edge in projection.edges:
        outgoing[edge.source].append(edge)
    for out_edges in outgoing.values():
        out_edges.sort(key=lambda e: (e.target, e.assertion_id))
    disputed = set(projection.disputed_ids())

    found: list[CausalPath] = []
    reason: str | None = None
    expansions = pruned = 0
    queue: deque[_Frontier] = deque([(source, (source,), (), {})])
    while queue and reason is None:
        node, nodes, edges, context = queue.popleft()
        if len(edges) >= max_length:
            continue
        for edge in outgoing.get(node, []):
            if edge.target in nodes:
                continue
            expansions += 1
            if expansions > max_expansions:
                reason = "max_expansions"
                break
            merged = _merge_context(context, edge)
            if merged is None:
                pruned += 1
                continue
            path_nodes, path_edges = (*nodes, edge.target), (*edges, edge)
            if edge.target == target:
                if len(found) >= max_paths:
                    reason = "max_paths"
                    break
                found.append(_make_path(path_nodes, path_edges, disputed))
            else:
                queue.append((edge.target, path_nodes, path_edges, merged))
    found.sort(key=lambda p: (len(p.edges), p.assertion_ids))
    return PathResult(
        source=source,
        target=target,
        max_length=max_length,
        paths=tuple(found),
        truncated=reason is not None,
        truncation_reason=reason,
        expansions=min(expansions, max_expansions),
        pruned_mixed_context=pruned,
    )
