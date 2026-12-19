"""Projections as traceable graphs (S3-01; PLAN.md Phase 3, AGENTS.md 9).

The causal graph has one edge per included assertion; nothing is merged or averaged. The
reaction graph is bipartite (event and entity nodes) and keeps each participant's role,
coefficient, compartment and membrane side; a written side is not a direction.
"""

from __future__ import annotations

from collections import Counter

from lcbkg.contracts import Assertion, Entity, ReactionEvent
from lcbkg.contracts.vocab import EpistemicStatus
from lcbkg.project.causal import CausalProjection
from lcbkg.project.graphml import Graph
from lcbkg.query.reactions import caveats_for, source_of
from lcbkg.validate.dataset import Dataset


def _entities(dataset: Dataset) -> dict[str, Entity]:
    return {e.entity_id: e for e in dataset.of("entity") if isinstance(e, Entity)}


def _entity_node(graph: Graph, entities: dict[str, Entity], node_id: str) -> None:
    entity = entities.get(node_id)
    graph.node(
        node_id,
        kind="entity",
        label=entity.label if entity else None,
        entity_type=entity.entity_type.value if entity else None,
        taxon_id=entity.taxon_id if entity else None,
    )


def causal_graph(dataset: Dataset, projection: CausalProjection) -> Graph:
    """The included edges of a causal projection, with provenance and dispute marks."""
    entities = _entities(dataset)
    events = {r.event_id for r in dataset.of("reaction_event") if isinstance(r, ReactionEvent)}
    disputed = projection.disputed_ids()
    reasons = Counter(r for x in projection.exclusions for r in x.reasons)
    graph = Graph(
        data={
            "projection": "causal",
            "included_assertions": len(projection.edges),
            "excluded_assertions": len(projection.exclusions),
            "exclusion_reasons": [f"{k}={n}" for k, n in sorted(reasons.items())],
            "notes": " | ".join(projection.notes),
        }
    )
    for node_id in sorted({n for e in projection.edges for n in (e.source, e.target)}):
        if node_id in events:
            graph.node(node_id, kind="event")
        else:
            _entity_node(graph, entities, node_id)
    for e in projection.edges:
        graph.edge(
            e.assertion_id,
            e.source,
            e.target,
            assertion_id=e.assertion_id,
            predicate_id=e.predicate_id,
            sign=e.sign,
            directness=e.directness,
            subject_variable=e.subject_variable,
            object_variable=e.object_variable,
            epistemic_status=e.epistemic_status,
            evidence_ids=e.evidence_ids,
            inference_rule_id=e.inference_rule_id,
            inference_premise_ids=e.inference_premise_ids,
            flags=e.flags,
            disputed=e.assertion_id in disputed,
            **{f"context_{k}": v for k, v in e.context.items()},
        )
    return graph


_UNPROVEN = (EpistemicStatus.INFERRED, EpistemicStatus.HYPOTHESIS)


def reaction_graph(
    dataset: Dataset,
    *,
    capable_of: str,
    taxon_id: str | None = None,
    include_unproven: bool = False,
) -> Graph:
    """Bipartite event/participant graph, plus ``capable of`` catalyst edges.

    Inferred and hypothesis events are left out and counted unless ``include_unproven``.

    Raises:
        ValueError: if ``taxon_id`` is not the taxon of any entity in the input.
    """
    entities = _entities(dataset)
    if taxon_id is not None and taxon_id not in {e.taxon_id for e in entities.values()}:
        raise ValueError(f"taxon {taxon_id!r} is not the taxon of any entity in the input")
    selected = [
        r
        for r in dataset.of("reaction_event")
        if isinstance(r, ReactionEvent)
        and (taxon_id is None or r.context.taxon_id in (None, taxon_id))
    ]
    events = {
        r.event_id: r for r in selected if include_unproven or r.epistemic_status not in _UNPROVEN
    }
    graph = Graph()
    used: set[str] = set()
    caveats: dict[str, None] = {}
    for event_id, event in sorted(events.items()):
        source = source_of(event_id)
        caveats.update(dict.fromkeys(caveats_for(source)))
        graph.node(
            event_id,
            kind="event",
            source=source,
            event_type=event.event_type.value,
            direction=event.direction.value,
            balance_status=event.balance_status.value,
            epistemic_status=event.epistemic_status.value,
            evidence_ids=event.evidence_ids,
            modification_site=event.modification_site,
            **{f"context_{k}": v for k, v in event.context.model_dump().items() if v is not None},
        )
        for i, p in enumerate(event.participants):
            used.add(p.entity_id)
            ends = (p.entity_id, event_id)
            graph.edge(
                f"{event_id}#{i}",
                *(ends[::-1] if p.role.value == "product" else ends),
                role=p.role.value,
                stoichiometry=p.stoichiometry,
                compartment_id=p.compartment_id,
                location_side=p.location_side,
            )
    skipped: Counter[str] = Counter()
    for a in dataset.of("assertion"):
        assert isinstance(a, Assertion)
        if a.predicate_id != capable_of or a.object_id not in events:
            continue
        if taxon_id is not None and a.context.taxon_id != taxon_id:
            continue
        status = a.qualifiers.epistemic_status
        if a.qualifiers.negated:
            skipped["negated"] += 1
        elif status in _UNPROVEN:
            skipped[status.value] += 1
        else:
            used.add(a.subject_id)
            graph.edge(
                a.assertion_id,
                a.subject_id,
                a.object_id,
                role="capable_of",
                assertion_id=a.assertion_id,
                evidence_ids=a.evidence_ids,
                context_taxon_id=a.context.taxon_id,
            )
    for node_id in sorted(used - set(events)):
        _entity_node(graph, entities, node_id)
    graph.data.update(
        projection="reaction",
        taxon_id=taxon_id,
        events=len(events),
        unproven_events_left_out=len(selected) - len(events),
        skipped_catalyst_claims=[f"{k}={n}" for k, n in sorted(skipped.items())],
        caveats=" | ".join(caveats),
    )
    return graph
