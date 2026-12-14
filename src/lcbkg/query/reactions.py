"""Reactions involving a chemical, with their catalysts and evidence (S2-03c, ADR 0012).

Answers "which reactions involve chemical X, and which enzymes catalyse them" over a
loaded dataset or store. Semantics:

* **Exact by default.** Only reaction participants whose entity id equals the query match.
* **Opt-in expansion**, reported per match with the path that justified it:
  ``conjugates`` follows ChEBI ``is conjugate base of`` / ``is conjugate acid of``
  relations transitively (both directions), so a query on ATP also finds reactions written
  with ATP(4-); ``subclasses`` adds participants that are ``subclass_of`` descendants of
  the query class. Conjugate forms are distinct entities: the expansion is a query choice,
  never an identity.
* **Catalysts** are "protein *capable of* reaction" assertions. ``taxon_id`` keeps only
  catalysts whose context taxon equals it; reactions are never dropped for lacking one.
* Every reaction carries its source's caveats (:func:`caveats_for`): Rhea reactions have
  no direction and no context; Reactome reactions are curated with direction,
  compartments and the curated species. The answer lists the caveats of the sources
  present. ``taxon_id`` also drops Reactome events curated for another species.
* The two expansions start from the query term independently; they do not chain
  (subclasses of conjugate forms are not added).
* ``side`` filters on the **written** side of the equation (left/right), never on
  direction, and adds a caveat saying so. An unknown ``taxon_id`` is rejected rather than
  answered with "no catalyst".
"""

from __future__ import annotations

from collections import defaultdict, deque
from typing import Any

from lcbkg.contracts import Assertion, Entity, Evidence, OntologyRelation, ReactionEvent
from lcbkg.contracts.vocab import EntityType, OntologyAxiomType
from lcbkg.sources.chebi import CONJUGATE_LABELS
from lcbkg.validate.dataset import Dataset

EXPANSIONS = ("conjugates", "subclasses")
#: Side of the written equation (Rhea L/R); deliberately not "reactant"/"product" wording.
SIDES = ("any", "left", "right")
_SIDE_ROLE = {"left": "reactant", "right": "product"}
SIDE_CAVEAT = (
    "side filter: matches only participants on the written {side} side of the equation, not "
    "direction; occurrences on the other side are excluded even if the reaction runs that way"
)
CAVEATS = (
    "direction unknown: a participant on the reactant side is not established as consumed "
    "(Rhea master reactions have no direction)",
    "context unknown: Rhea reactions are chemistry, not claims about a cell, tissue or taxon",
)


REACTOME_CAVEATS = (
    "curated in Reactome: direction and compartments as stated; the event's context taxon is "
    "the species it was curated for, not evidence that it occurs in every cell of that species",
    "Reactome complexes and sets stand for their components or any of their members; "
    "activators and inhibitors are roles in the event, not signed causal claims",
)


NO_DIRECTION_CAVEAT = (
    "direction not stated by the source for this event: participants on the left are not "
    "established as consumed"
)


def source_of(event_id: str) -> str:
    """The source of a reaction event, from its id prefix (``reactome`` or ``rhea``)."""
    return (
        "reactome"
        if event_id.startswith("reactome:")
        else "rhea"
        if event_id.startswith("rhea:")
        else "other"
    )


def caveats_for(source: str) -> tuple[str, ...]:
    """Caveats of one source's reactions; events without a stated direction get Rhea's."""
    return REACTOME_CAVEATS if source == "reactome" else CAVEATS


class ReactionQueryError(ValueError):
    """The reaction query cannot be answered as asked (bad term or option)."""


def _closure(start: str, edges: dict[str, set[str]]) -> dict[str, list[str]]:
    """Breadth-first paths from ``start`` over ``edges`` (shortest, deterministic)."""
    paths = {start: [start]}
    queue = deque([start])
    while queue:
        node = queue.popleft()
        for nxt in sorted(edges.get(node, ())):
            if nxt not in paths:
                paths[nxt] = [*paths[node], nxt]
                queue.append(nxt)
    return paths


def _expanded(dataset: Dataset, query: str, expand: frozenset[str]) -> dict[str, dict[str, Any]]:
    conjugate: dict[str, set[str]] = defaultdict(set)
    children: dict[str, set[str]] = defaultdict(set)
    for rel in dataset.of("ontology_relation"):
        assert isinstance(rel, OntologyRelation)
        if rel.relation_label in CONJUGATE_LABELS:
            conjugate[rel.subject_id].add(rel.object_id)
            conjugate[rel.object_id].add(rel.subject_id)
        elif rel.axiom_type is OntologyAxiomType.SUBCLASS_OF:
            children[rel.object_id].add(rel.subject_id)
    out: dict[str, dict[str, Any]] = {query: {"via": "exact", "path": [query]}}
    if "conjugates" in expand:
        for node, path in _closure(query, conjugate).items():
            out.setdefault(node, {"via": "conjugate", "path": path})
    if "subclasses" in expand:
        for node, path in _closure(query, children).items():
            out.setdefault(node, {"via": "subclass", "path": path})
    return out


def _catalysts(
    dataset: Dataset, capable_of: str, taxon_id: str | None
) -> dict[str, list[Assertion]]:
    out: dict[str, list[Assertion]] = defaultdict(list)
    for a in dataset.of("assertion"):
        assert isinstance(a, Assertion)
        if a.predicate_id == capable_of and (taxon_id is None or a.context.taxon_id == taxon_id):
            out[a.object_id].append(a)
    return out


