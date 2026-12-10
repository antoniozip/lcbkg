"""Context matching, lookup, predicate registry, projection and path tests (S1-03)."""

from __future__ import annotations

import copy
import itertools
import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from lcbkg import cli
from lcbkg.contracts import Assertion, Context
from lcbkg.contracts.predicate import PredicateDefinition, PredicateRegistry
from lcbkg.project.causal import ProjectionPolicy, project_causal
from lcbkg.query.context import ContextMode, ContextQuery, match_context
from lcbkg.query.lookup import EntityIndex
from lcbkg.query.paths import find_paths
from lcbkg.validate.dataset import Dataset, LoadedRecord, load_dataset

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "synthetic_v0_1"
PREDICATES = FIXTURES / "predicates.jsonl"
HUMAN, RAT = "NCBITaxon:9606", "NCBITaxon:10116"
HUMAN_STRICT = ProjectionPolicy(context=ContextQuery(taxon_id=HUMAN))


@pytest.fixture(scope="module")
def base() -> Dataset:
    ds, quarantine = load_dataset(FIXTURES)
    assert quarantine == []
    return ds


@pytest.fixture(scope="module")
def preds() -> PredicateRegistry:
    return PredicateRegistry.load(PREDICATES)


def _with(base: Dataset, *assertions: dict[str, Any]) -> Dataset:
    ds = Dataset(records={k: list(v) for k, v in base.records.items()})
    template = json.loads((FIXTURES / "assertions.jsonl").read_text("utf-8").splitlines()[1])
    for i, overrides in enumerate(assertions):
        data = copy.deepcopy(template)
        data.update({"assertion_id": f"example:t-{i}", **overrides})
        ds.records["assertion"].append(
            LoadedRecord("assertion", Assertion.model_validate(data), "test")
        )
    return ds


def _reasons(ds: Dataset, preds: PredicateRegistry, policy: ProjectionPolicy) -> dict[str, Any]:
    p = project_causal(ds, preds, policy)
    return {x.assertion_id: x.reasons for x in p.exclusions} | {
        e.assertion_id: "included" for e in p.edges
    }


# --- context ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("ctx", "mode", "matched", "reasons"),
    [
        ({"taxon_id": HUMAN}, ContextMode.STRICT, True, ()),
        ({}, ContextMode.STRICT, False, ("unknown:taxon_id",)),
        ({}, ContextMode.PERMISSIVE, True, ()),
        ({"taxon_id": RAT}, ContextMode.STRICT, False, ("incompatible:taxon_id",)),
        ({"taxon_id": RAT}, ContextMode.PERMISSIVE, False, ("incompatible:taxon_id",)),
    ],
)
def test_match_context(
    ctx: dict[str, str], mode: ContextMode, matched: bool, reasons: tuple[str, ...]
) -> None:
    result = match_context(Context(**ctx), ContextQuery(taxon_id=HUMAN, mode=mode))
    assert (result.matched, result.reasons) == (matched, reasons)


def test_unconstrained_query_matches_everything() -> None:
    assert match_context(Context(taxon_id=RAT), ContextQuery()).matched


# --- lookup ---------------------------------------------------------------------


def test_lookup_by_id_label_and_case(base: Dataset) -> None:
    index = EntityIndex(base)
    assert [h.matched_on for h in index.lookup("example:protein-kin1").hits] == ["id"]
    result = index.lookup("kin1")
    assert result.ambiguous and len(result.hits) == 3


def test_lookup_taxon_filter_keeps_species_neutral(base: Dataset) -> None:
    index = EntityIndex(base)
    assert [h.entity_id for h in index.lookup("KIN1", taxon_id=RAT).hits] == [
        "example:protein-kin1-rat"
    ]
    process = index.lookup("synthetic output process", taxon_id=RAT)
    assert [h.taxon_id for h in process.hits] == [None]


def test_lookup_unknown_term(base: Dataset) -> None:
    assert EntityIndex(base).lookup("nothing").hits == ()


# --- predicate registry -----------------------------------------------------------


def test_predicate_registry_loads(preds: PredicateRegistry) -> None:
    assert len(preds) == 5
    positive = preds.get("example:positively_regulates")
    assert positive is not None and positive.causal_sign == 1


