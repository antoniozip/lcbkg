"""ChEBI adapter: the connected subset of a pinned ``chebi.obo`` (S2-03b, ADR 0012).

Only the part of ChEBI that the graph uses is normalized:

1. **Seeds** are the ChEBI ids cited by Rhea and SIGNOR (:mod:`lcbkg.sources.chebi_seeds`).
   A seed that is an ``alt_id`` of exactly one term resolves to that term; any other seed
   is listed as unresolved.
2. **Conjugate families.** From every resolved seed, ``is conjugate base of`` / ``is
   conjugate acid of`` links are followed transitively in both directions. ATP(4-) and the
   neutral ATP are several links apart, and Rhea cites the first while SIGNOR cites the
   second; the forms stay distinct entities linked only by these relations.
3. **Ancestors.** All ``is_a`` ancestors of the family members are added.

Output: one chemical-entity :class:`Entity` per term (label, EXACT synonyms, obsolete
flags; no taxon), ``subclass_of`` and conjugate ``OntologyRelation`` records whose two ends
are both in the subset (relation ids from ChEBI's own ``[Typedef]`` stanzas, looked up by
label), and ``alt_id`` secondary-id mappings so that Rhea and SIGNOR can resolve
secondary ids. Other relationship types, property values (formula, charge, masses,
structures) and cross-references are counted, not imported. An ``alt_id`` shared by
several terms or equal to a primary id is quarantined, never mapped.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from lcbkg.contracts import Entity, MappingRecord, OntologyRelation, SourceManifest
from lcbkg.contracts.base import SCHEMA_VERSION, SourceRecordRef
from lcbkg.contracts.vocab import (
    EntityType,
    MappingMethod,
    MappingRelation,
    OntologicalLevel,
    OntologyAxiomType,
)
from lcbkg.normalize.ids import with_minted_id
from lcbkg.sources.obo import Stanza, parse_lines, parse_quoted
from lcbkg.sources.snapshot import SourceConfig
from lcbkg.validate.dataset import Quarantined
from lcbkg.validate.prefixes import PrefixRegistry

ADAPTER_VERSION = "chebi-obo/0.1.0"
CONJUGATE_LABELS = ("is conjugate base of", "is conjugate acid of")
_PLACEHOLDER = "0" * 32


@dataclass
class ChebiResult:
    """Records, quarantine and coverage of one ChEBI subset normalization."""

    entities: list[Entity] = field(default_factory=list)
    relations: list[OntologyRelation] = field(default_factory=list)
    mappings: list[MappingRecord] = field(default_factory=list)
    quarantine: list[Quarantined] = field(default_factory=list)
    coverage: dict[str, Any] = field(default_factory=dict)


def _typedef_ids(stanzas: Iterable[Stanza]) -> dict[str, str]:
    """``{label: relation id}`` from the file's ``[Typedef]`` stanzas."""
    out: dict[str, str] = {}
    for stanza in stanzas:
        name = stanza.first("name")
        if stanza.kind == "Typedef" and stanza.id and name:
            out[name] = stanza.id
    return out


def _relationships(stanza: Stanza) -> list[tuple[str, str]]:
    """``(relation id, target)`` pairs of a term's ``relationship`` tags."""
    out = []
    for value in stanza.values("relationship"):
        parts = value.split()
        if len(parts) == 2:
            out.append((parts[0], parts[1]))
    return out


def _alt_owners(terms: dict[str, Stanza]) -> dict[str, set[str]]:
    owners: dict[str, set[str]] = defaultdict(set)
    for tid, stanza in terms.items():
        for alt in stanza.values("alt_id"):
            owners[alt].add(tid)
    return owners


def closure(stanzas: list[Stanza], seeds: set[str]) -> tuple[set[str], dict[str, list[str]]]:
    """Subset ids for ``seeds`` and how the seeds resolved (see module docstring).

    Raises:
        ValueError: if the file defines no conjugate acid/base relations.
    """
    terms = {s.id: s for s in stanzas if s.kind == "Term" and s.id}
    typedefs = _typedef_ids(stanzas)
    if not all(label in typedefs for label in CONJUGATE_LABELS):
        raise ValueError(f"ChEBI file lacks typedefs {CONJUGATE_LABELS}")
    conjugate = {typedefs[label] for label in CONJUGATE_LABELS}
    owners = _alt_owners(terms)
    info: dict[str, list[str]] = {"primary": [], "via_alt_id": [], "unresolved": []}
    family: set[str] = set()
    todo: list[str] = []
    for seed in sorted(seeds):
        if seed in terms:
            info["primary"].append(seed)
            todo.append(seed)
        elif len(owners.get(seed, ())) == 1:
            info["via_alt_id"].append(seed)
            todo.append(next(iter(owners[seed])))
        else:
            info["unresolved"].append(seed)
    partners: dict[str, set[str]] = defaultdict(set)
    for tid, stanza in terms.items():
        for rel, target in _relationships(stanza):
            if rel in conjugate and target in terms:
                partners[tid].add(target)
                partners[target].add(tid)
    while todo:
        tid = todo.pop()
        if tid not in family:
            family.add(tid)
            todo.extend(sorted(partners[tid] - family))
    subset = set(family)
    todo = sorted(family)
    while todo:
        for parent in terms[todo.pop()].values("is_a"):
            if parent in terms and parent not in subset:
                subset.add(parent)
                todo.append(parent)
    return subset, info


