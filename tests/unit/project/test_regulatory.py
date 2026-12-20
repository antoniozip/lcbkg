"""Regulatory projection with one node per affected property (S3-02). Synthetic data only."""

from __future__ import annotations

import dataclasses
import json
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from lcbkg.cli import main
from lcbkg.contracts.predicate import PredicateRegistry
from lcbkg.contracts.vocab import EntityType
from lcbkg.project.causal import CausalProjection, Contest, project_causal
from lcbkg.project.export import causal_graph
from lcbkg.project.regulatory import regulatory_graph
from lcbkg.validate.dataset import Dataset, load_dataset

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "synthetic_v0_1"
PREDS = str(FIXTURES / "predicates.jsonl")
NS = "{http://graphml.graphdrawing.org/xmlns}"


@pytest.fixture(scope="module")
def ds() -> Dataset:
    return load_dataset(FIXTURES)[0]


@pytest.fixture(scope="module")
def base(ds) -> CausalProjection:
    return project_causal(ds, PredicateRegistry.load(Path(PREDS)))


def _claim(base, aid, source, target, obj, subj=None):
    return dataclasses.replace(
        base.edges[0],
        assertion_id=aid,
        source=source,
        target=target,
        object_variable=obj,
        subject_variable=subj,
    )


def _build(ds, base, edges, *, assume=False, types=None, contests=()):
    projection = dataclasses.replace(
        base, edges=tuple(edges), conflicts=(), contests=contests, node_types=types or {}
    )
    return regulatory_graph(ds, projection, assume_activity=assume)


def _links(graph):
    return [(e.source, e.target) for e in graph.edges if e.data["kind"] == "assumption"]


def _chain(base, variable):
    return [
        _claim(base, "x:1", "x:a", "x:b", variable),
        _claim(base, "x:2", "x:b", "x:c", "activity"),
    ]


def test_activity_and_amount_are_separate_nodes(ds, base) -> None:
    g = _build(
        ds,
        base,
        [
            _claim(base, "x:1", "x:a", "x:b", "activity"),
            _claim(base, "x:2", "x:c", "x:b", "abundance"),
        ],
    )
    assert {"x:b|activity", "x:b|abundance"} <= {n.id for n in g.nodes}


def test_nothing_is_chained_by_default(ds, base) -> None:
    g = _build(ds, base, _chain(base, "activity"))
    assert _links(g) == []
    assert not [e for e in g.edges if e.source.endswith("|activity")]
    assert g.data["assumption_links"] == 0 and g.data["claim_edges"] == 2


def test_assumption_link_is_labelled_and_needs_both_nodes(ds, base) -> None:
    g = _build(ds, base, _chain(base, "activity"), assume=True)
    assert _links(g) == [("x:b|activity", "x:b|unspecified")]
    link = next(e for e in g.edges if e.data["kind"] == "assumption")
    assert link.id == "assume:x:b" and link.data["sign"] == 1
    assert link.data["assumption"] == "acts_through_activity"
    assert "assertion_id" not in link.data and "evidence_ids" not in link.data
    assert g.data["assumption_links"] == 1


@pytest.mark.parametrize("variable", ["abundance", "concentration", "process_rate", None])
def test_only_activity_is_linked(ds, base, variable) -> None:
    g = _build(ds, base, _chain(base, variable), assume=True)
    assert _links(g) == []
    assert f"x:b|{variable or 'unknown'}" in {n.id for n in g.nodes}


def test_protein_family_is_never_linked(ds, base) -> None:
    g = _build(
        ds,
        base,
        _chain(base, "activity"),
        assume=True,
        types={"x:b": EntityType.PROTEIN_FAMILY},
    )
    assert _links(g) == []


def test_stated_source_property_is_used_without_self_link(ds, base) -> None:
    g = _build(
        ds,
        base,
        [
            _claim(base, "x:1", "x:a", "x:b", "activity"),
            _claim(base, "x:2", "x:b", "x:c", "activity", "activity"),
        ],
        assume=True,
    )
    assert [e.source for e in g.edges if e.id == "x:2"] == ["x:b|activity"]
    assert _links(g) == []


