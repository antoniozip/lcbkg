"""Self-contained curation page for the phenotype mapping table (S2-02g)."""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import dataset

from lcbkg import cli
from lcbkg.contracts import Entity
from lcbkg.derive.curation_page import page_rows, render_page
from lcbkg.derive.phenotype_map import PhenotypeMap, load_phenotype_map
from lcbkg.sources.output import write_dataset
from lcbkg.validate.dataset import Dataset

ROWS = [
    "SIGNOR-PH1\tSynthetic_phenotype_1\texact\tGO:0000001\tsynthetic process one"
    "\tname_label;agent_judgement\tsame process\tunreviewed\t\t",
    "SIGNOR-PH2\tSynthetic_phenotype_2\tclose\tGO:0000002\tsynthetic process two"
    "\tagent_judgement\tnarrower\taccepted\t2026-12-10\t",
    "SIGNOR-PH3\tSynthetic_phenotype_3\tnone\t\t\tagent_judgement\tan outcome\tunreviewed\t\t",
]
PH1, PH2, PH3 = (f"signor:SIGNOR-PH{i}" for i in (1, 2, 3))
SHA = "a" * 64


@pytest.fixture
def signor(signor_phenotypes: list[Entity]) -> Dataset:
    return dataset(*signor_phenotypes)


@pytest.fixture
def table(signor: Dataset, go: Dataset, write_table: Callable[..., Path]) -> PhenotypeMap:
    return load_phenotype_map(write_table(ROWS), signor, go)


def test_rows_sorted_by_impact_with_texts(table: PhenotypeMap) -> None:
    rows = page_rows(
        table,
        {"SIGNOR-PH1": "desc one", "SIGNOR-PH2": "desc two", "SIGNOR-PH3": "desc three"},
        {"GO:0000001": "def one", "GO:0000002": "def two"},
        {PH1: (2, 5), PH2: (7, 9), PH3: (0, 0)},
    )
    assert [r["signor_id"] for r in rows] == ["SIGNOR-PH2", "SIGNOR-PH1", "SIGNOR-PH3"]
    second = rows[1]
    assert second == {
        "signor_id": "SIGNOR-PH1",
        "signor_name": "Synthetic_phenotype_1",
        "description": "desc one",
        "relation": "exact",
        "go_id": "GO:0000001",
        "go_label": "synthetic process one",
        "go_definition": "def one",
        "evidence": ["name_label", "agent_judgement"],
        "note": "same process",
        "review": "unreviewed",
        "review_date": None,
        "review_note": "",
        "impact": 2,
        "total": 5,
    }
    assert rows[0]["review"] == "accepted" and rows[0]["review_date"] == "2026-12-10"


def test_missing_texts_become_null(table: PhenotypeMap) -> None:  # Review Focus 5
    rows = page_rows(table, {"SIGNOR-PH1": ""}, {}, {})
    by_id = {r["signor_id"]: r for r in rows}
    assert by_id["SIGNOR-PH1"]["description"] is None  # empty description counts as none
    assert by_id["SIGNOR-PH2"]["description"] is None
    assert by_id["SIGNOR-PH1"]["go_definition"] is None
    assert by_id["SIGNOR-PH3"]["go_definition"] is None
    assert {r["impact"] for r in rows} == {0}


def test_page_is_self_contained_and_escapes_markup(table: PhenotypeMap) -> None:  # Focus 1
    rows = page_rows(table, {"SIGNOR-PH1": "</script><b>x</b> & y"}, {}, {})
    html = render_page(rows, SHA, "2026-12-12")
    assert "</script><b>" not in html and "\\u003c/script" in html
    assert not re.search(r"<(script|link|img|iframe)[^>]+(src|href)=", html)
    assert "@import" not in html and "url(" not in html
    assert html.count("<script>") == 1 and html.count("</script>") == 1
    assert SHA in html and "/*LCBKG_DATA*/" not in html


GO_OBO = """format-version: 1.2

[Term]
id: GO:0000001
name: synthetic process one
namespace: biological_process
def: "A made-up process for tests." [GOC:test]

[Term]
id: GO:0000002
name: synthetic process two
namespace: biological_process
"""


def test_cli_writes_page(
    signor: Dataset, go: Dataset, tmp_path: Path, write_table: Callable[..., Path]
) -> None:
    def _write(path: Path, ds: Dataset) -> Path:
        write_dataset(path, {"entity": list(ds.of("entity"))}, [], {})
        return path

    sdir, gdir = _write(tmp_path / "s", signor), _write(tmp_path / "g", go)
    phenotypes = tmp_path / "SIGNOR-PH.csv"
    phenotypes.write_text(
        "SIGNOR ID;PHENOTYPE NAME;PHENOTYPE DESCRIPTION\n"
        "SIGNOR-PH1;Synthetic_phenotype_1;A made-up phenotype.\n",
        encoding="utf-8",
    )
    obo = tmp_path / "go.obo"
    obo.write_text(GO_OBO, encoding="utf-8")
    out = tmp_path / "page" / "review.html"
    args = ["derive", "curation-page", "--table", str(write_table(ROWS))]
    args += ["--phenotypes", str(phenotypes), "--go-obo", str(obo)]
    args += ["--signor", str(sdir), "--go", str(gdir), "--identity", str(sdir)]
    assert cli.main([*args, "--output", str(out)]) == 0
    html = out.read_text(encoding="utf-8")
    assert "A made-up phenotype." in html and "A made-up process for tests." in html
