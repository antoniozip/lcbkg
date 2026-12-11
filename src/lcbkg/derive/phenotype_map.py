"""SIGNOR phenotype -> GO process mapping table (S2-02f, ADR 0011 decision 2).

The table (``ontologies/mappings/signor_phenotype_go.tsv``) has one row per SIGNOR
phenotype. Rows were drafted by an agent and are unreviewed (ADR 0011 decision 6). The
loader checks every row against the loaded datasets and fails loudly on any mismatch; it
never repairs a row:

* the header is exact; ``signor_id`` is unique and names a phenotype entity of the SIGNOR
  dataset (as ``signor:<id>``);
* ``relation`` is one of exact/close/broad/narrow/none; ``none`` has no GO term, the other
  relations require one;
* a GO term exists in the GO dataset, is not obsolete, is a ``biological_process``, and
  ``go_label`` equals its label exactly (a drifted GO release is caught, not tolerated);
* ``evidence`` tokens come from a fixed vocabulary; an ``exact`` row must include
  ``agent_judgement`` and a non-empty ``note`` (a name match alone never makes a row
  exact, AGENTS.md 2); at most one ``exact`` row per GO term.
"""

from __future__ import annotations

import csv
import hashlib
import io
from dataclasses import dataclass
from pathlib import Path

from lcbkg.contracts import Entity
from lcbkg.contracts.vocab import EntityType
from lcbkg.validate.dataset import Dataset

COLUMNS = ("signor_id", "signor_name", "relation", "go_id", "go_label", "evidence", "note")
RELATIONS = frozenset({"exact", "close", "broad", "narrow", "none"})
EVIDENCE = frozenset({"name_label", "name_exact_synonym", "definition", "agent_judgement"})


class PhenotypeMapError(ValueError):
    """The mapping table is malformed or disagrees with the loaded datasets."""


@dataclass(frozen=True)
class MapRow:
    """One checked table row."""

    signor_id: str
    signor_name: str
    relation: str
    go_id: str | None
    go_label: str | None
    evidence: tuple[str, ...]
    note: str
    line_no: int

    @property
    def subject(self) -> str:
        """CURIE of the SIGNOR phenotype entity."""
        return f"signor:{self.signor_id}"


@dataclass(frozen=True)
class PhenotypeMap:
    """Checked table rows and the SHA-256 of the table bytes."""

    rows: tuple[MapRow, ...]
    sha256: str

    def exact_targets(self) -> dict[str, str]:
        """SIGNOR phenotype CURIE -> GO id, for ``exact`` rows only."""
        return {r.subject: r.go_id for r in self.rows if r.relation == "exact" and r.go_id}


def _entities(dataset: Dataset) -> dict[str, Entity]:
    return {e.entity_id: e for e in dataset.of("entity") if isinstance(e, Entity)}


def _check_row(
    row: MapRow, phenotypes: dict[str, str | None], go: dict[str, Entity], where: str
) -> None:
    if row.subject not in phenotypes:
        raise PhenotypeMapError(f"{where}: {row.signor_id} is not a SIGNOR phenotype entity")
    if row.signor_name != phenotypes[row.subject]:
        raise PhenotypeMapError(
            f"{where}: signor_name {row.signor_name!r} differs from the SIGNOR label "
            f"{phenotypes[row.subject]!r}"
        )
    if row.relation not in RELATIONS:
        raise PhenotypeMapError(f"{where}: unknown relation {row.relation!r}")
    unknown = set(row.evidence) - EVIDENCE
    if unknown or not row.evidence:
        raise PhenotypeMapError(f"{where}: unknown or missing evidence {sorted(unknown)}")
    if row.relation == "none":
        if row.go_id or row.go_label:
            raise PhenotypeMapError(f"{where}: a 'none' row must not name a GO term")
        return
    if not row.go_id:
        raise PhenotypeMapError(f"{where}: relation {row.relation!r} requires a go_id")
    term = go.get(row.go_id)
    if term is None:
        raise PhenotypeMapError(f"{where}: {row.go_id} is not in the GO dataset")
    if term.obsolete:
        raise PhenotypeMapError(f"{where}: {row.go_id} is obsolete")
    if term.entity_type is not EntityType.BIOLOGICAL_PROCESS:
        raise PhenotypeMapError(f"{where}: {row.go_id} is not a biological_process")
    if row.go_label != term.label:
        raise PhenotypeMapError(
            f"{where}: go_label {row.go_label!r} differs from the GO label {term.label!r}"
        )
    if row.relation == "exact":
        if "agent_judgement" not in row.evidence:
            raise PhenotypeMapError(f"{where}: an exact row needs agent_judgement evidence")
        if not row.note:
            raise PhenotypeMapError(f"{where}: an exact row needs a note")


def load_phenotype_map(path: Path, signor: Dataset, go: Dataset) -> PhenotypeMap:
    """Read and check the mapping table against the SIGNOR and GO datasets.

    Raises:
        PhenotypeMapError: on any malformed row or mismatch with the datasets.
    """
    data = path.read_bytes()
    reader = csv.reader(io.StringIO(data.decode("utf-8"), newline=""), delimiter="\t")
    header = next(reader, None)
    if header is None or tuple(header) != COLUMNS:
        raise PhenotypeMapError(f"{path.name}: unexpected header {header!r}")
    phenotypes = {
        e.entity_id: e.label
        for e in _entities(signor).values()
        if e.entity_type is EntityType.PHENOTYPE
    }
    go_terms = _entities(go)
    rows: list[MapRow] = []
    seen: set[str] = set()
    exact_go: set[str] = set()
    for fields in reader:
        where = f"{path.name}:{reader.line_num}"
        if len(fields) != len(COLUMNS):
            raise PhenotypeMapError(f"{where}: expected {len(COLUMNS)} fields, got {len(fields)}")
        sid, name, relation, go_id, go_label, evidence, note = fields
        row = MapRow(
            signor_id=sid,
            signor_name=name,
            relation=relation,
            go_id=go_id or None,
            go_label=go_label or None,
            evidence=tuple(t for t in evidence.split(";") if t),
            note=note,
            line_no=reader.line_num,
        )
        if sid in seen:
            raise PhenotypeMapError(f"{where}: repeated signor_id {sid}")
        seen.add(sid)
        _check_row(row, phenotypes, go_terms, where)
        if row.relation == "exact" and row.go_id:
            if row.go_id in exact_go:
                raise PhenotypeMapError(f"{where}: second exact row for {row.go_id}")
            exact_go.add(row.go_id)
        rows.append(row)
    return PhenotypeMap(tuple(rows), hashlib.sha256(data).hexdigest())
