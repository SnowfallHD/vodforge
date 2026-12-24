"""Qt startup retains damaged ledgers and blocks new durable work."""

import pytest

from tests.worker_fixtures import _worker_test_job
from yt_downloader.history import pending_history_path, save_history
from yt_downloader.qt_quick import runtime as module
from yt_downloader.run_state import RunStateError


@pytest.mark.parametrize(
    "cause", ["invalid_record", "journal_write_failed", "missing_retry_url"]
)
def test_admission_guidance_uses_failure_owner_without_private_error_text(cause):
    from yt_downloader.run_state import run_admission_failure_message

    error = RunStateError("PRIVATE /secret/path https://private.example", cause=cause)
    ledger = run_admission_failure_message(error, history_recovery_required=True)
    assert "Restore compatible Library data" in ledger
    ordinary = run_admission_failure_message(error)
    assert "Restore compatible" not in ordinary
    assert ("valid web link" in ordinary) == (cause == "missing_retry_url")
    assert ("disk space" in ordinary) == (cause != "missing_retry_url")
    for message in (ledger, ordinary):
        assert "PRIVATE" not in message
        assert "/secret/path" not in message
        assert "https://" not in message


@pytest.mark.parametrize(
    "document,raw",
    [
        ("main", b'{"schema_version":1,"items":{"PRIVATE":1}}'),
        ("main", b'{"schema_version":999,"items":[]}'),
        ("pending", b'{"PRIVATE":'),
    ],
)
def test_bridge_damaged_ledger_admission_reports_compatible_restoration(
    tmp_path, monkeypatch, document, raw
):
    from tests.test_qt_scene_port import qt_app
    from yt_downloader.qt_quick import main as qt_main

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    (tmp_path / "Downloads").mkdir()
    path = tmp_path / "history.json"
    damaged = path if document == "main" else pending_history_path(path)
    damaged.write_bytes(raw)
    before = damaged.stat().st_mtime_ns
    monkeypatch.setattr(module, "history_file_path", lambda: path)
    monkeypatch.setattr(module, "run_state_file_path", lambda: tmp_path / "active.json")
    qt_app()
    bridge = qt_main.Bridge(None)
    try:
        assert not bridge.submit("https://example.com/video", "MP4")
        assert "Restore compatible Library data" in bridge.status
        assert "disk space" not in bridge.status
        assert "PRIVATE" not in bridge.status
        assert bridge._runtime.worker is None
        assert damaged.read_bytes() == raw
        assert damaged.stat().st_mtime_ns == before
    finally:
        bridge.close()


@pytest.mark.parametrize(
    "document,raw",
    [
        ("main", b'{"schema_version":1,"items":{"PRIVATE":1}}'),
        ("main", b'{"schema_version":999,"items":[]}'),
        ("pending", b'{"PRIVATE":'),
    ],
)
def test_damaged_history_keeps_runtime_available_but_refuses_new_work(
    tmp_path, monkeypatch, document, raw
):
    path = tmp_path / "history.json"
    damaged = path if document == "main" else pending_history_path(path)
    damaged.write_bytes(raw)
    monkeypatch.setattr(module, "history_file_path", lambda: path)
    monkeypatch.setattr(module, "run_state_file_path", lambda: tmp_path / "active.json")
    runtime = module.DownloadRuntime()
    try:
        assert runtime.history == []
        assert runtime.recovery_notice
        assert "PRIVATE" not in runtime.recovery_notice
        with pytest.raises(RunStateError):
            runtime.start_job(_worker_test_job(tmp_path))
        assert runtime.worker is None
        assert damaged.read_bytes() == raw
    finally:
        runtime.close()


@pytest.mark.parametrize("existing", [False, True])
def test_absent_or_valid_history_retains_normal_admission(
    tmp_path, monkeypatch, existing
):
    path = tmp_path / "history.json"
    if existing:
        save_history(path, [])
    monkeypatch.setattr(module, "history_file_path", lambda: path)
    monkeypatch.setattr(module, "run_state_file_path", lambda: tmp_path / "active.json")
    runtime = module.DownloadRuntime()
    try:
        assert runtime.history == []
        assert runtime.recovery_notice is None
    finally:
        runtime.close()


