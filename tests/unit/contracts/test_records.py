"""Evidence, reaction, mapping, manifest and assumption contract tests."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from lcbkg.contracts import (
    Evidence,
    MappingRecord,
    ModelAssumption,
    ReactionEvent,
    SourceManifest,
)

# --- evidence ---------------------------------------------------------------


def test_valid_evidence(evidence_data: dict[str, Any]) -> None:
    evidence = Evidence.model_validate(evidence_data)
    assert evidence.publication_ids == ()  # absent publication metadata stays empty


def test_evidence_requires_source_version(evidence_data: dict[str, Any]) -> None:
    source = {**evidence_data["source"], "source_version": ""}
    with pytest.raises(ValidationError):
        Evidence.model_validate({**evidence_data, "source": source})


@pytest.mark.parametrize("method", ["llm_extraction", "model_prediction"])
def test_machine_evidence_cannot_be_source_curated(
    evidence_data: dict[str, Any], method: str
) -> None:
    data = {**evidence_data, "extraction_method": method, "review_status": "source_curated"}
    with pytest.raises(ValidationError, match="cannot be marked source_curated"):
        Evidence.model_validate(data)


def test_measurement_with_interval(evidence_data: dict[str, Any]) -> None:
    measurement = {
        "quantity": "concentration",
        "value": 1.5,
        "unit": "mmol/L",
        "uncertainty": {"kind": "confidence_interval_95", "lower": 1.0, "upper": 2.0},
    }
    evidence = Evidence.model_validate({**evidence_data, "measurements": [measurement]})
    assert evidence.measurements[0].unit == "mmol/L"


@pytest.mark.parametrize(
    "uncertainty",
    [
        {"kind": "range", "lower": 1.0},
        {"kind": "range", "lower": 2.0, "upper": 1.0},
        {"kind": "standard_deviation"},
    ],
)
def test_malformed_uncertainty_rejected(
    evidence_data: dict[str, Any], uncertainty: dict[str, Any]
) -> None:
    measurement = {"quantity": "x", "value": 1.0, "uncertainty": uncertainty}
    with pytest.raises(ValidationError):
        Evidence.model_validate({**evidence_data, "measurements": [measurement]})


# --- reactions --------------------------------------------------------------


def test_valid_reaction(reaction_data: dict[str, Any]) -> None:
    event = ReactionEvent.model_validate(reaction_data)
    assert [p.stoichiometry for p in event.participants] == [1, 2, None]


@pytest.mark.scientific
def test_balanced_requires_all_coefficients(reaction_data: dict[str, Any]) -> None:
    participants = [dict(p) for p in reaction_data["participants"]]
    participants[1]["stoichiometry"] = None
    data = {**reaction_data, "participants": participants, "balance_status": "balanced"}
    with pytest.raises(ValidationError, match="coefficients known"):
        ReactionEvent.model_validate(data)


@pytest.mark.scientific
def test_unknown_coefficient_allowed_when_balance_unknown(reaction_data: dict[str, Any]) -> None:
    participants = [dict(p) for p in reaction_data["participants"]]
    participants[0]["stoichiometry"] = None
    event = ReactionEvent.model_validate({**reaction_data, "participants": participants})
    assert event.balance_status.value == "unknown"


def test_catalyst_cannot_have_coefficient(reaction_data: dict[str, Any]) -> None:
    participants = [dict(p) for p in reaction_data["participants"]]
    participants[2]["stoichiometry"] = 1
    with pytest.raises(ValidationError, match="cannot carry"):
        ReactionEvent.model_validate({**reaction_data, "participants": participants})


@pytest.mark.parametrize("coefficient", [0, -1])
def test_non_positive_coefficient_rejected(
    reaction_data: dict[str, Any], coefficient: float
) -> None:
    participants = [dict(p) for p in reaction_data["participants"]]
    participants[0]["stoichiometry"] = coefficient
    with pytest.raises(ValidationError):
        ReactionEvent.model_validate({**reaction_data, "participants": participants})


@pytest.mark.scientific
def test_transport_keeps_per_participant_compartments(reaction_data: dict[str, Any]) -> None:
    data = {
        **reaction_data,
        "event_type": "transport",
        "participants": [
            {"entity_id": "example:ion", "role": "reactant", "compartment_id": "GO:0005576"},
            {"entity_id": "example:ion", "role": "product", "compartment_id": "GO:0005829"},
        ],
    }
    event = ReactionEvent.model_validate(data)
    assert {p.compartment_id for p in event.participants} == {"GO:0005576", "GO:0005829"}


def test_modification_site_only_on_modification(reaction_data: dict[str, Any]) -> None:
    with pytest.raises(ValidationError, match="modification_site"):
        ReactionEvent.model_validate({**reaction_data, "modification_site": "S15"})


def test_curated_event_requires_evidence(reaction_data: dict[str, Any]) -> None:
    with pytest.raises(ValidationError, match="requires at least one evidence_id"):
        ReactionEvent.model_validate({**reaction_data, "epistemic_status": "imported_curated"})


def test_duplicate_participant_rejected(reaction_data: dict[str, Any]) -> None:
    participants = [*reaction_data["participants"], reaction_data["participants"][0]]
    with pytest.raises(ValidationError, match="duplicate"):
        ReactionEvent.model_validate({**reaction_data, "participants": participants})


# --- mappings ---------------------------------------------------------------


def test_valid_mapping(mapping_data: dict[str, Any]) -> None:
    assert MappingRecord.model_validate(mapping_data).relation.value == "exact"


def test_unresolved_mapping_keeps_candidates(mapping_data: dict[str, Any]) -> None:
    data = {
        **mapping_data,
        "relation": "unresolved",
        "object_id": None,
        "candidate_ids": ["example:c1", "example:c2"],
    }
    assert len(MappingRecord.model_validate(data).candidate_ids) == 2


def test_unresolved_mapping_with_object_rejected(mapping_data: dict[str, Any]) -> None:
    with pytest.raises(ValidationError, match="unresolved"):
        MappingRecord.model_validate({**mapping_data, "relation": "unresolved"})


def test_resolved_mapping_requires_object(mapping_data: dict[str, Any]) -> None:
    with pytest.raises(ValidationError, match="requires object_id"):
        MappingRecord.model_validate({**mapping_data, "object_id": None})


@pytest.mark.scientific
def test_lexical_match_cannot_be_exact(mapping_data: dict[str, Any]) -> None:
    with pytest.raises(ValidationError, match="lexical_match"):
        MappingRecord.model_validate({**mapping_data, "method": "lexical_match"})


def test_self_mapping_rejected(mapping_data: dict[str, Any]) -> None:
    with pytest.raises(ValidationError, match="must differ"):
        MappingRecord.model_validate({**mapping_data, "object_id": mapping_data["subject_id"]})


# --- manifests --------------------------------------------------------------


def test_valid_manifest(manifest_data: dict[str, Any]) -> None:
    manifest = SourceManifest.model_validate(manifest_data)
    assert manifest.release is None  # no invented release number


def test_naive_timestamp_rejected(manifest_data: dict[str, Any]) -> None:
    data = {**manifest_data, "retrieval_timestamp": "2026-12-09T10:00:00"}
    with pytest.raises(ValidationError, match="timezone-aware"):
        SourceManifest.model_validate(data)


@pytest.mark.parametrize("digest", ["0" * 63, "G" * 64, "A" * 64])
def test_bad_checksum_rejected(manifest_data: dict[str, Any], digest: str) -> None:
    files = [{**manifest_data["files"][0], "sha256": digest}]
    with pytest.raises(ValidationError):
        SourceManifest.model_validate({**manifest_data, "files": files})


def test_duplicate_file_paths_rejected(manifest_data: dict[str, Any]) -> None:
    files = manifest_data["files"] * 2
    with pytest.raises(ValidationError, match="unique"):
        SourceManifest.model_validate({**manifest_data, "files": files})


# --- assumptions ------------------------------------------------------------


def test_valid_assumption(assumption_data: dict[str, Any]) -> None:
    assert ModelAssumption.model_validate(assumption_data).is_illustrative


def test_assumption_must_declare_illustrative(assumption_data: dict[str, Any]) -> None:
    data = {k: v for k, v in assumption_data.items() if k != "is_illustrative"}
    with pytest.raises(ValidationError):
        ModelAssumption.model_validate(data)


def test_assumption_cannot_be_source_curated(assumption_data: dict[str, Any]) -> None:
    with pytest.raises(ValidationError, match="project-authored"):
        ModelAssumption.model_validate({**assumption_data, "review_status": "source_curated"})


# --- review follow-ups (S0-02 code review) ----------------------------------


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
def test_non_finite_floats_rejected(
    evidence_data: dict[str, Any], reaction_data: dict[str, Any], bad: float
) -> None:
    # NaN/inf would serialize to JSON null and silently become "unknown".
    measurement = {"quantity": "x", "value": bad}
    score = {"name": "s", "value": bad, "scale_description": "0-1"}
    with pytest.raises(ValidationError):
        Evidence.model_validate({**evidence_data, "measurements": [measurement]})
    with pytest.raises(ValidationError):
        Evidence.model_validate({**evidence_data, "source_scores": [score]})
    participants = [dict(p) for p in reaction_data["participants"]]
    participants[0]["stoichiometry"] = bad
    with pytest.raises(ValidationError):
        ReactionEvent.model_validate({**reaction_data, "participants": participants})


def test_negative_standard_deviation_rejected(evidence_data: dict[str, Any]) -> None:
    measurement = {
        "quantity": "x",
        "value": 1.0,
        "uncertainty": {"kind": "standard_deviation", "value": -0.1},
    }
    with pytest.raises(ValidationError, match="non-negative"):
        Evidence.model_validate({**evidence_data, "measurements": [measurement]})


@pytest.mark.scientific
@pytest.mark.parametrize("method", ["synthetic_fixture", "text_mining"])
def test_uncurated_methods_cannot_be_source_curated(
    evidence_data: dict[str, Any], method: str
) -> None:
    data = {**evidence_data, "extraction_method": method, "review_status": "source_curated"}
    with pytest.raises(ValidationError, match="cannot be marked source_curated"):
        Evidence.model_validate(data)


def test_inferred_event_requires_inference(reaction_data: dict[str, Any]) -> None:
    with pytest.raises(ValidationError, match="requires an inference record"):
        ReactionEvent.model_validate({**reaction_data, "epistemic_status": "inferred"})
    inference = {"rule_id": "rule:x", "premise_ids": ["example:reaction-0"]}
    data = {**reaction_data, "epistemic_status": "inferred", "inference": inference}
    assert ReactionEvent.model_validate(data).inference is not None


def test_event_duplicate_evidence_rejected(reaction_data: dict[str, Any]) -> None:
    data = {**reaction_data, "evidence_ids": ["example:e1", "example:e1"]}
    with pytest.raises(ValidationError, match="duplicates"):
        ReactionEvent.model_validate(data)


@pytest.mark.scientific
def test_one_sided_balanced_reaction_rejected(reaction_data: dict[str, Any]) -> None:
    data = {
        **reaction_data,
        "participants": [{"entity_id": "example:a", "role": "reactant", "stoichiometry": 1}],
        "balance_status": "balanced",
    }
    with pytest.raises(ValidationError, match="reactants and products"):
        ReactionEvent.model_validate(data)


def test_balanced_reaction_accepted(reaction_data: dict[str, Any]) -> None:
    event = ReactionEvent.model_validate({**reaction_data, "balance_status": "balanced"})
    assert event.balance_status.value == "balanced"


@pytest.mark.scientific
def test_exact_mapping_requires_provenance(mapping_data: dict[str, Any]) -> None:
    data = {**mapping_data, "method": "manual_curation", "source": None}
    with pytest.raises(ValidationError, match="source or justification"):
        MappingRecord.model_validate(data)
    justified = {**data, "justification": "Curator confirmed identical sequence record."}
    assert MappingRecord.model_validate(justified).justification


def test_source_xref_requires_source(mapping_data: dict[str, Any]) -> None:
    data = {**mapping_data, "relation": "close", "source": None}
    with pytest.raises(ValidationError, match="source_xref"):
        MappingRecord.model_validate(data)


@pytest.mark.parametrize(
    "candidates", [["example:protein-1", "example:c1"], ["example:c1", "example:c1"]]
)
def test_bad_unresolved_candidates_rejected(
    mapping_data: dict[str, Any], candidates: list[str]
) -> None:
    data = {
        **mapping_data,
        "relation": "unresolved",
        "object_id": None,
        "candidate_ids": candidates,
    }
    with pytest.raises(ValidationError, match="candidate_ids"):
        MappingRecord.model_validate(data)


def test_non_illustrative_assumption_requires_support(assumption_data: dict[str, Any]) -> None:
    data = {**assumption_data, "is_illustrative": False}
    with pytest.raises(ValidationError, match="supporting_assertion_ids"):
        ModelAssumption.model_validate(data)
    supported = {**data, "supporting_assertion_ids": ["example:assertion-1"]}
    assert not ModelAssumption.model_validate(supported).is_illustrative
