from __future__ import annotations

import hashlib
import json
import os
import platform
import plistlib
import re
import shutil
import ssl

# Update verification uses fixed executables or injected argv-only runners, never a shell.
import subprocess  # nosec B404
import sys
import textwrap
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, BinaryIO

from .distribution import GITHUB_REPOSITORY, MACOS_TEAM_ID, SITE_HOST, WINDOWS_PUBLISHER
from .platforms.windows.update_recovery import RECOVERY_FUNCTIONS
from .private_files import replace_file
from .tls import new_trusted_ssl_context

LATEST_RELEASE_API = f"https://api.github.com/repos/{GITHUB_REPOSITORY}/releases/latest"
RELEASES_PAGE = f"https://github.com/{GITHUB_REPOSITORY}/releases/latest"
MAX_RELEASE_RESPONSE_BYTES = 2 * 1024 * 1024
MAX_UPDATE_ASSET_BYTES = 4 * 1024 * 1024 * 1024
SEMVER_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?$")
SHA256_RE = re.compile(r"^([0-9a-fA-F]{64})\s+[ *](.+)$")
MACOS_BUNDLE_ID = "com.snowfallhd.vodforge"
MACOS_GATEKEEPER_SOURCE = "source=Notarized Developer ID"
# A PowerShell 7 -> Python -> Windows PowerShell launch can inherit incompatible
# PS7 modules. Update scripts need only the selected runtime's built-in modules.
WINDOWS_POWERSHELL_MODULE_PATH = "$env:PSModulePath = $PSHOME + '/Modules';"

MACOS_STAGING_PREFIX = "staged-"


class UpdateError(RuntimeError):
    """An update step failed for a known reason (a closed failure reason).

    Update errors are reported without their text, so the reason travels as an
    attribute that capture_failure reads.
    """

    def __init__(self, message: str, *, reason: str) -> None:
        super().__init__(message)
        self.failure_reason = reason


def _lock_shared_windows(handle: BinaryIO) -> None:
    """Shared lock on byte 0, so several app windows can run at once.

    msvcrt.locking has no shared mode (LK_NBRLCK is the exclusive LK_NBLCK), so
    a second VODForge was refused while the first ran. The update helper's
    exclusive .NET FileStream.Lock(0, 1) still excludes this lock both ways.
    """
    if sys.platform != "win32":
        raise OSError("A shared update lease lock is Windows-only.")
    import ctypes
    import msvcrt
    from ctypes import wintypes

    class Overlapped(ctypes.Structure):
        _fields_ = [
            ("Internal", ctypes.c_void_p),
            ("InternalHigh", ctypes.c_void_p),
            ("Offset", wintypes.DWORD),
            ("OffsetHigh", wintypes.DWORD),
            ("hEvent", wintypes.HANDLE),
        ]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    lock_file_ex = kernel32.LockFileEx
    lock_file_ex.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.POINTER(Overlapped),
    ]
    lock_file_ex.restype = wintypes.BOOL
    fail_immediately = 0x1  # LOCKFILE_FAIL_IMMEDIATELY; no exclusive flag
    overlapped = Overlapped()
    native = wintypes.HANDLE(msvcrt.get_osfhandle(handle.fileno()))
    if not lock_file_ex(native, fail_immediately, 0, 1, 0, ctypes.byref(overlapped)):
        raise OSError(ctypes.get_last_error(), "update lease is held")


