"""Rhea catalysis links (``rhea2uniprot_sprot.tsv``) to assertions (S2-03a, ADR 0012).

Each row states that a UniProtKB/Swiss-Prot entry catalyses a Rhea reaction, keyed by the
directional reaction id (``RHEA_ID``) with its master (``MASTER_ID``). Rules:

* The stated master must agree with ``rhea-directions.tsv``; otherwise the row is
  quarantined (``master_mismatch``; an id absent from that file: ``unknown_reaction_id``).
* Rows for masters that were not imported as events (preliminary, obsolete, quarantined)
  are filtered (``reaction_not_imported``); rows whose accession does not resolve in the
  loaded UniProt datasets are filtered (``protein_not_in_store``). All species occur in
  the file; only loaded proteins are used, and no cross-species transfer is made.
* One assertion per distinct (primary accession, master): the protein is **capable of**
  the reaction (predicate looked up by label). This states a capability, not that the
  reaction occurs in a given cell; the context carries only the protein's taxon. The
  per-direction values are kept as the evidence annotation ``DIRECTION``, and the accessions
  as cited (``cited_accessions``) when any differs from the primary. An obsolete or
  ambiguous accession quarantines the row (``unresolved_identifier``).

Accounting: input rows = collapsed (rows merged into an assertion) + filtered + quarantined.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass

from lcbkg.contracts import Assertion, Evidence
from lcbkg.contracts.assertion import Context, Qualifiers
from lcbkg.contracts.base import SCHEMA_VERSION, SourceRecordRef
from lcbkg.contracts.evidence import SourceAnnotation
from lcbkg.contracts.predicate import PredicateRegistry
from lcbkg.contracts.vocab import EpistemicStatus, ExtractionMethod, ReviewStatus
from lcbkg.normalize.ids import with_minted_id
from lcbkg.sources.rhea import RheaResult, RheaSnapshot
from lcbkg.sources.signor_entities import Identity
from lcbkg.validate.dataset import Quarantined

DIRECTIONS_HEADER = ["RHEA_ID_MASTER", "RHEA_ID_LR", "RHEA_ID_RL", "RHEA_ID_BI"]
CATALYSIS_HEADER = ["RHEA_ID", "DIRECTION", "MASTER_ID", "ID"]
_PLACEHOLDER = "0" * 32


@dataclass(frozen=True)
class _Row:
    line_no: int
    rhea_id: str
    direction: str
    master: str
    accession: str


def _table(text: str, header: list[str], name: str) -> list[tuple[int, list[str]]]:
    lines = text.splitlines()
    if not lines or lines[0].split("\t") != header:
        raise ValueError(f"{name}: unexpected header {lines[0] if lines else ''!r}")
    rows = []
    for line_no, line in enumerate(lines[1:], start=2):
        fields = line.split("\t")
        if len(fields) != len(header):
            raise ValueError(f"{name}:{line_no}: expected {len(header)} fields")
        rows.append((line_no, fields))
    return rows


def master_of(directions_text: str, name: str = "rhea-directions") -> dict[str, str]:
    """Map every master, directional and bidirectional id to its master id."""
    out: dict[str, str] = {}
    for _, fields in _table(directions_text, DIRECTIONS_HEADER, name):
        for rid in fields:
            out[rid] = fields[0]
    return out


def _quarantine(row: _Row, file_name: str, code: str, message: str) -> Quarantined:
    return Quarantined(
        record_type="assertion",
        location=f"{file_name}:{row.line_no}",
        reason_codes=(code,),
        messages=(f"RHEA:{row.rhea_id} {row.accession}: {message}",),
    )


def add_catalysis(
    result: RheaResult,
    directions_text: str,
    catalysis_text: str,
    directions: RheaSnapshot,
    catalysis: RheaSnapshot,
    *,
    proteins: Identity,
    predicates: PredicateRegistry,
) -> None:
    """Append catalysis assertions, evidence, quarantine and ``coverage['catalysis']``.

    Raises:
        ValueError: if either table has an unexpected header or row width.
    """
    masters = master_of(directions_text, directions.config.file_name)
    file_name = catalysis.config.file_name
    rows = [_Row(n, *f) for n, f in _table(catalysis_text, CATALYSIS_HEADER, file_name)]
    imported = {e.event_id for e in result.events}
    counts: Counter[str] = Counter(input=len(rows))
    groups: dict[tuple[str, str], list[_Row]] = defaultdict(list)
    taxa: dict[str, str | None] = {}
    for row in rows:
        stated = masters.get(row.rhea_id)
        if stated is None:
            result.quarantine.append(
                _quarantine(row, file_name, "unknown_reaction_id", "not in rhea-directions")
            )
            counts["quarantined"] += 1
        elif stated != row.master:
            message = f"MASTER_ID {row.master} but rhea-directions gives {stated}"
            result.quarantine.append(_quarantine(row, file_name, "master_mismatch", message))
            counts["quarantined"] += 1
        elif f"rhea:{row.master}" not in imported:
            counts["filtered_reaction_not_imported"] += 1
        elif (found := proteins.resolve(f"uniprot:{row.accession}")).entity is None:
            if found.how == "unresolved":
                counts["filtered_protein_not_in_store"] += 1
            else:  # obsolete or ambiguous: an identity problem, not an absent protein
                message = f"uniprot:{row.accession} is {found.how}"
                result.quarantine.append(
                    _quarantine(row, file_name, "unresolved_identifier", message)
                )
                counts["quarantined"] += 1
        else:
            subject = found.entity.entity_id
            taxa[subject] = found.entity.taxon_id
            groups[(subject, row.master)].append(row)
            counts["collapsed"] += 1
    predicate = predicates.by_label("capable of").predicate_id
    for (subject, master), members in sorted(groups.items()):
        members.sort(key=lambda r: r.line_no)
        evidence = _evidence(catalysis, subject, master, members)
        result.evidence.append(evidence)
        assertion = Assertion(
            schema_version=SCHEMA_VERSION,
            assertion_id=f"lcbkg:a-{_PLACEHOLDER}",
            subject_id=subject,
            predicate_id=predicate,
            object_id=f"rhea:{master}",
            context=Context(taxon_id=taxa[subject]),
            qualifiers=Qualifiers(epistemic_status=EpistemicStatus.IMPORTED_CURATED),
            evidence_ids=(evidence.evidence_id,),
        )
        result.assertions.append(with_minted_id(assertion))
    result.assertions.sort(key=lambda a: a.assertion_id)
    result.evidence.sort(key=lambda e: e.evidence_id)
    result.quarantine.sort(key=lambda q: (q.record_type, q.location))
    result.coverage["catalysis"] = {
        "input": counts["input"],
        "collapsed": counts["collapsed"],
        "assertions": len(groups),
        "filtered_protein_not_in_store": counts["filtered_protein_not_in_store"],
        "filtered_reaction_not_imported": counts["filtered_reaction_not_imported"],
        "quarantined": counts["quarantined"],
    }


def _annotations(accession: str, directions: str, rows: list[_Row]) -> tuple[SourceAnnotation, ...]:
    """``DIRECTION`` as stated, plus the cited accessions when any differs from the primary."""
    notes = [SourceAnnotation(name="DIRECTION", value=directions)]
    cited = sorted({r.accession for r in rows})
    if cited != [accession]:
        notes.insert(0, SourceAnnotation(name="cited_accessions", value=",".join(cited)))
    return tuple(notes)


def _evidence(snapshot: RheaSnapshot, subject: str, master: str, rows: list[_Row]) -> Evidence:
    accession = subject.partition(":")[2]
    directions = ",".join(sorted({r.direction for r in rows}))
    record = Evidence(
        schema_version=SCHEMA_VERSION,
        evidence_id=f"lcbkg:e-{_PLACEHOLDER}",
        source=SourceRecordRef(
            source_name=snapshot.config.resource,
            source_version=snapshot.config.release,
            record_id=f"RHEA:{master}|{accession}",
            raw_record_pointer=f"{snapshot.config.file_name}:{rows[0].line_no}",
        ),
        retrieval_date=snapshot.manifest.retrieval_timestamp.date(),
        extraction_method=ExtractionMethod.DATABASE_IMPORT,
        review_status=ReviewStatus.SOURCE_CURATED,
        license_id=snapshot.config.license_id,
        source_annotations=_annotations(accession, directions, rows),
    )
    return with_minted_id(record)
