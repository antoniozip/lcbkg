"""Streaming Reactome BioPAX parser on fixtures cut from release 98 (S2-04a)."""

from __future__ import annotations

import io
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import pytest

from lcbkg.sources.reactome_biopax import (
    BioPaxDoc,
    open_member,
    parse_biopax,
    species_members,
)

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "reactome"
HUMAN = FIXTURES / "Homo_sapiens_mini.owl"
MOUSE = FIXTURES / "Mus_musculus_mini.owl"


@pytest.fixture(scope="module")
def human() -> BioPaxDoc:
    with HUMAN.open("rb") as handle:
        return parse_biopax(handle)


@pytest.fixture(scope="module")
def mouse() -> BioPaxDoc:
    with MOUSE.open("rb") as handle:
        return parse_biopax(handle)


def test_stable_ids(human: BioPaxDoc) -> None:
    assert human.stable_id("BiochemicalReaction1") == "R-HSA-1592244"
    assert human.stable_id("PhysicalEntity1387") == "R-ALL-9674075"  # species-neutral set
    assert human.stable_id("ProteinReference1") is None  # references carry no stable id


def test_taxon_from_the_entity_reference(human: BioPaxDoc) -> None:
    assert human.taxon("Protein2") == "NCBITaxon:9606"
    assert human.taxon("Complex13145") is None  # complexes state no organism of their own


def test_compartment_is_the_go_xref(human: BioPaxDoc) -> None:
    assert human.compartment("Protein2") == "GO:0005654"  # nucleoplasm
    assert human.compartment("Complex13145") == "GO:0005886"


def test_xrefs_by_database(human: BioPaxDoc) -> None:
    assert human.xrefs("ProteinReference1", "UniProt") == ["Q9UBK2"]
    assert human.xrefs("ProteinReference1", "ChEBI") == []


def test_modifications(human: BioPaxDoc) -> None:
    assert human.modifications("Protein2") == ["MOD:00046", "MOD:00047"]


def test_publications(human: BioPaxDoc) -> None:
    assert human.publications("BiochemicalReaction1") == ["pubmed:19112161", "pubmed:21451146"]


def test_inference_marking(human: BioPaxDoc, mouse: BioPaxDoc) -> None:
    assert mouse.is_inferred("BiochemicalReaction10")  # computationally inferred
    assert not mouse.is_inferred("BiochemicalReaction1")  # curated in mouse
    assert not human.is_inferred("BiochemicalReaction1")  # "As inferred from mouse": manual


def test_of_lists_a_class_sorted(human: BioPaxDoc) -> None:
    assert human.of("Pathway") == ["Pathway1783"]
    reactions = human.of("BiochemicalReaction")
    assert reactions == sorted(reactions) and len(reactions) == 7


def test_element_order_does_not_matter(human: BioPaxDoc) -> None:
    root = ET.parse(HUMAN).getroot()
    children = list(root)
    for child in children:
        root.remove(child)
    for child in reversed(children):
        root.append(child)
    shuffled = parse_biopax(io.BytesIO(ET.tostring(root)))
    assert shuffled.elements == human.elements


def test_malformed_xml_raises() -> None:
    with pytest.raises(ValueError, match="BioPAX"):
        parse_biopax(io.BytesIO(b"<rdf:RDF><unclosed>"))


def test_zip_members_are_read_from_verified_bytes() -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("Mus_musculus.owl", MOUSE.read_bytes())
        archive.writestr("Homo_sapiens.owl", HUMAN.read_bytes())
        archive.writestr("README.txt", b"not a species")
    data = buffer.getvalue()
    assert species_members(data) == ["Homo_sapiens.owl", "Mus_musculus.owl"]
    doc = parse_biopax(open_member(data, "Mus_musculus.owl"))
    assert doc.stable_id("BiochemicalReaction10") == "R-MMU-68610"
