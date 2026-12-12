"""Inferred SIGNOR phenotype -> GO process bridge claims (S2-02f, ADR 0011 decision 4-6)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import HUMAN, dataset, entity, premise

from lcbkg import cli
from lcbkg.contracts import Assertion, Entity
from lcbkg.contracts.predicate import PredicateRegistry
from lcbkg.contracts.vocab import (
    Directness,
    EntityType,
    EpistemicStatus,
    MappingRelation,
    VariableKind,
)
from lcbkg.derive.phenotype_bridge import (
    RULE_ID,
    BridgeResult,
    derive_phenotype_bridge,
    impact_counts,
)
from lcbkg.derive.phenotype_map import load_phenotype_map
from lcbkg.project.causal import ProjectionPolicy, project_causal
from lcbkg.query.context import ContextQuery
from lcbkg.sources.output import write_dataset
from lcbkg.validate.checks import validate_dataset
from lcbkg.validate.dataset import Dataset
from lcbkg.validate.prefixes import PrefixRegistry

REPO = Path(__file__).resolve().parents[3]
REGISTRY = REPO / "ontologies" / "predicates" / "lcbkg_predicates.jsonl"
P, C, G1 = "uniprot:Q9ZZZ1", "signor:SIGNOR-C1", "GO:0000001"
PH1, PH2, PH3 = (f"signor:SIGNOR-PH{i}" for i in (1, 2, 3))
ROWS = [
    "SIGNOR-PH1\tSynthetic_phenotype_1\texact\tGO:0000001\tsynthetic process one"
    "\tname_label;agent_judgement\tsame process\tunreviewed\t\t",
    "SIGNOR-PH2\tSynthetic_phenotype_2\tclose\tGO:0000002\tsynthetic process two"
    "\tagent_judgement\tnarrower\tunreviewed\t\t",
    "SIGNOR-PH3\tSynthetic_phenotype_3\tnone\t\t\tagent_judgement\tan outcome\tunreviewed\t\t",
]


@pytest.fixture(scope="module")
def registry() -> PredicateRegistry:
    return PredicateRegistry.load(REGISTRY)


def _pid(registry: PredicateRegistry, label: str) -> str:
    return next(d.predicate_id for d in registry if d.label == label)


@pytest.fixture
def signor(registry: PredicateRegistry, signor_phenotypes: list[Entity]) -> Dataset:
    influences = _pid(registry, "causally influences")
    pairs = [
        premise(P, PH1, influences, sign=1),  # derives +1
        premise(C, PH1, influences, sign=-1),  # derives -1
        premise(P, PH2, influences, sign=1),  # not_exact
        premise(P, PH1, influences, sign=None, negated=True),  # negated
        premise(C, PH1, influences, sign=None),  # unsigned
        premise(G1, PH1, influences, sign=1),  # subject_outside_domain
        premise(PH3, P, influences, sign=1),  # phenotype as subject: not a premise
    ]
    return dataset(
        entity(P, EntityType.PROTEIN, "synthetic protein", taxon_id=HUMAN),
        entity(C, EntityType.PROTEIN_COMPLEX, "synthetic complex", taxon_id=HUMAN),
        *signor_phenotypes,
        *(record for pair in pairs for record in pair),
    )


@pytest.fixture
def result(
    signor: Dataset, go: Dataset, registry: PredicateRegistry, write_table: Callable[..., Path]
) -> BridgeResult:
    table = load_phenotype_map(write_table(ROWS), signor, go)
    return derive_phenotype_bridge(signor, go, table, registry)


def _premise(signor: Dataset, subject: str, sign: int) -> Assertion:
    return next(
        a
        for a in signor.of("assertion")
        if isinstance(a, Assertion)
        and (a.subject_id, a.object_id, a.qualifiers.sign) == (subject, PH1, sign)
        and not a.qualifiers.negated
    )


@pytest.mark.scientific
def test_exact_signed_premises_become_inferred_process_claims(
    result: BridgeResult, signor: Dataset, registry: PredicateRegistry
) -> None:
    bridge = _pid(registry, "acts upstream of or within")
    assert len(result.assertions) == 2
    by_subject = {a.subject_id: a for a in result.assertions}
    for subject, sign in ((P, 1), (C, -1)):
        derived, source = by_subject[subject], _premise(signor, subject, sign)
        assert (derived.predicate_id, derived.object_id) == (bridge, G1)
        assert derived.qualifiers.sign == sign
        assert derived.qualifiers.object_variable is VariableKind.PROCESS_RATE
        assert derived.qualifiers.subject_variable is None
        assert derived.qualifiers.directness is Directness.UNKNOWN
        assert derived.qualifiers.epistemic_status is EpistemicStatus.INFERRED
        assert derived.inference is not None
        assert derived.inference.rule_id == RULE_ID
        assert derived.inference.premise_ids == (source.assertion_id,)
        assert derived.context == source.context
        assert derived.evidence_ids == source.evidence_ids
        assert derived.assertion_id.startswith("lcbkg:a-")


@pytest.mark.scientific
def test_non_exact_negated_unsigned_and_out_of_domain_are_skipped(result: BridgeResult) -> None:
    # Review Focus 3 and 4
    assert result.coverage["skipped"] == {
        "negated": 1,
        "not_exact": 1,
        "subject_outside_domain": 1,
        "unsigned": 1,
    }
    assert result.coverage["derived"] == 2
    assert result.coverage["rows_by_relation"] == {"close": 1, "exact": 1, "none": 1}


def test_mapping_records_cover_every_row_and_are_labelled_unreviewed(result: BridgeResult) -> None:
    relations = {m.subject_id: m.relation for m in result.mappings}
    assert relations == {
        PH1: MappingRelation.EXACT,
        PH2: MappingRelation.CLOSE,
        PH3: MappingRelation.UNRESOLVED,
    }
    assert all(m.justification and m.justification.startswith("agent-proposed, unreviewed")
               for m in result.mappings)  # fmt: skip
    assert {m.object_id for m in result.mappings} == {G1, "GO:0000002", None}
    assert len({m.mapping_version for m in result.mappings}) == 1


def _write(path: Path, ds: Dataset) -> Path:
    write_dataset(path, {k: list(ds.of(k)) for k in ("entity", "assertion", "evidence")}, [], {})
    return path


def test_cli_is_deterministic(  # Review Focus 5
    signor: Dataset, go: Dataset, write_table: Callable[..., Path], tmp_path: Path
) -> None:
    table = write_table(ROWS)
    sdir, gdir = _write(tmp_path / "signor", signor), _write(tmp_path / "go", go)
    outs = []
    for name in ("a", "b"):
        out = tmp_path / name
        args = ["derive", "signor-phenotype-go", "--signor", str(sdir), "--go", str(gdir)]
        args += ["--identity", str(sdir)]  # proteins of the synthetic set are in it
        assert cli.main([*args, "--mapping", str(table), "--output", str(out)]) == 0
        outs.append(out)
    files = sorted(p.name for p in outs[0].iterdir())
    assert {"assertions.jsonl", "mappings.jsonl", "coverage.json"} <= set(files)
    for name in files:
        assert (outs[0] / name).read_bytes() == (outs[1] / name).read_bytes(), name


def test_derived_dataset_validates_with_its_inputs(
    signor: Dataset, go: Dataset, result: BridgeResult
) -> None:
    combined = Dataset()
    for ds in (signor, go):
        for kind, items in ds.records.items():
            combined.records[kind].extend(items)
    extra = dataset(*result.assertions, *result.mappings)
    for kind, items in extra.records.items():
        combined.records[kind].extend(items)
    report = validate_dataset(combined, PrefixRegistry.load())
    assert report.quarantined == []


@pytest.mark.scientific
def test_strict_default_excludes_bridges_and_include_inferred_admits_them_flagged(
    signor: Dataset, go: Dataset, result: BridgeResult, registry: PredicateRegistry
) -> None:
    combined = Dataset()
    for ds in (signor, go, dataset(*result.assertions)):
        for kind, items in ds.records.items():
            combined.records[kind].extend(items)
    ids = {a.assertion_id for a in result.assertions}
    strict = project_causal(combined, registry, ProjectionPolicy(ContextQuery(taxon_id=HUMAN)))
    assert not ids & {e.assertion_id for e in strict.edges}
    assert all("inferred_excluded" in x.reasons for x in strict.exclusions if x.assertion_id in ids)
    inferred = project_causal(
        combined,
        registry,
        ProjectionPolicy(ContextQuery(taxon_id=HUMAN), include_inferred=True),
    )
    edges = {e.assertion_id: e for e in inferred.edges if e.assertion_id in ids}
    assert set(edges) == ids
    assert all(
        "inferred" in e.flags and e.object_variable == "process_rate" for e in edges.values()
    )


@pytest.mark.scientific
def test_subject_types_come_from_identity_datasets(
    registry: PredicateRegistry,
    signor_phenotypes: list[Entity],
    go: Dataset,
    write_table: Callable[..., Path],
) -> None:
    """Proteins live in the UniProt identity datasets, not in SIGNOR (real-data regression)."""
    influences = _pid(registry, "causally influences")
    assertion, evidence = premise(P, PH1, influences, sign=1)
    signor = dataset(*signor_phenotypes, assertion, evidence)  # no protein entity here
    identity = dataset(entity(P, EntityType.PROTEIN, "synthetic protein", taxon_id=HUMAN))
    table = load_phenotype_map(write_table(ROWS), signor, go)
    without = derive_phenotype_bridge(signor, go, table, registry)
    assert without.assertions == []
    assert without.coverage["skipped"] == {"subject_type_unknown": 1}  # never hidden
    result = derive_phenotype_bridge(signor, go, table, registry, identity=(identity,))
    assert [a.subject_id for a in result.assertions] == [P]
    assert result.coverage["inputs"]["identity"] == []  # no manifests in the synthetic set


@pytest.mark.scientific
def test_chemical_subjects_are_outside_the_bridge_domain(
    registry: PredicateRegistry,
    signor_phenotypes: list[Entity],
    go: Dataset,
    write_table: Callable[..., Path],
) -> None:
    """RO's bridge relation means "enables a function"; a chemical never does (review I-1)."""
    chem = "CHEBI:99999"
    assertion, evidence = premise(chem, PH1, _pid(registry, "causally influences"), sign=1)
    signor = dataset(
        entity(chem, EntityType.CHEMICAL_ENTITY, "synthetic chemical"),
        *signor_phenotypes,
        assertion,
        evidence,
    )
    table = load_phenotype_map(write_table(ROWS), signor, go)
    result = derive_phenotype_bridge(signor, go, table, registry)
    assert result.assertions == []
    assert result.coverage["skipped"] == {"subject_outside_domain": 1}


