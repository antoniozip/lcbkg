# UniProt flat-file fixture (synthetic)

`sprot_mini.dat` is **synthetic**: hand-written in UniProtKB flat-file syntax for the
S2-02b adapter tests. Accessions, names, taxa assignments and cross-references are made
up (accessions only follow the UniProt accession format and may coincide with real ones);
no record describes a real protein. Never promote it into a data release.

Cases covered: names under `Contains:` (excluded from synonyms), evidence tags, a gene
name that must not become a protein synonym, the same label in two species, isoforms of
the entry itself vs. of other entries (`External`, multi-id), an isoform id that needs
the `uniprot.isoform` pattern override, a secondary accession claimed by two entries, a
secondary accession that is another entry's primary, an invalid RGD id, an unreviewed
entry, an entry with two taxa, a duplicated primary accession and a malformed line.
