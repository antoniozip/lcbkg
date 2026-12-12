"""Self-contained HTML page for curating the phenotype mapping table (S2-02g).

The page embeds, per table row, what the curator needs to judge it: the SIGNOR name and
description (pinned SIGNOR phenotype list), the proposed relation and GO term with its
definition (pinned GO OBO), the evidence and agent note, the row's current review state,
and its impact: the SIGNOR claims into the phenotype that would become bridge claims if
the row were an unflagged ``exact`` mapping (:func:`impact_counts`), next to all claims
into it. Rows are sorted by impact.

The page loads nothing from the network. Data are embedded as JSON with ``<`` escaped, and
the page script renders text with ``textContent`` only. Verdicts are saved in the
browser's ``localStorage`` and exported as ``review-<sha12>.json`` for
:func:`lcbkg.derive.review.apply_review`. The page never edits GO targets.

The generated file holds SIGNOR and GO text; it belongs under the git-ignored
``data/derived/`` and is never committed.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from importlib import resources
from pathlib import Path
from typing import Any

from lcbkg.derive.phenotype_map import PhenotypeMap
from lcbkg.sources.obo import parse_quoted, read_obo
from lcbkg.sources.signor_entities import read_entity_list

MARKER = "/*LCBKG_DATA*/"


def page_rows(
    table: PhenotypeMap,
    descriptions: Mapping[str, str],
    definitions: Mapping[str, str],
    impact: Mapping[str, tuple[int, int]],
) -> list[dict[str, Any]]:
    """Page rows, sorted by impact (descending) then SIGNOR id.

    ``descriptions`` is keyed by SIGNOR id, ``definitions`` by GO id and ``impact`` by the
    phenotype CURIE. Missing or empty texts become ``None``; missing impact is zero.
    """
    rows: list[dict[str, Any]] = []
    for r in table.rows:
        eligible, total = impact.get(r.subject, (0, 0))
        rows.append(
            {
                "signor_id": r.signor_id,
                "signor_name": r.signor_name,
                "description": descriptions.get(r.signor_id) or None,
                "relation": r.relation,
                "go_id": r.go_id,
                "go_label": r.go_label,
                "go_definition": (definitions.get(r.go_id) or None) if r.go_id else None,
                "evidence": list(r.evidence),
                "note": r.note,
                "review": r.review,
                "review_date": r.review_date,
                "review_note": r.review_note,
                "impact": eligible,
                "total": total,
            }
        )
    rows.sort(key=lambda row: (-row["impact"], row["signor_id"]))
    return rows


def render_page(rows: list[dict[str, Any]], table_sha256: str, built: str) -> str:
    """The page HTML with ``rows`` embedded."""
    template = resources.files("lcbkg.derive").joinpath("curation_page.html").read_text("utf-8")
    payload = {"table_sha256": table_sha256, "built": built, "rows": rows}
    data = json.dumps(payload, ensure_ascii=False, sort_keys=True).replace("<", "\\u003c")
    if template.count(MARKER) != 1:
        raise ValueError("curation page template must contain the data marker exactly once")
    return template.replace(MARKER, data)


def read_descriptions(path: Path) -> dict[str, str]:
    """SIGNOR id -> description from the SIGNOR phenotype list (``SIGNOR-PH.csv``)."""
    entries, _ = read_entity_list(path.read_text(encoding="utf-8"))
    return {sid: entry.detail for sid, entry in entries.items()}


def read_definitions(path: Path) -> dict[str, str]:
    """GO id -> definition text from a GO OBO file (terms without ``def`` are omitted)."""
    _, stanzas = read_obo(path)
    out: dict[str, str] = {}
    for stanza in stanzas:
        term_id, definition = stanza.first("id"), stanza.first("def")
        if stanza.kind == "Term" and term_id and definition:
            out[term_id] = parse_quoted(definition)[0]
    return out
