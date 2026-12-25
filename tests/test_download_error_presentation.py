import pytest

from yt_downloader.download_error_presentation import (
    download_error_message,
    recovery_hint,
    retry_action_label,
    saved_retry_hint,
)
from yt_downloader.failure_diagnostics import capture_failure


def test_exhausted_server_error_preserves_the_cause_and_retry_guidance():
    from urllib.error import HTTPError

    from yt_dlp.utils import DownloadError

    from yt_downloader.download_error_presentation import technical_download_error
    from yt_downloader.failure_diagnostics import capture_failure

    status = HTTPError(
        "https://example.invalid/media", 500, "Internal Server Error", {}, None
    )
    assert capture_failure(status, inspect_text=False).reason == "network"
    wrapped = DownloadError(
        "HTTP Error 500: Internal Server Error. Giving up after 15 retries"
    )
    assert "wait and try later" in download_error_message(wrapped)
    details = technical_download_error(wrapped)
    assert "HTTP Error 500" in details and "Failure category: network" in details


@pytest.mark.parametrize(
    "raw",
    [
        "No usable video source was found for this URL.",
        "Video unavailable",
        "Sign in to confirm your age",
        "Sign in to confirm you're not a bot",
        "HTTP Error 503",
        "Requested format is not available",
        "unexpected failure",
    ],
)
@pytest.mark.parametrize("browsers", [("Firefox",), ("Safari", "Chrome", "Firefox")])
def test_provider_text_cannot_expand_user_summary(raw, browsers, monkeypatch):
    # Windows names Firefox only, so cover its wording on every system.
    monkeypatch.setattr(
        "yt_downloader.download_error_presentation.available_cookie_browsers",
        lambda: list(browsers),
    )
    message = download_error_message(raw + "\nprivate diagnostics " * 10000)
    assert len(message) < 320
    assert "\n" not in message
    assert "private diagnostics" not in message
    assert "yt-dlp" not in message


def test_no_formats_does_not_guess_age_or_missing_runtime():
    message = download_error_message("No usable video source was found")
    assert "age verification" not in message
    assert "component" not in message
    assert "You can try Settings → YouTube access → Browser" in message
    assert "select your browser" in message


def test_provider_no_formats_keeps_machine_cause_out_of_visible_worker_events(
    monkeypatch, tmp_path
):
    import yt_downloader.download_service as app_module
    from tests.worker_fixtures import _worker_test_app, _worker_test_job

    diagnostics = []
    monkeypatch.setattr(app_module, "load_yt_dlp", lambda: object())
    monkeypatch.setattr(app_module, "write_diagnostic", diagnostics.append)
    app = _worker_test_app()
    cause = (
        "yt-dlp could not find any downloadable video formats. "
        "Original yt-dlp error: No usable video source was found for this URL. "
        "Diagnostics log: /Users/example/Library/Logs/VODForge/latest.log"
    )
    app._expand_download_source = lambda *_a, **_kw: (_ for _ in ()).throw(
        RuntimeError(cause)
    )
    app._download_worker_single(_worker_test_job(tmp_path))

    visible = "\n".join(
        payload["line"] if kind == "job_log" else str(payload)
        for kind, payload in app.events.queue
        if kind in {"job_log", "error", "status"}
    )
    assert "No downloadable video was available" in visible
    assert "yt-dlp" not in visible
    assert "Diagnostics log:" not in visible
    assert "/Users/example" not in visible
    assert any("No usable video source" in line for line in diagnostics)


def test_explicit_age_restriction_has_specific_issue():
    assert download_error_message("Sign in to confirm your age").startswith(
        "YouTube requires age verification"
    )


def test_technical_cause_is_bounded_and_redacts_sensitive_lines():
    from yt_downloader.download_error_presentation import technical_download_error

    detail = technical_download_error(
        RuntimeError(
            "Validation failed\nAuthorization: Bearer private-secret\nhttps://example.com/private?token=hidden\n"
            + "x" * 5000
        )
    )
    assert "Validation failed" in detail
    assert "private-secret" not in detail
    assert "hidden" not in detail
    assert len(detail) < 4000


