# Large Cellular Biology Knowledge Graph (LCB-KG)

**Document:** Implementation plan  
**Status:** Proposed architecture, pre-implementation  
**Companion:** [AGENTS.md](AGENTS.md)

## 1. Vision and scientific objectives

Build an extensible, evidence-aware, machine-readable knowledge graph of eukaryotic cellular biology. The graph should encode biological identity, molecular mechanisms, biochemical reactions, spatial organization, physiological states, experimental context and provenance. It must support the extraction of context-specific regulatory networks and, where sufficient information exists, executable biological models.

The project is not simply a large collection of biomedical triples, a graph visualization, or a literature chatbot. Its distinguishing research question is:

> Can contextualized and evidence-qualified cellular knowledge be transformed reproducibly into mechanistically interpretable, experimentally testable models of cellular function?

### Objectives

- Integrate curated biological databases without losing source semantics, identifiers, evidence or licensing information.
- Represent mechanisms across molecular, subcellular, cellular and intercellular scales.
- Distinguish causal regulation, physical interaction, association, structural membership and biochemical transformation.
- Preserve species, cell type, compartment, state, intervention and time wherever supported.
- Enable traceable biological queries, causal-pathway exploration and detection of gaps or conflicting claims.
- Project selected subgraphs into signed networks, Boolean models, stoichiometric models or ODE models, with explicit assumptions and validation.
- Establish a reproducible platform that can be extended to specialized physiology and disease models.

### Scope and non-goals

Initial biological scope: human and rat mammalian cellular biology; the data model must remain species-agnostic so other eukaryotes can be incorporated. Human is the default organism for the first curated integration, not the assumed organism of any unspecified assertion. Rat is a separate namespace and a later integration target. These are engineering defaults, not exclusions from the long-term vision.

Start with signaling, metabolism, gene expression, membrane transport, organelles and cell-state regulation. Neuroscience and chronic neuropathic pain are optional downstream demonstrations, not constraints on the core ontology.

Do not attempt whole-cell simulation, exhaustive literature extraction, de novo ontology replacement, clinical recommendations, or automatic kinetic parameter inference in the MVP. A large edge count is not evidence of mechanistic completeness.

## 2. Scientific requirements and semantic model

### 2.1 Formal definition

Define the knowledge graph as

```text
K = (V, R, A, O, C, E, M)
V: biological entities and explicitly modeled events
R: typed predicates
A: contextualized assertions
O: ontologies and mappings
C: biological and experimental contexts
E: evidence and provenance records
M: model artifacts and their derivations
```

A minimal assertion has the form `a = (subject, predicate, object, context, qualifiers, evidence[])`. Its stable identifier is separate from the identifiers of the evidence records. Assertions with different biological contexts must remain distinguishable. Conflicting findings must remain queryable. Raw source records are immutable; normalization is versioned.

Graph semantics use open-world assumptions: unknown is not false. Explicit negative findings, inhibitory effects and missing information are three different concepts. A signed regulatory edge is not necessarily a direct biochemical interaction.

### 2.2 Entity classes

| Domain | Example entity classes | Preferred identity vocabulary |
|---|---|---|
| Genetic information | Gene, transcript, RNA, variant | NCBI Gene, Ensembl, RNAcentral; species-qualified |
| Proteins | Protein, isoform, proteoform, complex | UniProtKB; Complex Portal where applicable |
| Chemistry | Metabolite, ion, lipid, drug, chemical species | ChEBI; source-specific IDs if no justified mapping |
| Mechanisms | Molecular activity, binding event, reaction, transport event, modification | GO molecular function, Rhea, Reactome, PSI-MOD |
| Organization | Organelle, compartment, cellular structure | GO cellular component |
| Cellular processes | Signaling, transcription, mitosis, autophagy, membrane transport | GO biological process, Reactome |
| Physiological properties | Membrane potential, calcium concentration, flux, excitability | Typed project concepts with units; map to existing terms where possible |
| Biological context | Species, cell type, tissue, developmental stage, cell state | NCBI Taxonomy, Cell Ontology, Uberon, appropriate stage/state vocabularies |
| Perturbations and phenotypes | Intervention, phenotype, disease | OBI, ChEBI, HPO, MONDO as appropriate |
| Evidence and computation | Publication, assay, dataset, observation, assertion, model | ECO, PROV-O, OBI, identifiers.org, SBML annotations |

