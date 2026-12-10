"""Ontology hierarchy expansion for context matching (S2-01d).

All terms are synthetic (``example:cc-*``) and form this cellular-component hierarchy::

    cell <-part_of- cytoplasm <-part_of- mito <-part_of- matrix
                                          ^   <-part_of- ims        (sibling of matrix)
    organelle <-is_a- mito                 |
    nucleus <-part_of- cell     mito -has_part-> nucleus (not followed)
    loop-a <-part_of-> loop-b (cycle)       matrix -part_of-> process (cross-type)
    old (obsolete) -part_of-> cell (ignored)
"""

from __future__ import annotations

import copy
import dataclasses
import json
from pathlib import Path
from typing import Any

import pytest

from lcbkg import cli
from lcbkg.contracts import Assertion, Context, Entity, OntologyRelation
from lcbkg.contracts.canonical import canonical_dict, canonical_json
from lcbkg.contracts.predicate import PredicateRegistry
from lcbkg.normalize.ids import with_minted_id
from lcbkg.project.causal import (
    CausalEdge,
    CausalProjection,
    ProjectionPolicy,
    project_causal,
)
from lcbkg.query.context import ContextMode, ContextQuery, match_context
from lcbkg.query.hierarchy import ContextHierarchy, HierarchyError
from lcbkg.query.paths import find_paths
from lcbkg.validate.dataset import Dataset, LoadedRecord, load_dataset

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "synthetic_v0_1"
HUMAN = "NCBITaxon:9606"
PART_OF = "example:part_of"
HAS_PART = "example:has_part"
SOURCE = {"source_name": "synthetic", "source_version": "0.1.0", "record_id": "h"}
CC = "cellular_component"
TERMS = {
    "cell": CC,
    "cytoplasm": CC,
    "mito": CC,
    "matrix": CC,
    "ims": CC,
    "organelle": CC,
    "nucleus": CC,
    "loop-a": CC,
    "loop-b": CC,
    "old": CC,
    "process": "biological_process",
}
AXIOMS = [
    ("cytoplasm", PART_OF, "cell"),
    ("mito", PART_OF, "cytoplasm"),
    ("matrix", PART_OF, "mito"),
    ("ims", PART_OF, "mito"),
    ("mito", None, "organelle"),
    ("nucleus", PART_OF, "cell"),
    ("mito", HAS_PART, "nucleus"),
    ("loop-a", PART_OF, "loop-b"),
    ("loop-b", PART_OF, "loop-a"),
    ("matrix", PART_OF, "process"),
    ("old", PART_OF, "cell"),
]


def cc(name: str) -> str:
    return f"example:cc-{name}"


def _entities() -> list[Entity]:
    return [
        Entity.model_validate(
            {
                "schema_version": "0.1.0",
                "entity_id": cc(name),
                "entity_type": etype,
                "ontological_level": "class",
                "label": f"synthetic {name}",
                "sources": [SOURCE],
                "obsolete": name == "old",
            }
        )
        for name, etype in TERMS.items()
    ]


def _relations() -> list[OntologyRelation]:
    out = []
    for subject, relation, obj in AXIOMS:
        restriction = relation is not None
        out.append(
            with_minted_id(
                OntologyRelation.model_validate(
                    {
                        "schema_version": "0.1.0",
                        "ontology_relation_id": "lcbkg:o-" + "0" * 32,
                        "subject_id": cc(subject),
                        "axiom_type": "existential_restriction" if restriction else "subclass_of",
                        "relation_id": relation,
                        "relation_label": relation.split(":")[1] if relation else None,
                        "object_id": cc(obj),
                        "source": SOURCE,
                    }
                )
            )
        )
    return out


@pytest.fixture(scope="module")
def hierarchy() -> ContextHierarchy:
    return ContextHierarchy.from_records(_entities(), _relations(), frozenset({PART_OF}))


