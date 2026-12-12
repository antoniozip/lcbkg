"""Entity and assertion contract tests, including scientific negative controls."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from lcbkg.contracts import Assertion, Context, Entity
from lcbkg.contracts.vocab import SPECIES_QUALIFIED_TYPES, EntityType


def test_valid_entity(entity_data: dict[str, Any]) -> None:
    entity = Entity.model_validate(entity_data)
    assert entity.entity_type is EntityType.PROTEIN


def test_records_are_immutable(entity_data: dict[str, Any]) -> None:
    entity = Entity.model_validate(entity_data)
    with pytest.raises(ValidationError):
        entity.label = "renamed"  # type: ignore[misc]


def test_unknown_field_rejected(entity_data: dict[str, Any]) -> None:
    with pytest.raises(ValidationError, match="extra"):
        Entity.model_validate({**entity_data, "confidence": 0.9})


@pytest.mark.parametrize("bad", ["P1", "no prefix", ":missing", "a b:c", "x: y"])
def test_malformed_curie_rejected(entity_data: dict[str, Any], bad: str) -> None:
    with pytest.raises(ValidationError):
        Entity.model_validate({**entity_data, "entity_id": bad})


def test_wrong_schema_version_rejected(entity_data: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        Entity.model_validate({**entity_data, "schema_version": "9.9.0"})  # unknown version


@pytest.mark.scientific
@pytest.mark.parametrize("etype", sorted(t.value for t in SPECIES_QUALIFIED_TYPES))
def test_molecular_entities_require_taxon(entity_data: dict[str, Any], etype: str) -> None:
    data = {**entity_data, "entity_type": etype, "taxon_id": None}
    with pytest.raises(ValidationError, match="taxon_id required"):
        Entity.model_validate(data)


@pytest.mark.scientific
def test_protein_family_requires_taxon(entity_data: dict[str, Any]) -> None:
    data = {**entity_data, "entity_type": "protein_family", "taxon_id": None}
    with pytest.raises(ValidationError, match="taxon_id required"):
        Entity.model_validate(data)


@pytest.mark.scientific
def test_process_entity_needs_no_taxon(entity_data: dict[str, Any]) -> None:
    data = {**entity_data, "entity_type": "biological_process", "taxon_id": None}
    assert Entity.model_validate(data).taxon_id is None


@pytest.mark.scientific
def test_gene_and_protein_with_same_label_are_distinct(entity_data: dict[str, Any]) -> None:
    protein = Entity.model_validate(entity_data)
    gene = Entity.model_validate(
        {**entity_data, "entity_id": "example:gene-1", "entity_type": "gene"}
    )
    assert protein.label == gene.label
    assert (protein.entity_id, protein.entity_type) != (gene.entity_id, gene.entity_type)


def test_entity_requires_source(entity_data: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        Entity.model_validate({**entity_data, "sources": []})


def test_xref_to_self_rejected(entity_data: dict[str, Any]) -> None:
    with pytest.raises(ValidationError, match="xrefs"):
        Entity.model_validate({**entity_data, "xrefs": [entity_data["entity_id"]]})


def test_valid_assertion(assertion_data: dict[str, Any]) -> None:
    assertion = Assertion.model_validate(assertion_data)
    assert assertion.qualifiers.sign == 1


@pytest.mark.scientific
def test_unknown_context_is_not_defaulted(assertion_data: dict[str, Any]) -> None:
    # Unknown context must stay unknown: no default organism, cell type or compartment.
    assertion = Assertion.model_validate(assertion_data)
    assert assertion.context == Context()
    assert all(value is None for value in assertion.context.model_dump().values())


@pytest.mark.scientific
@pytest.mark.parametrize("status", ["observed", "imported_curated"])
def test_curated_assertion_requires_evidence(assertion_data: dict[str, Any], status: str) -> None:
    data = {**assertion_data, "evidence_ids": []}
    data["qualifiers"] = {**data["qualifiers"], "epistemic_status": status}
    with pytest.raises(ValidationError, match="requires at least one evidence_id"):
        Assertion.model_validate(data)


def test_hypothesis_may_lack_evidence(assertion_data: dict[str, Any]) -> None:
    data = {**assertion_data, "evidence_ids": []}
    data["qualifiers"] = {"sign": 1, "epistemic_status": "hypothesis"}
    assert Assertion.model_validate(data).qualifiers.directness.value == "unknown"


def test_inferred_requires_inference_record(assertion_data: dict[str, Any]) -> None:
    data = {**assertion_data, "qualifiers": {"epistemic_status": "inferred"}}
    with pytest.raises(ValidationError, match="requires an inference record"):
        Assertion.model_validate(data)
    data["inference"] = {"rule_id": "rule:x", "premise_ids": ["example:assertion-0"]}
    assert Assertion.model_validate(data).inference is not None


def test_inference_record_only_for_inferred(assertion_data: dict[str, Any]) -> None:
    data = {
        **assertion_data,
        "inference": {"rule_id": "rule:x", "premise_ids": ["example:assertion-0"]},
    }
    with pytest.raises(ValidationError, match="only allowed"):
        Assertion.model_validate(data)


def test_inferred_assertion_cannot_be_own_premise(assertion_data: dict[str, Any]) -> None:
    data = {
        **assertion_data,
        "qualifiers": {"epistemic_status": "inferred"},
        "inference": {"rule_id": "rule:x", "premise_ids": ["example:assertion-1"]},
    }
    with pytest.raises(ValidationError, match="own premise"):
        Assertion.model_validate(data)


@pytest.mark.scientific
@pytest.mark.parametrize("sign", [0, 2, -2, 0.5])
def test_sign_is_only_plus_or_minus_one(assertion_data: dict[str, Any], sign: float) -> None:
    data = {**assertion_data, "qualifiers": {**assertion_data["qualifiers"], "sign": sign}}
    with pytest.raises(ValidationError):
        Assertion.model_validate(data)


@pytest.mark.scientific
def test_negated_finding_is_distinct_from_inhibition(assertion_data: dict[str, Any]) -> None:
    inhibition = Assertion.model_validate(
        {**assertion_data, "qualifiers": {**assertion_data["qualifiers"], "sign": -1}}
    )
    no_effect = Assertion.model_validate(
        {
            **assertion_data,
            "qualifiers": {**assertion_data["qualifiers"], "sign": None, "negated": True},
        }
    )
    assert inhibition.qualifiers.sign == -1 and not inhibition.qualifiers.negated
    assert no_effect.qualifiers.sign is None and no_effect.qualifiers.negated


def test_duplicate_evidence_ids_rejected(assertion_data: dict[str, Any]) -> None:
    data = {**assertion_data, "evidence_ids": ["example:evidence-1", "example:evidence-1"]}
    with pytest.raises(ValidationError, match="duplicates"):
        Assertion.model_validate(data)


def test_plan_illustrative_record_validates() -> None:
    # PLAN.md 2.4 example: a rat-context hypothesis without evidence.
    record = {
        "schema_version": "0.1.0",
        "assertion_id": "example:assertion-001",
        "subject_id": "example:ligand",
        "predicate_id": "example:positively_regulates",
        "object_id": "example:receptor_activity",
        "context": {
            "taxon_id": "NCBITaxon:10116",
            "cell_type_id": None,
            "compartment_id": None,
            "tissue_id": None,
            "biological_state_id": None,
            "intervention_id": None,
            "time": None,
        },
        "qualifiers": {"sign": 1, "directness": "unknown", "epistemic_status": "hypothesis"},
        "evidence_ids": [],
    }
    assertion = Assertion.model_validate(record)
    assert assertion.context.taxon_id == "NCBITaxon:10116"


# --- review follow-ups (S0-02 code review) ----------------------------------


@pytest.mark.scientific
def test_ontological_level_is_not_defaulted(entity_data: dict[str, Any]) -> None:
    data = {k: v for k, v in entity_data.items() if k != "ontological_level"}
    with pytest.raises(ValidationError, match="ontological_level"):
        Entity.model_validate(data)


@pytest.mark.parametrize(("field", "value"), [("sign", True), ("negated", "yes"), ("sign", "1")])
def test_qualifiers_are_strictly_typed(
    assertion_data: dict[str, Any], field: str, value: object
) -> None:
    data = {**assertion_data, "qualifiers": {**assertion_data["qualifiers"], field: value}}
    with pytest.raises(ValidationError):
        Assertion.model_validate(data)


def test_duplicate_premises_rejected(assertion_data: dict[str, Any]) -> None:
    data = {
        **assertion_data,
        "qualifiers": {"epistemic_status": "inferred"},
        "inference": {"rule_id": "rule:x", "premise_ids": ["example:a0", "example:a0"]},
    }
    with pytest.raises(ValidationError, match="premise_ids"):
        Assertion.model_validate(data)
