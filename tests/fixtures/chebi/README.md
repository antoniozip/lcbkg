# ChEBI test fixture (S2-03b)

Cut from **ChEBI release 258** (2026-12-04), licence CC BY 4.0 (ontology LICENSE file; the README body says CC BY-SA 4.0, see ADR 0012). Produced with:

```
uv run python scripts/cut_chebi_fixture.py temp/chebi-recon/chebi.obo tests/fixtures/chebi/chebi_mini.obo \
  --seeds CHEBI:15422,CHEBI:30616,CHEBI:15377,CHEBI:15379
```

The script copies the header, every `[Typedef]` and, verbatim, the `[Term]` stanzas of the seeds' closure: conjugate acid/base families (transitive, both directions) followed by `is_a` ancestors. Its closure is implemented independently of `lcbkg.sources.chebi`. The result is 106 release terms, including ATP (CHEBI:15422), ATP(3-) (CHEBI:57299) and ATP(4-) (CHEBI:30616), water and dioxygen with their conjugate forms, and their ancestors up to `chemical entity` (CHEBI:24431). Ancestor stanzas keep relationships to terms outside the cut (e.g. conjugates of ancestors, roles); the adapter must drop those.

**Synthetic stanzas (not from the release)**, inserted before the first `[Typedef]`:

| Id | Purpose |
|---|---|
| `CHEBI:990001` | EXACT and RELATED synonyms; `has role` relationship to a term absent from the fixture; `alt_id: CHEBI:990009` |
| `CHEBI:990002` | also `alt_id: CHEBI:990009`: an `alt_id` shared by two terms |
| `CHEBI:990003` | `alt_id: CHEBI:15377`: an `alt_id` equal to a primary id (water) |
| `CHEBI:990004` | obsolete, `replaced_by: CHEBI:990001` |