def _cli_inputs(
    signor: Dataset, go: Dataset, write_table: Callable[..., Path], tmp_path: Path
) -> dict[str, Path]:
    return {
        "signor": _write(tmp_path / "signor", signor),
        "go": _write(tmp_path / "go", go),
        "mapping": write_table(ROWS),
        "output": tmp_path / "out",
    }


def _run(paths: dict[str, Path]) -> int:
    args = ["derive", "signor-phenotype-go", "--signor", str(paths["signor"])]
    args += ["--go", str(paths["go"]), "--identity", str(paths.get("identity", paths["signor"]))]
    return cli.main([*args, "--mapping", str(paths["mapping"]), "--output", str(paths["output"])])


@pytest.mark.parametrize(
    ("breakage", "message"),
    [
        ("missing_identity", "entities.jsonl"),  # a mistyped --identity path
        ("quarantined_input", "quarantined"),
        ("bad_mapping", "signor_name"),
        ("existing_output", "derive failed"),
    ],
)
def test_cli_fails_loudly_on_bad_inputs(  # review I-2
    signor: Dataset,
    go: Dataset,
    write_table: Callable[..., Path],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    breakage: str,
    message: str,
) -> None:
    paths = _cli_inputs(signor, go, write_table, tmp_path)
    if breakage == "missing_identity":
        paths["identity"] = tmp_path / "no-such-dataset"
    elif breakage == "quarantined_input":
        with (paths["go"] / "entities.jsonl").open("a", encoding="utf-8") as handle:
            handle.write("\n")
    elif breakage == "bad_mapping":
        paths["mapping"] = write_table([ROWS[0].replace("Synthetic_phenotype_1", "Wrong_name")])
    else:
        assert _run(paths) == 0
    assert _run(paths) == 2
    assert message in capsys.readouterr().err


