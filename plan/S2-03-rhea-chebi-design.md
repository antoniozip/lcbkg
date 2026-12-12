# S2-03: Rhea reactions and ChEBI chemistry (design)

**Date:** 2026-12-12 · **Status:** draft for user approval · **Follows:** S2-02g · **PLAN.md:** Phase 2 source list ("ChEBI, Rhea — chemistry and curated reactions"), §6 competency question "which reactions consume a metabolite, and which enzymes catalyse them"

## Intent

Phase 2 has signalling (SIGNOR), protein identity (UniProt) and ontology (GO, RO), but no chemistry and no reactions. The `ReactionEvent` contract (n-ary, roles, stoichiometry, direction, balance status) exists since S1-01 but no source produces it. This work adds:

- **Rhea** as the first reaction source.
- **ChEBI** as the authority for chemical entities.

Together they make the reaction competency question answerable with evidence, and they connect metabolites (AMP, ATP, NAD+) in the energy-stress question to the reactions that produce and consume them.

## Decisions taken with the user

1. **Scope B (connected subset).** All approved Rhea reactions. ChEBI is limited to the entities that Rhea or SIGNOR reference ("seeds"), plus all their `is_a` ancestors in ChEBI. Not all of ChEBI (~200k terms) and not only reactions with a human or rodent enzyme.
2. **ChEBI owns chemical entities (option 1).** SIGNOR stops creating `CHEBI:` entities. It keeps its claims that reference them, and keeps creating PubChem and RNAcentral entities. As a consequence, the energy-stress store is rebuilt with a new content hash.

## Goals

- **Two pinned snapshots, each with a manifest:**
  - Rhea release 143 (2026-11-04): `rdf/rhea.rdf.gz`, `tsv/rhea-directions.tsv`, `tsv/rhea2uniprot_sprot.tsv`. The release number comes from `rhea-release.properties`.
  - ChEBI release 258 (2026-12-04): `ontology/chebi.obo.gz`.
  - Both licensed CC BY 4.0. ChEBI's ontology README says "CC Attribution-ShareAlike 4.0", but its LICENSE file is plain Attribution 4.0. Record both statements in the manifest and source doc, and follow the LICENSE file.
- **A Rhea adapter** that emits:
  - one `ReactionEvent` (`event_type` biochemical reaction; transport reactions use the transport type, verified against `EventType`) per approved master reaction;
  - Rhea's generic and polymer compounds as entities;
  - catalysis claims for Swiss-Prot proteins that are in the store;
  - evidence records carrying Rhea's PubMed citations.
- **A ChEBI subset adapter** reusing `sources/obo.py`. It emits:
  - chemical entities with label, exact synonyms, formula and charge where ChEBI states them;
  - `is_a` relations;
  - conjugate acid/base relations among subset members (see Scientific points);
  - ChEBI `alt_id` as secondary-id mappings.
- **The SIGNOR adapter change**, with tests: no `CHEBI:` entities created; references kept.
- **Store integration:** the energy-stress config includes Rhea and ChEBI. The store builds with reference integrity: every participant, catalyst and SIGNOR chemical reference resolves to an entity, or the record is quarantined with a reason.
- **A query** answering "reactions involving chemical X (as reactant/product), with catalysts and evidence". Expansion to conjugate acid/base forms and to ChEBI subclasses is opt-in, and is reported in the output when used, like the existing `--include-inferred` and compartment expansion.
- **Source docs** (`docs/sources/rhea.md`, `docs/sources/chebi.md`) and **ADR 0012**, covering identity, transport sides, catalysis predicate, subset rule and the SIGNOR change.

## Non-goals

