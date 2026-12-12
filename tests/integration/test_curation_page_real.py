"""Opt-in: the curation page builds from the pinned inputs (S2-02g).

Also checks that the page's impact counts agree with the bridge rule: summed over the
exact rows, they equal the bridge claims derived from the same inputs (1,142).
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from lcbkg.contracts.predicate import PredicateRegistry
from lcbkg.derive.curation_page import page_rows, read_definitions, read_descriptions, render_page
from lcbkg.derive.phenotype_bridge import impact_counts
from lcbkg.derive.phenotype_map import load_phenotype_map
from lcbkg.validate.dataset import load_dataset

pytestmark = [pytest.mark.integration, pytest.mark.scientific]

REPO = Path(__file__).resolve().parents[2]
TABLE = REPO / "ontologies" / "mappings" / "signor_phenotype_go.tsv"
SIGNOR = REPO / "data" / "normalized" / "signor" / "Oct2026"
GO = REPO / "data" / "normalized" / "go" / "2026-08-05"
IDENTITY = [REPO / "data" / "normalized" / "uniprot" / f"{s}-2026_04" for s in ("human", "rodents")]
PHENOTYPES = REPO / "data" / "raw" / "signor-phenotypes" / "snapshot-2026-12-10" / "SIGNOR-PH.csv"
GO_OBO = REPO / "data" / "raw" / "go" / "2026-08-05" / "go.obo"
PREDICATES = REPO / "ontologies" / "predicates" / "lcbkg_predicates.jsonl"


def test_page_builds_from_pinned_inputs_and_impact_matches_the_rule() -> None:
    needed = [SIGNOR / "entities.jsonl", GO / "entities.jsonl", PHENOTYPES, GO_OBO]
    needed += [d / "entities.jsonl" for d in IDENTITY]
    if not all(p.is_file() for p in needed):
        pytest.skip("pinned SIGNOR, GO, UniProt or raw snapshot files not present")
    signor, _ = load_dataset(SIGNOR)
    go, _ = load_dataset(GO)
    identity = [load_dataset(d)[0] for d in IDENTITY]
    table = load_phenotype_map(TABLE, signor, go)
    impact = impact_counts(signor, go, table, PredicateRegistry.load(PREDICATES), identity)
    rows = page_rows(table, read_descriptions(PHENOTYPES), read_definitions(GO_OBO), impact)
    assert len(rows) == 225  # two rows removed by the curator
    assert sum(r["impact"] for r in rows if r["relation"] == "exact") == 1142
    assert sum(r["total"] for r in rows) == 1507
    assert all(r["go_definition"] for r in rows if r["go_id"])  # every target has a definition
    assert sum(1 for r in rows if r["description"] is None) == 7
    html = render_page(rows, hashlib.sha256(TABLE.read_bytes()).hexdigest(), "2026-12-12")
    assert html.count("<script>") == 1
