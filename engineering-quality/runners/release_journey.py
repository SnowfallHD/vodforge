"""Drive one packaged VODForge app through the pre-release journey, unattended.

Runs on the machine under test (Apple silicon Mac, Intel Mac or Windows PC) and
operates the real app through the operating system's accessibility interface
(macOS Accessibility / Windows UI Automation): controls are found by their
accessible names and pressed or typed into, exactly as assistive technology
does. Nothing inside the app is replaced or called directly.

Journey (each step records pass/fail, timings and a window screenshot):

1. launch        - fresh isolated profile, window appears, first-run popups closed
2. interrupt     - start a slow local download, then hard-kill the app mid-transfer
3. relaunch      - the interrupted run comes back as Paused/Retry
4. not_blocked   - a NEW download starts and completes while that run is held
5. resume        - the interrupted run resumes and completes
6. youtube_mp4 / youtube_mp3 - a real YouTube video downloads in both formats
7. original_audio - the exported audio packets match the source track
8. segment_retry - recovered audio and video match an uninterrupted export
9. reopen        - normal quit, relaunch, Library shows the saved items
10. segment_missing - a permanently missing segment fails without a saved export
11. failure_report - inspect the optional report, then cancel without submitting

Every saved file is checked with the app's own bundled ffprobe.

    python engineering-quality/runners/release_journey.py \
        --app /Applications/VODForge.app --output journey-result

Telemetry is disabled and all state lives under the output folder; the user's
real profile and Downloads are never touched.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shutil
import signal
import subprocess
import sys
import time
import traceback
from collections.abc import Callable
from pathlib import Path
from typing import Any, ClassVar

HARNESS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HARNESS))
sys.path.insert(0, str(HARNESS.parent))

from quality_harness.e2e_provenance import same_windows_hwnd
from quality_harness.fault_server import MIDDLE_SEGMENT_ROUTE, FixtureHTTPServer
from quality_harness.fixtures import generate_fixtures

from yt_downloader.history import sanitize_durable_url

# Short, public, long-standing YouTube upload used by earlier QA rounds.
DEFAULT_YOUTUBE_URL = "https://www.youtube.com/watch?v=jNQXAC9IVRw"
# Prompts a user would dismiss: welcome tour, social invitation, rating request
# (shown after three completed downloads, once the app is idle) and What's New.
FIRST_RUN_DISMISS = (
    "Get started",
    "Start using VODForge",
    "Skip tour",
    "Not now",
    "No thanks",
    "Close What’s new",
)
# The link field's accessible name. 0.3.1 and earlier used the placeholder, and
# the update journeys drive both an older release and the candidate.
URL_FIELD = ("Video or playlist link", "Paste a video URL")
MEDIA_SUFFIXES = {".mp4", ".mp3", ".m4a", ".opus", ".webm"}


class JourneyError(RuntimeError):
    pass


def wait_for(
    check: Callable[[], Any], timeout: float, what: str, interval: float = 0.5
):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = check()
        if value:
            return value
        time.sleep(interval)
    raise JourneyError(f"Timed out after {timeout:.0f}s waiting for {what}")


# --- Platform drivers -------------------------------------------------------


class MacDriver:
    """macOS Accessibility. Reads only the VODForge window, never the menu bar."""

    source: Path | None = None  # Development: run main.py from this checkout.
    arch: str | None = None  # Run a universal app as this architecture.

    def __init__(self) -> None:
        import ApplicationServices as ax

        if not ax.AXIsProcessTrusted():
            raise JourneyError(
                "This process needs Accessibility permission "
                "(System Settings > Privacy & Security > Accessibility)."
            )
        self.ax = ax
        self.process: subprocess.Popen | None = None
        self.app = None

    def command(self, app: Path) -> list[str]:
        if self.source is not None:
            return [sys.executable, str(self.source / "main.py")]
        binary = [str(app / "Contents/MacOS/VODForge")]
        # arch replaces itself with the app, so the PID stays the app's.
        return ["/usr/bin/arch", f"-{self.arch}", *binary] if self.arch else binary

    def translated(self) -> bool | None:
        """Whether the running app is Intel code under Rosetta (P_TRANSLATED)."""
        if self.process is None or self.process.poll() is not None:
            return None
        out = subprocess.run(
            ["/bin/ps", "-o", "flags=", "-p", str(self.process.pid)],
            capture_output=True,
            check=False,
            text=True,
        ).stdout.strip()
        return bool(int(out, 16) & 0x20000) if out else None

    def helper(self, app: Path, name: str) -> Path:
        if self.source is not None:
            return Path(shutil.which(name) or name)
        for folder in ("Frameworks", "Resources", "MacOS"):
            candidate = app / "Contents" / folder / name
            if candidate.is_file():
                return candidate
        return app / "Contents/Frameworks" / name

    def launch(self, app: Path, env: dict[str, str], log: Path) -> None:
        handle = log.open("ab")
        self.process = subprocess.Popen(
            self.command(app),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=handle,
            stderr=handle,
            start_new_session=True,
        )
        self.app = self.ax.AXUIElementCreateApplication(self.process.pid)

    def _attr(self, element, name):
        error, value = self.ax.AXUIElementCopyAttributeValue(element, name, None)
        return value if error == 0 else None

    def windows(self) -> list:
        """All app windows, the main window first (popups can be separate)."""
        windows = list(self._attr(self.app, "AXWindows") or [])
        main = self._attr(self.app, "AXMainWindow")
        if main is not None and main in windows:
            windows.remove(main)
            windows.insert(0, main)
        return windows

    def window(self):
        windows = self.windows()
        return windows[0] if windows else None

    def _walk(self, element, depth=0):
        yield element
        if depth < 40:
            for child in self._attr(element, "AXChildren") or []:
                yield from self._walk(child, depth + 1)

    def _label(self, element) -> str:
        for name in ("AXTitle", "AXDescription", "AXValue"):
            value = self._attr(element, name)
            if isinstance(value, str) and value:
                return value
        return ""

    def find(self, role: str, names: tuple[str, ...]):
        for window in self.windows():
            for element in self._walk(window):
                if (
                    self._attr(element, "AXRole") == role
                    and self._label(element) in names
                    and self._attr(element, "AXEnabled") is not False
                ):
                    return element
        return None

    def texts(self) -> list[str]:
        return [self._label(e) for window in self.windows() for e in self._walk(window)]

    def describe(self) -> list[dict[str, str]]:
        return [
            {"type": str(self._attr(e, "AXRole")), "name": self._label(e)}
            for window in self.windows()
            for e in self._walk(window)
        ]

    def press(self, element) -> None:
        status = self.ax.AXUIElementPerformAction(element, "AXPress")
        if status != 0:
            raise JourneyError(f"Accessibility press failed ({status})")

    def set_text(self, element, text: str) -> None:
        self.ax.AXUIElementSetAttributeValue(element, "AXFocused", True)
        self.ax.AXUIElementSetAttributeValue(element, "AXValue", text)

    def text_of(self, element) -> str:
        value = self._attr(element, "AXValue")
        return value if isinstance(value, str) else ""

    def checked(self, element) -> bool:
        value = self._attr(element, "AXValue")
        if value not in (0, 1):
            raise JourneyError(f"Unreadable checkbox value: {value!r}")
        return bool(value)

    def screenshot(self, path: Path) -> bool:
        import Quartz

        assert self.process is not None
        # None without Screen Recording permission (for example over SSH).
        for info in (
            Quartz.CGWindowListCopyWindowInfo(
                Quartz.kCGWindowListOptionOnScreenOnly, Quartz.kCGNullWindowID
            )
            or []
        ):
            if (
                info.get("kCGWindowOwnerPID") == self.process.pid
                and info.get("kCGWindowLayer") == 0
            ):
                result = subprocess.run(
                    [
                        "/usr/sbin/screencapture",
                        "-x",
                        "-o",
                        f"-l{info['kCGWindowNumber']}",
                        str(path),
                    ],
                    stderr=subprocess.DEVNULL,
                    check=False,
                )
                return result.returncode == 0 and path.exists()
        return False

    def close(self) -> None:
        window = self.window()
        button = self._attr(window, "AXCloseButton") if window is not None else None
        if button is None:
            raise JourneyError("Window close button not found")
        self.press(button)

    def kill(self) -> None:
        assert self.process is not None
        os.killpg(self.process.pid, signal.SIGKILL)


class WindowsDriver:
    """Windows UI Automation through pywinauto."""

    # Controls whose macOS accessible name comes from a placeholder have no UIA
    # name; match them by the QML objectName at the end of their automation ID.
    OBJECT_NAMES: ClassVar[dict[str, str]] = {
        **dict.fromkeys(URL_FIELD, "forgeUrlInput"),
        # Not "Close": that is also the window's own title-bar button.
        "fileActionDismissButton": "fileActionDismissButton",
    }

    def __init__(self) -> None:
        from pywinauto import Application, keyboard

        self.Application = Application
        self.keyboard = keyboard
        self.process: subprocess.Popen | None = None
        self.app = None
        self.qa_window_identity: tuple[Path, Path, str, str] | None = None

    @staticmethod
    def executable(app: Path) -> Path:
        return app / "VODForge.exe"

    @staticmethod
    def helper(app: Path, name: str) -> Path:
        for candidate in (app / "_internal" / f"{name}.exe", app / f"{name}.exe"):
            if candidate.is_file():
                return candidate
        return app / "_internal" / f"{name}.exe"

    @staticmethod
    def _label(element) -> str:
        return element.window_text()

    def launch(self, app: Path, env: dict[str, str], log: Path) -> None:
        self.qa_window_identity = None
        if env.get("VODFORGE_QUALITY_E2E") == "1":
            root = Path(env["VODFORGE_QUALITY_E2E_ISOLATION_ROOT"]).resolve(strict=True)
            tmp = Path(env["TMP"]).resolve(strict=True)
            if tmp != root and tmp.is_relative_to(root):
                self.qa_window_identity = (
                    self.executable(app).resolve(strict=True),
                    tmp,
                    env["VODFORGE_QUALITY_E2E_SESSION_NONCE"],
                    env["VODFORGE_QUALITY_E2E_WINDOW_TOKEN"],
                )
        handle = log.open("ab")
        self.process = subprocess.Popen(
            [str(self.executable(app))],
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=handle,
            stderr=handle,
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
        )
        self.app = self.Application(backend="uia")
        wait_for(self._connect, 60, "UI Automation connection")

    def _connect(self) -> bool:
        try:
            self.app.connect(process=self.process.pid, timeout=1)
            return True
        except Exception:  # noqa: BLE001 - window not there yet
            return False

    def windows(self):
        from win32gui import GetClassName

        try:
            windows = self.app.windows()
            if not windows and self.process is not None:
                # After a popup closes, the connected application can briefly
                # list no windows; ask the desktop for this process's windows.
                from pywinauto import Desktop

                windows = Desktop(backend="uia").windows(process=self.process.pid)
            # Qt's native top-level windows have a QWindow class. The common
            # file picker has the app's PID too, but can expose unrelated files.
            return [
                window
                for window in windows
                if window.process_id() == self.process.pid
                and window.is_visible()
                and "QWindow" in GetClassName(window.handle)
            ]
        except Exception:  # noqa: BLE001 - process exiting
            return []

    def window(self):
        from win32gui import GetForegroundWindow

        windows = self.windows()
        foreground = GetForegroundWindow()
        for window in windows:
            if same_windows_hwnd(window.handle, foreground):
                return window
        if (
            self.qa_window_identity
            and self.process is not None
            and self.process.poll() is None
        ):
            from quality_harness.e2e_provenance import attested_qt_window

            for window in windows:
                if window.process_id() == self.process.pid and attested_qt_window(
                    window.window_text(), self.process.pid, *self.qa_window_identity
                ):
                    return window
        return next(
            (window for window in windows if window.window_text() == "VODForge"), None
        )

    def find(self, role: str, names: tuple[str, ...]):
        window = self.window()
        if window is None:
            return None
        control = {
            "AXButton": "Button",
            "AXTextField": "Edit",
            "AXCheckBox": "CheckBox",
        }[role]
        object_names = {self.OBJECT_NAMES[n] for n in names if n in self.OBJECT_NAMES}
        for element in window.descendants(control_type=control):
            automation_id = element.element_info.automation_id or ""
            if (
                (
                    element.window_text() in names
                    or automation_id.rsplit(".", 1)[-1] in object_names
                )
                and element.is_visible()
                and element.is_enabled()
            ):
                return element
        return None

    def checked(self, element) -> bool:
        value = element.get_toggle_state()
        if value not in (0, 1):
            raise JourneyError(f"Unreadable checkbox value: {value!r}")
        return bool(value)

    def texts(self) -> list[str]:
        window = self.window()
        if window is None:
            return []
        return [e.window_text() for e in window.descendants()]

    def describe(self) -> list[dict[str, str]]:
        rows = []
        for window in self.windows():
            rows.append({"window": window.window_text(), "class": window.class_name()})
            for e in window.descendants():
                info = e.element_info
                rows.append(
                    {
                        "type": info.control_type,
                        "name": info.name,
                        "id": info.automation_id,
                    }
                )
        return rows

    def press(self, element) -> None:
        from pywinauto import Desktop, mouse
        from win32gui import GetAncestor, GetForegroundWindow, WindowFromPoint

        window = self.window()
        if (
            window is None
            or self.process is None
            or window.process_id() != self.process.pid
            or element.process_id() != self.process.pid
        ):
            raise JourneyError("The control does not belong to the running QA app")
        window.set_focus()
        wait_for(
            lambda: same_windows_hwnd(GetForegroundWindow(), window.handle),
            5,
            "the owned QA window to come to the foreground",
        )
        desktop = Desktop(backend="uia")

        def owned_point():
            if not same_windows_hwnd(GetForegroundWindow(), window.handle):
                return None
            rect = element.rectangle()
            point = rect.mid_point()
            target = (point.x, point.y)
            if not same_windows_hwnd(
                GetAncestor(WindowFromPoint(target), 2), window.handle
            ):
                return None
            # A modal, animation or DPI transition can leave the old rectangle
            # over a different control in the same HWND.
            hit = desktop.from_point(*target)
            for _ in range(12):
                if hit is None or hit.process_id() != self.process.pid:
                    return None
                if hit.element_info == element.element_info:
                    return target
                hit = hit.parent()
            return None

        target = wait_for(owned_point, 5, "the visible control to own its click point")
        mouse.click(coords=target)

    def set_text(self, element, text: str) -> None:
        from win32gui import GetForegroundWindow

        window = self.window()
        if (
            window is None
            or element.process_id() != self.process.pid
            or not window.is_enabled()
        ):
            raise JourneyError("The edit control is unavailable in the tested app")
        window.set_focus()
        wait_for(
            lambda: same_windows_hwnd(GetForegroundWindow(), window.handle),
            5,
            "the active QA edit window",
        )
        # Use the edit field's UI Automation ValuePattern. The next button and
        # actual metadata preview independently verify the app received the URL.
        element.set_edit_text(text)
        wait_for(
            lambda: self.text_of(element) == text,
            5,
            "the edit control to accept the text",
        )

    def text_of(self, element) -> str:
        return element.get_value() or ""

    def screenshot(self, path: Path) -> bool:
        window = self.window()
        if window is None:
            return False
        from quality_harness.e2e_provenance import capture_windows_window

        capture_windows_window(
            window.handle, self.process.pid, window.window_text(), path
        )
        return True

    def close(self) -> None:
        window = self.window()
        if window is None:
            raise JourneyError("Window not found")
        window.close()

    def kill(self) -> None:
        assert self.process is not None
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(self.process.pid)], check=False
        )


# --- Journey ----------------------------------------------------------------


class Journey:
    def __init__(self, app: Path, output: Path, youtube_url: str) -> None:
        self.app = app.resolve()
        self.output = output.resolve()
        self.youtube_url = youtube_url
        self.driver = WindowsDriver() if sys.platform == "win32" else MacDriver()
        self.home = self.output / "home"
        self.downloads = self.home / "Downloads"
        self.steps: list[dict[str, Any]] = []
        self.server: FixtureHTTPServer | None = None
        self.ffmpeg = self.driver.helper(self.app, "ffmpeg")
        self.ffprobe = self.driver.helper(self.app, "ffprobe")

    # Environment -------------------------------------------------------
    def environment(self) -> dict[str, str]:
        env = os.environ.copy()
        tmp = self.output / "tmp"
        for folder in (self.home, tmp, self.downloads):
            folder.mkdir(parents=True, exist_ok=True)
        env.update(
            HOME=str(self.home),
            TMPDIR=str(tmp),
            TMP=str(tmp),
            TEMP=str(tmp),
            XDG_DATA_HOME=str(self.home / ".local/share"),
            VODFORGE_DISABLE_TELEMETRY="1",
        )
        if sys.platform == "win32":
            env.update(
                USERPROFILE=str(self.home),
                LOCALAPPDATA=str(self.home / "AppData/Local"),
                APPDATA=str(self.home / "AppData/Roaming"),
            )
        for name in ("VODFORGE_QUALITY_E2E", "VODFORGE_QA_PREVIEW_TELEMETRY"):
            env.pop(name, None)
        return env

    # Helpers -----------------------------------------------------------
    def saved_media(self) -> list[Path]:
        if not self.downloads.exists():
            return []
        return sorted(
            p
            for p in self.downloads.rglob("*")
            if p.is_file()
            and p.suffix.lower() in MEDIA_SUFFIXES
            and ".vfstage" not in p.parts
        )

    def probe(self, path: Path) -> dict[str, Any]:
        result = subprocess.run(
            [
                str(self.ffprobe),
                "-v",
                "error",
                "-show_entries",
                "format=duration:stream=codec_type,codec_name",
                "-of",
                "json",
                str(path),
            ],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        if result.returncode != 0:
            raise JourneyError(
                f"ffprobe rejected {path.name}: {result.stderr.strip()[:200]}"
            )
        data = json.loads(result.stdout)
        streams = sorted({s.get("codec_type", "") for s in data.get("streams", [])})
        return {
            "file": path.name,
            "bytes": path.stat().st_size,
            "duration": round(float(data.get("format", {}).get("duration", 0) or 0), 2),
            "streams": streams,
            "audio_codecs": [
                stream.get("codec_name", "")
                for stream in data.get("streams", [])
                if stream.get("codec_type") == "audio"
            ],
        }

    def history(self) -> list[dict[str, Any]]:
        path = next(self.home.rglob("download-history.json"), None)
        if path is None:
            return []
        data = json.loads(path.read_text("utf-8"))
        return data.get("items", []) if isinstance(data, dict) else data

    def committed_export(self, url: str, label: str, timeout: float = 240) -> Path:
        before = self.saved_media()
        self.submit(url, format_label=label)
        return self.wait_for_export(before, url, label, timeout)

    def stream_hashes(
        self, path: Path, *, original_audio: bool = False
    ) -> dict[str, str]:
        """Hash decoded video and audio, or the compressed packets for a stream copy."""
        hashes = {}
        for kind in ("a",) if original_audio else ("v", "a"):
            # The per-file hash muxer has the same output on both bundled FFmpeg
            # versions. Hash one mapped stream so audio and video stay independent.
            output = subprocess.run(
                [
                    str(self.ffmpeg),
                    "-nostdin",
                    "-v",
                    "error",
                    "-xerror",
                    "-i",
                    str(path),
                    "-map",
                    f"0:{kind}:0",
                    *(["-c:a", "copy"] if original_audio else []),
                    "-f",
                    "hash",
                    "-hash",
                    "sha256",
                    "-",
                ],
                check=True,
                capture_output=True,
                text=True,
                timeout=180,
            ).stdout.strip()
            match = re.fullmatch(r"SHA256=([0-9a-f]{64})", output)
            if not match:
                raise JourneyError(f"Missing {kind} stream hash for {path.name}")
            hashes[kind] = match.group(1)
        return hashes

    def original_audio(self) -> dict[str, Any]:
        route = "/hls/original-aac/master.m3u8"
        media = self.committed_export(self.server.url(route), "Original audio")
        # The audio-only HLS fixture is a stream copy of this exact AAC track.
        source = self.output / "fixtures/short-av.mp4"
        expected = self.stream_hashes(source, original_audio=True)
        actual = self.stream_hashes(media, original_audio=True)
        probe = self.probe(media)
        if probe["streams"] != ["audio"] or actual != expected:
            raise JourneyError(
                f"Original audio changed the source track: {expected} vs {actual}, {probe}"
            )
        return {"media": probe, "source_packets": expected, "export_packets": actual}

    def segment_retry(self) -> dict[str, Any]:
        reference = self.committed_export(
            self.server.url("/page/segment-reference"), "MP4"
        )
        expected = self.stream_hashes(reference)
        if not self.server.state.snapshot()["bytes_sent"].get(MIDDLE_SEGMENT_ROUTE):
            raise JourneyError(
                "The uninterrupted export never fetched the middle segment"
            )
        with FixtureHTTPServer(
            self.output / "fixtures", segment_outage="once"
        ) as server:
            recovered = self.committed_export(server.url("/page/segment-retry"), "MP4")
            requests = server.state.snapshot()
        statuses = [
            r["status"]
            for r in requests["responses"]
            if r["route"] == MIDDLE_SEGMENT_ROUTE
        ]
        if (
            statuses.count(503) != 1
            or requests["segment_fetches"] < 2
            or not any(
                status in (200, 206) for status in statuses[statuses.index(503) + 1 :]
            )
        ):
            raise JourneyError(
                f"The middle segment did not fail once and recover: {statuses}"
            )
        actual = self.stream_hashes(recovered)
        if actual != expected:
            raise JourneyError(
                f"Recovered audio or video differs from the uninterrupted export: {expected} vs {actual}"
            )
        return {
            "middle_segment_responses": statuses,
            "uninterrupted_streams": expected,
            "recovered_streams": actual,
        }

    def segment_missing(self) -> dict[str, Any]:
        forge = self.control("AXButton", ("Forge",), 20, "Forge")
        self.driver.press(forge)
        files_before, history_before = self.saved_media(), self.history()
        history_file = next(self.home.rglob("download-history.json"), None)
        if history_file is None:
            raise JourneyError(
                "The existing Library is missing before the permanent outage"
            )
        journal = history_file.with_name("active-run.json")
        with FixtureHTTPServer(
            self.output / "fixtures", segment_outage="permanent"
        ) as server:
            url = server.url("/page/segment-missing")
            self.submit(url, format_label="MP4")

            def failed():
                if (
                    self.saved_media() != files_before
                    or self.history() != history_before
                ):
                    raise JourneyError(
                        "The incomplete download created an export or changed the Library"
                    )
                if not journal.is_file():
                    return None
                payload = json.loads(journal.read_text("utf-8"))
                return next(
                    (
                        row
                        for row in payload.get("recovered_failures", [])
                        if row.get("terminal_status") == "Failed"
                        and row["job"].get("url") == url
                    ),
                    None,
                )

            # The production downloader can sleep up to 15 seconds on each of 15 retries.
            record = wait_for(failed, 300, "the missing segment's own durable failure")
            requests = server.state.snapshot()
        statuses = [
            r["status"]
            for r in requests["responses"]
            if r["route"] == MIDDLE_SEGMENT_ROUTE
        ]
        if (
            requests["segment_fetches"] < 2
            or statuses.count(503) != requests["segment_fetches"]
        ):
            raise JourneyError(
                f"The missing segment was not retried to failure: {statuses}"
            )
        return {
            "terminal_status": record["terminal_status"],
            "run_id": record["job"]["run_id"],
            "middle_segment_responses": statuses,
            "new_media": 0,
            "new_library_rows": 0,
        }

    def failure_report(
        self, *, expect_video_link: bool = False, dismiss: bool = False
    ) -> dict[str, Any]:
        report = self.control(
            "AXButton", ("Report…",), 60, "the failed download's Report option"
        )
        ignore = self.control(
            "AXButton", ("Dismiss",), 10, "the option to dismiss the report"
        )
        if dismiss:
            self.driver.press(ignore)
        else:
            self.driver.press(report)
            diagnostics = self.control(
                "AXCheckBox",
                ("Include recent diagnostics",),
                20,
                "the diagnostics checkbox",
            )
            link = self.driver.find("AXCheckBox", ("Include YouTube source link",))
            if (
                self.driver.checked(diagnostics)
                or (link is not None) != expect_video_link
                or (link is not None and self.driver.checked(link))
            ):
                raise JourneyError(
                    "The report's attachment defaults do not match the failed source"
                )
            self.control("AXButton", ("Send feedback",), 10, "the explicit Send action")
            self.driver.press(
                self.control("AXButton", ("Cancel",), 10, "Cancel feedback")
            )
        wait_for(
            lambda: not self.driver.find("AXButton", ("Report…", "Send feedback")),
            10,
            "the report to close",
        )
        if any(self.home.rglob("support-credential.json")):
            raise JourneyError(
                "The isolated profile enrolled with support without submitting a report"
            )
        return {
            "action": "dismiss" if dismiss else "review_and_cancel",
            "submitted": False,
            "support_enrolled": False,
        }

    def dismiss_first_run(self) -> list[str]:
        dismissed = []
        for _ in range(6):
            button = self.driver.find("AXButton", FIRST_RUN_DISMISS)
            if button is None:
                break
            dismissed.append(self.driver._label(button))
            self.driver.press(button)
            time.sleep(1.0)
        return dismissed

    def control(self, role: str, names: tuple[str, ...], timeout: float, what: str):
        """Wait for a control, dismissing prompts that may cover it meanwhile."""

        def look():
            # Accessibility APIs can expose controls behind an in-window modal.
            self.dismiss_first_run()
            return self.driver.find(role, names)

        return wait_for(look, timeout, what)

    def wait_ready(self) -> None:
        wait_for(self.driver.window, 90, "the VODForge window")
        wait_for(
            lambda: (
                self.driver.find("AXTextField", URL_FIELD)
                or self.driver.find("AXButton", FIRST_RUN_DISMISS)
            ),
            60,
            "the Forge URL field or a startup prompt",
        )

    def submit(self, url: str, *, format_label: str | None = None) -> str:
        field = self.control("AXTextField", URL_FIELD, 30, "the URL field")
        self.driver.set_text(field, url)
        wait_for(lambda: self.driver.text_of(field) == url, 10, "the URL to be entered")
        if format_label is not None:
            self.choose_format(format_label)
        button = self.control(
            "AXButton", ("Download", "Queue"), 20, "the Download button"
        )
        label = self.driver._label(button)
        self.driver.press(button)
        return label

    def choose_format(self, label: str) -> None:
        formats = ("MP4", "MP3", "Original audio")
        current = next(
            (
                t.removesuffix("▾").strip()
                for t in self.driver.texts()
                if t.endswith("▾") and t.removesuffix("▾").strip() in formats
            ),
            "",
        )
        if current == label:
            return
        selector = wait_for(
            lambda: next(
                (
                    b
                    for b in [
                        self.driver.find("AXButton", (f"{name}  ▾",))
                        for name in formats
                    ]
                    if b is not None
                ),
                None,
            ),
            10,
            "the format selector",
        )
        self.driver.press(selector)
        option = wait_for(
            lambda: self.driver.find("AXButton", (label,)), 10, f"the {label} option"
        )
        self.driver.press(option)
        wait_for(
            lambda: self.driver.find("AXButton", (f"{label}  ▾",)),
            10,
            f"{label} to be selected",
        )

    def wait_for_export(
        self, before: list[Path], url: str, label: str, timeout: float
    ) -> Path:
        """Wait for the requested source and format to be committed in this QA Library."""
        known = {path.resolve() for path in before}
        root = self.downloads.resolve()
        source = sanitize_durable_url(url, preserve_youtube_context=True)
        if not source:
            raise JourneyError("The requested export has no durable source identity")

        def saved():
            for row in self.history():
                if row.get("vodforge_output_type") != label or source not in (
                    row.get("webpage_url"),
                    row.get("original_url"),
                ):
                    continue
                raw = row.get("vodforge_output_path")
                if not raw:
                    continue
                path = Path(raw).resolve()
                if (
                    path not in known
                    and path.is_relative_to(root)
                    and ".vfstage" not in path.relative_to(root).parts
                    and path.suffix.lower() in MEDIA_SUFFIXES
                    and path.is_file()
                    and path.stat().st_size > 0
                ):
                    return path
            return None

        what = f"the requested {label} export in the Library"
        if label != "MP4" or url != self.youtube_url or url == DEFAULT_YOUTUBE_URL:
            return wait_for(saved, timeout, what, interval=1.0)

        # The optional longer YouTube sample can take minutes to encode on
        # older Macs. Only new output bytes buy more time. A staging file can
        # never satisfy saved(). The final window includes output validation.
        deadline = time.monotonic() + timeout
        largest = 0

        def progress():
            nonlocal deadline, largest
            path = saved()
            if path is not None:
                return path
            now = time.monotonic()
            for temp in root.glob(".vfstage/*/__vodforge-tmp.mp4"):
                try:
                    if not temp.resolve().is_relative_to(root):
                        continue
                    size = temp.stat().st_size
                except FileNotFoundError:
                    continue  # Committed between glob and stat.
                if size > largest:
                    largest = size
                    deadline = now + timeout
            if now >= deadline:
                raise JourneyError(
                    f"Timed out waiting for {what} without encoding progress"
                )
            return None

        return wait_for(progress, 1800, what, interval=1.0)

    # Steps -------------------------------------------------------------
    def step(self, name: str, action: Callable[[], dict[str, Any] | None]) -> bool:
        started = time.monotonic()
        record: dict[str, Any] = {"step": name}
        try:
            record.update(action() or {})
            record["passed"] = True
        except Exception as exc:  # noqa: BLE001 - record and continue to evidence
            record["passed"] = False
            record["error"] = f"{type(exc).__name__}: {exc}"
            record["traceback"] = traceback.format_exc(limit=8)
        record["seconds"] = round(time.monotonic() - started, 1)
        shot = self.output / f"{len(self.steps) + 1:02d}-{name}.png"
        try:
            record["screenshot"] = shot.name if self.driver.screenshot(shot) else None
        except Exception:  # noqa: BLE001 - screenshot is evidence, not the check
            record["screenshot"] = None
        self.steps.append(record)
        print(
            f"{'PASS' if record['passed'] else 'FAIL'} {name} ({record['seconds']}s)"
            + (f": {record.get('error')}" if not record["passed"] else ""),
            flush=True,
        )
        return record["passed"]

    def run(self) -> dict[str, Any]:
        if self.output.exists() and any(self.output.iterdir()):
            raise JourneyError(f"Refusing a non-empty output folder: {self.output}")
        self.output.mkdir(parents=True, exist_ok=True)
        fixtures = generate_fixtures(
            self.output / "fixtures",
            ffmpeg_path=str(self.driver.helper(self.app, "ffmpeg")),
            ffprobe_path=str(self.ffprobe),
        )
        self.server = FixtureHTTPServer(
            self.output / "fixtures", slow_chunk_delay=0.1
        ).start()
        env = self.environment()
        log = self.output / "app.log"
        held: dict[str, Any] = {}
        launched: list[subprocess.Popen] = []

        def start_app():
            # One instance at a time: a copy left by a failed step would make the
            # next launch exit ("finishing an update") and fail every later step.
            for process in launched:
                if process.poll() is None:
                    self.driver.process = process
                    self.driver.kill()
                    process.wait(timeout=30)
            self.driver.launch(self.app, env, log)
            launched.append(self.driver.process)

        def launch():
            start_app()
            self.wait_ready()
            details = {"dismissed": self.dismiss_first_run()}
            if hasattr(self.driver, "translated"):
                details["rosetta"] = self.driver.translated()
                if MacDriver.arch == "x86_64" and details["rosetta"] is not True:
                    raise JourneyError("The app is not running under Rosetta")
            return details

        def interrupt():
            label = self.submit(self.server.url("/slow/page"))
            wait_for(
                lambda: (
                    sum(
                        count
                        for route, count in self.server.state.snapshot()[
                            "requests"
                        ].items()
                        if route.startswith("/slow/hls/") and route.endswith(".ts")
                    )
                    >= 3
                ),
                90,
                "the slow download to start transferring",
            )
            time.sleep(2)
            self.driver.kill()
            self.driver.process.wait(timeout=30)
            held["partial"] = [str(p) for p in self.downloads.rglob("*") if p.is_file()]
            return {"pressed": label, "files_in_flight": len(held["partial"])}

        def relaunch():
            start_app()
            self.wait_ready()
            self.dismiss_first_run()
            state = wait_for(
                lambda: next(
                    (
                        t
                        for t in self.driver.texts()
                        if t in {"Resume", "Retry", "Retry run", "Paused"}
                    ),
                    None,
                ),
                45,
                "the interrupted run to be offered for Resume/Retry",
            )
            return {"interrupted_state": state}

        def not_blocked():
            before = self.saved_media()
            url = self.server.url("/page/normal")
            label = self.submit(url)
            media = self.wait_for_export(before, url, "MP4", 180)
            return {"pressed": label, "media": self.probe(media)}

        def resume():
            before = self.saved_media()
            button = self.control(
                "AXButton", ("Resume", "Retry", "Retry run"), 20, "Resume"
            )
            self.driver.press(button)
            media = self.wait_for_export(
                before, self.server.url("/slow/page"), "MP4", 240
            )
            return {"media": self.probe(media)}

        def youtube(fmt: str):
            def action():
                media = self.committed_export(self.youtube_url, fmt, 300)
                info = self.probe(media)
                expected_stream = "video" if fmt == "MP4" else "audio"
                if (
                    media.suffix.lower() != "." + fmt.lower()
                    or expected_stream not in info["streams"]
                    or (fmt == "MP3" and info["audio_codecs"] != ["mp3"])
                ):
                    raise JourneyError(
                        f"The saved file does not match the requested {fmt} export"
                    )
                return {"media": info}

            return action

        def reopen():
            saved = len(self.saved_media())
            self.driver.close()
            code = self.driver.process.wait(timeout=60)
            staging = [str(p) for p in self.downloads.rglob(".vfstage") if p.exists()]
            start_app()
            self.wait_ready()
            dismissed = self.dismiss_first_run()
            time.sleep(3)
            stale = [
                t
                for t in self.driver.texts()
                if t in {"Resume", "Retry run"} or t.endswith(", Paused")
            ]
            library = self.control("AXButton", ("Library",), 20, "Library")
            self.driver.press(library)
            time.sleep(2)
            if code != 0:
                raise JourneyError(f"Normal quit exited with code {code}")
            if staging:
                raise JourneyError(
                    f"Staging left in Downloads after a normal quit: {staging}"
                )
            if stale:
                raise JourneyError(
                    f"A finished run is still offered as Paused/Resume: {stale}"
                )
            return {"exit_code": code, "saved_media": saved, "dismissed": dismissed}

        try:
            for name, action in (
                ("launch", launch),
                ("interrupt", interrupt),
                ("relaunch", relaunch),
                ("not_blocked", not_blocked),
                ("resume", resume),
                ("youtube_mp4", youtube("MP4")),
                ("youtube_mp3", youtube("MP3")),
                ("original_audio", self.original_audio),
                ("segment_retry", self.segment_retry),
                ("reopen", reopen),
                ("segment_missing", self.segment_missing),
                ("failure_report", self.failure_report),
            ):
                self.step(name, action)
        finally:
            try:
                if (
                    self.driver.process is not None
                    and self.driver.process.poll() is None
                ):
                    self.driver.close()
                    self.driver.process.wait(timeout=60)
            except Exception as exc:  # noqa: BLE001 - every launch is stopped below
                print(f"Normal close failed ({exc}); stopping the app", flush=True)
            for process in launched:
                if process.poll() is None:
                    self.driver.process = process
                    self.driver.kill()
            self.server.stop()
        result = {
            "passed": all(s["passed"] for s in self.steps),
            "machine": {
                "platform": sys.platform,
                "arch": platform.machine(),
                "os": platform.platform(),
            },
            "app": str(self.app),
            "app_arch": MacDriver.arch or "native",
            "steps": self.steps,
            "saved_media": [self.probe(p) for p in self.saved_media()],
            "fixtures": {
                k: v for k, v in fixtures.items() if isinstance(v, (str, int, float))
            },
        }
        (self.output / "journey-result.json").write_text(
            json.dumps(result, indent=2) + "\n", encoding="utf-8"
        )
        return result


def main(argv: list[str] | None = None) -> int:
    # Control labels contain symbols like "▾"; Windows consoles default to cp1252.
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--app",
        type=Path,
        required=True,
        help="VODForge.app (macOS) or the VODForge folder (Windows)",
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--youtube-url", default=DEFAULT_YOUTUBE_URL)
    parser.add_argument(
        "--source",
        type=Path,
        help="Development only: run main.py from this checkout (macOS)",
    )
    parser.add_argument(
        "--arch",
        choices=["arm64", "x86_64"],
        help="macOS: run a universal app as this architecture (x86_64 uses Rosetta)",
    )
    parser.add_argument(
        "--inspect",
        action="store_true",
        help="Launch, list every control's type and name to controls.json, then quit",
    )
    args = parser.parse_args(argv)
    if args.source is not None:
        MacDriver.source = args.source.resolve()
    if args.arch is not None:
        MacDriver.arch = args.arch
    if args.inspect:
        journey = Journey(args.app, args.output, args.youtube_url)
        journey.output.mkdir(parents=True, exist_ok=True)
        journey.driver.launch(
            journey.app, journey.environment(), journey.output / "app.log"
        )
        try:
            wait_for(journey.driver.window, 90, "the VODForge window")
            time.sleep(8)
            rows = journey.driver.describe()
        finally:
            journey.driver.kill()
        (journey.output / "controls.json").write_text(
            json.dumps(rows, indent=1, ensure_ascii=False), encoding="utf-8"
        )
        print(f"{len(rows)} controls: {journey.output / 'controls.json'}")
        return 0
    result = Journey(args.app, args.output, args.youtube_url).run()
    print(
        ("PASSED" if result["passed"] else "FAILED")
        + f": {args.output / 'journey-result.json'}"
    )
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
