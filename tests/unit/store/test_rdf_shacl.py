"""Canonical <-> RDF round trip and SHACL validation (S1-01, gate G1)."""

from __future__ import annotations

from pathlib import Path

import pytest
from rdflib import RDF, Graph, Literal, URIRef

from lcbkg.contracts.canonical import canonical_dict
from lcbkg.store.rdf import LCBKG, VOCAB, RdfConversionError, from_graph, to_graph
from lcbkg.validate.dataset import Dataset, load_dataset
from lcbkg.validate.prefixes import PrefixRegistry
from lcbkg.validate.shacl import shacl_validate, shapes_turtle

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "synthetic_v0_1"
EX = "http://example.org/lcbkg/"


@pytest.fixture(scope="module")
def registry() -> PrefixRegistry:
    return PrefixRegistry.load()


@pytest.fixture(scope="module")
def dataset() -> Dataset:
    ds, quarantine = load_dataset(FIXTURES)
    assert quarantine == []
    return ds


@pytest.fixture(scope="module")
def shapes() -> Graph:
    return Graph().parse(data=shapes_turtle(), format="turtle")


@pytest.fixture
def graph(dataset: Dataset, registry: PrefixRegistry) -> Graph:
    return to_graph(dataset, registry)


def _canon(ds: Dataset, rtype: str) -> list[str]:
    return sorted(str(canonical_dict(r)) for r in ds.of(rtype))


@pytest.mark.parametrize(
    "rtype", ["entity", "assertion", "evidence", "reaction_event", "mapping", "model_assumption"]
)
def test_round_trip_is_lossless(
    dataset: Dataset, graph: Graph, registry: PrefixRegistry, rtype: str
) -> None:
    restored = from_graph(graph, registry)
    assert _canon(restored, rtype) == _canon(dataset, rtype)


def test_round_trip_through_turtle_text(
    graph: Graph, dataset: Dataset, registry: PrefixRegistry
) -> None:
    reparsed = Graph().parse(data=graph.serialize(format="turtle"), format="turtle")
    restored = from_graph(reparsed, registry)
    assert _canon(restored, "assertion") == _canon(dataset, "assertion")


@pytest.mark.scientific
def test_assertion_does_not_emit_unqualified_triple(graph: Graph) -> None:
    # A bare subject-predicate-object triple would drop context and qualifiers.
    assert (URIRef(EX + "protein-sensor"), URIRef(EX + "associated_with"), None) not in graph
    assert (URIRef(EX + "as-004"), RDF.type, LCBKG.Assertion) in graph


def test_enum_values_are_iris(graph: Graph) -> None:
    status = VOCAB["EpistemicStatus.inferred"]
    assert any(graph.subjects(LCBKG.epistemic_status, status))


def test_unknown_property_rejected(graph: Graph, registry: PrefixRegistry) -> None:
    graph.add((URIRef(EX + "as-001"), LCBKG.confidence, Literal(0.9)))
    with pytest.raises(RdfConversionError, match="unknown properties"):
        from_graph(graph, registry)


def test_multiple_values_for_scalar_rejected(graph: Graph, registry: PrefixRegistry) -> None:
    graph.add((URIRef(EX + "as-001"), LCBKG.subject_id, URIRef(EX + "chem-a")))
    with pytest.raises(RdfConversionError, match="2 values"):
        from_graph(graph, registry)


def test_shapes_are_deterministic_and_parse(shapes: Graph) -> None:
    assert shapes_turtle() == shapes_turtle()
    assert len(shapes) > 100


def test_fixture_graph_conforms(graph: Graph, shapes: Graph) -> None:
    conforms, report = shacl_validate(graph, shapes)
    assert conforms, report


def test_shacl_detects_missing_evidence_node(graph: Graph, shapes: Graph) -> None:
    graph.remove((URIRef(EX + "ev-001"), None, None))
    conforms, report = shacl_validate(graph, shapes)
    assert not conforms and "Evidence" in report


def test_shacl_detects_closed_shape_violation(graph: Graph, shapes: Graph) -> None:
    graph.add((URIRef(EX + "as-001"), LCBKG.confidence, Literal(0.9)))
    assert not shacl_validate(graph, shapes)[0]


@pytest.mark.scientific
def test_shacl_semantic_rule_curated_needs_evidence(graph: Graph, shapes: Graph) -> None:
    graph.remove((URIRef(EX + "as-001"), LCBKG.evidence_ids, None))
    conforms, report = shacl_validate(graph, shapes)
    assert not conforms and "require evidence_ids" in report


