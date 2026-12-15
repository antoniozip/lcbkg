# S2-05 First knowledge release and gate G2 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build release `lcbkg-2026.12.0` under a release policy that allows a reviewed, expected quarantine, and publish a computed G2 gate report.

**Architecture:**
- `BuildConfig` gains `expected_quarantine` (reason code → justification).
- The `BuildManifest` invariant accepts a quarantine made only of expected codes and records expected vs unexpected counts.
- `configs/release.toml` drives a release-mode build with SHACL on.
- `scripts/release_report.py` computes the gate report from the built release, so nothing in it is written by hand.

**Tech Stack:** Python 3.11, pydantic contracts, pytest, existing `lcbkg build`.

**Spec:** `plan/S2-05-release-design.md`.

## Global Constraints

- **Release-ready means:**
  - `config.release` is true;
  - `shacl_conforms is True`;
  - every reason code in the quarantine is a key of `config.expected_quarantine`.
- `expected_quarantine` entries need non-empty justifications. When the field is empty it is omitted from serialization, so existing manifests and config hashes stay byte-identical.
- **Schema version stays 0.2.0, amended in place.** No release has been published under it; ADR 0010 is the precedent. Generated schema files are regenerated.
- **Release name** `lcbkg-2026.12.0`; output `data/releases/lcbkg-2026.12.0`. The S2-04c store is not touched.
- **The report never shows a gate as passed without a measured value.** Anything unmeasurable is `not measured`. Thresholds the plan has not set are reported as baselines.
- Heavy runs go nice'd and detached; the workstation is shared.

## Review Focus

1. A quarantine mixing expected and unexpected codes is not release-ready, and the manifest says which codes were unexpected.
2. An expected code with no records, or a quarantine with an expected code under non-release mode or without SHACL, is not release-ready.
3. Builds without `expected_quarantine` give byte-identical `build_manifest.json` (config hash unchanged).
4. Report numerators and denominators add up; per-taxon counts include `unknown` (null taxon), which is never folded into a species.
5. The report's licence list matches the source manifests exactly.

---

### Task 1: Release policy in the build contract (ADR 0014)

**Files:**
- `src/lcbkg/contracts/build.py`
- `src/lcbkg/store/build.py`
- `tests/unit/store/test_build.py`
- `tests/unit/contracts/test_build_contract.py` (create if absent)
- regenerated `schemas/0.2.0/*`
- `docs/adr/0014-release-policy.md`
- a note in ADR 0001

**Interfaces:**
- `BuildConfig.expected_quarantine: dict[str, NonEmptyStr]` (default empty; omitted when empty).
- `BuildManifest.unexpected_reason_codes: tuple[ReasonCount, ...] = ()` (omitted when empty).
- `release_ready` iff `config.release and shacl_conforms is True and not unexpected_reason_codes`.
- The validator also checks that `unexpected_reason_codes` equals the `reason_codes` not in `expected_quarantine`, so the field cannot be forged.

- [ ] **Step 1: Failing tests (contract level).** Build manifests from a valid base dict.
  - Expected-only quarantine with SHACL true and release true → `release_ready=True` is valid.
  - Unexpected code present → claiming `release_ready=True` raises `release_ready_unearned`.
  - `unexpected_reason_codes` inconsistent with `reason_codes` → raises.
  - SHACL `None`, or release false, with expected-only quarantine → claiming raises.
  - An empty `expected_quarantine` with a non-empty quarantine → claiming raises (the old behaviour).
  - Serialization of a config without `expected_quarantine` equals the pre-change JSON (golden: the S2-04c manifest's `config` block).
- [ ] **Step 2: Failing test (build level).** A tiny dataset whose only quarantine is `secondary_id_shared`, built with release, SHACL and `expected_quarantine` set, gives `release_ready=True`. The same build without `expected_quarantine` gives `False`.
- [ ] **Step 3:** RED → implement → GREEN; regenerate contracts (`verify.sh` contracts step).
- [ ] **Step 4:** ADR 0014 "Release policy":
  - the decision, alternatives B and C, consequences;
  - the measured SHACL cost;
  - the schema-in-place ruling.

  Add a pointer in ADR 0001.
- [ ] **Step 5: Commit** `feat(store): release policy with reviewed expected quarantine (ADR 0014)`.

### Task 2: Release config and builds

**Files:**
- `configs/release.toml`
- CQ tests: add an `LCBKG_CQ_STORE` environment override of `STORE` in `test_cq_energy_stress.py`, `test_cq_reactions.py` and `test_cq_reactome.py`.

- [ ] **Step 1:** `configs/release.toml`:
  - the inputs of `configs/energy_stress.toml`;
  - `release = true`, `shacl = true`, `emit_rdf = false`. This is a ruling: N-Triples of 15 M triples is a size cost, and the canonical JSONL is the release artifact.
  - `[expected_quarantine] secondary_id_shared = "<justification>"`.
- [ ] **Step 2:** Detached nice'd build into `data/releases/lcbkg-2026.12.0`.
  - Expected: `release_ready: True`, `shacl_conforms: True`, quarantine only `secondary_id_shared` 2,679.
  - The content hash equals the S2-04c store's `0f6385df…` if release mode rejects nothing new. Otherwise, investigate before going on.
- [ ] **Step 3:** Reproducibility build with SHACL off into `temp/`. Expected: same `content_hash`.
- [ ] **Step 4:** Run the CQ suite with `LCBKG_CQ_STORE=data/releases/lcbkg-2026.12.0`. Every pin except the store-hash test passes; that test still pins the S2-04c store hash and needs a ruling.
- [ ] **Step 5: Commit** `build(config): release lcbkg-2026.12.0 config; CQ store override`.

### Task 3: Gate report script

**Files:** create `scripts/release_report.py` and `tests/unit/scripts/test_release_report.py`.

**Interfaces:** `compute_report(store: Path, *, repro_hash: str | None, cq_passed: int | None, cq_total: int | None) -> dict[str, Any]` and `render_markdown(report: dict[str, Any]) -> str`. CLI: `uv run python scripts/release_report.py --store DIR --repro-hash H --cq P/T --json OUT.json --markdown OUT.md`.

- [ ] **Step 1: Failing tests** on a synthetic store built in the test from the existing build fixture:
  - per-type counts and rejection rate add up;
  - per-taxon counts include `unknown`;
  - the licence list equals the manifests' licences;
  - provenance: the share of assertions with evidence that has a source version and record id;
  - context completeness;
  - evidence distribution;
  - cross-species exact mappings among accepted records (0);
  - gate statuses are `pass` / `fail` / `not measured`. No `pass` without a value, and the latency and causal-precision gates are always `not measured`.
- [ ] **Step 2:** RED → implement → GREEN.
- [ ] **Step 3: Commit** `feat(scripts): computed release gate report`.

### Task 4: Report, docs, gate

- [ ] Run the script on the release. Write `docs/reports/release-lcbkg-2026.12.0.md` (generated, plus a short hand-written preface) and its JSON.
- [ ] Add a README release section.
- [ ] Update PLAN gate status in `docs/reports/`, not in PLAN.md.
- [ ] Run `verify.sh`.
- [ ] **Commit** `docs: release lcbkg-2026.12.0 and G2 gate report`.
