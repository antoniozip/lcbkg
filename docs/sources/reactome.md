# Source contract: Reactome (pathways and reactions)

**Status:** pinned and normalized (entities S2-04a; events and membership S2-04b). Decisions: ADR 0013.

## Commands

```bash
uv run lcbkg source fetch --config configs/sources/reactome.toml
uv run lcbkg source normalize --config configs/sources/chebi.toml --output data/normalized/chebi/258-reactome   # seeds include Reactome
U="--identity data/normalized/uniprot/human-2026_04 --identity data/normalized/uniprot/rodents-2026_04"
uv run lcbkg source normalize --config configs/sources/reactome.toml --chemistry data/normalized/chebi/258-reactome $U \
    --output data/normalized/reactome/98
```

This writes `data/normalized/reactome/98/<species>/` for each of the 15 files plus `shared/`. It takes about 10 minutes and 2 GB. It exits 1, because entities and reactions are quarantined.

## Events (2026-12-14)

| Species | Reactions emitted / curated | Transport | Quarantined (participant unavailable) | Membership links |
|---|---|---|---|---|
| Human | 12,834 / 16,159 (+16 / 20 degradations) | 857 | 3,329 | 80,884 |
| Mouse | 1,194 / 1,339 | 62 | 145 | 5,625 |
| Rat | 270 / 307 | 25 | 37 | 920 |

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
