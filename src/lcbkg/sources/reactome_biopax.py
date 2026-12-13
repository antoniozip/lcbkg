"""Streaming reader for Reactome BioPAX level 3 species files (S2-04a, ADR 0013).

Reactome publishes one RDF/XML file per species inside ``biopax.zip``. Elements refer to
each other by ``rdf:resource="#ID"``, often forward, so a single streaming pass
(:func:`xml.etree.ElementTree.iterparse`) builds a compact index ``{rdf:ID: Element}`` of
(class, properties) tuples. Resolution happens afterwards. No RDF graph is built: rdflib
needed ~17x the file size for Rhea, which would not scale to the 318 MB human file.

Only top-level ``rdf:ID`` elements are indexed. A property value is the referenced id
(without ``#``) for resources and the stripped text otherwise. Reads come from the verified
zip bytes (:func:`open_member`), never from an extracted copy.
"""

from __future__ import annotations

import io
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass
from typing import IO

BP = "{http://www.biopax.org/release/biopax-level3.owl#}"
RDF = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}"
INFERRED_MARK = "computationally inferred from an event that has been demonstrated"
_DB = {"taxon": "NCBI Taxonomy", "go": "GENE ONTOLOGY", "mod": "MOD", "reactome": "Reactome"}


@dataclass(frozen=True)
class Element:
    """One BioPAX element: its class and ordered (property, value) pairs."""

    tag: str
    props: tuple[tuple[str, str], ...]

    def all(self, prop: str) -> list[str]:
        """Every value of ``prop`` in document order."""
        return [v for p, v in self.props if p == prop]

    def first(self, prop: str) -> str | None:
        """The first value of ``prop``, if any."""
        found = self.all(prop)
        return found[0] if found else None


class BioPaxDoc:
    """Index of one species file with the typed lookups the adapter needs."""

    def __init__(self, elements: dict[str, Element]) -> None:
        self.elements = elements

    def get(self, rid: str) -> Element | None:
        """The element with ``rdf:ID`` ``rid``, if present."""
        return self.elements.get(rid)

    def of(self, tag: str) -> list[str]:
        """Sorted ids of every element of BioPAX class ``tag``."""
        return sorted(rid for rid, el in self.elements.items() if el.tag == tag)

    def _unification(self, rid: str, db: str) -> list[str]:
        el = self.elements.get(rid)
        if el is None:
            return []
        out = []
        for ref in el.all("xref"):
            x = self.elements.get(ref)
            if x is not None and x.tag == "UnificationXref" and x.first("db") == db:
                out.extend(x.all("id"))
        return out

    def xrefs(self, rid: str, db: str) -> list[str]:
        """Ids of the element's unification xrefs from database ``db`` (as stated)."""
        return self._unification(rid, db)

    def stable_id(self, rid: str) -> str | None:
        """The Reactome stable id (``R-XXX-n``), without version."""
        ids = self._unification(rid, _DB["reactome"])
        return ids[0] if ids else None

    def taxon(self, rid: str) -> str | None:
        """``NCBITaxon:<n>`` of the element's organism, or of its entity reference's."""
        el = self.elements.get(rid)
        if el is None:
            return None
        sources = el.all("organism")
        for ref in el.all("entityReference"):
            ref_el = self.elements.get(ref)
            if ref_el is not None:
                sources += ref_el.all("organism")
        taxa = sorted({t for s in sources for t in self._unification(s, _DB["taxon"])})
        return f"NCBITaxon:{taxa[0]}" if len(taxa) == 1 else None

    def compartment(self, rid: str) -> str | None:
        """GO cellular component id of the element's ``cellularLocation``."""
        el = self.elements.get(rid)
        location = el.first("cellularLocation") if el is not None else None
        ids = self._unification(location, _DB["go"]) if location else []
        return ids[0] if ids else None

    def modifications(self, rid: str) -> list[str]:
        """Sorted PSI-MOD ids of the element's modification features."""
        el = self.elements.get(rid)
        mods: set[str] = set()
        for feature in el.all("feature") if el is not None else []:
            f = self.elements.get(feature)
            if f is not None and f.tag == "ModificationFeature":
                for vocab in f.all("modificationType"):
                    mods.update(self._unification(vocab, _DB["mod"]))
        return sorted(mods)

    def comments(self, rid: str) -> list[str]:
        """The element's ``comment`` values."""
        el = self.elements.get(rid)
        return el.all("comment") if el is not None else []

    def is_inferred(self, rid: str) -> bool:
        """True if Reactome states the event was computationally inferred."""
        return any(INFERRED_MARK in c for c in self.comments(rid))

    def publications(self, rid: str) -> list[str]:
        """Sorted ``pubmed:<n>`` of the element's PubMed publication xrefs."""
        el = self.elements.get(rid)
        out: set[str] = set()
        for ref in el.all("xref") if el is not None else []:
            x = self.elements.get(ref)
            if x is not None and x.tag == "PublicationXref" and x.first("db") == "Pubmed":
                out.update(f"pubmed:{i}" for i in x.all("id") if i.isdigit())
        return sorted(out)


def parse_biopax(stream: IO[bytes]) -> BioPaxDoc:
    """Index a BioPAX RDF/XML stream (one pass, bounded to the index itself).

    Raises:
        ValueError: if the stream is not well-formed XML.
    """
    elements: dict[str, Element] = {}
    depth = 0
    try:
        for event, el in ET.iterparse(stream, events=("start", "end")):
            if event == "start":
                depth += 1
                continue
            depth -= 1
            if depth != 1:  # only children of rdf:RDF are top-level elements
                continue
            rid = el.get(RDF + "ID")
            if rid and el.tag.startswith(BP):
                props = tuple(
                    (
                        c.tag.removeprefix(BP),
                        (c.get(RDF + "resource") or "").removeprefix("#") or (c.text or "").strip(),
                    )
                    for c in el
                )
                elements[rid] = Element(el.tag.removeprefix(BP), props)
            el.clear()
    except ET.ParseError as exc:
        raise ValueError(f"BioPAX file is not well-formed XML: {exc}") from exc
    return BioPaxDoc(elements)


def species_members(zip_bytes: bytes) -> list[str]:
    """Sorted names of the species ``.owl`` files in a Reactome BioPAX zip."""
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as archive:
        return sorted(n for n in archive.namelist() if n.endswith(".owl"))


def open_member(zip_bytes: bytes, name: str) -> IO[bytes]:
    """A binary stream of one member of the (already verified) zip bytes."""
    archive = zipfile.ZipFile(io.BytesIO(zip_bytes))
    return archive.open(name)
