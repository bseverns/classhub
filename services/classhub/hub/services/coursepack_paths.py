"""Paths on the application-owned POSIX course volume (also used by the SDK)."""
import os
from pathlib import Path, PureWindowsPath

from .syllabus_ingest_contracts import COURSE_SLUG_RE


def rooted_path(root: Path, relative: str, *, markdown_link=False) -> Path:
    """Resolve a relative path without following links; Markdown can walk up within the pack."""
    rel = Path(relative)
    if (not rel.parts or rel.is_absolute() or PureWindowsPath(relative).drive or "\\" in relative
            or "\x00" in relative or (not markdown_link and ".." in rel.parts)):
        raise ValueError(f"unsafe relative path {relative!r}")
    base = root.resolve()
    prefix = os.path.join(str(base), "")
    current = str(base)
    # Walk only within the owned volume, checking each component before descending.
    for part in rel.parts:
        current = os.path.abspath(os.path.join(current, part))
        if markdown_link and current == str(base):
            continue
        if not current.startswith(prefix) or os.path.islink(current):
            raise ValueError(f"unsafe or linked path {relative!r}")
    return Path(current)


def course_path(root: Path, slug: str) -> Path:
    if not isinstance(slug, str) or not COURSE_SLUG_RE.fullmatch(slug):
        raise ValueError("Invalid course slug.")
    return rooted_path(root, slug)
