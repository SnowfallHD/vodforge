"""Bounded failure explanations and next steps for the existing download surfaces."""

from collections.abc import Mapping
from typing import Self

from .cookie_inputs import available_cookie_browsers
from .export_planning import QUALITY_OPTIONS, SourceCopyUnavailable
from .failure_diagnostics import (
    FailureDiagnostic,
    SourceSelectionError,
    capture_failure,
    classify_failure,
)
from .models import DownloadJob, OutputType
from .thumbnail_network import UntrustedArtworkError

BROWSER_GUIDANCE = (
    "You can try Settings → YouTube access → Browser, then select your browser. "
    "Use a browser where you can watch this video."
)

# Same closed vocabulary as failure_diagnostics; no second failure classifier.
FAILURE_GUIDANCE = {
    "network": "The connection failed. Check your internet connection, then retry. If the site is unavailable, wait and try later.",
    "rate_limited": "The site is limiting requests. Wait before retrying; repeated retries may prolong the limit.",
    "authentication_required": f"The site requires access verification. {BROWSER_GUIDANCE}",
    "source_unavailable": "The source is unavailable. Open the link in your browser to check it. If it was removed, use another source.",
    "disk_full": "There is not enough free disk space. Free space on the output drive or choose another output folder, then retry.",
    "permission_denied": "A required file or folder could not be accessed. Check its permissions and close apps using it, or choose an output folder you can write to, then retry.",
    "transcoding": "Media conversion failed. Check Technical details, then retry once. If it repeats, use Support → Send feedback and include diagnostics.",
    "validation": "The output failed validation. Retry once with the same settings. If it repeats, use Support → Send feedback and include diagnostics. Technical details identifies the failed check.",
    "unknown": "The download could not finish. Check Library for a saved output before retrying. If it repeats, use Support → Send feedback and include diagnostics. See Technical details for the recorded cause.",
    "dependency_missing": "A required download component is unavailable. Check for updates in Settings. If the component is still missing, reinstall VODForge and retry.",
    "unsupported_format": "The source did not offer the requested format. Choose another format after checking the available streams in Preview.",
    "invalid_input": "The input could not be used. Check the source link or selected input file, correct it, then try again.",
    "output_conflict": "The output location conflicts with an existing file or an unsafe path. Choose another output folder and retry; keep existing files until you have checked them.",
    "source_restricted": "The site restricts access to this source. Check whether you can play it in your browser. If you have access, select that browser in Settings → YouTube access; otherwise use another source.",
    "provider_extraction": "The site's media information could not be read. Update VODForge and retry. If it repeats, use Support → Send feedback and include diagnostics.",
    "filesystem": "A required file or drive could not be read or written. Check that the drive is connected and the file exists; choose another output folder if needed, then retry.",
    "resource_exhausted": "The computer ran out of resources. Close other demanding apps, then retry. For video conversion, a lower output resolution may help.",
}


class DownloadErrorMessage(str):
    """Friendly terminal text carrying an approved recovery action."""

    action = "choose_output_folder"
    action_label = "Choose folder"
    code = "output_path_too_long"


