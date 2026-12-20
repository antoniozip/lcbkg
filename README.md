# LCB-KG — Large Cellular Biology Knowledge Graph

**Status:** pre-alpha. Phase 1 (semantic MVP): data contracts v0.1.0, synthetic fixtures, validation, RDF/SHACL, a deterministic canonical store, entity lookup, context-aware causal projection and path queries exist. No biological data has been ingested; all examples run on synthetic fixtures.

LCB-KG aims to build a contextualized, evidence-aware semantic graph of eukaryotic cellular biology, with reproducible projections into mechanistic models. See:

- [PLAN.md](PLAN.md): scientific scope, semantic model, roadmap and release gates.
- [AGENTS.md](AGENTS.md): standing instructions for contributors and coding agents.
- [docs/adr/](docs/adr/): architecture decision records (currently all *Proposed*).

## Development setup

Requires [uv](https://docs.astral.sh/uv/) and Python >= 3.11 (the repository pins 3.12 for development via `.python-version`).

```bash
uv sync                       # create .venv and install the package + dev tools from uv.lock
uv run pytest -q              # offline tests (no network needed)
uv run ruff check .           # lint
uv run ruff format --check .  # formatting
uv run mypy                   # strict type check of src/lcbkg
uv run lcbkg --version        # CLI version
uv run lcbkg schema export    # regenerate schemas/, SHACL shapes and the data dictionary
uv run lcbkg schema export --check  # fail if generated files are stale (run in CI)
uv run lcbkg validate --input tests/fixtures/synthetic_v0_1 --shacl   # validate a dataset directory
uv run lcbkg build --config configs/synthetic.toml --output data/releases/synthetic   # canonical store
uv run lcbkg store verify data/releases/synthetic   # check store files against build_manifest.json
uv run lcbkg query lookup --input tests/fixtures/synthetic_v0_1 KIN1    # all matches, flagged ambiguous
uv run lcbkg query paths --input tests/fixtures/synthetic_v0_1 \
    --predicates tests/fixtures/synthetic_v0_1/predicates.jsonl \
    --source SENSOR --target example:process-output --taxon NCBITaxon:9606 --show-exclusions
uv run lcbkg query paths --input tests/fixtures/synthetic_v0_1 \
    --predicates tests/fixtures/synthetic_v0_1/predicates.jsonl \
    --source SENSOR --target example:process-output --taxon NCBITaxon:9606 \
    --compartment GO:0005829 --expand compartment --hierarchy data/normalized/go/2026-08-05
```

Pinned upstream sources (ADR 0008) are described by `configs/sources/*.toml` (official dated release URL, SHA-256, size, expected `data-version`, license):

```bash
uv run lcbkg source fetch --config configs/sources/go.toml      # network; downloads only if absent, verifies, read-only
uv run lcbkg source verify --config configs/sources/go.toml     # offline hash/size/version check
uv run lcbkg source manifest --config configs/sources/go.toml   # SourceManifest record (JSON)
uv run pytest -q -m integration                                  # parse the real pinned GO/RO snapshots if present
uv run lcbkg source normalize --config configs/sources/go.toml --output data/normalized/go/2026-08-05
uv run lcbkg build --config configs/go.toml --output data/releases/go-2026-08-05   # release-mode store of GO
uv run lcbkg source normalize --config configs/sources/ro.toml --output data/normalized/ro/2026-09-04   # RO relation catalog
uv run lcbkg predicates resolve            # resolve the curated spec by label against the pinned RO
uv run lcbkg predicates resolve --check    # fail if ontologies/predicates/*.jsonl are stale
uv run lcbkg source fetch --config configs/sources/signor.toml   # SIGNOR Oct2026 relation release
for l in complexes families phenotypes stimuli; do uv run lcbkg source fetch --config configs/sources/signor_$l.toml; done   # unversioned lists, dated snapshots (POST form)
for d in human rodents; do uv run lcbkg source fetch --config configs/sources/uniprot_sprot_$d.toml; done   # UniProtKB/Swiss-Prot 2026_04 divisions (gzip)
uv run lcbkg source normalize --config configs/sources/uniprot_sprot_human.toml --output data/normalized/uniprot/human-2026_04   # protein identity
for c in rhea rhea_directions rhea2uniprot_sprot; do uv run lcbkg source fetch --config configs/sources/$c.toml; done   # Rhea 143 reactions (gzip RDF) and Swiss-Prot catalysis
uv run lcbkg source fetch --config configs/sources/chebi.toml   # ChEBI 258 ontology (gzip OBO)
```

SIGNOR (CC BY 4.0) is normalized against the UniProt identity datasets into contextualized assertions with per-row evidence. Run `lcbkg source normalize --config configs/sources/signor.toml --identity <uniprot dir> ... --output <dir>`; see `docs/sources/signor.md` and ADR 0009. UniProtKB/Swiss-Prot (CC BY 4.0) supplies protein identity and protein taxon: proteins, isoforms, secondary accessions and gene cross-references (`docs/sources/uniprot.md`). The division files are pinned from UniProt's mutable `current_release` path, so keep the fetched snapshot: after UniProt's next release it cannot be downloaded again with the same hash.

Rhea (CC BY 4.0, release 143) supplies curated biochemical reactions (S2-03a, ADR 0012): approved master reactions become n-ary reaction events with participant roles, stoichiometry as stated and transport sides (schema 0.2.0), with direction and context left unknown. Swiss-Prot catalysis links become "protein *capable of* reaction" assertions for proteins in the loaded UniProt datasets. Normalization needs the ChEBI dataset (`--chemistry`) and the UniProt datasets (`--identity`); see `docs/sources/rhea.md`.

ChEBI (release 258, S2-03b, ADR 0012) supplies chemical entities as a connected subset. It includes the ids Rhea and SIGNOR cite, their conjugate acid/base families and their `is_a` ancestors: 26,685 of 219,229 terms. Protonation forms (ATP vs ATP(4−)) stay distinct and are linked only by conjugate relations. SIGNOR no longer creates ChEBI entities: run it with `--chemistry data/normalized/chebi/258`. See `docs/sources/chebi.md` for the commands and the order (fetch Rhea and SIGNOR, then normalize ChEBI, Rhea, SIGNOR).

The project predicate registry (`ontologies/predicates/lcbkg_predicates.jsonl`, 38 RO/BFO relations) is generated from the curated spec `ontologies/predicates/lcbkg_predicates.spec.toml`, which names relations by their exact RO label and adds project semantics (family, sign, implied directness/affected variable, entity-type domain/range). Identifiers and definitions come from the pinned `ro.obo`; never edit the generated registry by hand. Its curated semantics are unreviewed. Use it with `lcbkg query paths --predicates ontologies/predicates/lcbkg_predicates.jsonl`.

Raw snapshots live under `data/raw/<resource>/<release>/` (git-ignored). The primary working copy is on the Linux workstation, not on cloud-synced storage.

`lcbkg query paths` builds a strict signed causal projection (causal-family predicates only, no negated findings, resolvable sign, known affected variable, compatible context, curated/observed status) and returns bounded simple paths with assertion and evidence ids, conflicts and per-assertion exclusion reasons. `--permissive`, `--include-inferred`, `--include-hypotheses` and `--direct-only` change the policy; see ADR 0005. `--input` accepts a dataset directory (validated first) or a canonical store (verified first). Context values are compared exactly unless a field is listed with `--expand` (currently `compartment`): then values that are the queried GO cellular component or its `is_a`/`part of` descendants match (flagged `context_expanded`), broader compartments are excluded in strict mode (`broader:compartment_id`) and flagged in permissive mode, compartments the hierarchy cannot place are `unresolved:compartment_id`, conflicts and contests only pair claims whose contexts can coincide, and the output reports the hierarchy used (`context_hierarchy`). `--hierarchy` takes a dataset or store containing GO terms and axioms; the followed relation is resolved by label from `--relation-registry` (default: the committed RO registry).

**What the output adds.**
- `--evidence` attaches each edge's evidence trace: source record (resource, version, record id, line), publications, experimental context, quoted source text and verbatim source annotations, with entity labels and taxa.
- Every edge carries `query_flags`. `experimental_taxon_differs_from_entity_taxon` marks, for example, a mouse experiment stated on human UniProt entries.
- `excluded_into_target` counts why assertions into the target were excluded, which explains an empty strict answer.
- Protein families (ADR 0010): a family claim concerns an unspecified member. A strict path may start or end at a family but never passes through one (`search.pruned_family_intermediate` counts the pruned steps). Permissive paths through a family carry the path flag `family_intermediate` and no composed sign, and a family at either end adds a caveat.

**End-to-end question (S2-02d, CQ3).** A build config may list several normalized datasets (`inputs = [...]`), which are validated together:

```bash
uv run lcbkg build --config configs/energy_stress.toml --output data/releases/energy-stress-s2-04c
uv run lcbkg query paths --input data/releases/energy-stress-s2-04c \
    --predicates ontologies/predicates/lcbkg_predicates.jsonl \
    --source signor:SIGNOR-C15 --target signor:SIGNOR-PH31 --taxon NCBITaxon:9606 --permissive --evidence
```

The answers, their evidence and their limits are in `docs/reports/s2-02d-energy-stress.md`. In short:
- strict human mode gives AMPK ⊣ mTORC1 (direct, activity), but no path to the Autophagy phenotype, because SIGNOR states no affected variable for phenotype edges;
- permissive mode gives flagged paths without a composed sign.

**Phenotype → GO process bridge (S2-02f, ADR 0011).** SIGNOR phenotypes are linked to GO biological processes by an agent-drafted mapping table (`ontologies/mappings/signor_phenotype_go.tsv`), reviewed row by row by the curator on 2026-12-12 (S2-02g). A derived dataset turns each signed SIGNOR claim into an exactly mapped phenotype into an *inferred* claim: the entity *acts upstream of or within* (RO:0002264) the GO process, with the claim's sign and the process rate as the affected variable. SIGNOR's own claims are unchanged. Bridge claims reach strict answers only with `--include-inferred`, flagged `inferred`.

```bash
uv run lcbkg derive signor-phenotype-go --signor data/normalized/signor/Oct2026-chebi258 \
    --go data/normalized/go/2026-08-05 \
    --identity data/normalized/uniprot/human-2026_04 --identity data/normalized/uniprot/rodents-2026_04 \
    --identity data/normalized/chebi/258 \
    --output data/derived/signor-phenotype-go/<first 12 hex of the table's SHA-256>-chebi258
```

Since S2-03 the ChEBI dataset is passed as an extra `--identity` so that SIGNOR's chemical subjects stay typed (they are outside the bridge domain).

**Reactions (S2-03c, ADR 0012).** `lcbkg query reactions` lists the reactions a chemical takes part in, with participants, publications and *capable of* catalysts:

```bash
uv run lcbkg query reactions --input data/releases/energy-stress-s2-04c \
    --chemical CHEBI:16027 --expand conjugates --taxon NCBITaxon:9606
```

Matching is exact by default.
- `--expand conjugates` follows ChEBI conjugate acid/base links, so a query on AMP finds reactions written with Rhea's pH 7.3 species AMP(2−).
- `--expand subclasses` adds subclasses of the query class.
- Each expanded match reports its path.
- The two expansions start from the query term independently; they do not chain.
- `--written-side left|right` filters on the side of the written equation, not direction.
- `--taxon` filters Rhea catalysts strictly and never drops Rhea reactions (they have no taxon); it drops Reactome events curated for another species. A taxon absent from the input is rejected.

Each reaction names its source and carries that source's caveats.
- Rhea reactions have unknown direction and context: they are chemistry, not claims about a cell.
- Reactome reactions are curated with direction, compartments and a species. `--taxon` also drops Reactome events curated for another species. Their catalysts are event participants.

For AMP with conjugates, the store gives 626 Rhea reactions (148 with a human catalyst, including adenylate kinase) and 107 Reactome reactions, 98 of them human (`docs/reports/s2-03-rhea-chebi.md`, `docs/reports/s2-04-reactome.md`).

**Pathways (S2-04c, ADR 0013).** `lcbkg query pathways` lists the curated Reactome pathways that contain the reactions an entity takes part in:

```bash
uv run lcbkg query pathways --input data/releases/energy-stress-s2-04c \
    --entity uniprot:Q13131 --taxon NCBITaxon:9606
```

- It matches the entity, Reactome forms whose cross-references name it, and the complexes and sets that contain them, then follows *part of* to pathways and their ancestors.
- Each match says how it was reached (`xref`, `component_of`, `member_of_set`). `through_set` and `only_through_sets` mark answers that rest on set membership, where any one member may take part.
- Every match reports its path, for example PRKAA1 → its proteoform → the AMPK alpha set → the AMPK heterotrimer.
- `--expand conjugates` applies to chemicals.
- Membership is curated structure, not evidence that the entity is active in the pathway.

**Curating the mapping table (S2-02g).** `lcbkg derive curation-page` builds a self-contained, offline HTML page for reviewing the table row by row (accept, change relation, flag). The page exports a `review-<sha12>.json` file, and `lcbkg derive apply-review` writes it into the table's `review` columns. Flagged rows derive no bridge claims. The workflow is described in `ontologies/mappings/signor_phenotype_go.md`.

`lcbkg validate` loads `entities.jsonl`, `evidence.jsonl`, `assertions.jsonl`, `reactions.jsonl`, `mappings.jsonl`, `assumptions.jsonl` and `manifests.jsonl` from a directory, quarantines invalid records with stable reason codes (`--quarantine out.jsonl`), prints counts as JSON and exits 1 if anything was quarantined. `--release` additionally rejects `example:` identifiers and synthetic evidence; `--shacl` also validates the RDF projection.

`lcbkg build` validates the configured input and writes a canonical store: sorted canonical JSONL per record type, `quarantine.jsonl`, canonical N-Triples `graph.nt`, and `build_manifest.json` (input/output hashes, source snapshots, prefix registry, code version, counts, `content_hash`, `release_ready`). Identical inputs, config and code give a byte-identical manifest; `content_hash` also ignores input record order and code revision. Timestamps live only in `build_run.json`. A build is `release_ready` only in release mode with passing SHACL and no quarantined record outside the reason codes listed, with a justification, in `expected_quarantine` (ADR 0014); `--require-release-ready` turns that into the exit code. Relative config paths resolve against the working directory.

Data contracts live in `src/lcbkg/contracts/` (Pydantic v2, source of truth). JSON Schemas in `schemas/0.1.0/` and the [data dictionary](docs/semantics/data-dictionary.md) are generated from them; never edit generated files by hand.

Test markers: `integration` (opt-in, may require network or snapshots), `scientific`, `slow`. CI runs `-m "not integration and not slow"`.

## Graph export

`lcbkg project` writes a projection as GraphML (NetworkX, Cytoscape). The causal graph has one
edge per included assertion, with its evidence ids and context. The reaction graph is bipartite
and keeps role, coefficient, compartment and membrane side; a written side is not a direction.

```bash
uv run lcbkg project --kind causal --input data/releases/lcbkg-2026.12.0 --taxon NCBITaxon:9606 --output causal.graphml
uv run lcbkg project --kind reaction --input data/releases/lcbkg-2026.12.0 --taxon NCBITaxon:9606 --output reaction.graphml
uv run lcbkg project --kind regulatory --input data/releases/lcbkg-2026.12.0 --taxon NCBITaxon:9606 --output regulatory.graphml
```

The regulatory graph has one node per entity and property. A claim points at the property it affects
(`…|activity`, `…|abundance`) and leaves from the property its source acts through, which is
`…|unspecified` when no record states it (no claim in `lcbkg-2026.12.0` does). The graph therefore
chains two claims only where the second states that property. `--assume-activity` also links an
entity's `activity` node to its `unspecified` node, never for protein families; these links are
assumptions, not evidence, and are marked `kind=assumption`. With `--permissive`, `…|unknown`
receives claims that do not say which property they affect.

## Releases

`lcbkg-2026.12.0` is the first knowledge release (gate G2): 881,957 accepted and 2,679 quarantined
records (all `secondary_id_shared`), content hash `0f6385dffe98f676df7efccc5c6f4881d039e72c5e28d7c79952315976ad11bb`.
Counts, gates, unmeasured criteria and licences are in
`docs/reports/release-lcbkg-2026.12.0.md`. It is built locally and not published.

```bash
uv run lcbkg build --config configs/release.toml --output data/releases/lcbkg-2026.12.0   # about 5 h with SHACL
```

## Layout

```text
configs/      build profiles, source releases, query policies (empty)
schemas/      generated JSON Schemas per schema version
ontologies/   pinned prefix registry, curated predicate spec + resolved registry, generated SHACL shapes
scripts/      one-off, network-using maintenance scripts (not run by tests)
src/lcbkg/    package: contracts, normalize (ids), validate, store (rdf); other subpackages are placeholders
data/         generated data, git-ignored except manifests
tests/        unit, integration, scientific, regression, fixtures
docs/         adr, sources, semantics, benchmarks, models
```

> Note: keep the repository off cloud-synced folders (OneDrive renamed and corrupted files during development). The working copy now lives on local workstation storage, where `.venv` is a normal in-tree environment created by `uv sync`.

## License

The code and documentation in this repository are licensed under the [Apache License 2.0](LICENSE).

Upstream data are not part of this repository and are not covered by this license. Each source keeps its own terms, recorded in `configs/sources/*.toml` and its source contract under `docs/sources/` (ADR 0004). Respect those terms when you fetch or redistribute source snapshots or anything built from them.
