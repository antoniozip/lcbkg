"""Extract the pinned Bioregistry prefix subset used by LCB-KG (ADR 0002).

Run (network, one-off; not part of tests):
    uvx --from 'bioregistry==0.16.1' python scripts/extract_prefixes.py

Writes ontologies/prefixes/bioregistry_subset.json and its SourceManifest line
ontologies/prefixes/manifest.jsonl. Add prefixes to PREFIXES and re-run to extend.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import importlib.metadata
import json
from pathlib import Path

import bioregistry

PREFIXES = sorted(
    [
        "bfo",
        "bto",
        "chebi",
        "cl",
        "complexportal",
        "doi",
        "eccode",
        "eco",
        "ensembl",
        "go",
        "hgnc",
        "hp",
        "iuphar.ligand",
        "mgi",
        "mirbase",
        "mod",
        "mondo",
        "ncbibook",
        "ncbigene",
        "ncbitaxon",
        "obi",
        "pmc",
        "pr",
        "pubchem.compound",
        "pubmed",
        "reactome",
        "rgd",
        "rhea",
        "rnacentral",
        "ro",
        "signor",
        "uberon",
        "uniprot",
        "uniprot.isoform",
    ]
)
OUT = Path(__file__).resolve().parents[1] / "ontologies" / "prefixes"


def main() -> None:
    version = importlib.metadata.version("bioregistry")
    rows = []
    for key in PREFIXES:
        resource = bioregistry.get_resource(key)
        if resource is None:
            raise SystemExit(f"unknown Bioregistry prefix: {key}")
        rows.append(
            {
                "bioregistry_prefix": key,
                "prefix": resource.get_preferred_prefix() or resource.prefix,
                "name": resource.get_name(),
                "uri_prefix": resource.get_uri_prefix(),
                "pattern": resource.get_pattern(),
                "synonyms": sorted(resource.get_synonyms()),
                "license": bioregistry.get_license(key),
            }
        )
    data = {"bioregistry_version": version, "prefixes": rows}
    target = OUT / "bioregistry_subset.json"
    payload = json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    target.write_text(payload, encoding="utf-8")
    raw = payload.encode("utf-8")
    manifest = {
        "schema_version": "0.1.0",
        "resource": "Bioregistry",
        "release": version,
        "snapshot_id": f"bioregistry-{version}",
        "retrieval_timestamp": dt.datetime.now(dt.UTC).replace(microsecond=0).isoformat(),
        "urls": [
            f"https://pypi.org/project/bioregistry/{version}/",
            "https://github.com/biopragmatics/bioregistry",
        ],
        "files": [
            {
                "path": target.name,
                "sha256": hashlib.sha256(raw).hexdigest(),
                "size_bytes": len(raw),
            }
        ],
        "license": {
            "license_id": "CC0-1.0",
            "terms_url": "https://github.com/biopragmatics/bioregistry/blob/main/LICENSE",
            "redistribution": "permitted",
            "notes": "Registry metadata only. Per-prefix licenses refer to the resources, "
            "not to this extract.",
        },
        "adapter_version": "extract_prefixes/0.1.0",
        "citation": "Hoyt CT et al. Unifying the identification of biomedical entities with "
        "the Bioregistry. Sci Data. 2022.",
        "limitations": [
            "Subset of prefixes listed in scripts/extract_prefixes.py.",
            "URI prefixes are Bioregistry's default provider choice for this version.",
        ],
    }
    (OUT / "manifest.jsonl").write_text(
        json.dumps(manifest, sort_keys=True) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
