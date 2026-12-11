# SIGNOR fixtures (synthetic)

`release_mini.tsv`, `complexes_mini.csv` and `phenotypes_mini.csv` are **synthetic**, written
in the SIGNOR Oct2026 release and entity-list formats for the S2-02c adapter tests (generated
once by a script; edit with care, columns are tab-separated). Accessions, SIGNOR ids,
publications and sentences are made up; no row is a real SIGNOR record. The ANNOTATOR column
holds a marker string (`curator_marker_xyz`) so tests can prove it never reaches any output.
Never promote these files into a data release.

`families_mini.csv` (S2-02e, ADR 0010), synthetic protein families:

- `SIGNOR-PF1`: two human proteins; accepted.
- `SIGNOR-PF2`: one member unresolved; rejected.
- `SIGNOR-PF3`: human and mouse members; rejected.
- `SIGNOR-PF4`: a secondary accession and an isoform id; accepted with two members.
- `SIGNOR-PF5`: an ambiguous secondary accession; rejected.
- `SIGNOR-PF6`: two conflicting rows; quarantined as a conflict.

Rows `SIGNOR-X30` to `SIGNOR-X33` (S2-02e) use protein families: a rejected family, an unlisted family, a family with the wrong database, and a family with conflicting rows. Complex `SIGNOR-C9` lists the family `SIGNOR-PF1` as a member.
