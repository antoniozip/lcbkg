# ADR 0013: Reactome as the primary pathway and reaction layer

**Status:** Proposed (entities S2-04a; events, membership and store follow in S2-04b/c)  
**Date:** 2026-12-13  
**Deciders:** user (scope, species, identity, format, inferred events, set typing; 2026-12-13); agent drafted, unreviewed  
**Design:** `plan/S2-04-reactome-design.md`; plan `plan/S2-04a-reactome-entities.md`

## Context

The user wants the graph to "lay on Reactome": curated reactions placed in compartments, complexes and protein forms, catalysis and regulation, and a pathway hierarchy, **alongside** SIGNOR, Rhea, ChEBI and UniProt.

## Decision (entities, S2-04a)

1. **Source.** Reactome release 98 BioPAX level 3, `https://download.reactome.org/98/biopax.zip` (CC0), all 15 species.
   - Pinned as a zip snapshot: a new `compression = "zip"` mode pins the archive bytes and checks every member CRC.
   - Each species file is read as a stream from the verified bytes.
2. **Streaming index, not RDF.** One `iterparse` pass builds a compact `{rdf:ID: element}` index; references resolve afterwards. The human file takes 28 s and 770 MB.
3. **Curated events only.**
   - Events whose comment states computational inference are set aside and counted: 76,784 reactions across species, none of them human.
   - BioPAX has no structured link from an inferred event to its source event, so an inferred event cannot carry its premise.
   - Events Reactome curated from another species' literature (e.g. "As inferred from mouse") are curated.
4. **Entities only if a curated event uses them.** That covers participants, controllers, and, recursively, complex components and set members.
5. **Ids** are Reactome stable ids, `reactome:R-XXX-n`, without version. `R-ALL-` entities go to a shared dataset.
6. **Taxon** is each entity's own organism, never the file's. Pathogen proteins in human events keep their own taxon.
7. **Every `Protein` is a proteoform** (a located, possibly modified form).
   - Label: display name, `[compartment]`, and `{PSI-MOD ids}` when modified.
   - `xrefs`: the UniProt accession as cited and, for human/mouse/rat, the primary resolved through the loaded UniProt datasets.
   - Never an identity merge.
8. **Complexes** take the single taxon of their components. Several taxa → quarantined. A component that cannot be emitted blocks the complex.
9. **Sets** are classes of alternatives typed by their members' kind when all share it (user decision 2026-12-13, option A): protein family, protein complex, gene, RNA or chemical entity. Sets mixing kinds are quarantined.
   - Before this amendment only protein and chemical sets were typed, which left 67% of human reactions whole; after it, 79%.
10. **Chemicals.**
    - A small molecule with a ChEBI xref is not emitted: the ChEBI dataset owns it, and its id is recorded for participants and the ChEBI re-seed.
    - GtoP/PubChem-only molecules become Reactome-local chemical entities (new prefixes `iuphar.ligand`, `mirbase`).
11. **Generic "other" entities** with no database id (polyubiquitin chains, "unfolded protein", membranes) are quarantined (`unsupported_physical_entity`). A new entity type for them would be a contract change; deferred.
12. **No person names:** curator credits and author fields are never read into records, and the fixtures are scrubbed.

## Consequences

- Human: 30,266 proteoforms, 15,003 complexes, 3,525 protein families, 1,603 genes, 748 RNAs, 2,889 pathways. 12,834 of 16,159 curated reactions have every participant emittable.
- The main remaining loss is generic "other" entities (they block 1,848 complexes). Option B, a new entity type, is the path to recover them.
- Rodent pathways are all inferred in Reactome 98, so no mouse or rat pathway is imported yet.

## Validation

Unit tests on fixtures cut from release 98 (curator names removed); an integration test pins human, mouse and rat counts.

## Open questions

- Importing inferred events once source links are available (graph dump or link file).
- An entity type for Reactome "other" entities.
