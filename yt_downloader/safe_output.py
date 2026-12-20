from __future__ import annotations

import errno
import json
import os
import shutil
import stat
import time
import uuid
from collections.abc import Callable, Iterator, Sequence
from contextlib import ExitStack, contextmanager, suppress
from pathlib import Path

try:
    import fcntl
except ImportError:  # Windows renames staged files and never copies them.
    fcntl = None  # type: ignore[assignment]


class UnsafeOutputPathError(RuntimeError):
    """Raised when a final output path can escape its selected root."""


def is_macos_companion(name: str) -> bool:
    """Whether a name is the hidden file macOS keeps beside each real one.

    Drives such as exFAT can't store extended attributes, so macOS writes them to
    ``._Video.mp4``. It has the media's suffix but holds no media.
    """
    return name.startswith("._")


def is_symlink_or_reparse(stat_result: os.stat_result) -> bool:
    if stat.S_ISLNK(stat_result.st_mode):
        return True
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    return bool(getattr(stat_result, "st_file_attributes", 0) & reparse_flag)


def _same_file(first: os.stat_result, second: os.stat_result) -> bool:
    return (first.st_dev, first.st_ino) == (second.st_dev, second.st_ino)


def _resolved_beneath(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
    except ValueError:
        return False
    return True


def _lexical_destination_parts(
    root: Path, destination: Path
) -> tuple[Path, Path, tuple[str, ...], str]:
    root_absolute = Path(os.path.abspath(os.fspath(root)))
    destination_absolute = Path(os.path.abspath(os.fspath(destination)))
    try:
        relative = destination_absolute.relative_to(root_absolute)
    except ValueError as exc:
        raise UnsafeOutputPathError(
            "The final output path is outside the selected destination."
        ) from exc
    if not relative.parts or relative.name in {"", ".", ".."}:
        raise UnsafeOutputPathError("The final output filename is invalid.")
    parent_parts = tuple(relative.parts[:-1])
    if any(part in {"", ".", ".."} for part in parent_parts):
        raise UnsafeOutputPathError(
            "The final output path contains an unsafe directory component."
        )
    return root_absolute, destination_absolute, parent_parts, relative.name


def _directory_open_flags() -> int:
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
    flags |= getattr(os, "O_NOFOLLOW", 0)
    flags |= getattr(os, "O_CLOEXEC", 0)
    return flags


def _open_directory_at(
    parent_fd: int, name: str, *, purpose: str = "final output"
) -> int:
    try:
        descriptor = os.open(name, _directory_open_flags(), dir_fd=parent_fd)
    except OSError as exc:
        raise UnsafeOutputPathError(
            f"The {purpose} directory component {name!r} is not a safe directory."
        ) from exc
    try:
        path_stat = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
        descriptor_stat = os.fstat(descriptor)
        if (
            is_symlink_or_reparse(path_stat)
            or not stat.S_ISDIR(path_stat.st_mode)
            or not _same_file(path_stat, descriptor_stat)
        ):
            raise UnsafeOutputPathError(
                f"The {purpose} directory component {name!r} changed or redirects elsewhere."
            )
        return descriptor
    except Exception:
        os.close(descriptor)
        raise


def _walk_directory_fds(root_fd: int, parts: Sequence[str], *, create: bool) -> int:
    current_fd = os.dup(root_fd)
    try:
        for part in parts:
            if create:
                try:
                    os.mkdir(part, mode=0o777, dir_fd=current_fd)
                except FileExistsError:
                    pass
                except OSError as exc:
                    if exc.errno != errno.EEXIST:
                        raise
            next_fd = _open_directory_at(current_fd, part)
            os.close(current_fd)
            current_fd = next_fd
        return current_fd
    except Exception:
        os.close(current_fd)
        raise


def _restrict_private_directory_fd(descriptor: int, label: str) -> None:
    descriptor_stat = os.fstat(descriptor)
    if not stat.S_ISDIR(descriptor_stat.st_mode):
        raise UnsafeOutputPathError(f"The {label} is not a directory.")
    os.fchmod(descriptor, 0o700)
    if stat.S_IMODE(os.fstat(descriptor).st_mode) != 0o700:
        raise PermissionError(
            f"The {label} permissions could not be restricted to 0700."
        )


def _create_private_staging_posix(root_real: Path, *, attempts: int) -> Path:
    try:
        root_fd = os.open(root_real, _directory_open_flags())
    except OSError as exc:
        raise UnsafeOutputPathError(
            "The selected output root could not be opened safely for staging."
        ) from exc
    try:
        try:
            os.mkdir(".vfstage", mode=0o700, dir_fd=root_fd)
        except FileExistsError:
            pass
        staging_root_fd = _open_directory_at(
            root_fd, ".vfstage", purpose="VODForge staging"
        )
        try:
            _restrict_private_directory_fd(staging_root_fd, "VODForge staging root")
            for _attempt in range(attempts):
                token = uuid.uuid4().hex[:8]
                try:
                    os.mkdir(token, mode=0o700, dir_fd=staging_root_fd)
                except FileExistsError:
                    continue
                child_fd: int | None = None
                try:
                    child_fd = _open_directory_at(
                        staging_root_fd,
                        token,
                        purpose="VODForge staging",
                    )
                    _restrict_private_directory_fd(
                        child_fd, "VODForge run staging directory"
                    )
                    return root_real / ".vfstage" / token
                except Exception:
                    try:
                        os.rmdir(token, dir_fd=staging_root_fd)
                    except OSError:
                        pass
                    raise
                finally:
                    if child_fd is not None:
                        os.close(child_fd)
        finally:
            os.close(staging_root_fd)
    finally:
        os.close(root_fd)
    raise RuntimeError("VODForge could not allocate a unique staging directory.")


def _create_private_staging_portable(root_real: Path, *, attempts: int) -> Path:
    staging_root = root_real / ".vfstage"
    try:
        staging_root.mkdir(mode=0o700)
    except FileExistsError:
        pass
    root_stat = staging_root.lstat()
    if is_symlink_or_reparse(root_stat) or not stat.S_ISDIR(root_stat.st_mode):
        raise UnsafeOutputPathError(
            "The VODForge staging root redirects or is not a directory."
        )
    if os.name != "nt":
        staging_root.chmod(0o700)
        if stat.S_IMODE(staging_root.stat().st_mode) != 0o700:
            raise PermissionError(
                "The VODForge staging root permissions could not be restricted to 0700."
            )
    for _attempt in range(attempts):
        staging = staging_root / uuid.uuid4().hex[:8]
        try:
            staging.mkdir(mode=0o700)
        except FileExistsError:
            continue
        staging_stat = staging.lstat()
        if is_symlink_or_reparse(staging_stat) or not stat.S_ISDIR(
            staging_stat.st_mode
        ):
            raise UnsafeOutputPathError(
                "The VODForge run staging directory redirects or is not a directory."
            )
        if os.name != "nt":
            staging.chmod(0o700)
            if stat.S_IMODE(staging.stat().st_mode) != 0o700:
                raise PermissionError(
                    "The VODForge run staging permissions could not be restricted to 0700."
                )
        return staging
    raise RuntimeError("VODForge could not allocate a unique staging directory.")


def create_private_staging_directory(output_root: Path, *, attempts: int = 16) -> Path:
    """Create private same-volume staging without following descendants."""
    root_absolute = Path(os.path.abspath(os.fspath(output_root)))
    root_absolute.mkdir(parents=True, exist_ok=True)
    try:
        root_real = root_absolute.resolve(strict=True)
    except OSError as exc:
        raise UnsafeOutputPathError(
            "The selected output root could not be resolved for staging."
        ) from exc
    if not root_real.is_dir():
        raise UnsafeOutputPathError("The selected output root is not a directory.")
    supports_secure_dir_fds = (
        os.name != "nt"
        and hasattr(os, "O_NOFOLLOW")
        and os.open in os.supports_dir_fd
        and os.mkdir in os.supports_dir_fd
        and os.stat in os.supports_dir_fd
    )
    if supports_secure_dir_fds:
        return _create_private_staging_posix(root_real, attempts=attempts)
    return _create_private_staging_portable(root_real, attempts=attempts)


def _remove_idle_staging_root(staging_root: Path) -> bool:
    """Remove an idle VODForge root, tolerating Finder's private metadata only."""

    if staging_root.name != ".vfstage":
        return False
    try:
        root_stat = staging_root.lstat()
    except FileNotFoundError:
        return True
    if is_symlink_or_reparse(root_stat) or not stat.S_ISDIR(root_stat.st_mode):
        return False

    supports_secure_dir_fds = (
        os.name != "nt"
        and hasattr(os, "O_NOFOLLOW")
        and os.open in os.supports_dir_fd
        and os.stat in os.supports_dir_fd
        and os.unlink in os.supports_dir_fd
    )
    if supports_secure_dir_fds:
        try:
            root_fd = os.open(staging_root, _directory_open_flags())
        except OSError:
            return False
        try:
            entries = os.listdir(root_fd)
            if entries == [".DS_Store"]:
                finder_stat = os.stat(
                    ".DS_Store", dir_fd=root_fd, follow_symlinks=False
                )
                if is_symlink_or_reparse(finder_stat) or not stat.S_ISREG(
                    finder_stat.st_mode
                ):
                    return False
                os.unlink(".DS_Store", dir_fd=root_fd)
            elif entries:
                return False
        except OSError:
            return False
        finally:
            os.close(root_fd)
    else:
        try:
            portable_entries = list(staging_root.iterdir())
        except OSError:
            return False
        if len(portable_entries) == 1 and portable_entries[0].name == ".DS_Store":
            try:
                finder_stat = portable_entries[0].lstat()
                if is_symlink_or_reparse(finder_stat) or not stat.S_ISREG(
                    finder_stat.st_mode
                ):
                    return False
                portable_entries[0].unlink()
            except OSError:
                return False
        elif portable_entries:
            return False

    try:
        staging_root.rmdir()
    except OSError:
        return False
    return True


@contextmanager
def open_staging_file(stage: Path, leaf: str, *, append: bool = False):
    """Open a private transaction leaf, refusing redirects and shared inodes."""
    if (
        stage.parent.name != ".vfstage"
        or stage.name in {"", ".", ".."}
        or Path(leaf).name != leaf
        or leaf in {"", ".", ".."}
    ):
        raise UnsafeOutputPathError("Invalid staging file.")
    flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND if append else os.O_RDONLY
    flags |= (
        getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_NONBLOCK", 0)
        | getattr(os, "O_BINARY", 0)
    )
    root = stage.parent.parent
    with ExitStack() as stack:
        directory_fd = None
        name = os.fspath(stage / leaf)
        if os.name == "nt":
            _verify_windows_directory_chain(
                root, root, (".vfstage", stage.name), create=False
            )
            try:
                existing = (stage / leaf).lstat()
            except FileNotFoundError:
                pass
            else:
                if is_symlink_or_reparse(existing) or not stat.S_ISREG(
                    existing.st_mode
                ):
                    raise UnsafeOutputPathError("Unsafe staging file.")
        else:
            root_fd = os.open(root, _directory_open_flags())
            stack.callback(os.close, root_fd)
            directory_fd = _walk_directory_fds(
                root_fd, (".vfstage", stage.name), create=False
            )
            stack.callback(os.close, directory_fd)
            name = leaf
        fd = os.open(name, flags, 0o600, dir_fd=directory_fd)
        handle = stack.enter_context(os.fdopen(fd, "ab" if append else "rb"))
        actual = os.fstat(fd)
        entry = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
        if (
            not stat.S_ISREG(actual.st_mode)
            or actual.st_nlink != 1
            or is_symlink_or_reparse(entry)
            or not _same_file(actual, entry)
        ):
            raise UnsafeOutputPathError("Unsafe staging file.")
        if os.name == "nt":
            _verify_windows_directory_chain(
                root, root, (".vfstage", stage.name), create=False
            )
        yield handle


def cleanup_private_staging_directory(staging_dir: Path) -> bool:
    """Remove one transaction and its idle root without touching unknown entries."""

    staging = Path(staging_dir)
    staging_root = staging.parent
    if staging_root.name != ".vfstage" or staging.name in {"", ".", ".."}:
        return False
    try:
        staging_stat = staging.lstat()
    except FileNotFoundError:
        return _remove_idle_staging_root(staging_root)
    if is_symlink_or_reparse(staging_stat) or not stat.S_ISDIR(staging_stat.st_mode):
        return False
    # The staged file is the proof of what a crash left behind. Use it first.
    discard_unfinished_copy(staging)
    shutil.rmtree(staging, ignore_errors=True)
    if os.path.lexists(staging):
        return False
    return _remove_idle_staging_root(staging_root)


def cleanup_abandoned_staging_transactions(staging_dirs: Sequence[Path]) -> None:
    """Safely remove only recorded private transactions after child shutdown."""

    for value in staging_dirs:
        staging_dir = Path(value)
        if staging_dir.parent.name != ".vfstage":
            raise UnsafeOutputPathError(
                "An abandoned staging record is outside a VODForge staging root."
            )
        cleanup_private_staging_directory(staging_dir)
        if os.path.lexists(staging_dir):
            raise UnsafeOutputPathError(
                f"VODForge could not safely clean abandoned staging transaction {staging_dir}."
            )


def _reject_unsafe_leaf_at(parent_fd: int, name: str) -> None:
    try:
        leaf_stat = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
    except FileNotFoundError:
        return
    if is_symlink_or_reparse(leaf_stat) or not stat.S_ISREG(leaf_stat.st_mode):
        raise UnsafeOutputPathError(
            "The final output filename already redirects or is not a regular file."
        )


def _leaf_exists_at(parent_fd: int, name: str) -> bool:
    try:
        os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
    except FileNotFoundError:
        return False
    return True


# How a drive without hard links (exFAT, FAT32, some network shares) refuses one.
_HARD_LINK_UNSUPPORTED = frozenset(
    {errno.ENOTSUP, errno.EOPNOTSUPP, errno.EPERM, errno.ENOSYS}
)
_COPY_CHUNK_BYTES = 1024 * 1024
# Names the file being copied, so a crash does not leave a broken output behind.
_UNFINISHED_COPY_NOTE = "unfinished-copy.json"


def _is_open_file_at(descriptor: int, parent_fd: int, name: str) -> bool:
    try:
        entry = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
    except FileNotFoundError:
        return False
    return _same_file(os.fstat(descriptor), entry)


def _retire_unfinished_copy(
    descriptor: int, parent_fd: int, name: str, written: int
) -> None:
    """Remove our unfinished copy without ever deleting by its public name.

    Another program can save onto that name between a check and a delete. Move
    the entry to a private name first, then delete it only if it is still ours.
    """
    if (
        not _is_open_file_at(descriptor, parent_fd, name)
        or os.fstat(descriptor).st_size != written
    ):
        return  # Replaced, or written to by another program. Leave it alone.
    private = f".vodforge-unfinished-{uuid.uuid4().hex}"
    try:
        os.rename(name, private, src_dir_fd=parent_fd, dst_dir_fd=parent_fd)
    except FileNotFoundError:
        return
    if not _is_open_file_at(descriptor, parent_fd, private):
        # Another program saved here just now. Return its file to its name. If
        # that name is taken again, both files stay.
        returning = os.open(
            private, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0), dir_fd=parent_fd
        )
        try:
            _copy_to_new_leaf(returning, parent_fd, name, None)
        finally:
            os.close(returning)
    os.unlink(private, dir_fd=parent_fd)


