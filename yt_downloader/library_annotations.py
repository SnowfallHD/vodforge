from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass, fields, replace
from pathlib import Path
from types import MappingProxyType
from typing import Any

from .history import history_annotation_owner
from .models import DownloadJob
from .private_files import private_document_lock, write_private_bytes

ANNOTATIONS_SCHEMA_VERSION = 1
MAX_ANNOTATIONS_FILE_BYTES = 4 * 1024 * 1024
MAX_ANNOTATIONS = 5000
MAX_NOTE_CHARS = 10_000
MAX_TAGS = 64
MAX_TAG_CHARS = 80
MAX_CATEGORY_CHARS = 120


class LibraryAnnotationsError(RuntimeError):
    """Raised when private Library annotations cannot be read or written safely."""


@dataclass(frozen=True, slots=True)
class LibraryAnnotation:
    """One immutable user-authored annotation attached to a canonical owner."""

    note: str = ""
    tags: tuple[str, ...] = ()
    category: str = ""
    description: str | None = None

    @property
    def empty(self) -> bool:
        return (
            not (self.note or self.tags or self.category) and self.description is None
        )


def resolve_annotation_owner(
    canonical_owner: str,
    source_owner: str | None,
    annotations: Mapping[str, LibraryAnnotation],
) -> str:
    """Resolve a durably captured owner without copying annotations into metadata."""

    if canonical_owner in annotations or not source_owner:
        return canonical_owner
    return source_owner if source_owner in annotations else canonical_owner


def referenced_annotation_owners(
    records: Iterable[dict[str, Any]], jobs: Iterable[DownloadJob | None] = ()
) -> set[str]:
    """Retain shared saved lineage and any still-identifiable execution intent."""
    owners = {history_annotation_owner(row) for row in records}
    for job in jobs:
        if job is not None:
            owners.add(f"run:{job.run_id}")
            if job.annotation_source_owner:
                owners.add(job.annotation_source_owner)
    return owners


def _bounded_text(
    value: Any, limit: int, field: str = "the item identifier", *, trim: bool = True
) -> str:
    text = str(value or "").strip() if trim else str(value)
    if len(text) > limit:
        raise LibraryAnnotationsError(f"Use up to {limit:,} characters for {field}.")
    return text


def _clean_tags(value: Any) -> tuple[str, ...]:
    if isinstance(value, str):
        values: tuple[Any, ...] = tuple(value.split(","))
    elif isinstance(value, (list, tuple)):
        values = tuple(value)
    else:
        values = ()
    result: list[str] = []
    seen: set[str] = set()
    for raw in values:
        tag = _bounded_text(raw, MAX_TAG_CHARS, "each tag")
        folded = tag.casefold()
        if not tag or folded in seen:
            continue
        if len(result) >= MAX_TAGS:
            raise LibraryAnnotationsError(f"Use up to {MAX_TAGS} different tags.")
        result.append(tag)
        seen.add(folded)
    return tuple(result)


def sanitize_library_annotation(value: Any) -> LibraryAnnotation:
    source = value if isinstance(value, Mapping) else {}
    return LibraryAnnotation(
        note=_bounded_text(source.get("note"), MAX_NOTE_CHARS, "the note"),
        tags=_clean_tags(source.get("tags")),
        category=_bounded_text(
            source.get("category"), MAX_CATEGORY_CHARS, "the category"
        ),
        description=(
            _bounded_text(
                source["description"], MAX_NOTE_CHARS, "the description", trim=False
            )
            if source.get("description") is not None
            else None
        ),
    )


def load_library_annotations(path: Path) -> dict[str, LibraryAnnotation]:
    """Load a bounded annotation ledger without rewriting malformed input."""

    try:
        try:
            size = path.stat().st_size
        except FileNotFoundError:
            return {}
        if size > MAX_ANNOTATIONS_FILE_BYTES:
            raise LibraryAnnotationsError(
                "VODForge Library annotations are unexpectedly large."
            )
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise LibraryAnnotationsError(
            f"VODForge Library annotations could not be loaded: {exc}"
        ) from exc
    if not isinstance(payload, dict) or payload.get("schema_version") != 1:
        raise LibraryAnnotationsError(
            "VODForge Library annotations use an unsupported format."
        )
    raw_items = payload.get("items")
    if not isinstance(raw_items, dict):
        raise LibraryAnnotationsError(
            "VODForge Library annotations do not contain an item map."
        )
    if len(raw_items) > MAX_ANNOTATIONS:
        raise LibraryAnnotationsError(
            "The collection exceeds the Library annotation limit."
        )
    result: dict[str, LibraryAnnotation] = {}
    for raw_owner, raw_annotation in raw_items.items():
        owner = _bounded_text(raw_owner, 512)
        if not owner:
            continue
        annotation = sanitize_library_annotation(raw_annotation)
        if not annotation.empty:
            result[owner] = annotation
    return result


