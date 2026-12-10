"""GO adapter tests on a synthetic GO-syntax fixture (S2-01b)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from lcbkg.contracts import Entity, OntologyRelation
from lcbkg.contracts.vocab import EntityType, OntologyAxiomType
from lcbkg.project.causal import ProjectionPolicy, project_causal
from lcbkg.sources.go import normalize_go
from lcbkg.sources.output import OutputError, write_dataset
from lcbkg.sources.snapshot import SourceConfig, build_manifest, fetch, read_verified_text
from lcbkg.validate.checks import validate_dataset
from lcbkg.validate.dataset import load_dataset
from lcbkg.validate.prefixes import PrefixRegistry

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "obo" / "go_mini.obo"


@pytest.fixture(scope="module")
def registry() -> PrefixRegistry:
    return PrefixRegistry.load()


@pytest.fixture
def result(tmp_path: Path, registry: PrefixRegistry):  # type: ignore[no-untyped-def]
    data = FIXTURE.read_bytes()
    config = SourceConfig(
        resource="GO",
        release="2099-01-01",
        url=FIXTURE.as_uri(),
        file_name="go.obo",
        sha256=hashlib.sha256(data).hexdigest(),
        size_bytes=len(data),
        data_version="releases/2099-01-01",
    )
    raw = tmp_path / "raw"
    fetch(config, raw, allow_file_url=True)
    manifest = build_manifest(config, raw, "go-obo/test")
    return normalize_go(read_verified_text(config, raw), config, registry, manifest), manifest


def _entities(res) -> dict[str, Entity]:  # type: ignore[no-untyped-def]
    return {e.entity_id: e for e in res.entities}


def test_terms_typed_by_namespace(result) -> None:  # type: ignore[no-untyped-def]
    res, _ = result
    entities = _entities(res)
    assert entities["GO:9999002"].entity_type is EntityType.CELLULAR_COMPONENT
    assert entities["GO:9999010"].entity_type is EntityType.BIOLOGICAL_PROCESS
    assert entities["GO:9999020"].entity_type is EntityType.MOLECULAR_ACTIVITY
    assert all(e.taxon_id is None for e in entities.values())  # species-neutral


def test_only_exact_synonyms_kept(result) -> None:  # type: ignore[no-untyped-def]
    res, _ = result
    assert _entities(res)["GO:9999002"].synonyms == ("synth organelle",)
    assert res.coverage["synonym_scope"] == {"EXACT": 1, "RELATED": 1}


def test_xrefs_normalized_or_dropped(result) -> None:  # type: ignore[no-untyped-def]
    res, _ = result
    assert set(_entities(res)["GO:9999020"].xrefs) == {
        "reactome:R-HSA-12345",
        "rhea:12345",
        "EC:2.7.11.1",
    }
    assert _entities(res)["GO:9999002"].xrefs == ()
    assert res.coverage["xref_not_kept"] == {"Wikipedia": 1}


def test_obsolete_term_kept_with_replacements(result) -> None:  # type: ignore[no-untyped-def]
    res, _ = result
    obsolete = _entities(res)["GO:9999030"]
    assert obsolete.obsolete
    assert (obsolete.replaced_by, obsolete.consider) == (("GO:9999010",), ("GO:9999011",))


@pytest.mark.scientific
def test_axioms_are_ontology_relations_not_assertions(result) -> None:  # type: ignore[no-untyped-def]
    res, _ = result
    triples = {(r.subject_id, r.axiom_type, r.relation_id, r.object_id) for r in res.relations}
    assert triples == {
        ("GO:9999002", OntologyAxiomType.SUBCLASS_OF, None, "GO:9999001"),
        ("GO:9999003", OntologyAxiomType.SUBCLASS_OF, None, "GO:9999001"),
        ("GO:9999003", OntologyAxiomType.EXISTENTIAL_RESTRICTION, "BFO:0000050", "GO:9999002"),
        ("GO:9999011", OntologyAxiomType.SUBCLASS_OF, None, "GO:9999010"),
        ("GO:9999011", OntologyAxiomType.EXISTENTIAL_RESTRICTION, "RO:0002211", "GO:9999010"),
    }
    assert all(r.ontology_relation_id.startswith("lcbkg:o-") for r in res.relations)
    assert res.coverage["not_imported_tag"]["intersection_of"] == 2


def test_alt_id_becomes_exact_mapping(result) -> None:  # type: ignore[no-untyped-def]
    res, _ = result
    (mapping,) = res.mappings
    assert (mapping.subject_id, mapping.relation.value, mapping.object_id) == (
        "GO:9999003",
        "exact",
        "GO:9999013",
    )
    assert mapping.source is not None and mapping.source.record_id == "GO:9999003"


def test_problem_terms_quarantined_whole(result) -> None:  # type: ignore[no-untyped-def]
    res, _ = result
    reasons = {q.record_id: q.reason_codes for q in res.quarantine}
    assert reasons == {
        "GO:9999040": ("unresolved_relation",),
        "GO:9999042": ("unknown_namespace",),
    }
    assert {"GO:9999040", "GO:9999042"}.isdisjoint(_entities(res))
    assert res.coverage["terms"] == {"input": 10, "accepted": 8, "quarantined": 2}
    # Quarantined terms do not contribute partial counts.
    assert "frobnicates" not in res.coverage.get("relationship", {})


def test_invalid_replacement_value_is_dropped_and_recorded(result) -> None:  # type: ignore[no-untyped-def]
    res, _ = result
    term = _entities(res)["GO:9999041"]
    assert term.obsolete and term.consider == ()
    assert res.coverage["dropped_values"] == [["GO:9999041", "consider", "GO:999"]]
    assert res.coverage["invalid_value_dropped"] == {"consider": 1}


def test_provenance_points_to_source_lines(result) -> None:  # type: ignore[no-untyped-def]
    res, manifest = result
    entity = _entities(res)["GO:9999003"]
    (source,) = entity.sources
    assert (source.source_name, source.source_version) == ("GO", "2099-01-01")
    assert source.raw_record_pointer == "go.obo:21"  # line of its [Term] header
    assert res.coverage["source"]["snapshot_id"] == manifest.snapshot_id


def test_written_dataset_validates_and_never_enters_causal_projection(
    result, tmp_path: Path, registry: PrefixRegistry
) -> None:  # type: ignore[no-untyped-def]
    res, manifest = result
    out = tmp_path / "normalized"
    write_dataset(
        out,
        {
            "entity": list(res.entities),
            "ontology_relation": list(res.relations),
            "mapping": list(res.mappings),
            "source_manifest": [manifest],
        },
        res.quarantine,
        res.coverage,
    )
    dataset, quarantine = load_dataset(out)
    report = validate_dataset(dataset, registry, prior_quarantine=quarantine)
    assert report.quarantined == []
    assert len(report.accepted.of("ontology_relation")) == 5
    from lcbkg.contracts.predicate import PredicateRegistry

    fixture_predicates = FIXTURE.parents[1] / "synthetic_v0_1" / "predicates.jsonl"
    projection = project_causal(
        report.accepted, PredicateRegistry.load(fixture_predicates), ProjectionPolicy()
    )
    assert projection.edges == ()  # class axioms (incl. 'regulates') are not causal claims
    with pytest.raises(OutputError, match="non-empty"):
        write_dataset(out, {}, [], {})
    coverage = json.loads((out / "coverage.json").read_text("utf-8"))
    assert coverage["terms"]["quarantined"] == 2


def test_dangling_axiom_target_is_quarantined_by_validation(
    result, tmp_path: Path, registry: PrefixRegistry
) -> None:  # type: ignore[no-untyped-def]
    res, _manifest = result
    kept = [e for e in res.entities if e.entity_id != "GO:9999001"]
    out = tmp_path / "normalized"
    write_dataset(out, {"entity": kept, "ontology_relation": list(res.relations)}, [], {})
    dataset, quarantine = load_dataset(out)
    report = validate_dataset(dataset, registry, prior_quarantine=quarantine)
    dangling = [q for q in report.quarantined if "dangling_reference" in q.reason_codes]
    assert len(dangling) == 2  # both is_a axioms pointing at the removed root


@pytest.mark.parametrize(
    ("overrides", "code"),
    [
        (
            {"axiom_type": "existential_restriction", "relation_id": None},
            "restriction_without_relation",
        ),
        ({"relation_id": "BFO:0000050"}, "relation_on_subclass_axiom"),
        ({"object_id": "GO:9999002"}, "self_axiom"),
    ],
)
def test_ontology_relation_invariants(overrides: dict[str, object], code: str) -> None:
    base = {
        "schema_version": "0.1.0",
        "ontology_relation_id": "lcbkg:o-" + "0" * 32,
        "subject_id": "GO:9999002",
        "axiom_type": "subclass_of",
        "object_id": "GO:9999001",
        "source": {"source_name": "GO", "source_version": "x", "record_id": "GO:9999002"},
    }
    with pytest.raises(ValidationError) as exc:
        OntologyRelation.model_validate({**base, **overrides})
    assert code in {e["type"] for e in exc.value.errors()}


def test_replacements_only_on_obsolete_entities() -> None:
    base = {
        "schema_version": "0.1.0",
        "entity_id": "GO:9999010",
        "entity_type": "biological_process",
        "ontological_level": "class",
        "sources": [{"source_name": "GO", "source_version": "x", "record_id": "GO:9999010"}],
        "replaced_by": ["GO:9999011"],
    }
    with pytest.raises(ValidationError, match="replacement_on_active_entity"):
        Entity.model_validate(base)
    with pytest.raises(ValidationError, match="self_replacement"):
        Entity.model_validate({**base, "obsolete": True, "replaced_by": ["GO:9999010"]})


# --- review follow-ups (S2-01b code review) ------------------------------------

HEADER = "format-version: 1.2\ndata-version: releases/2099-01-01\n\n"
TYPEDEFS = (
    "\n[Typedef]\nid: part_of\nname: part of\nxref: BFO:0000050\n"
    "\n[Typedef]\nid: regulates\nname: regulates\nxref: RO:0002211\n"
)


def _term(term_id: str, *lines: str, namespace: str = "biological_process") -> str:
    body = "\n".join(lines)
    return f"\n[Term]\nid: {term_id}\nname: t {term_id}\nnamespace: {namespace}\n{body}\n"


def _run(text: str, tmp_path: Path, registry: PrefixRegistry):  # type: ignore[no-untyped-def]
    path = tmp_path / "src.obo"
    path.write_text(text, encoding="utf-8")
    data = path.read_bytes()
    config = SourceConfig(
        resource="GO",
        release="2099-01-01",
        url=path.as_uri(),
        file_name="go.obo",
        sha256=hashlib.sha256(data).hexdigest(),
        size_bytes=len(data),
        data_version="releases/2099-01-01",
    )
    raw = tmp_path / "raw"
    fetch(config, raw, allow_file_url=True)
    manifest = build_manifest(config, raw, "go-obo/test")
    return normalize_go(read_verified_text(config, raw), config, registry, manifest)


def _reasons(res) -> dict[str | None, tuple[str, ...]]:  # type: ignore[no-untyped-def]
    return {q.record_id: q.reason_codes for q in res.quarantine}


@pytest.mark.scientific
def test_alt_id_that_is_a_primary_id_is_not_mapped(
    tmp_path: Path, registry: PrefixRegistry
) -> None:
    text = HEADER + _term("GO:9999001") + _term("GO:9999002", "alt_id: GO:9999001") + TYPEDEFS
    res = _run(text, tmp_path, registry)
    assert res.mappings == []
    assert [q.reason_codes for q in res.quarantine] == [("alt_id_is_primary",)]


@pytest.mark.scientific
def test_shared_alt_id_is_not_mapped(tmp_path: Path, registry: PrefixRegistry) -> None:
    text = (
        HEADER
        + _term("GO:9999001", "alt_id: GO:9999099")
        + _term("GO:9999002", "alt_id: GO:9999099")
        + TYPEDEFS
    )
    res = _run(text, tmp_path, registry)
    assert res.mappings == []
    assert sorted(q.reason_codes for q in res.quarantine) == [("alt_id_shared",)] * 2


def test_alt_id_mapping_uses_secondary_id_method(result) -> None:  # type: ignore[no-untyped-def]
    res, _ = result
    assert res.mappings[0].method.value == "source_secondary_id"


@pytest.mark.parametrize(
    ("line", "code"),
    [
        ('relationship: part_of GO:9999001 {all_only="true"}', "unsupported_axiom_modifier"),
        ("relationship: part_of GO:9999001 GO:9999003", "malformed_axiom"),
        ('is_a: GO:9999001 {source="x"}', "unsupported_axiom_modifier"),
        ("is_a: GO:9999001 GO:9999003", "malformed_axiom"),
    ],
)
def test_axiom_modifiers_and_extra_tokens_quarantine_term(
    tmp_path: Path, registry: PrefixRegistry, line: str, code: str
) -> None:
    text = HEADER + _term("GO:9999001") + _term("GO:9999002", line) + TYPEDEFS
    assert _reasons(_run(text, tmp_path, registry)) == {"GO:9999002": (code,)}


def test_duplicate_and_ambiguous_typedefs_are_reported(
    tmp_path: Path, registry: PrefixRegistry
) -> None:
    typedefs = (
        TYPEDEFS
        + "\n[Typedef]\nid: part_of\nname: other\nxref: RO:0002131\n"
        + "\n[Typedef]\nid: amb\nname: amb\nxref: RO:0002211\nxref: BFO:0000050\n"
        + "\n[Typedef]\nid: unk\nname: unk\nxref: IAO:0000700\n"
    )
    text = HEADER + _term("GO:9999001") + _term("GO:9999002", "relationship: part_of GO:9999001")
    res = _run(text + typedefs, tmp_path, registry)
    assert res.coverage["typedefs_unresolved"] == {
        "amb": "ambiguous_xref",
        "part_of": "duplicate_typedef",
        "unk": "no_registered_xref",
    }
    assert _reasons(res)["GO:9999002"] == ("unresolved_relation",)  # never "last one wins"


def test_duplicate_tag_lines_are_deduplicated(tmp_path: Path, registry: PrefixRegistry) -> None:
    text = (
        HEADER + _term("GO:9999001") + _term("GO:9999002", "is_a: GO:9999001", "is_a: GO:9999001")
    )
    res = _run(text + TYPEDEFS, tmp_path, registry)
    assert len(res.relations) == 1
    assert res.coverage["duplicate_tag"] == {"is_a": 1}


def test_duplicate_term_ids_quarantined(tmp_path: Path, registry: PrefixRegistry) -> None:
    text = HEADER + _term("GO:9999001") + _term("GO:9999001") + TYPEDEFS
    res = _run(text, tmp_path, registry)
    assert res.entities == []
    assert [q.reason_codes for q in res.quarantine] == [("duplicate_term_id",)] * 2


def test_relations_to_unaccepted_targets_cascade(tmp_path: Path, registry: PrefixRegistry) -> None:
    text = (
        HEADER
        + _term("GO:9999001", namespace="bogus")
        + _term("GO:9999002", "is_a: GO:9999001")
        + TYPEDEFS
    )
    res = _run(text, tmp_path, registry)
    assert res.relations == []
    codes = sorted(q.reason_codes for q in res.quarantine)
    assert codes == [("target_not_accepted",), ("unknown_namespace",)]
    assert res.coverage["ontology_relations"] == 0


def test_instance_and_unknown_stanzas_are_accounted(
    tmp_path: Path, registry: PrefixRegistry
) -> None:
    text = HEADER + _term("GO:9999001") + "\n[Instance]\nid: X:1\n\n[Weird]\nid: X:2\n" + TYPEDEFS
    res = _run(text, tmp_path, registry)
    assert res.coverage["not_imported_stanza"] == {"Instance": 1}
    assert [q.reason_codes for q in res.quarantine] == [("unsupported_stanza",)]


def test_citation_and_local_prefix_xrefs_not_kept(tmp_path: Path, registry: PrefixRegistry) -> None:
    lines = ("xref: PMID:12345", "xref: lcbkg:a-" + "0" * 32, "xref: example:x", "xref: RHEA:12345")
    res = _run(HEADER + _term("GO:9999001", *lines) + TYPEDEFS, tmp_path, registry)
    assert res.entities[0].xrefs == ("rhea:12345",)
    assert res.coverage["xref_not_kept"] == {"PMID": 1, "example": 1, "lcbkg": 1}


def test_registry_normalize_rules(registry: PrefixRegistry) -> None:
    assert registry.normalize("RHEA:12345") == "rhea:12345"  # exact-case synonym
    assert registry.normalize("go:0005739") == "GO:0005739"  # case variant of preferred
    assert registry.normalize("lcbkg:a-" + "0" * 32) is None  # project-local
    assert registry.normalize("NOPE:1") is None


def test_registry_rejects_synonym_collisions(registry: PrefixRegistry) -> None:
    from dataclasses import replace

    go = registry.get("GO")
    cl = registry.get("CL")
    assert go is not None and cl is not None
    from lcbkg.validate.prefixes import PrefixRegistry as Registry

    with pytest.raises(ValueError, match="claimed by"):
        Registry([replace(go, synonyms=("X",)), replace(cl, synonyms=("X",))], version="t")


def test_writer_leaves_no_partial_output(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from lcbkg.sources import output

    def boom(*_args: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(output, "write_lf", boom)
    with pytest.raises(OSError, match="disk full"):
        write_dataset(tmp_path / "out", {}, [], {})
    assert list(tmp_path.iterdir()) == []