@pytest.mark.scientific
def test_shacl_semantic_rule_species_needs_taxon(graph: Graph, shapes: Graph) -> None:
    graph.remove((URIRef(EX + "protein-kin1"), LCBKG.taxon_id, None))
    conforms, report = shacl_validate(graph, shapes)
    assert not conforms and "require taxon_id" in report


def test_shacl_accepts_process_without_taxon(graph: Graph, shapes: Graph) -> None:
    node = URIRef(EX + "process-output")
    assert (node, LCBKG.taxon_id, None) not in graph
    assert shacl_validate(graph, shapes)[0]


# --- review follow-ups (S1-01 code review) ------------------------------------


def _with_evidence_values(dataset: Dataset, values: list[float]) -> Dataset:
    from lcbkg.contracts import Evidence
    from lcbkg.validate.dataset import LoadedRecord

    first = dataset.records["evidence"][0].record
    assert isinstance(first, Evidence)
    measurements = [{"quantity": f"q{i}", "value": v} for i, v in enumerate(values)]
    record = Evidence.model_validate(
        {**first.model_dump(mode="json"), "measurements": measurements}
    )
    out = Dataset()
    out.records["evidence"] = [LoadedRecord("evidence", record, "test")]
    return out


def test_ntriples_round_trip_preserves_float_precision(
    dataset: Dataset, registry: PrefixRegistry
) -> None:
    from lcbkg.store.rdf import parse, serialize

    values = [0.1 + 0.2, 6.02214076e23, 123456789.12345679, 1e-300]
    ds = _with_evidence_values(dataset, values)
    text = serialize(to_graph(ds, registry))
    assert serialize(to_graph(ds, registry)) == text  # deterministic labels, no canon pass
    from rdflib.compare import isomorphic

    assert isomorphic(parse(text), to_graph(ds, registry))
    assert serialize(parse(text), canonicalize=True) == serialize(
        to_graph(ds, registry), canonicalize=True
    )
    restored = from_graph(parse(text), registry)
    got = sorted(m.value for m in restored.of("evidence")[0].measurements)  # type: ignore[attr-defined]
    assert got == sorted(values)


def test_shacl_reaction_needs_evidence(graph: Graph, shapes: Graph) -> None:
    graph.remove((URIRef(EX + "rx-001"), LCBKG.evidence_ids, None))
    conforms, report = shacl_validate(graph, shapes)
    assert not conforms and "require evidence_ids" in report


@pytest.mark.scientific
def test_shacl_inferred_needs_inference(graph: Graph, shapes: Graph) -> None:
    graph.remove((URIRef(EX + "as-009"), LCBKG.inference, None))
    conforms, report = shacl_validate(graph, shapes)
    assert not conforms and "inference record" in report


def test_import_rejects_foreign_subjects(graph: Graph, registry: PrefixRegistry) -> None:
    graph.add((URIRef(EX + "stray"), LCBKG.label, Literal("x")))
    with pytest.raises(RdfConversionError, match="not part of any record"):
        from_graph(graph, registry)


def test_import_rechecks_contracted_curies(graph: Graph, registry: PrefixRegistry) -> None:
    bad = URIRef("http://purl.obolibrary.org/obo/GO_abc")
    for s, _, o in list(graph.triples((None, LCBKG.compartment_id, None))):
        graph.remove((s, LCBKG.compartment_id, o))
        graph.add((s, LCBKG.compartment_id, bad))
    with pytest.raises(RdfConversionError, match="local_id_pattern_mismatch"):
        from_graph(graph, registry)


def test_import_rejects_unregistered_namespace(graph: Graph, registry: PrefixRegistry) -> None:
    graph.remove((URIRef(EX + "as-001"), LCBKG.subject_id, None))
    graph.add((URIRef(EX + "as-001"), LCBKG.subject_id, URIRef("http://unknown.org/x")))
    with pytest.raises(RdfConversionError, match="no registered namespace"):
        from_graph(graph, registry)


def test_import_rejects_record_on_blank_node(graph: Graph, registry: PrefixRegistry) -> None:
    from rdflib import BNode

    graph.add((BNode(), RDF.type, LCBKG.Assertion))
    with pytest.raises(RdfConversionError, match="blank node"):
        from_graph(graph, registry)
