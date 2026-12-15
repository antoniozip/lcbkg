# S2-05: First knowledge release and gate G2 — design

**Date:** 2026-12-15 · **Status:** awaiting user approval · **Decisions by the user:** release policy A, scope 1, build approach A (2026-12-14/15)

## Intent

Close PLAN.md gate G2 with the project's first versioned knowledge release. The release must have published counts and coverage, and a validation report that checks every G2 criterion and every PLAN §7 hard gate against evidence. Ingestion is complete (S2-01 to S2-04). What is missing is a release-mode build and the gate report.

**Non-goals:**
- publishing or pushing the release anywhere (it stays local until the user says otherwise);
- the G3 work: projections, export, benchmarks;
- new sources;
- inventing quality thresholds (PLAN §7: thresholds come after a baseline).

**Anti-goals:**
- a release that hides its quarantine;
- a "release-ready" flag that can be earned while an unexpected rejection is present;
- any claim of completeness or precision without a reference.

## Decisions (user)

1. **Release policy A: an expected, reviewed quarantine.**
   - A store is release-ready when all of the following hold:
     - it was built in release mode;
     - SHACL conforms;
     - every quarantined record carries a reason code listed in the config's `expected_quarantine`, each listed code with a written justification.
   - Any other reason code blocks the release.
   - This matches PLAN §7 ("quarantined records are excluded and counted"). It amends ADR 0001's invariant, which required zero quarantine.
   - For this release the only expected code is `secondary_id_shared`: 2,679 UniProt demerged accessions, each claimed by two or more current entries. They can't be honest identity mappings.
2. **Scope 1:** the full energy-stress store as built in S2-04c, every species-specific record labelled with its taxon. The report publishes counts per taxon.
3. **Build approach A:** SHACL runs inside one release-mode build.
   - Measured on the S2-04c store (2026-12-14, workstation, 32 cores / 503 GB): load 4.3 min, RDF conversion 42 min (15.1 M triples), SHACL 4 h 15 min, conforms, peak 20 GB.
   - Reproducibility is checked with a second build with SHACL off, comparing content hashes. The content hash covers records, not the SHACL step.

## Design

- **Config:** `BuildConfig` gains `expected_quarantine: dict[str, str]`, mapping a reason code to its justification. The default is empty, so existing configs behave as before.
- **Build manifest:** gains `expected_quarantine` (the codes and justifications used) and `unexpected_quarantine` (count per code). This is an additive field change: the manifest schema version is bumped and the old manifests stay readable.
- **The `release_ready` invariant becomes:** release mode, `shacl_conforms is True`, and no quarantined record outside `expected_quarantine`.
  - `release_ready_unearned` is still raised when the invariant is claimed without being met.
  - Tests cover each case:
    - the expected code alone passes;
    - an unexpected code blocks;
    - expected and unexpected together block;
    - SHACL off blocks;
    - non-release mode blocks;
    - an empty `expected_quarantine` with a non-empty quarantine blocks, which is the old behaviour.
- **`configs/release.toml`:**
  - the same inputs as `configs/energy_stress.toml`;
  - `release = true`, `shacl = true`, `emit_rdf` at the builder's choice;
  - `expected_quarantine = {secondary_id_shared = "…"}`.

  The release is named **`lcbkg-2026.12.0`** (calendar version; the patch number counts rebuilds within a month) and written to `data/releases/lcbkg-2026.12.0`.
- **Gate report** `docs/reports/release-lcbkg-2026.12.0.md`, computed by a script from the release, never written by hand:
  - each G2 criterion and each PLAN §7 hard gate, with numerator/denominator and pass/fail;
  - counts per record type, source and taxon;
  - mapping coverage, rejection rate and duplicate rate;
  - context completeness for assertions and events;
  - evidence distribution;
  - the licence and attribution list, from the source manifests: Reactome CC0, the other eleven sources CC BY 4.0.
  - Metrics without a threshold are reported as baselines.
  - Criteria the project cannot yet measure are reported as not met or not measured, never as passed. Examples: benchmark latency (G3) and the causal-precision sample (it needs reviewers).
- **ADR:** an amendment to ADR 0001, or a new ADR 0014 "Release policy", recording the decision, the alternatives B and C, and the consequences.
- **Verification:**
  - the competency tests pass against the release;
  - the full gate passes;
  - the reproducibility check passes.

## Left to the builder

- The exact `BuildConfig`/manifest field names.
- Whether the gate-report script lives in `scripts/` or behind a CLI command.
- The exact format of the per-taxon tables.
- Whether `emit_rdf` writes the Turtle file to the release: its size is a cost question. It is the builder's call, recorded in the ledger.
