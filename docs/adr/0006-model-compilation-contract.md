# ADR 0006: Model compilation contract

**Status:** Proposed  
**Date:** 2026-12-09  
**Deciders:** TBD (requires review; drafted from PLAN.md during S0-01)

## Context

PLAN.md Phase 4 and AGENTS.md 9: a knowledge graph is not an executable model.

## Decision (proposed)

- A versioned model intermediate representation (MIR) holds variables, types, units, initial conditions, rules, parameters, reactions, compartments, constraints, assumptions and source assertion IDs.
- Boolean rules require explicit logic and update policy; signed edges alone are insufficient.
- ODE/flux models require explicit rate laws/bounds, units and parameter provenance; illustrative parameters are labeled.
- Underspecified models yield a structured missing-information report, not silent repair.

## Alternatives considered

- Generate models directly from graph topology.

## Rationale

To be completed at review. Initial rationale is given in the referenced PLAN.md/AGENTS.md sections.

## Scientific and engineering consequences

To be completed at review.

## Risks

To be completed at review.

## Reversibility

To be completed at review.

## Validation

G4: every rule traces to assertions/assumptions; perturbation tests; SBML export validation.

## Open questions

- MIR serialization format and versioning.
- Logical solver choice; SBML qual/FBC validation tooling.
