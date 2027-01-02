"""Immutable course directories on a shared POSIX content volume."""
from contextlib import contextmanager
import fcntl
import hashlib
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from .syllabus_ingest_contracts import COURSE_SLUG_RE


@contextmanager
def staging_root(root):
    root.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=root, prefix=".stage-") as stage:
        yield Path(stage).resolve()


@contextmanager
def publication_lock(root):
    # ponytail: one lock per courses directory; split by slug if imports contend.
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _tree(path):
    entries = {}
    for item in path.rglob("*"):
        if item.is_symlink() or not (item.is_file() or item.is_dir()):
            raise ValueError("Cannot reuse linked or special course files.")
        digest = None
        if item.is_file():
            with item.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").digest()
        entries[item.relative_to(path)] = digest
    return entries


def check_publication(candidate, root, slug, overwrite):
    from .coursepack_validation import validate_coursepack

    if not COURSE_SLUG_RE.fullmatch(slug):
        raise ValueError("Invalid course slug.")
    manifest, _warnings = validate_coursepack(candidate, slug)
    destination = root / slug
    if destination.is_symlink():
        raise ValueError("Cannot publish over a course symlink.")
    if destination.exists():
        if not overwrite:
            raise ValueError(f"Course '{slug}' already exists. Enable overwrite to reuse identical content.")
        if not destination.is_dir() or _tree(candidate) != _tree(destination):
            raise ValueError(f"Course '{slug}' has different published content. Use a new slug.")
    return manifest, destination


def publish_standalone(candidate, root, slug, overwrite):
    with publication_lock(root):
        _, destination = check_publication(candidate, root, slug, overwrite)
        if not destination.exists():
            candidate.rename(destination)
        return destination
