"""Opt-in: the Rhea parser on the pinned release 143 (S2-03a).

Expected counts were measured on the same pinned file during recon (2026-12-12) and are
recorded in docs/sources/rhea.md. Normalization of the real release needs the ChEBI
dataset and runs in S2-03b.
"""

from __future__ import annotations

import gzip
import re
from collections import Counter
from pathlib import Path

import pytest

from lcbkg.sources.rhea_rdf import RheaParse, parse_rhea_rdf, seed_chebi_ids
from lcbkg.sources.snapshot import SnapshotError, load_source_config, read_verified_bytes

pytestmark = [pytest.mark.integration]

REPO = Path(__file__).resolve().parents[2]
CONFIG = REPO / "configs" / "sources" / "rhea.toml"
RAW = REPO / "data" / "raw"


@pytest.fixture(scope="module")
def parse() -> RheaParse:
    try:
        data = read_verified_bytes(load_source_config(CONFIG), RAW)
    except SnapshotError:
        pytest.skip("pinned Rhea 143 snapshot not present")
    return parse_rhea_rdf(gzip.decompress(data))


def test_master_reaction_counts(parse: RheaParse) -> None:
    assert parse.problems == []
    assert len(parse.reactions) == 19302
    assert Counter(r.status for r in parse.reactions) == {
        "Approved": 18612,
        "Preliminary": 393,
        "Obsolete": 297,
    }
    live = [r for r in parse.reactions if r.status != "Obsolete"]
    assert sum(1 for r in live if r.is_transport) == 1627
    assert sum(1 for r in parse.reactions if r.is_balanced is False) == 7
    assert parse.hierarchy_links == 5527


def test_compound_kinds_and_seeds(parse: RheaParse) -> None:
    compounds = {p.compound.accession: p.compound for r in parse.reactions for p in r.participants}
    kinds = Counter(c.kind for c in compounds.values())
    assert set(kinds) == {"SmallMolecule", "GenericPolypeptide", "GenericPolynucleotide", "Polymer"}
    assert all(c.chebi for c in compounds.values() if c.kind in ("SmallMolecule", "Polymer"))
    assert all(c.reactive_parts for c in compounds.values() if c.kind.startswith("Generic"))
    seeds = seed_chebi_ids(parse)
    assert seeds and all(re.fullmatch(r"CHEBI:\d+", s) for s in seeds)
