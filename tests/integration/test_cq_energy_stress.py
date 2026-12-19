"""Opt-in competency question CQ3 (S2-02d): energy stress (AMPK) -> autophagy, in human.

Runs on the store built by ``lcbkg build --config configs/energy_stress.toml --output
data/releases/energy-stress-s2-04c`` (UniProt 2026_04 human + rodents, SIGNOR Oct2026
resolved against ChEBI 258, GO 2026-08-05, ChEBI 258 subset re-seeded with Reactome,
Rhea 143, phenotype bridge, Reactome 98 curated events of all species).
Entities are addressed by their SIGNOR names. The expected answers were
hand-checked on 2026-12-10 against the SIGNOR release rows and the cited publications
(docs/reports/s2-02d-energy-stress.md). Results are candidate mechanisms from curated
records, not validated causal chains or net effects.

Skipped when the store or the SIGNOR snapshot is absent. Slow (store load).
"""

from __future__ import annotations

import csv
import io
import json
import os
from pathlib import Path
from typing import Any

import pytest

from lcbkg.contracts.predicate import PredicateRegistry
from lcbkg.contracts.vocab import PredicateFamily
from lcbkg.project.causal import CausalProjection, ProjectionPolicy, project_causal
from lcbkg.query.commands import load_input
from lcbkg.query.context import ContextMode, ContextQuery
from lcbkg.query.evidence import TraceIndex, edge_trace, target_exclusions
from lcbkg.query.lookup import EntityIndex
from lcbkg.query.paths import FAMILY_NODE_CAVEAT, find_paths
from lcbkg.sources.snapshot import SnapshotError, load_source_config, read_verified_text

pytestmark = [pytest.mark.integration, pytest.mark.slow, pytest.mark.scientific]

REPO = Path(__file__).resolve().parents[2]
#: ``LCBKG_CQ_STORE`` runs the questions on another store built from the same inputs
#: (e.g. release lcbkg-2026.12.0); relative paths resolve against the repository.
STORE = REPO / os.environ.get("LCBKG_CQ_STORE", "data/releases/energy-stress-s2-04c")
PREDICATES = REPO / "ontologies" / "predicates" / "lcbkg_predicates.jsonl"
HUMAN = "NCBITaxon:9606"
#: Content hash of the store (S2-04c: S2-03c plus Reactome 98 and the Reactome-seeded
#: ChEBI subset, ADR 0013); reproduced byte-identically by a second build (2026-12-14).
#: Earlier: S2-02d 821870bb...f419, S2-02e 202c94d5...732f, S2-02f/g 8db83c33...6b,
#: S2-03c bfca1fb2...3838.
CONTENT_HASH = "0f6385dffe98f676df7efccc5c6f4881d039e72c5e28d7c79952315976ad11bb"


@pytest.fixture(scope="module")
def world() -> dict[str, Any]:
    if not (STORE / "build_manifest.json").is_file():
        pytest.skip("energy-stress store not built")
    dataset, _ = load_input(STORE)
    predicates = PredicateRegistry.load(PREDICATES)
    index = EntityIndex(dataset)

    def one(label: str, entity_type: str) -> str:
        hits = [h for h in index.lookup(label).hits if h.entity_type == entity_type]
        assert len(hits) == 1, (label, hits)
        return hits[0].entity_id

    projections = {
        mode: project_causal(
            dataset, predicates, ProjectionPolicy(context=ContextQuery(taxon_id=HUMAN, mode=mode))
        )
        for mode in ContextMode
    }
    return {
        "dataset": dataset,
        "predicates": predicates,
        "trace": TraceIndex(dataset),
        "projections": projections,
        "ampk": one("AMPK", "protein_complex"),
        "mtorc1": one("mTORC1", "protein_complex"),
        "ulk1_complex": one("ULK1/Atg13/Fip200", "protein_complex"),
        "autophagy": one("Autophagy", "phenotype"),  # SIGNOR phenotype, not GO:0006914
    }


def _label(world: dict[str, Any], predicate_id: str) -> str:
    return str(world["predicates"].get(predicate_id).label)


def _records(world: dict[str, Any], edge: Any) -> dict[str, list[str]]:
    trace = edge_trace(edge, world["trace"])
    return {ev["source"]["record_id"]: ev["publication_ids"] for ev in trace["evidence"]}


