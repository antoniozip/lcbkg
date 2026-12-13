# Reactome test fixtures (S2-04a)

Cut from **Reactome release 98** BioPAX level 3 (`https://download.reactome.org/98/biopax.zip`, SHA-256 `5ff50502…85f3`). Licence: CC0 (https://reactome.org/license, section 1(c)).

Produced with `scripts/cut_reactome_fixture.py` from the extracted species files:

```
uv run python scripts/cut_reactome_fixture.py Homo_sapiens.owl tests/fixtures/reactome/Homo_sapiens_mini.owl \
  --events BiochemicalReaction1,BiochemicalReaction10,BiochemicalReaction10018,BiochemicalReaction10343,BiochemicalReaction10366,BiochemicalReaction12174,BiochemicalReaction12178 \
  --pathways Pathway1783
uv run python scripts/cut_reactome_fixture.py Mus_musculus.owl tests/fixtures/reactome/Mus_musculus_mini.owl \
  --events BiochemicalReaction1,BiochemicalReaction10
```

The cut keeps every element reachable from the events, plus the `Catalysis`/`Control` elements that point at them. Two changes to the copied XML:
- the listed pathway's `pathwayComponent`/`pathwayOrder` links are restricted to the cut;
- curator credit comments (`Authored:`/`Reviewed:`/`Edited:`/`Revised:`/`Created:`/`Modified:`) and publication `author` fields are removed, so no person's name is in the repository.

| Element | Stable id | Why it is here |
|---|---|---|
| Human `BiochemicalReaction1` | R-HSA-1592244 | "AMPK phosphorylates PPARGC1A": phosphorylated proteoform (MOD:00046, MOD:00047); comment "As inferred from mouse" (manual inference, so curated) |
| Human `BiochemicalReaction10` | — | uses a protein-only entity set |
| Human `BiochemicalReaction10018` | — | uses a set whose members are complexes |
| Human `BiochemicalReaction10343` | — | uses a set mixing proteins, complexes and small molecules |
| Human `BiochemicalReaction10366` | R-HSA-9674093 | uses the chemical-only set R-ALL-9674075 (type I PDGFR-binding TKIs) |
| Human `BiochemicalReaction12174` | R-HSA-200421 | "Activation of cytosolic AMPK by phosphorylation": a `Catalysis` and a `Control` |
| Human `BiochemicalReaction12178` | — | "FASL binds FAS Receptor": host–pathogen complex R-HSA-9999077 (human + human herpesvirus 8) |
| Human `Pathway1783` | R-HSA-380972 | "Energy dependent regulation of mTOR by LKB1-AMPK", containing R-HSA-200421 |
| Mouse `BiochemicalReaction1` | R-MMU-9907178 | curated mouse event (Cidec gene expression) |
| Mouse `BiochemicalReaction10` | R-MMU-68610 | computationally inferred event (set aside) |
