"""Compatibility of saved run journals with annotation ownership."""

from tests.test_state_authority import make_job
from yt_downloader import run_state


def test_legacy_run_state_defaults_to_its_own_annotation_owner(tmp_path):
    job = make_job(tmp_path)
    payload = run_state.serialize_download_job(job)
    payload.pop("annotation_source_owner")
    assert run_state.deserialize_download_job(payload).annotation_source_owner is None