def _copy_to_new_leaf(
    source_fd: int,
    parent_fd: int,
    name: str,
    control_check: Callable[[], None] | None,
) -> None:
    """Copy into a file this call creates, so no existing file is replaced.

    Renaming over a reserved name could destroy a file another program saved
    there after the last check. The unfinished copy is visible meanwhile.
    """
    descriptor = os.open(
        name,
        os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0),
        stat.S_IMODE(os.fstat(source_fd).st_mode),
        dir_fd=parent_fd,
    )
    written = 0
    try:
        try:
            while chunk := os.read(source_fd, _COPY_CHUNK_BYTES):
                if control_check is not None:
                    control_check()
                remaining = memoryview(chunk)
                while remaining:
                    count = os.write(descriptor, remaining)
                    written += count
                    remaining = remaining[count:]
            os.fsync(descriptor)
            if control_check is not None:
                control_check()
            if (
                not _is_open_file_at(descriptor, parent_fd, name)
                or os.fstat(descriptor).st_size != written
            ):
                raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), name)
        except BaseException:
            # The original failure matters more than a failed cleanup.
            with suppress(OSError):
                _retire_unfinished_copy(descriptor, parent_fd, name, written)
            raise
    finally:
        os.close(descriptor)


@contextmanager
def _noted_unfinished_copy(
    source: Path, root_real: Path, output_parts: Sequence[str]
) -> Iterator[None]:
    """Name the intended output in its staging folder while it is being copied.

    The lock ends with this process, however it ends, so another window can tell
    a copy in progress from an abandoned one.
    """
    stage = next((p for p in source.parents if p.parent.name == ".vfstage"), None)
    if stage is None or stage.parent.parent.resolve() != root_real:
        yield
        return
    note = stage / _UNFINISHED_COPY_NOTE
    with open(note, "x", encoding="utf-8") as stream:
        with suppress(OSError):  # Unlockable drives are never cleaned by others.
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        json.dump(
            {
                "output": list(output_parts),
                "staged": list(source.relative_to(stage).parts),
            },
            stream,
        )
        stream.flush()
        os.fsync(stream.fileno())
        try:
            yield
        finally:
            with suppress(OSError):
                note.unlink()


