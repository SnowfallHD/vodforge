import json
from pathlib import Path

from yt_downloader.history import load_history, save_history, upsert_history
from yt_downloader.models import (
    DownloadJob,
    ExportMode,
    ManualExportSettings,
    Mp3ExportSettings,
    OutputType,
)
from yt_downloader.run_identity import annotate_job_metadata
from yt_downloader.support_diagnostics import failure_context
from yt_downloader.support_payload import feedback_payload
from yt_downloader.telemetry_features import measured_dimensions
from yt_downloader.worker_events import (
    history_record_event,
    job_info_event,
    job_log_event,
)


def _job(tmp_path: Path) -> DownloadJob:
    return DownloadJob(
        url="https://example.test/watch?v=fixture",
        output_dir=tmp_path,
        output_type=OutputType.MP4,
        quality_label="1080p Full HD",
        export_mode=ExportMode.AUTO_CBR,
        manual_settings=ManualExportSettings(),
        mp3_settings=Mp3ExportSettings(),
        single_video_only=True,
        use_nvenc=False,
        embed_thumbnail=False,
        write_thumbnail=False,
        embed_metadata=False,
        write_info_json=False,
        tags=[],
    )


def test_job_event_constructors_preserve_fifo_wire_shape(tmp_path: Path):
    job = _job(tmp_path)
    info = {"id": "fixture", "title": "Fixture"}
    annotated = annotate_job_metadata(job, info)

    assert job_log_event(job, "started") == (
        "job_log",
        {"job": job, "line": "started"},
    )
    assert job_info_event("job_metadata", job, info) == (
        "job_metadata",
        {"job": job, "info": annotated},
    )
    assert history_record_event(job, info, str(tmp_path)) == (
        "history_record",
        {"job": job, "info": annotated, "output_dir": str(tmp_path)},
    )


def test_only_the_private_library_receives_the_locally_verified_digest(tmp_path):
    job = _job(tmp_path)
    key = "vodforge_output_integrity"
    proof = {"bytes": 350, "sha256": "b" * 64}
    provider = {
        "id": "fixture",
        "title": "Fixture",
        key: {"bytes": 350, "sha256": "a" * 64},
    }
    assert key not in job_info_event("job_metadata", job, provider)[1]["info"]
    assert key not in history_record_event(job, provider, str(tmp_path))[1]["info"]
    record = history_record_event(job, provider, str(tmp_path), integrity=proof)[1][
        "info"
    ]
    library = tmp_path / "history.json"
    save_history(library, upsert_history([], record, tmp_path))
    assert load_history(library)[0][key] == proof
    job.preview_info = record
    context = failure_context(job, "File changed during validation")
    for consent in (True, False):
        report = feedback_payload(
            reason="Download problem",
            message="Fixture",
            include_diagnostics=consent,
            context=context,
        )
        assert proof["sha256"] not in json.dumps(report)
    assert proof["sha256"] not in json.dumps(measured_dimensions({key: proof}))
