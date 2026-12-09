"""Entity lookup by identifier, label or synonym (PLAN.md Phase 3, task S1-03).

Labels never establish identity: a label lookup returns every matching entity as a
separate result and flags the result as ambiguous when there is more than one.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from lcbkg.contracts import Entity
from lcbkg.validate.dataset import Dataset


@dataclass(frozen=True)
class EntityHit:
    """One matching entity and how it matched."""

    entity_id: str
    entity_type: str
    taxon_id: str | None
    label: str | None
    matched_on: str  # "id", "label" or "synonym"


@dataclass(frozen=True)
class LookupResult:
    """All hits for a term; ``ambiguous`` when several distinct entities match."""

    term: str
    hits: tuple[EntityHit, ...]

    @property
    def ambiguous(self) -> bool:
        """True when the term matches more than one entity."""
        return len(self.hits) > 1


class EntityIndex:
    """In-memory index over accepted entity records."""

    def __init__(self, dataset: Dataset) -> None:
        self.entities: dict[str, Entity] = {}
        self._names: dict[str, list[tuple[str, str]]] = defaultdict(list)
        for record in dataset.of("entity"):
            assert isinstance(record, Entity)
            self.entities[record.entity_id] = record
            if record.label:
                self._names[record.label.casefold()].append((record.entity_id, "label"))
            for synonym in record.synonyms:
                self._names[synonym.casefold()].append((record.entity_id, "synonym"))

    def _hit(self, entity_id: str, matched_on: str) -> EntityHit:
        e = self.entities[entity_id]
        return EntityHit(e.entity_id, e.entity_type.value, e.taxon_id, e.label, matched_on)

    def lookup(self, term: str, *, taxon_id: str | None = None) -> LookupResult:
        """Find entities by exact identifier and by case-insensitive label/synonym.

        ``taxon_id`` restricts hits to that taxon; entities without a taxon (processes,
        chemicals) are kept because they are not species-specific.
        """
        seen: dict[str, str] = {}
        if term in self.entities:
            seen[term] = "id"
        for entity_id, how in self._names.get(term.casefold(), []):
            seen.setdefault(entity_id, how)  # id > label > synonym for the same entity
        candidates = sorted(seen.items())
        hits = tuple(
            self._hit(eid, how)
            for eid, how in candidates
            if taxon_id is None or self.entities[eid].taxon_id in (None, taxon_id)
        )
        return LookupResult(term=term, hits=hits)
