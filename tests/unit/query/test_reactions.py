"""Reactions involving a chemical, with opt-in expansion (S2-03c).

Synthetic records only (``example:`` ids): conjugate forms A0 <-> A1 <-> A2, a class C with
subclass B, reaction R1 (A2 + D) catalysed by a human and a mouse protein, reaction R2
(B -> D) without catalysts.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import pytest
from pydantic import BaseModel

from lcbkg.contracts import Assertion, Entity, Evidence, OntologyRelation, ReactionEvent
from lcbkg.contracts.assertion import Context, Qualifiers
from lcbkg.contracts.base import SCHEMA_VERSION, SourceRecordRef
from lcbkg.contracts.reaction import Participant
from lcbkg.contracts.vocab import (
    EntityType,
    EpistemicStatus,
    EventType,
    ExtractionMethod,
    OntologicalLevel,
    OntologyAxiomType,
    ParticipantRole,
)
from lcbkg.query.reactions import CAVEATS, ReactionQueryError, reactions_for
from lcbkg.validate.dataset import Dataset, LoadedRecord

SRC = SourceRecordRef(source_name="synthetic", source_version="0", record_id="t")
HUMAN, MOUSE = "NCBITaxon:9606", "NCBITaxon:10090"
CAPABLE = "example:capable-of"


def _entity(curie: str, etype: EntityType = EntityType.CHEMICAL_ENTITY, taxon: str | None = None):
    return Entity(
        schema_version=SCHEMA_VERSION,
        entity_id=curie,
        entity_type=etype,
        ontological_level=OntologicalLevel.CLASS,
        taxon_id=taxon,
        label=curie.split(":")[1],
        sources=(SRC,),
    )


def _relation(subject: str, label: str | None, obj: str) -> OntologyRelation:
    return OntologyRelation(
        schema_version=SCHEMA_VERSION,
        ontology_relation_id=f"example:o-{subject.split(':')[1]}-{obj.split(':')[1]}",
        subject_id=subject,
        axiom_type=(
            OntologyAxiomType.SUBCLASS_OF if label is None
            else OntologyAxiomType.EXISTENTIAL_RESTRICTION
        ),
        relation_id=None if label is None else f"example:{label.replace(' ', '-')}",
        relation_label=label,
        object_id=obj,
        source=SRC,
    )  # fmt: skip


def _evidence(eid: str, pubs: tuple[str, ...] = ()) -> Evidence:
    return Evidence(
        schema_version=SCHEMA_VERSION,
        evidence_id=eid,
        source=SRC,
        retrieval_date=dt.date(2099, 1, 1),
        publication_ids=pubs,
        extraction_method=ExtractionMethod.DATABASE_IMPORT,
    )


def _event(eid: str, parts: list[tuple[str, str]], evidence: str) -> ReactionEvent:
    return ReactionEvent(
        schema_version=SCHEMA_VERSION,
        event_id=eid,
        event_type=EventType.BIOCHEMICAL_REACTION,
        participants=tuple(
            Participant(entity_id=e, role=ParticipantRole(r), stoichiometry=1) for e, r in parts
        ),
        epistemic_status=EpistemicStatus.IMPORTED_CURATED,
        evidence_ids=(evidence,),
    )


def _catalysis(protein: str, taxon: str, event: str, evidence: str) -> Assertion:
    return Assertion(
        schema_version=SCHEMA_VERSION,
        assertion_id=f"example:a-{protein.split(':')[1]}",
        subject_id=protein,
        predicate_id=CAPABLE,
        object_id=event,
        context=Context(taxon_id=taxon),
        qualifiers=Qualifiers(epistemic_status=EpistemicStatus.IMPORTED_CURATED),
        evidence_ids=(evidence,),
    )


def _dataset(records: dict[str, list[BaseModel]]) -> Dataset:
    ds = Dataset()
    for rtype, items in records.items():
        ds.records[rtype] += [LoadedRecord(rtype, r, f"t:{i}") for i, r in enumerate(items)]
    return ds


@pytest.fixture(scope="module")
def dataset() -> Dataset:
    chems = ["example:A0", "example:A1", "example:A2", "example:B", "example:C", "example:D"]
    return _dataset(
        {
            "entity": [
                *(_entity(c) for c in chems),
                _entity("example:Ph", EntityType.PROTEIN, HUMAN),
                _entity("example:Pm", EntityType.PROTEIN, MOUSE),
            ],
            "ontology_relation": [
                _relation("example:A2", "is conjugate base of", "example:A1"),
                _relation("example:A1", "is conjugate base of", "example:A0"),
                _relation("example:A0", "is conjugate acid of", "example:A1"),
                _relation("example:B", None, "example:C"),
            ],
            "reaction_event": [
                _event(
                    "example:R1",
                    [("example:A2", "reactant"), ("example:D", "product")],
                    "example:e1",
                ),
                _event(
                    "example:R2",
                    [("example:B", "reactant"), ("example:D", "product")],
                    "example:e2",
                ),
            ],
            "assertion": [
                _catalysis("example:Ph", HUMAN, "example:R1", "example:e3"),
                _catalysis("example:Pm", MOUSE, "example:R1", "example:e4"),
            ],
            "evidence": [
                _evidence("example:e1", ("pubmed:1",)),
                _evidence("example:e2"),
                _evidence("example:e3"),
                _evidence("example:e4"),
            ],
        }
    )


def _run(dataset: Dataset, chem: str, **kw: Any) -> dict[str, Any]:
    kw.setdefault("expand", frozenset())
    kw.setdefault("taxon_id", None)
    return reactions_for(dataset, chem, capable_of=CAPABLE, **kw)


def _ids(out: dict[str, Any]) -> list[str]:
    return [r["event_id"] for r in out["reactions"]]


def test_exact_only_without_expand(dataset: Dataset) -> None:
    assert _ids(_run(dataset, "example:A0")) == []  # A0 is in no reaction itself
    out = _run(dataset, "example:A2")
    assert _ids(out) == ["example:R1"]
    (match,) = out["reactions"][0]["matches"]
    assert (match["entity_id"], match["via"], match["role"]) == ("example:A2", "exact", "reactant")


def test_conjugate_expansion_reports_path(dataset: Dataset) -> None:
    out = _run(dataset, "example:A0", expand=frozenset({"conjugates"}))
    assert _ids(out) == ["example:R1"]
    (match,) = out["reactions"][0]["matches"]
    assert match["via"] == "conjugate"
    assert match["path"] == ["example:A0", "example:A1", "example:A2"]
    assert set(out["expanded_ids"]) == {"example:A0", "example:A1", "example:A2"}


def test_subclass_expansion(dataset: Dataset) -> None:
    assert _ids(_run(dataset, "example:C")) == []
    out = _run(dataset, "example:C", expand=frozenset({"subclasses"}))
    assert _ids(out) == ["example:R2"]
    assert out["reactions"][0]["matches"][0]["via"] == "subclass"


def test_taxon_filters_catalysts_not_reactions(dataset: Dataset) -> None:
    out = _run(dataset, "example:A2", taxon_id=HUMAN)
    (reaction,) = out["reactions"]
    assert [c["protein"] for c in reaction["catalysts"]] == ["example:Ph"]
    assert reaction["catalysts"][0]["taxon_id"] == HUMAN
    both = _run(dataset, "example:A2")["reactions"][0]["catalysts"]
    assert {c["taxon_id"] for c in both} == {MOUSE, HUMAN}
    r2 = _run(dataset, "example:B", taxon_id=HUMAN)
    assert _ids(r2) == ["example:R2"] and r2["reactions"][0]["catalysts"] == []


def test_written_side_filter(dataset: Dataset) -> None:
    assert _ids(_run(dataset, "example:D", side="left")) == []
    out = _run(dataset, "example:D", side="right")
    assert _ids(out) == ["example:R1", "example:R2"]
    assert any("written" in c and "not direction" in c for c in out["caveats"])
    with pytest.raises(ReactionQueryError, match="side"):
        _run(dataset, "example:D", side="reactant")  # direction-sounding names are not accepted


def test_unknown_taxon_rejected(dataset: Dataset) -> None:
    with pytest.raises(ReactionQueryError, match="taxon"):
        _run(dataset, "example:A2", taxon_id="9606")  # not a CURIE present in the dataset


def test_expansions_start_from_the_query_only(dataset: Dataset) -> None:
    """Combined expansions do not chain: subclasses of conjugates are not added (ADR 0012)."""
    out = _run(dataset, "example:C", expand=frozenset({"conjugates", "subclasses"}))
    assert set(out["expanded_ids"]) == {"example:C", "example:B"}


def test_payload_has_participants_and_evidence(dataset: Dataset) -> None:
    (reaction,) = _run(dataset, "example:A2")["reactions"]
    assert reaction["direction"] == "unknown"
    assert reaction["publication_ids"] == ["pubmed:1"]
    assert {p["entity_id"] for p in reaction["participants"]} == {"example:A2", "example:D"}
    assert reaction["participants"][0]["label"]


def test_caveats_follow_the_sources_present(dataset: Dataset) -> None:
    out = _run(dataset, "example:A2")  # example events count as Rhea-like (no stated direction)
    assert out["caveats"][:2] == list(CAVEATS)
    assert any("direction unknown" in c for c in CAVEATS)
    assert any("context unknown" in c for c in CAVEATS)


def test_non_chemical_rejected(dataset: Dataset) -> None:
    with pytest.raises(ReactionQueryError, match="not a chemical entity"):
        _run(dataset, "example:Ph")
    with pytest.raises(ReactionQueryError, match="unknown"):
        _run(dataset, "example:nothing")


def test_unknown_expansion_rejected(dataset: Dataset) -> None:
    with pytest.raises(ReactionQueryError, match="expansion"):
        _run(dataset, "example:A2", expand=frozenset({"superclasses"}))


# --- CLI -------------------------------------------------------------------------------


def _cli_dir(tmp_path, dataset: Dataset):  # type: ignore[no-untyped-def]
    """Write the synthetic dataset with the registry's real 'capable of' id."""
    from pathlib import Path

    from lcbkg.contracts.predicate import PredicateRegistry
    from lcbkg.sources.output import write_dataset

    registry = Path(__file__).resolve().parents[3] / "ontologies/predicates/lcbkg_predicates.jsonl"
    capable = PredicateRegistry.load(registry).by_label("capable of").predicate_id
    records: dict[str, list[BaseModel]] = {}
    for rtype in ("entity", "ontology_relation", "reaction_event", "evidence"):
        records[rtype] = list(dataset.of(rtype))
    records["assertion"] = [
        a.model_copy(update={"predicate_id": capable})
        for a in dataset.of("assertion")  # type: ignore[union-attr]
    ]
    dup = _entity("example:A1").model_copy(update={"entity_id": "example:Z", "label": "A2"})
    records["entity"].append(dup)  # a second entity labelled "A2": the label is ambiguous
    out = tmp_path / "ds"
    write_dataset(out, records, [], {})
    return out


