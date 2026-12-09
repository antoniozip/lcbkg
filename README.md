# LCB-KG — Large Cellular Biology Knowledge Graph

**Status:** pre-alpha. Phase 0 (specification and scaffold), task `S0-01`. No biological data, schemas or graph functionality exist yet.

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
uv run lcbkg --version        # CLI (only --version is implemented)
```

Test markers: `integration` (opt-in, may require network or snapshots), `scientific`, `slow`. CI runs `-m "not integration and not slow"`.

## Layout

```text
configs/      build profiles, source releases, query policies (empty)
schemas/      versioned data contracts (S0-02)
ontologies/   local extension, mappings, SHACL (S1-01)
src/lcbkg/    package; subpackages are empty placeholders for PLAN.md section 3.3
data/         generated data, git-ignored except manifests
tests/        unit, integration, scientific, regression, fixtures
docs/         adr, sources, semantics, benchmarks, models
```

> Note: this working copy lives in a OneDrive-synced folder. `.venv/` is git-ignored but will still be synced by OneDrive. Raw source snapshots in `data/` may be large and should not be placed there until a storage location is decided.

## License

Not yet decided. Code and data licensing are tracked separately in ADR 0004.
