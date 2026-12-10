"""Gene Ontology adapter: pinned ``go.obo`` -> normalized records (S2-01b, ADR 0008).

Output per ``[Term]``:

* one :class:`Entity` typed by namespace (``biological_process``,
  ``molecular_function`` -> ``molecular_activity``, ``cellular_component``); no taxon
  (GO is species-neutral); only EXACT synonyms; xrefs normalized to the preferred
  registry prefix, unresolvable ones dropped and counted; obsolete terms kept with
  ``replaced_by``/``consider``;
* one :class:`OntologyRelation` per ``is_a`` (``subclass_of``) and per ``relationship``
  (``existential_restriction``, relation resolved via the file's own ``[Typedef]`` xrefs);
* one exact :class:`MappingRecord` per ``alt_id`` (secondary id of the same term).

A term with any problem is quarantined whole (with its relations); nothing is skipped
silently. Tags not imported (``def``, ``intersection_of``, ``disjoint_from``, ``subset``,
...) are counted in the coverage report.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError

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
from lcbkg.sources.obo import Stanza, parse_quoted, parse_text, unescape
from lcbkg.sources.snapshot import SourceConfig
from lcbkg.validate.dataset import Quarantined
from lcbkg.validate.prefixes import PrefixRegistry

ADAPTER_VERSION = "go-obo/0.1.0"
NAMESPACE_TYPES: dict[str, EntityType] = {
    "biological_process": EntityType.BIOLOGICAL_PROCESS,
    "molecular_function": EntityType.MOLECULAR_ACTIVITY,
    "cellular_component": EntityType.CELLULAR_COMPONENT,
}
IMPORTED_TAGS = frozenset(
    {"id", "name", "namespace", "synonym", "xref", "is_a", "relationship", "is_obsolete"}
    | {"replaced_by", "consider", "alt_id"}
)
_PLACEHOLDER = "0" * 32


class TermError(ValueError):
    """A term-level normalization problem with a stable reason code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass
class GoResult:
    """Normalized records, adapter quarantine and coverage counts."""

    entities: list[Entity] = field(default_factory=list)
    relations: list[OntologyRelation] = field(default_factory=list)
    mappings: list[MappingRecord] = field(default_factory=list)
    quarantine: list[Quarantined] = field(default_factory=list)
    coverage: dict[str, Any] = field(default_factory=dict)


def _typedef_map(stanzas: list[Stanza], registry: PrefixRegistry) -> dict[str, str]:
    """Map relation names used in ``relationship`` tags to registered CURIEs."""
    resolved: dict[str, str] = {}
    for stanza in stanzas:
        if stanza.kind != "Typedef" or stanza.id is None or stanza.errors:
            continue
        candidates = [registry.normalize(x.split()[0]) for x in stanza.values("xref")]
        valid = [c for c in candidates if c]
        if registry.check(stanza.id) is None:
            resolved[stanza.id] = stanza.id
        elif len(valid) == 1:
            resolved[stanza.id] = valid[0]
    return resolved


def _curie(value: str, registry: PrefixRegistry, what: str) -> str:
    token = value.split()[0] if value.split() else value
    if registry.check(token) is not None:
        raise TermError("invalid_identifier", f"{what}: invalid or unregistered id {token!r}")
    return token