def reactions_for(
    dataset: Dataset,
    chemical_id: str,
    *,
    expand: frozenset[str],
    taxon_id: str | None,
    capable_of: str,
    side: str = "any",
) -> dict[str, Any]:
    """Reactions with a participant matching ``chemical_id`` (see module docstring).

    Raises:
        ReactionQueryError: unknown entity, not a chemical entity, or unknown option.
    """
    if not expand <= set(EXPANSIONS):
        raise ReactionQueryError(f"unknown expansion {sorted(expand - set(EXPANSIONS))}")
    if side not in SIDES:
        raise ReactionQueryError(f"side must be one of {SIDES} (written side, not direction)")
    entities = {e.entity_id: e for e in dataset.of("entity") if isinstance(e, Entity)}
    if taxon_id is not None and taxon_id not in {e.taxon_id for e in entities.values()}:
        raise ReactionQueryError(f"taxon {taxon_id!r} is not the taxon of any entity in the input")
    if chemical_id not in entities:
        raise ReactionQueryError(f"unknown entity {chemical_id}")
    if entities[chemical_id].entity_type is not EntityType.CHEMICAL_ENTITY:
        kind = entities[chemical_id].entity_type.value
        raise ReactionQueryError(f"{chemical_id} is not a chemical entity ({kind})")
    wanted = _expanded(dataset, chemical_id, expand)
    evidence = {e.evidence_id: e for e in dataset.of("evidence") if isinstance(e, Evidence)}
    catalysts = _catalysts(dataset, capable_of, taxon_id)
    reactions = []
    for event in sorted(
        (r for r in dataset.of("reaction_event") if isinstance(r, ReactionEvent)),
        key=lambda r: r.event_id,
    ):
        matches = [
            {
                "entity_id": p.entity_id,
                "label": entities[p.entity_id].label if p.entity_id in entities else None,
                "via": wanted[p.entity_id]["via"],
                "path": wanted[p.entity_id]["path"],
                "role": p.role.value,
                "location_side": p.location_side,
            }
            for p in event.participants
            if p.entity_id in wanted and (side == "any" or _SIDE_ROLE[side] == p.role.value)
        ]
        if not matches:
            continue
        if taxon_id is not None and event.context.taxon_id not in (None, taxon_id):
            continue  # a curated event of another species (Reactome); Rhea has no event taxon
        reactions.append(_payload(event, matches, entities, evidence, catalysts))
    return {
        "query": {
            "chemical_id": chemical_id,
            "label": entities[chemical_id].label,
            "expand": sorted(expand),
            "taxon_id": taxon_id,
            "side": side,
        },
        "expanded_ids": wanted,
        "reactions": reactions,
        "counts": {
            "reactions": len(reactions),
            "with_catalyst": sum(1 for r in reactions if r["catalysts"]),
        },
        "caveats": [
            *dict.fromkeys(c for r in reactions for c in r["caveats"]),
            *([SIDE_CAVEAT.format(side=side)] if side != "any" else []),
        ],
    }


def _payload(
    event: ReactionEvent,
    matches: list[dict[str, Any]],
    entities: dict[str, Entity],
    evidence: dict[str, Evidence],
    catalysts: dict[str, list[Assertion]],
) -> dict[str, Any]:
    pubs = sorted(
        {p for eid in event.evidence_ids if eid in evidence for p in evidence[eid].publication_ids}
    )
    source = source_of(event.event_id)
    return {
        "event_id": event.event_id,
        "source": source,
        "caveats": [
            *caveats_for(source),
            *(
                [NO_DIRECTION_CAVEAT]
                if source == "reactome" and event.direction.value == "unknown"
                else []
            ),
        ],
        "context_taxon_id": event.context.taxon_id,
        "event_type": event.event_type.value,
        "direction": event.direction.value,
        "balance_status": event.balance_status.value,
        "matches": matches,
        "participants": [
            {
                "entity_id": p.entity_id,
                "label": entities[p.entity_id].label if p.entity_id in entities else None,
                "role": p.role.value,
                "stoichiometry": p.stoichiometry,
                "location_side": p.location_side,
            }
            for p in event.participants
        ],
        "evidence_ids": list(event.evidence_ids),
        "publication_ids": pubs,
        "catalysts": [
            *(
                {
                    "protein": p.entity_id,
                    "kind": "participant",
                    "label": entities[p.entity_id].label if p.entity_id in entities else None,
                    "taxon_id": entities[p.entity_id].taxon_id if p.entity_id in entities else None,
                    "compartment_id": p.compartment_id,
                }
                for p in event.participants
                if p.role.value == "catalyst"
            ),
            *_capable_of(event, entities, evidence, catalysts),
        ],
    }


def _capable_of(
    event: ReactionEvent,
    entities: dict[str, Entity],
    evidence: dict[str, Evidence],
    catalysts: dict[str, list[Assertion]],
) -> list[dict[str, Any]]:
    return [
        {
            "protein": a.subject_id,
            "kind": "capable_of",
            "label": entities[a.subject_id].label if a.subject_id in entities else None,
            "taxon_id": a.context.taxon_id,
            "assertion_id": a.assertion_id,
            "evidence_ids": list(a.evidence_ids),
            "directions": sorted(
                {
                    n.value
                    for eid in a.evidence_ids
                    if eid in evidence
                    for n in evidence[eid].source_annotations
                    if n.name == "DIRECTION"
                }
            ),
        }
        for a in sorted(catalysts.get(event.event_id, []), key=lambda x: x.subject_id)
    ]