@pytest.mark.parametrize(
    ("record", "query", "expected"),
    [
        ("mito", "mito", "equal"),
        ("matrix", "mito", "narrower"),
        ("matrix", "cell", "narrower"),  # transitive part_of
        ("matrix", "organelle", "narrower"),  # part_of then is_a
        ("cytoplasm", "mito", "broader"),
        ("ims", "matrix", None),  # siblings
        ("nucleus", "mito", None),  # has_part is not followed
        ("mito", "nucleus", None),
        ("process", "cell", "unresolved"),  # wrong entity type
        ("unknown", "mito", "unresolved"),
        ("old", "cell", "unresolved"),  # obsolete: its axiom is ignored
    ],
)
def test_relate(hierarchy: ContextHierarchy, record: str, query: str, expected: str | None) -> None:
    assert hierarchy.relate("compartment_id", cc(record), cc(query)) == expected


def test_cross_type_axiom_and_unfollowed_relation_are_not_used(
    hierarchy: ContextHierarchy,
) -> None:
    assert cc("process") not in hierarchy.ancestors(cc("matrix"))
    summary = hierarchy.summary()
    assert summary["axioms_used"] == {PART_OF: 7, "subclass_of": 1}
    assert summary["axioms_skipped"] == {
        "cross_type": 1,
        "obsolete_term": 1,
        "relation_not_followed": 1,
    }
    assert summary["unused_followed_relation_ids"] == []
    assert summary["terms"] == {"cellular_component": 10}
    assert summary["obsolete_terms"] == 1
    assert summary["followed_relation_ids"] == [PART_OF]
    assert summary["sources"] == ["synthetic@0.1.0"]


def test_cycles_terminate(hierarchy: ContextHierarchy) -> None:
    assert hierarchy.ancestors(cc("loop-a")) == {cc("loop-b")}
    assert hierarchy.relate("compartment_id", cc("loop-a"), cc("loop-b")) == "narrower"


@pytest.mark.parametrize(
    ("field", "term", "message"),
    [
        ("cell_type_id", cc("mito"), "no hierarchy expansion"),
        ("compartment_id", "example:cc-missing", "not a term"),
        ("compartment_id", cc("process"), "not a cellular_component"),
        ("compartment_id", cc("old"), "obsolete"),
    ],
)
def test_query_term_checks(
    hierarchy: ContextHierarchy, field: str, term: str, message: str
) -> None:
    with pytest.raises(HierarchyError, match=message):
        hierarchy.check_query_term(field, term)


def test_context_query_expand_validation() -> None:
    with pytest.raises(ValueError, match="unknown context fields"):
        ContextQuery(compartment_id=cc("mito"), expand=("organ_id",))
    with pytest.raises(ValueError, match="must have a query value"):
        ContextQuery(expand=("compartment_id",))
    with pytest.raises(ValueError, match="duplicate"):
        ContextQuery(compartment_id=cc("mito"), expand=("compartment_id", "compartment_id"))


def _query(name: str, mode: ContextMode = ContextMode.STRICT, expand: bool = True) -> ContextQuery:
    return ContextQuery(
        compartment_id=cc(name), mode=mode, expand=("compartment_id",) if expand else ()
    )


def test_match_context_unresolved_and_invalid_query(hierarchy: ContextHierarchy) -> None:
    unresolved = match_context(Context(compartment_id=cc("old")), _query("mito"), hierarchy)
    assert unresolved.reasons == ("unresolved:compartment_id",)
    permissive = _query("mito", ContextMode.PERMISSIVE)
    still = match_context(Context(compartment_id="example:cc-x"), permissive, hierarchy)
    assert still.reasons == ("unresolved:compartment_id",)
    with pytest.raises(HierarchyError, match="obsolete"):
        match_context(Context(), _query("old"), hierarchy)
    with pytest.raises(HierarchyError, match="no hierarchy expansion"):
        match_context(Context(), ContextQuery(taxon_id=HUMAN, expand=("taxon_id",)), hierarchy)