def test_cli_reactions(tmp_path, dataset: Dataset, capsys) -> None:  # type: ignore[no-untyped-def]
    import json

    from lcbkg import cli

    directory = _cli_dir(tmp_path, dataset)
    args = ["query", "reactions", "--input", str(directory), "--chemical", "example:A0"]
    assert cli.main([*args, "--expand", "conjugates", "--taxon", HUMAN]) == 0
    out = json.loads(capsys.readouterr().out)
    assert [r["event_id"] for r in out["reactions"]] == ["example:R1"]
    assert [c["protein"] for c in out["reactions"][0]["catalysts"]] == ["example:Ph"]
    assert out["input"]["source"] == "dataset" and out["caveats"]


def test_cli_ambiguous_label(tmp_path, dataset: Dataset, capsys) -> None:  # type: ignore[no-untyped-def]
    from lcbkg import cli

    directory = _cli_dir(tmp_path, dataset)
    assert cli.main(["query", "reactions", "--input", str(directory), "--chemical", "A2"]) == 2
    assert "ambiguous" in capsys.readouterr().err


# --- source-aware answers (S2-04c) ------------------------------------------------------


def _with_reactome(dataset: Dataset) -> Dataset:
    from lcbkg.contracts.vocab import ReactionDirection

    def event(
        eid: str, taxon: str, direction: ReactionDirection = ReactionDirection.LEFT_TO_RIGHT
    ) -> ReactionEvent:
        return ReactionEvent(
            schema_version=SCHEMA_VERSION,
            event_id=eid,
            event_type=EventType.BIOCHEMICAL_REACTION,
            participants=(
                Participant(
                    entity_id="example:A2",
                    role=ParticipantRole.REACTANT,
                    compartment_id="GO:0005829",
                ),
                Participant(
                    entity_id="example:Fh",
                    role=ParticipantRole.CATALYST,
                    compartment_id="GO:0005829",
                ),
            ),
            direction=direction,
            context=Context(taxon_id=taxon),
            epistemic_status=EpistemicStatus.IMPORTED_CURATED,
            evidence_ids=("example:e1",),
        )

    form = _entity("example:Fh", EntityType.PROTEOFORM, HUMAN)
    return _dataset(
        {
            **{
                t: list(dataset.of(t))
                for t in ("entity", "ontology_relation", "assertion", "evidence")
            },
            "entity": [*dataset.of("entity"), form],
            "reaction_event": [
                *dataset.of("reaction_event"),
                event("reactome:R-HSA-1", HUMAN),
                event("reactome:R-MMU-2", MOUSE),
                event("reactome:R-HSA-3", HUMAN, ReactionDirection.UNKNOWN),
            ],
        }
    )