def test_store_is_the_pinned_build() -> None:
    if not (STORE / "build_manifest.json").is_file():
        pytest.skip("energy-stress store not built")
    manifest = json.loads((STORE / "build_manifest.json").read_text("utf-8"))
    assert manifest["content_hash"] == CONTENT_HASH
    assert manifest["reason_codes"] == [{"code": "secondary_id_shared", "count": 2679}]
    if manifest["config"].get("shacl"):  # release lcbkg-2026.12.0 (ADR 0014): same records
        assert manifest["shacl_conforms"] is True and manifest["release_ready"] is True
        assert manifest["config"]["expected_quarantine"].keys() == {"secondary_id_shared"}
        assert manifest["unexpected_reason_codes"] == []
    else:  # analysis store: SHACL not run, so never release-ready
        assert manifest["release_ready"] is False and manifest["shacl_conforms"] is None


def test_signor_was_normalized_against_the_identity_in_the_store() -> None:
    coverage = REPO / "data" / "normalized" / "signor" / "Oct2026-chebi258" / "coverage.json"
    if not (STORE / "build_manifest.json").is_file() or not coverage.is_file():
        pytest.skip("store or normalized SIGNOR dataset not present")
    manifest = json.loads((STORE / "build_manifest.json").read_text("utf-8"))
    in_store = {
        f"{s['resource']}@{s['snapshot_id']}"
        for s in manifest["source_snapshots"]
        if s["resource"].startswith("UniProtKB")
    }
    used = set(json.loads(coverage.read_text("utf-8"))["identity_datasets"])
    assert used == in_store  # protein resolution and complex taxa match the built identity


def test_strict_ampk_inhibits_mtorc1_with_evidence(world: dict[str, Any]) -> None:
    strict: CausalProjection = world["projections"][ContextMode.STRICT]
    result = find_paths(strict, world["ampk"], world["mtorc1"], max_length=1)
    (path,) = result.paths
    (edge,) = path.edges
    assert _label(world, edge.predicate_id) == "directly negatively regulates activity of"
    assert (edge.sign, edge.directness, edge.object_variable) == (-1, "direct", "activity")
    assert edge.context == {"taxon_id": HUMAN}
    assert _records(world, edge) == {
        "SIGNOR-216430": ["pubmed:18439900"],  # primary study (AMPK phosphorylates raptor)
        "SIGNOR-216422": ["pubmed:20083114"],  # review
        "SIGNOR-209862": ["pubmed:23863160"],  # review
    }
    assert not path.disputed
    # Non-human assertions into mTORC1 (from any subject) are excluded by context. Two of
    # the six were recovered by S2-02e: a mouse AKT-family row (SIGNOR-252817) and a mouse
    # row on SMAD1/5/8/SMAD4, a complex with a family member (SIGNOR-256487).
    into = target_exclusions(strict, world["trace"], world["mtorc1"])
    assert into["by_reason"]["incompatible:taxon_id"] == 6


def test_strict_ampk_to_autophagy_is_empty_and_explained(world: dict[str, Any]) -> None:
    strict = world["projections"][ContextMode.STRICT]
    result = find_paths(strict, world["ampk"], world["autophagy"], max_length=3)
    assert result.paths == () and not result.truncated
    # Never through a family (ADR 0010): steps that would have continued through one.
    assert result.pruned_family_intermediate == 5
    two = find_paths(strict, world["ampk"], world["autophagy"], max_length=2)
    assert two.pruned_family_intermediate == 1  # AMPK -> FOXO, the only family next to AMPK
    assert not any(e.target == world["autophagy"] for e in strict.edges)  # nothing gets in
    into = target_exclusions(strict, world["trace"], world["autophagy"])
    assert into["included_into_target"] == 0
    # Every assertion into the phenotype states no affected variable (none is filled in).
    assert into["by_reason"] == {"affected_variable_unknown": 10, "unknown:taxon_id": 2}
    assert into["assertions"] == into["by_reason"]["affected_variable_unknown"] == 10
    assert sum(into["by_reason_set"].values()) == into["assertions"]
    # The label alone is ambiguous: a SIGNOR phenotype and a GO process share it.
    assert EntityIndex(world["dataset"]).lookup("Autophagy").ambiguous