- Reactome, KEGG, MetaCyc. Rhea's cross-reference files to them are not imported.
- Rhea preliminary (393) and obsolete (297) reactions. They are filtered and counted, not imported.
- Rhea's directional (LR/RL) and bidirectional reaction ids as separate events.
- UniProt's per-direction catalysis annotations (the `DIRECTION` column). Counted, not used.
- TrEMBL catalysis (`rhea2uniprot_trembl`, 149 MB).
- Stoichiometric or flux models, or mass/charge balance re-computation. Phase 4.
- ChEBI roles (`has_role`), structures (SMILES/InChI), and relations other than `is_a` and conjugate acid/base.
- Linking Rhea reactions to GO molecular functions. GO already carries the `rhea` xrefs; using them is later work.
- Rhea's reaction hierarchy (5,527 general → specific links). Counted, not imported. Class-level matching comes from opt-in expansion over ChEBI subclasses instead.
- Lookup by Rhea directional or bidirectional ids.

## Anti-goals

- **A chemical identity merged by name or by structure.** ATP (CHEBI:15422) and ATP(4−) (CHEBI:30616) stay distinct entities. They are linked only by the ChEBI conjugate relation.
- **A generic compound mapped to ChEBI as identity.** For example, "[protein]-dithiol" is not "L-cysteine residue".
- **A transport side ("In"/"Out") written into a GO compartment field.**
- **An enzyme from one species implying catalysis in another.**
- **A Rhea reaction stated as occurring in a cell, a taxon or a compartment.** Rhea reactions are context-free chemistry. Context is unknown, not universal.
- **A silently dropped record.** Every input reaction, compound and catalysis row is accepted, filtered or quarantined, with counts that add up.

## Constraints

- AGENTS.md invariants and adapter contract (§7). One reviewable branch per source (PLAN.md).
- Never write RO, GO or ChEBI ids from memory. Every predicate and term is verified against the pinned files.
- Snapshots are fetched on the workstation into `data/raw/` (git-ignored), with lightweight manifests tracked.
- Runs are nice'd and detached. Repeat builds must be byte-identical.
- Contract changes go through a schema version bump, regenerated JSON Schemas and data dictionary, and an ADR.

## Facts from the pinned Rhea 143 RDF (recon, 2026-12-12)

- **Reactions:** 19,302 master reactions; 18,612 approved, 393 preliminary, 297 obsolete. 1,627 are transport reactions; 7 have `isChemicallyBalanced=false`.
- **Sides and coefficients:** each master reaction has sides `<id>_L` and `<id>_R`. A participant's coefficient is encoded by the property linking it to the side: `contains1` … `contains40`, `containsN`, `contains2n`, `containsNplus1`, `containsNminus1`.
- **Compounds:** 13,308 `SmallMolecule` compounds, each with `rh:chebi`. 2,247 have no `rh:chebi`:
  - 1,269 `GenericPolypeptide` and 713 `GenericPolynucleotide`, both `GENERIC:<n>`, with one or more reactive parts that carry a ChEBI id and a position;
  - 265 `Polymer` (`POLYMER:<n>`), with `underlyingChebi` and a polymerisation index.
- **Transport:** participants carry `rh:location` `In` (2,748) or `Out` (2,695). These are relative sides of a membrane, not named compartments.
- **Reaction hierarchy:** 5,527 master → master `subClassOf` links (a general reaction and its specific instances).
- **Catalysis file:** `rhea2uniprot_sprot.tsv` has 404,521 rows (RHEA_ID, DIRECTION, MASTER_ID, UniProt accession), covering all species.

## Scientific points and how the design handles them

- **Protonation state.** Rhea uses the major microspecies at pH 7.3 (e.g. NAD(+) CHEBI:57540, ATP(4−)). SIGNOR often uses the neutral parent (e.g. ATP CHEBI:15422). Without a link, the energy-stress chemicals would never meet Rhea reactions. The ChEBI conjugate acid/base relations are imported as ontology relations, never as identity. The subset closure includes the conjugate partners of every seed, one hop, plus their `is_a` ancestors. The query follows them only when asked, and says so in its output.
- **Generic and polymer compounds.** These are emitted as entities under Rhea's own accessions. The entity type is the closest truthful one (chemical entity for polymers; for generic polypeptide and polynucleotide, verify whether an existing type fits, otherwise chemical entity with the Rhea class recorded). The reactive-part or underlying ChEBI id is recorded as a non-identity link (`has part`, BFO:0000051, already registered). The CURIE prefix must be verified in Bioregistry. If no registered prefix covers Rhea compounds, ADR 0012 defines a project-local prefix with a definition.
  - These compounds are needed: protein phosphorylation and other modification reactions use them (e.g. "L-seryl-[protein] + ATP").