def _reviewed(rows: list[str], index: int, review: str) -> list[str]:
    out = list(rows)
    out[index] = out[index].replace("\tunreviewed\t\t", review)
    return out


@pytest.mark.scientific
def test_flagged_exact_row_derives_nothing(
    signor: Dataset, go: Dataset, registry: PredicateRegistry, write_table: Callable[..., Path]
) -> None:
    rows = _reviewed(ROWS, 0, "\tflagged\t2026-12-12\tunsure about the target")
    result = derive_phenotype_bridge(
        signor, go, load_phenotype_map(write_table(rows), signor, go), registry
    )
    assert result.assertions == []
    assert result.coverage["skipped"] == {"flagged": 5, "not_exact": 1}  # all 5 into PH1


def test_justification_states_review(
    signor: Dataset, go: Dataset, registry: PredicateRegistry, write_table: Callable[..., Path]
) -> None:
    rows = _reviewed(ROWS, 0, "\taccepted\t2026-12-12\t")
    rows = _reviewed(rows, 1, "\tflagged\t2026-12-11\twrong target")
    result = derive_phenotype_bridge(
        signor, go, load_phenotype_map(write_table(rows), signor, go), registry
    )
    why = {m.subject_id: m.justification or "" for m in result.mappings}
    assert why[PH1].startswith("agent-proposed, curator-reviewed 2026-12-12; evidence: ")
    assert why[PH2].startswith("agent-proposed, flagged by curator 2026-12-11: wrong target; ")
    assert why[PH3].startswith("agent-proposed, unreviewed; ")


def test_impact_counts(
    signor: Dataset, go: Dataset, registry: PredicateRegistry, write_table: Callable[..., Path]
) -> None:
    table = load_phenotype_map(write_table(ROWS), signor, go)
    counts = impact_counts(signor, go, table, registry)
    assert counts == {
        PH1: (2, 5),  # P +1 and C -1 would derive; negated, unsigned, GO subject would not
        PH2: (1, 1),  # eligible although the row is close
        PH3: (0, 0),
    }