def test_permissive_paths_are_flagged_and_not_composed(world: dict[str, Any]) -> None:
    permissive = world["projections"][ContextMode.PERMISSIVE]
    trace: TraceIndex = world["trace"]
    two = find_paths(permissive, world["ampk"], world["autophagy"], max_length=2)
    assert sorted([trace.label(n) for n in p.nodes] for p in two.paths) == [
        ["AMPK", "ULK1/Atg13/Fip200", "Autophagy"],
        ["AMPK", "mTORC1", "Autophagy"],
    ]
    for path in two.paths:
        last = path.edges[-1]
        assert _label(world, last.predicate_id) == "causally influences"
        assert "affected_variable_unknown" in last.flags
        assert path.composed_sign is None  # no net effect onto an unknown variable
        assert any("final edge is unknown" in c for c in path.caveats)
    signs = {tuple(trace.label(n) for n in p.nodes): [e.sign for e in p.edges] for p in two.paths}
    assert signs == {
        ("AMPK", "mTORC1", "Autophagy"): [-1, -1],
        ("AMPK", "ULK1/Atg13/Fip200", "Autophagy"): [1, 1],
    }
    via_mtorc1 = next(p for p in two.paths if world["mtorc1"] in p.nodes)
    assert _records(world, via_mtorc1.edges[1]) == {"SIGNOR-209922": ["pubmed:23863160"]}
    three = find_paths(permissive, world["ampk"], world["autophagy"], max_length=3)
    assert not three.truncated
    assert sorted(tuple(trace.label(n) for n in p.nodes) for p in three.paths) == sorted(
        [
            ("AMPK", "mTORC1", "Autophagy"),
            ("AMPK", "ULK1/Atg13/Fip200", "Autophagy"),
            ("AMPK", "mTORC1", "ULK1/Atg13/Fip200", "Autophagy"),
            ("AMPK", "ULK1/Atg13/Fip200", "mTORC1", "Autophagy"),
            (
                "AMPK",
                "Progestin and adipoQ receptor family member 3",
                "Vps34 Complex I",
                "Autophagy",
            ),
        ]
    )
    assert all(p.composed_sign is None for p in three.paths)
    unknown_context = [
        p for p in three.paths if any("unknown_context:taxon_id" in e.flags for e in p.edges)
    ]
    assert len(unknown_context) == 1  # labelled, never counted as human


def test_family_edges_next_to_ampk_are_family_level_claims(world: dict[str, Any]) -> None:
    """S2-02e: AMPK -> FOXO family, a strict one-edge answer with the family caveat.

    Six of its seven records cite one primary study on FOXO3 (PMID 17711846); the claim is
    stored on the FOXO family, never copied to its members (hand-checked 2026-12-11).
    """
    strict: CausalProjection = world["projections"][ContextMode.STRICT]
    trace: TraceIndex = world["trace"]
    foxo = next(
        e.target
        for e in strict.edges
        if e.source == world["ampk"] and trace.label(e.target) == "FOXO"
    )
    (path,) = find_paths(strict, world["ampk"], foxo, max_length=1).paths
    (edge,) = path.edges
    assert _label(world, edge.predicate_id) == "directly positively regulates activity of"
    assert FAMILY_NODE_CAVEAT in path.caveats
    records = _records(world, edge)
    assert len(records) == 7
    assert sum(pubs == ["pubmed:17711846"] for pubs in records.values()) == 6
    assert not any(
        a.predicate_id == edge.predicate_id and a.subject_id == world["ampk"]
        and a.evidence_ids == edge.evidence_ids and a.object_id != foxo
        for a in world["dataset"].of("assertion")
    )  # fmt: skip


def test_negative_controls_on_the_whole_strict_projection(world: dict[str, Any]) -> None:
    strict: CausalProjection = world["projections"][ContextMode.STRICT]
    predicates: PredicateRegistry = world["predicates"]
    assert strict.edges
    for edge in strict.edges:
        definition = predicates.get(edge.predicate_id)
        assert definition is not None and definition.family is PredicateFamily.CAUSAL
        assert edge.context.get("taxon_id") == HUMAN  # mouse/rat/unknown never in strict human
        assert edge.object_variable is not None  # variable-unknown edges excluded
        assert edge.sign in (-1, 1)  # 'unknown' effects never signed
    labels = {_label(world, e.predicate_id) for e in strict.edges}
    assert "molecularly interacts with" not in labels  # 'form complex' is not causal
    assert "causally influences" not in labels