def test_sign_on_noncausal_predicate_rejected() -> None:
    row = json.loads(PREDICATES.read_text("utf-8").splitlines()[0])  # associated_with
    with pytest.raises(ValidationError, match="sign_on_noncausal_predicate"):
        PredicateDefinition.model_validate({**row, "causal_sign": 1})


def test_symmetric_causal_predicate_rejected() -> None:
    row = json.loads(PREDICATES.read_text("utf-8").splitlines()[-1])  # positively_regulates
    with pytest.raises(ValidationError, match="symmetric_causal_predicate"):
        PredicateDefinition.model_validate({**row, "symmetric": True})


def test_duplicate_predicate_rejected(preds: PredicateRegistry) -> None:
    definition = preds.get("example:encodes")
    assert definition is not None
    with pytest.raises(ValueError, match="duplicate"):
        PredicateRegistry([definition, definition])


# --- projection exclusions ----------------------------------------------------------


def test_every_assertion_is_accounted_for(base: Dataset, preds: PredicateRegistry) -> None:
    p = project_causal(base, preds, HUMAN_STRICT)
    ids = {e.assertion_id for e in p.edges} | {x.assertion_id for x in p.exclusions}
    assert ids == {a.assertion_id for a in base.of("assertion")}  # type: ignore[attr-defined]
    assert all(x.reasons for x in p.exclusions)


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"context": {}}, "unknown:taxon_id"),
        ({"context": {"taxon_id": RAT}}, "incompatible:taxon_id"),
        ({"predicate_id": "example:undefined"}, "undefined_predicate"),
        (
            {
                "qualifiers": {
                    "sign": -1,
                    "epistemic_status": "observed",
                    "object_variable": "activity",
                }
            },
            "sign_conflict",
        ),
        (
            {
                "predicate_id": "example:positively_regulates",
                "qualifiers": {"epistemic_status": "observed"},
            },
            "affected_variable_unknown",
        ),
        ({"subject_id": "example:process-output"}, "domain_violation"),
        ({"object_id": "example:stress-state"}, "range_violation"),
    ],
)
def test_strict_exclusion_reasons(
    base: Dataset, preds: PredicateRegistry, overrides: dict[str, Any], reason: str
) -> None:
    # Template is as-002 (sensor positively_regulates KIN1 activity, human).
    reasons = _reasons(_with(base, overrides), preds, HUMAN_STRICT)["example:t-0"]
    assert reason in reasons


def test_unsigned_causal_assertion_is_not_forced(base: Dataset) -> None:
    rows = [json.loads(r) for r in PREDICATES.read_text("utf-8").splitlines()]
    unsigned = {**rows[-1], "predicate_id": "example:regulates", "label": "regulates"}
    unsigned.pop("causal_sign")
    registry = PredicateRegistry([PredicateDefinition.model_validate(r) for r in [*rows, unsigned]])
    ds = _with(
        base,
        {
            "predicate_id": "example:regulates",
            "qualifiers": {"epistemic_status": "observed", "object_variable": "activity"},
        },
    )
    assert "unsigned" in _reasons(ds, registry, HUMAN_STRICT)["example:t-0"]


def test_permissive_mode_includes_unknown_context_with_flags(
    base: Dataset, preds: PredicateRegistry
) -> None:
    ds = _with(base, {"context": {}})
    policy = ProjectionPolicy(context=ContextQuery(taxon_id=HUMAN, mode=ContextMode.PERMISSIVE))
    edge = next(
        e for e in project_causal(ds, preds, policy).edges if e.assertion_id == "example:t-0"
    )
    assert "unknown_context:taxon_id" in edge.flags


def test_direct_only(base: Dataset, preds: PredicateRegistry) -> None:
    policy = ProjectionPolicy(context=ContextQuery(taxon_id=HUMAN), direct_only=True)
    reasons = _reasons(base, preds, policy)
    assert reasons["example:as-002"] == "included"  # direct
    assert "not_direct" in reasons["example:as-003"]


def test_inferred_opt_in_is_flagged(base: Dataset, preds: PredicateRegistry) -> None:
    ds = _with(
        base,
        {
            "assertion_id": "example:t-inf",
            "evidence_ids": [],
            "qualifiers": {
                "epistemic_status": "inferred",
                "sign": 1,
                "object_variable": "activity",
            },
            "inference": {"rule_id": "r", "premise_ids": ["example:as-002"]},
        },
    )
    policy = ProjectionPolicy(context=ContextQuery(taxon_id=HUMAN), include_inferred=True)
    edge = next(
        e for e in project_causal(ds, preds, policy).edges if e.assertion_id == "example:t-inf"
    )
    assert "inferred" in edge.flags


