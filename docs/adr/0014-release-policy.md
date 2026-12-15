# ADR 0014: Release policy with a reviewed expected quarantine

**Status:** Accepted (user decision, 2026-12-14); implemented in S2-05  
**Date:** 2026-12-15  
**Deciders:** user (policy A, scope 1, build approach A); agent drafted  
**Design:** `plan/S2-05-release-design.md`; plan `plan/S2-05-release.md`  
**Amends:** ADR 0001, the `release_ready` invariant

## Context

ADR 0001 made `release_ready` require release mode, SHACL conformance and **zero** quarantine. PLAN.md §7 says instead that "quarantined records are excluded and counted".

Every store that holds UniProt carries a quarantine that must never be released: the 2,679 `secondary_id_shared` mapping records. These are demerged accessions, each claimed as a secondary id by two or more current entries, so they cannot be honest identity mappings. Under ADR 0001 no such store could ever be release-ready.

## Decision

1. A build config may list **expected quarantine reason codes**, each with a written justification (`expected_quarantine`, a map from reason code to text).
2. **`release_ready` holds iff:**
   - the build ran in release mode;
   - SHACL conforms;
   - every reason code in the quarantine is listed in `expected_quarantine`.

   Any other code blocks the release. A record with several codes is unexpected if any one of them is not listed.
3. The manifest records `unexpected_reason_codes`, the reason codes outside the list, when the config lists expected codes. A validator checks it against `reason_codes`, so it cannot be forged.
   - Manifests without the field (other builds, and every manifest written before this ADR) stay valid: there the unexpected codes are derived as "all reason codes".
   - A dry run of the release report on the S2-04c store caught the first version rejecting such manifests; a regression test now covers it.
4. **Backward compatibility.** Empty `expected_quarantine` and `unexpected_reason_codes` are omitted from serialization. Builds that do not use the feature keep byte-identical manifests and config hashes, and with an empty list the old zero-quarantine behaviour is unchanged.
5. **Schema version 0.2.0 is amended in place.** No release has been published under 0.2.0; ADR 0010 is the precedent. The generated schema and data dictionary are regenerated.
6. **First release.**
   - Name `lcbkg-2026.12.0`: a calendar version, where the patch counts rebuilds within a month.
   - Built from `configs/release.toml`, the inputs of the S2-04c store.
   - Expected codes: `secondary_id_shared` only.
7. **SHACL runs inside the release build.**
   - Measured on the S2-04c store (2026-12-14, workstation t7910, 32 cores, 503 GB): load 4.3 min, RDF conversion 42 min (15.1 M triples), SHACL 4 h 15 min, conforms, peak 20 GB.
   - Reproducibility is checked with a second build with SHACL off, comparing content hashes. The content hash covers records, not the SHACL step.

## Alternatives

- **B. Keep zero quarantine; represent the ambiguous aliases as an accepted "ambiguous" mapping status.**
  - Rejected for now: it needs a schema change, and the ambiguity is visible only when human and rodent UniProt are validated together.
  - It stays a possible refinement.
- **C. Publish a labelled experimental release under the old rule.**
  - Rejected: G2 would stay open, and every store would hit the same wall.
- **Separate SHACL attestation step.** Rejected for the first release: more contract surface. Reconsider if release builds become frequent.
- **Chunked or parallel SHACL.** Rejected: splitting the graph changes the meaning of shapes that span record types.

## Consequences

- A release may carry a counted, justified quarantine. The release report lists it with numerator and denominator.
- Adding a code to `expected_quarantine` is a reviewed decision recorded in the release config and report, never a silent exception.
- A release build takes about 5 hours.

## Validation

Unit tests (`tests/unit/store/test_build.py`) cover:
- expected-only quarantine with release and SHACL passes;
- an unexpected code blocks;
- SHACL missing or failed, or non-release mode, blocks;
- `unexpected_reason_codes` cannot be forged;
- a justification is required;
- manifests without the feature keep their bytes.

The release build and its report check the policy end to end.
