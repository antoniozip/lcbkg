# S2-04: Reactome pathways and reactions in the energy-stress store

**Date:** 2026-12-14 · **Spec:** `plan/S2-04-reactome-design.md`, ADR 0013 · **Plans:** `plan/S2-04a-reactome-entities.md`, `plan/S2-04b-reactome-events.md`, `plan/S2-04c-reactome-store.md` · **Follows:** S2-03 (`docs/reports/s2-03-rhea-chebi.md`)

**Scope of the claims made here.**
- Reactome events are curated with direction, compartments and the species they were curated for. An event is a curated mechanism in that species, not evidence that it occurs in every cell, state or time.
- A complex stands for its components and a set for any of its members. A match through a set means one member may take part, not that a given member does.
- Activators and inhibitors are roles in an event, not signed causal claims. They are not added to the causal projection.
- Pathway membership is curated structure. It does not establish that an entity is required or active in the pathway.
- Only curated events are imported. Computationally inferred events are set aside and counted (ADR 0013, decision 3).

## 1. Inputs

| Input | Version | Records in the store |
|---|---|---|
| S2-03c inputs (UniProt, SIGNOR, GO, Rhea, phenotype bridge) | unchanged | as in `docs/reports/s2-03-rhea-chebi.md` |
| ChEBI connected subset, re-seeded with Reactome (`--with-reactome`) | 258 | 27,574 entities (from 26,685) |
| Reactome BioPAX, all 15 species files plus `shared` | 98 (zip sha256 `5ff50502…85f3`, CC0) | 14,831 reaction events; 1,874 shared entities |

Commands (`docs/sources/reactome.md`):

```bash
uv run lcbkg source normalize --config configs/sources/chebi.toml --with-reactome \
    --output data/normalized/chebi/258-reactome
uv run lcbkg source normalize --config configs/sources/reactome.toml \
    --chemistry data/normalized/chebi/258-reactome \
    --identity data/normalized/uniprot/human-2026_04 --identity data/normalized/uniprot/rodents-2026_04 \
    --output data/normalized/reactome/98
uv run lcbkg build --config configs/energy_stress.toml --output data/releases/energy-stress-s2-04c
```

## 2. What changed relative to the S2-03c store

- **Reactome added**: per-species datasets and one `shared` dataset.
  - `shared` holds the species-neutral `R-ALL` entities and the entities found in several species files, such as pathogen proteins in host files. It also holds their membership assertions, written once with the evidence of every file.
  - The first store build found these records repeated per file: 154 `duplicate_id` and 22 dangling references. They are now written once (`reactome_cli.partition_shared`). Entity copies are compared without their raw-record pointers, and none differ.
- **ChEBI** re-seeded with Reactome's 2,035 ChEBI ids. All 14,104 ChEBI ids cited by Rhea and SIGNOR still resolve.
- **Queries.**
  - `query reactions` now gives each reaction's source and that source's caveats, and lists Reactome catalysts that are event participants.
  - New `query pathways`.

## 3. Store

| Item | Value |
|---|---|
| Path | `data/releases/energy-stress-s2-04c` |
| Content hash | `0f6385dffe98f676df7efccc5c6f4881d039e72c5e28d7c79952315976ad11bb` |
| Reproducibility | a second build gave the same content hash and identical record files; only `build_run.json` (the run log) differs |
| Accepted | 881,957 records: 240,668 entities, 165,061 assertions, 137,453 evidence, 33,443 reaction events, 134,336 ontology relations, 170,984 mappings, 12 source manifests |
| Quarantined | 2,679 mappings, all `secondary_id_shared` (UniProt demerged accessions, as in every earlier store) |
| Release-ready | no: SHACL off, quarantine non-empty |

The S2-03c store is kept unchanged at `data/releases/energy-stress-s2-03c`.

## 4. Competency questions (measured 2026-12-14)

Pinned in `tests/integration/test_cq_reactome.py` and `tests/integration/test_cq_reactions.py`.

1. **Reactions involving AMP** (`query reactions --chemical CHEBI:16027 --expand conjugates`).
   - The Rhea answer is unchanged: 626 reactions, 148 with a catalyst. Each still carries Rhea's caveats (direction and context unknown).
   - Reactome adds 107 reactions; 98 remain with `--taxon NCBITaxon:9606`. Each has its curated species as context taxon and a stated direction.
2. **AMPK heterotrimer** (`reactome:R-HSA-380961`, *AMPK heterotrimer [cytosol]*).
   - Its components are three cytosolic subunit sets: AMPK alpha, beta and gamma.
   - The alpha set has two members: PRKAA1 (`uniprot:Q13131`) and PRKAA2 (`uniprot:P54646`), each a Reactome proteoform with a UniProt cross-reference.
3. **Pathways of an AMPK alpha subunit** (`query pathways --entity uniprot:Q13131 --taxon NCBITaxon:9606`).
   - The path is protein → proteoform (xref) → alpha set → heterotrimer.
   - It reaches *Energy dependent regulation of mTOR by LKB1-AMPK* (`reactome:R-HSA-380972`) directly, through reactions including `R-HSA-380927`.
   - For PRKAA1: 20 reactions, 7 direct pathways and 28 pathways with ancestors. For PRKAA2: 29 reactions, 12 direct and 44 in all.
4. **Negative controls.**
   - The computationally inferred mouse event `R-MMU-68610` is absent.
   - All 1,194 curated mouse events carry the mouse taxon.

## 5. Limitations

- Reactome "other" entities have no database identifier. 3,329 human reactions are quarantined as `participant_unavailable`, mostly because of these entities or mixed sets. Option B, a new entity type, is open (ADR 0013).
- Rodent pathways are all computationally inferred in Reactome 98, so mouse and rat events have no pathway.
- An event's context taxon is the species file. Host-pathogen events take the host species.
- Merged participants keep the first stated coefficient, and complex translocations are not typed as transport (deferred minors, `plan/S2-04b-reactome-events.md` ledger).
- Domain and range of the membership predicates are not enforced by a validator yet.