def save_library_annotations(
    path: Path, annotations: Mapping[str, LibraryAnnotation]
) -> None:
    """Atomically persist the bounded, non-provider Library annotation ledger."""

    items = {}
    for owner, annotation in annotations.items():
        key = _bounded_text(owner, 512)
        if not key or annotation.empty:
            continue
        cleaned = sanitize_library_annotation(asdict(annotation))
        if not cleaned.empty:
            items[key] = asdict(cleaned)
    if len(items) > MAX_ANNOTATIONS:
        raise LibraryAnnotationsError(
            "The collection exceeds the Library annotation limit."
        )
    payload = {"schema_version": ANNOTATIONS_SCHEMA_VERSION, "items": items}
    try:
        encoded = json.dumps(
            payload, ensure_ascii=False, indent=2, sort_keys=True
        ).encode("utf-8")
        if len(encoded) > MAX_ANNOTATIONS_FILE_BYTES:
            raise LibraryAnnotationsError(
                "VODForge Library annotations exceed the safe size limit."
            )
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        write_private_bytes(path, encoded)
    except (OSError, TypeError, ValueError) as exc:
        if isinstance(exc, LibraryAnnotationsError):
            raise
        raise LibraryAnnotationsError(
            f"VODForge Library annotations could not be saved: {exc}"
        ) from exc


class LibraryAnnotationsOwner:
    """Own durable user annotations independently of provider metadata and UI."""

    def __init__(self, path: Path, *, diagnostic: Any = None) -> None:
        self.path = path
        self._diagnostic = diagnostic or (lambda _message: None)
        self._annotations: dict[str, LibraryAnnotation] = {}

    @property
    def snapshot(self) -> Mapping[str, LibraryAnnotation]:
        return MappingProxyType(dict(self._annotations))

    def load(self) -> Mapping[str, LibraryAnnotation]:
        try:
            self._annotations = load_library_annotations(self.path)
        except LibraryAnnotationsError as exc:
            self._diagnostic(str(exc))
            self._annotations = {}
        return self.snapshot

    def annotation_for(self, owner: str) -> LibraryAnnotation:
        return self._annotations.get(str(owner), LibraryAnnotation())

    def replace(
        self,
        owner: str,
        annotation: LibraryAnnotation,
        *,
        expected: LibraryAnnotation | None = None,
    ) -> None:
        self.replace_many(
            {owner: annotation},
            expected={owner: expected} if expected is not None else None,
        )

    def replace_many(
        self,
        changes: Mapping[str, LibraryAnnotation],
        *,
        expected: Mapping[str, LibraryAnnotation] | None = None,
    ) -> None:
        seen = self._annotations if expected is None else expected
        try:
            with private_document_lock(self.path):
                current = load_library_annotations(self.path)
                for owner, annotation in changes.items():
                    key = _bounded_text(owner, 512)
                    if not key:
                        raise LibraryAnnotationsError(
                            "This Library item has no stable annotation owner."
                        )
                    proposed = sanitize_library_annotation(asdict(annotation))
                    merged = _merge_annotation(
                        seen.get(key, LibraryAnnotation()),
                        current.get(key, LibraryAnnotation()),
                        proposed,
                    )
                    if merged.empty:
                        current.pop(key, None)
                    else:
                        current[key] = merged
                save_library_annotations(self.path, current)
                self._annotations = current
        except OSError as exc:
            raise LibraryAnnotationsError(
                "The Library notes could not be saved. Try again."
            ) from exc

    def remove(self, owner: str) -> None:
        if owner in self._annotations:
            self.replace(owner, LibraryAnnotation())


def _merge_annotation(
    seen: LibraryAnnotation, current: LibraryAnnotation, proposed: LibraryAnnotation
) -> LibraryAnnotation:
    if current == seen or current == proposed:
        return proposed
    conflict = "These Library notes changed in another window. Reopen the editor to review them."
    if proposed.empty or (current.empty and not seen.empty):
        raise LibraryAnnotationsError(conflict)
    edits = {}
    for field in fields(LibraryAnnotation):
        old = getattr(seen, field.name)
        new = getattr(proposed, field.name)
        if new != old:
            if getattr(current, field.name) not in (old, new):
                raise LibraryAnnotationsError(conflict)
            edits[field.name] = new
    return replace(current, **edits)
