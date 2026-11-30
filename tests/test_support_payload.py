from __future__ import annotations

import time

import pytest

from yt_downloader.qt_quick.support import QtSupportSession
from yt_downloader.support_diagnostics import FailureContext
from yt_downloader.support_payload import feedback_payload, review_payload
from yt_downloader.support_transport import SubmissionError


def test_validation_report_keeps_paths_and_source_out_of_diagnostics(tmp_path):
    import shutil

    from tests.worker_fixtures import _worker_test_job
    from yt_downloader.download_error_presentation import technical_download_error
    from yt_downloader.download_service import validate_output_artifact
    from yt_downloader.failure_diagnostics import capture_failure
    from yt_downloader.models import OutputType
    from yt_downloader.support_diagnostics import failure_context

    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        pytest.skip("FFprobe is required for the real validation error")
    folder = tmp_path / "Projects VioletFolder"
    folder.mkdir()
    media = folder / "SensitiveTitle.mp4"
    media.write_bytes(b"incomplete media")
    job = _worker_test_job(folder, url="https://www.youtube.com/watch?v=vftestA0bC1")
    job.single_video_only = True
    with pytest.raises(RuntimeError) as raised:
        validate_output_artifact(media, OutputType.MP4, ffprobe)
    job.failure_diagnostic = capture_failure(raised.value, stage="validation")
    job.activity_lines = [
        technical_download_error(raised.value),
        r"WARNING: cannot open \\PrivateShare\Customer Name\SensitiveTitle.mp4",
        "ERROR: another item vftestB0bC2 was unavailable",
    ]
    context = failure_context(job, str(raised.value))
    for folder_on in (False, True):
        for url_on in (False, True):
            payload = feedback_payload(
                reason="Download problem",
                message="Please investigate",
                context=context,
                include_diagnostics=True,
                include_output_folder=folder_on,
                include_video_url=url_on,
            )
            assert ("VioletFolder" in payload["diagnostics"]) is folder_on
            assert all(
                marker not in payload["diagnostics"]
                for marker in (
                    "PrivateShare",
                    "Customer Name",
                    "SensitiveTitle",
                    "vftestB0bC2",
                    "vftestA0bC1",
                )
            )
            assert "validation" in payload["diagnostics"]
            assert bool(payload["video_url"]) is url_on


def test_explicit_feedback_consent_controls_private_diagnostics_and_url():
    context = FailureContext(
        "bounded diagnostic", "https://www.youtube.com/watch?v=8mv2Gonsdog&list=private"
    )
    ordinary = feedback_payload(reason="Other", message="  Hello  ", context=context)
    assert ordinary["message"] == "Hello"
    assert ordinary["diagnostics"] == ordinary["video_url"] == ""
    included = feedback_payload(
        reason="Download problem",
        message="Report",
        include_diagnostics=True,
        include_video_url=True,
        context=context,
    )
    assert included["diagnostics"] == "bounded diagnostic"
    assert included["video_url"] == "https://www.youtube.com/watch?v=8mv2Gonsdog"


def test_support_payload_rejects_invalid_input_before_delivery():
    with pytest.raises(ValueError, match="select a reason"):
        feedback_payload(reason="Other private text", message="Report")
    with pytest.raises(ValueError, match="enter a message"):
        feedback_payload(reason="Other", message="  ")
    with pytest.raises(ValueError, match="reply email"):
        feedback_payload(reason="Other", message="Report", reply=True, email="broken")
    with pytest.raises(ValueError, match="rating"):
        review_payload(stars=0, comment="")
    with pytest.raises(ValueError, match="display name"):
        review_payload(stars=5, comment="", display_name="x" * 81)
    public = review_payload(stars=5, comment="Thanks", display_name="")
    assert public["publication_consent"] is True
    assert public["display_name"] == "Anonymous"


def test_qt_support_preserves_input_identity_and_requires_explicit_submission(tmp_path):
    class Transport:
        def __init__(self):
            self.calls = []

        def submit(self, kind, payload, request_id):
            self.calls.append((kind, payload, request_id))
            if len(self.calls) == 1:
                raise SubmissionError("Injected failure")
            return request_id

    transport = Transport()
    owner = QtSupportSession(tmp_path, transport=transport)
    assert owner.open("feedback")
    assert not owner.submit({"reason": "Other", "message": ""})
    assert transport.calls == []
    assert owner.submit({"reason": "Other", "message": "Report"})
    assert owner.busy
    assert not owner.close()
    deadline = time.monotonic() + 2
    while not owner.poll() and time.monotonic() < deadline:
        time.sleep(0.005)
    assert not owner.busy and not owner.sent
    assert owner.submit({"reason": "Other", "message": "Report"})
    deadline = time.monotonic() + 2
    while not owner.poll() and time.monotonic() < deadline:
        time.sleep(0.005)
    assert owner.sent
    assert len(transport.calls) == 2
    assert transport.calls[0][2] == transport.calls[1][2]
    assert not owner.submit({"reason": "Other", "message": "Report"})
    assert owner.close()