class YouTubeAccessMessage(str):
    """Terminal text that offers to open Settings → YouTube access.

    The string is the summary for logs and run details. The attributes
    include step-by-step instructions for the recovery pop-up.
    """

    action = "open_youtube_access"
    action_label = "YouTube access"
    code = "youtube_access_required"
    # Named "heading", not "title", so str.title() keeps working.
    heading: str
    summary: str
    steps: tuple[str, ...]
    tip: str
    kept: str
    # What the setting is, for someone who has never opened it.
    about: str
    # The failure code that led here; recorded when the pop-up is shown.
    kind: str

    def __new__(
        cls,
        text: str,
        *,
        title: str = "",
        summary: str = "",
        steps: tuple[str, ...] = (),
        tip: str = "",
        kept: str = "",
        about: str = "",
        kind: str = "",
    ) -> Self:
        message = super().__new__(cls, text)
        message.heading = title
        message.summary = summary or (text if not title else "")
        message.steps = tuple(steps)
        message.tip = tip
        message.kept = kept
        message.about = about
        message.kind = kind
        return message

    def with_kept(self, count: int) -> "YouTubeAccessMessage":
        """The same message after a playlist kept some finished videos."""
        kept = (
            "1 finished video was kept."
            if count == 1
            else f"{count} finished videos were kept."
        )
        return YouTubeAccessMessage(
            f"{kept} {self}",
            title=self.heading,
            summary=self.summary,
            steps=self.steps,
            tip=self.tip,
            kept=kept,
            about=self.about,
            kind=self.kind,
        )

    def presentation(self) -> dict[str, object]:
        """Fields for the pop-up, in display order."""
        return {
            "title": self.heading or "YouTube needs a signed-in browser",
            "summary": self.summary,
            "kept": self.kept,
            "steps": list(self.steps),
            "tip": self.tip,
            "about": self.about,
            "kind": self.kind,
        }


# Failure codes and yt-dlp warnings meaning YouTube wants a signed-in browser.
ACCESS_CHALLENGE_CODES = frozenset({"bot_challenge", "login_required"})


def is_youtube_access_challenge(diagnostic: object) -> bool:
    """Whether a captured failure shows YouTube's sign-in or bot check."""
    if diagnostic is None:
        return False
    return (
        getattr(diagnostic, "failure_code", None) in ACCESS_CHALLENGE_CODES
        or getattr(diagnostic, "extractor_warning", None) == "bot_challenge"
    )


# YouTube refused to send the media. Often temporary, but signing in helps when
# it keeps happening.
REFUSED = "http_forbidden"
# YouTube only plays these for the right account. Other videos are unaffected.
ACCOUNT_CODES = frozenset(
    {"age_restricted", "members_only", "premium_only", "private_video"}
)
# YouTube is pushing back on this connection, so later videos fail the same way.
CONNECTION_BLOCKS = ACCESS_CHALLENGE_CODES | {REFUSED}


def youtube_access_need(diagnostic: object, *, youtube: bool) -> str:
    """The failure code that YouTube access can help with, or an empty string.

    ``youtube`` says whether the link is a YouTube one: other sites also refuse
    requests and restrict videos, and this setting is described for YouTube.
    """
    if is_youtube_access_challenge(diagnostic):
        code = getattr(diagnostic, "failure_code", None)
        return code if code == "login_required" else "bot_challenge"
    code = getattr(diagnostic, "failure_code", None)
    if not youtube or code not in ACCOUNT_CODES | {REFUSED}:
        return ""
    # A failed player check also ends in a refusal. An update fixes that one.
    if getattr(diagnostic, "extractor_warning", None) == "challenge_solving_failed":
        return ""
    return str(code)


def youtube_access_worth_offering(blocks: Mapping[str, int]) -> str:
    """The most useful problem to explain once a list has finished, if any.

    One refusal is often a blip, and playlists commonly hold a stranger's
    private video, so neither interrupts anyone by itself.
    """
    for code in ("bot_challenge", "login_required"):
        if blocks.get(code):
            return code
    if blocks.get(REFUSED, 0) >= 2:
        return REFUSED
    for code in ("age_restricted", "members_only", "premium_only"):
        if blocks.get(code):
            return code
    return ""


def youtube_rate_limit_message(diagnostic: object) -> str | None:
    """Wording for a video YouTube returned no media for while limiting requests.

    Without this the person is told no video exists and to change the access
    setting, when waiting is what helps.
    """
    if (
        getattr(diagnostic, "extractor_warning", None) != "rate_limited"
        or getattr(diagnostic, "format_count", None) != 0
    ):
        return None
    return (
        "YouTube is limiting requests from this connection, so it returned no media "
        "for this video. Wait a while before retrying; repeated retries can prolong "
        "the limit. " + VPN_TIP
    )


