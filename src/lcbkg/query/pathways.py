"""Pathways containing the reactions an entity takes part in (S2-04c, ADR 0013).

Answers "in which curated pathways does X take part" over a loaded dataset or store:

* **Matching**, each match reported with how it was reached (``via``) and its ``path``:
  the entity itself (``exact``); with ``expand={"conjugates"}`` its ChEBI conjugate forms
  (``conjugate``); entities whose source cross-references name a match (``xref``, e.g. a
  Reactome proteoform of a UniProt protein); complexes and sets containing a match
  through *has component* (``component_of``) / *has member* (``member_of_set``),
  transitively. ``xref`` matching is limited to Reactome entities. Every match, reaction
  match and pathway says whether it was reached only through a set (``through_set``,
  ``only_through_sets``).
* ``taxon_id`` must be the taxon of some entity in the input (a typo is rejected).
* **Reactions** with a matched participant. ``taxon_id`` drops events, and *part of*
  links, whose context taxon is another species; unknown context is kept.
* **Pathways**: targets of *part of* from those reactions (``direct``), then their
  ancestors via *part of* up to the top (``ancestry`` = the chain from the nearest direct
  pathway). Visited pathways are not revisited, so cycles terminate.
* Membership is curated structure (:data:`PATHWAY_CAVEATS`): it does not establish that
  the entity is required or active in the pathway in any given cell.
"""

from __future__ import annotations

from collections import defaultdict, deque
from typing import Any

from lcbkg.contracts import Assertion, Entity, ReactionEvent
from lcbkg.contracts.predicate import PredicateRegistry
from lcbkg.contracts.vocab import EntityType
from lcbkg.query.reactions import _expanded, source_of
from lcbkg.validate.dataset import Dataset

EXPANSIONS = ("conjugates",)
PATHWAY_CAVEATS = (
    "pathway membership is curated structure: it does not establish that the entity is "
    "required, present or active in the pathway in a given cell, state or time",
    "a complex counts for each of its components and a set for any of its members: a "
    "match through a set (through_set) means one member may take part, not that this one does",
    "xref matches are distinct Reactome forms (possibly located or modified) that cite the "
    "queried entity, not the entity itself",
)


class PathwayQueryError(ValueError):
    """The pathway query cannot be answered as asked (unknown entity or option)."""


def _in_taxon(taxon: str | None, wanted: str | None) -> bool:
    return wanted is None or taxon is None or taxon == wanted


def _matches(
    dataset: Dataset, entity_id: str, entities: dict[str, Entity], expand: frozenset[str],
    containers: dict[str, dict[str, str]],
) -> dict[str, dict[str, Any]]:  # fmt: skip
    start = (
        _expanded(dataset, entity_id, expand)
        if entities[entity_id].entity_type is EntityType.CHEMICAL_ENTITY
        else {entity_id: {"via": "exact", "path": [entity_id]}}
    )
    matched: dict[str, dict[str, Any]] = {
        node: {**info, "through_set": False} for node, info in start.items()
    }
    by_xref: dict[str, set[str]] = defaultdict(set)
    for e in entities.values():
        if e.entity_id.startswith("reactome:"):  # Reactome forms only (not Rhea, not genes)
            for x in e.xrefs:
                by_xref[x].add(e.entity_id)
    for node, info in sorted(matched.items()):
        for other in sorted(by_xref.get(node, ())):
            matched.setdefault(
                other, {"via": "xref", "path": [*info["path"], other], "through_set": False}
            )
    queue = deque(sorted(matched))
    while queue:
        node = queue.popleft()
        for parent, hop in sorted(containers.get(node, {}).items()):
            if parent not in matched:
                matched[parent] = {
                    "via": hop,
                    "path": [*matched[node]["path"], parent],
                    "through_set": matched[node]["through_set"] or hop == "member_of_set",
                }
                queue.append(parent)
    return matched


