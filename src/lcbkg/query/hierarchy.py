"""Ontology hierarchy expansion for context matching (S2-01d; ADR 0005, ADR 0008).

A :class:`ContextHierarchy` is the reflexive-transitive closure of class-level
:class:`~lcbkg.contracts.OntologyRelation` axioms for one context field, restricted to the
entity type the field holds (``compartment_id`` -> GO cellular components). It follows
``subclass_of`` axioms and existential restrictions whose relation is in an explicit
allowlist (``part of``, resolved by label from the predicate registry; never ``has part``,
``regulates`` or other relations).

Semantics, used only for fields a query explicitly lists in ``expand``:

* record value equals the query value, or is a descendant of it (every X is_a / part_of
  some query term) -> match, labeled ``context_expanded:<field>`` when not equal;
* record value is an ancestor of the query value (a broader context: the claim may or may
  not hold in the requested sub-context) -> **strict**: no match (``broader:<field>``);
  **permissive**: match, labeled ``broader_context:<field>``;
* record value the hierarchy cannot place (not a term of the field's entity type in the
  loaded hierarchy, or obsolete) -> ``unresolved:<field>`` in both modes: its relation to
  the query is unknown, which is not evidence of incompatibility;
* otherwise (unrelated terms, e.g. siblings) -> ``incompatible:<field>``.

Axioms on obsolete terms are ignored (counted); a query on an obsolete or unknown term,
or a term of the wrong entity type, is rejected rather than silently matched exactly.
Replacement links (``replaced_by``) are identity changes and are never followed.
"""

from __future__ import annotations

import copy
from collections import Counter, deque
from collections.abc import Iterable
from typing import Any, Literal

from lcbkg.contracts import Entity, OntologyRelation
from lcbkg.contracts.vocab import EntityType, OntologyAxiomType
from lcbkg.validate.dataset import Dataset

#: Context fields that support hierarchy expansion and the entity type their values have.
FIELD_ENTITY_TYPES: dict[str, EntityType] = {
    "compartment_id": EntityType.CELLULAR_COMPONENT,
}
#: Labels of existential-restriction relations followed upward (besides ``subclass_of``),
#: resolved to identifiers through the predicate registry (itself resolved from pinned RO).
FOLLOWED_RELATION_LABELS: tuple[str, ...] = ("part of",)

Relation = Literal["equal", "narrower", "broader", "unresolved"]


class HierarchyError(ValueError):
    """The hierarchy cannot answer a request (unsupported field, unknown/obsolete term)."""


