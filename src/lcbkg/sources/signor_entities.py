"""Protein identity lookup and SIGNOR entity lists for the SIGNOR adapter (S2-02c).

* :class:`Identity` indexes normalized UniProt datasets (S2-02b). Protein identity and
  protein taxon come only from there. A secondary accession (or isoform alias) is usable
  only when exactly one entity claims it across *all* loaded identity datasets and it is
  not itself a primary (the rule build validation enforces, ADR 0009). Resolution
  therefore depends on the identity set: it is recorded, and S2-02d must build with the
  same set.
* :func:`read_entity_list` parses a SIGNOR entity-list snapshot (``;``-separated CSV);
  verbatim repeated rows collapse, conflicting repeats are reported.
"""

from __future__ import annotations

import csv
import io
import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

from lcbkg.contracts import Entity, MappingRecord, SourceManifest
from lcbkg.contracts.io import read_jsonl
from lcbkg.contracts.vocab import EntityType, MappingMethod, MappingRelation
from lcbkg.validate.dataset import FILES

ISOFORM_RE = re.compile(r"^(?P<base>[A-Z0-9]+)-\d+$")
PROTEIN_TYPES = frozenset({EntityType.PROTEIN, EntityType.PROTEIN_ISOFORM})


@dataclass(frozen=True)
class Resolution:
    """Outcome of an identifier lookup: ``how`` is primary/secondary/ambiguous/unresolved."""

    entity: Entity | None
    how: str


@dataclass
class Identity:
    """Protein and isoform entities plus unambiguous secondary accessions."""

    entities: dict[str, Entity] = field(default_factory=dict)
    secondary: dict[str, str] = field(default_factory=dict)
    ambiguous: set[str] = field(default_factory=set)
    #: ``resource@snapshot_id`` of the loaded identity datasets (recorded in coverage).
    sources: tuple[str, ...] = ()

    @classmethod
    def from_records(
        cls, entities: Iterable[Entity], mappings: Iterable[MappingRecord]
    ) -> Identity:
        """Index protein/isoform entities and source secondary-id mappings."""
        out = cls()
        for entity in entities:
            if entity.entity_type in PROTEIN_TYPES:
                out.entities[entity.entity_id] = entity
        owners: dict[str, set[str]] = {}
        for mapping in mappings:
            if not mapping.object_id or mapping.relation is not MappingRelation.EXACT:
                continue
            is_secondary = mapping.method is MappingMethod.SOURCE_SECONDARY_ID
            # UniProt isoform aliases: exact source xrefs between isoform ids of one entry.
            alias = (
                mapping.method is MappingMethod.SOURCE_XREF
                and mapping.subject_id.startswith("uniprot.isoform:")
                and mapping.object_id.startswith("uniprot.isoform:")
            )
            if is_secondary or alias:
                owners.setdefault(mapping.object_id, set()).add(mapping.subject_id)
        for secondary, subjects in owners.items():
            if len(subjects) == 1 and secondary not in out.entities:
                (out.secondary[secondary],) = subjects
            else:
                out.ambiguous.add(secondary)
        return out

    @classmethod
    def load(cls, directories: Iterable[Path]) -> Identity:
        """Load normalized identity datasets (``entities.jsonl``/``mappings.jsonl``)."""
        entities: list[Entity] = []
        mappings: list[MappingRecord] = []
        sources: list[str] = []
        for directory in directories:
            entities += read_jsonl(directory / FILES["entity"], Entity)
            path = directory / FILES["mapping"]
            if path.is_file():
                mappings += read_jsonl(path, MappingRecord)
            manifests = directory / FILES["source_manifest"]
            if manifests.is_file():
                sources += [
                    f"{m.resource}@{m.snapshot_id}" for m in read_jsonl(manifests, SourceManifest)
                ]
        out = cls.from_records(entities, mappings)
        out.sources = tuple(sorted(sources))
        return out

    def resolve(self, curie: str) -> Resolution:
        """Resolve a ``uniprot:``/``uniprot.isoform:`` CURIE to a loaded entity."""
        if curie in self.entities:
            return Resolution(self.entities[curie], "primary")
        if curie in self.ambiguous:
            return Resolution(None, "ambiguous")
        if curie in self.secondary:
            return Resolution(self.entities.get(self.secondary[curie]), "secondary")
        return Resolution(None, "unresolved")


@dataclass(frozen=True)
class ListEntry:
    """One SIGNOR entity-list row: identifier, name, members or description, line."""

    signor_id: str
    name: str
    detail: str
    line_no: int


def read_entity_list(text: str) -> tuple[dict[str, ListEntry], list[str]]:
    """Parse an entity list; return entries by id and the ids with conflicting rows.

    Raises:
        ValueError: if the header is missing or a row does not have three fields.
    """
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=";")
    header = next(reader, None)
    if header is None or len(header) != 3 or header[0] != "SIGNOR ID":
        raise ValueError(f"unexpected entity-list header {header!r}")
    entries: dict[str, ListEntry] = {}
    seen: Counter[tuple[str, ...]] = Counter()
    conflicts: set[str] = set()
    for row in reader:
        if len(row) != 3:
            raise ValueError(f"line {reader.line_num}: expected 3 fields, got {len(row)}")
        key = tuple(field_.strip() for field_ in row)
        seen[key] += 1
        if seen[key] > 1:
            continue  # verbatim repeat
        signor_id, name, detail = key
        if signor_id in entries:
            conflicts.add(signor_id)
            continue
        entries[signor_id] = ListEntry(signor_id, name, detail, reader.line_num)
    for signor_id in conflicts:
        entries.pop(signor_id, None)
    return entries, sorted(conflicts)


def complex_members(entry: ListEntry) -> list[str]:
    """Member identifiers of a complex row, in stated order, without duplicates."""
    return list(dict.fromkeys(m.strip() for m in entry.detail.split(",") if m.strip()))