def test_reactome_answers_are_source_aware(dataset: Dataset) -> None:
    out = _run(_with_reactome(dataset), "example:A2")
    by_id = {r["event_id"]: r for r in out["reactions"]}
    reactome, rhea = by_id["reactome:R-HSA-1"], by_id["example:R1"]
    assert reactome["source"] == "reactome" and rhea["source"] != "reactome"
    assert not [c for c in reactome["caveats"] if "direction unknown" in c]
    assert [c for c in rhea["caveats"] if "direction unknown" in c]
    assert reactome["direction"] == "left_to_right"
    assert {c for c in out["caveats"]} >= set(reactome["caveats"]) | set(rhea["caveats"])


def test_reactome_participant_catalysts(dataset: Dataset) -> None:
    out = _run(_with_reactome(dataset), "example:A2")
    (reactome,) = [r for r in out["reactions"] if r["event_id"] == "reactome:R-HSA-1"]
    assert [(c["protein"], c["kind"], c["taxon_id"]) for c in reactome["catalysts"]] == [
        ("example:Fh", "participant", HUMAN)
    ]


def test_taxon_drops_other_species_reactome_events_only(dataset: Dataset) -> None:
    ids = _ids(_run(_with_reactome(dataset), "example:A2", taxon_id=HUMAN))
    assert "reactome:R-HSA-1" in ids and "reactome:R-MMU-2" not in ids
    assert "example:R1" in ids  # a Rhea-like event has no event taxon: never dropped


def test_no_reactions_no_source_caveats(dataset: Dataset) -> None:
    assert _run(dataset, "example:A0")["caveats"] == []


def test_reactome_event_without_stated_direction_says_so(dataset: Dataset) -> None:
    out = _run(_with_reactome(dataset), "example:A2")
    by_id = {r["event_id"]: r for r in out["reactions"]}
    assert any("not stated" in c for c in by_id["reactome:R-HSA-3"]["caveats"])
    assert not any("not stated" in c for c in by_id["reactome:R-HSA-1"]["caveats"])
