# ADR 0003: Contextualized assertion and evidence model

**Status:** Proposed  
**Date:** 2026-12-09  
**Deciders:** TBD (requires review; drafted from PLAN.md during S0-01)

## Context

PLAN.md 2.1, 2.4, 2.5: assertions a = (subject, predicate, object, context, qualifiers, evidence[]); n-ary events for reactions.

## Decision (proposed)

- Assertion identity is separate from evidence identity; differing contexts yield distinct assertions.
- Context fields: taxon, cell type, compartment, tissue, biological state, intervention, time; unknown is null, never defaulted.
- Qualifiers keep sign, directness, epistemic status and confidence as separate fields; no fabricated numeric confidence.
- Reactions/transport are event nodes with role-qualified participants, coefficients, forms and compartments.

## Alternatives considered

- Plain triples with reification only on demand.
- Single merged edge per entity pair with aggregated evidence.

## Rationale

To be completed at review. Initial rationale is given in the referenced PLAN.md/AGENTS.md sections.

## Scientific and engineering consequences

To be completed at review.

## Risks

To be completed at review.

## Reversibility

To be completed at review.

## Validation

Fixtures for conflicting claims, unknown context, inhibitory vs. negative findings, reaction stoichiometry (G1).

## Open questions

- Whether assertion IDs are content-derived (hash of subject/predicate/object/context) or minted.
- Representation of time and of interventions.
- Explicit negative findings vs. negated assertions.
