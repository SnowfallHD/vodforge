from __future__ import annotations

import hashlib
import io
import json
import plistlib
import re
import subprocess
from pathlib import Path

import pytest

from yt_downloader.distribution import (
    GITHUB_REPOSITORY,
    MACOS_TEAM_ID,
    WINDOWS_PUBLISHER,
)
from yt_downloader.updates import (
    MacUpdatePlan,
    ReleaseAsset,
    ReleaseInfo,
    download_verified_update,
    is_newer_release,
    launch_macos_update,
    parse_release_payload,
    parse_sha256sums,
    prepare_macos_update,
    release_asset_for_platform,
    running_macos_app,
    semantic_version_key,
    verify_macos_app,
    verify_windows_authenticode,
    write_macos_swap_script,
)
from yt_downloader.version import DEFAULT_VERSION, read_app_version


def _release_download_url(tag_name: str, asset_name: str) -> str:
    return f"https://github.com/{GITHUB_REPOSITORY}/releases/download/{tag_name}/{asset_name}"


def test_semantic_versions_treat_stable_release_as_newer_than_dev_build():
    assert semantic_version_key("v1.2.3") > semantic_version_key("1.2.3-dev")
    assert is_newer_release("0.1.0-dev", "v0.1.0")
    assert not is_newer_release("0.2.0", "v0.1.9")


def test_release_payload_accepts_only_public_stable_github_release():
    release = parse_release_payload(
        {
            "tag_name": "v1.2.3",
            "name": "VODForge 1.2.3",
            "html_url": f"https://github.com/{GITHUB_REPOSITORY}/releases/tag/v1.2.3",
            "body": "Release notes",
            "draft": False,
            "prerelease": False,
            "assets": [
                {
                    "name": "VODForge-Windows-Setup-v1.2.3.exe",
                    "browser_download_url": f"https://github.com/{GITHUB_REPOSITORY}/releases/download/v1.2.3/VODForge-Windows-Setup-v1.2.3.exe",
                    "size": 123,
                }
            ],
        }
    )

    assert release.version == "1.2.3"
    assert release.tag_name == "v1.2.3"
    assert release.assets[0].size == 123


def test_release_payload_rejects_asset_outside_the_canonical_release_path():
    with pytest.raises(ValueError, match="invalid release download URL"):
        parse_release_payload(
            {
                "tag_name": "v1.2.3",
                "name": "VODForge 1.2.3",
                "html_url": f"https://github.com/{GITHUB_REPOSITORY}/releases/tag/v1.2.3",
                "body": "Release notes",
                "draft": False,
                "prerelease": False,
                "assets": [
                    {
                        "name": "VODForge-Windows-Setup-v1.2.3.exe",
                        "browser_download_url": (
                            "https://github.com/other/repository/releases/download/v1.2.3/"
                            "VODForge-Windows-Setup-v1.2.3.exe"
                        ),
                        "size": 123,
                    }
                ],
            }
        )


@pytest.mark.parametrize(
    "payload",
    [
        {
            "tag_name": "v1.2.3",
            "html_url": "https://evil.example/release",
            "draft": False,
            "prerelease": False,
        },
        {
            "tag_name": "latest",
            "html_url": f"https://github.com/{GITHUB_REPOSITORY}/releases/latest",
            "draft": False,
            "prerelease": False,
        },
        {
            "tag_name": "v1.2.3-beta.1",
            "html_url": f"https://github.com/{GITHUB_REPOSITORY}/releases/tag/v1.2.3-beta.1",
            "draft": False,
            "prerelease": False,
        },
        {
            "tag_name": "v1.2.3",
            "html_url": f"https://github.com/{GITHUB_REPOSITORY}/releases/tag/v1.2.3",
            "draft": True,
            "prerelease": False,
        },
    ],
)
def test_release_payload_rejects_untrusted_or_nonstable_data(
    payload: dict[str, object],
):
    with pytest.raises(ValueError):
        parse_release_payload(payload)


