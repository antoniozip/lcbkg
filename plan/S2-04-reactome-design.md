# S2-04: Reactome as the primary pathway and reaction layer (design)

**Date:** 2026-12-13 · **Status:** draft for user approval · **Follows:** S2-03 (Rhea, ChEBI) · **PLAN.md:** Phase 2 source list (Reactome); §6 competency questions on complexes in compartments, pathways and reactions

## Intent

The user wants the graph to "lay on Reactome". Reactome becomes the primary pathway and reaction layer, **alongside** SIGNOR, Rhea, ChEBI and UniProt, with nothing demoted (user, 2026-12-13). Reactome supplies what the other sources lack:
- curated, directional reactions placed in compartments;
- explicit complexes and protein forms (modified, located);
- catalysis and regulation as part of each event;
- a pathway hierarchy.

## Decisions taken with the user (2026-12-13)

1. **Additive.** Reactome sits beside the existing sources; SIGNOR and Rhea stay first-class.
2. **All species Reactome publishes** (option C). Release 98 BioPAX has 15 species files.
3. **Protein identity (option b).**
   - Human, mouse and rat proteins link to the UniProt entities already in the graph.
   - Proteins of the other 12 species become Reactome-local entities, with the UniProt accession kept as a cross-reference only.
4. **BioPAX level 3, parsed in a stream** (option 1), from `https://download.reactome.org/98/biopax.zip`.
5. **Curated events now; computationally inferred events later (option B).**
   - BioPAX gives no structured link from an inferred event to its source event (recon below), so an inferred event cannot carry its premise.
   - Inferred events are counted and set aside, never imported without a premise. Importing them is a later, separately designed step (graph-database dump or a link file).

## Facts from the pinned release (recon, 2026-12-13)

- **Release:** Reactome 98, from ContentService `data/database/version`. `biopax.zip`: 165,125,074 bytes, SHA-256 `5ff50502d2a35e42887dae29a1636491faaeec7bea23d4b7371584f1eb7885f3`.
  - The versioned URL `download.reactome.org/98/` is stable; `current/` returns 403 to scripted clients.
  - 15 OWL files, 2.13 GB uncompressed: human 318 MB, mouse 214 MB, rat 188 MB, … down to *Plasmodium falciparum* 31 MB.
- **Licence:** all Reactome data and derived files are CC0; attribution is encouraged, not required. Illustrations and icons are CC BY 4.0 and are not used (reactome.org/license, section 1).
- **Human file contents:**
  - 16,159 `BiochemicalReaction` (all `LEFT-TO-RIGHT`), 20 `Degradation`, 8 `TemplateReaction`;
  - 6,871 `Catalysis` and 3,271 `Control` (`controlType`: 9,034 ACTIVATION, 1,111 INHIBITION), 3 `TemplateReactionRegulation`;
  - 2,889 `Pathway` (19,996 `pathwayComponent`, 19,047 `PathwayStep`);
  - 33,782 `Protein` (12,254 `ProteinReference`), 17,654 `Complex` (40,083 component stoichiometries), 5,451 `SmallMolecule` (3,034 references), 2,179 generic `PhysicalEntity`, 1,599 `Dna`, 753 `Rna`;
  - 36,113 `memberPhysicalEntity` (entity sets), 11,479 `ModificationFeature` (PSI-MOD terms), 30,155 `FragmentFeature`;
  - 61,388 `cellularLocation` links over 138 compartment terms with GO xrefs;
  - 39,732 `PublicationXref`.
- **Identifiers (unification xref databases):**
  - Reactome stable ids such as `R-HSA-…` (82,149) and Reactome DB_IDs;
  - UniProt 11,835 and UniProt Isoform 316; ChEBI 2,040; Guide to Pharmacology ligands 1,010; Ensembl 1,696; PubChem 85; MOD 154; GO 138.