Never collapse gene, transcript, protein and activity into one node merely because they share a symbol. Protein forms and complexes should be distinguishable when mechanism requires it. Distinguish ontology classes from experimental instances, such as a neuron class versus a particular recorded neuron.

### 2.3 Relation families

Reuse existing Relation Ontology, GO and other compatible predicates when semantics match; otherwise define a documented project-local predicate with domain, range, inverse, inference behavior and mapping status. Do not equate predicates solely by similar names.

| Family | Examples (readable aliases) | Constraints |
|---|---|---|
| Taxonomy and structure | `is_a`, `part_of`, `has_component` | Type-aware; transitivity only when formally licensed |
| Localization and expression | `located_in`, `expressed_in` | Context-qualified; expression is not functional activity |
| Genetic | `encodes`, `transcribed_from` | Species-aware, gene/transcript/protein distinction |
| Physical | `binds_to`, `physically_interacts_with` | Not automatically causal; symmetry only for eligible predicates |
| Biochemical | `catalyzes`, `phosphorylates`, `has_reactant`, `has_product` | Identify reaction, substrate form, direction, site and stoichiometry when known |
| Causal | `positively_regulates`, `negatively_regulates`, `directly_activates`, `directly_inhibits` | Specify affected activity/process, sign, directness and context |
| Functional | `participates_in`, `required_for` | Do not equate participation with causality |
| Observational | `associated_with`, `increases_abundance_of`, `decreases_abundance_of` | Preserve assay and experimental comparison; association is not causation |
| Evidence | `supported_by`, `derived_from`, `contradicts` | Traceable source and qualified claim; contradiction requires context compatibility |

Regulatory signs describe the affected variable, not an intrinsic sign of a protein. For example, AMPK is generally activated by energy stress, not by high ATP as a generic positive input. ATP, AMP/ATP ratio and AMPK activity must be distinct variables if modeled.

### 2.4 Context and assertion records

Canonical interchange records are JSON Lines with versioned JSON Schema. The RDF serialization is defined by a versioned mapping; both representations must preserve the same assertion identifiers and qualifiers.

Illustrative record (not a curated finding; deliberately lacks evidence):

```json
{
  "schema_version": "0.1.0",
  "assertion_id": "example:assertion-001",
  "subject_id": "example:ligand",
  "predicate_id": "example:positively_regulates",
  "object_id": "example:receptor_activity",
  "context": {
    "taxon_id": "NCBITaxon:10116",
    "cell_type_id": null,
    "compartment_id": null,
    "tissue_id": null,
    "biological_state_id": null,
    "intervention_id": null,
    "time": null
  },
  "qualifiers": {
    "sign": 1,
    "directness": "unknown",
    "epistemic_status": "hypothesis"
  },
  "evidence_ids": []
}
```

Production IDs must be valid namespace identifiers (the example namespace and identifiers above are illustrative only). Prefer stable internal identifiers with external cross-references, deterministic normalization, and explicit mapping types (`exact`, `close`, `broad`, `narrow`, `unresolved`). Unknown fields are null/omitted under documented schema rules, never silently filled.

Evidence records must support source name/version, original record identifier, retrieval date, publication identifier when available, evidence type, experimental method, taxon/context, source assertion or raw-record pointer, extraction method, curator/review status, and license/reuse restrictions. Quantitative measurements need value, unit, uncertainty, sample/context and measurement method when supplied. Separate observed, imported-curated, inferred and hypothetical assertions. Evidence quality, mechanistic directness and confidence are distinct; no fabricated numeric confidence.

### 2.5 N-ary events and biochemical reactions

Represent a reaction or transport event as its own node linked to participants via role-qualified edges. Each participant may have a stoichiometric coefficient, chemical form and compartment. An event records direction/reversibility, catalyst, conditions and evidence. Use separate input/output compartments for transport. Do not infer mass balance from incomplete source records; flag imbalance or unknowns explicitly.