def _noted_parts(value: object) -> tuple[str, ...]:
    if (
        not isinstance(value, list)
        or not value
        or not all(
            isinstance(part, str)
            and part not in {"", ".", ".."}
            and "/" not in part
            and "\0" not in part
            for part in value
        )
    ):
        raise ValueError("The unfinished copy note is invalid.")
    return tuple(value)


def _open_regular_at(directory_fd: int, name: str) -> int:
    descriptor = os.open(
        name,
        os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0),
        dir_fd=directory_fd,
    )
    if not stat.S_ISREG(os.fstat(descriptor).st_mode):
        os.close(descriptor)
        raise UnsafeOutputPathError("Expected a regular file.")
    return descriptor


def _is_unfinished_copy(
    output_fd: int, staged_fd: int, control_check: Callable[[], None] | None
) -> bool:
    """Whether the output is shorter than the staged file and matches its start."""
    size = os.fstat(output_fd).st_size
    if size >= os.fstat(staged_fd).st_size:
        return False  # A complete file is never removed.
    while chunk := os.read(output_fd, _COPY_CHUNK_BYTES):
        if control_check is not None:
            control_check()
        expected = b""
        while len(expected) < len(chunk):
            more = os.read(staged_fd, len(chunk) - len(expected))
            if not more:
                return False
            expected += more
        if chunk != expected:
            return False
    return True