- **Coefficients.** Integers become `stoichiometry`. `N`, `2n`, `N+1` and `N−1` are not numbers: the coefficient is left null, `balance_status` is unknown, and the original symbol is kept in the record.
- **Balance.** Rhea's `isChemicallyBalanced=true` maps to `balanced` only when all coefficients are known; otherwise unknown. `false` maps to unbalanced. No balance is computed.
- **Direction.** A Rhea master reaction has unspecified direction, so `direction` is unknown. The directional ids are not stored as records: `ReactionEvent` has no xref field, and mappings must have an entity as subject. `rhea-directions.tsv` is used only to map catalysis rows to master ids, cross-checked against the file's `MASTER_ID` column. Looking up a reaction by a directional id is out of scope (see Non-goals).
- **Transport sides.** A participant gets an optional side field (`in` | `out`), meaning relative membrane side as stated by the source. `compartment_id` stays null.
  - This is a contract change: `Participant.location_side`, a minor schema version bump, migration note and ADR.
  - The duplicate-participant key becomes (entity, role, compartment, side), so Na+ out and Na+ in are distinct.
- **Catalysis.** Rows are keyed by directional id, so one protein–reaction pair can appear up to four times. One assertion is produced per distinct (UniProt accession, master reaction) pair whose accession is an accepted Swiss-Prot entity in the store. The accounting reports input rows = rows collapsed into an assertion + rows filtered (protein not in store) + rows quarantined. The assertion says "protein → catalyses → reaction", with the evidence source being Rhea's UniProt mapping file. Taxon comes from the protein, not the reaction. Rows for proteins not in the store are filtered and counted.
  - The predicate is chosen by checking the pinned RO for a catalysis relation between a gene product or molecular function and a reaction. It is never written from memory, and it is added to the predicate registry with domain and range.
  - If RO has no fitting term, the fallback is: the protein is added as a `catalyst` participant of a protein-specific copy of the event, labelled as such. This is the less preferred option, and ADR 0012 records which path was taken and why.
- **Version skew.** Rhea 143 cites ChEBI ids. Each must resolve in ChEBI 258 directly, or via an unambiguous `alt_id`; in the second case the reference is rewritten to the primary id and the cited id is kept in the record's provenance. This is the same rule SIGNOR applies to UniProt secondary accessions (`Identity` in `sources/signor_entities.py`).
  - An id that is obsolete in 258, ambiguous, or absent does not resolve.
  - Unresolvable ids quarantine the reaction with the existing code `unresolved_identifier`, with a count.
- **SIGNOR chemicals not in ChEBI 258.** Handled at SIGNOR normalize time, like proteins today. The ChEBI subset dataset is passed to the SIGNOR adapter as a second identity input, alongside UniProt.
  - An unresolved chemical quarantines the claim with `unresolved_identifier`.
  - A complex with an unresolved chemical member is quarantined, as for unresolved protein members today.
  - Counts are listed in the source doc. Other SIGNOR claims are unaffected.
  - **Breaking the cycle:** ChEBI seeds are read from the SIGNOR *raw* snapshot through the existing SIGNOR parsers, without normalization, and from Rhea's normalized output. SIGNOR normalization then consumes the ChEBI dataset. Order: Rhea → ChEBI → SIGNOR.
  - Cross-dataset references to chemicals then behave exactly like references to UniProt proteins do today.

## Approaches considered

