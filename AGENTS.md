# AGENTS.md — LCB-KG repository instructions

## 1. Mission and authority

Build the Large Cellular Biology Knowledge Graph (LCB-KG) described in [PLAN.md](PLAN.md): a contextualized, evidence-aware semantic graph of cellular biology, with reproducible projections into mechanistic models.

This file defines standing repository instructions for coding/research agents. Follow explicit user instructions and more specific repository instructions when applicable. Read PLAN.md, README.md, existing ADRs, relevant schemas, tests and source contracts before changing code. Do not assume a repository or component already exists simply because it appears in the proposed roadmap.

Scientific correctness, provenance and reproducibility take precedence over edge count, runtime convenience and attractive output. Never present unimplemented or untested work as complete.

## 2. Non-negotiable scientific invariants

- Keep gene, transcript, protein, protein form, complex, molecular activity, process and phenotype semantically distinct. Never merge by display name alone.
- Every imported assertion must trace to a source version and original record. Preserve publication IDs and experimental metadata when supplied; never invent citations, results, parameters, or confidence values.
- Keep observed/curated claims, derived/inferred claims and hypotheses distinguishable. LLM-generated or ML-predicted claims are candidate hypotheses until validated and explicitly promoted by an approved review process.
- Preserve taxon, cell type, compartment, tissue, state, intervention and temporal information when available. Unknown is not universal, negative or absent. Do not silently fill missing context.
- Never infer species identity or mechanistic equivalence from orthology, gene symbols or sequence similarity alone. Cross-species transfer is opt-in, explicitly labeled inference.
- Do not convert coexpression, proximity, STRING functional association, ontology participation or statistical association into causal activation/inhibition.
- A regulatory sign concerns an affected variable in a defined context. Directness, sign, evidence strength and confidence are separate fields. Keep opposing claims rather than averaging them away.
- Do not assume arbitrary predicates are transitive, symmetric, invertible or composable. Inferences require documented semantics and provenance.
- Represent biochemical reactions/transport as n-ary events with participant roles and coefficients when known. Preserve compartments and molecular forms; flag missing or unbalanced reactions rather than guessing.
- A knowledge graph is not an executable model. Boolean update rules, kinetics, units, initial conditions, parameters, assumptions, solver settings and validation must be explicit.
- Keep scientific facts and implementation hypotheses distinct in docs. Do not claim novelty or predictive accuracy without prior-art comparison and independent evaluation.

If a source cannot support the intended semantics, use a weaker truthful relation, leave the field unknown, or quarantine the record with a reason. Do not silently discard or strengthen claims.

## 3. Agent roles and delegation

These are logical responsibilities, not a claim that multiple agents are available. One agent may cover several roles sequentially. If parallel agents are available, the orchestrator assigns non-overlapping file ownership and provides a contract; shared schemas require coordinated review.

| Role | Owns / produces | Required handoff |
|---|---|---|
| Orchestrator / architect | ADRs, milestone scope, interfaces, integration and release gates | Task IDs, dependencies, file ownership, acceptance criteria |
| Ontology curator | Entity/predicate registry, ontology mappings, SHACL, context semantics | Mapping table, domain/range, ambiguous cases, semantic tests |
| Source integration engineer | Source adapters, snapshots, manifests, normalized records | Source version/license, mapping stats, rejected records, fixtures |
| Scientific curator | Mechanism review, evidence adjudication, domain competency questions | Claim-level evidence trace, uncertainties and contradiction cases |
| Graph engineer | Storage adapters, query, context matching, causal/reaction projections | API contract, provenance-preserving output, benchmark and tests |
| Modeling engineer | MIR, logical/kinetic/metabolic exporters and simulators | Rules/parameters/units, assumptions, source assertion IDs, model checks |
| QA and reproducibility reviewer | Independent scientific and engineering validation | Pass/fail gates, exact commands, reproducibility report, blockers |
| Documentation/release engineer | README, data dictionary, source docs, release manifests | Versioned docs, license notes, changelog, artifact hashes |

Scientific review is separate from authoring when practicable. If the same agent implements and reviews, report that limitation. Agents may not approve their own uncertain biological assertions merely to meet an ingestion target.

### Delegation contract

Each delegated task must specify: task ID, goal, inputs and versions, allowed file paths, output schema/interface, forbidden assumptions, acceptance tests, and upstream dependencies. Each result must include changed files, commands/results, assumptions, source references, known limitations and unresolved blockers. Do not let agents concurrently modify canonical schemas or shared migrations without explicit ownership. Integrate small changes and rerun cross-module tests after merges.