class ContextHierarchy:
    """Upward closure of ontology axioms for the expandable context fields."""

    def __init__(
        self,
        term_types: dict[str, EntityType],
        obsolete: frozenset[str],
        parents: dict[str, frozenset[str]],
        summary: dict[str, Any],
    ) -> None:
        self._types = term_types
        self._obsolete = obsolete
        self._parents = parents
        self._summary = summary
        self._ancestors: dict[str, frozenset[str]] = {}

    @classmethod
    def from_records(
        cls,
        entities: Iterable[Entity],
        relations: Iterable[OntologyRelation],
        followed_relation_ids: frozenset[str],
    ) -> ContextHierarchy:
        """Build the closure from entity and axiom records.

        Only axioms whose subject and object are both terms of one expandable entity type
        are used; others are counted (``axioms_skipped``) and ignored.
        """
        wanted = set(FIELD_ENTITY_TYPES.values())
        entities = list(entities)
        types = {e.entity_id: e.entity_type for e in entities}
        obsolete = frozenset(e.entity_id for e in entities if e.obsolete)
        parents: dict[str, set[str]] = {}
        used: Counter[str] = Counter()
        skipped: Counter[str] = Counter()
        sources: set[str] = set()
        for r in relations:
            if r.axiom_type is OntologyAxiomType.SUBCLASS_OF:
                kind = "subclass_of"
            elif r.relation_id in followed_relation_ids:
                kind = str(r.relation_id)
            else:
                skipped["relation_not_followed"] += 1
                continue
            subject_type, object_type = types.get(r.subject_id), types.get(r.object_id)
            if subject_type not in wanted and object_type not in wanted:
                skipped["outside_expandable_types"] += 1
                continue
            if subject_type is None or object_type is None:
                skipped["unknown_term"] += 1
                continue
            if subject_type is not object_type:
                skipped["cross_type"] += 1
                continue
            if r.subject_id in obsolete or r.object_id in obsolete:
                skipped["obsolete_term"] += 1
                continue
            parents.setdefault(r.subject_id, set()).add(r.object_id)
            used[kind] += 1
            sources.add(f"{r.source.source_name}@{r.source.source_version}")
        summary = {
            "terms": dict(sorted(Counter(t.value for t in types.values() if t in wanted).items())),
            "obsolete_terms": sum(1 for t in obsolete if types[t] in wanted),
            "axioms_used": dict(sorted(used.items())),
            "axioms_skipped": dict(sorted(skipped.items())),
            "followed_relation_ids": sorted(followed_relation_ids),
            "unused_followed_relation_ids": sorted(followed_relation_ids - set(used)),
            "sources": sorted(sources),
        }
        frozen = {k: frozenset(v) for k, v in parents.items()}
        return cls(types, obsolete, frozen, summary)

    @classmethod
    def from_dataset(
        cls, dataset: Dataset, followed_relation_ids: frozenset[str]
    ) -> ContextHierarchy:
        """Build the closure from a validated dataset's entities and ontology relations."""
        entities = [r for r in dataset.of("entity") if isinstance(r, Entity)]
        relations = [r for r in dataset.of("ontology_relation") if isinstance(r, OntologyRelation)]
        return cls.from_records(entities, relations, followed_relation_ids)

    def summary(self) -> dict[str, Any]:
        """Counts and provenance of the closure, for reporting with query results."""
        return copy.deepcopy(self._summary)

    def ancestors(self, term: str) -> frozenset[str]:
        """Proper ancestors of ``term`` (cycle-safe; empty for unknown terms)."""
        cached = self._ancestors.get(term)
        if cached is not None:
            return cached
        seen: set[str] = set()
        queue = deque(self._parents.get(term, ()))
        while queue:
            node = queue.popleft()
            if node in seen:
                continue
            seen.add(node)
            queue.extend(self._parents.get(node, ()))
        seen.discard(term)
        result = frozenset(seen)
        self._ancestors[term] = result
        return result

    def check_query_term(self, field: str, term: str) -> None:
        """Reject query values that cannot be expanded meaningfully.

        Raises:
            HierarchyError: unsupported field, unknown term, wrong entity type, or obsolete.
        """
        expected = FIELD_ENTITY_TYPES.get(field)
        if expected is None:
            supported = ", ".join(sorted(FIELD_ENTITY_TYPES))
            raise HierarchyError(f"no hierarchy expansion for {field}; supported: {supported}")
        actual = self._types.get(term)
        if actual is None:
            raise HierarchyError(f"{field}: {term} is not a term of the loaded hierarchy")
        if actual is not expected:
            raise HierarchyError(f"{field}: {term} is a {actual.value}, not a {expected.value}")
        if term in self._obsolete:
            raise HierarchyError(f"{field}: {term} is obsolete; use its replacement explicitly")

    def relate(self, field: str, record_value: str, query_value: str) -> Relation | None:
        """How a record's context value relates to the queried value of ``field``."""
        if record_value == query_value:
            return "equal"
        expected = FIELD_ENTITY_TYPES.get(field)
        if expected is None:
            return None
        if self._types.get(record_value) is not expected or record_value in self._obsolete:
            return "unresolved"
        if query_value in self.ancestors(record_value):
            return "narrower"
        if record_value in self.ancestors(query_value):
            return "broader"
        return None
