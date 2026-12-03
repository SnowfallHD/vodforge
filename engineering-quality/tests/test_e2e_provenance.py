from __future__ import annotations

import os
import signal
import sys
from collections.abc import Iterator, Mapping
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from quality_harness import e2e_provenance
from quality_harness.e2e_provenance import (
    bundle_tree_receipt,
    preexisting_vodforge_processes,
    terminate_owned_group,
    verify_native_window_identity,
)


def test_attestation_accepts_saved_output_beneath_downloads_only(
    tmp_path: Path,
) -> None:
    root = tmp_path / "isolated"
    home = root / "home"
    output = home / "Downloads"
    state_paths = {
        "isolation_root": str(root),
        "home": str(home),
        "application_data": str(home / "app-data"),
        "history": str(home / "app-data" / "download-history.json"),
        "diagnostics": str(home / "logs"),
        "diagnostics_log": str(home / "logs" / "latest.log"),
        "output": str(output),
        "tmp": str(root / "tmp"),
    }
    attestation = {
        "schema_version": "1.0.0",
        "session_nonce": "nonce",
        "pid": 123,
        "ppid": 45,
        "executable": str(root / "VODForge"),
        "app_version": "0.2.3",
        "window_title": "VODForge [token]",
        "home": state_paths["home"],
        "application_data_dir": state_paths["application_data"],
        "history_path": state_paths["history"],
        "diagnostics_dir": state_paths["diagnostics"],
        "diagnostics_path": state_paths["diagnostics_log"],
        "output_root": str(output / "chosen-folder"),
        "tmp_dir": state_paths["tmp"],
        "renderer": "qt",
    }
    arguments = {
        "pid": 123,
        "ppid": 45,
        "executable": root / "VODForge",
        "session_nonce": "nonce",
        "window_token": "token",
        "app_version": "0.2.3",
        "state_paths": state_paths,
    }

    assert e2e_provenance._attestation_errors(attestation, **arguments) == []
    attestation["output_root"] = str(home / "Documents")
    assert "attestation output_root escaped the isolated Downloads directory" in (
        e2e_provenance._attestation_errors(attestation, **arguments)
    )


class _ProcessDouble:
    def __init__(self, info: dict[str, Any]) -> None:
        self.info = info
        self.pid = int(info["pid"])
        self.mutation_attempts: list[str] = []

    def kill(self) -> None:
        self.mutation_attempts.append("kill")

    def terminate(self) -> None:
        self.mutation_attempts.append("terminate")


class _PsutilDouble:
    class AccessDenied(Exception):
        pass

    class NoSuchProcess(Exception):
        pass

    class ZombieProcess(Exception):
        pass


class _PopenDouble:
    def __init__(self) -> None:
        self.wait_calls: list[float] = []

    def wait(self, timeout: float) -> int:
        self.wait_calls.append(timeout)
        return 0


class _NSDictionaryLike(Mapping[str, Any]):
    """Exercise the Mapping contract used by PyObjC without being a dict."""

    def __init__(self, values: dict[str, Any]) -> None:
        self._values = values

    def __getitem__(self, key: str) -> Any:
        return self._values[key]

    def __iter__(self) -> Iterator[str]:
        return iter(self._values)

    def __len__(self) -> int:
        return len(self._values)


def test_bundle_tree_receipt_detects_same_size_bundle_mutation(tmp_path: Path) -> None:
    bundle = tmp_path / "VODForge.app"
    executable = bundle / "Contents" / "MacOS" / "VODForge"
    executable.parent.mkdir(parents=True)
    executable.write_bytes(b"first-build")
    first = bundle_tree_receipt(bundle)

    executable.write_bytes(b"other-build")
    second = bundle_tree_receipt(bundle)

    assert executable.stat().st_size == len(b"first-build")
    assert first["entry_count"] == second["entry_count"]
    assert first["sha256"] != second["sha256"]


