"""Pinned content hash of the synthetic v0.1 fixture build (gate G2 regression).

If this fails, the canonical form, the fixtures or the validation outcome changed.
That may be intended: confirm the change is deliberate, then update the pinned value
and record the reason in the commit message. Never update it to silence a failure.
"""

from __future__ import annotations

from pathlib import Path

from lcbkg.contracts.build import BuildConfig
from lcbkg.store.build import build

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "synthetic_v0_1"
# Updated in S2-01b: entities gained "obsolete": false and the (empty) ontology_relations.jsonl
# record file was added; all other record files are byte-identical to the previous pin.
PINNED_CONTENT_HASH = "6a7ad692f315552f775787b95510035109e436641d58877efde13513a9139026"


def test_synthetic_fixture_content_hash_is_pinned(tmp_path: Path) -> None:
    manifest = build(BuildConfig(input=str(FIXTURES), shacl=False), tmp_path / "store")
    assert manifest.content_hash == PINNED_CONTENT_HASH
