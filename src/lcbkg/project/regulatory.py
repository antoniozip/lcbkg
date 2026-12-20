"""Regulatory projection keeping activities and quantities apart (S3-02; PLAN.md Phase 3).

One node per (entity or event, property), one edge per included causal assertion. A claim
points at the property it affects (``unknown`` if not recorded, permissive mode only) and leaves
from the property its source acts through (``unspecified`` if not recorded), so the graph chains
two claims only where the second states that property.

``assume_activity`` adds links ``activity -> unspecified``. They assume that an entity acts
through its activity; no record states it, and they are marked ``kind=assumption``.
"""

from __future__ import annotations

from lcbkg.contracts.vocab import EntityType, VariableKind
from lcbkg.project.causal import CausalProjection
from lcbkg.project.export import edge_data, entities_by_id, event_ids, node_data, summary_data
from lcbkg.project.graphml import Graph
from lcbkg.validate.dataset import Dataset

UNSPECIFIED = "unspecified"
UNKNOWN = "unknown"
ASSUMPTION = "acts_through_activity"

_NOTES = (
    "Assumption links are assumptions, not evidence; a path through one holds only under it.",
    "Edges in different contexts can meet at a node, so a path does not imply one cell or one "
    "context (`lcbkg query paths` prunes mixed contexts, a graph tool does not).",
)


def _node_id(entity_id: str, variable: str) -> str:
    # "|" cannot occur in a CURIE, so the id is unambiguous
    return f"{entity_id}|{variable}"


def regulatory_graph(
    dataset: Dataset, projection: CausalProjection, *, assume_activity: bool = False
) -> Graph:
    """The included claims of a causal projection between (entity, property) nodes."""
    entities, events = entities_by_id(dataset), event_ids(dataset)
    disputed = projection.disputed_ids()
    graph = Graph(data=summary_data(projection, "regulatory"))
    nodes: set[tuple[str, str]] = set()
    for e in projection.edges:
        source = (e.source, e.subject_variable or UNSPECIFIED)
        target = (e.target, e.object_variable or UNKNOWN)
        nodes.update((source, target))
        graph.edge(
            e.assertion_id,
            _node_id(*source),
            _node_id(*target),
            kind="claim",
            **edge_data(e, disputed),
        )
    for entity_id, variable in sorted(nodes):
        data = {"kind": "event"} if entity_id in events else node_data(entities, entity_id)
        graph.node(_node_id(entity_id, variable), entity_id=entity_id, variable=variable, **data)
    links = 0
    if assume_activity:
        for entity_id, variable in sorted(nodes):
            # claims about a family may concern different members (ADR 0010)
            if (
                variable != VariableKind.ACTIVITY.value
                or (entity_id, UNSPECIFIED) not in nodes
                or projection.node_types.get(entity_id) is EntityType.PROTEIN_FAMILY
            ):
                continue
            graph.edge(
                f"assume:{entity_id}",
                _node_id(entity_id, variable),
                _node_id(entity_id, UNSPECIFIED),
                kind="assumption",
                assumption=ASSUMPTION,
                sign=1,
            )
            links += 1
    graph.data.update(
        claim_edges=len(projection.edges),
        assumption_links=links,
        notes=" | ".join((*projection.notes, *_NOTES)),
    )
    return graph
