"""Dataset loading, cross-record checks, quarantine and CLI tests (S1-01)."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from lcbkg import cli
from lcbkg.contracts import Assertion
from lcbkg.normalize.ids import mint_id
from lcbkg.validate.checks import ValidationPolicy, ValidationReport, validate_dataset
from lcbkg.validate.dataset import load_dataset
from lcbkg.validate.prefixes import PrefixRegistry

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "synthetic_v0_1"


@pytest.fixture
def workdir(tmp_path: Path) -> Path:
    target = tmp_path / "ds"
    shutil.copytree(FIXTURES, target)
    (target / "invalid_cases.jsonl").unlink()
    return target


def _rows(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def _write(path: Path, rows: list[dict[str, Any]]) -> None:
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


def _run(directory: Path, release: bool = False) -> ValidationReport:
    dataset, quarantine = load_dataset(directory)
    return validate_dataset(
        dataset, PrefixRegistry.load(), ValidationPolicy(release=release), quarantine
    )


def _codes(report: ValidationReport) -> dict[str | None, tuple[str, ...]]:
    return {q.record_id or q.location: q.reason_codes for q in report.quarantined}


def test_fixtures_pass(workdir: Path) -> None:
    report = _run(workdir)
    assert report.quarantined == []
    summary = report.summary()
    assert summary["accepted_total"] == 40
    assert summary["quarantined_total"] == 0


def test_release_mode_rejects_synthetic(workdir: Path) -> None:
    report = _run(workdir, release=True)
    reasons = report.summary()["reason_codes"]
    assert isinstance(reasons, dict)
    assert reasons["synthetic_in_release"] == 9
    assert "prefix_not_releasable" in reasons


def test_malformed_lines_are_quarantined_with_location(workdir: Path) -> None:
    path = workdir / "entities.jsonl"
    path.write_text(path.read_text(encoding="utf-8") + "{bad json\n\n", encoding="utf-8")
    report = _run(workdir)
    found = {q.location: q.reason_codes for q in report.quarantined}
    assert found == {"entities.jsonl:15": ("json_invalid",), "entities.jsonl:16": ("blank_line",)}


def test_schema_invalid_record_gets_contract_code(workdir: Path) -> None:
    rows = _rows(workdir / "entities.jsonl")
    rows[1] = {**rows[1], "taxon_id": None}
    _write(workdir / "entities.jsonl", rows)
    report = _run(workdir)
    assert _codes(report)["example:protein-kin1"] == ("taxon_required",)


def test_dangling_reference_cascades(workdir: Path) -> None:
    # Remove protein-kin1: as-001, as-006 (object) and map-001 (subject) must fail.
    rows = [
        r for r in _rows(workdir / "entities.jsonl") if r["entity_id"] != "example:protein-kin1"
    ]
    _write(workdir / "entities.jsonl", rows)
    codes = _codes(_run(workdir))
    for rid in ("example:as-001", "example:as-006", "example:map-001"):
        assert codes[rid] == ("dangling_reference",), rid


def test_quarantined_premise_invalidates_inferred_claim(workdir: Path) -> None:
    rows = _rows(workdir / "assertions.jsonl")
    for r in rows:
        if r["assertion_id"] == "example:as-002":
            r["predicate_id"] = "UNKNOWNPFX:positively_regulates"
    _write(workdir / "assertions.jsonl", rows)
    codes = _codes(_run(workdir))
    assert codes["example:as-002"] == ("unknown_prefix",)
    assert codes["example:as-009"] == ("dangling_reference",)  # premise quarantined
    assert codes["example:asm-002"] == ("dangling_reference",)  # assumption support


def test_duplicate_ids_quarantine_all_copies(workdir: Path) -> None:
    rows = _rows(workdir / "evidence.jsonl")
    _write(workdir / "evidence.jsonl", [*rows, rows[0]])
    report = _run(workdir)
    dupes = [q for q in report.quarantined if "duplicate_id" in q.reason_codes]
    assert len(dupes) == 2


@pytest.mark.scientific
def test_cross_species_exact_mapping_rejected(workdir: Path) -> None:
    rows = _rows(workdir / "mappings.jsonl")
    rows.append(
        {
            **rows[0],
            "mapping_id": "example:map-003",
            "subject_id": "example:protein-kin1",
            "object_id": "example:protein-kin1-rat",
            "method": "manual_curation",
            "source": None,
            "justification": "same symbol in both species",
        }
    )
    _write(workdir / "mappings.jsonl", rows)
    assert _codes(_run(workdir))["example:map-003"] == ("cross_species_exact_mapping",)


@pytest.mark.scientific
def test_secondary_id_claimed_across_species_or_primary_rejected(workdir: Path) -> None:
    """A secondary accession demerged into two species' entries must not resolve to either."""
    rows = _rows(workdir / "mappings.jsonl")
    base = {
        **rows[0],
        "relation": "exact",
        "method": "source_secondary_id",
        "candidate_ids": [],
        "justification": "secondary accession",
    }
    rows += [
        {**base, "mapping_id": "example:sec-1", "subject_id": "example:protein-kin1",
         "object_id": "example:old-acc"},
        {**base, "mapping_id": "example:sec-2", "subject_id": "example:protein-kin1-rat",
         "object_id": "example:old-acc"},
        {**base, "mapping_id": "example:sec-3", "subject_id": "example:protein-kin1",
         "object_id": "example:protein-sensor"},
        {**base, "mapping_id": "example:sec-4", "subject_id": "example:protein-kin1",
         "object_id": "example:unique-old-acc"},
    ]  # fmt: skip
    _write(workdir / "mappings.jsonl", rows)
    codes = _codes(_run(workdir))
    assert codes["example:sec-1"] == codes["example:sec-2"] == ("secondary_id_shared",)
    assert codes["example:sec-3"] == ("secondary_id_is_primary",)
    assert "example:sec-4" not in codes