def test_match_context_semantics(hierarchy: ContextHierarchy) -> None:
    narrower = match_context(Context(compartment_id=cc("matrix")), _query("mito"), hierarchy)
    assert narrower.matched and narrower.expanded_fields == ("compartment_id",)
    broader = match_context(Context(compartment_id=cc("cytoplasm")), _query("mito"), hierarchy)
    assert not broader.matched and broader.reasons == ("broader:compartment_id",)
    permissive = _query("mito", ContextMode.PERMISSIVE)
    labeled = match_context(Context(compartment_id=cc("cytoplasm")), permissive, hierarchy)
    assert labeled.matched and labeled.broader_fields == ("compartment_id",)
    sibling = match_context(Context(compartment_id=cc("ims")), _query("matrix"), hierarchy)
    assert sibling.reasons == ("incompatible:compartment_id",)
    exact = match_context(Context(compartment_id=cc("matrix")), _query("mito", expand=False))
    assert exact.reasons == ("incompatible:compartment_id",)  # no implicit expansion
    unknown = match_context(Context(), _query("mito"), hierarchy)
    assert unknown.reasons == ("unknown:compartment_id",)
    with pytest.raises(ValueError, match="requires a context hierarchy"):
        match_context(Context(), _query("mito"))


@pytest.fixture(scope="module")
def registry() -> PredicateRegistry:
    return PredicateRegistry.load(FIXTURES / "predicates.jsonl")


def _dataset_with(compartments: dict[str, str], negative: dict[str, str] | None = None) -> Dataset:
    """Fixture dataset + copies of ``example:as-002`` (sensor -> kin1 activity, +1).

    ``compartments`` maps assertion ids to compartments; ``negative`` adds opposite-sign
    copies (``negatively_regulates``, -1) the same way.
    """
    ds, quarantine = load_dataset(FIXTURES)
    assert quarantine == []
    template = json.loads((FIXTURES / "assertions.jsonl").read_text("utf-8").splitlines()[1])
    records = {k: list(v) for k, v in ds.records.items()}
    items = [(k, v, 1) for k, v in compartments.items()]
    items += [(k, v, -1) for k, v in (negative or {}).items()]
    for assertion_id, compartment, sign in items:
        data = copy.deepcopy(template)
        data["assertion_id"] = assertion_id
        if sign < 0:
            data["predicate_id"] = "example:negatively_regulates"
            data["qualifiers"]["sign"] = -1
        data["context"] = {"taxon_id": HUMAN, "compartment_id": cc(compartment)}
        records["assertion"].append(
            LoadedRecord("assertion", Assertion.model_validate(data), "test")
        )
    return Dataset(records=records)


def _outcomes(projection: CausalProjection) -> dict[str, Any]:
    out: dict[str, Any] = {e.assertion_id: e.flags for e in projection.edges}
    out.update({x.assertion_id: x.reasons for x in projection.exclusions})
    return out


DATA = {"example:h-mito": "mito", "example:h-matrix": "matrix", "example:h-cyto": "cytoplasm"}


def test_projection_strict_expansion(
    registry: PredicateRegistry, hierarchy: ContextHierarchy
) -> None:
    query = ContextQuery(taxon_id=HUMAN, compartment_id=cc("mito"), expand=("compartment_id",))
    projection = project_causal(_dataset_with(DATA), registry, ProjectionPolicy(query), hierarchy)
    out = _outcomes(projection)
    assert "context_expanded:compartment_id" not in out["example:h-mito"]
    assert "context_expanded:compartment_id" in out["example:h-matrix"]
    assert out["example:h-cyto"] == ("broader:compartment_id",)
    assert "expanded by ontology hierarchy" in projection.notes[0]
    assert projection.hierarchy is hierarchy