VPN_TIP = "Using a VPN? Turning it off for this download often helps too."


def youtube_player_check_message(diagnostic: object) -> str | None:
    """Wording for a video whose media YouTube hid behind a player check this
    version of yt-dlp could not solve.

    YouTube changes that check from time to time; the fix ships in a VODForge
    update. Signing in does not help, so this must not send the person to the
    YouTube access setting (which is what the generic "no video" wording did).
    """
    if getattr(diagnostic, "extractor_warning", None) != "challenge_solving_failed":
        return None
    if getattr(diagnostic, "failure_code", None) not in {
        "no_video_stream",
        "no_audio_stream",
        REFUSED,
    }:
        return None
    return (
        "YouTube changed how its player works, and this version of VODForge can't "
        "read this video yet. Signing in won't help. Check for updates in Settings, "
        "then retry; if no update is available yet, retry later."
    )


def youtube_formats_unavailable(facts: FailureDiagnostic | None) -> bool:
    """An empty response with a player warning, not a missing quality or audio track."""
    return (
        facts is not None
        and facts.stage == "analysis"
        and facts.failure_code == "no_video_stream"
        and facts.extractor_warning == "po_token_required"
        and facts.format_list_state == "empty"
        and facts.raw_format_count == 0
    )


def youtube_formats_message(count: int = 1) -> str:
    target = "this video" if count == 1 else f"{count} videos in a row"
    stopped = " VODForge stopped before the rest." if count > 1 else ""
    return (
        f"YouTube returned no video formats for {target}.{stopped} "
        "Check for updates in Settings. If you're up to date, wait a while, "
        "then choose Retry."
    )


def known_youtube_cause_message(diagnostic: object) -> str | None:
    """A specific explanation when the diagnostic shows why YouTube gave no media."""
    return youtube_rate_limit_message(diagnostic) or youtube_player_check_message(
        diagnostic
    )


# Title and explanation for one video.
_ACCESS_COPY = {
    "bot_challenge": (
        "YouTube wants to confirm you're not a bot",
        "VODForge couldn't read this video.",
    ),
    "login_required": (
        "YouTube wants you to sign in",
        "VODForge couldn't read this video without an account.",
    ),
    REFUSED: (
        "YouTube keeps refusing downloads",
        "YouTube refused the last two downloads (HTTP 403).",
    ),
    "age_restricted": (
        "This video is age-restricted",
        "YouTube only plays it for signed-in accounts that are old enough.",
    ),
    "members_only": (
        "This video is for channel members",
        "YouTube only plays it for accounts that joined the channel.",
    ),
    "premium_only": (
        "This video needs YouTube Premium",
        "YouTube only plays it for accounts with Premium.",
    ),
    "private_video": (
        "This video is private",
        "YouTube only plays it for accounts its owner shared it with.",
    ),
}
ABOUT_ACCESS = (
    "YouTube access lets VODForge use a browser where you're already signed in to "
    "YouTube, so it can download videos you can watch there."
)
_KEEPS_SAVED = "Retry. Videos you already saved won't download again."


def _access_steps(kind: str, *, cookies_on: bool, several: bool) -> tuple[str, ...]:
    """What to do next, naming only browsers VODForge can read on this computer."""
    account = kind in ACCOUNT_CODES
    plays = "these videos" if several else "this video"
    firefox_only = available_cookie_browsers() == ["Firefox"]
    if firefox_only:
        # Windows: the other browsers lock their sign-in, so choosing one of them
        # is a dead end. A cookies.txt file works with any browser.
        signed_in = "Firefox if you're signed in to YouTube there"
        pick = f"Pick {signed_in}. Otherwise, use cookies.txt."
        another = "use cookies.txt from another browser where you're signed in"
    else:
        signed_in = "a browser where you're signed in to YouTube"
        pick = f"Pick {signed_in}."
        another = (
            "pick another browser where you're signed in to YouTube, or use cookies.txt"
        )
    if account and not firefox_only:
        pick = f"Pick a browser where you're signed in and can play {plays}."
    retry = _KEEPS_SAVED if several else "Retry the download."
    if account and cookies_on:
        return (
            f"Check that the account you're using can play {plays} on YouTube.",
            f"If it can't, open YouTube access and {another}.",
            retry,
        )
    if cookies_on:
        # Signing in is already on, so asking for it again would not help.
        return (
            "Wait a few minutes, then retry. YouTube can limit signed-in accounts too.",
            f"If it happens again, open YouTube access and {another}.",
        )
    if kind == REFUSED:
        return (
            "Wait a few minutes, then retry. This often clears by itself.",
            "If it happens again, open YouTube access and choose Browser.",
            pick,
        )
    return ("Open YouTube access and choose Browser.", pick, retry)


