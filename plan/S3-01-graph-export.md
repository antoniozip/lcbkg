# S3-01: graph export of the causal and reaction projections

**Status:** drafted and built autonomously on 2026-12-19/20; **not yet approved by the user**.
**Gate:** part of G3 (PLAN.md Phase 3: "Graph exports maintain traceability").

## Scope
- `lcbkg project --kind causal|reaction --input STORE --output FILE.graphml`.
- GraphML (readable by NetworkX and Cytoscape), written with the standard library.
- Not in this slice: RDF subgraph export, regulatory projection by variable, benchmarks.

## Rulings (change any of them on review)
- No NetworkX dependency: GraphML is plain XML. Cost if wrong: add the dependency and a reader.
- Causal: one directed edge per included assertion (no merging, no net sign).
- Reaction: bipartite event/entity graph; one edge per participant, directed by written role
  (reactant -> event -> product); role, stoichiometry, compartment and side are kept, unknown
  values are omitted. Written side is not direction: each event carries `direction`.
- `capable of` catalysts become edges; negated, inferred and hypothesis claims are left out
  and counted.
- `--taxon` follows `query reactions`: events of another species are dropped, events without a
  taxon (Rhea) stay.
- Every graph carries the input, its content hash, the policy and the caveats.
