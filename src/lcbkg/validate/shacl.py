"""SHACL shapes generated from the contracts, and graph validation (ADR 0003).

Structural shapes mirror the Pydantic models (closed shapes, cardinality, datatypes,
enumerations, references). Semantic shapes re-express selected cross-field invariants
so that RDF consumers can check them without Python: curated records need evidence,
inferred records need an inference record (assertions and reaction events), and
species-qualified entities need a taxon.

Not covered by SHACL (Python validation only): prefix registration and local-id
patterns, minted-id checks, premise cycles, duplicate ids, cross-species mappings,
reaction balance, mapping provenance and the other per-record invariants in
``lcbkg.contracts``. ``lcbkg validate --shacl`` runs both layers. Output is Turtle text written
deterministically (no random blank-node labels) so it can be drift-checked in CI.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel
from pyshacl import validate as pyshacl_validate
from rdflib import Graph

from lcbkg.contracts.base import SCHEMA_VERSION
from lcbkg.contracts.introspect import (
    ID_FIELDS,
    curie_fields,
    enum_in,
    is_tuple_field,
    literal_values,
    models_in,
)
from lcbkg.contracts.vocab import (
    EVIDENCE_REQUIRED_STATUSES,
    SPECIES_QUALIFIED_TYPES,
    EpistemicStatus,
)
from lcbkg.store.rdf import LCBKG, RDF_RECORD_TYPES, VOCAB, enum_iri

SHAPES = "urn:lcbkg:shape:0.1:"

#: Required reference targets: (model name, field) -> allowed classes.
REFERENCES: dict[tuple[str, str], tuple[str, ...]] = {
    ("Assertion", "subject_id"): ("Entity", "ReactionEvent"),
    ("Assertion", "object_id"): ("Entity", "ReactionEvent"),
    ("Assertion", "evidence_ids"): ("Evidence",),
    ("ReactionEvent", "evidence_ids"): ("Evidence",),
    ("InferenceRecord", "premise_ids"): ("Assertion", "ReactionEvent"),
    ("Participant", "entity_id"): ("Entity",),
    ("MappingRecord", "subject_id"): ("Entity",),
    ("ModelAssumption", "supporting_assertion_ids"): ("Assertion",),
    ("OntologyRelation", "subject_id"): ("Entity",),
    ("OntologyRelation", "object_id"): ("Entity",),
}

_XSD = {
    ("string", None): "xsd:string",
    ("string", "date"): "xsd:date",
    ("string", "date-time"): "xsd:dateTime",
    ("number", None): "xsd:double",
    ("integer", None): "xsd:integer",
    ("boolean", None): "xsd:boolean",
}


def _iri(value: str) -> str:
    return f"<{value}>"


def _cls(name: str) -> str:
    return _iri(str(LCBKG[name]))


def _shape(name: str) -> str:
    return _iri(f"{SHAPES}{name}Shape")


def _enum_list(members: Any) -> str:
    return "( " + " ".join(_iri(str(enum_iri(m))) for m in members) + " )"


def _non_null(prop: dict[str, Any]) -> dict[str, Any]:
    options = [p for p in prop.get("anyOf", [prop]) if p.get("type") != "null"]
    return options[0] if len(options) == 1 else prop


def _literal_term(value: Any) -> str:
    if isinstance(value, str):
        return f'"{value}"^^xsd:string'
    return str(value)


def _property_lines(model: type[BaseModel], name: str, prop: dict[str, Any]) -> list[str]:
    info = model.model_fields[name]
    annotation = info.annotation
    multi = is_tuple_field(model, name)
    lines = [f"sh:path {_iri(str(LCBKG[name]))}"]
    item = _non_null(prop.get("items", {}) if multi else prop)
    if multi and prop.get("minItems"):
        lines.append(f"sh:minCount {prop['minItems']}")
    elif not multi and info.is_required():
        lines.append("sh:minCount 1")
    if not multi:
        lines.append("sh:maxCount 1")
    nested = models_in(annotation)
    enum_cls = enum_in(annotation)
    literals = literal_values(annotation)
    if nested:
        lines += ["sh:nodeKind sh:BlankNodeOrIRI", f"sh:node {_shape(nested[0].__name__)}"]
    elif enum_cls is not None:
        lines += ["sh:nodeKind sh:IRI", f"sh:in {_enum_list(enum_cls)}"]
    elif literals is not None:
        lines.append("sh:in ( " + " ".join(_literal_term(v) for v in literals) + " )")
    elif name in curie_fields(model):
        lines.append("sh:nodeKind sh:IRI")
        targets = REFERENCES.get((model.__name__, name), ())
        if len(targets) == 1:
            lines.append(f"sh:class {_cls(targets[0])}")
        elif targets:
            alts = " ".join(f"[ sh:class {_cls(t)} ]" for t in targets)
            lines.append(f"sh:or ( {alts} )")
    else:
        datatype = _XSD.get((item.get("type", ""), item.get("format")))
        if datatype:
            lines.append(f"sh:datatype {datatype}")
        for key, shacl in (
            ("minLength", "sh:minLength"),
            ("minimum", "sh:minInclusive"),
            ("exclusiveMinimum", "sh:minExclusive"),
        ):
            if key in item:
                lines.append(f"{shacl} {item[key]}")
        if "pattern" in item:
            escaped = item["pattern"].replace("\\", "\\\\")
            lines.append(f'sh:pattern "{escaped}"')
    return lines


def _all_models() -> list[type[BaseModel]]:
    seen: dict[str, type[BaseModel]] = {}
    stack = list(RDF_RECORD_TYPES.values())
    while stack:
        model = stack.pop()
        if model.__name__ in seen:
            continue
        seen[model.__name__] = model
        for info in model.model_fields.values():
            stack.extend(models_in(info.annotation))
    return [seen[name] for name in sorted(seen)]


def _node_shape(model: type[BaseModel]) -> str:
    id_fields = {ID_FIELDS[k] for k, m in RDF_RECORD_TYPES.items() if m is model}
    props = model.model_json_schema(mode="validation")["properties"]
    blocks = []
    for name in model.model_fields:
        if name in id_fields:
            continue
        body = " ;\n        ".join(_property_lines(model, name, props[name]))
        blocks.append(f"    sh:property [\n        {body}\n    ]")
    head = [
        f"{_shape(model.__name__)} a sh:NodeShape",
        f"    sh:targetClass {_cls(model.__name__)}",
    ]
    if id_fields:
        head.append("    sh:nodeKind sh:IRI")
    head += ["    sh:closed true", "    sh:ignoredProperties ( rdf:type )"]
    return " ;\n".join(head + blocks) + " .\n"


def _epistemic_shapes(model_name: str, status_path: str) -> str:
    """Evidence and inference rules keyed on epistemic status (mirror base.py)."""
    exempt = [s for s in EpistemicStatus if s not in EVIDENCE_REQUIRED_STATUSES]
    inferred = _enum_list([EpistemicStatus.INFERRED])
    inference = _iri(str(LCBKG["inference"]))
    curated = (
        f"{_iri(SHAPES + model_name + 'CuratedNeedsEvidence')} a sh:NodeShape ;\n"
        f"    sh:targetClass {_cls(model_name)} ;\n"
        '    sh:message "observed/imported_curated records require evidence_ids" ;\n'
        f"    sh:or (\n        [ sh:path {status_path} ; sh:in {_enum_list(exempt)} ]\n"
        f"        [ sh:path {_iri(str(LCBKG['evidence_ids']))} ; sh:minCount 1 ]\n    ) .\n"
    )
    inference_rule = (
        f"{_iri(SHAPES + model_name + 'InferredIffInference')} a sh:NodeShape ;\n"
        f"    sh:targetClass {_cls(model_name)} ;\n"
        '    sh:message "inferred records need an inference record; others must not" ;\n'
        "    sh:or (\n"
        f"        [ sh:and ( [ sh:path {status_path} ; sh:in {inferred} ]"
        f" [ sh:path {inference} ; sh:minCount 1 ] ) ]\n"
        f"        [ sh:and ( [ sh:not [ sh:path {status_path} ; sh:in {inferred} ] ]"
        f" [ sh:path {inference} ; sh:maxCount 0 ] ) ]\n"
        "    ) .\n"
    )
    return curated + "\n" + inference_rule


def _semantic_shapes() -> str:
    species = sorted(SPECIES_QUALIFIED_TYPES, key=lambda t: t.value)
    status = _iri(str(LCBKG["epistemic_status"]))
    assertion_status = f"( {_iri(str(LCBKG['qualifiers']))} {status} )"
    epistemic = _epistemic_shapes("Assertion", assertion_status) + "\n"
    epistemic += _epistemic_shapes("ReactionEvent", status)
    taxon = (
        f"{_iri(SHAPES + 'SpeciesQualifiedEntityNeedsTaxon')} a sh:NodeShape ;\n"
        f"    sh:targetClass {_cls('Entity')} ;\n"
        '    sh:message "species-qualified entity types require taxon_id" ;\n'
        f"    sh:or (\n        [ sh:path {_iri(str(LCBKG['taxon_id']))} ; sh:minCount 1 ]\n"
        f"        [ sh:not [ sh:path {_iri(str(LCBKG['entity_type']))} ;"
        f" sh:in {_enum_list(species)} ] ]\n    ) .\n"
    )
    return epistemic + "\n" + taxon


def shapes_turtle() -> str:
    """Generate the complete SHACL shapes graph as deterministic Turtle."""
    header = [
        f"# LCB-KG SHACL shapes for schema {SCHEMA_VERSION}.",
        "# Generated by `lcbkg schema export` from src/lcbkg/contracts. Do not edit.",
        "@prefix sh: <http://www.w3.org/ns/shacl#> .",
        "@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .",
        "@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .",
        "",
        f"# Vocabulary namespace: {VOCAB}",
        "",
    ]
    shapes = [_node_shape(m) for m in _all_models()]
    return "\n".join(header) + "\n".join(shapes) + "\n" + _semantic_shapes()


def shacl_validate(data: Graph, shapes: Graph | None = None) -> tuple[bool, str]:
    """Validate an RDF graph; return ``(conforms, report_text)``."""
    if shapes is None:
        shapes = Graph().parse(data=shapes_turtle(), format="turtle")
    conforms, _, text = pyshacl_validate(data, shacl_graph=shapes, inference="none")
    return bool(conforms), str(text)


__all__ = ["REFERENCES", "shacl_validate", "shapes_turtle"]
