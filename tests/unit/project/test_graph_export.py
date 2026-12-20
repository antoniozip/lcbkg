"""GraphML export of the causal and reaction projections (S3-01). Synthetic data only."""

from __future__ import annotations

import dataclasses
import json
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from lcbkg.cli import main
from lcbkg.contracts import Assertion, ReactionEvent
from lcbkg.contracts.predicate import PredicateRegistry
from lcbkg.project.causal import ProjectionPolicy, project_causal
from lcbkg.project.export import causal_graph, reaction_graph
from lcbkg.project.graphml import Graph, render_graphml
from lcbkg.query.context import ContextQuery
from lcbkg.validate.dataset import Dataset, load_dataset

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "synthetic_v0_1"
NS = "{http://graphml.graphdrawing.org/xmlns}"


@pytest.fixture(scope="module")
def ds() -> Dataset:
    return load_dataset(FIXTURES)[0]


@pytest.fixture(scope="module")
def preds() -> PredicateRegistry:
    return PredicateRegistry.load(FIXTURES / "predicates.jsonl")


def _events(ds: Dataset) -> list[ReactionEvent]:
    return [r for r in ds.of("reaction_event") if isinstance(r, ReactionEvent)]


def test_causal_edges_are_exactly_the_projection_edges(ds, preds) -> None:
    projection = project_causal(ds, preds, ProjectionPolicy(context=ContextQuery()))
    graph = causal_graph(ds, projection)
    assert sorted(e.id for e in graph.edges) == sorted(e.assertion_id for e in projection.edges)
    for edge in graph.edges:
        assert edge.data["sign"] in (1, -1)
        assert edge.data["assertion_id"] == edge.id
        assert edge.data["evidence_ids"]
    ids = {n.id for n in graph.nodes}
    assert all(e.source in ids and e.target in ids for e in graph.edges)
    assert graph.data["excluded_assertions"] == len(projection.exclusions)


def test_association_never_becomes_an_edge(ds, preds) -> None:
    graph = causal_graph(ds, project_causal(ds, preds))
    causal = {d.predicate_id for d in preds if d.family.value == "causal"}
    assert graph.edges and {e.data["predicate_id"] for e in graph.edges} <= causal


def test_reaction_graph_keeps_every_participant(ds) -> None:
    graph = reaction_graph(ds, capable_of="example:none", include_unproven=True)
    expected = sum(len(r.participants) for r in _events(ds))
    assert expected and len(graph.edges) == expected
    by_id = {n.id: n for n in graph.nodes}
    for event in _events(ds):
        assert by_id[event.event_id].data["direction"] == event.direction.value
        for p in event.participants:
            pair = (
                (event.event_id, p.entity_id)
                if p.role.value == "product"
                else (p.entity_id, event.event_id)
            )
            assert any(
                (e.source, e.target) == pair
                and e.data["role"] == p.role.value
                and e.data.get("stoichiometry") == p.stoichiometry
                and e.data.get("compartment_id") == p.compartment_id
                for e in graph.edges
            )


def test_unproven_events_are_left_out_and_counted(ds) -> None:
    graph = reaction_graph(ds, capable_of="example:none")
    unproven = {
        r.event_id for r in _events(ds) if r.epistemic_status.value in ("inferred", "hypothesis")
    }
    assert unproven and unproven.isdisjoint(n.id for n in graph.nodes)
    assert graph.data["unproven_events_left_out"] == len(unproven)


def test_catalyst_claims_become_edges_unless_negated(ds) -> None:
    base = next(a for a in ds.of("assertion") if isinstance(a, Assertion))
    claim = base.model_copy(
        update={
            "assertion_id": "example:as-cat",
            "subject_id": "example:protein-enzyme1",
            "predicate_id": "example:capable-of",
            "object_id": "example:rx-001",
        }
    )
    negated = claim.model_copy(
        update={
            "assertion_id": "example:as-cat-neg",
            "qualifiers": claim.qualifiers.model_copy(update={"negated": True}),
        }
    )
    records = {name: list(items) for name, items in ds.records.items()}
    wrapper = type(records["assertion"][0])
    for record in (claim, negated):
        records["assertion"].append(
            dataclasses.replace(records["assertion"][0], record=record)
            if dataclasses.is_dataclass(wrapper)
            else records["assertion"][0].model_copy(update={"record": record})
        )
    graph = reaction_graph(Dataset(records), capable_of="example:capable-of")
    assert [e.id for e in graph.edges if e.data["role"] == "capable_of"] == ["example:as-cat"]
    assert graph.data["skipped_catalyst_claims"] == ["negated=1"]


def test_cli_writes_a_traceable_graph(tmp_path, capsys) -> None:
    out = tmp_path / "g.graphml"
    code = main(
        ["project", "--kind", "causal", "--input", str(FIXTURES), "--output", str(out),
         "--predicates", str(FIXTURES / "predicates.jsonl"), "--taxon", "NCBITaxon:9606"]
    )  # fmt: skip
    assert code == 0
    graph = ET.parse(out).getroot()
    names = {k.get("attr.name") for k in graph.findall(f"{NS}key")}
    assert {"assertion_id", "evidence_ids", "input_files", "policy"} <= names
    assert json.loads(capsys.readouterr().out)["edges"] > 0


def test_taxon_absent_from_input_is_rejected(ds) -> None:
    with pytest.raises(ValueError, match="taxon"):
        reaction_graph(ds, capable_of="example:none", taxon_id="NCBITaxon:1")


def test_graphml_is_deterministic_parseable_and_escaped() -> None:
    graph = Graph(data={"note": "a<b & c"})
    graph.node("b", label="x\x00y")
    graph.node("a", label="<A>")
    graph.edge("e1", "a", "b", stoichiometry=2.0, flag=True, missing=None)
    text = render_graphml(graph)
    assert text == render_graphml(graph)
    root = ET.fromstring(text)
    body = root.find(f"{NS}graph")
    assert body is not None and body.get("edgedefault") == "directed"
    assert [n.get("id") for n in body.findall(f"{NS}node")] == ["a", "b"]
    keys = {k.get("attr.name"): k.get("attr.type") for k in root.findall(f"{NS}key")}
    assert keys["stoichiometry"] == "double" and keys["flag"] == "boolean"
    assert "missing" not in keys
    assert "xy" in text