@pytest.mark.parametrize(
    "raw,category,action",
    [
        ("connection timed out", "network", "Check your internet"),
        ("HTTP Error 429", "rate_limited", "Wait before retrying"),
        ("login required", "authentication_required", "select your browser"),
        ("video unavailable", "source_unavailable", "Open the link"),
        ("no space left on device", "disk_full", "Free space"),
        ("permission denied", "permission_denied", "Check its permissions"),
        ("ffmpeg exited with status 1", "transcoding", "retry once"),
        (
            "the MP4 output does not match its export plan",
            "validation",
            "same settings",
        ),
        ("unrecognized problem", "unknown", "Check Library"),
        ("ffprobe is required", "dependency_missing", "FFprobe is unavailable"),
        (
            "FFmpeg is required to create the MP4 output",
            "dependency_missing",
            "FFmpeg is unavailable",
        ),
        ("unsupported codec", "unsupported_format", "Choose another format"),
        ("invalid url", "invalid_input", "Check the source"),
        ("output conflict", "output_conflict", "Choose another output folder"),
        (
            "not available in your country",
            "source_restricted",
            "otherwise use another source",
        ),
        ("unable to extract media", "provider_extraction", "Update VODForge"),
        ("no such file or directory", "filesystem", "drive is connected"),
        ("out of memory", "resource_exhausted", "Close other demanding apps"),
    ],
)
def test_failure_category_has_action_and_technical_cause(raw, category, action):
    from yt_downloader.download_error_presentation import technical_download_error
    from yt_downloader.failure_diagnostics import capture_failure

    error = RuntimeError(raw)
    assert capture_failure(error).reason == category
    assert action in download_error_message(error)
    technical = technical_download_error(error)
    assert raw in technical
    assert action in technical


def test_guidance_covers_every_existing_failure_category():
    from yt_downloader.download_error_presentation import FAILURE_GUIDANCE
    from yt_downloader.failure_diagnostics import FAILURE_REASONS

    assert set(FAILURE_GUIDANCE) == FAILURE_REASONS
    assert all(0 < len(value) < 320 for value in FAILURE_GUIDANCE.values())


def test_wrapped_machine_cause_overrides_network_prose():
    import errno

    from yt_downloader.download_error_presentation import technical_download_error

    error = RuntimeError("network wrapper failed")
    error.__cause__ = OSError(errno.ENOSPC, "No space left on device")
    assert "Free space" in download_error_message(error)
    assert "No space left on device" in technical_download_error(error)


def test_process_stderr_and_empty_cause_are_explained_without_command_secrets():
    import subprocess

    from yt_downloader.download_error_presentation import technical_download_error

    error = subprocess.CalledProcessError(
        1,
        ["ffmpeg", "secret-command-argument"],
        stderr=b"Encoder initialization failed",
    )
    technical = technical_download_error(error)
    assert "status 1" in technical
    assert "Encoder initialization failed" in technical
    assert "secret-command-argument" not in technical
    assert "No further error detail was provided" in technical_download_error(
        RuntimeError()
    )
    error.__cause__ = error
    assert len(technical_download_error(error)) < 4000


def test_validation_does_not_invent_a_lower_bitrate_workaround():
    message = download_error_message(
        RuntimeError(
            "the MP4 output does not match its export plan: the measured audio bitrate (2.274 kbps) does not match 160 kbps"
        )
    )
    assert "same settings" in message
    assert "lower" not in message
    assert "Manual" not in message


def test_nested_http_code_overrides_sign_in_wording():
    from urllib.error import HTTPError

    error = RuntimeError("Sign in to confirm")
    error.__cause__ = HTTPError(
        "https://example.com", 429, "Too many requests", None, None
    )
    assert "Wait before retrying" in download_error_message(error)
    assert "Browser" not in download_error_message(error)


