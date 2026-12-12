"""Loader for the SIGNOR phenotype -> GO mapping table (S2-02f, ADR 0011 decision 2)."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import HEADER, dataset

from lcbkg.contracts import Entity
from lcbkg.derive.phenotype_map import PhenotypeMapError, load_phenotype_map
from lcbkg.validate.dataset import Dataset

EXACT = "\t".join(
    [
        "SIGNOR-PH1",
        "Synthetic_phenotype_1",
        "exact",
        "GO:0000001",
        "synthetic process one",
        "name_label;agent_judgement",
        "same process",
        "unreviewed",
        "",
        "",
    ]
)
CLOSE = "\t".join(
    [
        "SIGNOR-PH2",
        "Synthetic_phenotype_2",
        "close",
        "GO:0000002",
        "synthetic process two",
        "agent_judgement",
        "narrower scope",
        "unreviewed",
        "",
        "",
    ]
)
NONE = (
    "SIGNOR-PH3\tSynthetic_phenotype_3\tnone\t\t\tagent_judgement\tan outcome, not a process"
    "\tunreviewed\t\t"
)

Writer = Callable[[list[str]], Path]


@pytest.fixture
def signor(signor_phenotypes: list[Entity]) -> Dataset:
    return dataset(*signor_phenotypes)


def test_valid_table_loads_and_exposes_exact_targets(
    write_table: Writer, signor: Dataset, go: Dataset
) -> None:
    path = write_table([EXACT, CLOSE, NONE])
    table = load_phenotype_map(path, signor, go)
    assert [r.relation for r in table.rows] == ["exact", "close", "none"]
    assert table.exact_targets() == {"signor:SIGNOR-PH1": "GO:0000001"}
    assert table.sha256 == hashlib.sha256(path.read_bytes()).hexdigest()
    assert table.rows[2].go_id is None and table.rows[0].evidence == (
        "name_label",
        "agent_judgement",
    )


@pytest.mark.parametrize(
    ("rows", "match"),
    [
        ([EXACT, EXACT], "repeated signor_id"),
        ([EXACT.replace("SIGNOR-PH1", "SIGNOR-PH9")], "not a SIGNOR phenotype"),  # Review Focus 1
        (
            [EXACT.replace("synthetic process one", "Synthetic process one")],
            "label",
        ),  # Review Focus 2
        ([EXACT.replace("synthetic process one", "synthetic process one ")], "label"),
        ([EXACT.replace("Synthetic_phenotype_1", "Synthetic_phenotype_2")], "signor_name"),
        ([EXACT.replace("GO:0000001", "GO:0000099")], "not in the GO dataset"),
        (
            [EXACT.replace("GO:0000001\tsynthetic process one", "GO:0000003\told process")],
            "obsolete",
        ),
        (
            [EXACT.replace("GO:0000001\tsynthetic process one", "GO:0000004\tsynthetic component")],
            "biological_process",
        ),
        ([EXACT.replace("name_label;agent_judgement", "name_label")], "agent_judgement"),
        ([EXACT.replace("\tsame process", "\t")], "note"),
        ([NONE.replace("none\t\t", "none\tGO:0000002\tsynthetic process two")], "none"),
        ([CLOSE.replace("GO:0000002\tsynthetic process two", "\t")], "requires a go_id"),
        (
            [
                EXACT,
                CLOSE.replace(
                    "close\tGO:0000002\tsynthetic process two",
                    "exact\tGO:0000001\tsynthetic process one",
                ),
            ],
            "second exact",
        ),
        ([EXACT.replace("exact", "equivalent")], "relation"),
        ([EXACT.replace("name_label;", "name_guess;")], "evidence"),
        ([EXACT.replace("\tunreviewed\t\t", "\treviewed\t\t")], "review"),
        ([EXACT.replace("\tunreviewed\t\t", "\tunreviewed\t2026-12-12\t")], "review_date"),
        ([EXACT.replace("\tunreviewed\t\t", "\taccepted\t\t")], "review_date"),
        ([EXACT.replace("\tunreviewed\t\t", "\taccepted\t12/12/2026\t")], "review_date"),
        ([EXACT.replace("\tunreviewed\t\t", "\taccepted\t2026-02-30\t")], "review_date"),
        ([CLOSE.replace("\tunreviewed\t\t", "\tflagged\t2026-12-12\t")], "review_note"),
        ([CLOSE.replace("\tunreviewed\t\t", "\trevised\t2026-12-12\t")], "review_note"),
        (  # review I-3: curator_judgement only on rows the curator accepted or revised
            [EXACT.replace("agent_judgement\t", "agent_judgement;curator_judgement\t")],
            "curator_judgement",
        ),
        (
            [
                EXACT.replace("agent_judgement\t", "agent_judgement;curator_judgement\t").replace(
                    "\tunreviewed\t\t", "\tflagged\t2026-12-12\tunsure"
                )
            ],
            "curator_judgement",
        ),
    ],
)
def test_loader_rejects(
    write_table: Writer, signor: Dataset, go: Dataset, rows: list[str], match: str
) -> None:
    with pytest.raises(PhenotypeMapError, match=match):
        load_phenotype_map(write_table(rows), signor, go)


def test_header_must_match(tmp_path: Path, signor: Dataset, go: Dataset) -> None:
    path = tmp_path / "bad.tsv"
    path.write_text(HEADER.replace("note", "comment") + EXACT + "\n", encoding="utf-8")
    with pytest.raises(PhenotypeMapError, match="header"):
        load_phenotype_map(path, signor, go)


def test_errors_name_the_line(write_table: Writer, signor: Dataset, go: Dataset) -> None:
    with pytest.raises(PhenotypeMapError, match=r":3:"):
        load_phenotype_map(write_table([EXACT, EXACT]), signor, go)


def _promoted(review_note: str) -> str:
    """CLOSE promoted to exact by the curator, justified only by ``review_note``."""
    return (
        CLOSE.replace("\tclose\t", "\texact\t")
        .replace("\tagent_judgement\tnarrower scope\t", "\tcurator_judgement\t\t")
        .replace("\tunreviewed\t\t", f"\trevised\t2026-12-12\t{review_note}")
    )


def test_curator_can_justify_exact(write_table: Writer, signor: Dataset, go: Dataset) -> None:
    table = load_phenotype_map(write_table([_promoted("was close; same process")]), signor, go)
    row = table.rows[0]
    assert (row.relation, row.review, row.review_date) == ("exact", "revised", "2026-12-12")
    assert row.review_note == "was close; same process"
    assert table.exact_targets() == {"signor:SIGNOR-PH2": "GO:0000002"}


def test_exact_without_any_justification_fails(
    write_table: Writer, signor: Dataset, go: Dataset
) -> None:
    row = _promoted("x").replace("\trevised\t2026-12-12\tx", "\taccepted\t2026-12-12\t")
    with pytest.raises(PhenotypeMapError, match="exact"):
        load_phenotype_map(write_table([row]), signor, go)