## 4. Required workflow for every task

1. Inspect repository state, existing interfaces, relevant tests and PLAN.md. Identify unrelated changes and leave them untouched.
2. Determine task scope and acceptance criteria. For nontrivial changes, record a short implementation plan and dependencies.
3. Verify source contracts and relevant biological/technical semantics before implementing. Prefer official upstream docs, pinned files and original evidence; record references in source docs/ADRs.
4. Add or update tests, including adverse and scientific negative cases. Implement the smallest coherent change; avoid speculative framework building.
5. Run relevant lint, type, unit, integration and scientific tests. Run full local CI checks before marking a release-ready change.
6. Inspect diff for incorrect semantics, provenance loss, nondeterminism, secrets, restricted data and accidental changes.
7. Update docs, data schemas, source manifests, migrations and ADRs when interfaces or decisions change.
8. Report outcomes using the handoff template in section 15. If blocked, deliver partial validated work and state what remains; do not claim success for unrun tests.

Do not commit, push, publish, overwrite upstream artifacts, delete user data or perform destructive migrations without appropriate user authorization. Do not overwrite unrelated work. Prefer additive changes and explicit migration files. Never fabricate tool output.

## 5. Repository boundaries and style

Proposed paths (adapt to actual repository state):

- `schemas/`, `ontologies/`: versioned canonical contracts, predicate registry, mappings and semantic validation.
- `src/lcbkg/sources/`: resource-specific parsing and normalization adapters, no business logic hidden in storage.
- `src/lcbkg/normalize/`, `validate/`: shared identity resolution, mapping, quarantine and validation.
- `src/lcbkg/store/`, `query/`, `project/`: persistence, semantic retrieval and derived graph operations.
- `src/lcbkg/models/`: MIR and model compilers, solver/export interfaces.
- `tests/fixtures/`: small, offline, license-compatible fixtures with provenance; synthetic records labeled.
- `data/raw/`, `data/normalized/`, `data/releases/`: generated data ignored by default; track lightweight manifests and permitted samples only.
- `docs/adr/`, `docs/sources/`, `docs/semantics/`, `docs/models/`: decision records and scientific contracts.

Python defaults: Python >=3.11; typed public interfaces; `pyproject.toml`; deterministic lockfile; Ruff and pytest; standard logging; explicit exceptions and structured quarantine reasons. Use composition and straightforward modules over unnecessary abstractions. Avoid global mutable state. Do not introduce a graph server, heavy framework or LLM dependency into the MVP without an ADR and justification. Pin versions and document migration paths.

Use snake_case for Python code and serialized field names, stable CURIE/IRI identifiers for entities/predicates, and explicit schema versions. Keep display labels separate from identity. Use UTF-8, consistent newlines, stable sort order, canonical JSON hashing and explicit null handling. Ensure timestamp/time-zone semantics are documented. Do not hash transient run timestamps into content-addressed artifacts.

## 6. Identity, ontology and schema rules

- Resolve entities using source identifiers, taxon, entity type and curated cross-references. Record mapping method, mapping version, mapping relation and unresolved/ambiguous candidates.
- Treat `exact`, `close`, `broad`, `narrow` and unresolved mapping statuses differently. Only a justified identity mapping may merge records; preserve original IDs.
- Prefer existing GO, RO, NCBI Taxonomy, Cell Ontology, ChEBI, ECO, PROV-O, Uberon and other established terms where appropriate. Verify actual IRI and semantics against the pinned ontology version.
- Project-local predicates/classes require a definition, stable identifier, domain/range, examples and counterexamples, inference properties and review. Do not casually introduce an ontology term that duplicates an existing concept.
- Distinguish OWL class axioms from assertion instances. Use SHACL and application validation for closed-world data contracts; OWL open-world semantics alone do not enforce field completeness.
- Breaking schema/semantic changes require a version bump, migration guidance, test fixtures and ADR. Preserve read compatibility where practical.
- Canonical records are the source of truth; graph databases and exports are derived, rebuildable representations. Do not hand-edit them to correct data.

## 7. Source adapter contract

Implement each source in an isolated module. The adapter must expose equivalent operations to:

