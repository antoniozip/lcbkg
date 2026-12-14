"""``lcbkg source`` (fetch, verify, manifest, normalize) and ``lcbkg predicates`` commands."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

from lcbkg.contracts.canonical import canonical_dict, canonical_json
from lcbkg.sources.output import OutputError, write_catalog, write_dataset
from lcbkg.sources.snapshot import (
    SnapshotError,
    SourceConfig,
    build_manifest,
    fetch,
    load_source_config,
    read_verified_text,
    verify_snapshot,
)

ADAPTER_VERSION = "snapshot/0.1.0"
DEFAULT_RAW_ROOT = Path("data/raw")
RELATION_TERMS_FILE = "relation_terms.jsonl"
DEFAULT_SPEC = Path("ontologies/predicates/lcbkg_predicates.spec.toml")
DEFAULT_EFFECT_MAP = Path("ontologies/mappings/signor_effects.toml")
DEFAULT_PREDICATES = Path("ontologies/predicates/lcbkg_predicates.jsonl")
#: SIGNOR entity-list configs, looked up next to the release config.
SIGNOR_LISTS = ("signor_complexes.toml", "signor_phenotypes.toml", "signor_families.toml")
#: Rhea companion configs (directions, Swiss-Prot catalysis), looked up next to rhea.toml.
RHEA_FILES = ("rhea_directions.toml", "rhea2uniprot_sprot.toml")
#: Seed sources of the ChEBI subset, looked up next to chebi.toml (raw snapshots, ADR 0012).
CHEBI_SEED_CONFIGS = ("rhea.toml", "signor.toml", "signor_complexes.toml")


def add_source_parser(sub: Any) -> None:
    """Register ``source fetch|verify|manifest``."""
    source = sub.add_parser("source", help="Pinned source snapshots.")
    ssub = source.add_subparsers(dest="source_command", required=True)
    for name, text in (
        ("fetch", "Download the pinned release if absent (network), then verify."),
        ("verify", "Verify a local snapshot against its pin (offline)."),
        ("manifest", "Print the SourceManifest record of a verified snapshot (offline)."),
        ("normalize", "Normalize a verified snapshot into a dataset directory (offline)."),
    ):
        command = ssub.add_parser(name, help=text)
        command.add_argument("--config", type=Path, required=True, help="Source TOML.")
        command.add_argument("--raw-root", type=Path, default=DEFAULT_RAW_ROOT)
        if name == "normalize":
            command.add_argument("--output", type=Path, required=True, help="New directory.")
            command.add_argument(
                "--identity",
                type=Path,
                action="append",
                default=[],
                help="SIGNOR, Rhea: normalized UniProt dataset directory (repeatable).",
            )
            command.add_argument(
                "--chemistry",
                type=Path,
                action="append",
                default=[],
                help="Rhea, SIGNOR: normalized ChEBI dataset directory (repeatable).",
            )
            command.add_argument(
                "--with-reactome",
                action="store_true",
                help="ChEBI only: also seed from the pinned Reactome zip (reactome.toml next to "
                "the ChEBI config; S2-04b, ADR 0013).",
            )
            command.add_argument("--effect-map", type=Path, default=DEFAULT_EFFECT_MAP)
            command.add_argument("--predicates", type=Path, default=DEFAULT_PREDICATES)
        if name == "fetch":
            command.add_argument(
                "--allow-file-url", action="store_true", help="Testing only: accept file:// URLs."
            )


def _normalize_ro(config: SourceConfig, raw_root: Path, output: Path) -> int:
    from lcbkg.sources.ro import ADAPTER_VERSION as RO_ADAPTER
    from lcbkg.sources.ro import build_relation_catalog
    from lcbkg.store.canonical import render_records

    text = read_verified_text(config, raw_root)
    manifest = build_manifest(config, raw_root, RO_ADAPTER)
    result = build_relation_catalog(text, config)
    ordered = sorted(result.relations, key=lambda r: r.relation_id)
    artifacts = {
        RELATION_TERMS_FILE: "".join(canonical_json(canonical_dict(r)) + "\n" for r in ordered),
        "manifests.jsonl": render_records("source_manifest", [manifest]),
    }
    write_catalog(output, artifacts, result.quarantine, result.coverage)
    counts = result.coverage["typedefs"]
    sys.stdout.write(
        f"typedefs: {counts['input']}  accepted: {counts['accepted']}  "
        f"quarantined: {counts['quarantined']}  obsolete: {counts['obsolete']} -> {output}\n"
    )
    return 1 if result.quarantine else 0


UNIPROT_RESOURCE_PREFIX = "UniProtKB-SwissProt-"


def _normalize_uniprot(config: SourceConfig, raw_root: Path, output: Path) -> int:
    from lcbkg.sources.snapshot import iter_verified_lines
    from lcbkg.sources.uniprot import ADAPTER_VERSION as UNIPROT_ADAPTER
    from lcbkg.sources.uniprot import normalize_uniprot
    from lcbkg.validate.prefixes import PrefixRegistry

    manifest = build_manifest(config, raw_root, UNIPROT_ADAPTER)
    lines = iter_verified_lines(config, raw_root)
    result = normalize_uniprot(lines, config, PrefixRegistry.load(), manifest)
    write_dataset(
        output,
        {
            "entity": list(result.entities),
            "mapping": list(result.mappings),
            "source_manifest": [manifest],
        },
        result.quarantine,
        result.coverage,
    )
    entries = result.coverage["entries"]
    sys.stdout.write(
        f"entries: {entries['input']}  accepted: {entries['accepted']}  "
        f"quarantined: {entries['quarantined']}  entities: {len(result.entities)}  "
        f"mappings: {len(result.mappings)} -> {output}\n"
    )
    return 1 if result.quarantine else 0


def _normalize_signor(config: SourceConfig, args: argparse.Namespace) -> int:
    from lcbkg.contracts.predicate import PredicateRegistry
    from lcbkg.contracts.vocab import EntityType
    from lcbkg.sources.signor import ADAPTER_VERSION as SIGNOR_ADAPTER
    from lcbkg.sources.signor import SignorSnapshot, normalize_signor
    from lcbkg.sources.signor_entities import Identity
    from lcbkg.sources.signor_map import load_effect_map
    from lcbkg.validate.prefixes import PrefixRegistry

    if not args.identity:
        raise SnapshotError("SIGNOR needs --identity (normalized UniProt datasets)")
    if not args.chemistry:
        raise SnapshotError("SIGNOR needs --chemistry (normalized ChEBI datasets, S2-03b)")
    snapshots = []
    for cfg in [config, *(load_source_config(args.config.parent / n) for n in SIGNOR_LISTS)]:
        text = read_verified_text(cfg, args.raw_root)
        snapshots.append(
            SignorSnapshot(cfg, build_manifest(cfg, args.raw_root, SIGNOR_ADAPTER), text)
        )
    predicates = PredicateRegistry.load(args.predicates)
    release, complexes, phenotypes, families = snapshots
    result = normalize_signor(
        release,
        complexes,
        phenotypes,
        families,
        identity=Identity.load(args.identity),
        chemistry=Identity.load(args.chemistry, frozenset({EntityType.CHEMICAL_ENTITY})),
        effects=load_effect_map(args.effect_map, predicates),
        predicates=predicates,
        registry=PrefixRegistry.load(),
    )
    write_dataset(
        args.output,
        {
            "entity": list(result.entities),
            "assertion": list(result.assertions),
            "evidence": list(result.evidence),
            "source_manifest": [s.manifest for s in snapshots],
        },
        result.quarantine,
        result.coverage,
    )
    rows = result.coverage["rows"]
    sys.stdout.write(
        f"rows: {rows['input']}  accepted: {rows['accepted']}  quarantined: {rows['quarantined']}  "
        f"assertions: {len(result.assertions)}  evidence: {len(result.evidence)}  "
        f"entities: {len(result.entities)} -> {args.output}\n"
    )
    return 1 if result.quarantine else 0


def _normalize_rhea(config: SourceConfig, args: argparse.Namespace) -> int:
    import gzip

    from lcbkg.contracts.predicate import PredicateRegistry
    from lcbkg.contracts.vocab import EntityType
    from lcbkg.sources.rhea import ADAPTER_VERSION as RHEA_ADAPTER
    from lcbkg.sources.rhea import RheaSnapshot, normalize_reactions
    from lcbkg.sources.rhea_catalysis import add_catalysis
    from lcbkg.sources.rhea_rdf import parse_rhea_rdf
    from lcbkg.sources.signor_entities import Identity
    from lcbkg.sources.snapshot import read_verified_bytes
    from lcbkg.validate.prefixes import PrefixRegistry

    if not args.chemistry:
        raise SnapshotError("Rhea needs --chemistry (normalized ChEBI datasets)")
    if not args.identity:
        raise SnapshotError("Rhea needs --identity (normalized UniProt datasets)")
    configs = [config, *(load_source_config(args.config.parent / n) for n in RHEA_FILES)]
    rdf, directions, catalysis = (
        RheaSnapshot(c, build_manifest(c, args.raw_root, RHEA_ADAPTER)) for c in configs
    )
    data = read_verified_bytes(config, args.raw_root)
    parse = parse_rhea_rdf(gzip.decompress(data) if config.compression == "gzip" else data)
    chemistry = Identity.load(args.chemistry, frozenset({EntityType.CHEMICAL_ENTITY}))
    proteins = Identity.load(args.identity)
    predicates = PredicateRegistry.load(args.predicates)
    result = normalize_reactions(
        parse, rdf, chemistry=chemistry, registry=PrefixRegistry.load(), predicates=predicates
    )
    add_catalysis(
        result,
        read_verified_text(directions.config, args.raw_root),
        read_verified_text(catalysis.config, args.raw_root),
        directions,
        catalysis,
        proteins=proteins,
        predicates=predicates,
    )
    result.coverage["chemistry_identity"] = list(chemistry.sources)
    result.coverage["protein_identity"] = list(proteins.sources)
    write_dataset(
        args.output,
        {
            "reaction_event": list(result.events),
            "entity": list(result.entities),
            "ontology_relation": list(result.relations),
            "assertion": list(result.assertions),
            "evidence": list(result.evidence),
            "source_manifest": [rdf.manifest, directions.manifest, catalysis.manifest],
        },
        result.quarantine,
        result.coverage,
    )
    reactions = result.coverage["reactions"]
    sys.stdout.write(
        f"reactions: {reactions['input']}  accepted: {reactions['accepted']}  "
        f"quarantined: {reactions['quarantined']}  "
        f"catalysis assertions: {len(result.assertions)}  "
        f"compound entities: {len(result.entities)} -> {args.output}\n"
    )
    return 1 if result.quarantine else 0


def _normalize_chebi(config: SourceConfig, args: argparse.Namespace) -> int:
    import gzip

    from lcbkg.sources.chebi import ADAPTER_VERSION as CHEBI_ADAPTER
    from lcbkg.sources.chebi import normalize_chebi
    from lcbkg.sources.chebi_seeds import rhea_chebi_ids, signor_chebi_ids
    from lcbkg.sources.snapshot import iter_verified_lines, read_verified_bytes
    from lcbkg.validate.prefixes import PrefixRegistry

    registry = PrefixRegistry.load()
    rhea, signor, complexes = (
        load_source_config(args.config.parent / n) for n in CHEBI_SEED_CONFIGS
    )
    data = read_verified_bytes(rhea, args.raw_root)
    rhea_seeds = rhea_chebi_ids(gzip.decompress(data) if rhea.compression == "gzip" else data)
    signor_seeds = signor_chebi_ids(
        read_verified_text(signor, args.raw_root),
        read_verified_text(complexes, args.raw_root),
        registry,
    )
    seed_configs = [rhea, signor, complexes]
    reactome_seeds: set[str] = set()
    reactome_path = args.config.parent / "reactome.toml"
    if args.with_reactome:  # Reactome ChEBI ids (S2-04b, ADR 0013): explicit opt-in
        from lcbkg.sources.chebi_seeds import reactome_chebi_ids

        reactome = load_source_config(reactome_path)
        reactome_seeds = reactome_chebi_ids(read_verified_bytes(reactome, args.raw_root))
        seed_configs.append(reactome)
    manifests = [build_manifest(c, args.raw_root, CHEBI_ADAPTER) for c in (config, *seed_configs)]
    result = normalize_chebi(
        iter_verified_lines(config, args.raw_root),
        config,
        manifests[0],
        rhea_seeds | signor_seeds | reactome_seeds,
        registry,
    )
    result.coverage["seed_sources"] = {"Rhea": len(rhea_seeds), "SIGNOR": len(signor_seeds)}
    if reactome_seeds:
        result.coverage["seed_sources"]["Reactome"] = len(reactome_seeds)
    # Seed snapshots are lineage only: their manifests belong to the Rhea and SIGNOR datasets.
    result.coverage["seed_snapshots"] = [f"{m.resource}@{m.snapshot_id}" for m in manifests[1:]]
    write_dataset(
        args.output,
        {
            "entity": list(result.entities),
            "ontology_relation": list(result.relations),
            "mapping": list(result.mappings),
            "source_manifest": [manifests[0]],
        },
        result.quarantine,
        result.coverage,
    )
    terms, seeds = result.coverage["terms"], result.coverage["seeds"]
    sys.stdout.write(
        f"terms: {terms['input']}  subset: {terms['in_subset']}  accepted: {terms['accepted']}  "
        f"seeds: {seeds['input']}  unresolved seeds: {len(seeds['unresolved'])}  "
        f"relations: {len(result.relations)}  alt_id mappings: {len(result.mappings)} "
        f"-> {args.output}\n"
    )
    return 1 if result.quarantine else 0


def _normalize(config: SourceConfig, raw_root: Path, output: Path) -> int:
    from lcbkg.sources.go import ADAPTER_VERSION as GO_ADAPTER
    from lcbkg.sources.go import normalize_go
    from lcbkg.validate.prefixes import PrefixRegistry

    if config.resource == "RO":
        return _normalize_ro(config, raw_root, output)
    if config.resource.startswith(UNIPROT_RESOURCE_PREFIX):
        return _normalize_uniprot(config, raw_root, output)
    if config.resource != "GO":
        raise SnapshotError(f"no normalizer for resource {config.resource!r} yet")
    text = read_verified_text(config, raw_root)
    manifest = build_manifest(config, raw_root, GO_ADAPTER)
    result = normalize_go(text, config, PrefixRegistry.load(), manifest)
    write_dataset(
        output,
        {
            "entity": list(result.entities),
            "ontology_relation": list(result.relations),
            "mapping": list(result.mappings),
            "source_manifest": [manifest],
        },
        result.quarantine,
        result.coverage,
    )
    terms = result.coverage["terms"]
    sys.stdout.write(
        f"terms: {terms['input']}  accepted: {terms['accepted']}  "
        f"quarantined: {terms['quarantined']}  relations: {len(result.relations)}  "
        f"alt_id mappings: {len(result.mappings)} -> {output}\n"
    )
    return 1 if result.quarantine else 0


def run_source(args: argparse.Namespace) -> int:
    """Execute a source subcommand; return an exit code."""
    try:
        config = load_source_config(args.config)
        if args.source_command == "fetch":
            path = fetch(config, args.raw_root, allow_file_url=args.allow_file_url)
            sys.stdout.write(f"ok: {path}\n")
        elif args.source_command == "verify":
            path = verify_snapshot(config, args.raw_root)
            sys.stdout.write(f"ok: {path}\n")
        elif args.source_command == "manifest":
            manifest = build_manifest(config, args.raw_root, ADAPTER_VERSION)
            sys.stdout.write(canonical_json(canonical_dict(manifest)) + "\n")
        elif config.resource == "SIGNOR":
            return _normalize_signor(config, args)
        elif config.resource == "Rhea":
            return _normalize_rhea(config, args)
        elif config.resource == "ChEBI":
            return _normalize_chebi(config, args)
        elif config.resource == "Reactome":
            from lcbkg.sources.reactome_cli import normalize_reactome

            return normalize_reactome(config, args)
        else:
            return _normalize(config, args.raw_root, args.output)
    except (SnapshotError, OutputError, OSError, ValueError) as exc:
        sys.stderr.write(f"source {args.source_command} failed: {exc}\n")
        return 2 if args.source_command == "fetch" else 1
    return 0


def add_predicates_parser(sub: Any) -> None:
    """Register ``predicates resolve``."""
    predicates = sub.add_parser("predicates", help="Project predicate registry.")
    psub = predicates.add_subparsers(dest="predicates_command", required=True)
    resolve = psub.add_parser(
        "resolve", help="Resolve the curated spec by label against the pinned RO (offline)."
    )
    resolve.add_argument("--spec", type=Path, default=DEFAULT_SPEC)
    resolve.add_argument("--raw-root", type=Path, default=DEFAULT_RAW_ROOT)
    resolve.add_argument(
        "--output", type=Path, default=None, help="Directory (default: the spec's directory)."
    )
    resolve.add_argument(
        "--check", action="store_true", help="Fail if the files on disk differ; write nothing."
    )


def run_predicates(args: argparse.Namespace) -> int:
    """Resolve the predicate spec; write or check the registry files."""
    from lcbkg.sources.predicates import load_spec, render_registry, resolve_predicates
    from lcbkg.sources.ro import ADAPTER_VERSION as RO_ADAPTER
    from lcbkg.sources.ro import RelationCatalog, build_relation_catalog
    from lcbkg.store.canonical import write_lf
    from lcbkg.validate.prefixes import PrefixRegistry

    output = args.output or args.spec.parent
    try:
        spec = load_spec(args.spec)
        config = load_source_config(args.spec.parent / spec.header.source_config)
        if config.resource != "RO":
            raise SnapshotError(f"predicate specs resolve against RO, not {config.resource!r}")
        text = read_verified_text(config, args.raw_root)
        catalog_result = build_relation_catalog(text, config)
        catalog = RelationCatalog(catalog_result.relations, catalog_result.quarantined_labels)
        definitions = resolve_predicates(spec, catalog, PrefixRegistry.load())
        files = render_registry(definitions, build_manifest(config, args.raw_root, RO_ADAPTER))
    except (SnapshotError, OSError, ValueError) as exc:
        problems = getattr(exc, "problems", None) or [str(exc)]
        sys.stderr.write("predicates resolve failed:\n" + "".join(f"  {p}\n" for p in problems))
        return 1
    if args.check:
        stale = [
            name
            for name, text in sorted(files.items())
            if not (output / name).is_file() or (output / name).read_bytes() != text.encode()
        ]
        if stale:
            sys.stderr.write(f"predicate registry out of date: {stale}\n")
            return 1
        sys.stdout.write(f"ok: {len(definitions)} predicates up to date in {output}\n")
        return 0
    output.mkdir(parents=True, exist_ok=True)
    staged = []
    for name, text in sorted(files.items()):  # stage all, then rename each into place
        tmp = output / f".{name}.tmp"
        write_lf(tmp, text)
        staged.append((tmp, output / name))
    for tmp, final in staged:
        tmp.replace(final)
    sys.stdout.write(f"wrote {len(definitions)} predicates -> {output}\n")
    return 0
