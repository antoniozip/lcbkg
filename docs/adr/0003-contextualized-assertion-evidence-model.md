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

## Implementation notes (S0-02, schema 0.1.0)

- `Qualifiers.sign` is `+1`, `-1` or null; `negated=true` expresses an explicit negative finding, distinct from inhibition.
- `subject_variable` / `object_variable` state which property (activity, abundance, ...) a claim concerns.
- `observed` / `imported_curated` assertions and events require evidence; `inferred` requires an `InferenceRecord`; `hypothesis` may lack evidence.
- No numeric project confidence field exists; upstream scores are kept verbatim as `Evidence.source_scores`.
- `Context.time` is free text pending a structured representation.
- `ReactionEvent` shares the same epistemic-status invariants (`require_evidence_for_status`) and may carry an `InferenceRecord`.
- `Entity.ontological_level` (class vs. instance) is required; it is never defaulted.
- Non-finite floats (NaN/inf) are rejected on all records because JSON would serialize them as null.
- Mapping records carry a `mapping_id`; `exact` mappings require a source record or justification; `source_xref` mappings require a source.
- Non-illustrative model assumptions require `supporting_assertion_ids`.
- **Deferred:** a signed assertion does not yet require `object_variable`. Requiring it now would force adapters to guess the affected variable when a source (e.g. SIGNOR) does not state it. Revisit with the predicate registry (S1-01): candidate rule is "strict causal projection excludes signed assertions with unknown `object_variable`" rather than rejecting them at ingestion.

## Open questions

- Whether assertion IDs are content-derived (hash of subject/predicate/object/context) or minted.
- Representation of time and of interventions.
- Explicit negative findings vs. negated assertions.
