"""Minimal valid synthetic records for contract tests.

All identifiers use the reserved ``example`` prefix or real ontology prefixes only as
syntactic placeholders; these are synthetic fixtures, not curated biological claims.
"""

from __future__ import annotations

from typing import Any

import pytest

SYNTHETIC_SOURCE: dict[str, Any] = {
    "source_name": "synthetic",
    "source_version": "0.0.0",
    "record_id": "row-1",
}


@pytest.fixture
def entity_data() -> dict[str, Any]:
    return {
        "schema_version": "0.1.0",
        "entity_id": "example:protein-1",
        "entity_type": "protein",
        "ontological_level": "class",
        "taxon_id": "NCBITaxon:9606",
        "label": "P1",
        "sources": [SYNTHETIC_SOURCE],
    }


@pytest.fixture
def assertion_data() -> dict[str, Any]:
    return {
        "schema_version": "0.1.0",
        "assertion_id": "example:assertion-1",
        "subject_id": "example:protein-1",
        "predicate_id": "example:positively_regulates",
        "object_id": "example:activity-1",
        "qualifiers": {"sign": 1, "directness": "direct", "epistemic_status": "imported_curated"},
        "evidence_ids": ["example:evidence-1"],
    }


@pytest.fixture
def evidence_data() -> dict[str, Any]:
    return {
        "schema_version": "0.1.0",
        "evidence_id": "example:evidence-1",
        "source": SYNTHETIC_SOURCE,
        "retrieval_date": "2026-12-09",
        "extraction_method": "synthetic_fixture",
    }


@pytest.fixture
def reaction_data() -> dict[str, Any]:
    return {
        "schema_version": "0.1.0",
        "event_id": "example:reaction-1",
        "event_type": "biochemical_reaction",
        "participants": [
            {"entity_id": "example:a", "role": "reactant", "stoichiometry": 1},
            {"entity_id": "example:b", "role": "product", "stoichiometry": 2},
            {"entity_id": "example:enzyme", "role": "catalyst"},
        ],
        "direction": "left_to_right",
        "epistemic_status": "hypothesis",
    }


@pytest.fixture
def mapping_data() -> dict[str, Any]:
    return {
        "schema_version": "0.1.0",
        "mapping_id": "example:mapping-1",
        "subject_id": "example:protein-1",
        "relation": "exact",
        "object_id": "example:protein-1-alt",
        "method": "source_xref",
        "mapping_version": "0.0.0",
        "source": SYNTHETIC_SOURCE,
    }


@pytest.fixture
def manifest_data() -> dict[str, Any]:
    return {
        "schema_version": "0.1.0",
        "resource": "synthetic",
        "snapshot_id": "2026-12-09-abcdef012345",
        "retrieval_timestamp": "2026-12-09T10:00:00+00:00",
        "urls": ["https://example.org/data.tsv"],
        "files": [{"path": "data.tsv", "sha256": "0" * 64, "size_bytes": 10}],
        "license": {"redistribution": "unknown"},
        "adapter_version": "0.0.1",
    }


@pytest.fixture
def assumption_data() -> dict[str, Any]:
    return {
        "schema_version": "0.1.0",
        "assumption_id": "example:assumption-1",
        "assumption_type": "update_policy",
        "statement": "Asynchronous updates.",
        "applies_to": ["model:rule-1"],
        "rationale": "Illustrative default for a synthetic test.",
        "is_illustrative": True,
    }
