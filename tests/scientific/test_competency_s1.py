"""Competency questions (PLAN.md section 6) answerable on the synthetic fixtures (S1-03).

These are positive and negative controls on synthetic data, not biological validation.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from lcbkg.contracts import Assertion
from lcbkg.contracts.predicate import PredicateRegistry
from lcbkg.contracts.vocab import PredicateFamily
from lcbkg.project.causal import ProjectionPolicy, project_causal
from lcbkg.query.context import ContextMode, ContextQuery
from lcbkg.query.lookup import EntityIndex
from lcbkg.query.paths import find_paths
from lcbkg.validate.dataset import Dataset, load_dataset

pytestmark = pytest.mark.scientific

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "synthetic_v0_1"
HUMAN, RAT = "NCBITaxon:9606", "NCBITaxon:10116"
SENSOR, OUTPUT = "example:protein-sensor", "example:process-output"


@pytest.fixture(scope="module")
def ds() -> Dataset:
    return load_dataset(FIXTURES)[0]


@pytest.fixture(scope="module")
def preds() -> PredicateRegistry:
    return PredicateRegistry.load(FIXTURES / "predicates.jsonl")


def _assertions(ds: Dataset) -> list[Assertion]:
    return [a for a in ds.of("assertion") if isinstance(a, Assertion)]


def test_cq1_genes_encoding_a_protein_in_a_species(ds: Dataset, preds: PredicateRegistry) -> None:
    """Which genes encode a specific protein in a given species? No cross-species merge."""
    genetic = {
        a.predicate_id
        for a in _assertions(ds)
        if (d := preds.get(a.predicate_id)) and d.family is PredicateFamily.GENETIC
    }

    def genes_for(protein: str, taxon: str) -> set[str]:
        return {
            a.subject_id
            for a in _assertions(ds)
            if a.predicate_id in genetic and a.object_id == protein and a.context.taxon_id == taxon
        }

    assert genes_for("example:protein-kin1", HUMAN) == {"example:gene-kin1"}
    assert genes_for("example:protein-kin1-rat", RAT) == set()  # not borrowed from human
    hits = EntityIndex(ds).lookup("KIN1", taxon_id=RAT).hits
    assert [h.entity_id for h in hits] == ["example:protein-kin1-rat"]


def test_cq3_signed_mechanisms_with_evidence(ds: Dataset, preds: PredicateRegistry) -> None:
    """Signed causal mechanisms connecting an input and an output, evidence-linked."""
    projection = project_causal(ds, preds, ProjectionPolicy(context=ContextQuery(taxon_id=HUMAN)))
    result = find_paths(projection, SENSOR, OUTPUT)
    assert {(p.assertion_ids, p.composed_sign) for p in result.paths} == {
        (("example:as-002", "example:as-003"), -1),
        (("example:as-002", "example:as-007"), 1),
    }
    for path in result.paths:
        assert path.disputed  # opposite context-dependent signs are surfaced
        assert all(e.evidence_ids for e in path.edges)
        assert "not a net effect" in path.caveats[0]


def test_cq4_association_is_not_causal(ds: Dataset, preds: PredicateRegistry) -> None:
    """Is an association also a direct causal interaction? Only if separately evidenced."""
    for mode in ContextMode:
        policy = ProjectionPolicy(context=ContextQuery(taxon_id=HUMAN, mode=mode))
        projection = project_causal(ds, preds, policy)
        assert "example:as-004" not in {e.assertion_id for e in projection.edges}
        reasons = {x.assertion_id: x.reasons for x in projection.exclusions}
        assert "non_causal_predicate" in reasons["example:as-004"]
        assert "non_causal_predicate" in reasons["example:as-006"]  # physical interaction
    # No direct sensor -> output causal edge exists despite the association.
    direct = find_paths(project_causal(ds, preds), SENSOR, OUTPUT, max_length=1)
    assert direct.paths == ()


def test_cq4b_negated_finding_never_becomes_an_edge(ds: Dataset, preds: PredicateRegistry) -> None:
    projection = project_causal(ds, preds, ProjectionPolicy(context=ContextQuery(taxon_id=HUMAN)))
    reasons = {x.assertion_id: x.reasons for x in projection.exclusions}
    assert reasons["example:as-005"] == ("negated_finding",)


def test_cq7_rat_only_evidence(ds: Dataset, preds: PredicateRegistry) -> None:
    """How does the result change if only rat evidence is allowed?"""
    rat_strict = ProjectionPolicy(context=ContextQuery(taxon_id=RAT))
    assert project_causal(ds, preds, rat_strict).edges == ()  # human edges never leak
    with_hypotheses = ProjectionPolicy(context=ContextQuery(taxon_id=RAT), include_hypotheses=True)
    projection = project_causal(ds, preds, with_hypotheses)
    # as-008 is a rat hypothesis but lacks an affected variable: still excluded in strict mode.
    reasons = {x.assertion_id: x.reasons for x in projection.exclusions}
    assert "affected_variable_unknown" in reasons["example:as-008"]
    permissive = ProjectionPolicy(
        context=ContextQuery(taxon_id=RAT, mode=ContextMode.PERMISSIVE), include_hypotheses=True
    )
    edges = project_causal(ds, preds, permissive).edges
    assert [e.assertion_id for e in edges] == ["example:as-008"]
    assert {"hypothesis", "affected_variable_unknown"} <= set(edges[0].flags)
