"""``lcbkg query pathways``: pathways containing an entity's reactions (S2-04c).

Synthetic records only (ids in an unused 900000 range): protein P; its Reactome form F
9000001 (xref P); complex C 9000002 with component F; reaction R 9000003 (human) with
participant C, part of pathway W1 9000011, itself part of W2 9000012; a mouse reaction
R3 9000005 with C, part of W4 9000014; chemical B 900002 (conjugate of A 900001) in
reaction R2 9000004, part of W3 9000013.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from test_reactions import HUMAN, MOUSE, SRC, _dataset, _entity, _evidence, _relation

from lcbkg.contracts import Assertion, ReactionEvent
from lcbkg.contracts.assertion import Context, Qualifiers
from lcbkg.contracts.base import SCHEMA_VERSION
from lcbkg.contracts.entity import Entity
from lcbkg.contracts.predicate import PredicateRegistry
from lcbkg.contracts.reaction import Participant
from lcbkg.contracts.vocab import (
    EntityType,
    EpistemicStatus,
    EventType,
    OntologicalLevel,
    ParticipantRole,
    ReactionDirection,
)
from lcbkg.query.pathways import PATHWAY_CAVEATS, PathwayQueryError, pathways_for
from lcbkg.validate.dataset import Dataset

PREDICATES = Path(__file__).resolve().parents[3] / "ontologies/predicates/lcbkg_predicates.jsonl"
REGISTRY = PredicateRegistry.load(PREDICATES)
PART_OF = REGISTRY.by_label("part of").predicate_id
HAS_COMPONENT = REGISTRY.by_label("has component").predicate_id


def _link(subject: str, predicate: str, obj: str, taxon: str | None = None) -> Assertion:
    return Assertion(
        schema_version=SCHEMA_VERSION,
        assertion_id=f"example:a-{subject.split(':')[1]}-{obj.split(':')[1]}",
        subject_id=subject,
        predicate_id=predicate,
        object_id=obj,
        context=Context(taxon_id=taxon),
        qualifiers=Qualifiers(epistemic_status=EpistemicStatus.IMPORTED_CURATED),
        evidence_ids=("example:e1",),
    )


def _reaction(eid: str, participant: str, taxon: str | None) -> ReactionEvent:
    return ReactionEvent(
        schema_version=SCHEMA_VERSION,
        event_id=eid,
        event_type=EventType.BIOCHEMICAL_REACTION,
        participants=(Participant(entity_id=participant, role=ParticipantRole.REACTANT),),
        direction=ReactionDirection.LEFT_TO_RIGHT,
        context=Context(taxon_id=taxon),
        epistemic_status=EpistemicStatus.IMPORTED_CURATED,
        evidence_ids=("example:e1",),
    )


def _records(
    extra_links: tuple[Assertion, ...] = (),
    extra_entities: tuple[Entity, ...] = (),
    extra_events: tuple[ReactionEvent, ...] = (),
) -> Dataset:
    form = Entity(
        schema_version=SCHEMA_VERSION,
        entity_id="reactome:R-HSA-9000001",
        entity_type=EntityType.PROTEOFORM,
        ontological_level=OntologicalLevel.CLASS,
        taxon_id=HUMAN,
        label="F [cytosol]",
        xrefs=("example:P",),
        sources=(SRC,),
    )
    pathways = [
        _entity(f"reactome:R-HSA-{9000010 + i}", EntityType.BIOLOGICAL_PROCESS) for i in range(1, 5)
    ]
    return _dataset(
        {
            "entity": [
                _entity("example:P", EntityType.PROTEIN, HUMAN),
                form,
                _entity("reactome:R-HSA-9000002", EntityType.PROTEIN_COMPLEX, HUMAN),
                _entity("CHEBI:900001"),
                _entity("CHEBI:900002"),
                *pathways,
                *extra_entities,
            ],
            "ontology_relation": [
                _relation("CHEBI:900002", "is conjugate base of", "CHEBI:900001")
            ],
            "reaction_event": [
                _reaction("reactome:R-HSA-9000003", "reactome:R-HSA-9000002", HUMAN),
                _reaction("reactome:R-HSA-9000004", "CHEBI:900002", HUMAN),
                _reaction("reactome:R-MMU-9000005", "reactome:R-HSA-9000002", MOUSE),
                *extra_events,
            ],
            "assertion": [
                _link("reactome:R-HSA-9000002", HAS_COMPONENT, "reactome:R-HSA-9000001"),
                _link("reactome:R-HSA-9000003", PART_OF, "reactome:R-HSA-9000011", HUMAN),
                _link("reactome:R-HSA-9000011", PART_OF, "reactome:R-HSA-9000012", HUMAN),
                _link("reactome:R-HSA-9000004", PART_OF, "reactome:R-HSA-9000013", HUMAN),
                _link("reactome:R-MMU-9000005", PART_OF, "reactome:R-HSA-9000014", MOUSE),
                *extra_links,
            ],
            "evidence": [_evidence("example:e1")],
        }
    )


@pytest.fixture(scope="module")
def dataset() -> Dataset:
    return _records()


def _run(dataset: Dataset, entity: str, **kw: Any) -> dict[str, Any]:
    kw.setdefault("taxon_id", None)
    kw.setdefault("expand", frozenset())
    return pathways_for(dataset, entity, predicates=REGISTRY, **kw)


def _by_pathway(out: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {p["pathway"]: p for p in out["pathways"]}


def test_protein_reaches_pathways_through_form_and_complex(dataset: Dataset) -> None:
    out = _run(dataset, "example:P", taxon_id=HUMAN)
    assert out["matched_entities"]["reactome:R-HSA-9000002"]["path"] == [
        "example:P",
        "reactome:R-HSA-9000001",
        "reactome:R-HSA-9000002",
    ]
    assert out["matched_entities"]["reactome:R-HSA-9000001"]["via"] == "xref"
    pathways = _by_pathway(out)
    assert pathways["reactome:R-HSA-9000011"]["direct"] is True
    assert pathways["reactome:R-HSA-9000011"]["via_reactions"] == ["reactome:R-HSA-9000003"]
    assert pathways["reactome:R-HSA-9000012"]["direct"] is False
    assert pathways["reactome:R-HSA-9000012"]["ancestry"] == [
        "reactome:R-HSA-9000011",
        "reactome:R-HSA-9000012",
    ]
    assert "reactome:R-HSA-9000014" not in pathways  # mouse reaction dropped by --taxon
    assert out["caveats"] == list(PATHWAY_CAVEATS)


def test_without_taxon_other_species_included(dataset: Dataset) -> None:
    assert "reactome:R-HSA-9000014" in _by_pathway(_run(dataset, "example:P"))


def test_chemical_conjugates_opt_in(dataset: Dataset) -> None:
    assert _run(dataset, "CHEBI:900001")["pathways"] == []
    out = _run(dataset, "CHEBI:900001", expand=frozenset({"conjugates"}))
    assert list(_by_pathway(out)) == ["reactome:R-HSA-9000013"]
    assert out["matched_entities"]["CHEBI:900002"]["via"] == "conjugate"


def test_unknown_entity_rejected(dataset: Dataset) -> None:
    with pytest.raises(PathwayQueryError):
        _run(dataset, "example:nothing")


def test_pathway_cycle_terminates() -> None:
    cyclic = _records((_link("reactome:R-HSA-9000012", PART_OF, "reactome:R-HSA-9000011", HUMAN),))
    out = _run(cyclic, "example:P", taxon_id=HUMAN)
    assert sorted(_by_pathway(out)) == ["reactome:R-HSA-9000011", "reactome:R-HSA-9000012"]


def test_cli_json(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from lcbkg import cli
    from lcbkg.sources.output import write_dataset

    data = _records()
    out = tmp_path / "ds"
    write_dataset(out, {t: [r.record for r in data.records[t]] for t in data.records}, [], {})
    args = ["query", "pathways", "--input", str(out), "--entity", "example:P"]
    assert cli.main([*args, "--taxon", HUMAN]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert {p["pathway"] for p in payload["pathways"]} == {
        "reactome:R-HSA-9000011",
        "reactome:R-HSA-9000012",
    }


HAS_MEMBER = REGISTRY.by_label("has member").predicate_id
SET = "reactome:R-HSA-9000006"  # a protein set with member F
SET_REACTION = "reactome:R-HSA-9000007"
W5 = "reactome:R-HSA-9000015"


def _with_set() -> Dataset:
    return _records(
        extra_links=(
            _link(SET, HAS_MEMBER, "reactome:R-HSA-9000001"),
            _link(SET_REACTION, PART_OF, W5, HUMAN),
        ),
        extra_entities=(
            _entity(SET, EntityType.PROTEIN_FAMILY, HUMAN),
            _entity(W5, EntityType.BIOLOGICAL_PROCESS),
        ),
        extra_events=(_reaction(SET_REACTION, SET, HUMAN),),
    )


def test_set_hops_are_labelled_and_flagged() -> None:
    out = _run(_with_set(), "example:P", taxon_id=HUMAN)
    matched = out["matched_entities"]
    assert matched[SET]["via"] == "member_of_set" and matched[SET]["through_set"] is True
    assert matched["reactome:R-HSA-9000002"]["via"] == "component_of"
    assert matched["reactome:R-HSA-9000002"]["through_set"] is False
    (via_set,) = [r for r in out["reactions"] if r["event_id"] == SET_REACTION]
    assert via_set["matches"][0]["through_set"] is True
    pathways = _by_pathway(out)
    assert pathways[W5]["only_through_sets"] is True
    assert pathways["reactome:R-HSA-9000011"]["only_through_sets"] is False


def test_xref_matching_is_limited_to_reactome_forms() -> None:
    other = Entity(
        schema_version=SCHEMA_VERSION,
        entity_id="example:Q",
        entity_type=EntityType.PROTEIN,
        ontological_level=OntologicalLevel.CLASS,
        taxon_id=HUMAN,
        xrefs=("example:P",),
        sources=(SRC,),
    )
    out = _run(_records(extra_entities=(other,)), "example:P")
    assert "example:Q" not in out["matched_entities"]
    assert any("distinct" in c and "xref" in c for c in out["caveats"])


def test_unknown_taxon_rejected(dataset: Dataset) -> None:
    with pytest.raises(PathwayQueryError, match="taxon"):
        _run(dataset, "example:P", taxon_id="9606")
