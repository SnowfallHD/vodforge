import pytest
from PySide6.QtCore import QObject
from PySide6.QtGui import QGuiApplication

from yt_downloader.qt_quick.main import Bridge, create_engine
from yt_downloader.settings_store import (
    load_settings,
    save_settings,
    settings_file_path,
)

_APP = None


@pytest.fixture
def profile(tmp_path, monkeypatch):
    global _APP
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("QT_QUICK_BACKEND", "software")
    monkeypatch.setenv("VODFORGE_DISABLE_TELEMETRY", "1")
    _APP = QGuiApplication.instance() or QGuiApplication([])
    save_settings(
        settings_file_path(),
        {
            "output_dir": str(tmp_path),
            "embed_metadata": True,
            "unrelated_future": {"kept": True},
        },
    )
    return tmp_path


def test_optin_settings_persist_and_survive_restart(profile):
    bridge = Bridge(None)
    try:
        assert bridge.translatedSubtitleLanguage == ""
        assert bridge.translatedSubtitleLabel == "Off"
        choices = bridge.subtitleLanguageChoices
        assert choices[0] == {"code": "", "label": "Off"}
        labels = {entry["code"]: entry["label"] for entry in choices}
        assert labels["el"] == "Greek (el)"
        assert labels["ru"] == "Russian (ru)"
        assert labels["qu"] == "Quechua (qu)"
        assert labels["ae"] == "ae (ae)"  # Qt has no locale; never label it "C".
        assert any(
            choice["code"] == "en" and "en" in choice["label"] for choice in choices
        )
        bridge.setTranslatedSubtitleLanguage("en.*")
        assert bridge.translatedSubtitleLanguage == ""
        bridge.setTranslatedSubtitleLanguage("en")
        assert bridge.translatedSubtitleLanguage == "en"
        assert any(
            row["label"] == "Translated subtitles" and row["value"] == "en"
            for row in bridge.forgeSelectedFacts["rows"]
        )
        bridge._save_preferences()
    finally:
        bridge.close()
    saved = load_settings(settings_file_path())
    assert saved["translated_subtitle_language"] == "en"
    assert saved["embed_metadata"] is True
    assert saved["unrelated_future"] == {"kept": True}
    restored = Bridge(None)
    try:
        assert restored.translatedSubtitleLanguage == "en"
        restored.setTranslatedSubtitleLanguage("")
        restored._save_preferences()
    finally:
        restored.close()
    assert load_settings(settings_file_path())["translated_subtitle_language"] is None


def test_real_qml_setting_binding_loads(profile):
    bridge = Bridge(None)
    engine = create_engine(bridge)
    try:
        window = engine.rootObjects()[0]
        button = window.findChild(QObject, "translatedSubtitleButton")
        assert button is not None
        assert button.property("label") == "Off"
        bridge.setTranslatedSubtitleLanguage("en")
        for _ in range(10):
            _APP.processEvents()
        assert button.property("label") == bridge.translatedSubtitleLabel
        menu = window.findChild(QObject, "translatedSubtitleMenu")
        assert menu is not None
    finally:
        for window in engine.rootObjects():
            window.close()
        engine.deleteLater()
        bridge.close()
        _APP.processEvents()


def test_runtime_admission_preserves_explicit_language(profile, monkeypatch):
    from yt_downloader.qt_quick.runtime import DownloadRuntime

    runtime = DownloadRuntime()
    monkeypatch.setattr(runtime, "start_job", lambda job: job)
    try:
        job = runtime.start(
            "https://www.youtube.com/watch?v=abcdefghijk",
            profile,
            "MP4",
            "Streaming",
            translated_subtitle_language="en",
        )
        assert job.translated_subtitle_language == "en"
        audio = runtime.prepare_job(
            "https://www.youtube.com/watch?v=abcdefghijk",
            profile,
            "MP3",
            "Streaming",
            translated_subtitle_language="en",
        )
        assert audio.translated_subtitle_language is None
    finally:
        runtime.close()


@pytest.mark.parametrize(
    ("original_language", "choice"),
    [("qu", "edit"), (None, "none"), ("ru", "original"), ("ru", "none")],
)
def test_failed_mp4_retry_can_clear_saved_translation_without_changing_global_choices(
    profile,
    original_language,
    choice,
):
    from PySide6.QtCore import QCoreApplication, QEvent

    from tests.qt_waits import until
    from tests.test_qt_scene_port import visual_item
    from tests.test_run_identity import make_job

    bridge = Bridge(None)
    job = make_job(profile)
    job.translated_subtitle_language = original_language
    job.preview_info = {"title": "Failed video"}
    bridge._runtime.recovery.terminal_attempt(
        job,
        "Failed",
        "The site rate-limited the selected subtitles. Wait before retrying.",
    )
    bridge._runtime.recovered = bridge._runtime.recovery.store.load_terminal_jobs()
    bridge._runtime._make_worker = lambda admitted: setattr(
        bridge._runtime, "active_job", admitted
    )
    engine = create_engine(bridge)
    window = engine.rootObjects()[0]
    bridge._window = window
    try:
        assert bridge.translatedSubtitleLanguage == ""
        assert bridge.openRunRetrySettings(job.run_id)
        button = until(
            lambda: window.findChild(QObject, "libraryIssueSubtitleButton"),
            "the retry settings to show their subtitle button",
        )
        original = until(
            lambda: window.findChild(QObject, "libraryIssueRetryOriginalCaptions"),
            "the retry settings to show their caption choices",
        )
        until(
            lambda: original.isVisible() is bool(original_language),
            "the original-captions choice to match the saved language",
        )
        assert original.isVisible() is bool(original_language)
        if choice != "edit":
            quick = (
                original
                if choice == "original"
                else window.findChild(QObject, "libraryIssueRetryWithoutCaptions")
            )
            assert quick is not None
            until(lambda: quick.isVisible(), "the quick retry choice to be shown")
            assert quick.isVisible()
            quick.activated.emit()
            _APP.processEvents()
        else:
            until(
                lambda: (
                    button.isVisible()
                    and button.property("label") == "Translated subtitles: Quechua (qu)"
                ),
                "the subtitle button to show the saved language",
            )
            assert (
                button.isVisible()
                and button.property("label") == "Translated subtitles: Quechua (qu)"
            )
            button.activated.emit()
            menu = window.findChild(QObject, "libraryIssueSubtitleMenu")
            until(lambda: menu.property("opened"), "the subtitle menu to open")
            assert menu.property("visible")
            off = until(
                lambda: visual_item(
                    menu.property("contentItem"), "libraryIssueSubtitleChoice_"
                ),
                "the Off choice to be listed",
            )
            assert off is not None
            off.activated.emit()
            _APP.processEvents()
            assert button.property("label") == "Translated subtitles: Off"
            assert bridge.downloadSelectedIssue()
        assert bridge._runtime.active_job.include_captions is (choice != "none")
        assert bridge._runtime.recovery.store.load()["job"]["include_captions"] is (
            choice != "none"
        )
        assert bridge._runtime.active_job.translated_subtitle_language is None
        assert (
            bridge._runtime.recovery.store.load()["job"]["translated_subtitle_language"]
            is None
        )
        assert bridge.translatedSubtitleLanguage == ""
    finally:
        window.close()
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        bridge.close()