A reaction may later be projected into a stoichiometric column; a graph of substrate-product pairs alone is insufficient. Similarly, a phosphorylation event can record enzyme, substrate, modified residue, initial/final forms and context without inventing unspecified details.

## 3. Architecture and engineering decisions

### 3.1 Components

```text
Pinned source snapshots + manifests
  -> source adapters -> normalized records -> entity resolution
  -> schema/semantic validation -> canonical assertion store
  -> RDF/OWL representation and SHACL validation
  -> optional indexed property-graph projection
  -> query API / causal subgraphs / reaction subgraphs
  -> logical, metabolic or kinetic model exporters
  -> simulations and validation reports -> curated feedback
```

Keep one canonical data contract. Use JSONL/Parquet artifacts as reproducible build inputs/outputs; RDF is the semantic exchange representation, not a second independently edited truth. Neo4j or another property-graph backend is optional and must be a rebuildable projection. Start with local files, RDFLib and a lightweight local query path; benchmark before adopting a server. Keep source adapters, semantic transforms, storage adapters, query services and model compilation separate.

### 3.2 Technology defaults

| Area | Initial choice |
|---|---|
| Runtime and packaging | Python >=3.11, pyproject.toml, lockfile, CLI |
| Data contracts | Pydantic or equivalent; JSON Schema; JSONL; optional Parquet |
| Semantic layer | RDFLib, RDF/OWL, SHACL (pySHACL or equivalent), SPARQL |
| Ontology mappings | OBO vocabularies; SKOS mapping predicates where appropriate |
| Network analysis | NetworkX initially; benchmark alternatives |
| Model exchange | SBML Core; SBML qual for logical models; SBML FBC for constraint-based models when supported |
| Simulation | SciPy, optional COBRApy; dedicated logical solver as needed |
| Quality | pytest, Ruff, type checker, CI, deterministic fixtures |
| Deployment | Local-first; containerized optional services only when needed |

These are provisional choices; pin supported versions at implementation and record architecture decision records (ADRs). Confirm software, data licensing and compatibility before adoption. No dependency on an LLM for core ingestion, normalization, or querying. GraphRAG and graph learning are later optional layers.

### 3.3 Proposed repository

```text
PLAN.md
AGENTS.md
README.md
pyproject.toml
configs/                 # source releases, build profiles, query policies
schemas/                 # entity/assertion/evidence/reaction schemas
ontologies/              # local extension, mappings, SHACL, RDF mappings
src/lcbkg/
  cli.py
  sources/               # one adapter per upstream resource
  normalize/             # identity resolution and semantic mapping
  validate/
  store/                 # canonical data and graph backend interfaces
  query/                 # context filters, path queries, explanation
  project/               # regulatory/reaction subgraph extraction
  models/                # logical, metabolic, kinetic compilers
  provenance/
  reports/
data/                    # ignored raw/derived data; tracked manifests only
  raw/
  normalized/
  releases/
tests/
  fixtures/              # small, license-compatible deterministic fixtures
  unit/
  integration/
  scientific/
  regression/
docs/
  adr/
  sources/
  semantics/
  benchmarks/
  models/
examples/
.github/workflows/
```

## 4. Source integration strategy

| Source | Proposed contribution | Integration stage |
|---|---|---|
| GO and Relation Ontology | Processes, functions, compartments, semantic relations | 1 |
| NCBI Taxonomy, Cell Ontology, Uberon, ECO | Species, cell types, anatomy, evidence | 1 |
| UniProtKB, NCBI Gene, Ensembl | Protein and gene identity, cross-references | 2 |
| ChEBI, Rhea | Chemistry and curated reactions | 2 |
| Reactome | Pathways, reactions, participation and complexes | 2 |
| SIGNOR | Curated signed causal signaling | 2 |
| OmniPath | Additional signaling and intercellular interactions | 3 |
| STRING | Association layer; separate physical vs functional semantics | 3 |
| BioModels | External reference models and model comparison | 4 |
| PrimeKG, Hetionet, Open Targets | Optional comparison and disease extensions | 5+ |

