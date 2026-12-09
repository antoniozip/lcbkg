# ADR 0004: Source licensing and snapshot policy

**Status:** Proposed  
**Date:** 2026-12-09  
**Deciders:** TBD (requires review; drafted from PLAN.md during S0-01)

## Context

AGENTS.md 7 and PLAN.md 4 require pinned immutable snapshots, manifests and license review before integration.

## Decision (proposed)

- Each source adapter consumes an immutable snapshot described by a manifest (version or dated content hash, URLs, retrieval date, checksums, license, adapter/mapping version, citation, limitations).
- Raw snapshots are not committed; only manifests and license-compatible fixtures are tracked.
- Redistribution follows the most restrictive applicable upstream terms.

## Alternatives considered

- Query live upstream endpoints at build time (rejected: not reproducible).

## Rationale

To be completed at review. Initial rationale is given in the referenced PLAN.md/AGENTS.md sections.

## Scientific and engineering consequences

To be completed at review.

## Risks

To be completed at review.

## Reversibility

To be completed at review.

## Validation

Manifest schema validation; CI check that no raw data is tracked.

## Open questions

- Project code license and data release license(s).
- Storage location for raw snapshots (OneDrive sync is unsuitable for large files).
- Per-source license review owner.
