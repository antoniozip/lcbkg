"""Cross-record validation with quarantine to a fixpoint (gate G1).

Checks, each with a stable reason code:

* ``unknown_prefix`` / ``noncanonical_prefix`` / ``local_id_pattern_mismatch`` /
  ``prefix_not_releasable``: CURIE checks against the prefix registry.
* ``duplicate_id``: an identifier used by more than one record, including records already
  quarantined by per-record validation (all copies quarantined).
* ``minted_id_mismatch``: an ``lcbkg:`` identifier that is not the content-derived one;
  ``minted_prefix_on_unminted_type``: an ``lcbkg:`` identifier on an entity.
* ``premise_cycle``: inferred records whose premises (transitively) include themselves.
* ``dangling_reference``: a required reference to a missing or quarantined record
  (assertion subject/object, evidence, premises, participants, mapping subject,
  assumption support). Re-evaluated until no further record is quarantined.
* ``cross_species_exact_mapping``: an exact mapping between entities of different taxa.
* ``secondary_id_shared`` / ``secondary_id_is_primary``: a ``source_secondary_id``
  mapping whose object is claimed as secondary by several subjects (e.g. an accession
  demerged into entries of different species, possibly from different source files), or
  is itself a loaded entity. All claims are quarantined: such a lookup is ambiguous.
* ``synthetic_in_release``: synthetic fixture evidence in release mode.

Context identifiers (taxon, cell type, compartment, tissue, state, intervention) and
mapping objects are external references: they are checked for
prefix validity only, and missing entity records are reported as warnings.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field

from pydantic import BaseModel

from lcbkg.contracts import (
    Assertion,
    Entity,
    Evidence,
    MappingRecord,
    ModelAssumption,
    OntologyRelation,
    ReactionEvent,
)
from lcbkg.contracts.introspect import iter_curies
from lcbkg.contracts.vocab import ExtractionMethod, MappingMethod, MappingRelation
from lcbkg.normalize.ids import KINDS, is_minted, mint_id
from lcbkg.validate.dataset import Dataset, LoadedRecord, Quarantined
from lcbkg.validate.prefixes import PrefixRegistry


@dataclass(frozen=True)
class ValidationPolicy:
    """Validation mode. Release mode forbids non-releasable prefixes and synthetic data."""

    release: bool = False


@dataclass
class ValidationReport:
    """Accepted records, quarantine and summary counts."""

    accepted: Dataset
    quarantined: list[Quarantined]
    warnings: list[str] = field(default_factory=list)

    def summary(self) -> dict[str, object]:
        """JSON-serializable summary with numerators and denominators per type."""
        by_type: dict[str, dict[str, int]] = {}
        for rtype, items in self.accepted.records.items():
            q = sum(1 for item in self.quarantined if item.record_type == rtype)
            by_type[rtype] = {"input": len(items) + q, "accepted": len(items), "quarantined": q}
        reasons = Counter(code for item in self.quarantined for code in item.reason_codes)
        return {
            "records": by_type,
            "accepted_total": self.accepted.count(),
            "quarantined_total": len(self.quarantined),
            "reason_codes": dict(sorted(reasons.items())),
            "warnings_total": len(self.warnings),
        }


def _quarantine(item: LoadedRecord, codes: list[str], messages: list[str]) -> Quarantined:
    return Quarantined(
        record_type=item.record_type,
        record_id=item.record_id,
        location=item.location,
        reason_codes=tuple(sorted(set(codes))),
        messages=tuple(dict.fromkeys(messages)),  # e.g. one entity referenced twice
        raw=item.record.model_dump(mode="json"),
    )


def _record_issues(
    item: LoadedRecord, registry: PrefixRegistry, policy: ValidationPolicy
) -> list[tuple[str, str]]:
    issues: list[tuple[str, str]] = []
    for path, curie in iter_curies(item.record):
        problem = registry.check(curie, release=policy.release)
        if problem:
            issues.append((problem.code, f"{path}: {problem.message}"))
    rid = item.record_id
    if rid and is_minted(rid):
        if item.record_type not in KINDS:
            msg = f"'{item.record_type}' records keep upstream ids; {rid} is a minted id"
            issues.append(("minted_prefix_on_unminted_type", msg))
        elif mint_id(item.record) != rid:
            issues.append(("minted_id_mismatch", f"{rid} != {mint_id(item.record)}"))
    record = item.record
    if (
        policy.release
        and isinstance(record, Evidence)
        and (
            record.extraction_method is ExtractionMethod.SYNTHETIC_FIXTURE
            or record.source.source_name == "synthetic"
        )
    ):
        issues.append(("synthetic_in_release", "synthetic evidence is not releasable"))
    return issues


def _required_refs(record: BaseModel) -> list[tuple[str, str, frozenset[str]]]:
    """``(field, target_id, allowed_target_types)`` for every required reference."""
    nodes = frozenset({"entity", "reaction_event"})
    refs: list[tuple[str, str, frozenset[str]]] = []
    if isinstance(record, Assertion):
        refs += [("subject_id", record.subject_id, nodes), ("object_id", record.object_id, nodes)]
    if isinstance(record, Assertion | ReactionEvent):
        refs += [("evidence_ids", e, frozenset({"evidence"})) for e in record.evidence_ids]
        if record.inference:
            premise_types = frozenset({"assertion", "reaction_event"})
            refs += [("premise_ids", p, premise_types) for p in record.inference.premise_ids]
    if isinstance(record, ReactionEvent):
        entity = frozenset({"entity"})
        refs += [("participants", p.entity_id, entity) for p in record.participants]
    if isinstance(record, MappingRecord):
        refs.append(("subject_id", record.subject_id, frozenset({"entity"})))
    if isinstance(record, OntologyRelation):
        entity = frozenset({"entity"})
        refs += [("subject_id", record.subject_id, entity), ("object_id", record.object_id, entity)]
    if isinstance(record, ModelAssumption):
        assertion = frozenset({"assertion"})
        refs += [
            ("supporting_assertion_ids", a, assertion) for a in record.supporting_assertion_ids
        ]
    return refs


def _premise_cycle_members(items: list[LoadedRecord]) -> list[LoadedRecord]:
    """Records whose inference premises lead back to themselves (any cycle length)."""
    by_id = {item.record_id: item for item in items if item.record_id}
    edges: dict[str, list[str]] = {}
    for rid, item in by_id.items():
        inference = getattr(item.record, "inference", None)
        if inference is not None:
            edges[rid] = [p for p in inference.premise_ids if p in by_id]
    in_cycle: set[str] = set()
    for start in edges:
        stack, seen = list(edges[start]), set()
        while stack:
            node = stack.pop()
            if node == start:
                in_cycle.add(start)
                break
            if node not in seen:
                seen.add(node)
                stack.extend(edges.get(node, []))
    return [by_id[rid] for rid in sorted(in_cycle)]


def _cross_species(record: MappingRecord, entities: dict[str, Entity]) -> str | None:
    if record.relation is not MappingRelation.EXACT or record.object_id not in entities:
        return None
    subject = entities.get(record.subject_id)
    obj = entities[record.object_id]
    if subject and subject.taxon_id and obj.taxon_id and subject.taxon_id != obj.taxon_id:
        return f"{subject.taxon_id} vs {obj.taxon_id}"
    return None


def validate_dataset(
    dataset: Dataset,
    registry: PrefixRegistry,
    policy: ValidationPolicy | None = None,
    prior_quarantine: list[Quarantined] | None = None,
) -> ValidationReport:
    """Run cross-record checks and return accepted records plus quarantine."""
    policy = policy or ValidationPolicy()
    quarantined = list(prior_quarantine or [])
    items = [item for group in dataset.records.values() for item in group]
    rejected: dict[int, tuple[list[str], list[str]]] = defaultdict(lambda: ([], []))

    def reject(item: LoadedRecord, code: str, message: str) -> None:
        codes, messages = rejected[id(item)]
        codes.append(code)
        messages.append(message)

    for item in items:
        for code, message in _record_issues(item, registry, policy):
            reject(item, code, message)

    owners: dict[str, list[LoadedRecord]] = defaultdict(list)
    for item in items:
        if item.record_id:
            owners[item.record_id].append(item)
    # Records that failed per-record validation still claim their identifier.
    prior_ids = Counter(q.record_id for q in quarantined if q.record_id)
    for index, q in enumerate(quarantined):
        if q.record_id and len(owners.get(q.record_id, [])) + prior_ids[q.record_id] > 1:
            dup_codes = tuple(sorted({*q.reason_codes, "duplicate_id"}))
            quarantined[index] = q.model_copy(update={"reason_codes": dup_codes})
    for rid, group in owners.items():
        total = len(group) + prior_ids.get(rid, 0)
        if total > 1:
            for item in group:
                reject(item, "duplicate_id", f"{rid} used by {total} records")

    for item in _premise_cycle_members(items):
        reject(item, "premise_cycle", "inference premises form a cycle")

    entities = {
        item.record_id: item.record
        for item in dataset.records["entity"]
        if item.record_id and isinstance(item.record, Entity)
    }
    secondary_claims: dict[str, list[LoadedRecord]] = defaultdict(list)
    for item in dataset.records["mapping"]:
        assert isinstance(item.record, MappingRecord)
        mismatch = _cross_species(item.record, entities)
        if mismatch:
            reject(item, "cross_species_exact_mapping", mismatch)
        if item.record.method is MappingMethod.SOURCE_SECONDARY_ID and item.record.object_id:
            secondary_claims[item.record.object_id].append(item)
    for secondary, claims in secondary_claims.items():
        subjects = sorted(
            {c.record.subject_id for c in claims if isinstance(c.record, MappingRecord)}
        )
        if secondary in entities:
            for item in claims:
                reject(item, "secondary_id_is_primary", f"{secondary} is a loaded entity")
        elif len(subjects) > 1:
            for item in claims:
                reject(item, "secondary_id_shared", f"{secondary} claimed by {subjects}")

    changed = True
    while changed:  # fixpoint: references to quarantined records also fail
        changed = False
        alive = {
            item.record_id: item.record_type
            for item in items
            if item.record_id and id(item) not in rejected
        }
        for item in items:
            if id(item) in rejected:
                continue
            for field_name, target, allowed in _required_refs(item.record):
                if alive.get(target) not in allowed:
                    reject(item, "dangling_reference", f"{field_name}: {target} unresolved")
                    changed = True

    accepted = Dataset()
    for item in items:
        if id(item) in rejected:
            codes, messages = rejected[id(item)]
            quarantined.append(_quarantine(item, codes, messages))
        else:
            accepted.records[item.record_type].append(item)

    warnings = _context_warnings(accepted, set(entities))
    return ValidationReport(accepted=accepted, quarantined=quarantined, warnings=warnings)


#: Fields holding external context references (checked for prefix only; see module doc).
CONTEXT_FIELDS = frozenset(
    {
        "taxon_id",
        "cell_type_id",
        "compartment_id",
        "tissue_id",
        "biological_state_id",
        "intervention_id",
    }
)


def _context_warnings(dataset: Dataset, entity_ids: set[str]) -> list[str]:
    warnings: set[str] = set()
    for group in dataset.records.values():
        for item in group:
            for path, curie in iter_curies(item.record):
                leaf = path.rsplit(".", 1)[-1]
                if leaf in CONTEXT_FIELDS and curie not in entity_ids:
                    warnings.add(f"context reference without entity record: {curie}")
    return sorted(warnings)
