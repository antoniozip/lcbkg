# Rhea test fixture (S2-03a)

Cut from **Rhea release 143** (2026-11-04), licence CC BY 4.0 (https://ftp.expasy.org/databases/rhea/LICENSE.txt):

> We have chosen to apply the Creative Commons Attribution 4.0 International (CC BY 4.0) License
> (https://creativecommons.org/licenses/by/4.0/) to all copyrightable parts of the Rhea database.

Produced with:

```
uv run python scripts/cut_rhea_fixture.py data/raw/rhea/143/rhea.rdf.gz \
  data/raw/rhea-directions/143/rhea-directions.tsv \
  data/raw/rhea-uniprot-swissprot/143/rhea2uniprot_sprot.tsv tests/fixtures/rhea \
  --reactions 10736,14685,50240,20157,17629,10660,10672,13621,42428,10308 \
  --catalysis-pairs 10736:O97959,10736:A0A7U2MMF3,17629:Q9NY64,10660:Q9TXD8
```

| Master | Why it is here |
|---|---|
| 10736 | simple approved reaction with citations; specific instance of 14685 (hierarchy link) |
| 14685 | general reaction (parent of 10736) |
| 50240 | `containsN` coefficient |
| 20157 | `contains2n` coefficient |
| 17629 | transport: same compound on both sides, In/Out |
| 10660 | generic polypeptide compound (reactive parts) |
| 10672 | generic polynucleotide compound |
| 13621 | polymer compound (underlying ChEBI) |
| 42428 | Preliminary status |
| 10308 | Obsolete status (no sides) |

`rhea_mini.rdf` is rdflib's re-serialization of the cut subgraph, not a byte copy.

**Synthetic rows (not from the release)**, the last two lines of `rhea2uniprot_mini.tsv`:

- `10737 LR 10660 Q9NY64`: directional id 10737 belongs to master 10736, so the stated master 10660 is wrong (tests `master_mismatch`).
- `42429 LR 42428 Q9NY64`: a catalysis row for a Preliminary reaction (tests `reaction_not_imported`).