Before each integration: check official schema, release/version availability, license and redistribution obligations; document source overlap and provenance. Do not assume every upstream source offers the same degree of causal evidence or contextual detail. An adapter may preserve coarse source relationships while declining to promote them to stronger graph predicates. Respect upstream access limits and cache immutable snapshots. Do not bypass restrictions or redistribute restricted data.

Source manifest fields: resource, release or snapshot identifier, retrieval timestamp, official URL, file hashes, license/terms pointer, adapter version, mapping version, taxon coverage, source citation, access restrictions, and known limitations.

Use stable identity mappings and per-source record IDs. Orthology is a relationship, not an identity merge or proof of conserved mechanism. Count duplicated source assertions separately from independent evidence; preserve the upstream lineage of aggregated datasets.

## 5. Implementation roadmap and release gates

Durations are indicative for a small engineering/research team; phases may overlap only after prerequisite interfaces are agreed. No external delivery date is implied.

| Phase | Indicative effort | Deliverables | Gate |
|---|---|---|---|
| 0 — Specification | 1–2 weeks | Repo scaffold, ADRs, competency questions, schema drafts, CI | G0 |
| 1 — Semantic MVP | 2–3 weeks | Core ontology mappings, assertion/evidence/event schemas, fixtures, validators | G1 |
| 2 — Curated ingestion | 4–6 weeks | Identity + ontology + reaction + signed signaling adapters; reproducible build | G2 |
| 3 — Query and projection | 3–4 weeks | Context-aware query API, explanations, graph export, causal/reaction projections | G3 |
| 4 — Executable pilot | 4–6 weeks | Logical energy-stress model, optional kinetic and metabolic demonstrators, benchmarks | G4 |
| 5 — Research extension | 6–10+ weeks | Broader sources, rat context, optional neuroscience demonstrator | G5 |
| 6 — Scale and intelligence | After validated core | Graph backend benchmark, GraphRAG/GNN pilots, release automation | G6 |

### Phase 0 — Specification and scaffold

- Specify initial competency questions, entity granularity, scope and release naming.
- Create repository layout, developer environment, CI, schema versioning and fixtures policy.
- Record ADRs: canonical representation, identity strategy, context/evidence modeling, source licensing, backend selection and simulation boundaries.
- Define a data dictionary and a minimal manually checked fixture with both causal and reaction records.

**G0:** fresh checkout can install and run unit tests using documented commands; no network needed for tests. The schema, source policy and MVP acceptance criteria have been reviewed.

### Phase 1 — Semantic MVP

- Implement typed entities, contextual assertions, evidence records, reaction participants, mapping records and source manifests.
- Create RDF mapping and SHACL shapes for required IDs, types, domains/ranges and references.
- Support explicit unknowns, conflicting claims, independent evidence, context matching and ontology hierarchy queries.
- Include fixtures for gene/protein distinctions, species mismatches, inhibitory relations, association vs causality, unknown context, and reaction stoichiometry.

**G1:** all valid fixtures round-trip without loss of required fields; invalid fixtures are rejected or quarantined with stable reason codes. Every released imported assertion links to source provenance; hypothesis fixtures are explicitly tagged.

### Phase 2 — Reproducible curated ingestion

- Build adapter interface: fetch/cache, parse, normalize, validate, emit records and statistics.
- Integrate ontology/identity sources, then Rhea/Reactome and SIGNOR. Add each source in a separate reviewable change.
- Record exact/ambiguous/unmapped mappings, rejected rows and source coverage by species and predicate.
- Add local incremental builds with deterministic record ordering and content hashes.
- Create a first human knowledge release, with rat records only when explicitly identified.

**G2:** identical pinned inputs and configuration produce identical canonical content hashes (excluding designated run metadata). Every released imported assertion is traceable to a versioned source record. No unresolved required endpoints, silent identity merges or unreviewed strong predicate promotions. Publish counts and coverage; do not make a minimum size a substitute for quality.

### Phase 3 — Query and graph projections