class _Builder:
    def __init__(self, config: SourceConfig, typedefs: dict[str, str]) -> None:
        self.config = config
        self.labels = {rid: label for label, rid in typedefs.items()}
        self.conjugate = {typedefs[label] for label in CONJUGATE_LABELS}
        self.counts: dict[str, Counter[str]] = defaultdict(Counter)

    def source(self, stanza: Stanza) -> SourceRecordRef:
        return SourceRecordRef(
            source_name=self.config.resource,
            source_version=self.config.release,
            record_id=str(stanza.id),
            raw_record_pointer=f"{self.config.file_name}:{stanza.line_no}",
        )

    def entity(self, stanza: Stanza) -> Entity:
        synonyms = []
        for value in stanza.values("synonym"):
            text, rest = parse_quoted(value)
            scope = rest.split()[0] if rest.split() else "UNSPECIFIED"
            self.counts["synonyms_by_scope"][scope] += 1
            if scope == "EXACT" and text not in synonyms:
                synonyms.append(text)
        for tv in stanza.tags:
            if tv.tag == "property_value":
                self.counts["property_values_not_imported"][tv.value.split()[0]] += 1
            elif tv.tag in ("xref", "def", "subset", "comment"):
                self.counts["tags_not_imported"][tv.tag] += 1
        obsolete = stanza.first("is_obsolete") == "true"
        return Entity(
            schema_version=SCHEMA_VERSION,
            entity_id=str(stanza.id),
            entity_type=EntityType.CHEMICAL_ENTITY,
            ontological_level=OntologicalLevel.CLASS,
            label=stanza.first("name"),
            synonyms=tuple(synonyms),
            sources=(self.source(stanza),),
            obsolete=obsolete,
            replaced_by=tuple(stanza.values("replaced_by")) if obsolete else (),
            consider=tuple(stanza.values("consider")) if obsolete else (),
        )

    def relations(self, stanza: Stanza, subset: set[str]) -> list[OntologyRelation]:
        out = []
        pairs: list[tuple[str | None, str]] = [(None, p) for p in stanza.values("is_a")]
        for rel_id, rel_target in _relationships(stanza):
            if rel_id in self.conjugate:
                pairs.append((rel_id, rel_target))
            else:
                self.counts["relationships_not_imported"][self.labels.get(rel_id, rel_id)] += 1
        for rel, target in pairs:
            if target not in subset:
                self.counts["relations_outside_subset"][self.labels.get(rel or "", "is_a")] += 1
                continue
            record = OntologyRelation(
                schema_version=SCHEMA_VERSION,
                ontology_relation_id=f"lcbkg:o-{_PLACEHOLDER}",
                subject_id=str(stanza.id),
                axiom_type=(
                    OntologyAxiomType.SUBCLASS_OF
                    if rel is None
                    else OntologyAxiomType.EXISTENTIAL_RESTRICTION
                ),
                relation_id=rel,
                relation_label=self.labels[rel] if rel else None,
                object_id=target,
                source=self.source(stanza),
            )
            out.append(with_minted_id(record))
        return out

    def alt_mapping(self, primary: Entity, alt: str) -> MappingRecord:
        record = MappingRecord(
            schema_version=SCHEMA_VERSION,
            mapping_id=f"lcbkg:m-{_PLACEHOLDER}",
            subject_id=primary.entity_id,
            relation=MappingRelation.EXACT,
            object_id=alt,
            method=MappingMethod.SOURCE_SECONDARY_ID,
            mapping_version=f"{self.config.resource}-{self.config.release}",
            source=primary.sources[0],
            justification="alt_id: secondary identifier of the same term in the source",
        )
        return with_minted_id(record)