def pathways_for(
    dataset: Dataset,
    entity_id: str,
    *,
    predicates: PredicateRegistry,
    taxon_id: str | None,
    expand: frozenset[str],
) -> dict[str, Any]:
    """Pathways containing reactions of ``entity_id`` (see module docstring).

    Raises:
        PathwayQueryError: unknown entity or expansion.
    """
    if not expand <= set(EXPANSIONS):
        raise PathwayQueryError(f"unknown expansion {sorted(expand - set(EXPANSIONS))}")
    entities = {e.entity_id: e for e in dataset.of("entity") if isinstance(e, Entity)}
    if entity_id not in entities:
        raise PathwayQueryError(f"unknown entity {entity_id}")
    if taxon_id is not None and taxon_id not in {e.taxon_id for e in entities.values()}:
        raise PathwayQueryError(f"taxon {taxon_id!r} is not the taxon of any entity in the input")
    hops = {
        predicates.by_label("has component").predicate_id: "component_of",
        predicates.by_label("has member").predicate_id: "member_of_set",
    }
    part_of = predicates.by_label("part of").predicate_id
    containers: dict[str, dict[str, str]] = defaultdict(dict)
    parents: dict[str, set[str]] = defaultdict(set)
    for a in dataset.of("assertion"):
        assert isinstance(a, Assertion)
        if a.predicate_id in hops:
            containers[a.object_id].setdefault(a.subject_id, hops[a.predicate_id])
        elif a.predicate_id == part_of and _in_taxon(a.context.taxon_id, taxon_id):
            parents[a.subject_id].add(a.object_id)
    matched = _matches(dataset, entity_id, entities, expand, containers)
    reactions = []
    direct: dict[str, list[str]] = defaultdict(list)
    set_only: dict[str, bool] = {}  # event -> every matched participant came through a set
    for event in sorted(
        (r for r in dataset.of("reaction_event") if isinstance(r, ReactionEvent)),
        key=lambda r: r.event_id,
    ):
        hits = [p for p in event.participants if p.entity_id in matched]
        if not hits or not _in_taxon(event.context.taxon_id, taxon_id):
            continue
        reactions.append(
            {
                "event_id": event.event_id,
                "source": source_of(event.event_id),
                "context_taxon_id": event.context.taxon_id,
                "matches": [
                    {
                        "entity_id": p.entity_id,
                        "role": p.role.value,
                        "path": matched[p.entity_id]["path"],
                        "through_set": matched[p.entity_id]["through_set"],
                    }
                    for p in hits
                ],
            }
        )
        set_only[event.event_id] = all(matched[p.entity_id]["through_set"] for p in hits)
        for pathway in sorted(parents.get(event.event_id, ())):
            direct[pathway].append(event.event_id)
    ancestry = {p: [p] for p in sorted(direct)}
    queue = deque(sorted(direct))
    while queue:
        node = queue.popleft()
        for up in sorted(parents.get(node, ())):
            if up not in ancestry:
                ancestry[up] = [*ancestry[node], up]
                queue.append(up)
    reached_from: dict[str, set[str]] = {p: set() for p in ancestry}
    for start in direct:  # the direct pathways each pathway is reached from
        reached_from[start].add(start)
        seen, todo = {start}, [start]
        while todo:
            for up in parents.get(todo.pop(), ()):
                if up in ancestry and up not in seen:
                    seen.add(up)
                    reached_from[up].add(start)
                    todo.append(up)
    only_sets = {p: all(set_only[r] for d in reached_from[p] for r in direct[d]) for p in ancestry}
    pathways = [
        {
            "pathway": p,
            "only_through_sets": only_sets[p],
            "label": entities[p].label if p in entities else None,
            "direct": p in direct,
            "via_reactions": direct.get(p, []),
            "ancestry": [] if p in direct else chain,
        }
        for p, chain in sorted(ancestry.items())
    ]
    return {
        "query": {
            "entity_id": entity_id,
            "label": entities[entity_id].label,
            "taxon_id": taxon_id,
            "expand": sorted(expand),
        },
        "matched_entities": matched,
        "reactions": reactions,
        "pathways": pathways,
        "counts": {
            "matched_entities": len(matched),
            "reactions": len(reactions),
            "pathways": len(pathways),
            "direct_pathways": len(direct),
        },
        "caveats": list(PATHWAY_CAVEATS),
    }
