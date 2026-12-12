"""Apply a curator review file to the phenotype mapping table (S2-02g).

The curation page exports ``review-<sha12>.json``::

    {"table_sha256": "...", "exported_at": "...",
     "decisions": {"SIGNOR-PH31": {"verdict": "accept", "note": "", "date": "2026-12-12"}}}

``verdict`` is ``accept`` (row accepted as drafted), ``relation`` (with ``relation``: the
new mapping relation) or ``flag`` (the curator doubts the target). Notes are required for
``relation`` and ``flag``. The review date is the day the curator decided, taken from the
file, never the day of applying. Accepting a ``revised`` row confirms the curator's own
revision: it stays ``revised`` and its note keeps the history. Flagging removes
``curator_judgement`` from the row's evidence.

:func:`apply_review` refuses a file made for another version of the table, rewrites only
the decided rows, then re-checks the whole new table against the SIGNOR and GO datasets
(:func:`lcbkg.derive.phenotype_map.check_rows`). The latest verdict replaces any earlier
review of a row. Nothing here edits a GO target; a relation changed to ``none`` drops the
target and keeps it in the review note.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import hashlib
import re
from collections.abc import Mapping
from typing import Any

from lcbkg.derive.phenotype_map import (
    COLUMNS,
    RELATIONS,
    MapRow,
    PhenotypeMapError,
    check_rows,
    parse_table,
)
from lcbkg.validate.dataset import Dataset

VERDICTS = frozenset({"accept", "relation", "flag"})
_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


class ReviewError(ValueError):
    """The review file is malformed, stale, or would break a table rule."""


def _date(value: object, today: dt.date, where: str) -> str:
    if not isinstance(value, str) or not _ISO_DATE.fullmatch(value):
        raise ReviewError(f"{where}: date {value!r} is not an ISO date (YYYY-MM-DD)")
    try:
        parsed = dt.date.fromisoformat(value)
    except ValueError as exc:
        raise ReviewError(f"{where}: date {value!r} is not an ISO date (YYYY-MM-DD)") from exc
    if parsed > today:
        raise ReviewError(f"{where}: date {value} is in the future")
    return value


def _note(value: object, where: str) -> str:
    if not isinstance(value, str):
        raise ReviewError(f"{where}: note must be a string")
    if any(c in value for c in "\t\n\r"):
        raise ReviewError(f"{where}: note contains a tab or newline")
    return value.strip()


def _with_curator(evidence: tuple[str, ...]) -> tuple[str, ...]:
    return evidence if "curator_judgement" in evidence else (*evidence, "curator_judgement")


def _decide(row: MapRow, decision: object, today: dt.date) -> MapRow:
    where = row.signor_id
    if not isinstance(decision, Mapping):
        raise ReviewError(f"{where}: a decision must be an object")
    verdict = decision.get("verdict")
    if verdict not in VERDICTS:
        raise ReviewError(f"{where}: unknown verdict {verdict!r}")
    note = _note(decision.get("note", ""), where)
    date = _date(decision.get("date"), today, where)
    if verdict == "accept" and row.review == "revised":
        # Confirming the curator's own revision keeps its history and justification.
        confirmed = f"{row.review_note}; confirmed {date}" + (f": {note}" if note else "")
        return dataclasses.replace(row, review_date=date, review_note=confirmed)
    if verdict == "accept":
        return dataclasses.replace(
            row,
            review="accepted",
            review_date=date,
            review_note=note,
            evidence=_with_curator(row.evidence),
        )
    if not note:
        raise ReviewError(f"{where}: a {verdict} verdict needs a note")
    if verdict == "flag":
        # A doubted row no longer carries the curator's approval (review I-3).
        evidence = tuple(t for t in row.evidence if t != "curator_judgement")
        return dataclasses.replace(
            row, review="flagged", review_date=date, review_note=note, evidence=evidence
        )
    relation = decision.get("relation")
    if relation not in RELATIONS:
        raise ReviewError(f"{where}: unknown relation {relation!r}")
    if relation == row.relation:
        raise ReviewError(f"{where}: relation unchanged ({relation}); use accept")
    was = f"was {row.relation}"
    go_id, go_label = row.go_id, row.go_label
    if relation == "none":
        was = f"{was} {row.go_id} {row.go_label}"
        go_id = go_label = None
    return dataclasses.replace(
        row,
        relation=str(relation),
        go_id=go_id,
        go_label=go_label,
        review="revised",
        review_date=date,
        review_note=f"{was}; {note}",
        evidence=_with_curator(row.evidence),
    )


def _fields(row: MapRow) -> tuple[str, ...]:
    return (
        row.signor_id,
        row.signor_name,
        row.relation,
        row.go_id or "",
        row.go_label or "",
        ";".join(row.evidence),
        row.note,
        row.review,
        row.review_date or "",
        row.review_note,
    )


def _serialise(rows: list[MapRow]) -> bytes:
    lines = ["\t".join(COLUMNS), *("\t".join(_fields(r)) for r in rows)]
    return ("\n".join(lines) + "\n").encode("utf-8")


def apply_review(
    table_bytes: bytes,
    review: Mapping[str, Any],
    signor: Dataset,
    go: Dataset,
    *,
    today: dt.date,
    name: str = "table",
) -> bytes:
    """Return the table bytes with the review's verdicts applied.

    Raises:
        ReviewError: on a stale or malformed review file, a bad decision, or a new table
            that fails the loader checks (naming ``<name>:<line>``).
    """
    sha = hashlib.sha256(table_bytes).hexdigest()
    claimed = review.get("table_sha256")
    if claimed != sha:
        raise ReviewError(
            f"review file is for table {str(claimed)[:12]}, but the table is {sha[:12]}"
        )
    decisions = review.get("decisions")
    if not isinstance(decisions, Mapping):
        raise ReviewError("review file has no decisions object")
    try:
        rows = parse_table(table_bytes, name)
    except PhenotypeMapError as exc:
        raise ReviewError(str(exc)) from exc
    known = {r.signor_id for r in rows}
    unknown = sorted(set(decisions) - known)
    if unknown:
        raise ReviewError(f"unknown signor_id {', '.join(unknown)}")
    new_rows = [_decide(r, decisions[r.signor_id], today) if r.signor_id in decisions else r
                for r in rows]  # fmt: skip
    data = _serialise(new_rows)
    try:
        reparsed = parse_table(data, name)
        for old, new in zip(new_rows, reparsed, strict=True):
            if _fields(old) != _fields(new):
                raise ReviewError(
                    f"{old.signor_id}: the rewritten row does not read back identically"
                )
        check_rows(reparsed, signor, go, name)
    except PhenotypeMapError as exc:
        raise ReviewError(str(exc)) from exc
    return data