class _TermBuilder:
    def __init__(self, config: SourceConfig, registry: PrefixRegistry, typedefs: dict[str, str]):
        self.config = config
        self.registry = registry
        self.typedefs = typedefs
        self.counts: dict[str, Counter[str]] = defaultdict(Counter)  # current term only

    def source(self, term_id: str, line_no: int) -> SourceRecordRef:
        return SourceRecordRef(
            source_name=self.config.resource,
            source_version=self.config.release,
            record_id=term_id,
            raw_record_pointer=f"{self.config.file_name}:{line_no}",
        )

    def build(self, stanza: Stanza) -> tuple[Entity, list[OntologyRelation], list[MappingRecord]]:
        self.counts = defaultdict(Counter)
        if stanza.errors:
            raise TermError("obo_syntax_error", "; ".join(stanza.errors))
        term_id = _curie(stanza.id or "", self.registry, "id")
        namespace = stanza.first("namespace")
        if namespace not in NAMESPACE_TYPES:
            raise TermError("unknown_namespace", f"namespace {namespace!r}")
        name = stanza.first("name")
        if name is None:
            raise TermError("missing_name", "term has no name")
        source = self.source(term_id, stanza.line_no)
        synonyms: list[str] = []
        for raw in stanza.values("synonym"):
            text, rest = parse_quoted(raw)
            scope = rest.split()[0] if rest.split() else "UNSPECIFIED"
            self.counts["synonym_scope"][scope] += 1
            if scope == "EXACT" and text not in synonyms:
                synonyms.append(text)
        xrefs: list[str] = []
        for raw in stanza.values("xref"):
            token = raw.split()[0]
            normalized = self.registry.normalize(token)
            prefix = token.partition(":")[0]
            if normalized and normalized != term_id and normalized not in xrefs:
                xrefs.append(normalized)
                self.counts["xref_kept"][prefix] += 1
            else:
                self.counts["xref_dropped"][prefix] += 1
        obsolete_values = stanza.values("is_obsolete")
        if obsolete_values not in ([], ["true"], ["false"]):
            raise TermError("invalid_obsolete_flag", f"is_obsolete {obsolete_values}")
        obsolete = obsolete_values == ["true"]
        entity = Entity(
            schema_version=SCHEMA_VERSION,
            entity_id=term_id,
            entity_type=NAMESPACE_TYPES[namespace],
            ontological_level=OntologicalLevel.CLASS,
            label=unescape(name),
            synonyms=tuple(synonyms),
            xrefs=tuple(xrefs),
            sources=(source,),
            obsolete=obsolete,
            replaced_by=tuple(
                _curie(v, self.registry, "replaced_by") for v in stanza.values("replaced_by")
            ),
            consider=tuple(_curie(v, self.registry, "consider") for v in stanza.values("consider")),
        )
        relations = [self._relation(term_id, None, v, source) for v in stanza.values("is_a")]
        for raw in stanza.values("relationship"):
            parts = raw.split()
            if len(parts) < 2:
                raise TermError("malformed_relationship", f"relationship {raw!r}")
            if parts[0] not in self.typedefs:
                raise TermError(
                    "unresolved_relation", f"relation {parts[0]!r} has no registered id"
                )
            relations.append(self._relation(term_id, parts[0], parts[1], source))
            self.counts["relationship"][parts[0]] += 1
        self.counts["is_a"]["total"] += len(stanza.values("is_a"))
        mappings = [self._alt_id(term_id, v, source) for v in stanza.values("alt_id")]
        for tag in {t.tag for t in stanza.tags} - IMPORTED_TAGS:
            self.counts["not_imported_tag"][tag] += len(stanza.values(tag))
        return entity, relations, mappings

    def _relation(
        self, subject: str, name: str | None, target: str, source: SourceRecordRef
    ) -> OntologyRelation:
        record = OntologyRelation(
            schema_version=SCHEMA_VERSION,
            ontology_relation_id=f"lcbkg:o-{_PLACEHOLDER}",
            subject_id=subject,
            axiom_type=(
                OntologyAxiomType.SUBCLASS_OF
                if name is None
                else OntologyAxiomType.EXISTENTIAL_RESTRICTION
            ),
            relation_id=self.typedefs[name] if name else None,
            relation_label=name,
            object_id=_curie(target, self.registry, "relation target"),
            source=source,
        )
        return with_minted_id(record)

    def _alt_id(self, primary: str, alt: str, source: SourceRecordRef) -> MappingRecord:
        record = MappingRecord(
            schema_version=SCHEMA_VERSION,
            mapping_id=f"lcbkg:m-{_PLACEHOLDER}",
            subject_id=primary,
            relation=MappingRelation.EXACT,
            object_id=_curie(alt, self.registry, "alt_id"),
            method=MappingMethod.SOURCE_XREF,
            mapping_version=f"{self.config.resource}-{self.config.release}",
            source=source,
            justification="alt_id: secondary identifier of the same term in the source",
        )
        return with_minted_id(record)


def normalize_go(
    text: str, config: SourceConfig, registry: PrefixRegistry, manifest: SourceManifest
) -> GoResult:
    """Normalize hash-verified GO OBO text (from ``read_verified_text``)."""
    document = parse_text(text)
    stanzas = list(document.stanzas)
    typedefs = _typedef_map(stanzas, registry)
    builder = _TermBuilder(config, registry, typedefs)
    totals: dict[str, Counter[str]] = defaultdict(Counter)
    result = GoResult()
    kinds: Counter[str] = Counter()
    reasons: Counter[str] = Counter()
    for stanza in stanzas:
        kinds[stanza.kind] += 1
        if stanza.kind != "Term":
            continue
        try:
            entity, relations, mappings = builder.build(stanza)
        except (TermError, ValueError) as exc:
            if isinstance(exc, TermError):
                code = exc.code
            elif isinstance(exc, ValidationError):
                code = str(exc.errors()[0]["type"])
            else:
                code = "invalid_record"
            reasons[code] += 1
            result.quarantine.append(
                Quarantined(
                    record_type="entity",
                    record_id=stanza.id,
                    location=f"{config.file_name}:{stanza.line_no}",
                    reason_codes=(code,),
                    messages=(str(exc)[:2000],),
                    raw={"kind": stanza.kind, "tags": [[t.tag, t.value] for t in stanza.tags]},
                )
            )
            continue
        for key, counter in builder.counts.items():
            totals[key].update(counter)  # only accepted terms contribute to coverage
        result.entities.append(entity)
        result.relations.extend(relations)
        result.mappings.extend(mappings)
    by_type = Counter(e.entity_type.value for e in result.entities)
    result.coverage = {
        "source": {
            "resource": manifest.resource,
            "release": manifest.release,
            "declared_version": manifest.declared_version,
            "snapshot_id": manifest.snapshot_id,
            "adapter_version": ADAPTER_VERSION,
        },
        "stanzas": dict(sorted(kinds.items())),
        "terms": {
            "input": kinds["Term"],
            "accepted": len(result.entities),
            "quarantined": len(result.quarantine),
        },
        "quarantine_reasons": dict(sorted(reasons.items())),
        "entities_by_type": dict(sorted(by_type.items())),
        "obsolete": sum(1 for e in result.entities if e.obsolete),
        "ontology_relations": len(result.relations),
        "alt_id_mappings": len(result.mappings),
        "typedefs_resolved": dict(sorted(typedefs.items())),
        **{k: dict(sorted(v.items())) for k, v in sorted(totals.items())},
    }
    return result
