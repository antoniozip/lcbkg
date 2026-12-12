"""Synthetic SIGNOR and GO datasets for the phenotype bridge tests (S2-02f, ADR 0011).

All identifiers, labels and claims are made up; they are not biological records.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from lcbkg.contracts import Entity
from lcbkg.contracts.base import SCHEMA_VERSION, SourceRecordRef
from lcbkg.contracts.vocab import EntityType, OntologicalLevel
from lcbkg.validate.dataset import Dataset, LoadedRecord

HUMAN = "NCBITaxon:9606"
HEADER = (
    "signor_id\tsignor_name\trelation\tgo_id\tgo_label\tevidence\tnote"
    "\treview\treview_date\treview_note\n"
)


def entity(curie: str, kind: EntityType, label: str, **kw: object) -> Entity:
    return Entity(
        schema_version=SCHEMA_VERSION,
        entity_id=curie,
        entity_type=kind,
        ontological_level=OntologicalLevel.CLASS,
        label=label,
        sources=(SourceRecordRef(source_name="synthetic", source_version="0", record_id=curie),),
        **kw,  # type: ignore[arg-type]
    )


def dataset(*records: object) -> Dataset:
    ds = Dataset()
    for record in records:
        kind = "entity" if isinstance(record, Entity) else type(record).__name__.lower()
        kind = {"mappingrecord": "mapping", "evidence": "evidence"}.get(kind, kind)
        ds.records[kind].append(LoadedRecord(kind, record, "synthetic"))  # type: ignore[arg-type]
    return ds


@pytest.fixture
def go() -> Dataset:
    return dataset(
        entity("GO:0000001", EntityType.BIOLOGICAL_PROCESS, "synthetic process one"),
        entity("GO:0000002", EntityType.BIOLOGICAL_PROCESS, "synthetic process two"),
        entity("GO:0000003", EntityType.BIOLOGICAL_PROCESS, "old process", obsolete=True),
        entity("GO:0000004", EntityType.CELLULAR_COMPONENT, "synthetic component"),
    )


@pytest.fixture
def signor_phenotypes() -> list[Entity]:
    return [
        entity(f"signor:SIGNOR-PH{i}", EntityType.PHENOTYPE, f"Synthetic_phenotype_{i}")
        for i in (1, 2, 3)
    ]


@pytest.fixture
def write_table(tmp_path: Path) -> Callable[[list[str]], Path]:
    def _write(rows: list[str], header: str = HEADER) -> Path:
        path = tmp_path / "map.tsv"
        path.write_text(header + "".join(r + "\n" for r in rows), encoding="utf-8")
        return path

    return _write


def premise(
    subject: str,
    obj: str,
    predicate_id: str,
    *,
    sign: int | None,
    negated: bool = False,
    status: str = "imported_curated",
    taxon: str | None = HUMAN,
) -> tuple[object, object]:
    """A synthetic SIGNOR-like assertion with one evidence record."""
    import datetime as dt

    from lcbkg.contracts import Assertion, Context, Evidence, Qualifiers
    from lcbkg.contracts.vocab import EpistemicStatus, ExtractionMethod, ReviewStatus
    from lcbkg.normalize.ids import with_minted_id

    zero = "0" * 32
    evidence = with_minted_id(
        Evidence(
            schema_version=SCHEMA_VERSION,
            evidence_id=f"lcbkg:e-{zero}",
            source=SourceRecordRef(
                source_name="synthetic", source_version="0", record_id=f"{subject}>{obj}>{sign}"
            ),
            retrieval_date=dt.date(2099, 1, 2),
            context={"taxon_id": taxon} if taxon else {},  # type: ignore[arg-type]
            extraction_method=ExtractionMethod.DATABASE_IMPORT,
            review_status=ReviewStatus.SOURCE_CURATED,
        )
    )
    assertion = with_minted_id(
        Assertion(
            schema_version=SCHEMA_VERSION,
            assertion_id=f"lcbkg:a-{zero}",
            subject_id=subject,
            predicate_id=predicate_id,
            object_id=obj,
            context=Context(taxon_id=taxon),
            qualifiers=Qualifiers(
                sign=sign, negated=negated, epistemic_status=EpistemicStatus(status)
            ),
            evidence_ids=(evidence.evidence_id,),
        )
    )
    return assertion, evidence