- Support entity lookup by ID/alias, ontology-based expansion, context filtering and evidence retrieval.
- Implement signed path extraction with predicate allowlists, directness filters, maximum length and explicit inference policy.
- Export NetworkX/GraphML and RDF subgraphs with assertion IDs and context summaries.
- Implement reaction projection preserving stoichiometry and compartment, and a regulatory projection distinguishing activities and quantities.
- Provide explanation paths including source links, missing context, contradictions and any inference steps.

**G3:** all curated competency-question fixtures return expected results; negative tests show that association-only and incompatible-context edges cannot enter strict causal paths. Graph exports maintain traceability. Query performance measured and reported on a pinned dataset and named hardware.

### Phase 4 — Executable pilot: energy sensing and autophagy

Use a compact AMPK–mTORC1–ULK1 module as the first proof of concept, with energy/nutrient availability inputs, activity variables and autophagy-related outputs. Curate context-specific rules and evidence before implementation; distinguish AMPK activity from abundance, and autophagy initiation from flux.

- Define a model intermediate representation (MIR): variables, types, units, initial conditions, regulatory logic, parameters, reactions, compartments, constraints, assumptions, source assertion IDs and model version.
- Compile a Boolean model only from curated explicit logic or separately documented assumptions; signed edges alone do not define AND/OR rules, update scheduling or sufficiency.
- Test synchronous/asynchronous update semantics where appropriate; report sensitivity to update choice.
- Optional ODE pilot: explicit Hill-type or mass-action functions, units, parameter ranges, initialization, numerical solver and sensitivity analysis. Missing kinetics must block a calibrated-model claim; toy simulations are labeled illustrative.
- Optional metabolic pilot: a small curated reaction module with stoichiometric matrix, bounds, objective and compartment; verify balance and solver feasibility where applicable.
- Export supported models to SBML; validate and compare model behavior to reference cases or independently curated experiments.

**G4:** every model rule links to assertion IDs and/or explicit assumptions. Tests verify expected energy/nutrient perturbation behavior and known limitations. Export/import consistency and validation results are recorded. No claim of predictive accuracy without independent data.

### Phase 5 — Broader physiology and optional neuroscience

- Expand membrane transport, calcium signaling, protein turnover, cell cycle, DNA repair, cell fate, mechanics and extracellular matrix.
- Add explicit membrane potential, conductance, concentration gradients and compartment volumes where required for physiological simulation.
- Integrate rat-specific sources without silently transferring human evidence.
- Optional demonstrator: contextual causal graph connecting peripheral nerve injury, neurovascular remodeling, BBB changes, glial signaling, extracellular matrix/perineuronal nets, synaptic plasticity and cortical excitability.
- Treat the proposed neuropathic pain connections as testable hypotheses unless directly supported; preserve timing, region, cell type and experimental model.

**G5:** separate general-core and domain-specific releases; evaluate held-out expert-curated questions, causal assertions and perturbation outcomes. Publish failure cases and unresolved mechanisms alongside results.

### Phase 6 — Scaling and computational intelligence

- Benchmark graph storage/query backends against the actual workload before migration.
- Optional GraphRAG: retrieve contextualized graph claims, cite evidence IDs and abstain on unsupported mechanisms; no autonomous promotion of generated triples.
- Optional graph learning: define tasks, temporal/source-aware splits, leakage controls and calibration; predicted edges remain hypotheses.
- Release versioned data packages, documented API and reproducible benchmark reports.

**G6:** performance and evaluation targets are declared before benchmarking; regression gates protect semantic integrity. Inference and machine-learning outputs remain separate from imported observations.

## 6. Initial competency questions and test oracles

| Question | Required behavior |
|---|---|
| Which genes encode a specific protein in a given species? | Return normalized IDs without cross-species merges |
| Which proteins are in a complex in a specified compartment? | Distinguish composition from colocalization |
| What signed causal mechanisms connect energy stress and autophagy initiation? | Return context-qualified, evidence-linked paths; flag assumptions |
| Is a protein association also a direct causal interaction? | Return only separately evidenced direct causality or unknown |
| Which reactions consume a given metabolite in a compartment? | Preserve participant roles, stoichiometry, reaction direction |
| What evidence supports or challenges a regulatory claim? | Show original records, compatible/conflicting contexts, provenance |
| How does the result change if only rat evidence is allowed? | Strict mode excludes unknown and human context; cross-species inference is opt-in and labeled |
| Can a selected module compile into an executable model? | Produce validated artifacts or a structured report of missing rules/parameters |