# --- paths ------------------------------------------------------------------------------


def test_path_bounds_validated(base: Dataset, preds: PredicateRegistry) -> None:
    p = project_causal(base, preds, HUMAN_STRICT)
    with pytest.raises(ValueError):
        find_paths(p, "a", "b", max_length=0)
    with pytest.raises(ValueError):
        find_paths(p, "a", "b", max_length=7)


def test_max_length_limits_paths(base: Dataset, preds: PredicateRegistry) -> None:
    p = project_causal(base, preds, HUMAN_STRICT)
    assert (
        find_paths(p, "example:protein-sensor", "example:process-output", max_length=1).paths == ()
    )


def test_cycles_do_not_loop(base: Dataset, preds: PredicateRegistry) -> None:
    back = {
        "subject_id": "example:activity-kin1",
        "object_id": "example:protein-sensor",
        "qualifiers": {"sign": 1, "epistemic_status": "observed", "object_variable": "activity"},
    }
    p = project_causal(_with(base, back), preds, HUMAN_STRICT)
    result = find_paths(p, "example:protein-sensor", "example:process-output", max_length=6)
    assert all(len(set(path.nodes)) == len(path.nodes) for path in result.paths)
    assert len(result.paths) == 2


def test_max_paths_truncates(base: Dataset, preds: PredicateRegistry) -> None:
    p = project_causal(base, preds, HUMAN_STRICT)
    result = find_paths(p, "example:protein-sensor", "example:process-output", max_paths=1)
    assert len(result.paths) == 1 and result.truncated


# --- CLI ------------------------------------------------------------------------------


def test_cli_lookup_and_paths(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["query", "lookup", "--input", str(FIXTURES), "SENSOR"]) == 0
    assert json.loads(capsys.readouterr().out)["hits"][0]["entity_id"] == "example:protein-sensor"
    args = [
        "query",
        "paths",
        "--input",
        str(FIXTURES),
        "--predicates",
        str(PREDICATES),
        "--source",
        "SENSOR",
        "--target",
        "example:process-output",
        "--taxon",
        HUMAN,
        "--show-exclusions",
    ]
    assert cli.main(args) == 0
    out = json.loads(capsys.readouterr().out)
    assert len(out["paths"]) == 2 and out["counts"] == {"included": 3, "excluded": 6}


def test_cli_ambiguous_term_fails(capsys: pytest.CaptureFixture[str]) -> None:
    args = [
        "query",
        "paths",
        "--input",
        str(FIXTURES),
        "--predicates",
        str(PREDICATES),
        "--source",
        "KIN1",
        "--target",
        "example:process-output",
    ]
    assert cli.main(args) == 2
    assert "ambiguous" in capsys.readouterr().err


