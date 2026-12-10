"""Gene Ontology adapter: pinned ``go.obo`` -> normalized records (S2-01b, ADR 0008).

Per ``[Term]``: one :class:`Entity` typed by namespace (no taxon; GO is species-neutral;
EXACT synonyms only; xrefs restricted to :data:`XREF_ALLOWLIST` after prefix
normalization; obsolete terms kept with ``replaced_by``/``consider``), one
:class:`OntologyRelation` per ``is_a`` (``subclass_of``) and per ``relationship``
(``existential_restriction``, relation resolved via the file's own ``[Typedef]`` xrefs),
and one exact ``source_secondary_id`` :class:`MappingRecord` per ``alt_id``.

Nothing is skipped silently. Whole-record quarantine: terms with syntax errors, unknown
namespaces, unresolved relations, modifiers or extra tokens on ``is_a``/``relationship``
(e.g. ``{all_only=...}`` would change the axiom's meaning), and duplicate term ids.
Value-level drops with counts: invalid ``replaced_by``/``consider``/``alt_id`` values,
non-allowlisted xrefs, non-EXACT synonyms, duplicate tag lines. File-level checks: alt
ids that are primary ids or claimed by several terms yield no mapping (quarantined),
relations whose target term was not accepted are quarantined (cascade), and
duplicate/ambiguous/broken typedefs are reported.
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
from lcbkg.sources.obo import Stanza, TagValue, parse_quoted, parse_text, unescape
from lcbkg.sources.snapshot import SourceConfig
from lcbkg.validate.dataset import Quarantined
from lcbkg.validate.prefixes import PrefixRegistry

ADAPTER_VERSION = "go-obo/0.2.0"
NAMESPACE_TYPES: dict[str, EntityType] = {
    "biological_process": EntityType.BIOLOGICAL_PROCESS,
    "molecular_function": EntityType.MOLECULAR_ACTIVITY,
    "cellular_component": EntityType.CELLULAR_COMPONENT,
}
#: Canonical prefixes kept as GO term xrefs (related reactions/enzymes); citations and
#: other resources are counted and dropped.
XREF_ALLOWLIST = frozenset({"EC", "rhea", "reactome"})
IMPORTED_TAGS = frozenset(
    {"id", "name", "namespace", "synonym", "xref", "is_a", "relationship", "is_obsolete"}
    | {"replaced_by", "consider", "alt_id"}
)
_PLACEHOLDER = "0" * 32


class TermError(ValueError):
    """A record-level normalization problem with a stable reason code."""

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


@dataclass
class _TermOutput:
    entity: Entity
    relations: list[OntologyRelation]
    alt_ids: list[str]
    counts: dict[str, Counter[str]]
    dropped_values: list[list[str]]


def _stanza_quarantine(
    stanza: Stanza, record_type: str, code: str, message: str, file_name: str
) -> Quarantined:
    return Quarantined(
        record_type=record_type,
        record_id=stanza.id,
        location=f"{file_name}:{stanza.line_no}",
        reason_codes=(code,),
        messages=(message[:2000] or code,),
        raw={"kind": stanza.kind, "tags": [[t.tag, t.value] for t in stanza.tags]},
    )


def _resolve_typedefs(
    stanzas: list[Stanza], registry: PrefixRegistry, file_name: str
) -> tuple[dict[str, str], dict[str, str], list[Quarantined]]:
    """Resolve relation names to registered CURIEs; report every failure."""
    groups: dict[str, list[Stanza]] = defaultdict(list)
    for stanza in stanzas:
        if stanza.kind == "Typedef":
            groups[stanza.id or f"<no id at line {stanza.line_no}>"].append(stanza)
    resolved: dict[str, str] = {}
    unresolved: dict[str, str] = {}
    quarantine: list[Quarantined] = []
    for name, group in sorted(groups.items()):
        if len(group) > 1:
            unresolved[name] = "duplicate_typedef"
            quarantine += [
                _stanza_quarantine(s, "typedef", "duplicate_typedef", "duplicate", file_name)
                for s in group
            ]
            continue
        stanza = group[0]
        if stanza.errors or stanza.id is None:
            unresolved[name] = "obo_syntax_error"
            message = "; ".join(stanza.errors) or "missing id"
            quarantine.append(
                _stanza_quarantine(stanza, "typedef", "obo_syntax_error", message, file_name)
            )
            continue
        if registry.check(name) is None:
            resolved[name] = name
            continue
        xrefs = stanza.values("xref")
        valid = sorted({c for x in xrefs if (c := registry.normalize(x.split()[0]))})
        if len(valid) == 1:
            resolved[name] = valid[0]
        else:
            unresolved[name] = "no_registered_xref" if not valid else "ambiguous_xref"
    return resolved, unresolved, quarantine


class _TermBuilder:
    def __init__(self, config: SourceConfig, registry: PrefixRegistry, typedefs: dict[str, str]):
        self.config = config
        self.registry = registry
        self.typedefs = typedefs

    def source(self, term_id: str, line_no: int) -> SourceRecordRef:
        return SourceRecordRef(
            source_name=self.config.resource,
            source_version=self.config.release,
            record_id=term_id,
            raw_record_pointer=f"{self.config.file_name}:{line_no}",
        )

    def _valid(self, value: str) -> str | None:
        token = value.split()[0] if value.split() else ""
        return token if token and self.registry.check(token) is None else None

    def _unique(self, stanza: Stanza, tag: str, counts: dict[str, Counter[str]]) -> list[TagValue]:
        seen: set[str] = set()
        out = []
        for tv in (t for t in stanza.tags if t.tag == tag):
            if tv.value in seen:
                counts["duplicate_tag"][tag] += 1
                continue
            seen.add(tv.value)
            out.append(tv)
        return out

    def build(self, stanza: Stanza) -> _TermOutput:
        counts: dict[str, Counter[str]] = defaultdict(Counter)
        dropped: list[list[str]] = []
        if stanza.errors:
            raise TermError("obo_syntax_error", "; ".join(stanza.errors))
        term_id = self._valid(stanza.id or "")
        if term_id is None or term_id != stanza.id:
            raise TermError("invalid_identifier", f"id {stanza.id!r}")
        namespace = stanza.first("namespace")
        if namespace not in NAMESPACE_TYPES:
            raise TermError("unknown_namespace", f"namespace {namespace!r}")
        name = stanza.first("name")
        if name is None:
            raise TermError("missing_name", "term has no name")
        source = self.source(term_id, stanza.line_no)

        synonyms: list[str] = []
        for tv in self._unique(stanza, "synonym", counts):
            text, rest = parse_quoted(tv.value)
            scope = rest.split()[0] if rest.split() else "UNSPECIFIED"
            counts["synonym_scope"][scope] += 1
            if scope == "EXACT" and text not in synonyms:
                synonyms.append(text)

        xrefs: list[str] = []
        for tv in self._unique(stanza, "xref", counts):
            token = tv.value.split()[0]
            prefix = token.partition(":")[0]
            normalized = self.registry.normalize(token)
            if normalized is None or normalized.partition(":")[0] not in XREF_ALLOWLIST:
                counts["xref_not_kept"][prefix] += 1
            elif normalized in xrefs:
                counts["xref_duplicate"][prefix] += 1
            else:
                xrefs.append(normalized)
                counts["xref_kept"][normalized.partition(":")[0]] += 1

        obsolete_values = stanza.values("is_obsolete")
        if obsolete_values not in ([], ["true"], ["false"]):
            raise TermError("invalid_obsolete_flag", f"is_obsolete {obsolete_values}")
        replacements: dict[str, list[str]] = {"replaced_by": [], "consider": [], "alt_id": []}
        for tag, values in replacements.items():
            for tv in self._unique(stanza, tag, counts):
                valid = self._valid(tv.value)
                if valid is None or valid == term_id:
                    counts["invalid_value_dropped"][tag] += 1
                    dropped.append([term_id, tag, tv.value])
                else:
                    values.append(valid)

        entity = Entity(
            schema_version=SCHEMA_VERSION,
            entity_id=term_id,
            entity_type=NAMESPACE_TYPES[namespace],
            ontological_level=OntologicalLevel.CLASS,
            label=unescape(name),
            synonyms=tuple(synonyms),
            xrefs=tuple(xrefs),
            sources=(source,),
            obsolete=obsolete_values == ["true"],
            replaced_by=tuple(replacements["replaced_by"]),
            consider=tuple(replacements["consider"]),
        )
        relations = []
        for tv in self._unique(stanza, "is_a", counts):
            relations.append(self._relation(term_id, None, self._axiom_tokens(tv, 1)[0], source))
            counts["is_a"]["total"] += 1
        for tv in self._unique(stanza, "relationship", counts):
            relation, target = self._axiom_tokens(tv, 2)
            if relation not in self.typedefs:
                raise TermError("unresolved_relation", f"relation {relation!r} is not resolved")
            relations.append(self._relation(term_id, relation, target, source))
            counts["relationship"][relation] += 1
        for tag in {t.tag for t in stanza.tags} - IMPORTED_TAGS:
            counts["not_imported_tag"][tag] += len(stanza.values(tag))
        return _TermOutput(entity, relations, replacements["alt_id"], counts, dropped)

    def _axiom_tokens(self, tv: TagValue, expected: int) -> list[str]:
        if tv.modifiers is not None:
            raise TermError(
                "unsupported_axiom_modifier", f"line {tv.line_no}: {tv.tag} {{{tv.modifiers}}}"
            )
        tokens = tv.value.split()
        if len(tokens) != expected:
            raise TermError("malformed_axiom", f"line {tv.line_no}: {tv.tag}: {tv.value!r}")
        return tokens

    def _relation(
        self, subject: str, name: str | None, target: str, source: SourceRecordRef
    ) -> OntologyRelation:
        object_id = self._valid(target)
        if object_id is None:
            raise TermError("invalid_identifier", f"relation target {target!r}")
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
            object_id=object_id,
            source=source,
        )
        return with_minted_id(record)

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


def _error_code(exc: Exception) -> str:
    if isinstance(exc, TermError):
        return exc.code
    if isinstance(exc, ValidationError):
        return str(exc.errors()[0]["type"])
    return "invalid_record"


def _quarantine_other_stanzas(
    stanzas: list[Stanza], file_name: str, totals: dict[str, Counter[str]]
) -> list[Quarantined]:
    out = []
    for stanza in stanzas:
        if stanza.kind in ("Term", "Typedef"):
            continue
        if stanza.kind == "Instance" and not stanza.errors:
            totals["not_imported_stanza"]["Instance"] += 1
            continue
        message = "; ".join(stanza.errors) or f"stanza [{stanza.kind}]"
        out.append(_stanza_quarantine(stanza, "stanza", "unsupported_stanza", message, file_name))
    return out


def normalize_go(
    text: str, config: SourceConfig, registry: PrefixRegistry, manifest: SourceManifest
) -> GoResult:
    """Normalize hash-verified GO OBO text (from ``read_verified_text``)."""
    stanzas = list(parse_text(text).stanzas)
    typedefs, unresolved, quarantine = _resolve_typedefs(stanzas, registry, config.file_name)
    builder = _TermBuilder(config, registry, typedefs)
    totals: dict[str, Counter[str]] = defaultdict(Counter)
    result = GoResult(quarantine=quarantine)
    result.quarantine += _quarantine_other_stanzas(stanzas, config.file_name, totals)
    terms = [s for s in stanzas if s.kind == "Term"]
    term_ids = Counter(s.id for s in terms if s.id)
    outputs: list[_TermOutput] = []
    for stanza in terms:
        if stanza.id and term_ids[stanza.id] > 1:
            message = "id used by several stanzas"
            result.quarantine.append(
                _stanza_quarantine(stanza, "entity", "duplicate_term_id", message, config.file_name)
            )
            continue
        try:
            outputs.append(builder.build(stanza))
        except (TermError, ValueError) as exc:
            result.quarantine.append(
                _stanza_quarantine(stanza, "entity", _error_code(exc), str(exc), config.file_name)
            )

    accepted = {o.entity.entity_id for o in outputs}
    alt_claims: dict[str, list[Entity]] = defaultdict(list)
    dropped_values: list[list[str]] = []
    for output in outputs:
        result.entities.append(output.entity)
        dropped_values += output.dropped_values
        for key, counter in output.counts.items():
            totals[key].update(counter)
        for alt in output.alt_ids:
            alt_claims[alt].append(output.entity)
        for relation in output.relations:
            if relation.object_id in accepted:
                result.relations.append(relation)
                continue
            result.quarantine.append(
                Quarantined(
                    record_type="ontology_relation",
                    record_id=relation.ontology_relation_id,
                    location=relation.source.raw_record_pointer or config.file_name,
                    reason_codes=("target_not_accepted",),
                    messages=(f"{relation.object_id} was not accepted by the adapter",),
                    raw=relation.model_dump(mode="json"),
                )
            )
    for alt, owners in sorted(alt_claims.items()):
        if alt in term_ids or len(owners) > 1:
            code = "alt_id_is_primary" if alt in term_ids else "alt_id_shared"
            for owner in owners:
                result.quarantine.append(
                    Quarantined(
                        record_type="mapping",
                        location=owner.sources[0].raw_record_pointer or config.file_name,
                        reason_codes=(code,),
                        messages=(f"{owner.entity_id} alt_id {alt}",),
                        raw={"subject_id": owner.entity_id, "alt_id": alt},
                    )
                )
            continue
        result.mappings.append(builder.alt_mapping(owners[0], alt))

    reasons = Counter(code for q in result.quarantine for code in q.reason_codes)
    by_type = Counter(e.entity_type.value for e in result.entities)
    result.coverage = {
        "note": "Adapter-level counts; `lcbkg build` validation may quarantine further records.",
        "source": {
            "resource": manifest.resource,
            "release": manifest.release,
            "declared_version": manifest.declared_version,
            "snapshot_id": manifest.snapshot_id,
            "adapter_version": ADAPTER_VERSION,
        },
        "stanzas": dict(sorted(Counter(s.kind for s in stanzas).items())),
        "terms": {
            "input": len(terms),
            "accepted": len(result.entities),
            "quarantined": len(terms) - len(result.entities),
        },
        "quarantine_reasons": dict(sorted(reasons.items())),
        "entities_by_type": dict(sorted(by_type.items())),
        "obsolete": sum(1 for e in result.entities if e.obsolete),
        "ontology_relations": len(result.relations),
        "alt_id_mappings": len(result.mappings),
        "typedefs_resolved": dict(sorted(typedefs.items())),
        "typedefs_unresolved": dict(sorted(unresolved.items())),
        "dropped_values": sorted(dropped_values),
        **{k: dict(sorted(v.items())) for k, v in sorted(totals.items())},
    }
    return result