def test_nvenc_failure_offers_actionable_cpu_retry_and_retains_cause():
    from yt_downloader.download_error_presentation import technical_download_error

    error = RuntimeError(
        "FFmpeg failed: [h264_nvenc] Driver does not support the required nvenc API version"
    )
    assert "turn off Use NVIDIA NVENC" in download_error_message(error)
    assert "CPU encoding" in download_error_message(error)
    assert "required nvenc API version" in technical_download_error(error)


def test_real_audio_selection_failure_keeps_cause_and_correct_media_kind():
    from yt_downloader.download_error_presentation import technical_download_error
    from yt_downloader.export_planning import build_mp3_export_plan
    from yt_downloader.failure_diagnostics import capture_failure

    with pytest.raises(RuntimeError) as caught:
        build_mp3_export_plan({"formats": []})
    error = caught.value
    assert capture_failure(error).reason == "unsupported_format"
    assert "No usable audio source" in technical_download_error(error)
    assert "No downloadable audio" in download_error_message(error)
    assert "No downloadable video" not in download_error_message(error)


@pytest.mark.parametrize(
    ("formats", "evidence"),
    [
        ([], "YouTube returned no media formats"),
        (
            [{"format_id": "137", "acodec": "none", "vcodec": "avc1"}],
            "none had usable audio",
        ),
    ],
)
def test_audio_selection_copy_uses_format_evidence_not_sign_in_guess(formats, evidence):
    from yt_downloader.export_planning import build_mp3_export_plan
    from yt_downloader.failure_diagnostics import SourceSelectionError

    with pytest.raises(SourceSelectionError) as caught:
        build_mp3_export_plan({"formats": formats})
    message = download_error_message(caught.value)
    assert evidence in message
    assert "Settings → YouTube access" not in message


@pytest.mark.parametrize("wrapped", [False, True])
def test_path_budget_error_preserves_approved_message_and_folder_action(wrapped):
    from types import SimpleNamespace

    from yt_downloader.download_service import (
        OutputPathBudgetError,
        _DownloadItemExecutionError,
    )

    error = OutputPathBudgetError()
    presented = download_error_message(
        _DownloadItemExecutionError(error, SimpleNamespace()) if wrapped else error
    )
    assert presented == error.user_message
    assert presented.code == "output_path_too_long"
    assert presented.action == "choose_output_folder"
    assert presented.action_label == "Choose folder"


def test_path_budget_recovery_is_typed_not_provider_text():
    from yt_downloader.download_service import OutputPathBudgetError

    assert not hasattr(
        download_error_message(OutputPathBudgetError.user_message), "action"
    )


@pytest.mark.parametrize("wrapper", ["direct", "cause", "context", "provider"])
def test_missing_cookie_database_guidance_precedes_generic_filesystem(wrapper):
    import errno

    from yt_downloader.download_error_presentation import technical_download_error
    from yt_downloader.failure_diagnostics import capture_failure

    missing = FileNotFoundError(
        errno.ENOENT,
        "could not find firefox cookies database",
        "/synthetic-cookie-profile",
    )
    error = missing
    if wrapper != "direct":
        error = RuntimeError("analysis failed")
        if wrapper == "provider":
            error.exc_info = (type(missing), missing, None)
        else:
            setattr(
                error, "__cause__" if wrapper == "cause" else "__context__", missing
            )
    diagnostic = capture_failure(error)
    assert diagnostic.reason == "filesystem"
    assert diagnostic.failure_code == "cookies_unavailable"
    assert diagnostic.cookie_failure == "database_missing"

    message = download_error_message(error)
    assert "cookie database could not be found" in message
    assert "Settings → YouTube access" in message
    assert "cookies.txt" in message
    assert "Public" in message
    assert "output folder" not in message
    assert "permissions" not in message
    assert "/synthetic-cookie-profile" not in message
    assert len(message) < 320
    assert technical_download_error(error).endswith("Next step: " + message)


