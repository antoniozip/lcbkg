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

## Implementation notes (S1-03)

- **Predicate registry** (`lcbkg.contracts.predicate`, schema `predicate_definition`): every predicate has a definition, a family (PLAN.md 2.3), domain/range entity types, an optional intrinsic causal sign (causal family only), and recorded but unused `symmetric`/`transitive` flags. Causal predicates may not be symmetric. The synthetic fixtures carry their own `predicates.jsonl`; the production registry with Relation Ontology mappings is deferred to the ontology adapter (S2-01) so that RO identifiers are taken from the pinned ontology, not written from memory.
- **Lookup** (`lcbkg.query.lookup`): exact identifier, else case-insensitive exact label/synonym; every match returned separately and flagged ambiguous; an optional taxon filter keeps species-neutral entities.
- **Context** (`lcbkg.query.context`): exact comparison, no hierarchy expansion; strict mode excludes unknown (`unknown:<field>`) and differing (`incompatible:<field>`) values; permissive mode includes unknown values with `unknown_context:<field>` flags.
- **Causal projection** (`lcbkg.project.causal`): every assertion becomes an edge or an exclusion with reasons (`undefined_predicate`, `non_causal_predicate`, `negated_finding`, `sign_conflict`, `unsigned`, `affected_variable_unknown`, `domain_violation`, `range_violation`, `not_direct`, `inferred_excluded`, `hypothesis_excluded`, context reasons). The sign is the qualifier sign, else the predicate's intrinsic sign; a disagreement excludes the assertion. This activates the rule deferred in ADR 0003: strict projections require a known `object_variable`; permissive mode includes such edges with a flag. Edges keep evidence ids, context and inference provenance (rule id, premise ids). Disagreements are surfaced, never averaged: `conflicts` are included edges with opposite signs for the same source and target whose affected variables are equal or unknown (unknown may hide a conflict); `contests` list included edges opposed by excluded assertions in a compatible context (opposite-sign hypotheses/inferred claims, negated findings).
- **Paths** (`lcbkg.query.paths`): breadth-first, simple paths only, `max_length` <= 6 (default 4); `max_paths` keeps the shortest paths and `max_expansions` bounds total work, with `truncated`/`truncation_reason`. A path never chains edges whose specified context values differ (e.g. a human edge into a rat edge through a species-neutral node); such steps are pruned and counted. The composed sign (product of edge signs) is reported only when every join links the upstream affected variable to the same downstream subject variable; otherwise it is `null` with a caveat. Paths with disputed, inferred, hypothetical, unknown-variable or unknown-context edges carry caveats. `source == target` is rejected. Co-occurrence in one cell is never implied.
- **CLI output** records the predicate registry path and SHA-256 and lists predicates used by assertions but undefined in the registry.
- Competency questions CQ1, CQ3, CQ4 and CQ7 have positive/negative controls on the synthetic fixtures (`tests/scientific/test_competency_s1.py`). These are controls on synthetic data, not biological validation.

## Open questions

- ~~Sign composition and conflicts; path bounds~~ resolved for S1-03 as above.
- Ontology hierarchy expansion for context matching (needs pinned ontologies, S2-01).
- Whether projections should also require predicate domain/range checks at validation time rather than only at query time.
