# ADR 0005: Query and inference semantics

**Status:** Proposed  
**Date:** 2026-12-09  
**Deciders:** TBD (requires review; drafted from PLAN.md during S0-01)

## Context

AGENTS.md 8-9 and PLAN.md 2.3, Phase 3: strict vs. permissive context matching and allowlisted causal projections.

## Decision (proposed)

- Strict mode: unknown or incompatible context does not match; permissive mode includes unknown context with labels.
- Ontology hierarchy expansion only when explicit and reported.
- Causal projections use an explicit predicate allowlist; observational/association edges are excluded.
- No predicate is assumed transitive, symmetric, invertible or composable without documented semantics.
- Path outputs retain assertion IDs, evidence, context, direction, directness and inference steps.

## Alternatives considered

- Open-world matching by default.

## Rationale

To be completed at review. Initial rationale is given in the referenced PLAN.md/AGENTS.md sections.

## Scientific and engineering consequences

To be completed at review.

## Risks

To be completed at review.

## Reversibility

To be completed at review.

## Validation

G3: competency fixtures; negative tests proving association-only and incompatible-context edges cannot enter strict causal paths.

## Open questions

- Sign composition rules and how conflicts are surfaced.
- Path length and resource bounds defaults.