- **Inference marking:**
  - The mouse file has 10,255 reactions. 10,785 entries carry the comment "This event has been computationally inferred from an event that has been demonstrated in another species …".
  - Some mouse events are **curated** (e.g. Cidec gene expression, with their own publications and reviewers).
  - Human stable ids occur only 229 times in the mouse file. No structured source link exists for inferred events.

## Goals

- **One pinned snapshot** (`biopax.zip`, release 98) with a manifest. Each species file is read as a stream from the verified zip, never extracted and trusted separately.
- **A streaming BioPAX parser** (`xml.etree.ElementTree.iterparse`, standard library) with bounded memory. Parse to plain records first, then normalize, as for Rhea.
- **An inferred-event filter.** An event whose comment states computational inference is set aside, with a per-species count and id list in coverage. An entity used only by set-aside events is not emitted.
- **Canonical records per species dataset:**
  - **Physical entities**, under their Reactome stable ids (`reactome:R-HSA-…`; the prefix is in the registry). Each carries a type, a taxon and a compartment-specific label (Reactome `displayName`, which includes the compartment):
    - `Protein` → proteoform (always; see resolution 1);
    - `Complex` → protein complex;
    - `SmallMolecule` → see the chemicals bullet below;
    - `Dna` → gene; `Rna` → RNA;
    - generic `PhysicalEntity` → see Open points.

    Each entity's `xrefs` hold the UniProt / ChEBI / Ensembl / GtoP accession Reactome asserts. This is never an identity merge: a located, modified Reactome form is not the UniProt protein (AGENTS.md section 2).
  - **Link to UniProt.** For human, mouse and rat proteins, the UniProt accession must resolve in the loaded UniProt datasets, through the existing `Identity`. An unresolved accession is reported, and the entity keeps its `xrefs`. For the other 12 species no resolution is attempted (decision 3).
  - **Chemicals.**
    - A `SmallMolecule` with a ChEBI reference resolves to the ChEBI entity (dataset `chebi/258`, re-seeded with Reactome's ChEBI ids) and is used directly as the participant, with the compartment on the participant. A small molecule has no protein-like forms, so this loses nothing.
    - A `SmallMolecule` known only by GtoP or PubChem becomes a Reactome-local chemical entity carrying those xrefs.
  - **Complexes:** `has component` assertions (as SIGNOR) from complex to component, keeping Reactome's component stoichiometry as an evidence annotation.
  - **Entity sets** (`memberPhysicalEntity`): `has member` assertions, as for SIGNOR families (ADR 0010).
  - **Reactions:** one `ReactionEvent` per curated `BiochemicalReaction` (and `Degradation`).
    - `direction` left-to-right as stated.
    - Participants are left → reactant and right → product, with stoichiometry and `compartment_id` = the GO cellular component of the participant's `cellularLocation`.
    - `Catalysis` controllers → `catalyst` participants. `Control` ACTIVATION → `activator`, INHIBITION → `inhibitor`.
    - Context: taxon = the species file's organism.
    - `epistemic_status` imported_curated. Evidence carries the PubMed publications, the Reactome stable id, `source_curated`, and the authored/reviewed/edited dates as annotations (no person names: see Constraints).
  - **Pathways:**
    - Entities `reactome:R-HSA-…` of type biological process, labelled by Reactome, with taxon kept in the context of their membership assertions.
    - `pathwayComponent` → `part of` assertions (event or sub-pathway part of pathway).
    - `pathwayOrder` / `nextStep` are counted, not imported (event ordering is not a mechanism claim).
- **ChEBI re-seed:** ChEBI seeds gain Reactome's ChEBI ids from the raw BioPAX. The ChEBI subset, and therefore Rhea and SIGNOR normalization, is re-run once. Expect a larger subset; existing ids are unchanged.
- **Store:** the energy-stress config gains the Reactome datasets (all species). Build twice, compare hashes, report counts.
- **Queries and competency questions:**
  - `query reactions` finds Reactome events for a chemical (ChEBI participants directly) as well as Rhea events, with the caveats per source: Reactome events have stated direction and compartments; Rhea's do not.
  - A new `query pathways --entity X` lists the pathways containing the reactions in which X (a UniProt protein through Reactome entity `xrefs`, a ChEBI chemical, or a Reactome entity) takes part, with the path.
  - CQ tests:
    - the AMPK complex and its components in the cytosol;
    - the pathways containing AMP-dependent reactions;
    - negative controls (an inferred-only event is absent; a mouse curated event keeps the mouse taxon).
- **Docs:** ADR 0013 (Reactome), `docs/sources/reactome.md`, report.

## Non-goals

- Computationally inferred events (decision 5). They are counted and listed, not imported.
- The Neo4j graph dump, SBML, and the Reactome Analysis Service.
- Pathway diagrams and illustrations (CC BY 4.0 artwork).
- `pathwayOrder` / `PathwayStep` ordering and `BlackBoxEvent` semantics beyond counting.
- Reconciling Reactome reactions with Rhea reactions (Rhea's `rhea2reactome` file). Counted only; a later step.
- Mapping Reactome regulation to SIGNOR signed causal claims. Reactome `Control` stays a participant role, never a causal assertion.

## Anti-goals

- **A Reactome protein form merged with its UniProt protein,** or two forms merged with each other.
- **A computationally inferred event stored as curated,** or as inferred without a premise.
- **A compartment or taxon filled in where Reactome states none.**
- **A person's name in the public repository.** Reactome `author` / `Authored:` / `Reviewed:` values name curators; only dates are kept, and names are counted and dropped (this follows the SIGNOR ANNOTATOR rule).
- **A silently skipped BioPAX element.** Every class is imported, set aside or counted as not imported.

## Constraints

- AGENTS.md invariants and the adapter contract (section 7). Never write GO, MOD, ChEBI or RO ids from memory: compartments come from Reactome's GO xrefs, and predicates are looked up by label.
- One pinned zip; reads are verified-bytes streams. Runs nice'd and detached on the workstation; outputs never overwritten; repeat builds byte-identical.
- Memory: the parser must not hold a whole species graph as RDF triples (rdflib needed 2.6 GB for Rhea's 150 MB). Target: a few GB peak for the human file.
- Deliver as reviewable branches; merge only on the user's go-ahead.

## Approaches considered

- **Format:** BioPAX streaming (chosen), Neo4j graph dump (complete, includes inference links, but needs a graph server and an ADR), SBML (loses regulation and sets).
- **Species:** human only, human plus rodents inferred, all species (chosen).
- **Identity for other species:** add Swiss-Prot for every species, Reactome-local entities (chosen), quarantine.
- **Inferred events:** wait for source links (chosen), switch to the graph dump, import with source-declared inference (needs a contract change).

## Delivery (three branches)

1. **S2-04a:** snapshot, streaming parser, entity and pathway normalization, inferred filter, fixture (cut from release 98, CC0), unit tests, and an integration test on the pinned zip (per-species counts).
2. **S2-04b:** reactions, catalysis and regulation, complexes and sets, the ChEBI re-seed, the real runs for all 15 species, and ADR 0013 with the source doc.
3. **S2-04c:** store, `query reactions` extension, `query pathways`, CQ tests and the report.

## Builder-check resolutions (agent's calls, 2026-12-13)

Each follows an existing project rule or precedent; ADR 0013 records them.

1. **Every Reactome `Protein` entity is typed proteoform**, whether or not it is modified, and carries its UniProt accession in `xrefs`.
   - Why: a Reactome entity is always a located, often processed or modified form, never the UniProt protein itself. Typing all of them as proteoform removes any look-alike between them and UniProt proteins.
   - The `ModificationFeature`s (PSI-MOD ids from Reactome's MOD xrefs) and `FragmentFeature` intervals are kept as source annotations on the entity's evidence and counted.
   - This replaces the protein/proteoform split in Goals.
2. **The UniProt link is an xref only.** For human, mouse and rat the accession is resolved through `Identity`: a secondary accession is rewritten to the primary, and the cited one is kept in the record's provenance. No `MappingRecord` is written, because none of exact/close/narrow is true for a located form.
   - An unresolved accession stays as cited and is counted.
   - `query pathways --entity uniprot:X` traverses these xrefs, and its output says so.
3. **Taxon comes from each entity's own BioPAX `organism`** (on the entity or its reference), never from the file.
   - Species-qualified types (proteoform, complex, gene, RNA, protein family) without an organism are quarantined (`taxon_unknown`).
   - Chemicals and pathways carry no taxon.
   - A complex whose emitted components span several taxa (host–pathogen) is quarantined (`complex_taxon_undetermined`), as in SIGNOR.
   - The event context taxon is the species file's organism; this is the curated species of the event.
4. **Entities shared across species files** (`R-ALL-…`, mostly chemicals without ChEBI) go to one shared dataset, `reactome/98/shared`, emitted once. The per-species datasets reference it. An entity is emitted if any curated event in any file uses it.
5. **Entity sets** (`memberPhysicalEntity`) — *amended 2026-12-13 by user decision (option A, after measurement: the original rule left only 67% of curated human reactions whole):* a set whose members all share one kind is a class of alternatives of that kind (protein forms → protein family, complexes → protein complex, genes → gene, RNAs → RNA, chemicals → chemical entity); sets mixing kinds are quarantined. Original wording:
   - only protein forms (proteoforms, isoforms, sets of them) → protein family with `has member`;
   - only chemicals → chemical entity (a class) with `has member`;
   - mixed sets (e.g. complexes with chemicals, Dna with proteins) → quarantined (`mixed_entity_set`), counted, and listed.
   - Spec change in ADR 0013, as ADR 0012 did for `capable of`: `has member` domain adds chemical_entity; range adds proteoform, protein_complex and chemical_entity.
6. **Pathway membership:** `part of` domain adds reaction and transport_event (spec change, ADR 0013), so "reaction part of pathway" validates.
   - Pathway → sub-pathway already fits.
   - Pathways are biological-process entities without taxon. Their species is visible through their member events' context and their `R-XXX` stable id.
7. **Complexes** whose components cannot all be emitted are blocked, as in SIGNOR (counted, listed).
   - `has component` range adds gene and rna (spec change, ADR 0013), so DNA–protein complexes are kept.
   - Component stoichiometry is a source annotation.
8. **Guide to Pharmacology ligands:** add the Bioregistry 0.16.1 prefix `iuphar.ligand` (pattern `^\d+$`, checked 2026-12-13) to the pinned subset through `scripts/extract_prefixes.py`. PubChem (`pubchem.compound`) is already present.
9. **"Inferred" means only the computational-inference comment** ("This event has been computationally inferred from an event that has been demonstrated in another species").
   - Events Reactome curated from another species' literature (manual `inferredFrom`) are curated and imported.
   - Inferred pathways are set aside like inferred reactions. `part of` links to or from a set-aside event are dropped and counted.
10. **Transport:** an event whose left and right sides hold the same reference entity (same UniProt or ChEBI reference) in different GO compartments is `event_type=transport`; all others are biochemical reactions. Both compartments stay on the participants.

Also settled: generic `PhysicalEntity` with a ChEBI xref becomes a chemical entity; otherwise it is quarantined (`unsupported_physical_entity`), counted and listed. `TemplateReaction` (8) and `TemplateReactionRegulation` (3) are counted, not imported.

## Left to the builder

- Module layout (`sources/reactome_biopax.py`, `sources/reactome.py`, …), dataset directory names per species, fixture selection.
- Evidence granularity (one per reaction is expected, as for Rhea).
- How species files are iterated (one dataset per species, or one dataset with taxon per record), as long as accounting is per species.