def youtube_access_message(
    *,
    kind: str = "bot_challenge",
    cookies_on: bool = False,
    stopped_after: int | None = None,
    blocks: Mapping[str, int] | None = None,
) -> YouTubeAccessMessage:
    """Explain what YouTube wants and the setting that usually helps.

    ``stopped_after`` describes a list that ended early. ``blocks`` describes one
    that finished with some videos blocked along the way.
    """
    title, summary = _ACCESS_COPY[kind]
    several = bool(stopped_after or blocks)
    if stopped_after:
        if kind == REFUSED:
            summary = (
                f"YouTube refused {stopped_after} videos in a row (HTTP 403), so "
                "VODForge stopped the list."
            )
        else:
            summary = (
                f"This happened on {stopped_after} videos in a row, so VODForge "
                "stopped the list."
            )
    elif blocks:
        if kind in ACCOUNT_CODES:
            count = sum(blocks.get(code, 0) for code in ACCOUNT_CODES)
            title = "Some videos need a signed-in account"
            summary = (
                "1 video is limited to certain accounts, so it wasn't saved."
                if count == 1
                else f"{count} videos are limited to certain accounts, so they "
                "weren't saved."
            )
        else:
            count = sum(blocks.get(code, 0) for code in CONNECTION_BLOCKS)
            summary = (
                "YouTube blocked 1 video in this list."
                if count == 1
                else f"YouTube blocked {count} videos in this list."
            )
    steps = _access_steps(kind, cookies_on=cookies_on, several=several)
    tip = "" if kind in ACCOUNT_CODES else VPN_TIP
    if stopped_after and kind == REFUSED:
        text = (
            f"{summary} Wait a few minutes, then retry. "
            "If it happens again, review Settings → YouTube access."
        )
    else:
        text = " ".join(
            part
            for part in (
                f"{title}.",
                summary,
                "In Settings → YouTube access:",
                *steps,
                tip,
            )
            if part
        )
    return YouTubeAccessMessage(
        text,
        title=title,
        summary=summary,
        steps=steps,
        tip=tip,
        about="" if cookies_on else ABOUT_ACCESS,
        kind=kind,
    )


def _output_path_budget_error(error: object) -> object | None:
    # Import lazily: app composes this presenter and owns the typed path error.
    from .download_service import OutputPathBudgetError

    seen: set[int] = set()
    pending = [error]
    while pending and len(seen) < 8:
        current = pending.pop(0)
        if id(current) in seen:
            continue
        seen.add(id(current))
        if isinstance(current, OutputPathBudgetError):
            return current
        for name in ("error", "__cause__", "__context__"):
            nested = getattr(current, name, None)
            if isinstance(nested, BaseException):
                pending.append(nested)
    return None


RETRY_ACTIONS = {
    "access": "YouTube access",
    "update": "Check for updates",
    "folder": "Choose folder",
    "artwork": "Retry without artwork",
    "source": "Review source",
    "preview": "Review tracks",
    "settings": "Retry settings",
}


def saved_retry_hint(value: object) -> str:
    """Older or unrecognized records always retain ordinary manual recovery."""
    if isinstance(value, str) and (value in RETRY_ACTIONS or value in QUALITY_OPTIONS):
        return value
    return ""