@pytest.mark.usefixtures("production_telemetry_contract")
@pytest.mark.parametrize("choice", ["granted", "denied", "unknown"])
@pytest.mark.parametrize("damaged", [False, True])
def test_library_startup_observes_recovery_with_existing_consent(
    tmp_path, monkeypatch, choice, damaged
):
    import json

    from tests.history_fixtures import write_pending_history
    from tests.test_qt_scene_port import qt_app
    from yt_downloader.analytics_consent import AnalyticsConsentOwner
    from yt_downloader.product_telemetry import ProductTelemetryOwner, _load_outbox
    from yt_downloader.qt_quick import analytics, main

    for variable in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "XDG_DATA_HOME"):
        monkeypatch.setenv(variable, str(tmp_path))
    monkeypatch.setattr(analytics, "telemetry_collection_allowed", lambda: True)
    directory = main.application_data_dir()
    consent = AnalyticsConsentOwner(directory)
    consent.update(mode="opt-in", region_checked=True)
    if choice != "unknown":
        consent.choose_data_sharing(choice == "granted")

    def local_outbox(**kwargs):
        return ProductTelemetryOwner(**kwargs, d1_recorder=lambda _event: False)

    monkeypatch.setattr(analytics, "ProductTelemetryOwner", local_outbox)
    history = module.history_file_path()
    private = b'{"schema_version":1,"items":{"PRIVATE_LIBRARY_URL":1}}'
    if damaged:
        history.parent.mkdir(parents=True, exist_ok=True)
        history.write_bytes(private)
    else:
        write_pending_history(
            history, {"kind": "activity", "owners": [], "activity": []}
        )

    qt_app()
    bridge = main.Bridge(None)
    try:
        assert bridge._runtime.history_recovery_required is damaged
        assert bridge._analytics.allowed == (choice == "granted")
        assert bridge._analytics.telemetry.shutdown(2)
        rows = [
            event.public_payload()
            for event in _load_outbox(directory / "product-telemetry.json")
        ]
        events = [
            row for row in rows if row.get("feature") == "archive_history_operation"
        ]
        assert str(tmp_path) not in json.dumps(rows)
        assert "PRIVATE_LIBRARY_URL" not in json.dumps(rows)
        if damaged:
            assert history.read_bytes() == private
        else:
            assert not pending_history_path(history).exists()
        if choice != "granted":
            assert events == []
            return
        assert [event["action"] for event in events] == (
            ["started", "failed"] if damaged else ["started", "recovered", "completed"]
        )
        dimensions = [event["dimensions"] for event in events]
        assert {d["history_boundary"] for d in dimensions} == {"startup"}
        assert len({d["operation_id"] for d in dimensions}) == 1
        assert [d["operation_step"] for d in dimensions] == [
            str(i) for i in range(1, len(events) + 1)
        ]
        if damaged:
            assert dimensions[1]["history_document"] == "main"
            assert dimensions[1]["history_phase"] == "validate"
            assert (
                events[1]["failure_detail"]["failure_code"]
                == "history_invalid_structure"
            )
        else:
            assert dimensions[1]["item_count"] == "1"
    finally:
        bridge.close()


