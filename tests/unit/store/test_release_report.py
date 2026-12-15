"""Computed release gate report (S2-05, ADR 0014) on a store built from the synthetic fixture."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from lcbkg.contracts.build import BuildConfig
from lcbkg.store.build import build
from lcbkg.store.release_report import compute_report, main, render_markdown

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "synthetic_v0_1"


@pytest.fixture(scope="module")
def store(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("rr")
    source = root / "input"
    shutil.copytree(FIXTURES, source)
    (source / "invalid_cases.jsonl").unlink()
    adapter = [
        {"record_id": "x:1", "reason_codes": ["code_a"], "record_type": "reaction_event"},
        {"record_id": "x:2", "reason_codes": ["code_a", "code_b"], "record_type": "assertion"},
        {"record_id": "x:3", "reason_codes": ["code_b"], "record_type": "assertion"},
    ]
    (source / "adapter_quarantine.jsonl").write_text(
        "".join(json.dumps(r) + "\n" for r in adapter), "utf-8"
    )
    build(BuildConfig(input=str(source), shacl=False, emit_rdf=False), root / "store")
    return root / "store"


@pytest.fixture(scope="module")
def report(store: Path) -> dict[str, Any]:
    return compute_report(store, repro_hash=None, cq=None)


def _gate(report: dict[str, Any], gate_id: str) -> dict[str, Any]:
    (gate,) = [g for g in report["gates"] if g["id"] == gate_id]
    return gate


def test_counts_add_up(report: dict[str, Any]) -> None:
    for row in report["counts"]:
        assert row["input"] == row["accepted"] + row["quarantined"]
        assert row["rejection_rate"] == (row["quarantined"] / row["input"] if row["input"] else 0)


def test_taxon_counts_keep_unknown_separate(report: dict[str, Any], store: Path) -> None:
    entities = [json.loads(x) for x in (store / "entities.jsonl").read_text("utf-8").splitlines()]
    by_taxon = report["by_taxon"]["entity"]
    assert sum(by_taxon.values()) == len(entities)
    assert by_taxon.get("unknown", 0) == sum(1 for e in entities if not e.get("taxon_id"))
    assert "None" not in by_taxon and None not in by_taxon


def test_licences_come_from_the_manifests(report: dict[str, Any], store: Path) -> None:
    manifests = [json.loads(x) for x in (store / "manifests.jsonl").read_text("utf-8").splitlines()]
    assert [(r["resource"], r["licence"]) for r in report["licences"]] == sorted(
        (m["resource"], (m.get("license") or {}).get("license_id")) for m in manifests
    )


def test_provenance_and_context_are_ratios(report: dict[str, Any]) -> None:
    prov = report["provenance"]["assertion"]
    assert 0 <= prov["numerator"] <= prov["denominator"]
    for field, value in report["context_completeness"]["assertion"].items():
        assert 0 <= value["numerator"] <= value["denominator"], field
    assert sum(report["evidence_per_assertion"].values()) == sum(
        report["by_taxon"]["assertion"].values()
    )


def test_gate_statuses_are_honest(report: dict[str, Any]) -> None:
    for gate in report["gates"]:
        assert gate["status"] in {"pass", "fail", "not measured"}
        if gate["status"] == "pass":
            assert gate["measured"] is not None, gate["id"]
    assert _gate(report, "benchmark_latency")["status"] == "not measured"
    assert _gate(report, "causal_precision")["status"] == "not measured"
    assert _gate(report, "stable_ids")["status"] == "not measured"  # no repro hash given
    assert _gate(report, "competency_questions")["status"] == "not measured"
    assert _gate(report, "shacl")["status"] == "not measured"  # synthetic store: SHACL off


def test_reproducibility_and_cq_gates(store: Path, report: dict[str, Any]) -> None:
    same = compute_report(store, repro_hash=report["content_hash"], cq=(19, 19))
    assert _gate(same, "stable_ids")["status"] == "pass"
    assert _gate(same, "competency_questions")["status"] == "pass"
    other = compute_report(store, repro_hash="0" * 64, cq=(18, 19))
    assert _gate(other, "stable_ids")["status"] == "fail"
    assert _gate(other, "competency_questions")["status"] == "fail"


def test_markdown_and_cli(store: Path, tmp_path: Path) -> None:
    out_md, out_json = tmp_path / "r.md", tmp_path / "r.json"
    assert main(["--store", str(store), "--markdown", str(out_md), "--json", str(out_json)]) == 0
    text = out_md.read_text("utf-8")
    assert "not measured" in text and "| Gate |" in text
    assert json.loads(out_json.read_text("utf-8"))["content_hash"]
    assert render_markdown(json.loads(out_json.read_text("utf-8"))) == text


def test_small_taxa_are_collapsed_in_markdown_only(report: dict[str, Any]) -> None:
    many = {f"NCBITaxon:{i}": 1 for i in range(500)} | {"NCBITaxon:9606": 1000, "unknown": 7}
    data = json.loads(json.dumps(report))
    data["by_taxon"]["entity"] = many
    text = render_markdown(data)
    section = text.split("### entity by taxon")[1].split("###")[0]
    assert "| NCBITaxon:9606 | 1,000 |" in section and "| unknown | 7 |" in section
    assert "| other taxa (500 taxa, each < 100 records) | 500 |" in section
    assert "NCBITaxon:42 " not in section


def test_adapter_level_quarantine_is_reported_per_input(
    report: dict[str, Any], store: Path
) -> None:
    ((directory, entry),) = report["adapter_quarantine"].items()
    assert directory.endswith("input")
    assert entry == {"records": 3, "by_code": {"code_a": 2, "code_b": 2}}
    assert report["adapter_quarantine_total"] == 3


def test_missing_input_is_reported_not_hidden(tmp_path: Path) -> None:
    source = tmp_path / "input"
    shutil.copytree(FIXTURES, source)
    (source / "invalid_cases.jsonl").unlink()
    build(BuildConfig(input=str(source), shacl=False, emit_rdf=False), tmp_path / "store")
    shutil.rmtree(source)  # the normalized input is no longer on disk
    result = compute_report(tmp_path / "store", repro_hash=None, cq=None)
    assert result["adapter_quarantine"] == {str(source): {"status": "input not found"}}
    assert result["adapter_quarantine_total"] == 0


def test_build_warnings_are_summarized(report: dict[str, Any]) -> None:
    w = report["warnings"]
    assert w["total"] == sum(w["by_kind"].values())
    # README.md, predicates.jsonl and adapter_quarantine.jsonl are not record files
    assert w["by_kind"]["ignored input file"] == 3
    assert all(isinstance(n, int) for n in w["by_kind"].values())


def test_markdown_shows_adapter_quarantine_and_warnings(report: dict[str, Any]) -> None:
    text = render_markdown(report)
    assert "Adapter-level quarantine" in text and "code_a" in text
    assert "Build warnings" in text and "ignored input file" in text