def test_projection_permissive_labels_broader(
    registry: PredicateRegistry, hierarchy: ContextHierarchy
) -> None:
    query = ContextQuery(
        taxon_id=HUMAN,
        compartment_id=cc("mito"),
        mode=ContextMode.PERMISSIVE,
        expand=("compartment_id",),
    )
    projection = project_causal(_dataset_with(DATA), registry, ProjectionPolicy(query), hierarchy)
    assert "broader_context:compartment_id" in _outcomes(projection)["example:h-cyto"]
    assert "broader values are included" in projection.notes[0]


def test_projection_without_expansion_is_exact(
    registry: PredicateRegistry, hierarchy: ContextHierarchy
) -> None:
    query = ContextQuery(taxon_id=HUMAN, compartment_id=cc("mito"))
    projection = project_causal(_dataset_with(DATA), registry, ProjectionPolicy(query))
    out = _outcomes(projection)
    assert out["example:h-matrix"] == ("incompatible:compartment_id",)
    assert projection.hierarchy is None
    assert "compared exactly" in projection.notes[0]
    with pytest.raises(ValueError, match=r"only used with ContextQuery\.expand"):
        project_causal(_dataset_with(DATA), registry, ProjectionPolicy(query), hierarchy)


def _expanded(name: str) -> ProjectionPolicy:
    return ProjectionPolicy(
        ContextQuery(taxon_id=HUMAN, compartment_id=cc(name), expand=("compartment_id",))
    )


def test_conflicts_require_compatible_contexts(
    registry: PredicateRegistry, hierarchy: ContextHierarchy
) -> None:
    # Opposite signs in sibling sub-compartments are not a conflict ...
    siblings = _dataset_with({"example:h-pos": "matrix"}, {"example:h-neg": "ims"})
    projection = project_causal(siblings, registry, _expanded("mito"), hierarchy)
    assert {"example:h-pos", "example:h-neg"} <= {e.assertion_id for e in projection.edges}
    assert not any("example:h-pos" in c.positive for c in projection.conflicts)
    # ... but a claim for the whole mitochondrion can coincide with one in its matrix.
    nested = _dataset_with({"example:h-pos": "matrix"}, {"example:h-neg": "mito"})
    projection = project_causal(nested, registry, _expanded("mito"), hierarchy)
    conflict = next(c for c in projection.conflicts if "example:h-pos" in c.positive)
    assert "example:h-neg" in conflict.negative


def test_contests_require_compatible_contexts(
    registry: PredicateRegistry, hierarchy: ContextHierarchy
) -> None:
    def negated_in(compartment: str) -> Dataset:
        ds = _dataset_with({"example:h-pos": "matrix", "example:h-not": compartment})
        records = {k: list(v) for k, v in ds.records.items()}
        for i, item in enumerate(records["assertion"]):
            if item.record.assertion_id == "example:h-not":  # type: ignore[attr-defined]
                data = item.record.model_dump(mode="json")
                data["qualifiers"]["negated"] = True
                records["assertion"][i] = LoadedRecord(
                    "assertion", Assertion.model_validate(data), "test"
                )
        return Dataset(records=records)

    def contested(compartment: str) -> bool:
        projection = project_causal(negated_in(compartment), registry, _expanded("mito"), hierarchy)
        return any(c.assertion_id == "example:h-pos" for c in projection.contests)

    assert contested("matrix")
    assert contested("mito")  # the negation covers the whole mitochondrion
    assert not contested("ims")  # a negative finding elsewhere does not contest


def test_projection_rejects_unusable_expansion(
    registry: PredicateRegistry, hierarchy: ContextHierarchy
) -> None:
    dataset = _dataset_with({})
    expanded = ContextQuery(compartment_id=cc("mito"), expand=("compartment_id",))
    with pytest.raises(ValueError, match="requires a context hierarchy"):
        project_causal(dataset, registry, ProjectionPolicy(expanded))
    obsolete = ContextQuery(compartment_id=cc("old"), expand=("compartment_id",))
    with pytest.raises(HierarchyError, match="obsolete"):
        project_causal(dataset, registry, ProjectionPolicy(obsolete), hierarchy)