def test_cli_queries_verified_store(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from lcbkg.contracts.build import BuildConfig
    from lcbkg.store.build import build

    store = tmp_path / "store"
    build(BuildConfig(input=str(FIXTURES), shacl=False), store)
    assert cli.main(["query", "lookup", "--input", str(store), "SENSOR"]) == 0
    assert json.loads(capsys.readouterr().out)["input"] == {"source": "store", "verified": True}
    (store / "entities.jsonl").write_text("", "utf-8")
    assert cli.main(["query", "lookup", "--input", str(store), "SENSOR"]) == 2


# --- review follow-ups (S1-03 code review) ------------------------------------

SENSOR, KIN, OUT = "example:protein-sensor", "example:activity-kin1", "example:process-output"
OBSERVED_UP = {
    "sign": 1,
    "epistemic_status": "observed",
    "subject_variable": "activity",
    "object_variable": "activity",
}


@pytest.mark.scientific
def test_paths_never_chain_across_species(base: Dataset, preds: PredicateRegistry) -> None:
    ds = _with(
        base,
        {"assertion_id": "example:h", "context": {"taxon_id": HUMAN}},
        {
            "assertion_id": "example:r",
            "subject_id": KIN,
            "object_id": OUT,
            "context": {"taxon_id": RAT},
            "qualifiers": {**OBSERVED_UP, "object_variable": "process_rate"},
        },
    )
    result = find_paths(project_causal(ds, preds), SENSOR, OUT)  # no taxon constraint
    assert all({"example:h", "example:r"} - set(p.assertion_ids) for p in result.paths)
    assert result.pruned_mixed_context >= 1


@pytest.mark.scientific
def test_variable_mismatch_leaves_sign_unresolved(base: Dataset, preds: PredicateRegistry) -> None:
    ds = _with(
        base,
        {
            "assertion_id": "example:a1",
            "qualifiers": {**OBSERVED_UP, "sign": 1, "object_variable": "abundance"},
        },
    )
    p = project_causal(ds, preds, HUMAN_STRICT)
    paths = [x for x in find_paths(p, SENSOR, OUT).paths if "example:a1" in x.assertion_ids]
    assert paths and all(x.composed_sign is None for x in paths)
    assert all(any("variable mismatch" in c for c in x.caveats) for x in paths)


def test_matching_variables_compose_sign(base: Dataset, preds: PredicateRegistry) -> None:
    result = find_paths(project_causal(base, preds, HUMAN_STRICT), SENSOR, OUT)
    assert sorted(p.composed_sign for p in result.paths) == [-1, 1]  # type: ignore[type-var]


@pytest.mark.scientific
def test_negated_finding_contests_included_edge(base: Dataset, preds: PredicateRegistry) -> None:
    ds = _with(
        base,
        {
            "assertion_id": "example:neg",
            "qualifiers": {**OBSERVED_UP, "sign": None, "negated": True},
        },
    )
    p = project_causal(ds, preds, HUMAN_STRICT)
    contest = next(c for c in p.contests if c.assertion_id == "example:as-002")
    assert contest.negated_by == ("example:neg",)
    path = find_paths(p, SENSOR, OUT).paths[0]
    assert path.disputed


@pytest.mark.scientific
def test_excluded_opposite_hypothesis_contests_edge(
    base: Dataset, preds: PredicateRegistry
) -> None:
    ds = _with(
        base,
        {
            "assertion_id": "example:hyp",
            "evidence_ids": [],
            "predicate_id": "example:negatively_regulates",
            "qualifiers": {**OBSERVED_UP, "sign": -1, "epistemic_status": "hypothesis"},
        },
    )
    p = project_causal(ds, preds, HUMAN_STRICT)
    contest = next(c for c in p.contests if c.assertion_id == "example:as-002")
    assert contest.opposite_sign_excluded == ("example:hyp",)


def test_unknown_variable_can_conflict_in_permissive_mode(
    base: Dataset, preds: PredicateRegistry
) -> None:
    ds = _with(
        base,
        {
            "assertion_id": "example:unk",
            "predicate_id": "example:negatively_regulates",
            "qualifiers": {"sign": -1, "epistemic_status": "observed"},
        },
    )
    policy = ProjectionPolicy(context=ContextQuery(taxon_id=HUMAN, mode=ContextMode.PERMISSIVE))
    conflict = next(c for c in project_causal(ds, preds, policy).conflicts if c.target == KIN)
    assert conflict.negative == ("example:unk",)
    assert "unknown" in conflict.object_variables


def test_truncation_keeps_shortest_paths(base: Dataset, preds: PredicateRegistry) -> None:
    extra = [
        {
            "assertion_id": "example:direct",
            "object_id": OUT,
            "qualifiers": {**OBSERVED_UP, "object_variable": "process_rate"},
        }
    ]
    hubs = [f"example:hub-{i}" for i in range(4)]
    ds = _with(base, *extra)
    for i, hub in enumerate(hubs):  # long detours through extra activity nodes
        from lcbkg.contracts import Entity

        ent = Entity.model_validate(
            {
                "schema_version": "0.1.0",
                "entity_id": hub,
                "entity_type": "molecular_activity",
                "ontological_level": "class",
                "sources": [
                    {"source_name": "synthetic", "source_version": "0", "record_id": str(i)}
                ],
            }
        )
        ds.records["entity"].append(LoadedRecord("entity", ent, "test"))
    detours = []
    chain = [SENSOR, *hubs, OUT]
    for i, (s, o) in enumerate(itertools.pairwise(chain)):
        variable = "process_rate" if o == OUT else "activity"
        detours.append(
            {
                "assertion_id": f"example:d{i}",
                "subject_id": s,
                "object_id": o,
                "qualifiers": {**OBSERVED_UP, "object_variable": variable},
            }
        )
    ds2 = _with(ds, *detours)
    ds2.records["assertion"] = [
        *ds.records["assertion"],
        *ds2.records["assertion"][-len(detours) :],
    ]
    p = project_causal(ds2, preds, HUMAN_STRICT)
    result = find_paths(p, SENSOR, OUT, max_length=6, max_paths=1)
    assert result.truncated and result.truncation_reason == "max_paths"
    assert result.paths[0].assertion_ids == ("example:direct",)


def test_expansion_cap(base: Dataset, preds: PredicateRegistry) -> None:
    p = project_causal(base, preds, HUMAN_STRICT)
    result = find_paths(p, SENSOR, OUT, max_expansions=1)
    assert result.truncated and result.truncation_reason == "max_expansions"


def test_inferred_edge_keeps_premises(base: Dataset, preds: PredicateRegistry) -> None:
    policy = ProjectionPolicy(
        context=ContextQuery(taxon_id=HUMAN, mode=ContextMode.PERMISSIVE), include_inferred=True
    )
    edge = next(
        e for e in project_causal(base, preds, policy).edges if e.assertion_id == "example:as-009"
    )
    assert edge.inference_premise_ids == ("example:as-002", "example:as-003")
    assert edge.inference_rule_id == "example:rule-sign-composition-demo"


def test_source_equals_target_rejected(base: Dataset, preds: PredicateRegistry) -> None:
    with pytest.raises(ValueError, match="must differ"):
        find_paths(project_causal(base, preds), SENSOR, SENSOR)


def test_lookup_id_also_reports_label_matches(base: Dataset) -> None:
    from lcbkg.contracts import Entity

    ds = Dataset(records={k: list(v) for k, v in base.records.items()})
    ent = Entity.model_validate(
        {
            "schema_version": "0.1.0",
            "entity_id": "example:other",
            "entity_type": "biological_process",
            "ontological_level": "class",
            "label": "example:protein-sensor",
            "sources": [{"source_name": "synthetic", "source_version": "0", "record_id": "x"}],
        }
    )
    ds.records["entity"].append(LoadedRecord("entity", ent, "test"))
    result = EntityIndex(ds).lookup(SENSOR)
    assert result.ambiguous and {h.matched_on for h in result.hits} == {"id", "label"}


def test_cli_reports_registry_and_undefined_predicates(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    lines = PREDICATES.read_text("utf-8").splitlines()
    partial = tmp_path / "p.jsonl"
    partial.write_text("\n".join(x for x in lines if "associated_with" not in x) + "\n", "utf-8")
    args = [
        "query",
        "paths",
        "--input",
        str(FIXTURES),
        "--predicates",
        str(partial),
        "--source",
        "SENSOR",
        "--target",
        OUT,
        "--taxon",
        HUMAN,
    ]
    assert cli.main(args) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["undefined_predicates"] == ["example:associated_with"]
    assert len(out["predicate_registry"]["sha256"]) == 64
    assert cli.main([*args, "--max-length", "9"]) == 2


# --- sign composition across an unknown final variable (S2-02d review) ---------------


def _edge(aid: str, source: str, target: str, sign: int, subj: str | None, obj: str | None):  # type: ignore[no-untyped-def]
    from lcbkg.project.causal import CausalEdge

    return CausalEdge(
        assertion_id=aid, source=source, target=target, predicate_id="example:p", sign=sign,
        directness="direct", subject_variable=subj, object_variable=obj,
        epistemic_status="imported_curated", context={}, evidence_ids=(),
        inference_rule_id=None, inference_premise_ids=(), flags=(),
    )  # fmt: skip


def test_no_composed_sign_into_an_unknown_final_variable() -> None:
    from lcbkg.query.paths import _make_path

    up = _edge("example:a1", "A", "B", -1, None, "activity")
    down = _edge("example:a2", "B", "C", -1, "activity", None)  # joins match; final unknown
    path = _make_path(("A", "B", "C"), (up, down), set())
    assert path.composed_sign is None  # would otherwise be +1: an invented net effect
    assert any("final edge is unknown" in c for c in path.caveats)
    known = _make_path(
        ("A", "B", "C"), (up, _edge("example:a3", "B", "C", -1, "activity", "activity")), set()
    )
    assert known.composed_sign == 1
    single = _make_path(("B", "C"), (down,), set())
    assert single.composed_sign == -1  # a one-edge path keeps its stated sign