def discard_unfinished_copy(
    stage: Path, control_check: Callable[[], None] | None = None
) -> bool:
    """Remove the broken output a crash left while copying from ``stage``.

    The noted file goes only if each byte matches the start of the staged file.
    Anything else at that name belongs to the user or another program.
    """
    if os.name == "nt" or stage.parent.name != ".vfstage":
        return False
    try:
        with ExitStack() as stack:
            handle = stack.enter_context(
                open_staging_file(stage, _UNFINISHED_COPY_NOTE)
            )
            note = json.loads(handle.read(64 * 1024))
            if not isinstance(note, dict):
                return False
            output = _noted_parts(note.get("output"))
            staged = _noted_parts(note.get("staged"))
            root_fd = os.open(stage.parent.parent, _directory_open_flags())
            stack.callback(os.close, root_fd)
            staged_parent = _walk_directory_fds(
                root_fd, (".vfstage", stage.name, *staged[:-1]), create=False
            )
            stack.callback(os.close, staged_parent)
            staged_fd = _open_regular_at(staged_parent, staged[-1])
            stack.callback(os.close, staged_fd)
            parent_fd = _walk_directory_fds(root_fd, output[:-1], create=False)
            stack.callback(os.close, parent_fd)
            output_fd = _open_regular_at(parent_fd, output[-1])
            stack.callback(os.close, output_fd)
            if not _is_unfinished_copy(output_fd, staged_fd, control_check):
                return False
            _retire_unfinished_copy(
                output_fd, parent_fd, output[-1], os.fstat(output_fd).st_size
            )
            return not _is_open_file_at(output_fd, parent_fd, output[-1])
    except (OSError, ValueError, UnsafeOutputPathError):
        return False


