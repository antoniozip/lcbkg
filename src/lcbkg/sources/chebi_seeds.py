"""ChEBI seed ids for the connected subset (S2-03b, ADR 0012).

Seeds are read from the **raw** pinned Rhea and SIGNOR snapshots, not from their
normalized outputs: both normalizations resolve ChEBI ids against the ChEBI dataset,
so reading raw input breaks the cycle (order: seeds -> ChEBI -> Rhea, SIGNOR).
SIGNOR ids are normalized exactly as the SIGNOR adapter normalizes them.
"""

from __future__ import annotations

from lcbkg.sources.rhea_rdf import parse_rhea_rdf, seed_chebi_ids
from lcbkg.sources.signor import CHEMICAL_TYPES, _rows
from lcbkg.sources.signor_entities import complex_members, read_entity_list
from lcbkg.validate.prefixes import PrefixRegistry


def signor_chebi_ids(release_text: str, complexes_text: str, registry: PrefixRegistry) -> set[str]:
    """ChEBI ids on chemical claim sides (``DATABASE == ChEBI``) and complex members."""
    seeds: set[str] = set()
    for _, row in _rows(release_text):
        for side in ("A", "B"):
            if row[f"TYPE{side}"] in CHEMICAL_TYPES and row[f"DATABASE{side}"] == "ChEBI":
                curie = registry.normalize(row[f"ID{side}"].strip())
                if curie and curie.startswith("CHEBI:"):
                    seeds.add(curie)
    entries, _ = read_entity_list(complexes_text)
    for entry in entries.values():
        for member in complex_members(entry):
            curie = registry.normalize(member)
            if curie and curie.startswith("CHEBI:"):
                seeds.add(curie)
    return seeds


def rhea_chebi_ids(rdf_bytes: bytes) -> set[str]:
    """ChEBI ids cited by approved Rhea reactions (uncompressed RDF/XML bytes)."""
    return seed_chebi_ids(parse_rhea_rdf(rdf_bytes))


def reactome_chebi_ids(zip_bytes: bytes) -> set[str]:
    """ChEBI ids cited by small molecules in every species file of a Reactome BioPAX zip."""
    from lcbkg.sources.reactome import chebi_seed_ids
    from lcbkg.sources.reactome_biopax import open_member, parse_biopax, species_members

    seeds: set[str] = set()
    for name in species_members(zip_bytes):
        seeds |= chebi_seed_ids(parse_biopax(open_member(zip_bytes, name)))
    return seeds
