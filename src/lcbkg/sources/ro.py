"""Relation Ontology adapter: pinned ``ro.obo`` -> relation catalog (S2-01c, ADR 0008).

Each ``[Typedef]`` becomes one :class:`RelationTerm` carrying the source's label,
definition, EXACT synonyms, obsolescence, ``is_a`` parents, inverses, domain/range and
logical characteristics, copied verbatim. The catalog is a lookup table used to resolve
project predicates by label (:mod:`lcbkg.sources.predicates`); it is not dataset content
and no inference uses it.

Nothing is skipped silently. Typedefs with syntax errors, invalid identifiers, duplicate
identifiers, conflicting single-valued tags, non-boolean characteristic values, axiom
values with extra tokens, or modifiers other than axiom annotations are quarantined.
Axiom annotations (modifier keys that are annotation-property CURIEs, e.g. an editor note
``{IAO:0000116="..."}``, or ``comment``) do not change the axiom; they are counted and not
imported.
``[Term]`` and ``[Instance]`` stanzas (RO ships a few classes) and tags outside
:data:`IMPORTED_TAGS` are counted, not imported. Labels shared by several active
relations are reported as ambiguous, and references to relations missing from the
catalog are counted.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError

from lcbkg.contracts.base import CURIE_PATTERN, SCHEMA_VERSION, SourceRecordRef
from lcbkg.contracts.ontology import RelationTerm
from lcbkg.sources.obo import Stanza, modifier_keys, parse_quoted, parse_text, unescape
from lcbkg.sources.snapshot import SourceConfig
from lcbkg.validate.dataset import Quarantined

ADAPTER_VERSION = "ro-obo/0.1.0"
_CURIE = re.compile(CURIE_PATTERN)
_SINGLE = ("name", "def", "is_obsolete")
_BOOLEANS = {
    "is_obsolete": "obsolete",
    "is_transitive": "transitive",
    "is_symmetric": "symmetric",
    "is_asymmetric": "asymmetric",
    "is_functional": "functional",
}
_REFERENCES = {
    "is_a": "parent_ids",
    "inverse_of": "inverse_ids",
    "domain": "domain_ids",
    "range": "range_ids",
    "replaced_by": "replaced_by",
}
#: Non-CURIE trailing-modifier keys that only annotate an axiom.
ANNOTATION_KEYS = frozenset({"comment"})
IMPORTED_TAGS = frozenset({"id", "name", "def", "synonym", *_BOOLEANS, *_REFERENCES})


class RelationError(ValueError):
    """A typedef-level normalization problem with a stable reason code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass
class RoResult:
    """Relation catalog entries, adapter quarantine and coverage counts."""

    relations: list[RelationTerm] = field(default_factory=list)
    quarantine: list[Quarantined] = field(default_factory=list)
    coverage: dict[str, Any] = field(default_factory=dict)
    #: Labels of quarantined typedefs -> their ids; such labels never resolve.
    quarantined_labels: dict[str, list[str]] = field(default_factory=dict)


def _quarantine(
    stanza: Stanza, code: str, message: str, file_name: str, record_type: str = "relation_term"
) -> Quarantined:
    return Quarantined(
        record_type=record_type,
        record_id=stanza.id,
        location=f"{file_name}:{stanza.line_no}",
        reason_codes=(code,),
        messages=(message[:2000] or code,),
        raw={"kind": stanza.kind, "tags": [[t.tag, t.value] for t in stanza.tags]},
    )


def _single(stanza: Stanza, tag: str) -> str | None:
    values = sorted(set(stanza.values(tag)))
    if len(values) > 1:
        raise RelationError("conflicting_values", f"several different '{tag}' values")
    return values[0] if values else None


def _annotation_only(modifiers: str) -> bool:
    """True if every modifier key is an axiom annotation: an annotation-property CURIE
    (e.g. an editor note) or OBO's plain ``comment``. Qualifiers such as ``all_only`` or
    ``cardinality`` would change the axiom and are not annotations."""
    try:
        keys = modifier_keys(modifiers)
    except ValueError:
        return False
    return bool(keys) and all(k in ANNOTATION_KEYS or _CURIE.match(k) for k in keys)


def _check_modifiers(stanza: Stanza, counts: Counter[str]) -> None:
    """Quarantine meaning-changing modifiers on any imported tag; count annotations."""
    for tv in stanza.tags:
        if tv.modifiers is None or tv.tag not in IMPORTED_TAGS:
            continue
        if not _annotation_only(tv.modifiers):
            raise RelationError(
                "unsupported_axiom_modifier", f"{tv.tag} with modifiers (line {tv.line_no})"
            )
        counts[tv.tag] += 1


