"""Opt-in: the SIGNOR phenotype -> GO mapping table against the pinned datasets (S2-02f).

Loads ``ontologies/mappings/signor_phenotype_go.tsv`` against the normalized SIGNOR Oct2026
and GO 2026-08-05 datasets. Every row is agent-drafted and unreviewed (ADR 0011).
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import pytest

from lcbkg.contracts import Entity
from lcbkg.contracts.vocab import EntityType
from lcbkg.derive.phenotype_map import load_phenotype_map
from lcbkg.validate.dataset import load_dataset

pytestmark = [pytest.mark.integration, pytest.mark.scientific]

REPO = Path(__file__).resolve().parents[2]
TABLE = REPO / "ontologies" / "mappings" / "signor_phenotype_go.tsv"
SIGNOR = REPO / "data" / "normalized" / "signor" / "Oct2026"
GO = REPO / "data" / "normalized" / "go" / "2026-08-05"


def test_table_covers_every_signor_phenotype_and_loads_against_pinned_go() -> None:
    if not (SIGNOR / "entities.jsonl").is_file() or not (GO / "entities.jsonl").is_file():
        pytest.skip("normalized SIGNOR or GO dataset not present")
    signor, _ = load_dataset(SIGNOR)
    go, _ = load_dataset(GO)
    table = load_phenotype_map(TABLE, signor, go)
    phenotypes = {
        e.entity_id
        for e in signor.of("entity")
        if isinstance(e, Entity) and e.entity_type is EntityType.PHENOTYPE
    }
    assert {r.subject for r in table.rows} == phenotypes - {f"signor:{i}" for i in REMOVED}
    assert REMOVED.keys() <= {p.removeprefix("signor:") for p in phenotypes}
    assert len(table.rows) == 225
    counts = Counter(r.relation for r in table.rows)
    assert counts == EXPECTED_COUNTS
    assert Counter(r.review for r in table.rows) == EXPECTED_REVIEW


#: SIGNOR phenotypes whose rows the curator removed (review of 2026-12-12, flagged
#: "remove it"; user ruling: delete the rows). Both were `none` rows with no SIGNOR claims.
#: Every other SIGNOR phenotype must have exactly one row.
REMOVED: dict[str, str] = {
    "SIGNOR-PH71": "Urogenital_tract: an organ system, not a process",
    "SIGNOR-PH242": "Entosis: no GO process in the pinned GO",
}

#: Pinned after drafting (S2-02f), the review downgrade of PH43, PH121 and PH122 to close,
#: and the curator's removal of two `none` rows; any change must update this on purpose.
EXPECTED_COUNTS: Counter[str] = Counter(
    {"exact": 159, "close": 32, "none": 17, "broad": 13, "narrow": 4}
)

#: The curator reviewed every row on 2026-12-12 and accepted all remaining ones (S2-02g).
EXPECTED_REVIEW: Counter[str] = Counter({"accepted": 225})
