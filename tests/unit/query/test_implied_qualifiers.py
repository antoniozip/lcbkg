"""Predicate-implied directness and affected variable in the causal projection (S2-01c)."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from lcbkg.contracts import Assertion
from lcbkg.contracts.predicate import PredicateDefinition, PredicateRegistry
from lcbkg.project.causal import CausalProjection, ProjectionPolicy, project_causal
from lcbkg.query.context import ContextQuery
from lcbkg.validate.dataset import Dataset, LoadedRecord, load_dataset

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "synthetic_v0_1"
STRICT = ProjectionPolicy(context=ContextQuery(taxon_id="NCBITaxon:9606"))
DIRECT_PRED = "example:directly_positively_regulates_activity_of"


@pytest.fixture(scope="module")
def registry() -> PredicateRegistry:
    rows = [json.loads(r) for r in (FIXTURES / "predicates.jsonl").read_text("utf-8").splitlines()]
    positive = next(r for r in rows if r["predicate_id"] == "example:positively_regulates")
    implied = {
        **positive,
        "predicate_id": DIRECT_PRED,
        "label": "directly positively regulates activity of",
        "implied_directness": "direct",
        "allowed_object_variables": ["activity"],
    }
    return PredicateRegistry([PredicateDefinition.model_validate(r) for r in [*rows, implied]])


def _project(
    registry: PredicateRegistry,
    qualifiers: dict[str, Any],
    *extra: tuple[str, dict[str, Any]],
    **kw: Any,
) -> CausalProjection:
    """Fixture dataset + ``example:t-0`` (DIRECT_PRED) + ``example:t-<i>`` extra assertions."""
    ds, quarantine = load_dataset(FIXTURES)
    assert quarantine == []
    template = json.loads((FIXTURES / "assertions.jsonl").read_text("utf-8").splitlines()[1])
    records = {k: list(v) for k, v in ds.records.items()}
    for i, (predicate, q) in enumerate([(DIRECT_PRED, qualifiers), *extra]):
        data = copy.deepcopy(template)
        data.update({"assertion_id": f"example:t-{i}", "predicate_id": predicate, "qualifiers": q})
        records["assertion"].append(
            LoadedRecord("assertion", Assertion.model_validate(data), "test")
        )
    policy = ProjectionPolicy(context=STRICT.context, **kw)
    return project_causal(Dataset(records=records), registry, policy)


def _outcome(p: CausalProjection) -> Any:
    edge = next((e for e in p.edges if e.assertion_id == "example:t-0"), None)
    if edge is not None:
        return edge
    return next(x.reasons for x in p.exclusions if x.assertion_id == "example:t-0")


def test_unknown_qualifiers_filled_from_predicate_and_flagged(registry: PredicateRegistry) -> None:
    edge = _outcome(_project(registry, {"epistemic_status": "observed"}))
    assert edge.directness == "direct"
    assert edge.object_variable == "activity"
    assert edge.sign == 1  # intrinsic sign
    assert {"directness_from_predicate", "object_variable_from_predicate"} <= set(edge.flags)


def test_implied_direct_satisfies_direct_only(registry: PredicateRegistry) -> None:
    edge = _outcome(_project(registry, {"epistemic_status": "observed"}, direct_only=True))
    assert edge.directness == "direct"


def test_matching_qualifiers_are_not_flagged(registry: PredicateRegistry) -> None:
    q = {"epistemic_status": "observed", "directness": "direct", "object_variable": "activity"}
    edge = _outcome(_project(registry, q))
    assert not {"directness_from_predicate", "object_variable_from_predicate"} & set(edge.flags)


@pytest.mark.parametrize(
    ("qualifiers", "reason"),
    [
        ({"directness": "indirect"}, "directness_conflict"),
        ({"object_variable": "abundance"}, "variable_conflict"),
    ],
)
def test_contradicting_qualifiers_are_excluded(
    registry: PredicateRegistry, qualifiers: dict[str, str], reason: str
) -> None:
    reasons = _outcome(_project(registry, {"epistemic_status": "observed", **qualifiers}))
    assert reason in reasons


def test_ambiguous_allowed_variables_are_not_filled(registry: PredicateRegistry) -> None:
    original = registry.get(DIRECT_PRED)
    assert original is not None
    widened = PredicateDefinition.model_validate(
        original.model_dump() | {"allowed_object_variables": ["abundance", "concentration"]}
    )
    reg = PredicateRegistry([widened])
    reasons = _outcome(_project(reg, {"epistemic_status": "observed"}))
    assert "affected_variable_unknown" in reasons


OBSERVED = {"epistemic_status": "observed", "object_variable": "activity"}
NEGATED = {**OBSERVED, "negated": True}


def _contest(p: CausalProjection) -> tuple[tuple[str, ...], tuple[str, ...]]:
    found = next((c for c in p.contests if c.assertion_id == "example:t-0"), None)
    return (found.opposite_sign_excluded, found.negated_by) if found else ((), ())


def test_negated_same_sign_claim_contests(registry: PredicateRegistry) -> None:
    p = _project(registry, OBSERVED, ("example:positively_regulates", NEGATED))
    assert _contest(p) == ((), ("example:t-1",))


def test_negated_opposite_sign_claim_does_not_contest(registry: PredicateRegistry) -> None:
    # "A does not inhibit B" does not dispute "A activates B".
    p = _project(registry, OBSERVED, ("example:negatively_regulates", NEGATED))
    assert _contest(p) == ((), ())


def test_negated_claim_of_other_directness_does_not_contest(registry: PredicateRegistry) -> None:
    negated_indirect = {**NEGATED, "directness": "indirect"}
    p = _project(registry, OBSERVED, ("example:positively_regulates", negated_indirect))
    assert _contest(p) == ((), ())


def test_indirect_opposite_effect_does_not_contest_direct_edge(
    registry: PredicateRegistry,
) -> None:
    # Direct activation and indirect inhibition can coexist (e.g. incoherent feed-forward).
    indirect_negative = {**OBSERVED, "directness": "indirect"}
    p = _project(
        registry, OBSERVED, ("example:negatively_regulates", indirect_negative), direct_only=True
    )
    assert _contest(p) == ((), ())


def test_opposite_hypothesis_of_unknown_directness_still_contests(
    registry: PredicateRegistry,
) -> None:
    hypothesis = {"epistemic_status": "hypothesis", "object_variable": "activity"}
    p = _project(registry, OBSERVED, ("example:negatively_regulates", hypothesis))
    assert _contest(p) == (("example:t-1",), ())
