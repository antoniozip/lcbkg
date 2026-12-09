# ADR 0002: Identifier resolution and mapping

**Status:** Proposed  
**Date:** 2026-12-09  
**Deciders:** TBD (requires review; drafted from PLAN.md during S0-01)

## Context

AGENTS.md 6 and PLAN.md 2.2/2.4: entities resolved by source ID, taxon, entity type and curated cross-references; never by label alone.

## Decision (proposed)

- Stable internal identifiers with external cross-references; display labels are not identity.
- Mapping records carry a relation (`exact`, `close`, `broad`, `narrow`, `unresolved`), method and mapping version.
- Only justified `exact` identity mappings may merge records; original IDs are preserved.
- Orthology is a relationship, never an identity merge.

## Alternatives considered

- Adopt an external ID (e.g. UniProt/NCBI Gene) directly as node identity without an internal layer.

## Rationale

To be completed at review. Initial rationale is given in the referenced PLAN.md/AGENTS.md sections.

## Scientific and engineering consequences

To be completed at review.

## Risks

To be completed at review.

## Reversibility

To be completed at review.

## Validation

Identity fixtures: same-label collisions, gene vs. protein, isoforms, taxon mismatch, ambiguous maps.

## Open questions

- Internal ID scheme (namespace, minting rule, content-derived vs. registry-assigned).
- CURIE prefix registry source (e.g. Bioregistry) and its pinning.