_BROWSER_COOKIES_UNREADABLE = (
    "Your browser's sign-in information could not be read. Close the browser and "
    "retry, or select another browser where you can play the video in Settings → "
    "YouTube access. You can also provide cookies.txt."
)


def _browser_cookies_denied(error: object, facts: FailureDiagnostic) -> bool:
    """A browser locked its cookie database; the output folder is not involved.

    The system reports both as a permission error. A path can contain the word
    "cookies" too, so only the extractor's own wording counts.
    """
    if (
        facts.reason != "permission_denied"
        or facts.failure_code != "cookies_unavailable"
    ):
        return False
    current = error if isinstance(error, BaseException) else None
    for _ in range(8):
        if current is None:
            return False
        text = "" if isinstance(current, OSError) else str(current)[:16384].lower()
        if "cookie database" in text or "cookies database" in text:
            return True
        current = current.__cause__ or current.__context__
    return False


def recovery_hint(
    error: Exception, facts: FailureDiagnostic, *, youtube: bool = False
) -> str:
    """Hints open review controls. Never infer access or change output from provider text."""
    if isinstance(error, UntrustedArtworkError):
        return "artwork"
    if _browser_cookies_denied(error, facts):
        return "access"
    if facts.reason in {
        "disk_full",
        "output_conflict",
        "permission_denied",
    } or _output_path_budget_error(error):
        return "folder"
    if facts.failure_code == "cookies_unavailable" or youtube_access_need(
        facts, youtube=youtube
    ):
        return "access"
    if facts.reason in {"rate_limited", "network"} or youtube_rate_limit_message(facts):
        return ""
    if (
        (youtube and youtube_formats_unavailable(facts))
        or youtube_player_check_message(facts)
        or facts.reason == "dependency_missing"
    ):
        return "update"
    if facts.reason == "authentication_required":
        return "access"
    if facts.reason == "filesystem":
        return "folder"
    if isinstance(error, SourceSelectionError):
        if error.alternative_quality in QUALITY_OPTIONS:
            return error.alternative_quality
        if not error.selection_dimensions and "audio track" in str(error):
            return "preview"
        if facts.format_count == 0 or facts.video_format_count == 0:
            return "source"
        return "settings"
    if facts.reason in {"invalid_input", "source_unavailable", "source_restricted"}:
        return "source"
    if facts.reason == "unsupported_format":
        return "settings"
    return ""


def retry_action_label(hint: str) -> str:
    if hint in QUALITY_OPTIONS:
        return "Review " + hint.partition(" ")[0]
    return RETRY_ACTIONS.get(hint, "")


_SUBTITLE_LIMIT = {
    "original": "The site is limiting requests for original captions.",
    "translated": "The site is limiting requests for translated subtitles.",
    "": "The site is limiting requests for subtitles.",
}


def _subtitle_limit_message(role: str) -> str:
    return (
        f"{_SUBTITLE_LIMIT[role]} No video was saved. "
        "Wait before retrying, or choose different captions under Retry."
    )


def saved_failure_message(message: str) -> str:
    """Present older subtitle failures without rewriting their saved evidence."""
    if message.startswith("The site rate-limited the selected subtitles"):
        return _subtitle_limit_message("")
    return message


def caption_retry_choices(job: DownloadJob) -> list[str]:
    """Offer only changes that can help the affected track."""
    # Paused or partial selections must resume with their saved settings.
    if (
        job.terminal_status != "Failed"
        or job.output_type is not OutputType.MP4
        or not job.include_captions
        or job.batch_mode
        or job.playlist_selection is not None
    ):
        return []
    message = saved_failure_message(job.terminal_message)
    if message.startswith(
        (_SUBTITLE_LIMIT["original"], "Original-language captions could not")
    ):
        return ["none"]
    if message.startswith(
        (
            _SUBTITLE_LIMIT[""],
            _SUBTITLE_LIMIT["translated"],
            "The selected translation is unavailable",
            "Selected translated subtitles",
            "Selected subtitle language could not",
            "Selected subtitle tracks could not",
        )
    ):
        return ["original", "none"] if job.translated_subtitle_language else ["none"]
    return []


