"""Applying a curator review file to the phenotype mapping table (S2-02g)."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
from conftest import HEADER, dataset

from lcbkg import cli
from lcbkg.contracts import Entity
from lcbkg.derive.review import ReviewError, apply_review
from lcbkg.sources.output import write_dataset
from lcbkg.validate.dataset import Dataset

TODAY = dt.date(2026, 12, 12)
ROW1 = (
    "SIGNOR-PH1\tSynthetic_phenotype_1\texact\tGO:0000001\tsynthetic process one"
    '\tname_label;agent_judgement\tsame process; "quoted" words\tunreviewed\t\t'
)
ROW2 = (
    "SIGNOR-PH2\tSynthetic_phenotype_2\tclose\tGO:0000002\tsynthetic process two"
    "\tagent_judgement\tnarrower\tunreviewed\t\t"
)
ROW3 = "SIGNOR-PH3\tSynthetic_phenotype_3\tnone\t\t\tagent_judgement\tan outcome\tunreviewed\t\t"


def _table(*rows: str) -> bytes:
    return (HEADER + "".join(r + "\n" for r in rows)).encode("utf-8")


def _review(table: bytes, decisions: dict[str, Any]) -> dict[str, Any]:
    return {
        "table_sha256": hashlib.sha256(table).hexdigest(),
        "exported_at": "2026-12-12T09:00:00Z",
        "decisions": decisions,
    }


def _d(verdict: str, note: str = "", date: str = "2026-12-12", **kw: str) -> dict[str, str]:
    return {"verdict": verdict, "note": note, "date": date, **kw}


@pytest.fixture
def signor(signor_phenotypes: list[Entity]) -> Dataset:
    return dataset(*signor_phenotypes)


def _rows(data: bytes) -> list[str]:
    return data.decode("utf-8").splitlines()[1:]


def test_no_decisions_returns_identical_bytes(signor: Dataset, go: Dataset) -> None:
    table = _table(ROW1, ROW2, ROW3)
    assert apply_review(table, _review(table, {}), signor, go, today=TODAY) == table


def test_accept_relation_flag_rewrite_rows(signor: Dataset, go: Dataset) -> None:
    table = _table(ROW1, ROW2, ROW3)
    decisions = {
        "SIGNOR-PH1": _d("accept"),
        "SIGNOR-PH2": _d("relation", "broader than I thought", relation="broad"),
        "SIGNOR-PH3": _d("flag", "maybe a process after all", date="2026-12-11"),
    }
    out = _rows(apply_review(table, _review(table, decisions), signor, go, today=TODAY))
    assert out == [
        ROW1.replace("agent_judgement\t", "agent_judgement;curator_judgement\t").replace(
            "\tunreviewed\t\t", "\taccepted\t2026-12-12\t"
        ),
        ROW2.replace("\tclose\t", "\tbroad\t")
        .replace("\tagent_judgement\t", "\tagent_judgement;curator_judgement\t")
        .replace("\tunreviewed\t\t", "\trevised\t2026-12-12\twas close; broader than I thought"),
        ROW3.replace("\tunreviewed\t\t", "\tflagged\t2026-12-11\tmaybe a process after all"),
    ]


def test_same_inputs_give_identical_bytes(signor: Dataset, go: Dataset) -> None:
    table = _table(ROW1, ROW2, ROW3)
    review = _review(table, {"SIGNOR-PH2": _d("flag", "unsure")})
    once = apply_review(table, review, signor, go, today=TODAY)
    assert apply_review(table, review, signor, go, today=TODAY) == once


def test_latest_verdict_wins_over_table_review(signor: Dataset, go: Dataset) -> None:
    # Review Focus 4: the table already says accepted 2026-12-01; the file flags it later.
    earlier = ROW1.replace("agent_judgement\t", "agent_judgement;curator_judgement\t").replace(
        "\tunreviewed\t\t", "\taccepted\t2026-12-01\t"
    )
    table = _table(earlier, ROW2, ROW3)
    review = _review(table, {"SIGNOR-PH1": _d("flag", "second thoughts", date="2026-12-10")})
    row = _rows(apply_review(table, review, signor, go, today=TODAY))[0]
    assert row.endswith("\tflagged\t2026-12-10\tsecond thoughts")


def test_relation_none_moves_target_into_note(signor: Dataset, go: Dataset) -> None:
    table = _table(ROW1, ROW2, ROW3)
    review = _review(table, {"SIGNOR-PH2": _d("relation", "an outcome", relation="none")})
    row = _rows(apply_review(table, review, signor, go, today=TODAY))[1]
    assert row.split("\t")[2:5] == ["none", "", ""]
    assert row.endswith(
        "\trevised\t2026-12-12\twas close GO:0000002 synthetic process two; an outcome"
    )


@pytest.mark.parametrize(
    ("decisions", "match"),
    [
        ({"SIGNOR-PH9": _d("accept")}, "unknown signor_id"),
        ({"SIGNOR-PH1": _d("flag")}, "note"),
        ({"SIGNOR-PH1": _d("relation", "x", relation="equivalent")}, "relation"),
        ({"SIGNOR-PH1": _d("relation", "x", relation="exact")}, "unchanged"),
        ({"SIGNOR-PH1": _d("reject", "x")}, "verdict"),
        ({"SIGNOR-PH1": _d("flag", "a\tb")}, "tab or newline"),  # Review Focus 2
        ({"SIGNOR-PH1": _d("flag", "a\nb")}, "tab or newline"),
        ({"SIGNOR-PH1": _d("accept", date="2099-01-01")}, "future"),
        ({"SIGNOR-PH1": _d("accept", date="12/12/2026")}, "date"),
        ({"SIGNOR-PH3": _d("relation", "x", relation="close")}, "go_id"),  # none has no target
    ],
)
def test_bad_decisions_are_refused(
    signor: Dataset, go: Dataset, decisions: dict[str, Any], match: str
) -> None:
    table = _table(ROW1, ROW2, ROW3)
    with pytest.raises(ReviewError, match=match):
        apply_review(table, _review(table, decisions), signor, go, today=TODAY)


def test_wrong_table_hash_is_refused(signor: Dataset, go: Dataset) -> None:
    table = _table(ROW1, ROW2, ROW3)
    review = _review(_table(ROW1, ROW2), {})
    with pytest.raises(ReviewError, match=hashlib.sha256(table).hexdigest()[:12]):
        apply_review(table, review, signor, go, today=TODAY)


def _write(path: Path, ds: Dataset) -> Path:
    write_dataset(path, {k: list(ds.of(k)) for k in ("entity",)}, [], {})
    return path


def test_rule_violation_fails_and_cli_leaves_table_unchanged(  # Review Focus 3
    signor: Dataset,
    go: Dataset,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    second = ROW2.replace("GO:0000002\tsynthetic process two", "GO:0000001\tsynthetic process one")
    table_path = tmp_path / "map.tsv"
    table_path.write_bytes(_table(ROW1, second, ROW3))
    before = table_path.read_bytes()
    review = tmp_path / "review.json"
    review.write_text(
        json.dumps(_review(before, {"SIGNOR-PH2": _d("relation", "same", relation="exact")})),
        encoding="utf-8",
    )
    args = ["derive", "apply-review", "--table", str(table_path), "--review", str(review)]
    args += [
        "--signor",
        str(_write(tmp_path / "s", signor)),
        "--go",
        str(_write(tmp_path / "g", go)),
    ]
    assert cli.main(args) == 2
    err = capsys.readouterr().err
    assert "apply-review failed" in err and "second exact" in err and "map.tsv:3" in err
    assert table_path.read_bytes() == before
    assert sorted(p.name for p in tmp_path.iterdir()) == ["g", "map.tsv", "review.json", "s"]


def test_cli_applies_and_reports(
    signor: Dataset, go: Dataset, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    table_path = tmp_path / "map.tsv"
    table_path.write_bytes(_table(ROW1, ROW2, ROW3))
    review = tmp_path / "review.json"
    decisions = {"SIGNOR-PH1": _d("accept"), "SIGNOR-PH2": _d("flag", "unsure")}
    review.write_text(json.dumps(_review(table_path.read_bytes(), decisions)), encoding="utf-8")
    args = ["derive", "apply-review", "--table", str(table_path), "--review", str(review)]
    args += [
        "--signor",
        str(_write(tmp_path / "s", signor)),
        "--go",
        str(_write(tmp_path / "g", go)),
    ]
    assert cli.main(args) == 0
    assert "applied: 2 verdicts (accepted 1, revised 0, flagged 1)" in capsys.readouterr().out
    assert "\taccepted\t2026-" in table_path.read_text(encoding="utf-8")


REVISED = (
    "SIGNOR-PH2\tSynthetic_phenotype_2\texact\tGO:0000002\tsynthetic process two"
    "\tagent_judgement;curator_judgement\tnarrower\trevised\t2026-12-01\twas close; same process"
)


@pytest.mark.parametrize(
    ("note", "tail"),
    [
        ("", "\trevised\t2026-12-12\twas close; same process; confirmed 2026-12-12"),
        (
            "still right",
            "\trevised\t2026-12-12\twas close; same process; confirmed 2026-12-12: still right",
        ),
    ],
)
def test_accept_on_revised_row_keeps_the_curator_history(  # review I-2
    signor: Dataset, go: Dataset, note: str, tail: str
) -> None:
    table = _table(ROW1, REVISED, ROW3)
    review = _review(table, {"SIGNOR-PH2": _d("accept", note)})
    row = _rows(apply_review(table, review, signor, go, today=TODAY))[1]
    assert row.endswith(tail)
    assert row.split("\t")[2] == "exact"


def test_flag_removes_curator_judgement(signor: Dataset, go: Dataset) -> None:  # review I-3
    earlier = ROW1.replace("agent_judgement\t", "agent_judgement;curator_judgement\t").replace(
        "\tunreviewed\t\t", "\taccepted\t2026-12-01\t"
    )
    table = _table(earlier, ROW2, ROW3)
    review = _review(table, {"SIGNOR-PH1": _d("flag", "second thoughts")})
    row = _rows(apply_review(table, review, signor, go, today=TODAY))[0]
    assert row.split("\t")[5] == "name_label;agent_judgement"


def test_note_starting_with_a_quote_round_trips(signor: Dataset, go: Dataset) -> None:  # I-4
    table = _table(ROW1, ROW2, ROW3)
    note = '"Autophagy" here means bulk autophagy'
    review = _review(table, {"SIGNOR-PH1": _d("flag", note)})
    row = _rows(apply_review(table, review, signor, go, today=TODAY))[0]
    assert row.endswith(f"\tflagged\t2026-12-12\t{note}")