def test_cookie_prose_does_not_override_confirmed_disk_full():
    import errno

    error = OSError(errno.ENOSPC, "could not find cookies database")
    assert "Free space" in download_error_message(error)
    assert "Public" not in download_error_message(error)


def test_non_cookie_missing_file_keeps_filesystem_recovery():
    import errno

    error = FileNotFoundError(
        errno.ENOENT, "required file not found", "/synthetic-input"
    )
    assert "drive is connected" in download_error_message(error)
    assert "Public" not in download_error_message(error)


def test_refused_download_says_it_is_usually_temporary_not_update_the_app():
    from urllib.error import HTTPError

    error = RuntimeError("download failed")
    error.__cause__ = HTTPError(
        "https://example.invalid/a", 403, "Forbidden", None, None
    )
    message = download_error_message(error)
    assert "HTTP 403" in message and "wait a few minutes" in message
    assert "Update VODForge" not in message
    assert "example.invalid" not in message


@pytest.mark.parametrize(
    ("warning", "formats", "expected"),
    [
        ("rate_limited", [], True),
        (
            "rate_limited",
            [{"format_id": "18", "vcodec": "avc1", "acodec": "aac"}],
            False,
        ),
        ("formats_missing", [], False),
        (None, [], False),
    ],
)
def test_no_media_while_rate_limited_says_wait(warning, formats, expected):
    from yt_downloader.download_error_presentation import youtube_rate_limit_message
    from yt_downloader.failure_diagnostics import SourceSelectionError, capture_failure

    error = SourceSelectionError("No usable video source", formats)
    diagnostic = capture_failure(
        error, stage="analysis", extractor_warnings={warning} if warning else ()
    )
    message = youtube_rate_limit_message(diagnostic)
    assert bool(message) is expected
    if message:
        assert "limiting requests" in message and "Wait" in message
        assert "Settings" not in message


STORYBOARDS = [
    {"format_id": f"sb{n}", "vcodec": "none", "acodec": "none", "ext": "mhtml"}
    for n in range(4)
]


@pytest.mark.parametrize(
    ("warning", "formats", "expected"),
    [
        # The field case: only the four storyboard image formats came back.
        ("challenge_solving_failed", STORYBOARDS, "player"),
        ("challenge_solving_failed", [], "player"),
        # Rate limiting still wins when YouTube returned nothing at all.
        ("rate_limited", [], "limit"),
        ("bot_challenge", STORYBOARDS, None),
        (None, STORYBOARDS, None),
    ],
)
def test_player_check_failure_says_update_not_sign_in(warning, formats, expected):
    from yt_downloader.download_error_presentation import known_youtube_cause_message
    from yt_downloader.failure_diagnostics import SourceSelectionError, capture_failure

    error = SourceSelectionError("No usable video source", formats)
    diagnostic = capture_failure(
        error, stage="analysis", extractor_warnings={warning} if warning else ()
    )
    message = known_youtube_cause_message(diagnostic)
    if expected is None:
        assert message is None
        return
    assert message is not None
    if expected == "player":
        assert "changed how its player works" in message
        assert "Check for updates" in message
        # The old guidance sent people to YouTube access, which cannot help here.
        assert "YouTube access" not in message and "Browser" not in message
    else:
        assert "limiting requests" in message


def test_player_check_failure_in_an_audio_run_also_says_update():
    from yt_downloader.download_error_presentation import known_youtube_cause_message
    from yt_downloader.failure_diagnostics import SourceSelectionError, capture_failure

    diagnostic = capture_failure(
        SourceSelectionError("No usable audio source", STORYBOARDS),
        stage="analysis",
        extractor_warnings={"challenge_solving_failed"},
    )
    assert diagnostic.failure_code == "no_audio_stream"
    assert "changed how its player works" in known_youtube_cause_message(diagnostic)


@pytest.mark.parametrize("native", [433, 1005, 1117, 1167, 1392])
@pytest.mark.parametrize("filename", [None, "Q:/PRIVATE"])
def test_windows_drive_that_drops_out_offers_another_folder(native, filename):
    assert windows_failure(native, filename) == ("filesystem", "folder")


