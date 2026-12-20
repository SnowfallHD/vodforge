import pytest

from yt_downloader.failure_diagnostics import FAILURE_REASONS, classify_failure


@pytest.mark.parametrize(
    ("message", "reason"),
    [
        ("ERROR: No space left on device /private/person/video.mp4", "disk_full"),
        ("HTTP Error 429: Too Many Requests", "rate_limited"),
        (
            "Sign in to confirm your age https://private.invalid/video",
            "authentication_required",
        ),
        ("Video unavailable", "source_unavailable"),
        ("Connection timed out", "network"),
        ("Permission denied: /Users/person/private", "permission_denied"),
        ("Output validation failed", "validation"),
        ("ffmpeg exited with status 1", "transcoding"),
        ("private title with no recognized error", "unknown"),
    ],
)
def test_failure_reason_is_closed_and_contains_no_diagnostics(message, reason):
    result = classify_failure(message)
    assert result == reason
    assert result in FAILURE_REASONS


def test_structured_tool_failure_never_serializes_command_or_stderr():
    import subprocess

    from yt_downloader.failure_diagnostics import capture_failure

    failure = subprocess.CalledProcessError(
        7, ["ffmpeg", "/Users/private/video.mp4"], stderr="secret video title"
    )
    detail = capture_failure(failure, stage="processing").payload()
    assert detail["tool_exit_code"] == 7
    assert detail["error_type"] == "CalledProcessError"
    assert "private" not in str(detail)
    assert "secret" not in str(detail)


def test_http_failure_preserves_status_not_url_or_message():
    from urllib.error import HTTPError

    from yt_downloader.failure_diagnostics import capture_failure

    error = HTTPError("https://private.invalid/video", 403, "Private title", None, None)
    detail = capture_failure(error).payload()
    assert detail["http_status"] == 403
    assert detail["failure_code"] == "http_forbidden"
    assert detail["reason"] == "provider_extraction"
    assert "private" not in str(detail).lower()


def test_unclassified_extractor_failure_has_typed_boundary_without_text():
    from yt_downloader.failure_diagnostics import capture_failure

    ExtractorError = type("ExtractorError", (RuntimeError,), {})
    detail = capture_failure(
        ExtractorError("https://private.invalid/a?token=secret"),
        stage="preparation",
    ).payload()
    assert detail["reason"] == "provider_extraction"
    assert detail["error_type"] == "ExtractorError"
    assert "private" not in str(detail)


def test_specific_challenge_evidence_takes_precedence_over_generic_http_403():
    from urllib.error import HTTPError

    from yt_downloader.failure_diagnostics import capture_failure

    error = HTTPError(
        "https://private.invalid/video",
        403,
        "Sign in to confirm you're not a bot",
        None,
        None,
    )
    detail = capture_failure(error, stage="download").payload()
    assert detail["http_status"] == 403
    assert detail["failure_code"] == "bot_challenge"
    assert "private" not in str(detail).lower()


def test_unapproved_detail_is_rejected():
    from yt_downloader.failure_diagnostics import validate_failure_detail

    with pytest.raises(ValueError):
        validate_failure_detail({"message": "private title"})


def test_nested_machine_code_overrides_misleading_outer_message():
    import errno

    from yt_downloader.failure_diagnostics import capture_failure

    error = RuntimeError("network failed for private title")
    error.__cause__ = OSError(errno.ENOSPC, "private filename")
    detail = capture_failure(error).payload()
    assert detail["reason"] == "disk_full"
    assert detail["os_error"] == errno.ENOSPC
    assert "private" not in str(detail)


def test_provider_exc_info_preserves_http_evidence():
    from urllib.error import HTTPError

    from yt_downloader.failure_diagnostics import capture_failure

    error = RuntimeError("conversion failed")
    nested = HTTPError("https://secret.invalid", 429, "secret", None, None)
    error.exc_info = (HTTPError, nested, None)
    detail = capture_failure(error).payload()
    assert detail["http_status"] == 429
    assert detail["reason"] == "rate_limited"
    assert "secret" not in str(detail)


@pytest.mark.parametrize("backend", ["posix", "portable"])
def test_actual_safe_commit_refusal_preserves_closed_cause(tmp_path, backend):
    from yt_downloader import safe_output
    from yt_downloader.failure_diagnostics import capture_failure

    source = tmp_path / "PRIVATE-staged"
    source.write_bytes(b"staged bytes retained")
    root = tmp_path / "root"
    root.mkdir()
    leaf = root / "PRIVATE-destination"
    leaf.mkdir()
    with pytest.raises(safe_output.UnsafeOutputPathError) as caught:
        if backend == "posix":
            if __import__("os").name == "nt":
                pytest.skip("POSIX directory descriptors unavailable")
            safe_output._commit_posix(
                source, root, leaf, (), leaf.name, None, True, None
            )
        else:
            safe_output._commit_windows(
                source, root, root, leaf, (), leaf.name, None, True
            )
    detail = capture_failure(caught.value, stage="commit").payload()
    assert detail["reason"] == "output_conflict"
    assert detail["error_type"] == "UnsafeOutputPathError"
    assert detail["source_module"] == "safe_output"
    assert "os_error" not in detail
    assert "PRIVATE" not in str(detail)
    assert source.read_bytes() == b"staged bytes retained"
    assert leaf.is_dir() and not list(leaf.iterdir())


