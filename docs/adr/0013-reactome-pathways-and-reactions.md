# ADR 0013: Reactome as the primary pathway and reaction layer

**Status:** Proposed; implemented (entities S2-04a; events, membership and real runs S2-04b; store and queries S2-04c). Awaiting user review.  
**Date:** 2026-12-13  
**Deciders:** user (scope, species, identity, format, inferred events, set typing; 2026-12-13); agent drafted, unreviewed  
**Design:** `plan/S2-04-reactome-design.md`; plans `plan/S2-04a-reactome-entities.md`, `plan/S2-04b-reactome-events.md`, `plan/S2-04c-reactome-store.md`; report `docs/reports/s2-04-reactome.md`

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

## Decision (events and membership, S2-04b)

13. **Reaction events.**
    - One per curated `BiochemicalReaction` and `Degradation`, id `reactome:R-XXX-n`.
    - Roles: left → reactant, right → product, `Catalysis` → catalyst, `Control` ACTIVATION/INHIBITION → activator/inhibitor.
    - Compartment = the participant's GO location; direction as stated (LEFT-TO-RIGHT); context taxon = the file's species, read from its `BioSource`.
    - Transport: the same reference entity on both sides in different compartments.
    - Stoichiometry only where stated, otherwise null (not 1). Balance unknown.
14. **No partial reactions.** A reaction with any participant or controller that could not be emitted is quarantined whole (`participant_unavailable`). A ChEBI participant must resolve in the ChEBI dataset (secondary ids rewritten).
15. **Membership**, imported_curated. Complex and set structure carries no context; a pathway's *part of* links carry the file's species taxon. Controls that are not imported (unmapped type, target not a curated event) are counted:
    - complex *has component* component;
    - set *has member* member;
    - reaction or sub-pathway *part of* pathway.

    Links to nodes that were not emitted are dropped and counted. The predicate spec widens `has member`, `has component` and `part of` accordingly.
16. **Datasets.**
    - Written into a staging directory and renamed into place at the end, so a failure leaves no partial tree.
    - One per species file, plus `shared` (R-ALL entities merged across files: the alphabetically first file's source reference wins), with the snapshot manifest written once, in `shared`.
    - ChEBI is re-seeded with Reactome's ChEBI ids (explicit `--with-reactome`) into `chebi/258-reactome`. It is a superset, and every id Rhea and SIGNOR cite still resolves.
17. **Evidence** keeps PubMed publications and, from curator credit comments, only ISO dates (`reviewed_dates`).

## Decision (store and queries, S2-04c)

18. **Shared records once.**
    - Entities found in several species files go to `shared`, as `R-ALL` entities already did. Examples are pathogen proteins in host files.
    - Their membership assertions go there too, merged by id with the evidence of every file.
    - The first file alphabetically wins. Copies that differ beyond their raw-record pointer are counted.
19. **Source-aware reaction answers.** Each reaction names its source (from the id prefix) and that source's caveats.
    - Reactome catalysts that are event participants are listed beside Rhea's *capable of* catalysts.
    - `--taxon` also drops Reactome events curated for another species. Rhea events have no event taxon and are never dropped.
20. **`query pathways`.** It matches the entity, opt-in ChEBI conjugates, Reactome entities whose xrefs name a match (xref matches are distinct forms, with a caveat), and the complexes and sets that contain a match. Set hops are labelled `member_of_set` and flagged `through_set`; a Reactome event with no stated direction carries a caveat saying so. It then follows *part of* to pathways and their ancestors.
    - Every match reports its path.
    - `--taxon` drops events and *part of* links of other species.
    - Cycles terminate.

## Results (2026-12-14)

- **Human:** 12,834 of 16,159 curated reactions and 16 of 20 degradations emitted (857 transports); 3,329 quarantined as `participant_unavailable`.
  - Membership: 31,939 *has component*, 32,432 *has member* and 16,513 *part of* links (pathway links carry the species taxon). 3,483 *part of* links were dropped: 3,475 to quarantined reactions and 8 to template reactions.
  - 21,262 ChEBI lookups (participants and membership, including reactions later quarantined), none unresolved.
- **Mouse:** 1,194 of 1,339 reactions. **Rat:** 270 of 307. **Fly:** 237. **Chicken:** 200. **Budding yeast:** 41.
- **ChEBI** re-seeded: 27,574 terms (from 26,685); seeds Rhea 14,389, SIGNOR 1,315, Reactome 2,035.
- Each of human, mouse and rat, validated with UniProt, ChEBI and the shared dataset, shows only the 2,679 UniProt `secondary_id_shared` records: no dangling reference (measured in S2-04b, before the shared partition; the S2-04c store build, which validates all datasets together, confirms it).
- **Shared:** 1,874 entities and 3,515 membership assertions. No entity copies differ beyond their source pointer; assertion copies cannot differ by construction (ids are minted from content without evidence).
- **Store** `energy-stress-s2-04c`: content hash `0f6385df…11bb`, reproduced by a second build. The quarantine is only the 2,679 `secondary_id_shared` records. Competency answers are in `docs/reports/s2-04-reactome.md`.

## Consequences

- Human: 30,266 proteoforms, 15,003 complexes, 3,525 protein families, 1,603 genes, 748 RNAs, 2,889 pathways. 12,834 of 16,159 curated reactions have every participant emittable.
- The main remaining loss is generic "other" entities (they block 1,848 complexes). Option B, a new entity type, is the path to recover them.
- Rodent pathways are all inferred in Reactome 98, so no mouse or rat pathway is imported yet.

## Validation

Unit tests on fixtures cut from release 98 (curator names removed); an integration test pins human, mouse and rat counts.

## Open questions

- Importing inferred events once source links are available (graph dump or link file).
- An entity type for Reactome "other" entities.