def _reference(stanza: Stanza, tag: str) -> list[str]:
    out: list[str] = []
    for tv in (t for t in stanza.tags if t.tag == tag):
        tokens = tv.value.split()
        if len(tokens) != 1 or not _CURIE.match(tokens[0]):
            raise RelationError(
                "malformed_axiom", f"{tag} value is not one CURIE (line {tv.line_no})"
            )
        if tokens[0] not in out:
            out.append(tokens[0])
    return out


def _quoted(value: str, tag: str) -> tuple[str, str]:
    try:
        return parse_quoted(value)
    except ValueError as exc:
        raise RelationError("malformed_quoted_value", f"{tag}: {exc}") from exc


def _boolean(stanza: Stanza, tag: str) -> bool:
    value = _single(stanza, tag)
    if value is None:
        return False
    if value not in ("true", "false"):
        raise RelationError("invalid_boolean", f"{tag} must be 'true' or 'false'")
    return value == "true"


def _build(
    stanza: Stanza, config: SourceConfig, scopes: Counter[str], annotations: Counter[str]
) -> RelationTerm:
    if stanza.errors:
        raise RelationError("obo_syntax_error", "; ".join(stanza.errors))
    relation_id = stanza.id
    if relation_id is None or not _CURIE.match(relation_id):
        raise RelationError("invalid_relation_id", f"typedef id is not a CURIE: {relation_id!r}")
    _check_modifiers(stanza, annotations)
    raw_label = _single(stanza, "name")
    label = unescape(raw_label).strip() if raw_label else None
    if not label:
        raise RelationError("missing_label", "typedef without name")
    raw_def = _single(stanza, "def")
    definition = _quoted(raw_def, "def")[0].strip() if raw_def else None
    synonyms: list[str] = []
    for value in stanza.values("synonym"):
        text, rest = _quoted(value, "synonym")
        scope = rest.split()[0] if rest.split() else "<none>"
        scopes[scope] += 1
        if scope == "EXACT" and text and text not in synonyms and text != label:
            synonyms.append(text)
    fields: dict[str, Any] = {name: _boolean(stanza, tag) for tag, name in _BOOLEANS.items()}
    fields |= {name: tuple(_reference(stanza, tag)) for tag, name in _REFERENCES.items()}
    return RelationTerm(
        schema_version=SCHEMA_VERSION,
        relation_id=relation_id,
        label=label,
        definition=definition or None,
        synonyms=tuple(synonyms),
        source=SourceRecordRef(
            source_name=config.resource,
            source_version=config.release,
            record_id=relation_id,
            raw_record_pointer=f"{config.file_name}:{stanza.line_no}",
        ),
        **fields,
    )


def _error_code(exc: Exception) -> str:
    if isinstance(exc, RelationError):
        return exc.code
    if isinstance(exc, ValidationError):
        return str(exc.errors()[0]["type"])
    return "invalid_record"


def _block_labels(result: RoResult, stanza: Stanza) -> None:
    for name in stanza.values("name"):
        label = unescape(name).strip()
        if label:
            ids = result.quarantined_labels.setdefault(label, [])
            ids.append(stanza.id or f"<line {stanza.line_no}>")


def build_relation_catalog(text: str, config: SourceConfig) -> RoResult:
    """Build the relation catalog from hash-verified RO OBO text (``read_verified_text``)."""
    document = parse_text(text)
    stanzas = list(document.stanzas)
    result = RoResult()
    kinds: Counter[str] = Counter(s.kind for s in stanzas)
    typedefs = [s for s in stanzas if s.kind == "Typedef"]
    for stanza in stanzas:
        if stanza.kind not in ("Term", "Typedef", "Instance") or (
            stanza.kind != "Typedef" and stanza.errors
        ):
            message = "; ".join(stanza.errors) or f"stanza [{stanza.kind}]"
            code = "obo_syntax_error" if stanza.errors else "unsupported_stanza"
            result.quarantine.append(_quarantine(stanza, code, message, config.file_name, "stanza"))
    ids = Counter(s.id for s in typedefs if s.id)
    scopes: Counter[str] = Counter()
    annotations: Counter[str] = Counter()
    tags_seen: Counter[str] = Counter()
    for stanza in typedefs:
        tags_seen.update(t.tag for t in stanza.tags)
        if stanza.id and ids[stanza.id] > 1:
            message = "id used by several typedefs"
            result.quarantine.append(
                _quarantine(stanza, "duplicate_relation_id", message, config.file_name)
            )
            _block_labels(result, stanza)
            continue
        stanza_scopes: Counter[str] = Counter()
        stanza_annotations: Counter[str] = Counter()
        try:
            built = _build(stanza, config, stanza_scopes, stanza_annotations)
        except (RelationError, ValueError) as exc:
            result.quarantine.append(
                _quarantine(stanza, _error_code(exc), str(exc), config.file_name)
            )
            _block_labels(result, stanza)
            continue
        result.relations.append(built)
        scopes.update(stanza_scopes)
        annotations.update(stanza_annotations)
    result.coverage = _coverage(result, document.header_value("data-version"), kinds)
    result.coverage["typedef_tags"] = {
        "imported": {t: n for t, n in sorted(tags_seen.items()) if t in IMPORTED_TAGS},
        "not_imported": {t: n for t, n in sorted(tags_seen.items()) if t not in IMPORTED_TAGS},
    }
    result.coverage["synonym_scopes"] = dict(sorted(scopes.items()))
    result.coverage["axiom_annotations_not_imported"] = dict(sorted(annotations.items()))
    return result


