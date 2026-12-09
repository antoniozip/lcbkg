"""Scientific checks over the synthetic v0.1 fixture set (S0-03).

These are dataset-level invariants that single-record validation cannot see. Their logic
moves into ``lcbkg.validate`` in S1-01; the fixtures then become its regression inputs.
"""

from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from lcbkg.contracts import (
    RECORD_TYPES,
    Assertion,
    Entity,
    Evidence,
    MappingRecord,
    ModelAssumption,
    ReactionEvent,
    SourceManifest,
)
from lcbkg.contracts.io import RecordError, read_jsonl
from lcbkg.contracts.vocab import (
    EntityType,
    EpistemicStatus,
    ExtractionMethod,
    MappingRelation,
    OntologicalLevel,
    ParticipantRole,
)

pytestmark = pytest.mark.scientific

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "synthetic_v0_1"
CONTEXT_PLACEHOLDERS = {"NCBITaxon:9606", "NCBITaxon:10116", "GO:0005829", "GO:0005576"}
HUMAN, RAT = "NCBITaxon:9606", "NCBITaxon:10116"


@pytest.fixture(scope="module")
def ds() -> dict[str, Any]:
    entities = read_jsonl(FIXTURES / "entities.jsonl", Entity)
    return {
        "entities": {e.entity_id: e for e in entities},
        "evidence": {e.evidence_id: e for e in read_jsonl(FIXTURES / "evidence.jsonl", Evidence)},
        "assertions": {
            a.assertion_id: a for a in read_jsonl(FIXTURES / "assertions.jsonl", Assertion)
        },
        "reactions": {
            r.event_id: r for r in read_jsonl(FIXTURES / "reactions.jsonl", ReactionEvent)
        },
        "mappings": read_jsonl(FIXTURES / "mappings.jsonl", MappingRecord),
        "assumptions": read_jsonl(FIXTURES / "assumptions.jsonl", ModelAssumption),
        "manifests": read_jsonl(FIXTURES / "manifests.jsonl", SourceManifest),
    }


def _all_ids(record: Any) -> list[str]:
    found: list[str] = []

    def walk(value: Any) -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                if key.endswith(("_id", "_ids")) and key != "record_id":
                    found.extend(item if isinstance(item, list) else [item] if item else [])
                else:
                    walk(item)
        elif isinstance(value, list):
            for item in value:
                walk(item)

    walk(record.model_dump(mode="json"))
    return found


# --- provenance tagging -------------------------------------------------------


def test_every_identifier_is_synthetic_or_a_context_placeholder(ds: dict[str, Any]) -> None:
    records = [
        *ds["entities"].values(),
        *ds["evidence"].values(),
        *ds["assertions"].values(),
        *ds["reactions"].values(),
        *ds["mappings"],
        *ds["assumptions"],
    ]
    bad = {
        i
        for r in records
        for i in _all_ids(r)
        if not i.startswith("example:") and i not in CONTEXT_PLACEHOLDERS
    }
    assert bad == set()


def test_all_evidence_is_tagged_synthetic(ds: dict[str, Any]) -> None:
    for ev in ds["evidence"].values():
        assert ev.extraction_method is ExtractionMethod.SYNTHETIC_FIXTURE
        assert ev.source.source_name == "synthetic"
        assert ev.publication_ids == ()  # no invented citations


def test_manifest_hashes_match_files(ds: dict[str, Any]) -> None:
    (manifest,) = ds["manifests"]
    assert manifest.release is None
    for entry in manifest.files:
        data = (FIXTURES / entry.path).read_bytes()
        actual = hashlib.sha256(data).hexdigest()
        assert (actual, len(data)) == (entry.sha256, entry.size_bytes), (
            f"{entry.path}: update manifests.jsonl to sha256={actual} size={len(data)}"
        )


# --- referential integrity ----------------------------------------------------


def test_assertion_references_resolve(ds: dict[str, Any]) -> None:
    nodes = set(ds["entities"]) | set(ds["reactions"])
    for a in ds["assertions"].values():
        assert a.subject_id in nodes and a.object_id in nodes, a.assertion_id
        assert set(a.evidence_ids) <= set(ds["evidence"]), a.assertion_id
        if a.inference:
            assert set(a.inference.premise_ids) <= set(ds["assertions"]), a.assertion_id
        for value in a.context.model_dump().values():
            assert value is None or value in nodes | CONTEXT_PLACEHOLDERS


def test_event_references_resolve(ds: dict[str, Any]) -> None:
    for r in ds["reactions"].values():
        assert {p.entity_id for p in r.participants} <= set(ds["entities"]), r.event_id
        assert set(r.evidence_ids) <= set(ds["evidence"]), r.event_id


def test_assumption_support_resolves(ds: dict[str, Any]) -> None:
    for asm in ds["assumptions"]:
        assert set(asm.supporting_assertion_ids) <= set(ds["assertions"])


def test_every_evidence_record_is_used(ds: dict[str, Any]) -> None:
    used = {e for a in ds["assertions"].values() for e in a.evidence_ids}
    used |= {e for r in ds["reactions"].values() for e in r.evidence_ids}
    assert used == set(ds["evidence"])


# --- identity -----------------------------------------------------------------


def test_same_label_never_implies_same_identity(ds: dict[str, Any]) -> None:
    by_label: dict[str, list[Entity]] = defaultdict(list)
    for e in ds["entities"].values():
        by_label[e.label or ""].append(e)
    kin1 = by_label["KIN1"]
    assert {(e.entity_type, e.taxon_id) for e in kin1} == {
        (EntityType.GENE, HUMAN),
        (EntityType.PROTEIN, HUMAN),
        (EntityType.PROTEIN, RAT),
    }
    assert len({e.entity_id for e in kin1}) == 3