def download_error_message(error: object, *, subtitle_role: str = "") -> str:
    """Pair every known category and unknown failure with a bounded next step."""
    path_error = _output_path_budget_error(error)
    if path_error is not None:
        return DownloadErrorMessage(str(path_error))
    if isinstance(error, SourceCopyUnavailable):
        return SourceCopyUnavailable.message
    if isinstance(error, UntrustedArtworkError):
        return UntrustedArtworkError.message
    text = str(error)[:16384].lower()
    diagnostic = capture_failure(error) if isinstance(error, BaseException) else None
    reason = diagnostic.reason if diagnostic is not None else classify_failure(text)
    if reason == "dependency_missing":
        if "ffprobe is required" in text:
            purpose = "downloaded captions" if "captions" in text else "media files"
            return f"FFprobe is unavailable. VODForge needs it to verify {purpose}. Check for updates in Settings, then retry."
        if "ffmpeg is required" in text:
            return "FFmpeg is unavailable. VODForge needs it to create the output file. Check for updates in Settings, then retry."
        if "yt-dlp import failed" in text:
            return "VODForge could not load its download engine (yt-dlp). Check for updates in Settings, then retry."
    if "subtitles" in text and reason == "rate_limited":
        return _subtitle_limit_message(subtitle_role)
    if "selected translated subtitles are unavailable" in text:
        return (
            "The selected translation is unavailable or its source language could not "
            "be verified. No output was committed. Choose Change settings to select "
            "another language or turn translated subtitles Off for this run."
        )
    # Machine evidence takes priority over ambiguous provider wording.
    if "could not reset the batch failure report" in text and reason != "disk_full":
        return "Could not reset the batch failure report. Check that the log folder is writable, then retry."
    # A known missing cookie store needs access-source recovery, not an output
    # folder change. Keep stronger disk/resource/network evidence authoritative.
    if (
        diagnostic is not None
        and diagnostic.failure_code == "cookies_unavailable"
        and diagnostic.cookie_failure == "database_missing"
        and reason in {"filesystem", "authentication_required", "unknown"}
    ):
        return (
            "The selected browser's cookie database could not be found. "
            "In Settings → YouTube access, choose an installed browser where you "
            "can play the video, or provide cookies.txt. If the video needs no "
            "sign-in, choose Public."
        )
    if diagnostic is not None and _browser_cookies_denied(error, diagnostic):
        return _BROWSER_COOKIES_UNREADABLE
    if diagnostic is not None and diagnostic.failure_code == "http_forbidden":
        # Not a reading problem that an app update fixes: the site refused the
        # request, which is usually temporary.
        return (
            "The site refused this download (HTTP 403). This is often temporary: "
            "wait a few minutes, then retry. If it keeps happening: " + BROWSER_GUIDANCE
        )
    if (
        diagnostic is not None
        and reason != "unknown"
        and (diagnostic.os_error is not None or diagnostic.http_status is not None)
    ):
        return FAILURE_GUIDANCE[reason]
    if reason in {"disk_full", "permission_denied", "filesystem", "resource_exhausted"}:
        return FAILURE_GUIDANCE[reason]
    if any(
        term in text
        for term in (
            "h264_nvenc",
            "cannot load nvcuda",
            "required nvenc api",
            "no nvenc capable devices",
        )
    ):
        return "NVIDIA encoding failed. In Settings, turn off Use NVIDIA NVENC for MP4 encoding and retry with CPU encoding. To use NVIDIA again, update your graphics driver and check that your GPU supports NVENC. Technical details contains the encoder's error."
    if "only an hdr video source" in text:
        return "This video is only available in HDR. Choose a video with an SDR version for these MP4 presets, then retry."
    if "no valid" in text and "output" in text:
        return "No valid output was produced. Review each failed item's reason and next step in Technical details, then retry the failed sources."
    if "could not copy chrome cookie database" in text or "issues/7271" in text:
        return _BROWSER_COOKIES_UNREADABLE
    if any(
        term in text
        for term in ("confirm your age", "age-restricted", "age restricted")
    ):
        return f"YouTube requires age verification for this video. {BROWSER_GUIDANCE}"
    if "sign in to confirm" in text or "confirm you're not a bot" in text:
        return youtube_access_message()
    if "did not return the requested playlist item" in text:
        return (
            "YouTube did not confirm that it found this video, so nothing was saved. "
            "Check the video's link in your browser before trying again."
        )
    if any(
        message in text
        for message in (
            "selected audio track is no longer available",
            "ambiguous audio tracks",
            "audio choice belongs to a different video",
        )
    ):
        return (
            "The source could not confirm your chosen audio track. Nothing was saved. "
            "Preview the video again in Forge to choose an available track."
        )
    if (
        isinstance(error, SourceSelectionError)
        and error.alternative_quality in QUALITY_OPTIONS
    ):
        quality = error.alternative_quality.partition(" ")[0]
        return (
            f"The requested video stream had no usable audio. A {quality} version with sound was available. "
            f"Review {quality} for this download or keep your original settings."
        )
    if "no usable audio source" in text:
        if diagnostic is not None and diagnostic.format_count == 0:
            return (
                "No downloadable audio was available because YouTube returned no media "
                "formats. Check that the video plays in your browser before trying again."
            )
        if diagnostic is not None and diagnostic.format_count:
            return (
                "YouTube returned media formats, but none had usable audio. "
                "Check that the video has sound before trying again."
            )
        return (
            "No downloadable audio was available for this link. "
            "Check that the video plays in your browser before trying again."
        )
    if "no video formats" in text or "no usable video source" in text:
        return f"No downloadable video was available for this link. {BROWSER_GUIDANCE}"
    if "requested format is not available" in text:
        return "The site no longer offers the selected stream. Preview the link again to see which formats are available."
    return FAILURE_GUIDANCE[reason]