def _coverage(result: RoResult, data_version: str | None, kinds: Counter[str]) -> dict[str, Any]:
    relations = result.relations
    known = {r.relation_id for r in relations}
    labels: dict[str, list[str]] = defaultdict(list)
    for r in relations:
        if not r.obsolete:
            labels[r.label].append(r.relation_id)
    dangling: Counter[str] = Counter()
    for r in relations:
        for name in _REFERENCES.values():
            dangling[name] += sum(1 for ref in getattr(r, name) if ref not in known)
    return {
        "adapter_version": ADAPTER_VERSION,
        "data_version": data_version,
        "stanzas": dict(sorted(kinds.items())),
        "typedefs": {
            "input": kinds["Typedef"],
            "accepted": len(relations),
            "quarantined": sum(1 for q in result.quarantine if q.record_type == "relation_term"),
            "obsolete": sum(1 for r in relations if r.obsolete),
        },
        "id_prefixes": dict(
            sorted(Counter(r.relation_id.split(":")[0] for r in relations).items())
        ),
        "characteristics": {
            name: sum(1 for r in relations if getattr(r, name))
            for name in ("transitive", "symmetric", "asymmetric", "functional")
        },
        "references_outside_catalog": dict(sorted(dangling.items())),
        "ambiguous_labels": {k: sorted(v) for k, v in sorted(labels.items()) if len(v) > 1},
        "not_imported_stanzas": {k: n for k, n in sorted(kinds.items()) if k != "Typedef"},
        "note": "Relation characteristics are copied verbatim and not used for inference.",
    }


class ResolutionError(ValueError):
    """A label could not be resolved to exactly one active relation."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class RelationCatalog:
    """Label and identifier lookup over accepted :class:`RelationTerm` entries."""

    def __init__(
        self, relations: list[RelationTerm], quarantined_labels: dict[str, list[str]] | None = None
    ) -> None:
        self._blocked = dict(quarantined_labels or {})
        self._by_id = {r.relation_id: r for r in relations}
        if len(self._by_id) != len(relations):
            raise ValueError("duplicate relation_id in catalog")
        self._by_label: dict[str, list[RelationTerm]] = defaultdict(list)
        for r in relations:
            self._by_label[r.label].append(r)

    def get(self, relation_id: str) -> RelationTerm | None:
        """Relation by identifier."""
        return self._by_id.get(relation_id)

    def by_label(self, label: str) -> RelationTerm:
        """The single active relation whose label is exactly ``label`` (case-sensitive).

        Synonyms are never used for resolution. A label also carried by a quarantined
        typedef never resolves, since the clash cannot be judged.

        Raises:
            ResolutionError: ``label_in_quarantined_typedef``, ``unknown_label``,
                ``obsolete_relation`` or ``ambiguous_label``.
        """
        if label in self._blocked:
            ids = ", ".join(sorted(self._blocked[label]))
            raise ResolutionError(
                "label_in_quarantined_typedef", f"label {label!r} is used by quarantined {ids}"
            )
        matches = self._by_label.get(label, [])
        active = [r for r in matches if not r.obsolete]
        if not matches:
            raise ResolutionError("unknown_label", f"no relation labelled {label!r}")
        if not active:
            raise ResolutionError("obsolete_relation", f"relation {label!r} is obsolete")
        if len(active) > 1:
            ids = ", ".join(sorted(r.relation_id for r in active))
            raise ResolutionError("ambiguous_label", f"label {label!r} matches {ids}")
        return active[0]

    def ancestors(self, relation_id: str) -> set[str]:
        """Transitive ``is_a`` ancestors present in the catalog (cycle-safe)."""
        seen: set[str] = set()
        stack = list(self._by_id[relation_id].parent_ids) if relation_id in self._by_id else []
        while stack:
            current = stack.pop()
            if current in seen:
                continue
            seen.add(current)
            parent = self._by_id.get(current)
            if parent is not None:
                stack.extend(parent.parent_ids)
        seen.discard(relation_id)
        return seen

    def __len__(self) -> int:
        return len(self._by_id)
