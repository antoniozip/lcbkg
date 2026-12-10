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
- **Context** (`lcbkg.query.context`): exact comparison, no hierarchy expansion (opt-in expansion added in S2-01d, below); strict mode excludes unknown (`unknown:<field>`) and differing (`incompatible:<field>`) values; permissive mode includes unknown values with `unknown_context:<field>` flags.
- **Causal projection** (`lcbkg.project.causal`): every assertion becomes an edge or an exclusion with reasons (`undefined_predicate`, `non_causal_predicate`, `negated_finding`, `sign_conflict`, `unsigned`, `affected_variable_unknown`, `domain_violation`, `range_violation`, `not_direct`, `inferred_excluded`, `hypothesis_excluded`, context reasons). The sign is the qualifier sign, else the predicate's intrinsic sign; a disagreement excludes the assertion. This activates the rule deferred in ADR 0003: strict projections require a known `object_variable`; permissive mode includes such edges with a flag. Edges keep evidence ids, context and inference provenance (rule id, premise ids). Disagreements are surfaced, never averaged: `conflicts` are included edges with opposite signs for the same source and target whose affected variables are equal or unknown (unknown may hide a conflict); `contests` list included edges opposed by excluded assertions in a compatible context (opposite-sign hypotheses/inferred claims, negated findings).
- **Paths** (`lcbkg.query.paths`): breadth-first, simple paths only, `max_length` <= 6 (default 4); `max_paths` keeps the shortest paths and `max_expansions` bounds total work, with `truncated`/`truncation_reason`. A path never chains edges whose specified context values differ (e.g. a human edge into a rat edge through a species-neutral node); such steps are pruned and counted. The composed sign (product of edge signs) is reported only when every join links the upstream affected variable to the same downstream subject variable; otherwise it is `null` with a caveat. Paths with disputed, inferred, hypothetical, unknown-variable or unknown-context edges carry caveats. `source == target` is rejected. Co-occurrence in one cell is never implied.
- **CLI output** records the predicate registry path and SHA-256 and lists predicates used by assertions but undefined in the registry.
- Competency questions CQ1, CQ3, CQ4 and CQ7 have positive/negative controls on the synthetic fixtures (`tests/scientific/test_competency_s1.py`). These are controls on synthetic data, not biological validation.

## Implementation notes (S2-01d: ontology hierarchy expansion)

- **Opt-in per field.** `ContextQuery.expand` lists the context fields to expand; each must have a query value. Without it, values are compared exactly, as before. CLI: `lcbkg query paths --compartment <GO CC id> --expand compartment --hierarchy <dataset|store>`. Only `compartment_id` (GO cellular components) is expandable in schema 0.1.0; `Context` has no process field, so GO biological processes are not used for context matching. Cell type (CL), tissue (Uberon) and taxon (NCBITaxon) expansion need those ontologies pinned first.
- **Closure** (`lcbkg.query.hierarchy.ContextHierarchy`): reflexive-transitive upward closure over `OntologyRelation` axioms whose subject and object are both cellular components: `subclass_of` and existential restrictions whose relation is "part of". The relation id is resolved by label from the resolved RO predicate registry (`--relation-registry`, default `ontologies/predicates/lcbkg_predicates.jsonl`), never hard-coded; on GO 2026-08-05 it equals the id GO's own `part_of` typedef resolves to. If a followed relation matches no axiom (registry and hierarchy source disagree on identifiers) the CLI fails instead of silently degrading to `is_a` only. `has part`, `regulates`, `occurs in` and other relations are not followed; axioms on obsolete terms are ignored. Cycle-safe; memoized per term.
- **Matching semantics.** A record value that is the queried term or a descendant matches (`context_expanded:<field>` flag when not equal): GO `part_of`/`is_a` are all-some, so a claim located in the mitochondrial matrix is located in some mitochondrion. A record value that is an *ancestor* of the queried term is broader: the claim may or may not hold in the sub-compartment, so strict mode excludes it (`broader:<field>`) and permissive mode includes it with a `broader_context:<field>` flag (and a path caveat). Unrelated values such as siblings stay `incompatible:<field>`. Record values the hierarchy cannot place (absent, wrong entity type, obsolete) are `unresolved:<field>` in both modes: their relation to the query is unknown, which is neither a match nor evidence of incompatibility. Query terms that are unknown, of the wrong entity type or obsolete are rejected (by `match_context` as well as `project_causal`); `replaced_by` is never followed. Passing a hierarchy without `expand` is an error, not silently ignored.
- **Conflicts and contests** use the same pairwise rule as path joins (`lcbkg.query.context.merge_contexts`): two claims can oppose each other only if every context field both specify is equal or, for an expanded field, one value lies within the other. Opposite signs in sibling compartments (or, generally, in two different species or states) are not a conflict; a negated finding contests an edge only if its context can coincide with the edge's. This also closes a pre-S2-01d gap where fields the query left unspecified were not compared. A negated finding stated only for a broader compartment than queried is excluded in strict mode and therefore does not contest (as for unknown context); permissive mode includes it.
- **Paths.** Under expansion, two edges whose values for an expanded field differ may chain only if one is a descendant of the other; the path keeps the more specific value and gets the caveat that contexts are hierarchy-related, not identical. Siblings (e.g. matrix and intermembrane space) are still pruned. This is a candidate-mechanism allowance, not evidence of co-localization.
- **Reporting.** Projection notes state which fields were expanded and how broader values were treated; CLI output adds `context_hierarchy` (input, SHA-256 of each file read, followed relations with ids, registry path and SHA-256, term/axiom counts, skipped-axiom counts, unused followed relations, source versions) and records `expand` in the policy; paths with edges matched via expansion carry a caveat.
- **GO 2026-08-05 closure:** 4600 cellular components (523 obsolete); 4696 `is_a` + 1802 `part of` axioms used; 9120 restrictions with other relations and 58016 axioms between non-component terms skipped; no cycles among active components. Integration tests check known relations by exact GO label (e.g. matrix within mitochondrion, mitochondrion within cytoplasm and organelle, cytosol within cytoplasm; nucleus not within cytoplasm; matrix and intermembrane space unrelated).
- **Limitations.** GO's OBO `part_of` is all-some and says nothing about every instance of the parent; expansion therefore only goes downward. OWL-only axioms are not used. Expansion requires loading and validating the GO dataset (about 1.5 min wall time and 360 MB peak RSS on the workstation under load for the 2026-08-05 normalized dataset); a precomputed closure artifact is deferred until measured as a real bottleneck. `--relation-registry` defaults to the registry of the source checkout.

## Open questions

- ~~Sign composition and conflicts; path bounds~~ resolved for S1-03 as above.
- ~~Ontology hierarchy expansion for context matching~~ compartments via GO in S2-01d (above); cell type, tissue and taxon expansion await pinned CL, Uberon and NCBITaxon.
- Whether projections should also require predicate domain/range checks at validation time rather than only at query time.