def acquire_update_lease(executable: Path) -> BinaryIO | None:
    """Keep the running binary intact while a detached updater owns its lock.

    The OS releases the lock after a crash; the persistent empty file is not a
    pending-install marker. Multiple normal app instances may share a read lock.
    """
    executable = executable.resolve()
    app = running_macos_app(executable)
    target = app if app is not None else executable.parent
    lock = Path(str(target) + ".vodforge-update-lock")
    if lock.is_symlink() or not os.access(target.parent, os.W_OK):
        return None  # manual installation is already required in this location
    try:
        handle = lock.open("a+b")
    except OSError:
        return None  # allow ordinary app use, without automatic replacement
    try:
        if sys.platform == "win32":
            if lock.stat().st_size == 0:
                handle.write(b"0")
                handle.flush()
            handle.seek(0)
            _lock_shared_windows(handle)
        else:
            import fcntl

            fcntl.flock(handle, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        raise RuntimeError(
            "VODForge is finishing an update. Open it again shortly."
        ) from None
    return handle


def qa_update_feed() -> str | None:
    """Permit a loopback release fixture only inside explicit isolated packaged QA."""
    value = os.environ.get("VODFORGE_QA_UPDATE_FEED")
    if not value:
        return None
    from .telemetry_policy import preview_telemetry_allowed

    root = Path(os.environ.get("VODFORGE_QUALITY_E2E_ISOLATION_ROOT", ""))
    home = Path.home()
    profile = Path(os.environ.get("VODFORGE_QA_PROFILE", ""))
    temporary = Path(os.environ.get("TMPDIR", ""))
    paths = (root, home, profile, temporary, Path(sys.executable))
    if (
        os.environ.get("VODFORGE_QUALITY_E2E") != "1"
        or not getattr(sys, "frozen", False)
        or not preview_telemetry_allowed()
        or any(not p.is_absolute() or not p.exists() or p.resolve() != p for p in paths)
        or home != root / "home"
        or temporary != root / "tmp"
        or not profile.is_relative_to(home)
        or not Path(sys.executable).is_relative_to(root)
    ):
        raise ValueError("The QA update feed requires an isolated preview app.")
    parsed = urllib.parse.urlsplit(value)
    if (
        parsed.scheme != "http"
        or parsed.hostname != "127.0.0.1"
        or parsed.username is not None
        or parsed.password is not None
        or parsed.port is None
        or not 1 <= parsed.port <= 65535
        or parsed.query
        or parsed.fragment
        or re.fullmatch(r"/[0-9a-f]{32}/release\.json", parsed.path) is None
        or value != f"http://127.0.0.1:{parsed.port}{parsed.path}"
    ):
        raise ValueError("The QA update feed must use the scoped loopback fixture.")
    return value


class _NoQaUpdateRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError("QA update fixture redirects are forbidden.")


def update_ssl_context() -> ssl.SSLContext:
    """Always ship public roots; also retain platform/custom trust configuration."""
    return new_trusted_ssl_context()


def _open_update_request(request: urllib.request.Request, *, timeout: float):
    feed = qa_update_feed()
    if feed is None:
        context = update_ssl_context()
        return urllib.request.urlopen(request, timeout=timeout, context=context)  # nosec B310
    # No proxy, redirects, credentials or non-loopback fallback in QA.
    base = feed.removesuffix("release.json")
    if not request.full_url.startswith(base):
        raise ValueError("QA update request escaped its fixture.")
    return urllib.request.build_opener(  # loopback HTTP fixture, never HTTPS
        urllib.request.ProxyHandler({}), _NoQaUpdateRedirect()
    ).open(request, timeout=timeout)


@dataclass(frozen=True)
class ReleaseAsset:
    name: str
    download_url: str
    size: int


@dataclass(frozen=True)
class ReleaseInfo:
    version: str
    tag_name: str
    name: str
    html_url: str
    notes: str
    assets: tuple[ReleaseAsset, ...]


@dataclass(frozen=True)
class MacUpdatePlan:
    source_app: Path
    target_app: Path
    staging_root: Path


def semantic_version_key(version: str) -> tuple[int, int, int, int, str]:
    match = SEMVER_RE.fullmatch(str(version).strip())
    if not match:
        raise ValueError(f"Unsupported release version: {version!r}")
    major, minor, patch = (int(match.group(index)) for index in range(1, 4))
    prerelease = match.group(4) or ""
    return major, minor, patch, 1 if not prerelease else 0, prerelease


def is_newer_release(current_version: str, release_version: str) -> bool:
    return semantic_version_key(release_version) > semantic_version_key(current_version)


def _trusted_github_page(url: str) -> str:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or parsed.hostname not in {
        "github.com",
        "www.github.com",
    }:
        raise ValueError("GitHub returned an invalid release page URL.")
    return url


def _trusted_github_download(
    url: str,
    *,
    tag_name: str,
    asset_name: str,
) -> str:
    feed = qa_update_feed()
    if feed is not None:
        if re.fullmatch(r"[A-Za-z0-9_.-]+", asset_name) is None:
            raise ValueError("Invalid QA update asset name.")
        expected = feed.removesuffix("release.json") + tag_name + "/" + asset_name
        if url != expected:
            raise ValueError("QA update asset escaped its fixture.")
        return url
    expected_url = (
        f"https://github.com/{GITHUB_REPOSITORY}/releases/download/"
        f"{urllib.parse.quote(tag_name, safe='')}/{urllib.parse.quote(asset_name, safe='')}"
    )
    if url != expected_url:
        raise ValueError("GitHub returned an invalid release download URL.")
    return url


def parse_release_payload(payload: dict[str, Any]) -> ReleaseInfo:
    if payload.get("draft") or payload.get("prerelease"):
        raise ValueError("GitHub's latest release is not a public stable release.")
    tag_name = str(payload.get("tag_name") or "").strip()
    version_match = SEMVER_RE.fullmatch(tag_name)
    if not version_match:
        raise ValueError("GitHub's latest release does not use a semantic version tag.")
    if version_match.group(4):
        raise ValueError("GitHub's latest release is not a stable semantic version.")
    version = ".".join(version_match.group(index) for index in range(1, 4))
    assets: list[ReleaseAsset] = []
    for raw_asset in payload.get("assets") or []:
        if not isinstance(raw_asset, dict):
            continue
        name = str(raw_asset.get("name") or "").strip()
        download_url = str(raw_asset.get("browser_download_url") or "").strip()
        try:
            size = int(raw_asset.get("size") or 0)
        except (TypeError, ValueError):
            size = 0
        if not name or not download_url:
            continue
        assets.append(
            ReleaseAsset(
                name=name,
                download_url=_trusted_github_download(
                    download_url,
                    tag_name=tag_name,
                    asset_name=name,
                ),
                size=size,
            )
        )
    return ReleaseInfo(
        version=version,
        tag_name=tag_name,
        name=str(payload.get("name") or tag_name).strip(),
        html_url=_trusted_github_page(str(payload.get("html_url") or "").strip()),
        notes=str(payload.get("body") or "").strip(),
        assets=tuple(assets),
    )


def fetch_latest_release(*, timeout: float = 15) -> ReleaseInfo:
    request = urllib.request.Request(
        qa_update_feed() or LATEST_RELEASE_API,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"VODForge update checker ({GITHUB_REPOSITORY})",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    try:
        # LATEST_RELEASE_API is a fixed HTTPS endpoint owned by this repository.
        with _open_update_request(request, timeout=timeout) as response:
            raw = response.read(MAX_RELEASE_RESPONSE_BYTES + 1)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            raise UpdateError(
                "No packaged VODForge release is available yet.",
                reason="source_unavailable",
            ) from exc
        raise RuntimeError(
            f"GitHub could not check for updates (HTTP {exc.code})."
        ) from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(
            f"VODForge could not reach GitHub to check for updates ({type(exc.reason).__name__}). "
            "Check your connection and system date, then retry. "
            f"You can also download VODForge from {SITE_HOST}."
        ) from exc
    if len(raw) > MAX_RELEASE_RESPONSE_BYTES:
        raise UpdateError(
            "GitHub returned an unexpectedly large release response.",
            reason="validation",
        )
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise UpdateError(
            "GitHub returned an unreadable release response.", reason="validation"
        ) from exc
    if not isinstance(payload, dict):
        raise UpdateError(
            "GitHub returned an invalid release response.", reason="validation"
        )
    return parse_release_payload(payload)


def release_asset_for_platform(
    release: ReleaseInfo,
    *,
    platform_name: str | None = None,
    machine: str | None = None,
) -> ReleaseAsset | None:
    platform_name = sys.platform if platform_name is None else platform_name
    machine = platform.machine().lower() if machine is None else machine.lower()
    if platform_name.startswith("win"):
        expected = f"VODForge-Windows-Setup-v{release.version}.exe"
    elif platform_name == "darwin":
        # Prefer the native dual-architecture ZIP once a qualified release offers
        # it; retain exact legacy names for existing architecture-only releases.
        universal_name = f"VODForge-macOS-universal2-v{release.version}.zip"
        universal = next(
            (asset for asset in release.assets if asset.name == universal_name), None
        )
        if universal is not None:
            return universal
        architecture = "arm64" if machine in {"arm64", "aarch64"} else "x64"
        expected = f"VODForge-macOS-{architecture}-v{release.version}.zip"
    else:
        return None
    return next((asset for asset in release.assets if asset.name == expected), None)


def parse_sha256sums(text: str) -> dict[str, str]:
    checksums: dict[str, str] = {}
    for raw_line in text.splitlines():
        match = SHA256_RE.fullmatch(raw_line.strip())
        if match:
            checksums[match.group(2)] = match.group(1).lower()
    return checksums


def _fetch_small_text(url: str, *, timeout: float) -> str:
    request = urllib.request.Request(
        url, headers={"User-Agent": f"VODForge updater ({GITHUB_REPOSITORY})"}
    )
    try:
        # The only caller passes an exact URL returned by _trusted_github_download.
        with _open_update_request(request, timeout=timeout) as response:
            raw = response.read(MAX_RELEASE_RESPONSE_BYTES + 1)
    except (urllib.error.HTTPError, urllib.error.URLError) as exc:
        raise RuntimeError(
            "VODForge could not download the release checksums."
        ) from exc
    if len(raw) > MAX_RELEASE_RESPONSE_BYTES:
        raise UpdateError(
            "The release checksum file is unexpectedly large.", reason="validation"
        )
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise UpdateError(
            "The release checksum file is unreadable.", reason="validation"
        ) from exc


def download_verified_update(
    release: ReleaseInfo,
    destination_dir: Path,
    *,
    platform_name: str | None = None,
    machine: str | None = None,
    timeout: float = 60,
    cancelled: Callable[[], bool] | None = None,
) -> Path:
    if cancelled is not None and cancelled():
        raise InterruptedError("Automatic update download canceled.")
    version_match = SEMVER_RE.fullmatch(str(release.tag_name).strip())
    normalized_tag_version = (
        ".".join(version_match.group(index) for index in range(1, 4))
        if version_match is not None and not version_match.group(4)
        else None
    )
    if normalized_tag_version != release.version:
        raise UpdateError(
            "This release contains invalid version metadata.", reason="validation"
        )
    asset = release_asset_for_platform(
        release, platform_name=platform_name, machine=machine
    )
    if asset is None:
        raise UpdateError(
            "This release does not include an update for this computer.",
            reason="source_unavailable",
        )
    if asset.size <= 0 or asset.size > MAX_UPDATE_ASSET_BYTES:
        raise UpdateError(
            "The release update has an invalid file size.", reason="validation"
        )
    checksum_asset = next(
        (item for item in release.assets if item.name == "SHA256SUMS.txt"), None
    )
    if checksum_asset is None:
        raise UpdateError(
            "This release is missing its SHA-256 checksum manifest.",
            reason="validation",
        )
    try:
        checksum_url = _trusted_github_download(
            checksum_asset.download_url,
            tag_name=release.tag_name,
            asset_name=checksum_asset.name,
        )
        asset_url = _trusted_github_download(
            asset.download_url,
            tag_name=release.tag_name,
            asset_name=asset.name,
        )
    except ValueError as exc:
        raise UpdateError(
            "This release contains an invalid download URL.", reason="validation"
        ) from exc
    expected_hash = parse_sha256sums(
        _fetch_small_text(checksum_url, timeout=timeout)
    ).get(asset.name)
    if not expected_hash:
        raise UpdateError(
            "This release is missing the update file's SHA-256 checksum.",
            reason="validation",
        )

    destination_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    destination = destination_dir / asset.name
    # Crash/normal-close recovery reuses bytes only after a fresh trusted manifest.
    # Existing partial downloads are never promoted or treated as verified.
    if (
        destination.is_symlink()
        or destination_dir.is_symlink()
        or destination_dir.parent.is_symlink()
    ):
        raise UpdateError("The update cache path is unsafe.", reason="filesystem")
    if destination.is_file() and destination.stat().st_size == asset.size:
        with destination.open("rb") as cached:
            if hashlib.file_digest(cached, "sha256").hexdigest() == expected_hash:
                return destination
    temporary = destination.with_name(
        destination.name + "." + uuid.uuid4().hex + ".part"
    )
    digest = hashlib.sha256()
    downloaded = 0
    request = urllib.request.Request(
        asset_url, headers={"User-Agent": f"VODForge updater ({GITHUB_REPOSITORY})"}
    )
    try:
        # asset_url was exact-canonicalized immediately above, before any network access.
        with (
            _open_update_request(request, timeout=timeout) as response,
            temporary.open("xb") as output,
        ):
            while True:
                if cancelled is not None and cancelled():
                    raise InterruptedError("Automatic update download canceled.")
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                downloaded += len(chunk)
                if downloaded > asset.size or downloaded > MAX_UPDATE_ASSET_BYTES:
                    raise UpdateError(
                        "The release update exceeded its declared file size.",
                        reason="validation",
                    )
                digest.update(chunk)
                output.write(chunk)
        if downloaded != asset.size:
            raise UpdateError(
                "The release update did not match its declared file size.",
                reason="validation",
            )
        if digest.hexdigest().lower() != expected_hash:
            raise UpdateError(
                "The release update failed SHA-256 verification and was not opened.",
                reason="validation",
            )
        replace_file(temporary, destination)
        if os.name != "nt":
            destination.chmod(0o700)
        return destination
    except InterruptedError:
        raise
    except (OSError, urllib.error.HTTPError, urllib.error.URLError) as exc:
        raise RuntimeError("VODForge could not download the release update.") from exc
    finally:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass


def running_macos_app(executable: Path | None = None) -> Path | None:
    """Return the enclosing installed .app bundle for a frozen macOS executable."""
    candidate = Path(sys.executable if executable is None else executable)
    for parent in (candidate, *candidate.parents):
        if parent.suffix.lower() == ".app":
            return parent
    return None


def _run_checked(
    command: Sequence[str],
    *,
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> subprocess.CompletedProcess[str]:
    result = runner(
        list(command),
        capture_output=True,
        text=True,
        check=False,
        **({"creationflags": 0x08000000} if sys.platform == "win32" else {}),
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "verification failed").strip()
        raise RuntimeError(detail)
    return result


def verify_macos_app(
    app_path: Path,
    *,
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> None:
    """Require the exact signed, notarized VODForge application identity."""
    app_path = Path(app_path)
    if not app_path.is_dir() or app_path.is_symlink():
        raise UpdateError(
            "The macOS update did not contain a regular VODForge.app bundle.",
            reason="validation",
        )
    plist_path = app_path / "Contents" / "Info.plist"
    try:
        with plist_path.open("rb") as handle:
            bundle_id = str(plistlib.load(handle).get("CFBundleIdentifier") or "")
    except (OSError, plistlib.InvalidFileException, TypeError, ValueError) as exc:
        raise UpdateError(
            "The macOS update has an unreadable application identity.",
            reason="validation",
        ) from exc
    if bundle_id != MACOS_BUNDLE_ID:
        raise UpdateError(
            "The macOS update has the wrong application identifier.",
            reason="validation",
        )

    _run_checked(
        ["/usr/bin/codesign", "--verify", "--deep", "--strict", str(app_path)],
        runner=runner,
    )
    details = _run_checked(
        ["/usr/bin/codesign", "-d", "--verbose=4", str(app_path)], runner=runner
    )
    signing_details = f"{details.stdout}\n{details.stderr}"
    fields = {}
    for line in signing_details.splitlines():
        key, separator, value = line.partition("=")
        if separator:
            fields[key.strip()] = value.strip()
    if (
        fields.get("Identifier") != MACOS_BUNDLE_ID
        or fields.get("TeamIdentifier") != MACOS_TEAM_ID
    ):
        raise UpdateError(
            f"The macOS update is not signed for the configured team ({MACOS_TEAM_ID}).",
            reason="validation",
        )
    # Only programs every Mac has: stapler and xcrun need Apple's developer
    # tools, which most people don't install. Gatekeeper accepts the app only
    # when Apple notarized it, and says so in its assessment.
    assessment = _run_checked(
        [
            "/usr/sbin/spctl",
            "--assess",
            "--type",
            "execute",
            "--verbose=2",
            str(app_path),
        ],
        runner=runner,
    )
    if MACOS_GATEKEEPER_SOURCE not in f"{assessment.stdout}\n{assessment.stderr}":
        raise UpdateError(
            "The macOS update is not notarized by Apple.",
            reason="validation",
        )


def prepare_macos_update(
    archive_path: Path,
    target_app: Path,
    *,
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    expected_version: str | None = None,
) -> MacUpdatePlan:
    """Extract and verify a downloaded macOS update before the running app exits."""
    archive_path = Path(archive_path)
    target_app = Path(target_app)
    if archive_path.suffix.lower() != ".zip":
        raise UpdateError("The macOS update is not a ZIP archive.", reason="validation")
    if (
        target_app.suffix.lower() != ".app"
        or not target_app.is_dir()
        or target_app.is_symlink()
    ):
        raise RuntimeError(
            "VODForge must be running from an installed application bundle to update itself."
        )
    if not os.access(target_app.parent, os.W_OK):
        raise UpdateError(
            "VODForge cannot replace the installed app at its current location.",
            reason="permission_denied",
        )

    staging_root = archive_path.parent / f"{MACOS_STAGING_PREFIX}{uuid.uuid4().hex}"
    staging_root.mkdir(mode=0o700, parents=False, exist_ok=False)
    try:
        _run_checked(
            ["/usr/bin/ditto", "-x", "-k", str(archive_path), str(staging_root)],
            runner=runner,
        )
        source_app = staging_root / "VODForge.app"
        verify_macos_app(source_app, runner=runner)
        if expected_version is not None:
            with (source_app / "Contents/Info.plist").open("rb") as handle:
                actual_version = plistlib.load(handle).get("CFBundleShortVersionString")
            if actual_version != expected_version:
                raise UpdateError(
                    "The signed update version does not match the release.",
                    reason="validation",
                )
    except Exception:
        shutil.rmtree(staging_root, ignore_errors=True)
        raise
    return MacUpdatePlan(
        source_app=source_app, target_app=target_app, staging_root=staging_root
    )


def cleanup_stale_macos_updates(update_root: Path, *, keep: Path | None = None) -> None:
    """Remove only VODForge-created staging directories from previous update attempts."""
    update_root = Path(update_root)
    if not update_root.is_dir():
        return
    keep = keep.resolve() if keep is not None else None
    for child in update_root.iterdir():
        if (
            not child.name.startswith(MACOS_STAGING_PREFIX)
            or not child.is_dir()
            or child.is_symlink()
        ):
            continue
        if keep is not None and child.resolve() == keep:
            continue
        shutil.rmtree(child, ignore_errors=True)


def write_macos_swap_script(
    plan: MacUpdatePlan,
    *,
    repair: bool = False,
    telemetry_permitted: bool = False,
    telemetry_token: str | None = None,
    qa_relaunch: bool = False,
    relaunch_after_install: bool = True,
    expected_digest: str | None = None,
    expected_version: str | None = None,
) -> Path:
    """Write the detached, rollback-capable macOS app replacement script."""
    script_path = plan.staging_root / "install-update.sh"
    receipt_token = (
        uuid.UUID(telemetry_token).hex if telemetry_token else uuid.uuid4().hex
    )
    # LaunchServices starts an app with the user's login environment. An isolated
    # QA update must instead inherit the validated profile, feed and telemetry
    # environment from this detached helper, without putting the key in argv.
    relaunch = (
        "new_nonce=$(/usr/bin/openssl rand -hex 16) &&\n"
        "            new_launch_id=$(/usr/bin/openssl rand -hex 16) &&\n"
        '            export VODFORGE_QUALITY_E2E_SESSION_NONCE="$new_nonce" &&\n'
        '            export VODFORGE_QUALITY_E2E_WINDOW_TOKEN="VFQ-${new_nonce:0:12}-L1" &&\n'
        '            export VODFORGE_QUALITY_E2E_LAUNCH_ID="$new_launch_id" &&\n'
        '            VODFORGE_UPDATE_RECEIPT="$telemetry_receipt" '
        '"$target_app/Contents/MacOS/VODForge" >/dev/null 2>&1 &\n'
        "            relaunched_pid=$!\n"
        "            /bin/sleep 1\n"
        '            /bin/kill -0 "$relaunched_pid" 2>/dev/null'
        if qa_relaunch
        else '/usr/bin/open --env "VODFORGE_UPDATE_RECEIPT=$telemetry_receipt" "$target_app"'
    )
    if not relaunch_after_install:
        relaunch = ":"
    with (plan.source_app / "Contents/Info.plist").open("rb") as handle:
        expected_version = expected_version or str(
            plistlib.load(handle).get("CFBundleShortVersionString") or ""
        )
    success_status = "relaunched" if relaunch_after_install else "installed"
    script = textwrap.dedent(
        f"""\
        #!/bin/bash
        set -u
        parent_pid="$1"
        source_app="$2"
        target_app="$3"
        staging_root="$4"
        new_app="${{target_app}}.vodforge-update-new"
        old_app="${{target_app}}.vodforge-update-old"
        telemetry_receipt="${{staging_root%/*}}/handoff-{receipt_token}.json"
        umask 077
        stage="verifying"

        fail() {{
          message="$1"
          /usr/bin/logger -t VODForge "update failed: $message"
          if [[ ! -e "$target_app" && -e "$old_app" ]]; then /bin/mv "$old_app" "$target_app"; fi
          if [[ -d "$target_app" ]]; then
            path_digest=$(printf '%s' "$target_app/Contents/MacOS/VODForge" | /usr/bin/shasum -a 256)
            path_digest="${{path_digest%% *}}"
            printf '%s\n' '{{"status":"failed","stage":"'"$stage"'","executable_path_sha256":"'"$path_digest"'","repair":{str(repair).lower()},"telemetry_permitted":{str(telemetry_permitted).lower()}}}' > "$telemetry_receipt.tmp"
            /bin/mv "$telemetry_receipt.tmp" "$telemetry_receipt"
            {relaunch}
          fi
          exit 1
        }}

        [[ "$source_app" == "$staging_root/VODForge.app" ]] || fail "unexpected source path"
        [[ "$target_app" == *.app ]] || fail "unexpected target path"
        [[ "$staging_root" == *"/{MACOS_STAGING_PREFIX}"* ]] || fail "unexpected staging path"
        stage="waiting_for_exit"
        for _ in $(/usr/bin/seq 1 240); do
          /bin/kill -0 "$parent_pid" 2>/dev/null || break
          /bin/sleep 0.5
        done
        /bin/kill -0 "$parent_pid" 2>/dev/null && fail "running app did not exit"

        # Acquire the same lifetime lease used by normal packaged startup.
        # A reopened app wins and defers replacement; no process is terminated.
        if [[ "{str(relaunch_after_install).lower()}" == "false" && "${{5:-}}" != "locked" ]]; then
          exec /usr/bin/lockf -kn -t 0 "$target_app.vodforge-update-lock" /bin/bash "$0" "$parent_pid" "$source_app" "$target_app" "$staging_root" locked
        fi
        # A rapid reopen must keep its running app intact.
        /usr/sbin/lsof -t "$target_app/Contents/MacOS/VODForge" >/dev/null 2>&1 && fail "app reopened"
        digest=$(/usr/bin/shasum -a 256 "$source_app/Contents/MacOS/VODForge")
        [[ "{expected_digest or ""}" == "" || "${{digest%% *}}" == "{expected_digest or ""}" ]] || fail "staged executable changed"
        [[ "$new_app" == "$target_app.vodforge-update-new" ]] || fail "unsafe new path"
        [[ "$old_app" == "$target_app.vodforge-update-old" ]] || fail "unsafe backup path"
        /bin/rm -rf -- "$new_app" "$old_app"
        stage="verifying"
        /usr/bin/ditto "$source_app" "$new_app" || fail "could not stage replacement"
        /usr/bin/codesign --verify --deep --strict "$new_app" || fail "signature verification failed"
        identity=$(/usr/libexec/PlistBuddy -c 'Print :CFBundleIdentifier' "$new_app/Contents/Info.plist" 2>/dev/null) || fail "bundle identity missing"
        [[ "$identity" == "{MACOS_BUNDLE_ID}" ]] || fail "bundle identity mismatch"
        signing=$(/usr/bin/codesign -d --verbose=4 "$new_app" 2>&1) || fail "signing identity missing"
        /usr/bin/grep -Fqx 'Identifier={MACOS_BUNDLE_ID}' <<<"$signing" || fail "signed identifier mismatch"
        /usr/bin/grep -Fqx 'TeamIdentifier={MACOS_TEAM_ID}' <<<"$signing" || fail "team identifier mismatch"
        assessment=$(/usr/sbin/spctl --assess --type execute --verbose=2 "$new_app" 2>&1) || fail "Gatekeeper rejected update"
        /usr/bin/grep -Fqx '{MACOS_GATEKEEPER_SOURCE}' <<<"$assessment" || fail "update is not notarized"

        version=$(/usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' "$new_app/Contents/Info.plist" 2>/dev/null) || fail "bundle version missing"
        [[ "{expected_version}" == "" || "$version" == "{expected_version}" ]] || fail "staged version changed"
        stage="installing"
        /bin/mv "$target_app" "$old_app" || fail "could not preserve current app"
        if /bin/mv "$new_app" "$target_app"; then
          stage="{"relaunching" if relaunch_after_install else "installing"}"
          if {relaunch}; then
            digest=$(/usr/bin/shasum -a 256 "$target_app/Contents/MacOS/VODForge")
            digest="${{digest%% *}}"
            printf '%s\n' '{{"status":"{success_status}","stage":"{"relaunching" if relaunch_after_install else "installing"}","executable_sha256":"'"$digest"'","repair":{str(repair).lower()},"telemetry_permitted":{str(telemetry_permitted).lower()}}}' > "$telemetry_receipt.tmp"
            /bin/mv "$telemetry_receipt.tmp" "$telemetry_receipt"
            /bin/rm -rf -- "$old_app"
            /usr/bin/logger -t VODForge "update installed successfully"
            /bin/rm -rf -- "$staging_root"
            exit 0
          fi
          /bin/rm -rf -- "$target_app"
          /bin/mv "$old_app" "$target_app" 2>/dev/null || true
          fail "could not relaunch updated app"
        fi
        /bin/mv "$old_app" "$target_app" 2>/dev/null || true
        fail "could not activate replacement"
        """
    )
    script_path.write_text(script, encoding="utf-8")
    script_path.chmod(0o700)
    return script_path


def launch_macos_update(
    plan: MacUpdatePlan,
    *,
    parent_pid: int | None = None,
    relaunch_after_install: bool = True,
    expected_digest: str | None = None,
    expected_version: str | None = None,
    repair: bool = False,
    telemetry_permitted: bool = False,
    telemetry_token: str | None = None,
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    popen: Callable[..., subprocess.Popen[Any]] = subprocess.Popen,
) -> None:
    """Launch the verified macOS swapper; the caller must then exit."""
    verify_macos_app(plan.source_app, runner=runner)
    with (plan.source_app / "Contents/MacOS/VODForge").open("rb") as handle:
        expected_digest = (
            expected_digest or hashlib.file_digest(handle, "sha256").hexdigest()
        )
    script_path = write_macos_swap_script(
        plan,
        expected_digest=expected_digest,
        expected_version=expected_version,
        repair=repair,
        telemetry_permitted=telemetry_permitted,
        telemetry_token=telemetry_token,
        qa_relaunch=qa_update_feed() is not None,
        relaunch_after_install=relaunch_after_install,
    )
    process = popen(
        [
            "/bin/bash",
            str(script_path),
            str(os.getpid() if parent_pid is None else parent_pid),
            str(plan.source_app),
            str(plan.target_app),
            str(plan.staging_root),
        ],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
        start_new_session=True,
    )
    if process.poll() is not None and process.returncode:
        raise RuntimeError("The macOS update installer could not be started.")


def verify_windows_authenticode(
    installer_path: Path,
    *,
    runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
) -> None:
    """Require VODForge's exact valid, timestamped Windows publisher signature."""
    installer_path = Path(installer_path)
    if installer_path.suffix.lower() != ".exe" or not installer_path.is_file():
        raise UpdateError(
            "The Windows update is not an installer executable.", reason="validation"
        )
    literal_path = str(installer_path).replace("'", "''")
    command = (
        WINDOWS_POWERSHELL_MODULE_PATH
        + f"$signature=Get-AuthenticodeSignature -LiteralPath '{literal_path}';"
        "$result=[pscustomobject]@{Status=[string]$signature.Status;"
        "Subject=if($signature.SignerCertificate){$signature.SignerCertificate.SubjectName.Decode('UseNewLines, DoNotUseQuotes')};"
        "Timestamp=[string]$signature.TimeStamperCertificate.Subject};"
        "$result | ConvertTo-Json -Compress"
    )
    result = _run_checked(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
        runner=runner,
    )
    try:
        payload = json.loads(result.stdout)
    except (TypeError, json.JSONDecodeError) as exc:
        raise UpdateError(
            "Windows could not read the update's publisher signature.",
            reason="validation",
        ) from exc
    subject = str(payload.get("Subject") or "").splitlines()
    if str(payload.get("Status") or "") != "Valid":
        raise UpdateError(
            "Windows rejected the update's Authenticode signature.", reason="validation"
        )
    if (
        f"CN={WINDOWS_PUBLISHER}" not in subject
        or f"O={WINDOWS_PUBLISHER}" not in subject
    ):
        raise UpdateError(
            f"The Windows update was not published by {WINDOWS_PUBLISHER}.",
            reason="validation",
        )
    if not str(payload.get("Timestamp") or "").strip():
        raise UpdateError(
            "The Windows update is missing its trusted timestamp.", reason="validation"
        )


def windows_update_script(
    installer: Path,
    executable: Path,
    parent_pid: int,
    receipt: Path,
    ready: Path,
    *,
    data_dir: Path | None = None,
    repair: bool = False,
    telemetry_permitted: bool = False,
    window_bounds: tuple[int, int, int, int] | None = None,
    qa_relaunch: bool = False,
    relaunch_after_install: bool = True,
    expected_digest: str | None = None,
) -> str:
    """Detached handoff: wait for graceful exit, install, then explicitly relaunch."""

    # Exclusive QA startup attestations must remain intact across replacement.
    # The validated isolated QA feed opts in; ordinary updates retain their env.
    qa_identity = (
        "$newNonce = [guid]::NewGuid().ToString('N')\n"
        "            $env:VODFORGE_QUALITY_E2E_SESSION_NONCE = $newNonce\n"
        "            $env:VODFORGE_QUALITY_E2E_WINDOW_TOKEN = 'VFQ-' + $newNonce.Substring(0, 12) + '-L1'\n"
        "            $env:VODFORGE_QUALITY_E2E_LAUNCH_ID = [guid]::NewGuid().ToString('N')"
        if qa_relaunch
        else ""
    )

    def literal(value: object) -> str:
        return "'" + str(value).replace("'", "''") + "'"

    version = re.fullmatch(
        r"VODForge-Windows-Setup-v(\d+\.\d+\.\d+(?:-[A-Za-z0-9.-]+)?)\.exe",
        installer.name,
    )
    if version is None:
        raise ValueError(
            "The Windows installer name does not identify its release version."
        )
    expected_version = version.group(1)
    data_expression = (
        literal(data_dir)
        if data_dir is not None
        else "(Join-Path $env:LOCALAPPDATA 'VODForge')"
    )
    bounds_expression = (
        "@(" + ",".join(str(int(value)) for value in window_bounds) + ")"
        if window_bounds
        else "$null"
    )
    success_status = "relaunched" if relaunch_after_install else "installed"
    return RECOVERY_FUNCTIONS + textwrap.dedent(f"""\
        {WINDOWS_POWERSHELL_MODULE_PATH}
        $ErrorActionPreference = 'Stop'
        $qaUpdateFeed = {literal(qa_update_feed() or "")}
        $installer = {literal(installer)}
        $executable = {literal(executable)}
        $receipt = {literal(receipt)}
        $ready = {literal(ready)}
        $windowBounds = {bounds_expression}
        $dataRoot = {data_expression}
        $backup = $receipt + '.data-backup'
        $directory = Split-Path -Parent $executable
        $expectedVersion = {literal(expected_version)}
        $expectedDigest = {literal(expected_digest or "")}
        $repairRequested = ${str(repair).lower()}
        $setup = $null
        $manifest = $null
        $updateLock = $null
        do {{
        $stage = 'waiting_for_exit'
        $result = @{{ status = 'failed'; stage = $stage; executable = $executable; repair = $repairRequested; telemetry_permitted = ${str(telemetry_permitted).lower()} }}
        try {{
            $parent = Get-Process -Id {int(parent_pid)} -ErrorAction SilentlyContinue
            Set-Content -LiteralPath $ready -Value 'ready' -Encoding UTF8
            if ($parent -and !$parent.WaitForExit(120000)) {{ throw 'VODForge did not close. Close it normally and retry the update.' }}
            if (${str(not relaunch_after_install).lower()}) {{
            $updateLock = [System.IO.File]::Open(($directory + '.vodforge-update-lock'), 'OpenOrCreate', 'ReadWrite', 'ReadWrite')
            $updateLock.Lock(0, 1)
            }}
            $others = @(Get-Process -Name VODForge -ErrorAction SilentlyContinue | Where-Object {{ $_.Path -eq $executable }})
            if ($others.Count -gt 0) {{ throw 'VODForge reopened; update deferred.' }}
            if ($setup -and !$setup.HasExited) {{ throw 'The previous installer is still running. Finish or close it before repair.' }}
            if ($null -ne $manifest) {{
                $stage = 'checking_data'
                Confirm-VODForgeData $dataRoot $manifest
            }}
            if ($repairRequested) {{
                $stage = 'downloading_repair'
                $fresh = Get-VODForgeRepairInstaller (Split-Path -Parent $installer) $qaUpdateFeed
                $freshDigest = [string]$fresh.Sha256
                if ($freshDigest -cnotmatch '^[a-fA-F0-9]{{64}}$') {{ throw 'The verified repair digest is unavailable.' }}
                $installer = $fresh.Path
                $expectedVersion = $fresh.Version
                $expectedDigest = $freshDigest.ToLowerInvariant()
            }}
            $stage = 'backing_up'
            if ($null -eq $manifest) {{ $manifest = Save-VODForgeData $dataRoot $backup }}
            $result.data_backup = $backup
            $stage = 'verifying'
            if ($expectedDigest -ne '' -and (Get-FileHash -LiteralPath $installer -Algorithm SHA256).Hash.ToLowerInvariant() -ne $expectedDigest) {{ throw 'Staged installer changed.' }}
            # Inno's VERSIONINFO string is space-padded; compare its exact value
            # after removing resource padding, never a prefix or numeric range.
            $installerVersion = ([string]((Get-Item -LiteralPath $installer).VersionInfo.ProductVersion)).Trim()
            if ($installerVersion -ne $expectedVersion) {{ throw 'Staged installer version mismatch.' }}
            $signature = Get-AuthenticodeSignature -LiteralPath $installer
            if ($signature.Status -ne 'Valid' -or !$signature.TimeStamperCertificate) {{ throw 'Installer signature verification failed. Download a fresh installer from the official release.' }}
            $subject = $signature.SignerCertificate.SubjectName.Decode('UseNewLines, DoNotUseQuotes') -split '[\\r\\n]+'
            if ($subject -cnotcontains {literal("CN=" + WINDOWS_PUBLISHER)} -or $subject -cnotcontains {literal("O=" + WINDOWS_PUBLISHER)}) {{ throw 'Installer publisher verification failed.' }}
            $directory = Split-Path -Parent $executable
            $arguments = @('/SP-', '/SILENT', '/NORESTART', '/NOCLOSEAPPLICATIONS', '/NORESTARTAPPLICATIONS', '/VODFORGEHANDOFF=1', ('/DIR="' + $directory + '"'), ('/LOG="' + $receipt + '.install.log"'))
            $stage = 'installing'
            $setup = Start-Process -FilePath $installer -ArgumentList $arguments -PassThru
            if (!$setup.WaitForExit(900000)) {{ throw 'Installer is still running. Finish or close the installer before retrying.' }}
            $setup.Refresh()
            $result.installer_exit_code = $setup.ExitCode
            if ($setup.ExitCode -ne 0) {{ throw ('Installation did not complete (exit code ' + $setup.ExitCode + '). Run the downloaded installer manually; see the installation log.') }}
            $stage = 'verifying_install'
            if (!(Test-Path -LiteralPath $executable -PathType Leaf)) {{ throw 'Installed application is missing. Run the downloaded installer manually.' }}
            $installedVersion = ([string]((Get-Item -LiteralPath $executable).VersionInfo.ProductVersion)).Trim()
            if ($installedVersion -ne $expectedVersion) {{ throw ('Installed version does not match the update: ' + $installedVersion + '. Run the installer manually.') }}
            $stage = 'checking_data'
            Confirm-VODForgeData $dataRoot $manifest
            $result.data_preserved_before_relaunch = $true
            $result.installed_version = $installedVersion
            $env:PYINSTALLER_RESET_ENVIRONMENT = '1'
            $stage = '{"relaunching" if relaunch_after_install else "installing"}'
            $env:VODFORGE_UPDATE_RECEIPT = $receipt
            {qa_identity}
            if (${str(relaunch_after_install).lower()}) {{
            $app = Start-Process -FilePath $executable -WorkingDirectory $directory -PassThru
            if ($app.WaitForExit(3000)) {{ throw 'VODForge exited immediately after installation. Open it from the Start menu; see the update log if it fails again.' }}
            $result.pid = $app.Id
            }}
            $result.status = '{success_status}'
            $result.executable = $executable
            $result.executable_sha256 = (Get-FileHash -LiteralPath $executable -Algorithm SHA256).Hash
        }} catch {{
            $result.error = $_.Exception.Message
            if ($null -ne $manifest) {{
                try {{ Confirm-VODForgeData $dataRoot $manifest }}
                catch {{ $stage = 'checking_data'; $result.error += "`r`n" + $_.Exception.Message }}
            }}
            $result.stage = $stage
            $result | ConvertTo-Json | Set-Content -LiteralPath $receipt -Encoding UTF8
            $choice = 'later'
            if (${str(relaunch_after_install).lower()}) {{ $choice = Show-VODForgeRecovery $stage ($result.error + "`r`nUpdate log: " + $receipt) $directory $backup }}
            $repairRequested = $choice -eq 'repair'
            if ($repairRequested) {{
                Copy-Item -LiteralPath $receipt -Destination ($receipt + '.' + [guid]::NewGuid().ToString('N') + '.failed.json')
            }}
        }} finally {{
            if ($null -ne $updateLock) {{ $updateLock.Dispose(); $updateLock = $null }}
            $result.stage = $stage
            $result | ConvertTo-Json | Set-Content -LiteralPath $receipt -Encoding UTF8
        }}
        }} while ($result.status -notin @('relaunched', 'installed') -and $repairRequested)
        if ($result.status -notin @('relaunched', 'installed')) {{ exit 1 }}
        """)


def launch_windows_update(
    installer: Path,
    *,
    executable: Path | None = None,
    parent_pid: int | None = None,
    relaunch_after_install: bool = True,
    expected_digest: str | None = None,
    expected_version: str | None = None,
    repair: bool = False,
    telemetry_permitted: bool = False,
    telemetry_token: str | None = None,
    window_bounds: tuple[int, int, int, int] | None = None,
    popen: Callable[..., subprocess.Popen[Any]] = subprocess.Popen,
) -> Path:
    """Start a hidden helper and confirm readiness before the UI closes."""
    import time

    installer = installer.resolve()
    target = Path(sys.executable) if executable is None else executable
    target = target.resolve()
    if target.name.lower() != "vodforge.exe" or not target.is_file():
        raise RuntimeError("Run the installed VODForge app before updating.")
    if installer.suffix.lower() != ".exe" or not installer.is_file():
        raise UpdateError(
            "The verified installer is missing. Download the update again.",
            reason="filesystem",
        )
    if not os.access(target.parent, os.W_OK):
        raise UpdateError(
            "The app folder is not writable. Close VODForge and run the installer manually.",
            reason="permission_denied",
        )
    with installer.open("rb") as handle:
        expected_digest = (
            expected_digest or hashlib.file_digest(handle, "sha256").hexdigest()
        )
    if (
        expected_version is not None
        and installer.name != f"VODForge-Windows-Setup-v{expected_version}.exe"
    ):
        raise UpdateError(
            "Staged installer does not match the release.", reason="validation"
        )
    token = uuid.UUID(telemetry_token).hex if telemetry_token else uuid.uuid4().hex
    receipt = installer.parent / f"handoff-{token}.json"
    ready = installer.parent / f"handoff-{token}.ready"
    script = windows_update_script(
        installer,
        target,
        os.getpid() if parent_pid is None else parent_pid,
        receipt,
        ready,
        expected_digest=expected_digest,
        window_bounds=window_bounds,
        repair=repair,
        telemetry_permitted=telemetry_permitted,
        qa_relaunch=qa_update_feed() is not None,
        relaunch_after_install=relaunch_after_install,
    )
    script_path = installer.parent / f"handoff-{token}.ps1"
    # A file avoids Windows' 32K command-line ceiling as recovery grows.
    with script_path.open("x", encoding="utf-8-sig") as handle:
        handle.write(script)
    powershell = (
        Path(os.environ.get("SystemRoot", r"C:\Windows"))
        / "System32/WindowsPowerShell/v1.0/powershell.exe"
    )
    process = popen(
        [
            str(powershell),
            "-NoProfile",
            "-NonInteractive",
            "-WindowStyle",
            "Hidden",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(script_path),
        ],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
        creationflags=0x08000000,  # CREATE_NO_WINDOW
    )
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        if ready.is_file():
            # The helper is running. PowerShell, an antivirus scan or the
            # search indexer can still hold the file open, which makes
            # Windows refuse the delete; that must not undo the handoff.
            try:
                ready.unlink(missing_ok=True)
            except OSError:
                pass
            return receipt
        if process.poll() is not None:
            break
        time.sleep(0.05)
    if process.poll() is None:
        process.terminate()
    raise RuntimeError(
        "The update helper could not start. VODForge remains open; run the downloaded installer manually."
    )


def confirmed_update_telemetry_receipt(
    path: Path, executable: Path
) -> tuple[str, bool, str, str] | None:
    """Read a bounded helper receipt; current executable must match installed bytes.

    Return an opaque operation token and repair flag only, never paths or errors.
    The caller supplies the helper's inherited receipt path, not a broad log scan.
    """
    match = re.fullmatch(
        r"handoff-([0-9a-f]{32})(?:\.[0-9a-f]{32}\.failed)?\.json", path.name
    )
    try:
        if match is None or path.is_symlink() or path.stat().st_size > 16384:
            return None
        value = json.loads(path.read_text(encoding="utf-8-sig"))
        from .telemetry_features import DIMENSION_CHOICES

        stage = value.get("stage", "unknown")
        if not isinstance(stage, str) or stage not in DIMENSION_CHOICES["update_stage"]:
            stage = "unknown"
        status = value.get("status")
        if status not in {"relaunched", "installed", "failed"}:
            return None
        # "installed" is an automatic update installed on quit, without reopening.
        # 0.2.6 always wrote telemetry_permitted false for it, so the choice made
        # on the new version (checked again before recording) decides instead.
        if value.get("telemetry_permitted") is not True and status != "installed":
            return None
        if value["status"] == "failed":
            path_digest = hashlib.sha256(str(executable.resolve()).encode()).hexdigest()
            same_target = value.get("executable_path_sha256") == path_digest or (
                isinstance(value.get("executable"), str)
                and Path(value["executable"]).resolve() == executable.resolve()
            )
            return (
                (match.group(1), value.get("repair") is True, "failed", stage)
                if same_target
                else None
            )
        if value.get("pid") is not None and value["pid"] != os.getpid():
            return None
        with executable.open("rb") as handle:
            digest = hashlib.file_digest(handle, "sha256").hexdigest()
        if str(value.get("executable_sha256", "")).lower() != digest:
            return None
        return match.group(1), value.get("repair") is True, value["status"], stage
    except (OSError, ValueError, TypeError, AttributeError):
        return None


def pending_update_telemetry_receipts(update_root: Path, executable: Path):
    """Bounded recovery observations for the next app open, including Later.

    Companion markers mean queued in the existing telemetry outbox, not delivered.
    Original helper receipts remain untouched for support and update verification.
    """
    import time

    try:
        candidates = sorted(
            update_root.glob("*/handoff-*.json"),
            key=lambda path: path.stat().st_mtime,
            reverse=True,
        )[:64]
    except OSError:
        return
    for path in candidates:
        try:
            if time.time() - path.stat().st_mtime > 30 * 86400:
                continue
            receipt = confirmed_update_telemetry_receipt(path, executable)
            if (
                receipt is not None
                and not path.with_suffix(
                    "." + receipt[2] + ".telemetry-queued"
                ).exists()
                and not path.with_suffix(
                    "." + receipt[2] + ".telemetry-discarded"
                ).exists()
            ):
                yield path, receipt
        except OSError:
            continue


def record_update_telemetry_receipts(
    telemetry: Any,
    update_root: Path,
    executable: Path,
    *,
    inherited_receipt: str | None = None,
) -> None:
    """Queue or discard verified helper outcomes under the existing consent gate.

    After permission resolves, delivery reads only the verified outcome from
    the helper receipt. Installer paths and error text stay on the device.
    """
    permitted = telemetry.permitted()
    receipts = list(pending_update_telemetry_receipts(update_root, executable))
    if inherited_receipt:
        path = Path(inherited_receipt)
        receipt = confirmed_update_telemetry_receipt(path, executable)
        if (
            receipt is not None
            and not path.with_suffix("." + receipt[2] + ".telemetry-queued").exists()
            and not path.with_suffix("." + receipt[2] + ".telemetry-discarded").exists()
            and all(existing != path for existing, _ in receipts)
        ):
            receipts.append((path, receipt))
    for path, (token, repair, action, stage) in receipts:
        if not permitted:
            try:
                path.with_suffix("." + action + ".telemetry-discarded").write_text(
                    "discarded\n"
                )
            except OSError:
                pass
            continue
        try:
            accepted = telemetry.record(
                "feature_used",
                dedupe_key=token + ":" + action,
                feature="updater",
                action=action,
                dimensions={
                    "update_stage": stage,
                    "update_attempt": str(uuid.UUID(token)),
                },
            )
            if repair and action == "relaunched":
                accepted = (
                    telemetry.record(
                        "feature_used",
                        dedupe_key=token + ":repair",
                        feature="updater",
                        action="repair_completed",
                        dimensions={
                            "update_attempt": str(uuid.UUID(token)),
                            "update_stage": stage,
                        },
                    )
                    and accepted
                )
        except (OSError, ValueError):
            continue
        if accepted:
            try:
                path.with_suffix("." + action + ".telemetry-queued").write_text(
                    "queued\n"
                )
            except OSError:
                pass