def technical_download_error(error: object) -> str:
    """Retain bounded redacted causes, including wrapped/provider/process errors."""
    from .support_diagnostics import redact_line

    reason = (
        capture_failure(error).reason
        if isinstance(error, BaseException)
        else classify_failure(str(error))
    )
    rows = [f"Failure category: {reason}"]
    pending = [error]
    seen: set[int] = set()
    while pending and len(seen) < 4:
        current = pending.pop(0)
        if id(current) in seen:
            continue
        seen.add(id(current))
        # CalledProcessError.__str__ includes the whole command. Keep the exit
        # status and stderr instead, without copying command arguments.
        exit_code = getattr(current, "returncode", None)
        message = (
            f"Process exited with status {exit_code}"
            if isinstance(exit_code, int)
            else str(current).strip()
        )
        rows.append(
            f"Failure details: {type(current).__name__}: "
            + (
                "\n".join(redact_line(line) for line in message[:4096].splitlines()[:4])
                or "No further error detail was provided."
            )
        )
        stderr = getattr(current, "stderr", None)
        if isinstance(stderr, bytes):
            stderr = stderr.decode("utf-8", errors="replace")
        if isinstance(stderr, str) and stderr.strip():
            rows.extend(redact_line(line) for line in stderr[-2048:].splitlines()[-3:])
        for attribute in ("__cause__", "__context__", "cause", "reason"):
            nested = getattr(current, attribute, None)
            if isinstance(nested, BaseException):
                pending.append(nested)
        exc_info = getattr(current, "exc_info", None)
        if (
            isinstance(exc_info, tuple)
            and len(exc_info) == 3
            and isinstance(exc_info[1], BaseException)
        ):
            pending.append(exc_info[1])
    detail = "\n".join(rows)[:3400]
    return f"{detail}\nNext step: {download_error_message(error)}"
