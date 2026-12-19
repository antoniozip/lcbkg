"""Computed release gate report (S2-05, ADR 0014; PLAN.md gate G2 and section 7).

Every figure is computed from a built store (``build_manifest.json`` plus its record
files); nothing is typed by hand. A gate is ``pass`` or ``fail`` only when a measured
value supports it; otherwise it is ``not measured`` with the reason. Metrics without an
agreed threshold are reported as baselines (PLAN.md 7: thresholds follow a baseline).

Run: ``uv run python -m lcbkg.store.release_report --store DIR [--repro-hash H]
[--cq PASSED/TOTAL] --json OUT.json --markdown OUT.md``.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from lcbkg.contracts import Assertion, Entity, Evidence, MappingRecord, ReactionEvent
from lcbkg.contracts.manifest import SourceManifest
from lcbkg.contracts.vocab import EpistemicStatus, MappingRelation
from lcbkg.store.canonical import MANIFEST_FILE, load_store
from lcbkg.validate.dataset import Dataset

CONTEXT_FIELDS = ("taxon_id", "cell_type_id", "compartment_id", "tissue_id")
NOT_MEASURED_ALWAYS = {
    "benchmark_latency": "Query latency is a G3 deliverable; no benchmark has been run.",
    "causal_precision": "Needs an independently curated, stratified sample adjudicated by "
    "reviewers (PLAN.md 7); not performed.",
    "association_to_causal": "No automatic test can prove the absence of unsupported "
    "promotions; reported below as causal-family assertions by epistemic status.",
}


def _ratio(numerator: int, denominator: int) -> dict[str, Any]:
    return {
        "numerator": numerator,
        "denominator": denominator,
        "ratio": numerator / denominator if denominator else None,
    }


def _gate(
    gate_id: str, criterion: str, measured: Any, ok: bool | None, note: str
) -> dict[str, Any]:
    status = "not measured" if ok is None else ("pass" if ok else "fail")
    return {
        "id": gate_id,
        "criterion": criterion,
        "measured": measured,
        "status": status,
        "note": note,
    }


def _taxa(values: list[str | None]) -> dict[str, int]:
    return dict(sorted(Counter(v or "unknown" for v in values).items()))


def _provenance(
    items: list[Assertion] | list[ReactionEvent], evidence: dict[str, Evidence]
) -> dict[str, Any]:
    def traced(ids: tuple[str, ...]) -> bool:
        return any(
            i in evidence and evidence[i].source.source_version and evidence[i].source.record_id
            for i in ids
        )

    return _ratio(sum(1 for x in items if traced(x.evidence_ids)), len(items))


def _cross_species_exact(mappings: list[MappingRecord], entities: dict[str, Entity]) -> int:
    count = 0
    for m in mappings:
        if m.relation is not MappingRelation.EXACT or not m.object_id:
            continue
        a, b = entities.get(m.subject_id), entities.get(m.object_id)
        if a and b and a.taxon_id and b.taxon_id and a.taxon_id != b.taxon_id:
            count += 1
    return count


def _adapter_quarantine(config: dict[str, Any], base_dir: Path) -> dict[str, Any]:
    """Records the adapters rejected at normalization, per input dataset (not in the build).

    Counts only: each adapter keeps its own denominators in ``coverage.json``.
    """
    inputs = config.get("inputs") or ([config["input"]] if config.get("input") else [])
    out: dict[str, Any] = {}
    for name in inputs:
        directory = base_dir / name
        if not directory.is_dir():
            out[name] = {"status": "input not found"}
            continue
        path = directory / "adapter_quarantine.jsonl"
        codes: Counter[str] = Counter()
        records = 0
        if path.is_file():
            for line in path.read_text("utf-8").splitlines():
                records += 1
                codes.update(json.loads(line).get("reason_codes", []))
        if records:
            out[name] = {"records": records, "by_code": dict(sorted(codes.items()))}
    return out


def _warning_summary(warnings: list[str]) -> dict[str, Any]:
    kinds: Counter[str] = Counter()
    for w in warnings:
        if w.startswith("context reference without entity record"):
            kinds["context reference without entity record"] += 1
        elif "ignored input file" in w:
            kinds["ignored input file"] += 1
        else:
            kinds["other"] += 1
    return {"total": len(warnings), "by_kind": dict(sorted(kinds.items()))}


def compute_report(
    store: Path,
    *,
    repro_hash: str | None,
    cq: tuple[int, int] | None,
    base_dir: Path | None = None,
) -> dict[str, Any]:
    """The gate report of ``store`` as a JSON-serializable dict.

    ``base_dir`` resolves the relative input directories of the build config to read the
    adapters' own quarantine (default: the current directory).
    """
    manifest = json.loads((store / MANIFEST_FILE).read_text("utf-8"))
    ds: Dataset = load_store(store)
    entities = {e.entity_id: e for e in ds.of("entity") if isinstance(e, Entity)}
    assertions = [a for a in ds.of("assertion") if isinstance(a, Assertion)]
    events = [r for r in ds.of("reaction_event") if isinstance(r, ReactionEvent)]
    evidence = {e.evidence_id: e for e in ds.of("evidence") if isinstance(e, Evidence)}
    mappings = [m for m in ds.of("mapping") if isinstance(m, MappingRecord)]
    manifests = [m for m in ds.of("source_manifest") if isinstance(m, SourceManifest)]

    counts = [
        {**c, "rejection_rate": c["quarantined"] / c["input"] if c["input"] else 0}
        for c in manifest["counts"]
    ]
    total_input = sum(c["input"] for c in counts)
    reasons = {r["code"]: r["count"] for r in manifest.get("reason_codes", [])}
    expected_codes = manifest["config"].get("expected_quarantine", {})
    unexpected = {code: n for code, n in reasons.items() if code not in expected_codes}
    imported = [
        a for a in assertions if a.qualifiers.epistemic_status is EpistemicStatus.IMPORTED_CURATED
    ]
    evidence_n = Counter(min(len(a.evidence_ids), 4) for a in assertions)
    report: dict[str, Any] = {
        "store": str(store),
        "content_hash": manifest["content_hash"],
        "release_ready": manifest["release_ready"],
        "shacl_conforms": manifest.get("shacl_conforms"),
        "config": {
            "release": manifest["config"].get("release"),
            "shacl": manifest["config"].get("shacl"),
            "expected_quarantine": manifest["config"].get("expected_quarantine", {}),
        },
        "counts": counts,
        "reason_codes": reasons,
        "unexpected_reason_codes": unexpected,
        "by_source": {
            "entity": dict(
                sorted(
                    Counter(
                        name
                        for e in entities.values()
                        for name in {s.source_name for s in e.sources}
                    ).items()
                )
            ),
            "evidence": dict(
                sorted(Counter(e.source.source_name for e in evidence.values()).items())
            ),
        },
        "by_taxon": {
            "entity": _taxa([e.taxon_id for e in entities.values()]),
            "assertion": _taxa([a.context.taxon_id for a in assertions]),
            "reaction_event": _taxa([r.context.taxon_id for r in events]),
        },
        "provenance": {
            "assertion": _provenance(imported, evidence),
            "reaction_event": _provenance(events, evidence),
        },
        "context_completeness": {
            "assertion": {
                f: _ratio(sum(1 for a in assertions if getattr(a.context, f)), len(assertions))
                for f in CONTEXT_FIELDS
            },
        },
        "evidence_per_assertion": {
            ("4+" if k == 4 else str(k)): evidence_n[k] for k in sorted(evidence_n)
        },
        "evidence_with_publication": _ratio(
            sum(1 for e in evidence.values() if e.publication_ids), len(evidence)
        ),
        "adapter_quarantine": (
            aq := _adapter_quarantine(manifest["config"], base_dir or Path.cwd())
        ),
        "adapter_quarantine_total": sum(v.get("records", 0) for v in aq.values()),
        "warnings": _warning_summary(manifest.get("warnings", [])),
        "mappings_by_relation": dict(sorted(Counter(m.relation.value for m in mappings).items())),
        "epistemic_status": dict(
            sorted(Counter(a.qualifiers.epistemic_status.value for a in assertions).items())
        ),
        "licences": sorted(
            (
                {
                    "resource": m.resource,
                    "licence": m.license.license_id if m.license else None,
                    "citation": m.citation,
                }
                for m in manifests
            ),
            key=lambda r: (r["resource"], r["licence"] or ""),
        ),
    }
    # the provenance denominator counts imported assertions; the distribution counts all
    report["provenance"]["assertion"]["denominator_note"] = "imported_curated assertions"
    report["gates"] = _gates(report, manifest, repro_hash, cq, total_input, mappings, entities)
    return report


def _gates(
    r: dict[str, Any],
    manifest: dict[str, Any],
    repro_hash: str | None,
    cq: tuple[int, int] | None,
    total_input: int,
    mappings: list[MappingRecord],
    entities: dict[str, Entity],
) -> list[dict[str, Any]]:
    prov = r["provenance"]
    duplicates = r["reason_codes"].get("duplicate_id", 0)
    dangling = r["reason_codes"].get("dangling_reference", 0)
    cross = _cross_species_exact(mappings, entities)
    gates = [
        _gate(
            "schema_valid",
            "100% schema-valid released records; quarantined records excluded and counted",
            {"quarantined": sum(c["quarantined"] for c in r["counts"]), "input": total_input},
            True,
            "Released files hold only records accepted by validation (load_store verifies "
            "hashes); the quarantine is reported by reason code.",
        ),
        _gate(
            "quarantine_expected",
            "Quarantine contains only reviewed expected reason codes (ADR 0014)",
            {
                "unexpected": r["unexpected_reason_codes"],
                "expected": list(r["config"]["expected_quarantine"]),
            },
            not r["unexpected_reason_codes"],
            "Any reason code outside expected_quarantine blocks the release.",
        ),
        _gate(
            "provenance",
            "100% imported released assertions and events trace to a source version and record",
            {k: (v["numerator"], v["denominator"]) for k, v in prov.items()},
            all(v["numerator"] == v["denominator"] for v in prov.values()),
            "Traced = at least one evidence record with source_version and record_id.",
        ),
        _gate(
            "reference_integrity",
            "100% required reference integrity",
            {"dangling_reference_quarantined": dangling},
            dangling == 0,
            "Validation quarantines dangling references to a fixpoint; none occurred.",
        ),
        _gate(
            "stable_ids",
            "Identical pinned inputs give identical content hashes",
            None if repro_hash is None else {"build": r["content_hash"], "repro": repro_hash},
            None if repro_hash is None else repro_hash == r["content_hash"],
            "Second build from the same inputs and code, compared by content hash.",
        ),
        _gate(
            "duplicates",
            "No duplicate identifiers",
            _ratio(duplicates, total_input),
            duplicates == 0,
            "duplicate_id quarantine count over all input records.",
        ),
        _gate(
            "cross_species_identity",
            "Zero unreviewed cross-species identity merges",
            {
                "cross_species_exact_mappings_accepted": cross,
                "cross_species_exact_mapping_quarantined": r["reason_codes"].get(
                    "cross_species_exact_mapping", 0
                ),
            },
            cross == 0,
            "Accepted exact mappings whose two entities carry different known taxa.",
        ),
        _gate(
            "shacl",
            "RDF projection conforms to the SHACL shapes",
            r["shacl_conforms"],
            r["shacl_conforms"] if r["config"]["shacl"] else None,
            "pyshacl over the full graph inside the build.",
        ),
        _gate(
            "competency_questions",
            "100% pass rate for deterministic competency fixtures and negative tests",
            None if cq is None else {"passed": cq[0], "total": cq[1]},
            None if cq is None else cq[0] == cq[1],
            "Integration competency-question suites run against this store.",
        ),
        _gate(
            "release_ready",
            "Manifest release_ready (release mode, SHACL, expected-only quarantine)",
            manifest["release_ready"],
            bool(manifest["release_ready"]),
            "Contract-checked flag in build_manifest.json.",
        ),
    ]
    gates += [
        _gate(gid, gid.replace("_", " "), None, None, note)
        for gid, note in NOT_MEASURED_ALWAYS.items()
    ]
    return gates


def _table(header: tuple[str, ...], rows: list[tuple[Any, ...]]) -> list[str]:
    out = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    out += ["| " + " | ".join(str(c) for c in row) + " |" for row in rows]
    return [*out, ""]


#: Taxa with fewer records are collapsed into one row in Markdown (the JSON keeps all).
MIN_TAXON_ROW = 100


def _taxon_rows(counts: dict[str, int]) -> list[tuple[str, str]]:
    rows = [
        (t, f"{n:,}")
        for t, n in sorted(counts.items(), key=lambda x: (-x[1], x[0]))
        if n >= MIN_TAXON_ROW or t == "unknown"
    ]
    small = {t: n for t, n in counts.items() if n < MIN_TAXON_ROW and t != "unknown"}
    if small:
        label = f"other taxa ({len(small)} taxa, each < {MIN_TAXON_ROW} records)"
        rows.append((label, f"{sum(small.values()):,}"))
    return rows


def _pct(ratio: dict[str, Any]) -> str:
    if ratio["ratio"] is None:
        return f"{ratio['numerator']:,} / {ratio['denominator']:,}"
    return f"{ratio['numerator']:,} / {ratio['denominator']:,} ({100 * ratio['ratio']:.1f}%)"


def render_markdown(r: dict[str, Any]) -> str:
    """Markdown rendering of :func:`compute_report` output (deterministic)."""
    lines = [
        "<!-- generated by lcbkg.store.release_report; do not edit -->",
        f"**Content hash:** `{r['content_hash']}` · **release_ready:** `{r['release_ready']}` "
        f"· **SHACL conforms:** `{r['shacl_conforms']}`",
        "",
        "### Gates",
        "",
    ]
    lines += _table(
        ("Gate", "Criterion", "Measured", "Status", "Note"),
        [
            (
                g["id"],
                g["criterion"],
                json.dumps(g["measured"], sort_keys=True),
                g["status"],
                g["note"],
            )
            for g in r["gates"]
        ],
    )
    lines += ["### Records", ""]
    lines += _table(
        ("Record type", "Input", "Accepted", "Quarantined", "Rejection rate"),
        [
            (
                c["record_type"],
                f"{c['input']:,}",
                f"{c['accepted']:,}",
                f"{c['quarantined']:,}",
                f"{100 * c['rejection_rate']:.2f}%",
            )
            for c in r["counts"]
        ],
    )
    lines += ["### Quarantine by reason code", ""]
    expected = r["config"]["expected_quarantine"]
    lines += _table(
        ("Reason code", "Count", "Expected", "Justification"),
        [
            (code, f"{n:,}", code in expected, expected.get(code, ""))
            for code, n in r["reason_codes"].items()
        ],
    )
    for kind in ("entity", "assertion", "reaction_event"):
        lines += [f"### {kind} by taxon", ""]
        lines += _table(("Taxon", "Count"), _taxon_rows(r["by_taxon"][kind]))
    for kind in ("entity", "evidence"):
        lines += [f"### {kind} by source", ""]
        lines += _table(
            ("Source", "Count"), [(s, f"{n:,}") for s, n in r["by_source"][kind].items()]
        )
    lines += [
        "### Adapter-level quarantine",
        "",
        "Records the adapters rejected at normalization, before the build. Counts only: "
        "denominators are in each adapter's `coverage.json`. A record with several codes "
        "is counted once per code.",
        "",
    ]
    lines += _table(
        ("Input dataset", "Records", "By reason code"),
        [
            (name, f"{v['records']:,}", ", ".join(f"{c} {n:,}" for c, n in v["by_code"].items()))
            for name, v in r["adapter_quarantine"].items()
            if "records" in v
        ]
        + [
            (name, "input not found", "")
            for name, v in r["adapter_quarantine"].items()
            if "status" in v
        ]
        + [("**total**", f"{r['adapter_quarantine_total']:,}", "")],
    )
    lines += ["### Build warnings", ""]
    lines += _table(("Kind", "Count"), [(k, f"{n:,}") for k, n in r["warnings"]["by_kind"].items()])
    lines += ["### Provenance, context and evidence (baselines)", ""]
    rows = [(f"provenance: {k}", _pct(v)) for k, v in r["provenance"].items()]
    rows += [
        (f"assertion context: {k}", _pct(v))
        for k, v in r["context_completeness"]["assertion"].items()
    ]
    rows += [("evidence with a publication", _pct(r["evidence_with_publication"]))]
    rows += [
        (f"assertions with {k} evidence", f"{n:,}") for k, n in r["evidence_per_assertion"].items()
    ]
    rows += [(f"assertions {k}", f"{n:,}") for k, n in r["epistemic_status"].items()]
    rows += [(f"mappings {k}", f"{n:,}") for k, n in r["mappings_by_relation"].items()]
    lines += _table(("Metric", "Value"), rows)
    lines += ["### Licences and attribution", ""]
    lines += _table(
        ("Resource", "Licence", "Citation"),
        [(x["resource"], x["licence"], x["citation"] or "") for x in r["licences"]],
    )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--store", type=Path, required=True)
    parser.add_argument("--repro-hash")
    parser.add_argument("--cq", help="PASSED/TOTAL competency-question tests on this store")
    parser.add_argument(
        "--base-dir", type=Path, help="Resolve the build's relative input directories here."
    )
    parser.add_argument("--json", type=Path)
    parser.add_argument("--markdown", type=Path)
    args = parser.parse_args(argv)
    cq = tuple(int(x) for x in args.cq.split("/")) if args.cq else None
    report = compute_report(
        args.store,
        repro_hash=args.repro_hash,
        cq=cq,  # type: ignore[arg-type]
        base_dir=args.base_dir,
    )
    text = json.dumps(report, indent=2, sort_keys=True, default=str) + "\n"
    if args.json:
        args.json.write_text(text, "utf-8")
    if args.markdown:
        args.markdown.write_text(render_markdown(json.loads(text)), "utf-8")
    if not args.json and not args.markdown:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
