# S2-02 scoping: one end-to-end question with an evidence trace

**Status:** scoped; decisions recorded 2026-12-10 (section 4); S2-02a–d done (S2-02d: `docs/reports/s2-02d-energy-stress.md`); follow-up S2-02e (protein families, ADR 0010, `plan/S2-02e-protein-families.md`) done; follow-up S2-02f (SIGNOR phenotype → GO process bridge, ADR 0011, `plan/S2-02f-phenotype-go-bridge.md`) done. UniProt is pinned from `current_release` (no archived division files exist; ADR 0009 decision 6) · **Date:** 2026-12-10 · **Backlog:** PLAN.md 10, item 8

PLAN.md defines S2-02 as "demonstrate one end-to-end question with an evidence trace before expanding ingestion". This note proposes the question, the minimum real sources needed to answer it, a split into reviewable steps, and the decisions that need a human answer before coding.

## 1. Proposed question

**CQ3 (PLAN.md 6), narrowed:** *In human, which signed causal mechanisms connect energy stress (AMPK) to autophagy, and what evidence supports or challenges each step?*

This also covers CQ6 ("what evidence supports or challenges a regulatory claim") for every edge on the returned paths, and it sets up the Phase 4 AMPK–mTORC1–ULK1 pilot.

The expected answer is not just "a path". It is:

- the paths;
- for every edge: the source record (SIGNOR id), publication (PMID), experimental context (taxon, cell/tissue), directness, affected variable and caveats;
- the exclusions that explain why other records did not enter strict paths.

## 2. Source facts verified for this note (2026-12-10)