Create hand-curated small fixtures with positive and negative controls. Expand to independently reviewed real-world questions. Do not evaluate only against the sources used to build the graph.

## 7. Quality metrics and release policy

Hard release gates for the MVP (reported with numerator and denominator):

- 100% schema-valid released entities, assertions, events and evidence records; quarantined records are excluded and counted.
- 100% imported released assertions have traceable source/version/record provenance; publication metadata remains unknown when absent in source.
- 100% required reference integrity and stable IDs across repeated builds from identical inputs.
- Zero known unreviewed cross-species identity merges or unsupported association-to-causal promotions.
- 100% pass rate for agreed deterministic scientific competency fixtures and critical negative tests.
- All executable model variables/rules trace to evidence and/or explicit assumptions; required units and parameters validated according to model type.
- Publish mapping coverage, context completeness, rejection rate, duplicate rate, evidence distribution and benchmark latency by source; establish thresholds after baseline measurement, not by inventing targets.

Report causal precision on an independently curated, stratified sample with reviewer adjudication; define sampling and metrics before evaluation. Completeness/recall claims require a stated reference universe. A failed gate blocks release or produces a visibly labeled experimental artifact, not a silent exception.

## 8. Scientific and engineering risks

| Risk | Mitigation |
|---|---|
| Semantic mismatch across databases | Explicit mapping table, strict predicate domains/ranges, quarantine ambiguous records |
| Source overlap and circular evidence | Preserve lineage and publication/record identifiers; deduplicate without erasing source attribution |
| Missing cell type or species | Explicit unknowns and strict query modes; no automatic generalization |
| Context-dependent or contradictory regulation | Context-qualified assertions; no universal sign when effects differ |
| Non-identifiable kinetic parameters | Start logical; parameter ranges, sensitivity and independent validation; abstain from calibrated claims |
| Sparse or biased evidence | Report coverage by domain, taxon and evidence class; distinguish absence of evidence |
| Licensing and changing upstream formats | Snapshot manifests, source contracts, fixture tests, legal/reuse review |
| Graph explosion and complexity | Modular imports, indexed queries, bounded paths, performance baselines |
| LLM extraction hallucination | Optional candidate-only layer, source-span checks, human review before promotion |
| Overstated scientific novelty | Compare with relevant prior KG and model-generation work before publication claims |

## 9. Research outputs

- Versioned ontology extension and semantic data contract.
- Reproducible open-source integration and validation pipeline (subject to dependency/data licenses).
- Evidence-aware graph release, with permitted redistribution only.
- Benchmark suite for context-aware mechanistic questions and causal-path extraction.
- Reference executable model and documented mapping from knowledge to rules.
- Optional experimental neuroscience proof of concept and prospective validation study.

Potential manuscript direction: provenance-preserving, context-sensitive conversion of cellular knowledge into executable mechanistic models. Publication readiness requires a prior-art review, comparator selection, independent validation and reproducibility; it is not guaranteed by graph size.

## 10. First implementation sprint (ordered backlog)

1. `S0-01`: initialize repository, package, CI and ADRs; document exact commands.
2. `S0-02`: write schema and controlled vocabularies for entity, assertion, evidence, reaction, mapping, manifest and model assumptions.
3. `S0-03`: create small curated/synthetic fixtures clearly tagged by provenance and corresponding scientific tests.
4. `S1-01`: implement validators, stable ID strategy, RDF conversion and SHACL validation.
5. `S1-02`: implement local canonical store and deterministic build manifest; test round trip.
6. `S1-03`: implement minimal entity lookup, context query and causal projection using fixture data.
7. `S2-01`: implement first pinned ontology adapter and source coverage report; then proceed to identity and mechanistic adapters separately.
8. `S2-02`: demonstrate one end-to-end question with an evidence trace before expanding ingestion.

**Immediate definition of success:** a small, scientifically defensible, reproducible graph that can answer a mechanistic question and explain its evidence is more valuable than a million unqualified edges.