def discard_abandoned_copies(
    root: Path, control_check: Callable[[], None] | None = None
) -> None:
    """Clear copies that ended without cleanup, such as when a drive was pulled.

    The run that owned one has already failed, so startup recovery no longer
    knows it. Only a noted copy that no process holds, and whose broken output
    matches its staged file, is removed together with that staged file.
    """
    if fcntl is None:
        return
    staging_root = Path(os.path.abspath(os.fspath(root))) / ".vfstage"
    try:
        stages = sorted(staging_root.iterdir())
    except OSError:
        return
    for stage in stages:
        try:
            with open_staging_file(stage, _UNFINISHED_COPY_NOTE) as note:
                fcntl.flock(note.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                if discard_unfinished_copy(stage, control_check):
                    cleanup_private_staging_directory(stage)
        except (OSError, UnsafeOutputPathError):
            continue  # No note, or another VODForge is copying.


def _publish_new_leaf(
    source: Path,
    root_real: Path,
    parent_parts: Sequence[str],
    parent_fd: int,
    name: str,
    control_check: Callable[[], None] | None,
    on_copy: Callable[[], None] | None,
) -> None:
    """Give a staged file its final name, or fail if that name is taken."""
    if _leaf_exists_at(parent_fd, name):
        raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), name)
    try:
        os.link(source, name, dst_dir_fd=parent_fd, follow_symlinks=False)
    except OSError as error:
        if error.errno not in _HARD_LINK_UNSUPPORTED:
            raise
        source_fd = os.open(
            source,
            os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0),
        )
        try:
            if not stat.S_ISREG(os.fstat(source_fd).st_mode):
                raise UnsafeOutputPathError("Unsafe staging file.") from error
            if on_copy is not None:
                on_copy()
            with _noted_unfinished_copy(source, root_real, (*parent_parts, name)):
                _copy_to_new_leaf(source_fd, parent_fd, name, control_check)
        finally:
            os.close(source_fd)
    # The output is published. A leftover staged name is removed with its
    # staging folder; failing here would make a retry save a duplicate.
    with suppress(OSError):
        source.unlink()