def test_minted_id_mismatch_detected(workdir: Path) -> None:
    rows = _rows(workdir / "assertions.jsonl")
    good = Assertion.model_validate(rows[0])
    minted = mint_id(good)
    rows.append({**rows[0], "assertion_id": minted})
    rows.append({**rows[0], "assertion_id": "lcbkg:a-" + "0" * 32})
    _write(workdir / "assertions.jsonl", rows)
    codes = _codes(_run(workdir))
    assert minted not in codes
    assert codes["lcbkg:a-" + "0" * 32] == ("minted_id_mismatch",)


def test_cli_validate(workdir: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["validate", "--input", str(workdir), "--shacl"]) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["shacl_conforms"] is True
    quarantine = tmp_path / "q.jsonl"
    code = cli.main(
        ["validate", "--input", str(workdir), "--release", "--quarantine", str(quarantine)]
    )
    assert code == 1
    assert len(quarantine.read_text(encoding="utf-8").splitlines()) == 39
    assert cli.main(["validate", "--input", str(tmp_path / "missing")]) == 2


# --- review follow-ups (S1-01 code review) ------------------------------------


def test_invalid_copy_still_claims_its_id(workdir: Path) -> None:
    rows = _rows(workdir / "assertions.jsonl")
    bad = {**rows[0], "qualifiers": {**rows[0]["qualifiers"], "sign": "up"}}
    _write(workdir / "assertions.jsonl", [*rows, bad])
    report = _run(workdir)
    codes = [q.reason_codes for q in report.quarantined if q.record_id == "example:as-001"]
    assert sorted(codes) == [("duplicate_id",), ("duplicate_id", "sign_not_integer")]


@pytest.mark.scientific
def test_premise_cycle_rejected(workdir: Path) -> None:
    rows = _rows(workdir / "assertions.jsonl")
    template = next(r for r in rows if r["assertion_id"] == "example:as-009")
    cycle = [
        {
            **template,
            "assertion_id": "example:cx-1",
            "inference": {"rule_id": "r", "premise_ids": ["example:cx-2"]},
        },
        {
            **template,
            "assertion_id": "example:cx-2",
            "inference": {"rule_id": "r", "premise_ids": ["example:cx-1"]},
        },
    ]
    _write(workdir / "assertions.jsonl", [*rows, *cycle])
    codes = _codes(_run(workdir))
    assert codes["example:cx-1"] == ("premise_cycle",)
    assert codes["example:cx-2"] == ("premise_cycle",)
    assert "example:as-009" not in codes


def test_minted_prefix_on_entity_rejected(workdir: Path) -> None:
    rows = _rows(workdir / "entities.jsonl")
    rows.append({**rows[5], "entity_id": "lcbkg:a-" + "0" * 32})
    _write(workdir / "entities.jsonl", rows)
    assert _codes(_run(workdir))["lcbkg:a-" + "0" * 32] == ("minted_prefix_on_unminted_type",)


def test_same_source_record_retrieved_twice_is_one_evidence(workdir: Path) -> None:
    from lcbkg.contracts import Evidence
    from lcbkg.normalize.ids import mint_id

    rows = _rows(workdir / "evidence.jsonl")
    first = Evidence.model_validate(rows[0])
    again = Evidence.model_validate({**rows[0], "retrieval_date": "2027-01-01"})
    assert mint_id(first) == mint_id(again)  # ADR 0002: retrieval date is identity-neutral
    minted = mint_id(first)
    extra = [
        {**rows[0], "evidence_id": minted},
        {**rows[0], "evidence_id": minted, "retrieval_date": "2027-01-01"},
    ]
    _write(workdir / "evidence.jsonl", [*rows, *extra])
    dupes = [q for q in _run(workdir).quarantined if q.record_id == minted]
    assert [q.reason_codes for q in dupes] == [("duplicate_id",), ("duplicate_id",)]


def test_records_with_repeated_dangling_references_are_quarantined(workdir: Path) -> None:
    """Regression (S2-02d): a record referencing one missing entity in two places (e.g. a
    reaction participant in two roles) produced identical messages and crashed validation."""
    (workdir / "entities.jsonl").unlink()
    report = _run(workdir)
    dangling = [q for q in report.quarantined if "dangling_reference" in q.reason_codes]
    assert any(q.record_type == "reaction_event" for q in dangling)
    assert all(len(set(q.messages)) == len(q.messages) for q in dangling)