def test_packaged_version_file_is_validated(tmp_path: Path):
    version_file = tmp_path / "VODFORGE_VERSION"
    version_file.write_text("1.4.2\n", encoding="utf-8")
    assert read_app_version(version_file) == "1.4.2"

    version_file.write_text("not-a-version", encoding="utf-8")
    assert read_app_version(version_file) == DEFAULT_VERSION


def test_platform_asset_selection_is_exact():
    release = ReleaseInfo(
        version="1.2.3",
        tag_name="v1.2.3",
        name="VODForge 1.2.3",
        html_url=f"https://github.com/{GITHUB_REPOSITORY}/releases/tag/v1.2.3",
        notes="",
        assets=(
            ReleaseAsset(
                "VODForge-Windows-Setup-v1.2.3.exe",
                "https://github.com/example/windows",
                10,
            ),
            ReleaseAsset(
                "VODForge-macOS-arm64-v1.2.3.zip",
                "https://github.com/example/mac-arm",
                10,
            ),
            ReleaseAsset(
                "VODForge-macOS-x64-v1.2.3.zip",
                "https://github.com/example/mac-x64",
                10,
            ),
        ),
    )

    assert release_asset_for_platform(
        release, platform_name="win32", machine="AMD64"
    ).name.endswith(".exe")
    assert (
        release_asset_for_platform(
            release, platform_name="darwin", machine="arm64"
        ).name
        == "VODForge-macOS-arm64-v1.2.3.zip"
    )
    assert (
        release_asset_for_platform(
            release, platform_name="darwin", machine="x86_64"
        ).name
        == "VODForge-macOS-x64-v1.2.3.zip"
    )
    assert (
        release_asset_for_platform(release, platform_name="linux", machine="x86_64")
        is None
    )