def _commit_posix(
    source: Path,
    root_real: Path,
    destination_absolute: Path,
    parent_parts: Sequence[str],
    leaf_name: str,
    control_check: Callable[[], None] | None,
    replace_existing: bool,
    on_copy: Callable[[], None] | None,
) -> None:
    try:
        root_fd = os.open(root_real, _directory_open_flags())
    except OSError as exc:
        raise UnsafeOutputPathError(
            "The selected output root could not be opened safely."
        ) from exc
    try:
        root_path_stat = os.stat(root_real, follow_symlinks=False)
        root_descriptor_stat = os.fstat(root_fd)
        if (
            is_symlink_or_reparse(root_path_stat)
            or not stat.S_ISDIR(root_path_stat.st_mode)
            or not _same_file(root_path_stat, root_descriptor_stat)
        ):
            raise UnsafeOutputPathError(
                "The selected output root changed while it was being opened."
            )

        created_parent_fd = _walk_directory_fds(root_fd, parent_parts, create=True)
        os.close(created_parent_fd)
        if control_check is not None:
            control_check()

        parent_fd = _walk_directory_fds(root_fd, parent_parts, create=False)
        try:
            # Re-resolve the user-visible path immediately before commit and
            # prove it still names the exact directory opened through root_fd.
            resolved_parent = destination_absolute.parent.resolve(strict=True)
            if not _resolved_beneath(resolved_parent, root_real):
                raise UnsafeOutputPathError(
                    "The final output directory resolves outside the selected destination."
                )
            resolved_stat = os.stat(resolved_parent, follow_symlinks=False)
            parent_stat = os.fstat(parent_fd)
            if is_symlink_or_reparse(resolved_stat) or not _same_file(
                resolved_stat, parent_stat
            ):
                raise UnsafeOutputPathError(
                    "The final output directory changed before commit."
                )
            _reject_unsafe_leaf_at(parent_fd, leaf_name)
            if replace_existing:
                os.replace(source, leaf_name, dst_dir_fd=parent_fd)
            else:
                _publish_new_leaf(
                    source,
                    root_real,
                    parent_parts,
                    parent_fd,
                    leaf_name,
                    control_check,
                    on_copy,
                )
        finally:
            os.close(parent_fd)
    finally:
        os.close(root_fd)


