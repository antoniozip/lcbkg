# ADR 0007: Graph backend adoption criteria

**Status:** Proposed  
**Date:** 2026-12-09  
**Deciders:** TBD (requires review; drafted from PLAN.md during S0-01)

## Context

PLAN.md 3.1 and Phase 6: start local-first (files, RDFLib, NetworkX); benchmark before adopting a server.

## Decision (proposed)

- No graph server in the MVP.
- A backend is adopted only after a benchmark on a pinned dataset and named hardware shows the local path is insufficient for declared workloads, recorded in a superseding ADR.
- Any backend remains a rebuildable projection of canonical records (ADR 0001).

## Alternatives considered

- Adopt Neo4j or a triplestore from the start.

## Rationale

To be completed at review. Initial rationale is given in the referenced PLAN.md/AGENTS.md sections.

## Scientific and engineering consequences

To be completed at review.

## Risks

To be completed at review.

## Reversibility

To be completed at review.

## Validation

Benchmark report in docs/benchmarks/ with dataset release, hardware, workload and latency statistics.

## Open questions

- Workload definition and latency targets (to be declared before benchmarking).
