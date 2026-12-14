# Source contract: Reactome (pathways and reactions)

**Status:** pinned; entities normalized (S2-04a). Events, complex/set membership and pathway membership follow in S2-04b. Decisions: ADR 0013.

| Item | Value |
|---|---|
| Resource | Reactome Knowledgebase |
| Release | `98`, from https://reactome.org/ContentService/data/database/version (2026-12-13) |
| File | `https://download.reactome.org/98/biopax.zip` (165,125,074 B; SHA-256 in `configs/sources/reactome.toml`): BioPAX level 3, 15 species files, 2.13 GB uncompressed |
| License | CC0 for all data and derived files (https://reactome.org/license §1(c)); attribution encouraged. Illustrations/icons (CC BY 4.0) are not used. |
| Citation | Ragueneau E, et al. The Reactome Knowledgebase 2026. *Nucleic Acids Res.* 2026;54(D1):D673–D681. doi:10.1093/nar/gkaf1223, PMID 41251150 (verified via PubMed 2026-12-13) |
| Local path | `data/raw/reactome/98/` |

## Release 98 as parsed (2026-12-13)

- **Curated reactions:** 18,571 across species (human 16,159; mouse 1,339; chicken 347; rat 307; fly 260; budding yeast 91; others ≤ 52).
- **Computationally inferred reactions:** 76,784, set aside.
- **No curated events at all:** Dictyostelium, Plasmodium, Xenopus.
- **Curated pathways:** human 2,889, chicken 86, fly 90, budding yeast 1.

| Species | Proteoforms | Complexes | Families | Genes | RNAs | Pathways | UniProt resolved / unresolved |
|---|---|---|---|---|---|---|---|
| Human | 30,266 | 15,003 | 3,525 | 1,603 | 748 | 2,889 | 29,123 / 35 (1,108 pathogen proteins not attempted) |
| Mouse | 2,526 | 1,615 | 242 | 294 | 87 | 0 | 2,454 / 70 |
| Rat | 476 | 347 | 60 | 20 | 4 | 0 | 424 / 52 |

- **Human quarantine:** complex blocked 2,296, complex taxon undetermined 311, set blocked 306, mixed set 236, unsupported physical entity 1,236, taxon unknown 125, family taxon undetermined 13.
- **Whole reactions:** 12,834 of 16,159 curated human reactions have every participant emittable.
- **ChEBI:** 2,035 ChEBI ids cited across all species (seeds for the ChEBI re-run, S2-04b).
- **Cost:** all 15 files take about 4 minutes, peak 1.4 GB.

## Mapping rules (entities)

See ADR 0013, decisions 3–12.

## Limitations

- Inferred events are not imported, so there are no rodent pathways yet.
- Generic "other" entities with no database id are quarantined.
- Proteins of species other than human, mouse and rat are not resolved to UniProt entities (decision 3 of the design).