**SIGNOR 4.0** ([downloads](https://signor.uniroma2.it/downloads.php), [documentation](https://signor.uniroma2.it/documentation))

- **License:** CC BY 4.0.
- **Release archive:** quarterly releases at stable URLs, `https://signor.uniroma2.it/releases/<Mon><YYYY>_release.txt`. The latest is **Oct2026**: 21,425,930 bytes, UTF-8 TSV, 27 columns, 43,727 rows, every row with the full column count, `SIGNOR_ID` unique.
- **Columns:** ENTITYA/B, TYPEA/B, IDA/B, DATABASEA/B, EFFECT, MECHANISM, RESIDUE, SEQUENCE, TAX_ID, CELL_DATA, TISSUE_DATA, MODULATOR_COMPLEX, TARGET_COMPLEX, MODIFICATIONA/B, MODASEQ/MODBSEQ, PMID, DIRECT, NOTES, ANNOTATOR, SENTENCE, SIGNOR_ID.
- **Entity types:**

  | Type | Identifier namespace |
  |---|---|
  | protein | UniProt; 8,294 accessions, 45 of them isoform (`-n`) or chain (`-PRO_…`) ids |
  | complex | `SIGNOR-C` |
  | proteinfamily | `SIGNOR-PF` |
  | phenotype | `SIGNOR-PH` |
  | stimulus | `SIGNOR-ST` |
  | fusion protein | `SIGNOR-FP` |
  | chemical / smallmolecule | ChEBI, PubChem, DrugBank |
  | mirna / ncrna | RNAcentral |
  | antibody | (not checked) |

- **EFFECT** (12 values): up/down-regulates activity; up/down-regulates (variable unstated); up/down-regulates quantity, alone or "by expression / stabilization / destabilization / repression"; form complex (2,869 rows); unknown (1,083 rows).
- **DIRECT:** `t` 37,914 rows, `f` 5,812 rows, empty 1 row.
- **Semantic traps found in the data:**
  - `TAX_ID` is `-1` in 3,737 rows and empty in 2,087. 35 taxa occur, including mouse 10090 (2,431 rows) and rat 10116 (562 rows). `TAX_ID` is the experimental organism, not the entity's taxon.
  - `NOTES` marks 475 rows as "inferred from (70% of) family member(s)".
  - `PMID` holds non-PMID values: "Other" (692), NCBI Bookshelf `NBK…`, `PMC…`, and lists.
  - `CELL_DATA` (14,588 rows) and `TISSUE_DATA` (1,884 rows) are BTO terms, sometimes `;`-separated lists.
  - There are self-loops (e.g. AMPK → AMPK).
  - Many claims are stated on complexes and families (AMPK = `SIGNOR-C15`, mTORC1 = `SIGNOR-C3`) as well as on their subunits (PRKAA1/PRKAA2, MTOR).
- **Records relevant to the question are present.** Examples:
  - AMPK (C15) down-regulates activity of mTORC1 (C3): 3 human records and 1 mouse.
  - mTORC1 down-regulates the phenotype Autophagy (`SIGNOR-PH31`), with `DIRECT = f` and the variable unstated.
  - MTOR down-regulates activity of ULK1: 3 records.
  - AMPK / PRKAA1 / PRKAA2 up-regulate ULK1, mostly with the variable unstated.
  - Starvation (`SIGNOR-ST4`) up-regulates AMPK, with `DIRECT = f`.
  - The AMPK → RPTOR records are largely mouse.

  A strict human query is therefore expected to drop the mouse edges and the variable-unknown edges, and to explain why. Permissive mode should return them with caveats.

**UniProtKB:**
- CC BY 4.0.
- Reviewed (Swiss-Prot) taxonomic-division flat files under `pub/databases/uniprot/current_release/knowledgebase/taxonomic_divisions/`, e.g. `uniprot_sprot_human.dat.gz`, updated every 8 weeks.
- The current release number and a stable archived URL still need to be confirmed on ftp.uniprot.org at pin time. `current_release` is mutable, so the pin must use the `previous_releases/<release>/` path, or a dated content-hashed snapshot.

**Not yet verified, to check at implementation:**
- The SIGNOR entity files (complex membership, family membership, phenotype and stimulus lists): their exact download endpoints and whether they are versioned. If they are not, they become dated content-hashed snapshots (AGENTS.md 7).
- The SIGNOR curation manual's definition of `DIRECT = f`.

## 3. Proposed split (one feature branch and commit each, like S2-01a–d)

| Step | Scope | Main outputs |
|---|---|---|
| **S2-02a** | SIGNOR snapshot pinning: source config for Oct2026 (URL, sha256, size); SIGNOR entity files pinned as dated snapshots; ADR 0009 (SIGNOR + UniProt source contract, licensing, attribution) | `configs/sources/signor.toml`, manifests, ADR |
| **S2-02b** | Protein identity: UniProt Swiss-Prot adapter (human; plus rodent divisions if Q2 says so) → `protein` entities with taxon **from UniProt**, EXACT names, gene-name xrefs (not identity merges), secondary accessions as `source_secondary_id` mappings. Isoform ids → `protein_isoform` linked to the canonical entry; `-PRO_` chain ids quarantined for now | `lcbkg source normalize --config uniprot_*.toml`, coverage report |
| **S2-02c** | SIGNOR adapter: rows → `Assertion` + `Evidence`; complex and family membership → non-causal `has component` assertions; SIGNOR complexes, families, phenotypes and stimuli → entities with SIGNOR ids (no mapping to GO/ChEBI in this step); curated **EFFECT × DIRECT → RO predicate** mapping spec (like the predicate spec: by RO label, reviewed, with counterexamples); full accounting and quarantine reasons | normalized SIGNOR dataset, mapping spec, coverage by effect, taxon, entity type and quarantine reason |
| **S2-02d** | End-to-end question: `lcbkg build` a release store (UniProt + SIGNOR + GO + RO registry); `lcbkg query paths ... --evidence` expands each edge's evidence (PMID, SIGNOR id, sentence, context); a scientific test pins the expected strict and permissive answers (positive and negative controls) after hand-checking each record against SIGNOR; a short evidence-trace report | CQ test, report under `docs/`, README example |

**Proposed defaults** (applied unless the review says otherwise):

- **No silent filling.** "up-/down-regulates" with no stated variable keeps `object_variable` unknown. Strict mode excludes these edges with a reason; permissive mode shows them flagged. This includes edges into phenotypes; mapping a phenotype edge to `process_rate` would be a curation decision, deferred.
- **`EFFECT = unknown`** maps to the unsigned "regulates", so it never enters signed paths.
- **"form complex"** is non-causal: "part of" for protein → complex, "molecularly interacts with" for protein ↔ protein. It never enters causal projections.
- **Rows with an "inferred from family member" note** are quarantined with reason `source_inferred_without_premises` and counted (475 rows). The current contract requires inferred assertions to name their premises, and SIGNOR does not give them. They are not imported as observed claims.
- **Experimental taxon:** `TAX_ID` sets `Context.taxon_id`. `-1` or empty means unknown, never human.
- **`MECHANISM`** (phosphorylation, binding, …) and the modification residue are preserved as source annotations. If a schema field is needed, it is an additive change with an ADR note.
- **Publications:** PMIDs become `PMID:` publication ids; `NBK`/`PMC` ids are mapped to their own registered prefixes if registered, else dropped with a count. "Other" means no publication id; it is never invented.
- **Evidence:**
  - `SENTENCE` is kept as quoted source text. CC BY 4.0 permits this with attribution, which goes in the manifest and README.
  - `extraction_method` = curated import.
  - SIGNOR scores are not used as confidence.

## 4. Decisions needed (they change the design)

1. **Question:** CQ3 energy stress → autophagy as above (recommended), or a smaller CQ6-only demo (the evidence for a single claim, e.g. AMPK ⊣ mTORC1)?
2. **Protein identity source:**
   - Recommended: a pinned UniProt Swiss-Prot adapter (S2-02b), so entity taxon and identity come from UniProt.
   - Alternative: SIGNOR-asserted protein entities only. Faster, but protein taxon would be unknown and identity unverified, which falls short of AGENTS.md 6.
   - Also decide whether the rodent divisions should be included now, given the mouse/rat records.
3. **`DIRECT = f`:**
   - Recommended: directness unknown, using the direction-only RO predicate ("positively regulates", with the affected variable kept in the qualifier).
   - Alternative: map to the RO "indirectly …" relations. That would strengthen "not shown direct" into "shown indirect", and RO's "indirectly … quantity of" asserts no physical interaction.
4. **BTO cell/tissue context:**
   - Option (a): keep BTO ids as stated, in `Context.cell_type_id` / `tissue_id`. BTO mixes cell lines and tissues, and a strict query with a CL/Uberon id will not match them.
   - Option (b): keep BTO only on the `Evidence` record, leaving `Context` cell/tissue unknown until a BTO→CL/Uberon mapping exists.
   - Option (c): add an explicit `experimental_system_id` context field. This is a schema change and needs an ADR.

### Decisions (user, 2026-12-10)

1. **Question:** energy stress → autophagy (CQ3), with CQ6 evidence for every edge.
2. **Identity:** UniProt Swiss-Prot **human + rodent** divisions, pinned. The division file names and the archived release path are to be verified at pin time. Entity taxon comes from UniProt only.
3. **`DIRECT = f`:** directness unknown, using direction-only RO predicates with the affected variable in the qualifier.
4. **BTO:** kept on `Evidence` only; `Context` cell type and tissue stay unknown until a BTO→CL/Uberon mapping exists. No schema change.

## 5. Out of scope for S2-02

- NCBI Gene/Ensembl and gene ↔ protein links.
- ChEBI/Rhea/Reactome adapters.
- Mapping SIGNOR phenotypes/stimuli to GO/ChEBI.
- Boolean/ODE models (Phase 4).
- Graph backends.
- OmniPath/STRING.
- Any biological claim about the answer beyond "these curated records connect these entities in this context".

## 6. Acceptance criteria (G2/G3-aligned)

- Pinned inputs → identical canonical content hashes across two builds.
- Every released SIGNOR assertion traces to `SIGNOR_ID` + release + row; every quarantined row has a reason; input = accepted + quarantined (+ documented one-to-many accounting).
- No cross-species identity merge; experimental taxon and entity taxon kept separate.
- The CQ test passes. Its expected paths, exclusions and evidence are hand-checked against the SIGNOR records and listed in the test. Negative controls:
  - mouse-only edges are absent in strict human mode;
  - variable-unknown edges are absent in strict mode;
  - "form complex" and "unknown" effects never appear in signed paths.
- Results are described as *candidate mechanisms from curated records*, not as validated causal chains or net effects.