@pytest.mark.usefixtures("production_telemetry_contract")
@pytest.mark.parametrize("granted", [True, False])
@pytest.mark.parametrize("damaged", [True, False])
def test_forge_submission_reports_the_actual_run_recovery_outcome(
    tmp_path, monkeypatch, granted, damaged
):
    import json

    from tests.test_qt_scene_port import qt_app
    from tests.test_run_state import _job
    from yt_downloader.analytics_consent import AnalyticsConsentOwner
    from yt_downloader.product_telemetry import ProductTelemetryOwner, _load_outbox
    from yt_downloader.qt_quick import analytics, main
    from yt_downloader.run_state import ActiveRunStore

    for variable in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "XDG_DATA_HOME"):
        monkeypatch.setenv(variable, str(tmp_path))
    monkeypatch.setattr(analytics, "telemetry_collection_allowed", lambda: True)
    monkeypatch.setattr(
        analytics,
        "ProductTelemetryOwner",
        lambda **kw: ProductTelemetryOwner(**kw, d1_recorder=lambda _event: False),
    )
    directory = main.application_data_dir()
    consent = AnalyticsConsentOwner(directory)
    consent.update(mode="opt-in", region_checked=True)
    consent.choose_data_sharing(granted)
    journal = module.run_state_file_path()
    if damaged:
        journal.write_bytes(b'{"PRIVATE_JOURNAL":')
    else:
        old = _job(tmp_path)
        old.url, old.urls = "", []
        ActiveRunStore(journal).record_terminal_attempt(old, "Failed", "PRIVATE_ITEM")
    original = journal.read_bytes()
    qt_app()
    bridge = main.Bridge(None)
    try:
        if damaged:
            assert not bridge.submit("https://example.invalid/PRIVATE_LINK", "MP4")
            assert "previous download" in bridge.status and "Support" in bridge.status
            assert (
                "No download was started" in bridge.status
                and "disk space" not in bridge.status
            )
            assert "PRIVATE" not in bridge.status and journal.read_bytes() == original
        else:
            assert bridge._runtime.recovery_notice is None
            (retained,) = bridge._runtime.recovered
            assert (
                retained.run_id == old.run_id and retained.terminal_status == "Failed"
            )
            assert not retained.url and not bridge._runtime.queued
        assert bridge._runtime.worker is None
        assert bridge._analytics.telemetry.shutdown(2)
        rows = [
            e.public_payload()
            for e in _load_outbox(directory / "product-telemetry.json")
        ]
        assert "PRIVATE" not in json.dumps(rows) and str(tmp_path) not in json.dumps(
            rows
        )
        events = [e for e in rows if e.get("feature") == "run_recovery_operation"]
        expected = (
            ["failed", "start_blocked"] if damaged else ["restored_without_retry"]
        )
        assert [e["action"] for e in events] == (expected if granted else [])
        if events:
            dims = [e["dimensions"] for e in events]
            assert len({d["operation_id"] for d in dims}) == 1
            assert [d["operation_step"] for d in dims] == [
                str(i + 1) for i in range(len(events))
            ]
            assert {d["recovery_cause"] for d in dims} == {
                "malformed_json" if damaged else "missing_retry_url"
            }
            assert all(e.get("attempt_id") is None for e in events)
    finally:
        bridge.close()


@pytest.mark.parametrize("width,height", [(740, 620), (1100, 740)])
def test_recovery_warning_is_visible_alongside_a_previous_download(
    tmp_path, monkeypatch, width, height
):
    from PySide6.QtCore import QCoreApplication, QEvent, QObject, QPointF
    from PySide6.QtTest import QTest

    from tests.test_qt_scene_port import (
        polish_scene,
        qt_app,
        saved,
        wait_for_scene_frame,
    )
    from yt_downloader.qt_quick import main

    for name in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "XDG_DATA_HOME"):
        monkeypatch.setenv(name, str(tmp_path))
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    save_history(
        module.history_file_path(), [saved(tmp_path, "Previous download", "MP4")]
    )
    journal = module.run_state_file_path()
    journal.write_bytes(b'{"PRIVATE_DAMAGE":')
    app = qt_app()
    bridge = main.Bridge(None)
    engine = main.create_engine(bridge)
    window = engine.rootObjects()[0]
    try:
        window.resize(width, height)
        window.show()
        QTest.qWaitForWindowExposed(window)
        warning = window.findChild(QObject, "forgeStartupRecoveryNotice")
        composer = window.findChild(QObject, "forgeLocalRow")
        hero = window.findChild(QObject, "forgeHeroArtwork")
        title = window.findChild(QObject, "forgeSelectedTitle")

        def in_place():
            at = warning.mapToItem(window.contentItem(), QPointF(0, 0))
            above = composer.mapToItem(
                window.contentItem(), QPointF(0, composer.height())
            )
            below = hero.mapToItem(window.contentItem(), QPointF(0, 0))
            return (
                warning.isVisible()
                and warning.height() >= warning.property("contentHeight") > 0
                and 0
                <= above.y()
                <= at.y()
                < at.y() + warning.height()
                <= below.y()
                < window.height()
            )

        wait_for_scene_frame(window)
        polish_scene(window.contentItem())
        assert in_place()
        assert "Support" in warning.property(
            "text"
        ) and "PRIVATE" not in warning.property("text")
        assert title.isVisible() and "Previous download" in title.property("text")
        assert journal.read_bytes() == b'{"PRIVATE_DAMAGE":'
    finally:
        window.close()
        app.processEvents()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()