def _alt_quarantine(owner: Entity, alt: str, code: str) -> Quarantined:
    return Quarantined(
        record_type="mapping",
        location=owner.sources[0].raw_record_pointer or owner.entity_id,
        reason_codes=(code,),
        messages=(f"{owner.entity_id} alt_id {alt}",),
        raw={"subject_id": owner.entity_id, "alt_id": alt},
    )


def normalize_chebi(
    lines: Iterable[str],
    config: SourceConfig,
    manifest: SourceManifest,
    seeds: set[str],
    registry: PrefixRegistry,
) -> ChebiResult:
    """Normalize the connected subset of verified ChEBI OBO lines.

    Raises:
        ValueError: if the header ``data-version`` differs from the pinned release, or the
            conjugate typedefs are missing.
    """
    document = parse_lines(iter(lines))
    declared = document.header_value("data-version")
    if declared != config.release:
        raise ValueError(f"data-version {declared!r} != pinned release {config.release!r}")
    stanzas = list(document.stanzas)
    subset, info = closure(stanzas, seeds)
    builder = _Builder(config, _typedef_ids(stanzas))
    terms = {s.id: s for s in stanzas if s.kind == "Term" and s.id}
    result = ChebiResult()
    for tid in sorted(subset, key=lambda c: int(c.partition(":")[2])):
        stanza = terms[tid]
        bad = [i for i in (registry.check(tid),) if i]
        if stanza.errors or bad:
            message = "; ".join(stanza.errors) or bad[0].message
            result.quarantine.append(
                Quarantined(
                    record_type="entity",
                    record_id=tid,
                    location=f"{config.file_name}:{stanza.line_no}",
                    reason_codes=("obo_syntax_error" if stanza.errors else bad[0].code,),
                    messages=(message,),
                )
            )
            continue
        result.entities.append(builder.entity(stanza))
        result.relations.extend(builder.relations(stanza, subset))
    owners = _alt_owners(terms)
    by_id = {e.entity_id: e for e in result.entities}
    for alt in sorted({a for e in result.entities for a in terms[e.entity_id].values("alt_id")}):
        claimants = sorted(owners[alt])
        if alt in terms or len(claimants) > 1:
            code = "alt_id_is_primary" if alt in terms else "alt_id_shared"
            result.quarantine += [
                _alt_quarantine(by_id[c], alt, code) for c in claimants if c in by_id
            ]
            continue
        result.mappings.append(builder.alt_mapping(by_id[claimants[0]], alt))
    accepted = {e.entity_id for e in result.entities}
    kept = [r for r in result.relations if r.subject_id in accepted and r.object_id in accepted]
    dropped = len(result.relations) - len(kept)  # targets quarantined above: never dangle
    result.relations = sorted(kept, key=lambda r: r.ontology_relation_id)
    result.mappings.sort(key=lambda m: m.mapping_id)
    result.quarantine.sort(key=lambda q: (q.location, q.reason_codes))
    result.coverage = _coverage(result, manifest, stanzas, subset, info, seeds, builder)
    result.coverage["relations_to_quarantined_terms"] = dropped
    return result


def _coverage(
    result: ChebiResult,
    manifest: SourceManifest,
    stanzas: list[Stanza],
    subset: set[str],
    info: dict[str, list[str]],
    seeds: set[str],
    builder: _Builder,
) -> dict[str, Any]:
    relations = Counter(r.relation_label or "is_a" for r in result.relations)
    return {
        "note": "Adapter-level counts; `lcbkg build` validation may quarantine further records.",
        "source": {
            "resource": manifest.resource,
            "release": manifest.release,
            "snapshot_id": manifest.snapshot_id,
            "adapter_version": ADAPTER_VERSION,
        },
        "terms": {
            "input": sum(1 for s in stanzas if s.kind == "Term"),
            "in_subset": len(subset),
            "accepted": len(result.entities),
            "quarantined": len(subset) - len(result.entities),
        },
        "seeds": {
            "input": len(seeds),
            "resolved_primary": len(info["primary"]),
            "resolved_alt_id": len(info["via_alt_id"]),
            "unresolved": info["unresolved"],
        },
        "obsolete": sum(1 for e in result.entities if e.obsolete),
        "relations": dict(sorted(relations.items())),
        "alt_id_mappings": len(result.mappings),
        "quarantine_reasons": dict(
            sorted(Counter(c for q in result.quarantine for c in q.reason_codes).items())
        ),
        **{k: dict(sorted(v.items())) for k, v in sorted(builder.counts.items())},
    }