@pytest.mark.parametrize("native", [51, 55, 59, 64, 1231, 1232])
def test_windows_network_code_is_storage_only_for_a_named_path(native):
    assert windows_failure(native, "//server/share/PRIVATE") == ("filesystem", "folder")
    # The same code from a connection must not send the person to the folder.
    for unnamed in (None, "", b""):
        assert windows_failure(native, unnamed) == ("unknown", "")
    assert windows_failure(native, None, "connection timed out") == ("network", "")


def test_unrelated_windows_code_stays_unclassified():
    assert windows_failure(87, "Q:/PRIVATE") == ("unknown", "")


def windows_failure(native, filename, text="PRIVATE"):
    import errno

    error = OSError(errno.EINVAL, text, filename)
    error.winerror = native
    facts = capture_failure(error, stage="download")
    return facts.reason, recovery_hint(error, facts)


def test_untrusted_artwork_offers_the_retry_that_works():
    from yt_downloader.thumbnail_network import UntrustedArtworkError

    error = UntrustedArtworkError()
    message = download_error_message(error)
    hint = recovery_hint(error, capture_failure(error, stage="download"))
    assert hint == saved_retry_hint(hint) == "artwork"
    # The sentence names the button the person is given.
    assert f"Choose {retry_action_label(hint)} " in message


def _raised_from(outer, inner):
    outer.__cause__ = inner
    return outer


def test_a_locked_browser_is_not_mistaken_for_an_output_folder():
    import errno

    from yt_downloader.download_error_presentation import recovery_hint

    locked = _raised_from(
        RuntimeError("ERROR: Could not copy Chrome cookie database. See issues/7271"),
        PermissionError(errno.EACCES, "Permission denied", "/profile/Cookies"),
    )
    assert recovery_hint(locked, capture_failure(locked)) == "access"
    assert "browser" in download_error_message(locked)
    assert "folder" not in download_error_message(locked)


@pytest.mark.parametrize("folder", ["Videos", "Cookies", "cookie database"])
def test_a_denied_output_folder_keeps_folder_advice_whatever_its_name(folder):
    import errno

    from yt_downloader.download_error_presentation import recovery_hint

    denied = _raised_from(
        RuntimeError("The output could not be saved."),
        PermissionError(
            errno.EACCES, "Permission denied", f"/Volumes/X/{folder}/a.mp4"
        ),
    )
    assert recovery_hint(denied, capture_failure(denied)) == "folder"
    assert "output folder" in download_error_message(denied)


def test_a_long_output_path_is_not_called_a_missing_drive():
    import errno

    from yt_downloader.download_service import _output_folder_problem

    text = _output_folder_problem(OSError(errno.ENAMETOOLONG, "File name too long"))
    assert "too long" in text and "drive" not in text


class _WindowsError(OSError):
    """An OSError as Windows raises it, with its own code beside errno."""

    def __init__(self, number, native, path):
        super().__init__(number, "Windows error", path)
        self.winerror = native


@pytest.mark.parametrize(
    ("native", "reason", "words"),
    [
        (21, "filesystem", "drive is connected"),  # Empty or ejected drive.
        (5, "permission_denied", "permissions"),
        (32, "permission_denied", "permissions"),  # In use by another program.
    ],
)
def test_an_ejected_windows_drive_is_not_called_a_permission_problem(
    native, reason, words
):
    import errno

    from yt_downloader.download_service import _output_folder_problem

    error = _WindowsError(errno.EACCES, native, "E:\\Videos\\a.mp4")
    wrapped = _raised_from(RuntimeError("The output could not be saved."), error)
    for failure in (error, wrapped):
        assert capture_failure(failure).reason == reason
        assert words in download_error_message(failure)
    # The check before a download agrees with the failure during one.
    assert ("permissions" in _output_folder_problem(error)) is (native != 21)