def _edge(assertion_id: str, source: str, target: str, compartment: str) -> CausalEdge:
    return CausalEdge(
        assertion_id=assertion_id,
        source=source,
        target=target,
        predicate_id="example:positively_regulates",
        sign=1,
        directness="direct",
        subject_variable="activity",
        object_variable="activity",
        epistemic_status="observed",
        context={"compartment_id": cc(compartment)},
        evidence_ids=(),
        inference_rule_id=None,
        inference_premise_ids=(),
        flags=(),
    )


def _chain(first: str, second: str, hierarchy: ContextHierarchy | None) -> CausalProjection:
    query = ContextQuery(compartment_id=cc("mito"), expand=("compartment_id",) if hierarchy else ())
    edges = (_edge("example:e1", "A", "B", first), _edge("example:e2", "B", "C", second))
    return CausalProjection(ProjectionPolicy(query), edges, (), (), (), (), hierarchy)


def test_paths_join_hierarchy_related_contexts_with_caveat(hierarchy: ContextHierarchy) -> None:
    result = find_paths(_chain("mito", "matrix", hierarchy), "A", "C")
    assert len(result.paths) == 1
    assert any("related by ontology hierarchy" in c for c in result.paths[0].caveats)
    assert find_paths(_chain("matrix", "mito", hierarchy), "A", "C").paths  # either order


def test_paths_prune_sibling_contexts_and_unexpanded_differences(
    hierarchy: ContextHierarchy,
) -> None:
    sibling = find_paths(_chain("matrix", "ims", hierarchy), "A", "C")
    assert sibling.paths == () and sibling.pruned_mixed_context == 1
    unexpanded = find_paths(_chain("mito", "matrix", None), "A", "C")
    assert unexpanded.paths == () and unexpanded.pruned_mixed_context == 1


def test_paths_caveat_expanded_and_broader_edges(hierarchy: ContextHierarchy) -> None:
    edges = (
        dataclasses.replace(
            _edge("example:e1", "A", "B", "matrix"), flags=("context_expanded:compartment_id",)
        ),
        dataclasses.replace(
            _edge("example:e2", "B", "C", "cytoplasm"), flags=("broader_context:compartment_id",)
        ),
    )
    query = ContextQuery(
        compartment_id=cc("mito"), mode=ContextMode.PERMISSIVE, expand=("compartment_id",)
    )
    projection = CausalProjection(ProjectionPolicy(query), edges, (), (), (), (), hierarchy)
    (path,) = find_paths(projection, "A", "C").paths
    text = " ".join(path.caveats)
    assert "matched via ontology hierarchy expansion" in text
    assert "broader context than queried" in text
    assert "related by ontology hierarchy" in text


def test_paths_keep_more_specific_context(hierarchy: ContextHierarchy) -> None:
    # matrix then mito keeps "matrix"; a third edge in ims must then be pruned.
    edges = (
        _edge("example:e1", "A", "B", "matrix"),
        _edge("example:e2", "B", "C", "mito"),
        _edge("example:e3", "C", "D", "ims"),
    )
    query = ContextQuery(compartment_id=cc("mito"), expand=("compartment_id",))
    projection = CausalProjection(ProjectionPolicy(query), edges, (), (), (), (), hierarchy)
    result = find_paths(projection, "A", "D")
    assert result.paths == () and result.pruned_mixed_context == 1


def _write_jsonl(path: Path, records: list[Any]) -> None:
    path.write_text("".join(canonical_json(canonical_dict(r)) + "\n" for r in records), "utf-8")


