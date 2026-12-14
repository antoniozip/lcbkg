"""Records shared across Reactome species files go to ``shared`` exactly once (S2-04c fix).

Synthetic records only: two species files ``a`` and ``b``.
"""

from __future__ import annotations

import datetime as dt

from lcbkg.contracts import Assertion, Entity, Evidence
from lcbkg.contracts.assertion import Qualifiers
from lcbkg.contracts.base import SCHEMA_VERSION, SourceRecordRef
from lcbkg.contracts.vocab import EntityType, EpistemicStatus, ExtractionMethod, OntologicalLevel
from lcbkg.sources.reactome_cli import SpeciesOutput, partition_shared

SRC = SourceRecordRef(source_name="synthetic", source_version="0", record_id="r")


def _entity(curie: str, label: str = "x") -> Entity:
    return Entity(
        schema_version=SCHEMA_VERSION,
        entity_id=curie,
        entity_type=EntityType.CHEMICAL_ENTITY,
        ontological_level=OntologicalLevel.CLASS,
        label=label,
        sources=(SRC,),
    )


def _evidence(eid: str) -> Evidence:
    return Evidence(
        schema_version=SCHEMA_VERSION,
        evidence_id=eid,
        source=SRC,
        retrieval_date=dt.date(2099, 1, 1),
        extraction_method=ExtractionMethod.DATABASE_IMPORT,
    )


def _member(subject: str, obj: str, evidence: str) -> Assertion:
    return Assertion(
        schema_version=SCHEMA_VERSION,
        assertion_id=f"example:a-{subject.split('-')[-1]}-{obj.split(':')[1]}",
        subject_id=subject,
        predicate_id="RO:0002180",
        object_id=obj,
        qualifiers=Qualifiers(epistemic_status=EpistemicStatus.IMPORTED_CURATED),
        evidence_ids=(evidence,),
    )


def _outputs(b_label: str = "x") -> list[SpeciesOutput]:
    a = SpeciesOutput(
        species="a",
        entities=[_entity("reactome:R-DVI-1"), _entity("reactome:R-AAA-5")],
        shared=[_entity("reactome:R-ALL-2")],
        assertions=[
            _member("reactome:R-DVI-1", "example:P", "example:ea"),
            _member("reactome:R-AAA-5", "example:P", "example:en"),
        ],
        evidence=[_evidence("example:ea"), _evidence("example:en")],
    )
    b = SpeciesOutput(
        species="b",
        entities=[_entity("reactome:R-DVI-1", b_label)],
        shared=[_entity("reactome:R-ALL-2")],
        assertions=[_member("reactome:R-DVI-1", "example:P", "example:eb")],
        evidence=[_evidence("example:eb")],
    )
    return [a, b]


def test_entities_in_several_files_go_to_shared_once() -> None:
    species, shared = partition_shared(_outputs())
    assert [e.entity_id for e in shared.entities] == ["reactome:R-ALL-2", "reactome:R-DVI-1"]
    assert [e.entity_id for e in species[0].entities] == ["reactome:R-AAA-5"]
    assert species[1].entities == []
    assert shared.coverage["multi_file_entities"] == 1
    assert shared.coverage["conflicting_copies"] == {}


def test_shared_membership_merged_with_all_evidence() -> None:
    species, shared = partition_shared(_outputs())
    (merged,) = shared.assertions
    assert merged.subject_id == "reactome:R-DVI-1"
    assert merged.evidence_ids == ("example:ea", "example:eb")
    assert {e.evidence_id for e in shared.evidence} == {"example:ea", "example:eb"}
    assert [a.subject_id for a in species[0].assertions] == ["reactome:R-AAA-5"]
    assert [e.evidence_id for e in species[0].evidence] == ["example:en"]
    assert species[1].assertions == [] and species[1].evidence == []


def test_conflicting_copies_counted_first_file_wins() -> None:
    _, shared = partition_shared(_outputs(b_label="other"))
    (dvi,) = [e for e in shared.entities if e.entity_id == "reactome:R-DVI-1"]
    assert dvi.label == "x"
    assert shared.coverage["conflicting_copies"] == {"entity": 1}


def test_copies_differing_only_in_source_pointer_are_not_conflicts() -> None:
    outputs = _outputs()
    other = SourceRecordRef(source_name="synthetic", source_version="0", record_id="other")
    moved = outputs[1].entities[0].model_copy(update={"sources": (other,)})
    outputs[1] = SpeciesOutput(**{**outputs[1].__dict__, "entities": [moved]})
    _, shared = partition_shared(outputs)
    assert shared.coverage["conflicting_copies"] == {}