def _raw_rows() -> dict[int, dict[str, str]]:
    config = load_source_config(REPO / "configs" / "sources" / "signor.toml")
    try:
        text = read_verified_text(config, REPO / "data" / "raw")
    except SnapshotError as exc:
        if "not found" in str(exc):
            pytest.skip("SIGNOR snapshot not present")
        raise
    reader = csv.DictReader(io.StringIO(text, newline=""), delimiter="\t")
    rows: dict[int, dict[str, str]] = {}
    for row in reader:
        rows[reader.line_num] = row  # end line of the row, as in the evidence pointer
    return rows


def test_every_evidence_on_the_answer_traces_to_its_release_row(world: dict[str, Any]) -> None:
    rows = _raw_rows()
    permissive = world["projections"][ContextMode.PERMISSIVE]
    paths = find_paths(permissive, world["ampk"], world["autophagy"], max_length=3).paths
    checked = 0
    edges = {e.assertion_id: e for p in paths for e in p.edges}
    for edge in edges.values():
        trace = edge_trace(edge, world["trace"])
        assert trace["evidence_missing"] == []
        assert len(trace["evidence"]) == len(edge.evidence_ids)  # nothing silently dropped
        for evidence in trace["evidence"]:
            source = evidence["source"]
            assert (source["resource"], source["version"]) == ("SIGNOR", "Oct2026")
            row = rows[int(source["pointer"].rsplit(":", 1)[1])]
            assert row["SIGNOR_ID"] == source["record_id"]
            assert evidence["annotations"]["EFFECT"] == [row["EFFECT"]]
            assert evidence["annotations"]["DIRECT"] == [row["DIRECT"]]
            tokens = [p.strip() for p in row["PMID"].replace("|", ";").split(";")]
            stated = {f"pubmed:{p}" for p in tokens if p.isdigit()}
            assert {i for i in evidence["publication_ids"] if i.startswith("pubmed:")} == stated
            taxon = row["TAX_ID"].strip()
            expected = None if taxon in ("", "-1") else f"NCBITaxon:{taxon}"
            assert evidence["context"].get("taxon_id") == expected
            assert evidence["supporting_text"] == (row["SENTENCE"].strip() or None)
            checked += 1
    assert checked >= 5


def test_include_inferred_reaches_the_go_process_through_flagged_bridges(
    world: dict[str, Any],
) -> None:
    """S2-02f (ADR 0011): strict human + include_inferred reaches GO:0006914 *autophagy*.

    Each path ends in an inferred bridge claim (acts upstream of or within, process rate)
    whose only premise is SIGNOR's phenotype claim; strict default answers are unchanged
    (the tests above). Hand-checked 2026-12-11 against the release rows.
    """
    autophagy = "GO:0006914"
    trace: TraceIndex = world["trace"]
    dataset = world["dataset"]
    projection = project_causal(
        dataset,
        world["predicates"],
        ProjectionPolicy(context=ContextQuery(taxon_id=HUMAN), include_inferred=True),
    )
    two = find_paths(projection, world["ampk"], autophagy, max_length=2)
    by_nodes = {tuple(trace.label(n) for n in p.nodes): p for p in two.paths}
    assert set(by_nodes) == {
        ("AMPK", "mTORC1", "autophagy"),
        ("AMPK", "ULK1/Atg13/Fip200", "autophagy"),
    }
    assertions = {a.assertion_id: a for a in dataset.of("assertion")}
    expected = {"mTORC1": ("SIGNOR-209922", -1), "ULK1/Atg13/Fip200": ("SIGNOR-209907", 1)}
    for nodes, path in by_nodes.items():
        bridge = path.edges[-1]
        record, sign = expected[nodes[1]]
        assert _label(world, bridge.predicate_id) == "acts upstream of or within"
        assert (bridge.sign, bridge.object_variable) == (sign, "process_rate")
        assert bridge.epistemic_status == "inferred" and "inferred" in bridge.flags
        (premise_id,) = bridge.inference_premise_ids
        premise = assertions[premise_id]
        assert premise.object_id == world["autophagy"]  # the SIGNOR phenotype claim
        assert premise.qualifiers.sign == sign
        assert set(_records(world, bridge)) == {record}
        assert path.composed_sign is None  # no subject variable at the join
    three = find_paths(projection, world["ampk"], autophagy, max_length=3)
    assert len(three.paths) == 4 and not three.truncated
    assert all("inferred" in p.edges[-1].flags for p in three.paths)
    assert not any(
        f.startswith("unknown_context") for p in three.paths for e in p.edges for f in e.flags
    )