def _verify_windows_directory_chain(
    root_absolute: Path,
    root_real: Path,
    parent_parts: Sequence[str],
    *,
    create: bool,
) -> Path:
    current = root_absolute
    for part in parent_parts:
        current /= part
        if create:
            try:
                current.mkdir()
            except FileExistsError:
                pass
        try:
            current_stat = current.lstat()
        except OSError as exc:
            raise UnsafeOutputPathError(
                f"The final output directory component {part!r} could not be verified."
            ) from exc
        if is_symlink_or_reparse(current_stat) or not stat.S_ISDIR(
            current_stat.st_mode
        ):
            raise UnsafeOutputPathError(
                f"The final output directory component {part!r} redirects or is not a directory."
            )
        try:
            resolved = current.resolve(strict=True)
        except OSError as exc:
            raise UnsafeOutputPathError(
                f"The final output directory component {part!r} could not be resolved."
            ) from exc
        if not _resolved_beneath(resolved, root_real):
            raise UnsafeOutputPathError(
                "The final output directory resolves outside the selected destination."
            )
    return current


def _commit_windows(
    source: Path,
    root_absolute: Path,
    root_real: Path,
    destination_absolute: Path,
    parent_parts: Sequence[str],
    leaf_name: str,
    control_check: Callable[[], None] | None,
    replace_existing: bool,
) -> None:
    _verify_windows_directory_chain(root_absolute, root_real, parent_parts, create=True)
    if control_check is not None:
        control_check()
    parent = _verify_windows_directory_chain(
        root_absolute, root_real, parent_parts, create=False
    )
    resolved_parent = parent.resolve(strict=True)
    if not _resolved_beneath(resolved_parent, root_real):
        raise UnsafeOutputPathError(
            "The final output directory resolves outside the selected destination."
        )
    leaf = parent / leaf_name
    try:
        leaf_stat = leaf.lstat()
    except FileNotFoundError:
        pass
    else:
        if is_symlink_or_reparse(leaf_stat) or not stat.S_ISREG(leaf_stat.st_mode):
            raise UnsafeOutputPathError(
                "The final output filename already redirects or is not a regular file."
            )
    # Windows does not expose an os.replace directory-handle variant. The
    # immediately preceding reparse and resolved-containment checks are the
    # strongest portable boundary available here.
    if replace_existing:
        os.replace(source, destination_absolute)
    elif os.name == "nt":
        os.rename(source, destination_absolute)
    else:
        os.link(source, destination_absolute, follow_symlinks=False)
        with suppress(OSError):
            source.unlink()