def test_encodes_links_gene_to_protein_of_same_taxon(ds: dict[str, Any]) -> None:
    encodes = [a for a in ds["assertions"].values() if a.predicate_id == "example:encodes"]
    assert encodes
    for a in encodes:
        gene, protein = ds["entities"][a.subject_id], ds["entities"][a.object_id]
        assert (gene.entity_type, protein.entity_type) == (EntityType.GENE, EntityType.PROTEIN)
        assert gene.taxon_id == protein.taxon_id == a.context.taxon_id


def test_no_cross_species_exact_mapping(ds: dict[str, Any]) -> None:
    for m in ds["mappings"]:
        if m.relation is MappingRelation.EXACT and m.object_id in ds["entities"]:
            assert ds["entities"][m.subject_id].taxon_id == ds["entities"][m.object_id].taxon_id
    rat = [m for m in ds["mappings"] if m.subject_id == "example:protein-kin1-rat"]
    assert [m.relation for m in rat] == [MappingRelation.UNRESOLVED]


def test_instance_is_distinguished_from_class(ds: dict[str, Any]) -> None:
    levels = {e.entity_id: e.ontological_level for e in ds["entities"].values()}
    assert levels["example:recorded-cell-001"] is OntologicalLevel.INSTANCE
    assert levels["example:protein-kin1"] is OntologicalLevel.CLASS


# --- claims -------------------------------------------------------------------


def test_inhibition_negation_and_association_are_distinct(ds: dict[str, Any]) -> None:
    a = ds["assertions"]
    inhibition, negated, association = a["example:as-003"], a["example:as-005"], a["example:as-004"]
    assert (inhibition.qualifiers.sign, inhibition.qualifiers.negated) == (-1, False)
    assert (negated.qualifiers.sign, negated.qualifiers.negated) == (None, True)
    assert association.predicate_id == "example:associated_with"
    assert association.qualifiers.sign is None
    assert association.qualifiers.directness.value == "unknown"


def test_unknown_context_stays_unknown(ds: dict[str, Any]) -> None:
    ctx = ds["assertions"]["example:as-006"].context
    assert all(v is None for v in ctx.model_dump().values())


def test_context_dependent_conflict_is_preserved(ds: dict[str, Any]) -> None:
    triple = ("example:activity-kin1", "process-output")
    claims = [
        a
        for a in ds["assertions"].values()
        if a.subject_id == triple[0] and a.object_id.endswith(triple[1])
    ]
    assert {a.qualifiers.sign for a in claims} == {-1, 1}
    assert len({a.context for a in claims}) == len(claims)  # differing contexts, kept apart


def test_inferred_claim_is_traceable(ds: dict[str, Any]) -> None:
    inferred = [
        a
        for a in ds["assertions"].values()
        if a.qualifiers.epistemic_status is EpistemicStatus.INFERRED
    ]
    assert inferred
    for a in inferred:
        assert a.inference and a.evidence_ids == ()
        premises = [ds["assertions"][p] for p in a.inference.premise_ids]
        assert all(
            p.qualifiers.epistemic_status is not EpistemicStatus.HYPOTHESIS for p in premises
        )


# --- reactions ----------------------------------------------------------------


def test_balanced_reaction_coefficients(ds: dict[str, Any]) -> None:
    rx = ds["reactions"]["example:rx-001"]
    stoich = {(p.entity_id, p.role): p.stoichiometry for p in rx.participants}
    assert stoich[("example:chem-c", ParticipantRole.PRODUCT)] == 2
    assert stoich[("example:protein-enzyme1", ParticipantRole.CATALYST)] is None


def test_transport_preserves_both_compartments(ds: dict[str, Any]) -> None:
    rx = ds["reactions"]["example:rx-002"]
    by_role = {p.role: p for p in rx.participants if p.entity_id == "example:ion-x"}
    assert by_role[ParticipantRole.REACTANT].compartment_id == "GO:0005576"
    assert by_role[ParticipantRole.PRODUCT].compartment_id == "GO:0005829"


def test_incomplete_reaction_is_flagged_not_completed(ds: dict[str, Any]) -> None:
    rx = ds["reactions"]["example:rx-003"]
    assert rx.balance_status.value == "unknown"
    assert all(p.stoichiometry is None for p in rx.participants)


# --- negative controls ----------------------------------------------------------


def _invalid_cases() -> list[dict[str, Any]]:
    lines = (FIXTURES / "invalid_cases.jsonl").read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines]


@pytest.mark.parametrize("case", _invalid_cases(), ids=lambda c: c["case_id"])
def test_invalid_case_is_rejected(case: dict[str, Any]) -> None:
    model = RECORD_TYPES[case["record_type"]]
    with pytest.raises(ValidationError) as exc:
        model.model_validate(case["record"])
    assert case["expected_error"] in str(exc.value)
    assert case["reason_code"] in {e["type"] for e in exc.value.errors()}


def test_invalid_case_ids_are_unique() -> None:
    ids = [c["case_id"] for c in _invalid_cases()]
    assert len(ids) == len(set(ids))


def test_reader_reports_line_number(tmp_path: Path) -> None:
    good = (FIXTURES / "entities.jsonl").read_text(encoding="utf-8").splitlines()[0]
    path = tmp_path / "bad.jsonl"
    path.write_text(f"{good}\n{{not json}}\n", encoding="utf-8")
    with pytest.raises(RecordError, match=r"bad\.jsonl:2: invalid JSON"):
        read_jsonl(path, Entity)
    path.write_text(f"{good}\n\n", encoding="utf-8")
    with pytest.raises(RecordError, match="blank line"):
        read_jsonl(path, Entity)