@pytest.fixture
def hierarchy_dir(tmp_path: Path) -> Path:
    directory = tmp_path / "hierarchy"
    directory.mkdir()
    _write_jsonl(directory / "entities.jsonl", _entities())
    _write_jsonl(directory / "ontology_relations.jsonl", _relations())
    rows = [json.loads(r) for r in (FIXTURES / "predicates.jsonl").read_text("utf-8").splitlines()]
    noncausal = next(r for r in rows if r["family"] != "causal")
    part_of = {**noncausal, "predicate_id": PART_OF, "label": "part of", "transitive": True}
    (tmp_path / "relations.jsonl").write_text(json.dumps(part_of) + "\n", "utf-8")
    return directory


def _cli_args(hierarchy_dir: Path, *extra: str) -> list[str]:
    return [
        "query",
        "paths",
        "--input",
        str(FIXTURES),
        "--predicates",
        str(FIXTURES / "predicates.jsonl"),
        "--source",
        "SENSOR",
        "--target",
        "example:process-output",
        "--taxon",
        HUMAN,
        "--relation-registry",
        str(hierarchy_dir.parent / "relations.jsonl"),
        *extra,
    ]


def test_cli_reports_hierarchy(hierarchy_dir: Path, capsys: pytest.CaptureFixture[str]) -> None:
    args = _cli_args(
        hierarchy_dir, "--compartment", cc("mito"), "--expand", "compartment", "--hierarchy"
    )
    assert cli.main([*args, str(hierarchy_dir)]) == 0
    out = json.loads(capsys.readouterr().out)
    report = out["context_hierarchy"]
    assert report["followed_relations"] == [{"label": "part of", "id": PART_OF}]
    assert report["axioms_used"] == {PART_OF: 7, "subclass_of": 1}
    assert len(report["relation_registry"]["sha256"]) == 64
    assert set(report["files"]) == {"entities.jsonl", "ontology_relations.jsonl"}
    assert out["policy"]["context"]["expand"] == ["compartment_id"]


def test_cli_without_expansion_reports_no_hierarchy(capsys: pytest.CaptureFixture[str]) -> None:
    args = _cli_args(Path("unused") / "x")
    assert cli.main(args) == 0
    assert json.loads(capsys.readouterr().out)["context_hierarchy"] is None


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        (["--compartment", cc("mito"), "--expand", "compartment"], "requires --hierarchy"),
        (["--expand", "compartment", "--hierarchy", "{h}"], "must have a query value"),
        (["--compartment", cc("old"), "--expand", "compartment", "--hierarchy", "{h}"], "obsolete"),
        (["--hierarchy", "{h}"], "only used with --expand"),
    ],
)
def test_cli_expansion_errors(
    hierarchy_dir: Path, capsys: pytest.CaptureFixture[str], extra: list[str], message: str
) -> None:
    args = _cli_args(hierarchy_dir, *[e.replace("{h}", str(hierarchy_dir)) for e in extra])
    assert cli.main(args) == 2
    assert message in capsys.readouterr().err


def test_cli_requires_followed_relation_in_registry(
    hierarchy_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    args = _cli_args(hierarchy_dir, "--compartment", cc("mito"), "--expand", "compartment")
    args[args.index("--relation-registry") + 1] = str(FIXTURES / "predicates.jsonl")
    assert cli.main([*args, "--hierarchy", str(hierarchy_dir)]) == 2
    assert "labeled 'part of'" in capsys.readouterr().err


def test_cli_rejects_relation_id_unknown_to_hierarchy(
    hierarchy_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    registry = hierarchy_dir.parent / "relations.jsonl"
    row = json.loads(registry.read_text("utf-8"))
    registry.write_text(json.dumps({**row, "predicate_id": "example:other_part_of"}) + "\n")
    args = _cli_args(hierarchy_dir, "--compartment", cc("mito"), "--expand", "compartment")
    assert cli.main([*args, "--hierarchy", str(hierarchy_dir)]) == 2
    assert "match no axiom" in capsys.readouterr().err