def test_preexisting_scan_is_read_only_and_finds_unrelated_vodforge(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    expected = (
        tmp_path / "candidate" / "VODForge.app" / "Contents" / "MacOS" / "VODForge"
    )
    candidate = _ProcessDouble(
        {
            "pid": 40102,
            "name": "VODForge",
            "exe": "/Applications/VODForge.app/Contents/MacOS/VODForge",
            "cmdline": ["/Applications/VODForge.app/Contents/MacOS/VODForge"],
            "create_time": 11.0,
        }
    )
    benign = _ProcessDouble(
        {
            "pid": 40103,
            "name": "python",
            "exe": "/usr/bin/python3",
            "cmdline": ["python3", "worker.py"],
            "create_time": 12.0,
        }
    )
    monkeypatch.setattr(e2e_provenance, "_psutil", lambda: _PsutilDouble)

    matches = preexisting_vodforge_processes(expected, process_iter=[benign, candidate])

    assert [item["pid"] for item in matches] == [40102]
    assert candidate.mutation_attempts == []
    assert benign.mutation_attempts == []


def test_owned_cleanup_refuses_group_with_prelaunch_process(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(e2e_provenance.sys, "platform", "darwin")
    process = _PopenDouble()
    older = {
        "pid": 811,
        "create_time": 99.0,
        "owned_create_time": False,
    }
    killpg_calls: list[tuple[int, signal.Signals]] = []
    monkeypatch.setattr(
        e2e_provenance, "owned_group_survivors", lambda _launch: [older]
    )
    monkeypatch.setattr(
        os,
        "killpg",
        lambda pgid, sig: killpg_calls.append((pgid, sig)),
        raising=False,
    )

    receipt = terminate_owned_group(process, {"pgid": 811, "create_time": 100.0})

    assert receipt["attempted"] is False
    assert receipt["verified_owned"] is False
    assert "older" in receipt["error"]
    assert killpg_calls == []
    assert process.wait_calls == []


def test_owned_cleanup_signals_only_attested_process_group(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(e2e_provenance.sys, "platform", "darwin")
    process = _PopenDouble()
    owned = {
        "pid": 912,
        "create_time": 100.0,
        "owned_create_time": True,
    }
    survivor_snapshots = iter([[owned], [owned], []])
    killpg_calls: list[tuple[int, signal.Signals]] = []
    monkeypatch.setattr(
        e2e_provenance,
        "owned_group_survivors",
        lambda _launch: next(survivor_snapshots),
    )
    monkeypatch.setattr(
        os,
        "killpg",
        lambda pgid, sig: killpg_calls.append((pgid, sig)),
        raising=False,
    )

    receipt = terminate_owned_group(
        process, {"pid": 912, "pgid": 912, "create_time": 100.0}, timeout=0.25
    )

    assert receipt["attempted"] is True
    assert receipt["verified_owned"] is True
    assert receipt["survivors_after"] == []
    assert killpg_calls == [(912, signal.SIGTERM)]
    assert process.wait_calls == [0.1]


@pytest.mark.parametrize(
    ("layer", "allow_modal", "expected"),
    [(0, False, True), (8, False, False), (8, True, True), (21, True, False)],
)
def test_native_window_identity_uses_core_graphics_owner_and_title(
    monkeypatch: pytest.MonkeyPatch,
    layer: int,
    allow_modal: bool,
    expected: bool,
) -> None:
    fake_quartz = SimpleNamespace(
        kCGWindowListOptionIncludingWindow=1,
        kCGWindowListExcludeDesktopElements=2,
        kCGWindowNumber="number",
        kCGWindowOwnerPID="pid",
        kCGWindowName="title",
        kCGWindowOwnerName="owner",
        kCGWindowLayer="layer",
        kCGWindowIsOnscreen="onscreen",
        kCGWindowBounds="bounds",
        CGWindowListCopyWindowInfo=lambda _options, _window_id: [
            {
                "number": 55,
                "pid": 987,
                "title": "VODForge [VFQ-0123456789ab-L1]",
                "owner": "VODForge",
                "layer": layer,
                "onscreen": True,
                "bounds": {"X": 10, "Y": 20, "Width": 800, "Height": 600},
            }
        ],
    )
    monkeypatch.setitem(sys.modules, "Quartz", fake_quartz)
    monkeypatch.setattr(e2e_provenance.sys, "platform", "darwin")

    receipt = verify_native_window_identity(
        window_id=55,
        expected_pid=987,
        expected_title="VODForge [VFQ-0123456789ab-L1]",
        allow_modal=allow_modal,
    )

    assert receipt["verified"] is expected
    assert receipt["owner_pid"] == 987
    assert receipt["onscreen"] is True

    mismatch = verify_native_window_identity(
        window_id=55,
        expected_pid=988,
        expected_title="VODForge [VFQ-0123456789ab-L1]",
        allow_modal=allow_modal,
    )
    assert mismatch["verified"] is False
    assert "native window owner PID mismatch" in mismatch["errors"]


def test_native_window_identity_accepts_pyobjc_mapping_semantics(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bounds = _NSDictionaryLike({"X": 10, "Y": 20, "Width": 800, "Height": 600})
    window = _NSDictionaryLike(
        {
            "number": 55,
            "pid": 987,
            "title": "VODForge [VFQ-0123456789ab-L1]",
            "owner": "VODForge",
            "layer": 0,
            "onscreen": True,
            "bounds": bounds,
        }
    )
    fake_quartz = SimpleNamespace(
        kCGWindowListOptionIncludingWindow=1,
        kCGWindowListExcludeDesktopElements=2,
        kCGWindowNumber="number",
        kCGWindowOwnerPID="pid",
        kCGWindowName="title",
        kCGWindowOwnerName="owner",
        kCGWindowLayer="layer",
        kCGWindowIsOnscreen="onscreen",
        kCGWindowBounds="bounds",
        CGWindowListCopyWindowInfo=lambda _options, _window_id: [
            {"number": object()},
            window,
        ],
    )
    monkeypatch.setitem(sys.modules, "Quartz", fake_quartz)
    monkeypatch.setattr(e2e_provenance.sys, "platform", "darwin")

    receipt = verify_native_window_identity(
        window_id=55,
        expected_pid=987,
        expected_title="VODForge [VFQ-0123456789ab-L1]",
    )

    assert not isinstance(window, dict)
    assert not isinstance(bounds, dict)
    assert receipt["verified"] is True
    assert receipt["window_id"] == 55
    assert receipt["owner_pid"] == 987
    assert receipt["bounds"] == {
        "X": 10,
        "Y": 20,
        "Width": 800,
        "Height": 600,
    }


@pytest.mark.skipif(sys.platform != "win32", reason="real Windows window required")
def test_windows_native_identity_rejects_wrong_owner_title_and_hidden_window() -> None:
    import win32api
    import win32con
    import win32gui

    title = "VODForge native provenance regression"
    hwnd = win32gui.CreateWindowEx(
        win32con.WS_EX_TOOLWINDOW | win32con.WS_EX_NOACTIVATE,
        "STATIC",
        title,
        win32con.WS_POPUP,
        40,
        40,
        400,
        200,
        0,
        0,
        win32api.GetModuleHandle(None),
        None,
    )
    try:
        win32gui.ShowWindow(hwnd, win32con.SW_SHOWNOACTIVATE)
        assert verify_native_window_identity(
            window_id=hwnd, expected_pid=os.getpid(), expected_title=title
        )["verified"]
        assert not verify_native_window_identity(
            window_id=hwnd, expected_pid=os.getpid() + 1, expected_title=title
        )["verified"]
        assert not verify_native_window_identity(
            window_id=hwnd, expected_pid=os.getpid(), expected_title="Wrong title"
        )["verified"]
        win32gui.ShowWindow(hwnd, win32con.SW_HIDE)
        assert not verify_native_window_identity(
            window_id=hwnd, expected_pid=os.getpid(), expected_title=title
        )["verified"]
    finally:
        win32gui.DestroyWindow(hwnd)


@pytest.mark.skipif(sys.platform != "win32", reason="real Windows process required")
def test_windows_live_process_binding_retains_parent_time_environment_and_hash(
    tmp_path: Path,
) -> None:
    import json
    import subprocess
    import time

    from quality_harness.util import sha256_file

    state_paths = {
        key: str(tmp_path / key)
        for key in ("isolation_root", "home", "xdg_data", "local_app_data", "tmp")
    }
    env = dict(os.environ)
    env.update(
        {
            "VODFORGE_QUALITY_E2E": "1",
            "VODFORGE_QUALITY_E2E_ISOLATION_ROOT": state_paths["isolation_root"],
            "VODFORGE_QUALITY_E2E_SESSION_NONCE": "test-nonce",
            "VODFORGE_QUALITY_E2E_WINDOW_TOKEN": "test-token",
            "HOME": state_paths["home"],
            "USERPROFILE": state_paths["home"],
            "APPDATA": str(Path(state_paths["home"]) / "AppData" / "Roaming"),
            "XDG_DATA_HOME": state_paths["xdg_data"],
            "LOCALAPPDATA": state_paths["local_app_data"],
            "TMPDIR": state_paths["tmp"],
            "TMP": state_paths["tmp"],
            "TEMP": state_paths["tmp"],
        }
    )
    process = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(30)"], env=env
    )
    try:
        time.sleep(0.5)
        observed = e2e_provenance._psutil().Process(process.pid)
        executable = Path(observed.exe()).resolve()
        attestation = tmp_path / "attestation.json"
        attestation.write_text(json.dumps({"fixture": "process binding only"}))
        assert (
            e2e_provenance._read_private_attestation(attestation)["fixture"]
            == "process binding only"
        )
        launch = {
            "pid": process.pid,
            "create_time": observed.create_time(),
            "expected_executable": str(executable),
            "executable_sha256": sha256_file(executable),
            "pgid": None,
            "harness_pid": os.getpid(),
            "state_paths": state_paths,
            "session_nonce": "test-nonce",
            "window_token": "test-token",
            "attestation_path": str(attestation),
            "attestation_sha256": sha256_file(attestation),
        }
        assert e2e_provenance.verify_live_launch(launch)["verified"] is True
        for key, value in (
            ("harness_pid", 1),
            ("create_time", 1.0),
            ("session_nonce", "wrong"),
            ("executable_sha256", "wrong"),
        ):
            assert (
                e2e_provenance.verify_live_launch({**launch, key: value})["verified"]
                is False
            )
    finally:
        process.terminate()
        process.wait(timeout=5)


@pytest.mark.skipif(
    sys.platform != "win32" or os.environ.get("VODFORGE_NATIVE_UI_TESTS") != "1",
    reason="Requires an interactive Windows desktop",
)
def test_capture_uses_owned_pixels_under_an_overlapping_window(tmp_path):
    import os
    import uuid

    import win32api
    import win32con
    import win32gui
    from PIL import Image
    from quality_harness.e2e_provenance import capture_windows_window

    name = f"VODForgeQACapture{uuid.uuid4().hex}"
    colors = {}
    instance = win32api.GetModuleHandle(None)

    def draw(hwnd, dc):
        win32gui.FillRect(dc, (0, 0, 120, 80), colors[hwnd])
        win32gui.FillRect(
            dc, (0, 0, 10, 10), win32gui.GetStockObject(win32con.WHITE_BRUSH)
        )

    def paint(hwnd, msg, wparam, lparam):
        if hwnd in colors and msg == win32con.WM_PAINT:
            dc, ps = win32gui.BeginPaint(hwnd)
            try:
                draw(hwnd, dc)
            finally:
                win32gui.EndPaint(hwnd, ps)
            return 0
        if hwnd in colors and msg in (win32con.WM_PRINT, win32con.WM_PRINTCLIENT):
            draw(hwnd, wparam)
            return 0
        return win32gui.DefWindowProc(hwnd, msg, wparam, lparam)

    cls = win32gui.WNDCLASS()
    cls.hInstance = instance
    cls.lpfnWndProc = paint
    cls.lpszClassName = name
    win32gui.RegisterClass(cls)
    try:
        for number, color in enumerate(((220, 30, 40), (20, 35, 210))):
            hwnd = win32gui.CreateWindowEx(
                win32con.WS_EX_NOACTIVATE | win32con.WS_EX_TOOLWINDOW,
                name,
                f"VODForge capture {number}",
                win32con.WS_POPUP,
                50,
                50,
                120,
                80,
                0,
                0,
                instance,
                None,
            )
            colors[hwnd] = win32gui.CreateSolidBrush(win32api.RGB(*color))
            win32gui.ShowWindow(hwnd, win32con.SW_SHOWNOACTIVATE)
            win32gui.SetWindowPos(
                hwnd, win32con.HWND_TOP, 50, 50, 120, 80, win32con.SWP_NOACTIVATE
            )
            win32gui.InvalidateRect(hwnd, None, False)
            win32gui.UpdateWindow(hwnd)
        below, above = colors
        assert win32gui.WindowFromPoint((90, 90)) == above
        for hwnd, number, expected in (
            (below, 0, (220, 30, 40)),
            (above, 1, (20, 35, 210)),
        ):
            path = tmp_path / f"owned-{number}.png"
            capture_windows_window(
                hwnd, os.getpid(), f"VODForge capture {number}", path
            )
            with Image.open(path) as picture:
                assert picture.getpixel((40, 40)) == expected
        rejected = tmp_path / "foreign.png"
        with pytest.raises(RuntimeError, match="owned"):
            capture_windows_window(below, 1, "VODForge capture 0", rejected)
        assert not rejected.exists()
    finally:
        for hwnd, brush in reversed(colors.items()):
            win32gui.DestroyWindow(hwnd)
            win32gui.DeleteObject(brush)
        win32gui.UnregisterClass(name, instance)