def _commit_file_beneath_once(
    source: Path,
    root: Path,
    destination: Path,
    *,
    control_check: Callable[[], None] | None = None,
    replace_existing: bool = True,
    on_copy: Callable[[], None] | None = None,
) -> Path:
    """Commit a regular file beneath ``root`` without following children.

    The selected root itself may be a symlink chosen by the user. Every
    descendant component is created and verified without following symlinks or
    Windows reparse points, then checked again immediately before commit.
    ``replace_existing=False`` creates a new leaf or fails, allowing callers to
    allocate a distinct filename without overwriting an existing artifact.
    """
    root_absolute, destination_absolute, parent_parts, leaf_name = (
        _lexical_destination_parts(
            root,
            destination,
        )
    )
    root_absolute.mkdir(parents=True, exist_ok=True)
    try:
        root_real = root_absolute.resolve(strict=True)
    except OSError as exc:
        raise UnsafeOutputPathError(
            "The selected output root could not be resolved."
        ) from exc
    try:
        root_stat = root_real.stat()
    except OSError as exc:
        raise UnsafeOutputPathError(
            "The selected output root could not be inspected."
        ) from exc
    if not stat.S_ISDIR(root_stat.st_mode):
        raise UnsafeOutputPathError("The selected output root is not a directory.")

    supports_secure_dir_fds = (
        os.name != "nt"
        and hasattr(os, "O_NOFOLLOW")
        and os.open in os.supports_dir_fd
        and os.mkdir in os.supports_dir_fd
        and os.stat in os.supports_dir_fd
    )
    if supports_secure_dir_fds:
        _commit_posix(
            source,
            root_real,
            destination_absolute,
            parent_parts,
            leaf_name,
            control_check,
            replace_existing,
            on_copy,
        )
    else:
        _commit_windows(
            source,
            root_absolute,
            root_real,
            destination_absolute,
            parent_parts,
            leaf_name,
            control_check,
            replace_existing,
        )
    return destination_absolute


def is_windows_sharing_violation(error: BaseException) -> bool:
    """Only native sharing/lock violations qualify; access denial does not."""
    return isinstance(error, OSError) and getattr(error, "winerror", None) in {32, 33}


def commit_file_beneath(
    source: Path,
    root: Path,
    destination: Path,
    *,
    control_check: Callable[[], None] | None = None,
    replace_existing: bool = True,
    on_copy: Callable[[], None] | None = None,
) -> Path:
    """Retry brief Windows locks with full containment checks on every attempt.

    ``on_copy`` runs once if the drive has no hard links and the finished file
    must be copied to its new name, which can take a while.
    """
    delays = (0.1, 0.2, 0.4, 0.8)
    for attempt in range(len(delays) + 1):
        try:
            return _commit_file_beneath_once(
                source,
                root,
                destination,
                control_check=control_check,
                replace_existing=replace_existing,
                on_copy=on_copy,
            )
        except OSError as error:
            if not is_windows_sharing_violation(error) or attempt == len(delays):
                raise
            remaining = delays[attempt]
            while remaining > 0:
                if control_check is not None:
                    control_check()
                pause = min(0.05, remaining)
                time.sleep(pause)
                remaining -= pause
    raise AssertionError("bounded output commit exhausted without returning")


def is_regular_file_beneath(root: Path, path: Path) -> bool:
    """Accept a chosen root link, but no linked or redirected descendants."""
    try:
        root_absolute, _, parents, leaf = _lexical_destination_parts(root, path)
        root_real = root_absolute.resolve(strict=True)
        current = root_real
        for index, part in enumerate((*parents, leaf)):
            current = current / part
            inspected = current.lstat()
            if is_symlink_or_reparse(inspected):
                return False
            if index < len(parents) and not stat.S_ISDIR(inspected.st_mode):
                return False
        return stat.S_ISREG(inspected.st_mode) and _resolved_beneath(
            current.resolve(strict=True), root_real
        )
    except (OSError, ValueError, UnsafeOutputPathError):
        return False


def write_file_beneath(
    root: Path,
    destination: Path,
    writer: Callable[[Path], object],
    *,
    replace_existing: bool = True,
    control_check: Callable[[], None] | None = None,
) -> Path:
    """Stage optional output, then use the same safe commit as media."""
    staging = create_private_staging_directory(root)
    try:
        source = staging / "sidecar"
        writer(source)
        return commit_file_beneath(
            source,
            root,
            destination,
            replace_existing=replace_existing,
            control_check=control_check,
        )
    finally:
        cleanup_private_staging_directory(staging)
