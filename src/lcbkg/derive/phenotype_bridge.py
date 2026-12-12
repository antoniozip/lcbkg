"""Inferred bridge claims from SIGNOR phenotypes to GO processes (S2-02f, ADR 0011).

Rule ``lcbkg:rule-signor-phenotype-go-exact``: for a SIGNOR assertion whose object is a
phenotype mapped **exactly** to a GO biological process (agent-drafted, unreviewed
mapping table, :mod:`lcbkg.derive.phenotype_map`), derive one assertion

    subject  --acts upstream of or within (RO:0002264), sign of the premise-->  GO process

with ``object_variable = process_rate``, directness unknown, the premise's context and
evidence, ``epistemic_status = inferred`` and the premise as the only inference premise.
The mapping row behind it is the table row for the premise's object (stored as mapping
records, ``mapping_version`` = the table's SHA-256).

Premises are skipped, counted by reason, when the phenotype is unmapped or not ``exact``,
its row is ``flagged`` by the curator (S2-02g),
the premise is not curated/observed, negated or unsigned, its subject's entity type is
unknown (``subject_type_unknown``: proteins are typed by the UniProt identity datasets,
which must be passed as ``identity``), or its subject is outside the bridge predicate's
domain (e.g. a phenotype or a process). SIGNOR's own claims are never
changed; strict queries see bridge claims only with ``include_inferred``.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from lcbkg import __version__
from lcbkg.contracts import Assertion, Context, Entity, MappingRecord, Qualifiers
from lcbkg.contracts.base import SCHEMA_VERSION, InferenceRecord
from lcbkg.contracts.predicate import PredicateDefinition, PredicateRegistry
from lcbkg.contracts.vocab import (
    Directness,
    EntityType,
    EpistemicStatus,
    MappingMethod,
    MappingRelation,
    VariableKind,
)
from lcbkg.derive.phenotype_map import MapRow, PhenotypeMap
from lcbkg.normalize.ids import with_minted_id
from lcbkg.validate.dataset import Dataset

RULE_ID = "lcbkg:rule-signor-phenotype-go-exact"
BRIDGE_LABEL = "acts upstream of or within"
_CURATED = frozenset({EpistemicStatus.IMPORTED_CURATED, EpistemicStatus.OBSERVED})
_RELATIONS = {
    "exact": MappingRelation.EXACT,
    "close": MappingRelation.CLOSE,
    "broad": MappingRelation.BROAD,
    "narrow": MappingRelation.NARROW,
    "none": MappingRelation.UNRESOLVED,
}
_ZERO = "0" * 32


@dataclass
class BridgeResult:
    """Derived assertions, mapping records and coverage."""

    assertions: list[Assertion] = field(default_factory=list)
    mappings: list[MappingRecord] = field(default_factory=list)
    coverage: dict[str, Any] = field(default_factory=dict)


def _bridge(predicates: PredicateRegistry) -> PredicateDefinition:
    matches = [d for d in predicates if d.label == BRIDGE_LABEL]
    if len(matches) != 1:
        raise ValueError(f"predicate registry must define {BRIDGE_LABEL!r} exactly once")
    return matches[0]


def _status(row: MapRow) -> str:
    """Justification prefix stating the row's review state (S2-02g)."""
    if row.review == "flagged":
        return f"agent-proposed, flagged by curator {row.review_date}: {row.review_note}"
    if row.review in {"accepted", "revised"}:
        return f"agent-proposed, curator-reviewed {row.review_date}"
    return "agent-proposed, unreviewed"


def _mapping(row: MapRow, version: str) -> MappingRecord:
    parts: tuple[str, ...] = ("evidence: " + ";".join(row.evidence), row.note)
    if row.review in {"accepted", "revised"}:
        parts += (row.review_note,)
    detail = "; ".join(p for p in parts if p)
    return with_minted_id(
        MappingRecord(
            schema_version=SCHEMA_VERSION,
            mapping_id=f"lcbkg:m-{_ZERO}",
            subject_id=row.subject,
            relation=_RELATIONS[row.relation],
            object_id=row.go_id,
            method=MappingMethod.MANUAL_CURATION,
            mapping_version=version,
            justification=f"{_status(row)}; {detail}",
        )
    )


def _derived(premise: Assertion, target: str, predicate_id: str) -> Assertion:
    return with_minted_id(
        Assertion(
            schema_version=SCHEMA_VERSION,
            assertion_id=f"lcbkg:a-{_ZERO}",
            subject_id=premise.subject_id,
            predicate_id=predicate_id,
            object_id=target,
            context=Context.model_validate(premise.context.model_dump()),
            qualifiers=Qualifiers(
                sign=premise.qualifiers.sign,
                directness=Directness.UNKNOWN,
                epistemic_status=EpistemicStatus.INFERRED,
                object_variable=VariableKind.PROCESS_RATE,
            ),
            evidence_ids=premise.evidence_ids,
            inference=InferenceRecord(rule_id=RULE_ID, premise_ids=(premise.assertion_id,)),
        )
    )


