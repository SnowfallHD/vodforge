from __future__ import annotations

import math
import os
import signal
import subprocess  # nosec B404 - owned child process lifecycle only
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, cast

import psutil


class ProcessOwnershipError(RuntimeError):
    """Raised when an abandoned child cannot be identified or stopped safely."""


class ActiveChildProcessRegistry:
    """Own live child registration, cancellation, reaping, and durable observation."""

    def __init__(self, *, diagnostic: Callable[[str], None] | None = None) -> None:
        self.processes: set[Any] = set()
        self._lock = threading.RLock()
        self._termination_lock = threading.RLock()
        self._observer: Callable[[str, Any], None] | None = None
        self._process_observers: dict[Any, Callable[[str, Any], None] | None] = {}
        self._diagnostic = diagnostic or (lambda _message: None)

    def set_diagnostic(self, diagnostic: Callable[[str], None]) -> None:
        self._diagnostic = diagnostic

    @property
    def inspection_lock(self) -> threading.RLock:
        """Expose read-side synchronization for compatibility and diagnostics."""

        return self._lock

    def set_observer(self, observer: Callable[[str, Any], None] | None) -> None:
        with self._lock:
            self._observer = observer

    @staticmethod
    def has_exited(process: Any, *, confirmed_exited: bool = False) -> bool:
        if confirmed_exited:
            return True
        poll = getattr(process, "poll", None)
        return bool(callable(poll) and poll() is not None)

    def terminate_and_reap(self, process: Any, *, timeout_seconds: float) -> None:
        with self._termination_lock:
            if self.has_exited(process):
                return
            try:
                process.terminate()
            except Exception as exc:  # noqa: BLE001 - provider adapters vary
                self._diagnostic(
                    f"child process terminate request failed: {type(exc).__name__}"
                )
            try:
                process.wait(timeout=timeout_seconds)
                return
            except subprocess.TimeoutExpired:
                pass
            try:
                process.kill()
            except Exception as exc:  # noqa: BLE001 - provider adapters vary
                self._diagnostic(
                    f"child process kill request failed: {type(exc).__name__}"
                )
            try:
                process.wait(timeout=timeout_seconds)
            except subprocess.TimeoutExpired as exc:
                raise RuntimeError(
                    "Child process did not stop after terminate and kill requests"
                ) from exc

    def register(self, process: Any, *, timeout_seconds: float) -> None:
        with self._lock:
            self.processes.add(process)
            observer = self._observer
            self._process_observers[process] = observer
        if observer is not None:
            try:
                observer("started", process)
            except Exception:
                self.finalize(process, timeout_seconds=timeout_seconds)
                raise

    def unregister(self, process: Any) -> None:
        with self._lock:
            self.processes.discard(process)
            observer = self._process_observers.pop(process, None)
        if observer is not None:
            try:
                observer("exited", process)
            except Exception as exc:  # noqa: BLE001 - exit remains authoritative
                self._diagnostic(
                    "active child exit receipt could not be saved: "
                    f"{type(exc).__name__}: {exc}"
                )

    def finalize(
        self,
        process: Any,
        *,
        timeout_seconds: float,
        confirmed_exited: bool = False,
    ) -> bool:
        if self.has_exited(process, confirmed_exited=confirmed_exited):
            self.unregister(process)
            return True
        try:
            self.terminate_and_reap(process, timeout_seconds=timeout_seconds)
        except Exception as exc:  # noqa: BLE001 - retain unconfirmed ownership
            self._diagnostic(
                "active child process remains live after cleanup attempt: "
                f"{type(exc).__name__}: {exc}"
            )
        if self.has_exited(process):
            self.unregister(process)
            return True
        self._diagnostic(
            "active child process remains registered because exit could not be confirmed"
        )
        return False

    def terminate_all(
        self,
        *,
        timeout_seconds: float,
        deadline_monotonic: float | None = None,
    ) -> None:
        with self._lock:
            active = tuple(self.processes)
        for process in active:
            child_timeout = timeout_seconds
            if deadline_monotonic is not None:
                remaining = deadline_monotonic - time.monotonic()
                if remaining <= 0:
                    self._diagnostic(
                        "active child process cleanup deadline reached before every child was reaped"
                    )
                    break
                child_timeout = max(0.01, min(timeout_seconds, remaining / 2))
            try:
                self.terminate_and_reap(process, timeout_seconds=child_timeout)
            except Exception as exc:  # noqa: BLE001 - shutdown continues
                self._diagnostic(
                    f"active child process cleanup failed: {type(exc).__name__}: {exc}"
                )
            finally:
                if self.has_exited(process):
                    self.unregister(process)


ACTIVE_CHILD_PROCESS_REGISTRY = ActiveChildProcessRegistry()


def capture_owned_process(
    process: Any,
    command: list[str],
    *,
    timeout_seconds: float,
    control_check: Callable[[], None] | None,
) -> subprocess.CompletedProcess[str]:
    """Read a registered child while its owner retains cancellation and cleanup."""
    deadline = time.monotonic() + timeout_seconds
    while True:
        if control_check is not None:
            control_check()
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise subprocess.TimeoutExpired(command, timeout_seconds)
        try:
            stdout, stderr = process.communicate(timeout=min(0.10, remaining))
        except subprocess.TimeoutExpired:
            continue
        return subprocess.CompletedProcess(
            command, process.returncode, stdout or "", stderr or ""
        )