```text
fetch_or_locate(snapshot_config) -> immutable snapshot + manifest
parse(snapshot) -> iterator[raw record]
normalize(raw record, mapping_context) -> normalized records or quarantine
validate(normalized records) -> accepted records + structured errors
report() -> counts, coverage, warnings, hashes and license metadata
```

Names/signatures may evolve via reviewed interfaces. Support local snapshots and offline fixtures. Fetch only through documented channels; respect licenses, access limits and terms. Never commit tokens, credentials, proprietary payloads or personal information. Avoid logging sensitive data.

A manifest must document source version/snapshot, original URLs, retrieval date, checksum, license/reuse constraints, adapter and mapping versions, supported species, citation and limitations. A missing official version can be represented by a dated content-hashed snapshot; do not invent a release number.

Records must retain upstream IDs and raw-record pointers or permitted source references. Adapters must not silently skip malformed records. Emit input/accepted/quarantined/filtered counts with documented accounting when one input yields multiple outputs. Handle format changes with explicit failures or quarantine, not permissive accidental parsing.

For aggregated resources, preserve upstream lineage where available; multiple database records are not automatically independent experimental replications.

## 8. Context and evidence handling

Default query policies must be documented. For strict context queries, unknown or incompatible taxon/cell-type/compartment/state values do not count as matches. Hierarchical ontology matching (e.g., subclass expansion) may be allowed when explicit and semantically appropriate; report its use. A permissive exploration mode may include unknown contexts but must label them.

All path outputs retain assertion IDs, predicates, source/evidence references, context qualifiers, direction and directness, and any inference steps. Return an explicit ambiguity/conflict indication when compatible claims disagree. A negative regulatory effect is not the same as a negative experimental finding or a negated assertion.

Do not infer that a graph path exists simultaneously in a cell merely because each edge exists somewhere in the graph. Context compatibility is necessary but may not establish temporal co-occurrence or sufficiency. Document path restrictions and distinguish candidate mechanistic paths from validated causal chains.

## 9. Graph projection and model compilation

### Regulatory projection

- Use an explicit allowlist of causal predicates. Exclude observational edges from strict causal graphs.
- Specify source/target variable meaning (activity, abundance, concentration, etc.) and context. If sign is unresolved, do not force a signed edge.
- Compose signs only for eligible paths; record assumptions, avoid claiming that a composed sign establishes a net biological effect.
- Bound graph traversal by path length, context and resource constraints; preserve cycles and competing mechanisms as appropriate.

### Reaction projection

- Preserve reaction identity, stoichiometry, participants, compartments, directionality and catalyst provenance.
- Keep unknown coefficients or charges explicit; validate balance when data is sufficient. Do not silently invent exchange reactions or bounds.

### Executable models

- Use versioned model intermediate representation (MIR). Every variable/rule/parameter must include source assertion IDs and/or a labeled assumption.
- Boolean rules require explicit logical combinations, update policy, inputs and initial states. A signed graph alone is insufficient to determine them.
- ODEs require explicit rate laws, units, parameter sources/ranges, initialization and solver configuration. Illustrative parameters are never presented as fitted or measured. Check dimensional consistency, positivity and relevant invariants.
- Flux models require stoichiometric matrix, boundary/exchange conditions, bounds, objective and feasibility checks. An optimum is conditional on these assumptions.
- Export to suitable SBML packages when supported; validate exports and document lossy transformations. Do not claim SBML compatibility before validation.
- Do not silently repair an underspecified model. Return a structured missing-information report or generate a separately labeled illustrative model only when authorized by task scope.

## 10. Testing and scientific validation

Tests should cover at least:

| Category | Required checks |
|---|---|
| Schema | Required fields, enums, valid IDs, type/domain/range constraints |
| Identity | Same-label collisions, gene vs protein, isoforms, taxon mismatch, ambiguous maps |
| Evidence | Source/version/record trace, no missing provenance for imported released assertions |
| Context | Unknown vs specified, strict vs permissive, incompatible species/cell types, contradictory signs |
| Causality | Association cannot leak into strict paths; direct/indirect distinctions; invalid predicate composition |
| Reactions | Participant roles, stoichiometry, compartments, known balance failures, reversibility |
| Serialization | Canonical -> RDF -> canonical round-trip for required semantics; stable IDs; export provenance |
| Reproducibility | Identical pinned inputs yield identical canonical content hashes |
| Query | Competency question positive/negative controls and evidence explanations |
| Modeling | Rule/parameter provenance, missing input failure, known perturbation cases, solver/export checks |