- **Scope:** A (all of ChEBI and Rhea), B (connected subset), C (only human/rodent-catalysed reactions). The user chose **B**: a focused store that still supports class-level queries, without dropping reactions that have no known enzyme.
- **SIGNOR overlap:**
  1. ChEBI owns chemical entities.
  2. A general build-time merge of same-id records.
  3. SIGNOR keeps its chemicals and ChEBI skips them.

  The user chose **1**: chemistry comes from the chemistry authority. Option 2 is bigger and needs conflict rules; option 3 leaves SIGNOR chemicals without hierarchy.
- **Rhea input:** RDF vs TSV vs RXN files. RDF is the only format with per-participant coefficients, transport sides and compound classes in one file. `rdflib` is already a dependency. TSV lacks coefficients and sides. (Agent's call.)
- **ChEBI input:** `chebi.obo` (release 258) vs Rhea's own ChEBI OWL snapshot vs ChEBI 2.0 flat TSV.
  - The OBO release is the authority's own versioned release and reuses the OBO parser.
  - Rhea's snapshot avoids version skew but is an OWL file tied to Rhea's cycle. Skew is instead handled by `alt_id` plus quarantine.
  - (Agent's call.)

## Delivery: three branches, in order

1. **S2-03a: Rhea adapter.** Snapshot, manifest, RDF parse, normalize, catalysis, contract change for transport sides, ADR 0012 (Rhea parts), source doc, unit tests on an offline RDF fixture (cut from the real file, CC BY 4.0, provenance noted), an opt-in integration test on the pinned release.
2. **S2-03b: ChEBI subset adapter + SIGNOR change.** Seeds from S2-03a's normalized output and from the SIGNOR raw snapshot; closure as above. SIGNOR normalization takes the ChEBI dataset as an identity input. SIGNOR adapter no longer emits `CHEBI:` entities. ADR 0012 (ChEBI and SIGNOR parts), source doc, tests.
3. **S2-03c: store integration and query.** Config, regeneration of the S2-02f/g derived phenotype-bridge dataset from the new SIGNOR output, build, reference-integrity report, reproducibility check (two builds identical), query and CLI, competency-question test with positive and negative controls (a known AMP-consuming reaction found; a protein-only query returns nothing; expansion off vs on), report `reports/s2-03-rhea-chebi.md`.

Each branch is verified (`temp/verify.sh`), reviewed and merged only on the user's go-ahead.

## Derived phenotype bridge after the SIGNOR change

The bridge premises are SIGNOR claims whose subjects are proteins, complexes or families; chemicals were removed from the bridge domain in S2-02f. So the 1,142 bridge claims are expected to be unchanged. S2-03c regenerates the derived dataset from the new SIGNOR output and reports the count; any difference is explained in the report, never patched. The curator review is about mapping rows, not claims, so it carries over unchanged and no re-review is needed. If a mapping row's premise set changes, the report lists it.

## Builder-check resolutions (agent's calls, 2026-12-12)

- Cross-dataset chemical references: resolved at SIGNOR normalize time against ChEBI (UniProt precedent); order Rhea → ChEBI → SIGNOR; seeds from the SIGNOR raw snapshot.
- Secondary ChEBI ids: rewritten to the primary id only when unambiguous, keeping the cited id; obsolete ids do not resolve. Reason code `unresolved_identifier` (existing).
- Directional Rhea ids: not stored; no contract change for them.
- Rhea reaction hierarchy: non-goal, counted.
- Derived bridge dataset: regenerated in S2-03c; review state carries over.
- Catalysis: deduplicated to one assertion per (protein, master reaction), with row accounting.

## Left to the builder

- Module layout inside `src/lcbkg/sources/` (e.g. `rhea.py`, `rhea_rdf.py`, `chebi.py`), CLI subcommand names, fixture selection.
- How the subset closure is computed. The result must be deterministic and independent of input order.
- Evidence record granularity: one per reaction with all PMIDs, or one per citation, following existing SIGNOR/UniProt practice.
- Whether ChEBI formula and charge go in existing entity fields or in an extension mapping, following the current `Entity` contract. No new entity field without an ADR.