def test_self_regulation_and_empty_projection(ds, base) -> None:
    g = _build(ds, base, [_claim(base, "x:1", "x:a", "x:a", "activity")], assume=True)
    assert _links(g) == [("x:a|activity", "x:a|unspecified")]
    empty = _build(ds, base, [], assume=True)
    assert empty.nodes == [] and empty.edges == []


def test_disputed_claim_stays_marked(ds, base) -> None:
    g = _build(
        ds,
        base,
        _chain(base, "activity"),
        contests=(Contest("x:1", ("x:9",), ()),),
    )
    assert {e.id: e.data["disputed"] for e in g.edges} == {"x:1": True, "x:2": False}


def test_claims_and_nodes_carry_the_causal_export_attributes(ds, base) -> None:
    g = regulatory_graph(ds, base)
    causal = causal_graph(ds, base)
    expected = {e.id: e.data for e in causal.edges}
    assert {e.id: {k: v for k, v in e.data.items() if k != "kind"} for e in g.edges} == expected
    assert all("disputed" in d and "evidence_ids" in d for d in expected.values())
    by_entity = {n.id: n.data for n in causal.nodes}
    for node in g.nodes:
        assert node.id == f"{node.data['entity_id']}|{node.data['variable']}"
        rest = {k: v for k, v in node.data.items() if k not in ("entity_id", "variable")}
        assert rest == by_entity[node.data["entity_id"]]
    assert g.data["projection"] == "regulatory"
    for key in ("included_assertions", "excluded_assertions", "exclusion_reasons"):
        assert g.data[key] == causal.data[key]
    assert "assumption" in g.data["notes"] and "one cell" in g.data["notes"]


def test_reaction_event_target_is_an_event_node(ds, base) -> None:
    event_id = ds.of("reaction_event")[0].event_id
    g = _build(ds, base, [_claim(base, "x:1", "x:a", event_id, "process_rate")])
    node = next(n for n in g.nodes if n.id == f"{event_id}|process_rate")
    assert node.data["kind"] == "event" and node.data["entity_id"] == event_id


def _graph_data(path: Path) -> dict[str, str]:
    root = ET.parse(path).getroot()
    names = {k.get("id"): k.get("attr.name") for k in root.findall(f"{NS}key")}
    body = root.find(f"{NS}graph")
    assert body is not None
    return {names[d.get("key")]: d.text or "" for d in body.findall(f"{NS}data")}


def test_cli_is_deterministic_and_rejects_the_flag_elsewhere(tmp_path, capsys) -> None:
    common = ["--input", str(FIXTURES), "--predicates", PREDS]
    outs = [tmp_path / "1.graphml", tmp_path / "2.graphml"]
    for out in outs:
        args = ["project", "--kind", "regulatory", "--assume-activity", "--output", str(out)]
        assert main(args + common) == 0
    assert outs[0].read_bytes() == outs[1].read_bytes()
    assert json.loads(_graph_data(outs[0])["policy"])["assume_activity"] is True
    permissive = tmp_path / "p.graphml"
    args = ["project", "--kind", "regulatory", "--permissive", "--output", str(permissive)]
    assert main(args + common) == 0
    for kind in ("causal", "reaction"):
        out = tmp_path / f"{kind}.graphml"
        bad = ["project", "--kind", kind, "--assume-activity", "--output", str(out)]
        capsys.readouterr()
        assert main(bad + common) == 2
        assert "--assume-activity applies to --kind regulatory only" in capsys.readouterr().err
        assert not out.exists()
    plain = tmp_path / "c.graphml"
    assert main(["project", "--kind", "causal", "--output", str(plain), *common]) == 0
    assert "assume_activity" not in _graph_data(plain)["policy"]