@pytest.mark.parametrize("wrapped", [False, True])
def test_safe_output_type_is_used_without_parsing_private_message(wrapped):
    from yt_downloader.failure_diagnostics import capture_failure
    from yt_downloader.safe_output import UnsafeOutputPathError

    error = UnsafeOutputPathError("PRIVATE title 429 login required")
    if wrapped:
        outer = RuntimeError("PRIVATE unrelated login required")
        outer.__cause__ = error
        error = outer
    detail = capture_failure(error, stage="sidecars").payload()
    assert detail["reason"] == "output_conflict"
    assert detail["error_type"] == "UnsafeOutputPathError"
    assert "PRIVATE" not in str(detail)
    assert "failure_code" not in detail


@pytest.mark.parametrize(
    "code,reason", [(13, "permission_denied"), (28, "disk_full"), (5, "filesystem")]
)
def test_nested_os_evidence_still_overrides_safe_path_refusal(code, reason):
    from yt_downloader.failure_diagnostics import capture_failure
    from yt_downloader.safe_output import UnsafeOutputPathError

    error = UnsafeOutputPathError("PRIVATE directory could not be inspected")
    error.__cause__ = OSError(code, "PRIVATE pathname")
    detail = capture_failure(error, stage="sidecars").payload()
    assert detail["reason"] == reason
    assert detail["os_error"] == code
    assert "PRIVATE" not in str(detail)


def test_same_named_untrusted_exception_does_not_gain_safe_path_authority():
    from yt_downloader.failure_diagnostics import capture_failure

    lookalike = type("UnsafeOutputPathError", (RuntimeError,), {})
    detail = capture_failure(lookalike("PRIVATE opaque"), stage="sidecars").payload()
    assert detail["reason"] == "unknown"
    assert "error_type" not in detail


def test_typed_safe_output_diagnostic_does_not_read_local_message():
    from yt_downloader.failure_diagnostics import capture_failure
    from yt_downloader.safe_output import UnsafeOutputPathError

    class OpaqueRefusal(UnsafeOutputPathError):
        def __str__(self):
            raise AssertionError("Local diagnostic text must not be inspected")

    detail = capture_failure(OpaqueRefusal(), stage="sidecars").payload()
    assert detail["reason"] == "output_conflict"
    assert detail["error_type"] == "UnsafeOutputPathError"
    assert "failure_code" not in detail


@pytest.mark.parametrize("native", [5, 32, 33])
def test_windows_native_error_survives_errno_collision(native):
    from yt_downloader.failure_diagnostics import (
        capture_failure,
        validate_failure_detail,
    )

    error = PermissionError(13, "PRIVATE", "C:/PRIVATE/movie.mp4")
    error.winerror = native
    detail = capture_failure(error, stage="commit").payload()
    assert detail["windows_error"] == native
    assert detail["os_error"] == 13
    assert "PRIVATE" not in str(detail)
    assert validate_failure_detail(detail).payload() == detail


@pytest.mark.parametrize("expected", [True, False])
def test_real_extractor_preserves_closed_chain_and_expectation(expected):
    import urllib.error

    from yt_dlp.utils import ExtractorError

    from yt_downloader.failure_diagnostics import (
        capture_failure,
        validate_failure_detail,
    )

    cause = urllib.error.HTTPError("https://PRIVATE", 403, "PRIVATE", {}, None)
    error = ExtractorError("PRIVATE title", expected=expected, cause=cause)
    detail = capture_failure(error, stage="analysis").payload()
    assert detail["error_chain"] == "ExtractorError>HTTPError"
    assert detail["extractor_expected"] == ("yes" if expected else "no")
    assert detail["http_status"] == 403
    assert "PRIVATE" not in str(detail)
    assert validate_failure_detail(detail).payload() == detail


@pytest.mark.parametrize(
    "bad",
    [
        {"windows_error": True},
        {"windows_error": 65536},
        {"error_chain": "PRIVATE"},
        {"error_chain": ">".join(["OSError"] * 9)},
        {"extractor_expected": "PRIVATE"},
    ],
)
def test_rejects_unbounded_native_diagnostics(bad):
    from yt_downloader.failure_diagnostics import validate_failure_detail

    with pytest.raises(ValueError):
        validate_failure_detail(bad)