Use offline unit tests and fixtures by default. Live upstream integration tests must be marked separately and opt-in; record release versions and do not depend on network for routine CI. Synthetic fixtures may not be promoted into biological data releases. Add regression tests for any corrected scientific error.

Evaluate biological claims and predictions using independent reference cases where possible. If ground truth is partial or expert review is unavailable, state that limitation. For ML evaluation, guard against publication/source duplication, temporal leakage and related entity leakage; keep predicted assertions separate.

## 11. Commands and CI

These are target commands to establish during repository initialization, not a claim they currently exist. Respect actual documented commands once the project is implemented. Suggested baseline:

```bash
python -m pip install -e '.[dev]'
python -m pytest -q
python -m ruff check .
python -m ruff format --check .
python -m mypy src/lcbkg
```

Proposed CLI contracts (implement incrementally):

```bash
lcbkg validate --input data/normalized
lcbkg build --config configs/mvp.yaml --offline
lcbkg query --config configs/mvp.yaml --question energy-stress
lcbkg project --kind causal --context configs/contexts/human.yaml
lcbkg model validate --input examples/models/energy_stress.json
```

Do not report these commands as working until executed successfully. CI must separate offline core tests, optional integration tests and heavier simulation/benchmark tasks. If a check cannot run, report the exact reason and any alternative check performed.

## 12. Performance and reproducibility

Prefer measured bottlenecks over premature optimization. Use streaming parsers, indexed identity lookup and bounded traversals where helpful. Record dataset release, graph size, hardware/software, workload, query latency statistics and limitations for benchmarks.

All graph builds must be traceable to source manifests, configuration, schema/mapping versions, code revision and dependency lock. Use deterministic identifiers and ordering; seed stochastic computations. Report random seeds, solver tolerances, numerical libraries and versioned assumptions. Keep raw source snapshots immutable. Record artifact hashes and lineage. Never use live mutable endpoints as the sole input of a published experiment.

## 13. Documentation and ADRs

Update README setup and CLI examples when behavior changes. For each adapter maintain a source contract documenting semantics, version, mapping rules, excluded fields, limitations, licensing and validation.

ADRs should include: status, decision, alternatives, rationale, scientific/engineering consequences, risks, reversibility and validation. Required initial ADRs: canonical data representation; identifier resolution; contextualized assertion/evidence model; source licensing and snapshot policy; query/inference semantics; model compilation contract; backend adoption criteria.

Use precise scientific language. Say `associated with` when only association is supported, `candidate mechanism` for an unvalidated path, and `illustrative simulation` for assumed parameters. Do not use words like causal, validated, predictive or complete without the corresponding evidence or criteria.

## 14. Definition of done and release checklist

A task is done only when:

- Scope and acceptance criteria are satisfied, or deviations are explicitly documented.
- Relevant tests were executed and pass; unrun/failing checks are disclosed and block claims of release readiness when material.
- No new unsupported biological claims, identity merges, context generalizations or causal promotions are introduced.
- Imported released records have complete required provenance and reference integrity; invalid records are quarantined and counted.
- Docs, schemas, configs and migrations agree with actual code and behavior.
- Outputs are reproducible and source/data license requirements are respected.
- Changes are isolated from unrelated user work; no unauthorized destructive or external action occurred.
- The final handoff specifies assumptions, limitations, exact verification results and remaining blockers.

Before release, evaluate the corresponding PLAN.md gate; publish a versioned validation report and manifests. Do not lower gates to pass a build without explicit documented review. A failed gate may yield an explicitly experimental artifact, never an unlabeled production release.

## 15. Agent handoff template

```markdown
### Task: <ID and title>
Status: completed | partial | blocked

**Implemented**
- <specific changes and paths>

**Scientific and architectural decisions**
- <decision, evidence/source, assumptions and rationale>

**Verification**
- <exact command>: <pass/fail/not run, relevant output>
- <fixture or dataset version and coverage>

**Artifacts and interfaces**
- <paths, schema version, hashes where relevant>

**Limitations / blockers**
- <unverified assumptions, missing evidence, failures, next actions>

**Next dependency**
- <task ID or none>
```

## 16. Default next action

If starting from an empty repository, begin with PLAN.md Phase 0 and backlog item `S0-01`: scaffold the package, tests, CI and initial ADRs. Then implement the minimal semantic contract and fixtures before bulk ingestion. Do not jump to a large graph database, automated literature extraction, GNN training or whole-cell simulation.
