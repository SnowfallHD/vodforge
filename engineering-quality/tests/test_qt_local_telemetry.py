"""Qt local conversion reports only the existing transaction's terminal outcome."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject
from PySide6.QtGui import QGuiApplication

from tests.qt_waits import until, until_settled
from yt_downloader.history import HistoryError
from yt_downloader.local_audio_video import (
    LOCAL_VIDEO_PROFILE_OPTIONS,
    LocalAudioVideoError,
    LocalAudioVideoResult,
)
from yt_downloader.qt_quick import local_conversion
from yt_downloader.qt_quick import main as qt_main


def test_qt_local_conversion_completion_waits_for_library_commit(
    tmp_path: Path, monkeypatch: Any
) -> None:
    class Owner:
        def __init__(self, **_kwargs: Any) -> None:
            pass

        def recover_interrupted(self) -> None:
            pass

        def convert(
            self, request: Any, *, on_progress: Any, on_failure: Any = None
        ) -> LocalAudioVideoResult:
            del on_progress
            return LocalAudioVideoResult(
                output_path=tmp_path / "result.mp4",
                image_path=tmp_path / "private-cover.png",
                history_metadata={"vodforge_run_id": request.run_id},
                telemetry_dimensions={"encoder": "cpu"},
            )

        def cancel(self) -> None:
            pass

        def shutdown(self, *, timeout_seconds: float) -> bool:
            return True

    events: list[tuple[str, dict[str, Any]]] = []

    class Telemetry:
        def record(self, name: str, **fields: Any) -> bool:
            events.append((name, fields))
            return True

    monkeypatch.setattr(local_conversion, "LocalAudioVideoConversionOwner", Owner)
    monkeypatch.setattr(
        local_conversion, "local_conversion_state_path", lambda: tmp_path / "run.json"
    )
    monkeypatch.setattr(
        local_conversion.DownloadWorkerCore,
        "_find_ffmpeg",
        lambda: "ffmpeg",
    )
    monkeypatch.setattr(
        local_conversion.DownloadWorkerCore,
        "_find_ffprobe",
        lambda: "ffprobe",
    )
    runtime = local_conversion.LocalConversionRuntime()
    runtime.product_telemetry = Telemetry()
    runtime.start(
        tmp_path / "private.mp3",
        tmp_path / "private-cover.png",
        tmp_path,
        LOCAL_VIDEO_PROFILE_OPTIONS[0],
    )

    def finished() -> LocalAudioVideoResult | None:
        for kind, payload in runtime.poll():
            if kind == "done":
                assert isinstance(payload, LocalAudioVideoResult)
                return payload
        return None

    result = until(finished, "the local conversion to finish")
    assert result is not None
    assert [name for name, _fields in events] == ["local_conversion_started"]
    runtime.observe_committed(result)
    assert [name for name, _fields in events] == [
        "local_conversion_started",
        "local_conversion_completed",
    ]
    assert "private" not in str(events)
    assert runtime.close()


def test_qt_local_failure_keeps_encoder_text_private_and_sends_bounded_reason(
    tmp_path: Path, monkeypatch: Any
) -> None:
    private_cause = "FFmpeg encoder failed for /Users/example/private-audio.mp3"

    class Owner:
        def __init__(self, **_kwargs: Any) -> None:
            pass

        def recover_interrupted(self) -> None:
            pass

        def convert(
            self, _request: Any, *, on_progress: Any, on_failure: Any = None
        ) -> None:
            del on_progress
            raise LocalAudioVideoError(private_cause)

        def cancel(self) -> None:
            pass

        def shutdown(self, *, timeout_seconds: float) -> bool:
            return True

    events: list[tuple[str, dict[str, Any]]] = []
    diagnostics: list[str] = []

    class Telemetry:
        def record(self, name: str, **fields: Any) -> bool:
            events.append((name, fields))
            return True

    monkeypatch.setattr(local_conversion, "LocalAudioVideoConversionOwner", Owner)
    monkeypatch.setattr(
        local_conversion, "local_conversion_state_path", lambda: tmp_path / "run.json"
    )
    monkeypatch.setattr(local_conversion, "write_diagnostic", diagnostics.append)
    runtime = local_conversion.LocalConversionRuntime()
    runtime.product_telemetry = Telemetry()
    runtime.start(
        tmp_path / "private-audio.mp3",
        tmp_path / "private-cover.png",
        tmp_path,
        LOCAL_VIDEO_PROFILE_OPTIONS[0],
    )

    def failed() -> str | None:
        for kind, payload in runtime.poll():
            if kind == "error":
                return str(payload)
        return None

    # An empty message would read as "not yet", so wait on the tuple.
    (visible,) = until(
        lambda: None if (message := failed()) is None else (message,),
        "the local conversion to report its error",
    )
    assert visible is not None
    assert "FFmpeg" not in visible
    assert "private-audio" not in visible
    assert [name for name, _fields in events] == [
        "local_conversion_started",
        "local_conversion_failed",
    ]
    failure = events[-1][1]
    assert failure["failure_reason"] == "transcoding"
    assert failure["failure_detail"]["reason"] == "transcoding"
    assert "private-audio" not in str(events)
    assert any("FFmpeg" in line for line in diagnostics)
    assert runtime.close()


def test_qt_saved_video_history_failure_preserves_bounded_exception_facts(
    tmp_path: Path, monkeypatch: Any
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    QGuiApplication.instance() or QGuiApplication([])
    bridge = qt_main.Bridge(None)
    events: list[tuple[str, dict[str, Any]]] = []

    class Telemetry:
        def record(self, name: str, **fields: Any) -> bool:
            events.append((name, fields))
            return True

    try:
        bridge._local.product_telemetry = Telemetry()
        result = LocalAudioVideoResult(
            output_path=tmp_path / "private-result.mp4",
            image_path=tmp_path / "private-cover.png",
            history_metadata={"vodforge_run_id": "history-run"},
            telemetry_dimensions={},
        )

        def fail_history(_result: LocalAudioVideoResult) -> None:
            raise HistoryError("Private title at /Users/example/private-result.mp4")

        monkeypatch.setattr(bridge._runtime, "record_local_conversion", fail_history)
        bridge._local.events.put(("done", result))
        bridge._pump()
        assert bridge.status == "Video saved, but Library history needs attention."
        assert [name for name, _fields in events] == ["local_conversion_failed"]
        fields = events[0][1]
        assert fields["failure_reason"] == "unknown"
        assert fields["failure_detail"]["stage"] == "history"
        assert fields["failure_detail"]["error_type"] == "HistoryError"
        assert "private-result" not in str(events)
        assert "Private title" not in str(events)
    finally:
        bridge.close()


def test_qt_local_admission_failure_keeps_component_error_out_of_status(
    tmp_path: Path, monkeypatch: Any
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    QGuiApplication.instance() or QGuiApplication([])
    bridge = qt_main.Bridge(None)
    try:

        def failed_start(*_args: Any) -> None:
            raise LocalAudioVideoError("FFprobe failed for /Users/example/private.mp3")

        monkeypatch.setattr(bridge._local, "start", failed_start)
        bridge.startLocalConversion()
        assert "FFprobe" not in bridge.status
        assert "/Users/example" not in bridge.status
        assert bridge.status
        assert bridge.localProgress == bridge.status
    finally:
        bridge.close()


def test_qt_local_worker_failure_replaces_progress_with_friendly_message(
    tmp_path: Path, monkeypatch: Any
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    QGuiApplication.instance() or QGuiApplication([])
    bridge = qt_main.Bridge(None)
    try:
        bridge._local_running = True
        bridge._local_progress = "Checking local files…"
        bridge._local.events.put(
            ("error", "That audio file could not be read. Choose another MP3.")
        )
        bridge._pump()
        assert not bridge.localRunning
        assert (
            bridge.localProgress
            == "That audio file could not be read. Choose another MP3."
        )
        assert bridge.status == "That audio file could not be read. Choose another MP3."
    finally:
        bridge.close()


def test_qt_local_worker_failure_is_rendered_in_composer(
    tmp_path: Path, monkeypatch: Any
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = QGuiApplication.instance() or QGuiApplication([])
    bridge = qt_main.Bridge(None)
    engine = qt_main.create_engine(bridge)
    try:
        root = engine.rootObjects()[0]
        popup = root.findChild(QObject, "localConversionPopup")
        assert popup is not None
        popup.open()
        bridge._local_running = True
        bridge._local_progress = "Checking local files…"
        bridge.localChanged.emit()
        app.processEvents()
        message = "That audio file could not be read. Choose another MP3."
        bridge._local.events.put(("error", message))
        bridge._pump()
        app.processEvents()
        assert any(
            child.property("text") == message and child.property("visible") is True
            for child in root.findChildren(QObject)
        )
    finally:
        engine.deleteLater()
        app.processEvents()
        bridge.close()


def test_converter_display_labels_render_and_keep_durable_selection(
    tmp_path, monkeypatch
):
    from PySide6.QtCore import QMetaObject

    from yt_downloader.local_audio_video import LocalVideoProfile

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    app = QGuiApplication.instance() or QGuiApplication([])
    bridge = qt_main.Bridge(None)
    engine = qt_main.create_engine(bridge)
    try:
        root = engine.rootObjects()[0]
        popup = root.findChild(QObject, "localConversionPopup")
        popup.open()
        app.processEvents()
        buttons = [
            child
            for child in root.findChildren(QObject)
            if child.property("label") == "Everyday  ▾" and child.property("visible")
        ]
        assert buttons
        assert QMetaObject.invokeMethod(buttons[0], "activated")
        app.processEvents()

        def visual_items(item):
            yield item
            for child in item.childItems():
                yield from visual_items(child)

        def visible_labels():
            return {
                child.property("label")
                for child in visual_items(root.contentItem())
                if child.isVisible() and isinstance(child.property("label"), str)
            }

        wanted = {"Everyday", "4K", "Broadcast", "Smaller File"}
        until(lambda: wanted <= visible_labels(), "the profile choices to show")
        until_settled(root)
        labels = visible_labels()
        assert {"Everyday", "4K", "Broadcast", "Smaller File"} <= labels
        submitted = []
        monkeypatch.setattr(
            bridge._local, "start", lambda *args: submitted.append(args)
        )
        # The bridge preflights the picked files before handing off, so the
        # profile can only reach the converter with a real selection.
        audio, image = tmp_path / "sound.mp3", tmp_path / "cover.png"
        audio.write_bytes(b"fixture")
        image.write_bytes(b"fixture")
        bridge._local_audio, bridge._local_image = str(audio), str(image)
        for profile, label in zip(
            LocalVideoProfile,
            ("Everyday", "4K", "Broadcast", "Smaller File"),
            strict=True,
        ):
            bridge.setLocalProfile(label)
            app.processEvents()
            assert bridge.localProfile == label
            assert bridge._local_profile == profile.value
            bridge.startLocalConversion()
            assert submitted[-1][-1] == profile.value
    finally:
        for root in engine.rootObjects():
            root.close()
        bridge.close()
        engine.deleteLater()
        app.processEvents()
