"""ChEBI seed ids from the raw SIGNOR and Rhea snapshots (S2-03b)."""

from __future__ import annotations

from pathlib import Path

from lcbkg.sources.chebi_seeds import rhea_chebi_ids, signor_chebi_ids
from lcbkg.sources.rhea_rdf import parse_rhea_rdf, seed_chebi_ids
from lcbkg.validate.prefixes import PrefixRegistry

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"


def test_signor_seeds_from_claims_and_complex_members() -> None:
    release = (FIXTURES / "signor" / "release_mini.tsv").read_text(encoding="utf-8")
    complexes = (FIXTURES / "signor" / "complexes_mini.csv").read_text(encoding="utf-8")
    seeds = signor_chebi_ids(release, complexes, PrefixRegistry.load())
    assert seeds == {"CHEBI:15377", "CHEBI:15379", "CHEBI:15422"}  # PubChem chemical excluded


def test_rhea_seeds_match_parser_seeds() -> None:
    data = (FIXTURES / "rhea" / "rhea_mini.rdf").read_bytes()
    assert rhea_chebi_ids(data) == seed_chebi_ids(parse_rhea_rdf(data))
