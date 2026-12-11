"""Bounded signed path search over a causal projection (PLAN.md Phase 3).

Paths are *candidate mechanisms*, not validated causal chains:

* Search is breadth-first, so when ``max_paths`` truncates the result the shortest
  paths are kept; ``max_expansions`` bounds total work (``truncated`` reports either).
* Paths are simple (no repeated node).
* A path never chains edges whose specified context values differ (e.g. a human edge
  into a rat edge through a species-neutral node); such steps are pruned and counted.
  Unknown values next to specified ones are allowed only as the projection permits
  and are reported as caveats. Under explicit hierarchy expansion of a field, values
  where one is an is_a/part_of descendant of the other may join (the path keeps the
  more specific value) with a caveat; unrelated values, e.g. two sibling compartments,
  are still pruned.
* The composed sign is the product of edge signs and is only reported when, at every
  join, the upstream edge's affected variable equals the downstream edge's subject
  variable, and (for paths of several edges) the final edge's affected variable is known;
  otherwise it is ``None`` with a caveat. A one-edge path keeps its stated sign. It is
  never a net biological effect.
* Protein families (ADR 0010): a claim on a family concerns an unspecified member, and two
  claims on one family may concern different members. In strict mode a path may start or
  end at a family but never passes through one (such steps are pruned and counted). In
  permissive mode such paths are kept, flagged ``family_intermediate``, and get no
  composed sign. A family at a path end adds a caveat.
* Co-occurrence of the edges in one cell or at one time is not implied.
"""

from __future__ import annotations

import itertools
from collections import defaultdict, deque
from dataclasses import dataclass

from lcbkg.contracts.vocab import EntityType
from lcbkg.project.causal import CausalEdge, CausalProjection
from lcbkg.query.context import ContextMode, merge_contexts

MAX_LENGTH_LIMIT = 6
DEFAULT_MAX_EXPANSIONS = 100_000
FAMILY_INTERMEDIATE = "family_intermediate"
FAMILY_NODE_CAVEAT = "family node: claim about an unspecified member; not a claim about each member"
FAMILY_INTERMEDIATE_CAVEAT = (
    "passes through a protein family: the steps may concern different members; "
    "composed sign unresolved"
)

_Frontier = tuple[str, tuple[str, ...], tuple[CausalEdge, ...], dict[str, str], bool]


@dataclass(frozen=True)
class CausalPath:
    """A simple directed path of included causal edges."""

    nodes: tuple[str, ...]
    edges: tuple[CausalEdge, ...]
    composed_sign: int | None
    disputed: bool
    caveats: tuple[str, ...]
    flags: tuple[str, ...] = ()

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
    pruned_family_intermediate: int = 0


def _make_path(
    nodes: tuple[str, ...],
    edges: tuple[CausalEdge, ...],
    disputed: set[str],
    hierarchy_join: bool = False,
    families: frozenset[str] = frozenset(),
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
    if len(edges) > 1 and edges[-1].object_variable is None:
        resolved = False
        caveats.append("affected variable of the final edge is unknown; composed sign unresolved")
    flags: tuple[str, ...] = ()
    if families & set(nodes[1:-1]):
        resolved = False
        flags = (FAMILY_INTERMEDIATE,)
        caveats.append(FAMILY_INTERMEDIATE_CAVEAT)
    if families & {nodes[0], nodes[-1]}:
        caveats.append(FAMILY_NODE_CAVEAT)
    sign: int | None = None
    if resolved:
        sign = 1
        for e in edges:
            sign *= e.sign
    edge_flags = {f for e in edges for f in e.flags}
    if edge_flags & {"inferred", "hypothesis"}:
        caveats.append("contains inferred or hypothetical edges")
    if "affected_variable_unknown" in edge_flags:
        caveats.append("contains edges with unknown affected variable")
    if any(f.startswith("unknown_context") for f in edge_flags):
        caveats.append("contains edges with unknown context")
    if any(f.startswith("context_expanded") for f in edge_flags):
        caveats.append("contains edges matched via ontology hierarchy expansion")
    if any(f.startswith("broader_context") for f in edge_flags):
        caveats.append("contains edges stated only for a broader context than queried")
    if hierarchy_join:
        caveats.append(
            "joins edges whose contexts differ but are related by ontology hierarchy "
            "(one within the other), not identical"
        )
    is_disputed = any(e.assertion_id in disputed for e in edges)
    if is_disputed:
        caveats.append("contains edges in conflict with or contested by other claims")
    return CausalPath(nodes, edges, sign, is_disputed, tuple(caveats), flags)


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
    families = frozenset(
        n for n, t in projection.node_types.items() if t is EntityType.PROTEIN_FAMILY
    )
    strict = projection.policy.context.mode is ContextMode.STRICT

    found: list[CausalPath] = []
    reason: str | None = None
    expansions = pruned = pruned_family = 0
    expand = projection.policy.context.expand
    hierarchy = projection.hierarchy
    queue: deque[_Frontier] = deque([(source, (source,), (), {}, False)])
    while queue and reason is None:
        node, nodes, edges, context, joined = queue.popleft()
        if len(edges) >= max_length:
            continue
        for edge in outgoing.get(node, []):
            if edge.target in nodes:
                continue
            expansions += 1
            if expansions > max_expansions:
                reason = "max_expansions"
                break
            merged, join = merge_contexts(context, edge.context, expand, hierarchy)
            if merged is None:
                pruned += 1
                continue
            path_nodes, path_edges = (*nodes, edge.target), (*edges, edge)
            if edge.target == target:
                if len(found) >= max_paths:
                    reason = "max_paths"
                    break
                found.append(_make_path(path_nodes, path_edges, disputed, joined or join, families))
            elif strict and edge.target in families:
                # a strict path never passes through a family; count only steps that
                # could still have continued (a last hop is dropped by the bound anyway)
                if len(path_edges) < max_length:
                    pruned_family += 1
            else:
                queue.append((edge.target, path_nodes, path_edges, merged, joined or join))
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
        pruned_family_intermediate=pruned_family,
    )