@pytest.mark.parametrize(
    "platform_name,machine,asset_name",
    [
        ("win32", "AMD64", "VODForge-Windows-Setup-v1.2.3.exe"),
        ("darwin", "arm64", "VODForge-macOS-universal2-v1.2.3.zip"),
        ("darwin", "x86_64", "VODForge-macOS-universal2-v1.2.3.zip"),
    ],
)
def test_verified_update_requires_matching_checksum(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, platform_name, machine, asset_name
):
    update_bytes = b"verified installer bytes"
    digest = hashlib.sha256(update_bytes).hexdigest()
    release = ReleaseInfo(
        version="1.2.3",
        tag_name="v1.2.3",
        name="VODForge 1.2.3",
        html_url=f"https://github.com/{GITHUB_REPOSITORY}/releases/tag/v1.2.3",
        notes="",
        assets=(
            ReleaseAsset(
                asset_name,
                _release_download_url("v1.2.3", asset_name),
                len(update_bytes),
            ),
            ReleaseAsset(
                "SHA256SUMS.txt",
                _release_download_url("v1.2.3", "SHA256SUMS.txt"),
                80,
            ),
        ),
    )

    class FakeResponse(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            self.close()

    def fake_urlopen(request, timeout=0, context=None):
        assert timeout == 60
        if request.full_url.endswith("SHA256SUMS.txt"):
            return FakeResponse(f"{digest}  {asset_name}\n".encode())
        return FakeResponse(update_bytes)

    monkeypatch.setattr("yt_downloader.updates.urllib.request.urlopen", fake_urlopen)
    output = download_verified_update(
        release, tmp_path, platform_name=platform_name, machine=machine
    )

    assert output.read_bytes() == update_bytes
    assert parse_sha256sums(f"{digest}  {asset_name}\n") == {asset_name: digest}


@pytest.mark.parametrize(
    "platform_name,machine,asset_name",
    [
        ("win32", "AMD64", "VODForge-Windows-Setup-v1.2.3.exe"),
        ("darwin", "arm64", "VODForge-macOS-universal2-v1.2.3.zip"),
        ("darwin", "x86_64", "VODForge-macOS-universal2-v1.2.3.zip"),
    ],
)
def test_verified_update_deletes_tampered_partial_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, platform_name, machine, asset_name
):
    release = ReleaseInfo(
        version="1.2.3",
        tag_name="v1.2.3",
        name="VODForge 1.2.3",
        html_url=f"https://github.com/{GITHUB_REPOSITORY}/releases/tag/v1.2.3",
        notes="",
        assets=(
            ReleaseAsset(asset_name, _release_download_url("v1.2.3", asset_name), 8),
            ReleaseAsset(
                "SHA256SUMS.txt",
                _release_download_url("v1.2.3", "SHA256SUMS.txt"),
                80,
            ),
        ),
    )

    class FakeResponse(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            self.close()

    responses = iter(
        [
            FakeResponse(f"{'0' * 64}  {asset_name}\n".encode()),
            FakeResponse(b"tampered"),
        ]
    )
    monkeypatch.setattr(
        "yt_downloader.updates.urllib.request.urlopen",
        lambda *_args, **_kwargs: next(responses),
    )

    with pytest.raises(RuntimeError, match="SHA-256 verification"):
        download_verified_update(
            release, tmp_path, platform_name=platform_name, machine=machine
        )

    assert not (tmp_path / asset_name).exists()
    assert not (tmp_path / f"{asset_name}.part").exists()


@pytest.mark.parametrize(
    ("url_role", "untrusted_url"),
    [
        ("checksum", "file:///private/etc/hosts"),
        ("checksum", "https://evil.example/SHA256SUMS.txt"),
        (
            "checksum",
            "https://github.com/other/repository/releases/download/v1.2.3/SHA256SUMS.txt",
        ),
        (
            "checksum",
            (
                f"https://github.com.evil.example/{GITHUB_REPOSITORY}/releases/download/"
                "v1.2.3/SHA256SUMS.txt"
            ),
        ),
        (
            "payload",
            f"https://github.com/{GITHUB_REPOSITORY}/releases/download/v1.2.3/other.exe",
        ),
        (
            "payload",
            (
                f"https://github.com/{GITHUB_REPOSITORY}/releases/download/v9.9.9/"
                "VODForge-Windows-Setup-v1.2.3.exe"
            ),
        ),
        (
            "payload",
            (
                f"https://token@github.com/{GITHUB_REPOSITORY}/releases/download/v1.2.3/"
                "VODForge-Windows-Setup-v1.2.3.exe"
            ),
        ),
        (
            "payload",
            (
                f"https://github.com:443/{GITHUB_REPOSITORY}/releases/download/v1.2.3/"
                "VODForge-Windows-Setup-v1.2.3.exe"
            ),
        ),
        (
            "payload",
            (
                f"https://github.com/{GITHUB_REPOSITORY}/releases/download/v1.2.3/"
                "VODForge-Windows-Setup-v1.2.3.exe?token=secret"
            ),
        ),
        (
            "payload",
            (
                f"https://github.com/{GITHUB_REPOSITORY}/releases/download/v1.2.3/"
                "VODForge-Windows-Setup-v1.2.3.exe#unexpected"
            ),
        ),
        (
            "payload",
            (
                f"https://github.com/{GITHUB_REPOSITORY}/releases/download/v1.2.3/"
                "VODForge-Windows-Setup-v1.2.3.exe;token=secret"
            ),
        ),
    ],
)
def test_verified_update_revalidates_asset_urls_before_network_access(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    url_role: str,
    untrusted_url: str,
):
    asset_name = "VODForge-Windows-Setup-v1.2.3.exe"
    payload_url = _release_download_url("v1.2.3", asset_name)
    checksum_url = _release_download_url("v1.2.3", "SHA256SUMS.txt")
    if url_role == "payload":
        payload_url = untrusted_url
    else:
        checksum_url = untrusted_url
    release = ReleaseInfo(
        version="1.2.3",
        tag_name="v1.2.3",
        name="VODForge 1.2.3",
        html_url=f"https://github.com/{GITHUB_REPOSITORY}/releases/tag/v1.2.3",
        notes="",
        assets=(
            ReleaseAsset(asset_name, payload_url, 8),
            ReleaseAsset("SHA256SUMS.txt", checksum_url, 80),
        ),
    )
    network_calls: list[str] = []

    def unexpected_urlopen(request, **_kwargs):
        network_calls.append(request.full_url)
        raise AssertionError("untrusted release data reached the network boundary")

    monkeypatch.setattr(
        "yt_downloader.updates.urllib.request.urlopen", unexpected_urlopen
    )

    destination = tmp_path / "updates"
    with pytest.raises(RuntimeError, match="invalid download URL"):
        download_verified_update(
            release, destination, platform_name="win32", machine="AMD64"
        )

    assert network_calls == []
    assert not destination.exists()


def test_verified_update_rejects_incoherent_release_version_before_network_access(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
):
    asset_name = "VODForge-Windows-Setup-v1.2.3.exe"
    release = ReleaseInfo(
        version="1.2.3",
        tag_name="v9.9.9",
        name="VODForge 1.2.3",
        html_url=f"https://github.com/{GITHUB_REPOSITORY}/releases/tag/v9.9.9",
        notes="",
        assets=(
            ReleaseAsset(asset_name, _release_download_url("v9.9.9", asset_name), 8),
            ReleaseAsset(
                "SHA256SUMS.txt",
                _release_download_url("v9.9.9", "SHA256SUMS.txt"),
                80,
            ),
        ),
    )
    network_calls: list[str] = []

    def unexpected_urlopen(request, **_kwargs):
        network_calls.append(request.full_url)
        raise AssertionError("incoherent release identity reached the network boundary")

    monkeypatch.setattr(
        "yt_downloader.updates.urllib.request.urlopen", unexpected_urlopen
    )
    destination = tmp_path / "updates"

    with pytest.raises(RuntimeError, match="invalid version metadata"):
        download_verified_update(
            release, destination, platform_name="win32", machine="AMD64"
        )

    assert network_calls == []
    assert not destination.exists()


def _write_mac_app(
    app_path: Path, *, bundle_id: str = "com.snowfallhd.vodforge"
) -> None:
    contents = app_path / "Contents"
    contents.mkdir(parents=True, exist_ok=True)
    (contents / "MacOS").mkdir(exist_ok=True)
    (contents / "MacOS/VODForge").write_bytes(b"fixture executable")
    with (contents / "Info.plist").open("wb") as handle:
        plistlib.dump({"CFBundleIdentifier": bundle_id}, handle)


# Programs that are placeholders for Apple's developer tools: on a Mac
# without Xcode or the Command Line Tools they fail with exit 1.
DEVELOPER_TOOL_PROGRAMS = {"/usr/bin/xcrun", "/usr/bin/stapler", "/usr/bin/xcodebuild"}


def _mac_verification_runner(
    *, team_id: str = MACOS_TEAM_ID, source: str = "Notarized Developer ID"
):
    """Behave like a stock Mac: no developer tools, only system programs."""

    def run(command, **_kwargs):
        if command[0] in DEVELOPER_TOOL_PROGRAMS:
            return subprocess.CompletedProcess(
                command,
                1,
                stdout="",
                stderr="xcrun: error: invalid active developer path "
                "(/Library/Developer/CommandLineTools), missing xcrun",
            )
        stderr = ""
        if command[:3] == ["/usr/bin/codesign", "-d", "--verbose=4"]:
            stderr = f"Identifier=com.snowfallhd.vodforge\nTeamIdentifier={team_id}\n"
        if command[0] == "/usr/sbin/spctl":
            stderr = f"{command[-1]}: accepted\nsource={source}\n"
        return subprocess.CompletedProcess(command, 0, stdout="", stderr=stderr)

    return run


def test_running_macos_app_finds_only_enclosing_bundle():
    executable = Path("/Applications/VODForge.app/Contents/MacOS/VODForge")
    assert running_macos_app(executable) == Path("/Applications/VODForge.app")
    assert running_macos_app(Path("/usr/local/bin/vodforge")) is None


def test_macos_update_requires_exact_bundle_and_team_identity(tmp_path: Path):
    app_path = tmp_path / "VODForge.app"
    _write_mac_app(app_path)
    verify_macos_app(app_path, runner=_mac_verification_runner())

    with pytest.raises(RuntimeError, match="configured team"):
        verify_macos_app(app_path, runner=_mac_verification_runner(team_id="WRONGTEAM"))

    _write_mac_app(app_path, bundle_id="com.example.impostor")
    with pytest.raises(RuntimeError, match="wrong application identifier"):
        verify_macos_app(app_path, runner=_mac_verification_runner())


def test_macos_update_requires_apple_notarization(tmp_path: Path):
    app_path = tmp_path / "VODForge.app"
    _write_mac_app(app_path)
    # Signed by us but not notarized: Gatekeeper accepts it only as a
    # developer-signed app, so the update must be refused.
    with pytest.raises(RuntimeError, match="not notarized"):
        verify_macos_app(
            app_path, runner=_mac_verification_runner(source="Developer ID")
        )


def test_macos_update_runs_only_programs_every_mac_has(tmp_path: Path):
    """A Mac without Xcode or the Command Line Tools must still update."""
    app_path = tmp_path / "VODForge.app"
    _write_mac_app(app_path)
    commands = []
    runner = _mac_verification_runner()

    def recording(command, **kwargs):
        commands.append(command[0])
        return runner(command, **kwargs)

    verify_macos_app(app_path, runner=recording)
    assert commands and not set(commands) & DEVELOPER_TOOL_PROGRAMS


def test_prepare_macos_update_extracts_direct_bundle_and_verifies_it(tmp_path: Path):
    archive = tmp_path / "VODForge-macOS-arm64-v1.2.3.zip"
    archive.write_bytes(b"release archive")
    target = tmp_path / "Applications" / "VODForge.app"
    _write_mac_app(target)

    def runner(command, **kwargs):
        if command[:4] == ["/usr/bin/ditto", "-x", "-k", str(archive)]:
            _write_mac_app(Path(command[-1]) / "VODForge.app")
        return _mac_verification_runner()(command, **kwargs)

    plan = prepare_macos_update(archive, target, runner=runner)
    assert plan.source_app == plan.staging_root / "VODForge.app"
    assert plan.target_app == target
    assert plan.staging_root.name.startswith("staged-")


def test_macos_swap_script_reverifies_and_rolls_back(tmp_path: Path):
    staging = tmp_path / "updates" / "v1.2.3" / "staged-test"
    source = staging / "VODForge.app"
    target = tmp_path / "Applications" / "VODForge.app"
    _write_mac_app(source)
    _write_mac_app(target)
    script = write_macos_swap_script(MacUpdatePlan(source, target, staging)).read_text()

    assert "codesign --verify --deep --strict" in script
    assert f"TeamIdentifier={MACOS_TEAM_ID}" in script
    assert "stapler" not in script and "xcrun" not in script
    assert "source=Notarized Developer ID" in script
    assert "spctl --assess" in script
    assert 'mv "$old_app" "$target_app"' in script


def test_launch_macos_update_uses_detached_argument_safe_handoff(tmp_path: Path):
    staging = tmp_path / "updates" / "v1.2.3" / "staged-test"
    source = staging / "VODForge.app"
    target = tmp_path / "Applications" / "VODForge.app"
    _write_mac_app(source)
    _write_mac_app(target)
    plan = MacUpdatePlan(source, target, staging)
    calls = []

    class Process:
        returncode = None

        def poll(self):
            return None

    def popen(command, **kwargs):
        calls.append((command, kwargs))
        return Process()

    launch_macos_update(
        plan, parent_pid=123, runner=_mac_verification_runner(), popen=popen
    )
    command, kwargs = calls[0]
    assert command[0] == "/bin/bash"
    assert command[2:] == ["123", str(source), str(target), str(staging)]
    assert kwargs["start_new_session"] is True
    assert kwargs["close_fds"] is True


def test_windows_update_requires_valid_owned_timestamped_signature(tmp_path: Path):
    installer = tmp_path / "VODForge-Windows-Setup-v1.2.3.exe"
    installer.write_bytes(b"signed installer")

    def valid_runner(command, **_kwargs):
        payload = json.dumps(
            {
                "Status": "Valid",
                "Subject": f"CN={WINDOWS_PUBLISHER}\nO={WINDOWS_PUBLISHER}",
                "Timestamp": "CN=Microsoft Time Stamp",
            }
        )
        return subprocess.CompletedProcess(command, 0, stdout=payload, stderr="")

    verify_windows_authenticode(installer, runner=valid_runner)

    def unsigned_runner(command, **_kwargs):
        return subprocess.CompletedProcess(
            command,
            0,
            stdout='{"Status":"NotSigned","Subject":"","Timestamp":""}',
            stderr="",
        )

    with pytest.raises(RuntimeError, match="Authenticode"):
        verify_windows_authenticode(installer, runner=unsigned_runner)

    def wrong_publisher_runner(command, **_kwargs):
        payload = json.dumps(
            {
                "Status": "Valid",
                "Subject": 'CN="Example Corp", O="Example Corp", C=US',
                "Timestamp": "CN=Microsoft Time Stamp",
            }
        )
        return subprocess.CompletedProcess(command, 0, stdout=payload, stderr="")

    with pytest.raises(RuntimeError, match="not published by"):
        verify_windows_authenticode(installer, runner=wrong_publisher_runner)


def test_windows_helper_is_hidden_and_requires_readiness(tmp_path):

    from yt_downloader.updates import launch_windows_update

    folder = tmp_path / "quoted ' ; $test"
    folder.mkdir()
    installer = folder / "VODForge-Windows-Setup-v1.2.3.exe"
    target = tmp_path / "VODForge.exe"
    installer.touch()
    target.touch()
    calls = []

    class Process:
        def poll(self):
            return None

    def spawn(command, **kwargs):
        calls.append((command, kwargs))
        assert command[-2] == "-File"
        assert len(subprocess.list2cmdline(command)) < 32767
        script = Path(command[-1]).read_text(encoding="utf-8-sig")
        ready = (
            re.search(r"\$ready = '((?:[^']|'')*)'", script).group(1).replace("''", "'")
        )
        Path(ready).write_text("ready")
        assert "quoted '' ; $test" in script
        assert "$windowBounds = @(100,80,1000,720)" in script
        assert script.index("WaitForExit(120000)") < script.index(
            "Start-Process -FilePath $installer"
        )
        assert script.index("$setup.ExitCode -ne 0") < script.index(
            "Start-Process -FilePath $executable"
        )
        assert "/VODFORGEHANDOFF=1" in script
        assert "/NORESTARTAPPLICATIONS" in script
        assert "Get-FileHash" in script
        return Process()

    receipt = launch_windows_update(
        installer,
        executable=target,
        parent_pid=123,
        window_bounds=(100, 80, 1000, 720),
        popen=spawn,
    )
    assert receipt.suffix == ".json"
    assert calls[0][1]["creationflags"] == 0x08000000
    assert "shell" not in calls[0][1]
    assert calls[0][0][1:5] == [
        "-NoProfile",
        "-NonInteractive",
        "-WindowStyle",
        "Hidden",
    ]


def test_windows_helper_start_failure_never_claims_handoff(tmp_path):
    from yt_downloader.updates import launch_windows_update

    target = tmp_path / "VODForge.exe"
    installer = tmp_path / "VODForge-Windows-Setup-v1.2.3.exe"
    target.touch()
    installer.touch()

    class FailedProcess:
        def poll(self):
            return 1

    with pytest.raises(RuntimeError, match="remains open"):
        launch_windows_update(
            installer, executable=target, popen=lambda *a, **k: FailedProcess()
        )


def test_windows_handoff_survives_a_locked_ready_file(monkeypatch, tmp_path):
    """The helper is running even when Windows refuses to delete its signal.

    PowerShell, an antivirus scan or the search indexer can still hold the
    ready file open (WinError 32). In 0.2.6 that undid a working handoff and
    told the user the update failed while the helper was already waiting.
    """
    from yt_downloader import updates

    target = tmp_path / "VODForge.exe"
    installer = tmp_path / "VODForge-Windows-Setup-v1.2.3.exe"
    target.touch()
    installer.touch()

    class Running:
        def poll(self):
            return None

        def terminate(self):
            raise AssertionError("a running helper must not be stopped")

    def spawn(command, **_kwargs):
        script = Path(command[-1]).read_text(encoding="utf-8-sig")
        ready = re.search(r"\$ready = '((?:[^']|'')*)'", script).group(1)
        Path(ready.replace("''", "'")).write_text("ready")
        return Running()

    original_unlink = Path.unlink

    def locked_unlink(self, *args, **kwargs):
        if self.suffix == ".ready":
            error = PermissionError(13, "The process cannot access the file")
            error.winerror = 32
            raise error
        return original_unlink(self, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", locked_unlink)
    receipt = updates.launch_windows_update(installer, executable=target, popen=spawn)
    assert receipt.suffix == ".json"


def test_windows_verification_does_not_open_console(monkeypatch, tmp_path):
    from yt_downloader import updates

    calls = []
    installer = tmp_path / "setup.exe"
    installer.touch()
    monkeypatch.setattr(updates.sys, "platform", "win32")

    def run(command, **kwargs):
        calls.append(kwargs)
        return subprocess.CompletedProcess(
            command,
            0,
            json.dumps(
                {
                    "Status": "Valid",
                    "Subject": f"CN={WINDOWS_PUBLISHER}\nO={WINDOWS_PUBLISHER}",
                    "Timestamp": "trusted",
                }
            ),
            "",
        )

    verify_windows_authenticode(installer, runner=run)
    assert calls[0]["creationflags"] == 0x08000000


@pytest.mark.parametrize("machine", ["arm64", "aarch64", "x86_64"])
def test_macos_update_prefers_exact_universal_zip_without_breaking_legacy(machine):
    version = "1.2.3"
    assets = tuple(
        ReleaseAsset(name, _release_download_url("v" + version, name), 10)
        for name in [
            "VODForge-macOS-arm64-v1.2.3.zip",
            "VODForge-macOS-x64-v1.2.3.zip",
            "VODForge-macOS-universal2-v1.2.30.zip",
            "VODForge-macOS-universal2-v1.2.3.dmg",
            "VODForge-macOS-universal2-v1.2.3.zip",
        ]
    )
    release = ReleaseInfo(
        version=version,
        tag_name="v1.2.3",
        name="release",
        html_url="",
        notes="",
        assets=assets,
    )
    assert (
        release_asset_for_platform(
            release, platform_name="darwin", machine=machine
        ).name
        == "VODForge-macOS-universal2-v1.2.3.zip"
    )
    legacy = ReleaseInfo(
        version=version,
        tag_name="v1.2.3",
        name="release",
        html_url="",
        notes="",
        assets=assets[:-1],
    )
    expected_arch = "arm64" if machine in {"arm64", "aarch64"} else "x64"
    assert (
        release_asset_for_platform(legacy, platform_name="darwin", machine=machine).name
        == f"VODForge-macOS-{expected_arch}-v1.2.3.zip"
    )
    assert (
        release_asset_for_platform(release, platform_name="win32", machine=machine)
        is None
    )
    assert (
        release_asset_for_platform(release, platform_name="linux", machine=machine)
        is None
    )