def process_command(pid: int) -> str | None:
    """Only a confirmed absent process returns None; unreadable is not dead."""
    if pid <= 1:
        return None
    try:
        process = psutil.Process(pid)
        if not process.is_running() or process.status() == psutil.STATUS_ZOMBIE:
            return None
        argv = process.cmdline()
    except (psutil.NoSuchProcess, psutil.ZombieProcess):
        return None
    except (psutil.Error, OSError) as exc:
        raise ProcessOwnershipError(
            "The process identity could not be read safely."
        ) from exc
    if not argv:
        raise ProcessOwnershipError(
            "The live process has no readable command identity."
        )
    # Inspection only. This string is never executed or transmitted.
    return " ".join(argv)


def _wait_for_pid_exit(pid: int, *, timeout_seconds: float) -> bool:
    """Wait for conclusive exit; unreadable identity never authorizes a signal."""
    deadline = time.monotonic() + timeout_seconds
    inspection_error = None
    while True:
        try:
            if process_command(pid) is None:
                return True
            inspection_error = None
        except ProcessOwnershipError as exc:
            # macOS can refuse cmdline briefly while a signalled orphan exits.
            # Keep waiting for a conclusive read without treating denial as exit.
            inspection_error = exc
        if time.monotonic() >= deadline:
            if inspection_error is not None:
                raise inspection_error
            return False
        time.sleep(0.05)


def process_birth_time(pid: int) -> float | None:
    """Only a conclusive missing PID is absent; denied birth inspection stays unknown."""
    try:
        return psutil.Process(pid).create_time()
    except (psutil.NoSuchProcess, psutil.ZombieProcess):
        return None
    except (psutil.Error, OSError) as exc:
        raise ProcessOwnershipError(
            "The process creation identity is unreadable."
        ) from exc


def terminate_pid(
    pid: int, *, timeout_seconds: float = 5.0, expected_create_time: float | None = None
) -> bool:
    if expected_create_time is not None:
        try:
            process = psutil.Process(pid)
            if process.create_time() != expected_create_time:
                return False
            # psutil's process-bound terminate/kill guard against PID reuse.
            process.terminate()
            try:
                process.wait(timeout_seconds)
            except psutil.TimeoutExpired:
                process.kill()
                process.wait(timeout_seconds)
            return True
        except (psutil.NoSuchProcess, psutil.ZombieProcess):
            return True
        except (psutil.Error, OSError):
            return False
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        return True
    except OSError:
        return False
    if _wait_for_pid_exit(pid, timeout_seconds=timeout_seconds):
        return True
    try:
        os.kill(pid, signal.SIGKILL)
    except ProcessLookupError:
        return True
    except OSError:
        return False
    return _wait_for_pid_exit(pid, timeout_seconds=timeout_seconds)


def terminate_recorded_children(
    children: Sequence[Mapping[str, Any]],
    staging_dirs: Sequence[Path],
    *,
    command_reader: Callable[[int], str | None] = process_command,
    pid_terminator: Callable[[int], bool] = terminate_pid,
    birth_reader: Callable[[int], float | None] = process_birth_time,
) -> None:
    """Terminate only children identity- and transaction-bound by recorded argv."""

    stage_markers = [str(path) for path in staging_dirs]
    for child in children:
        pid = child.get("pid")
        if type(pid) is not int or pid <= 1:
            raise ProcessOwnershipError("The active-run child record is invalid.")
        birth = child.get("birth_time")
        # Exactly int or float (not bool), finite and positive.
        verified_birth = (
            isinstance(birth, (int, float))
            and not isinstance(birth, bool)
            and math.isfinite(birth)
            and birth > 0
        )
        if verified_birth:
            # Compare the creation time first. After a restart the recorded PID
            # often belongs to another process, sometimes a protected one whose
            # command line Windows won't disclose (Access denied); a different
            # creation time already proves it isn't ours, so never read it.
            current_birth = birth_reader(pid)
            if current_birth is None or current_birth != birth:
                continue  # conclusively absent/reused; never signal the successor PID
        command = command_reader(pid)
        if command is None:
            continue
        if not verified_birth:
            raise ProcessOwnershipError(
                "The live legacy child has no verified creation identity; preserved without signalling."
            )
        argv = child.get("argv")
        expected_executable = str(argv[0]) if isinstance(argv, list) and argv else ""
        executable_identities = {expected_executable}
        if expected_executable:
            try:
                executable_identities.add(
                    str(Path(expected_executable).expanduser().resolve(strict=False))
                )
            except OSError:
                pass
        if (
            not expected_executable
            or not any(
                command == identity or command.startswith(identity + " ")
                for identity in executable_identities
            )
            or not any(marker in command for marker in stage_markers)
        ):
            raise ProcessOwnershipError(
                f"Refusing to stop PID {pid}; its identity is not bound to the "
                "recorded VODForge staging transaction."
            )
        stopped = (
            terminate_pid(pid, expected_create_time=float(cast(float, birth)))
            if pid_terminator is terminate_pid
            else pid_terminator(pid)
        )
        if not stopped:
            raise ProcessOwnershipError(
                f"VODForge could not stop abandoned child PID {pid}."
            )