def _skip_reason(
    premise: Assertion,
    rows: dict[str, MapRow],
    types: dict[str, EntityType],
    domain: set[EntityType],
) -> str | None:
    row = rows.get(premise.object_id)
    if row is None:
        return "not_mapped"
    if row.relation != "exact":
        return "not_exact"
    if row.review == "flagged":
        return "flagged"
    return _premise_reason(premise, types, domain)


def _premise_reason(
    premise: Assertion, types: dict[str, EntityType], domain: set[EntityType]
) -> str | None:
    """Why the premise itself cannot be bridged, whatever its mapping row says."""
    if premise.qualifiers.epistemic_status not in _CURATED:
        return "not_curated"
    if premise.qualifiers.negated:
        return "negated"
    if premise.qualifiers.sign is None:
        return "unsigned"
    subject_type = types.get(premise.subject_id)
    if subject_type is None:
        return "subject_type_unknown"
    if subject_type not in domain:
        return "subject_outside_domain"
    return None


def _snapshots(dataset: Dataset) -> list[str]:
    return sorted(
        f"{m.resource}@{m.snapshot_id}"  # type: ignore[attr-defined]
        for m in dataset.of("source_manifest")
    )


def _types(signor: Dataset, go: Dataset, identity: Sequence[Dataset]) -> dict[str, EntityType]:
    return {
        e.entity_id: e.entity_type
        for ds in (signor, go, *identity)
        for e in ds.of("entity")
        if isinstance(e, Entity)
    }


def _premises(signor: Dataset, types: dict[str, EntityType]) -> list[Assertion]:
    return sorted(
        (
            a
            for a in signor.of("assertion")
            if isinstance(a, Assertion) and types.get(a.object_id) is EntityType.PHENOTYPE
        ),
        key=lambda a: a.assertion_id,
    )


def impact_counts(
    signor: Dataset,
    go: Dataset,
    table: PhenotypeMap,
    predicates: PredicateRegistry,
    identity: Sequence[Dataset] = (),
) -> dict[str, tuple[int, int]]:
    """Per table row's phenotype: (premises that would derive if the row were an unflagged
    exact mapping, all SIGNOR assertions into the phenotype). Used to rank review effort.
    """
    domain = set(_bridge(predicates).domain_types)
    types = _types(signor, go, identity)
    eligible: Counter[str] = Counter()
    total: Counter[str] = Counter()
    for premise in _premises(signor, types):
        total[premise.object_id] += 1
        if _premise_reason(premise, types, domain) is None:
            eligible[premise.object_id] += 1
    return {r.subject: (eligible[r.subject], total[r.subject]) for r in table.rows}


def derive_phenotype_bridge(
    signor: Dataset,
    go: Dataset,
    table: PhenotypeMap,
    predicates: PredicateRegistry,
    identity: Sequence[Dataset] = (),
) -> BridgeResult:
    """Apply the rule to every SIGNOR assertion into a phenotype.

    ``identity`` are the datasets that type SIGNOR's protein identifiers (the UniProt
    datasets SIGNOR was normalized against); without them protein subjects are counted as
    ``subject_type_unknown`` and derive nothing.

    Raises:
        ValueError: if the predicate registry lacks the bridge predicate.
    """
    bridge = _bridge(predicates)
    domain = set(bridge.domain_types)
    types = _types(signor, go, identity)
    rows = {r.subject: r for r in table.rows}
    targets = table.exact_targets()
    out = BridgeResult(mappings=[_mapping(r, table.sha256) for r in table.rows])
    skipped: Counter[str] = Counter()
    premises = _premises(signor, types)
    for premise in premises:
        reason = _skip_reason(premise, rows, types, domain)
        if reason is not None:
            skipped[reason] += 1
            continue
        out.assertions.append(_derived(premise, targets[premise.object_id], bridge.predicate_id))
    out.assertions.sort(key=lambda a: a.assertion_id)
    out.mappings.sort(key=lambda m: m.mapping_id)
    out.coverage = {
        "note": "Agent-drafted mapping table, each row with its curator review state "
        "(ADR 0011 decision 6, S2-02g); flagged rows derive nothing; bridge assertions are "
        "inferred and enter strict projections only with include_inferred.",
        "rule_id": RULE_ID,
        "code_version": __version__,
        "inputs": {
            "signor": _snapshots(signor),
            "go": _snapshots(go),
            "identity": sorted(s for ds in identity for s in _snapshots(ds)),
        },
        "mapping_table_sha256": table.sha256,
        "rows_by_relation": dict(sorted(Counter(r.relation for r in table.rows).items())),
        "rows_by_review": dict(sorted(Counter(r.review for r in table.rows).items())),
        "premises": len(premises),
        "derived": len(out.assertions),
        "skipped": dict(sorted(skipped.items())),
    }
    return out
