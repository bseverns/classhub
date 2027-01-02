"""Validate course.yaml and its lesson files, without Django or any writes."""

from __future__ import annotations

from datetime import date
from pathlib import Path, PureWindowsPath
import re
from urllib.parse import urlsplit

import yaml

from .syllabus_ingest_contracts import COURSE_SLUG_RE, IMAGE_EXTENSIONS, UI_LEVEL_VALUES


class _CourseLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        seen = set()
        for key, _ in node.value:
            if key.value in seen:
                raise ValueError(f"duplicate YAML key {key.value!r} at line {key.start_mark.line + 1}")
            seen.add(key.value)
        return super().construct_mapping(node, deep=deep)


def _mapping(value, ref):
    if not isinstance(value, dict):
        raise ValueError(f"{ref}: expected a mapping")
    return value


def _yaml(text, ref):
    try:
        return _mapping(yaml.load(text, Loader=_CourseLoader), ref)
    except (yaml.YAMLError, ValueError, TypeError, OverflowError, RecursionError) as exc:
        raise ValueError(f"{ref}: invalid YAML: {exc}") from exc


def _text(row, key, ref, *, limit=None):
    value = row.get(key)
    if not isinstance(value, str) or not value.strip() or (limit and len(value.strip()) > limit):
        raise ValueError(f"{ref}: invalid or missing {key}")
    return value.strip()


def _list(value, ref, *, required=False):
    if not isinstance(value, list) or (required and not value):
        raise ValueError(f"{ref}: expected {'a non-empty' if required else 'a'} list")
    return value


def _number(row, key, ref, lo=1, hi=2147483647):
    value = row.get(key)
    if type(value) is not int or not lo <= value <= hi:
        raise ValueError(f"{ref}: {key} must be an integer between {lo} and {hi}")
    return value


def _file(root, rel, ref):
    path = Path(rel)
    if path.is_absolute() or PureWindowsPath(rel).drive or ".." in path.parts or "\\" in rel:
        raise ValueError(f"{ref}: unsafe relative path {rel!r}")
    candidate = (root / path).resolve()
    if not candidate.is_relative_to(root) or not candidate.is_file():
        raise ValueError(f"{ref}: missing or unsafe file {rel!r}")
    return candidate


def _metadata(row, ref):
    for key in ("ui_level", "program_profile"):
        if key in row and _text(row, key, ref).lower() not in UI_LEVEL_VALUES:
            raise ValueError(f"{ref}: invalid {key}")
    if "available_on" in row:
        try:
            date.fromisoformat(str(row["available_on"]))
        except ValueError as exc:
            raise ValueError(f"{ref}: invalid available_on date") from exc
    for video in _list(row.get("videos", []), f"{ref}: videos"):
        _mapping(video, f"{ref}: videos")
        if not re.fullmatch(r"V\d+", _text(video, "id", ref)):
            raise ValueError(f"{ref}: invalid video id")
        _text(video, "title", f"{ref}: videos")


def _extensions(row, ref):
    accepted = row.get("accepted")
    if accepted is None:  # Legacy text submissions have an empty accepted: field.
        return
    if isinstance(accepted, str):
        accepted = [x.strip() for x in re.split(r"[,|]", accepted) if x.strip()]
    extensions = []
    for value in _list(accepted, f"{ref}: accepted"):
        if not isinstance(value, str) or not re.fullmatch(r"\.?[A-Za-z0-9][A-Za-z0-9._+-]*", value.strip()):
            raise ValueError(f"{ref}: invalid accepted extension")
        extensions.append("." + value.strip().lower().lstrip("."))
    if len(",".join(dict.fromkeys(extensions))) > 200:
        raise ValueError(f"{ref}: accepted extensions too long")


def _activities(fm, ref, root):
    if "makes" in fm:
        _text(fm, "makes", ref)
    if "submission" in fm:
        row = _mapping(fm["submission"], f"{ref}: submission")
        if "type" in row and _text(row, "type", ref).lower() not in {"file", "text"}:
            raise ValueError(f"{ref}: unsupported submission type")
        if "naming" in row:
            _text(row, "naming", ref)
        _extensions(row, f"{ref}: submission")
    for row in _list(fm.get("materials", []), f"{ref}: materials"):
        _mapping(row, f"{ref}: materials")
        _text(row, "title", ref, limit=200)
        kind = _text(row, "type", ref).lower()
        if kind in {"checklist", "rubric"}:
            key = "items" if kind == "checklist" else "criteria"
            for item in _list(row.get(key), f"{ref}: {key}", required=True):
                if not isinstance(item, str) or not item.strip():
                    raise ValueError(f"{ref}: {key} requires non-empty strings")
            if kind == "rubric" and "scale_max" in row:
                _number(row, "scale_max", ref, 2, 10)
        elif kind == "reflection":
            _text(row, "prompt", ref)
        elif kind == "gallery":
            _extensions(row, ref)
            if "max_upload_mb" in row:
                _number(row, "max_upload_mb", ref)
        else:
            raise ValueError(f"{ref}: unsupported material type {kind!r}")
    images = fm.get("support_images", [])
    names = set()
    for rel in _list([images] if isinstance(images, str) else images, f"{ref}: support_images"):
        if not isinstance(rel, str):
            raise ValueError(f"{ref}: support_images requires file paths")
        image = _file(root, rel.strip().replace("\\", "/"), f"{ref}: support_images")
        if image.suffix.lower() not in IMAGE_EXTENSIONS or image.name in names:
            raise ValueError(f"{ref}: unsupported or duplicate support_images file {rel!r}")
        names.add(image.name)


def _iter_markdown_link_targets(markdown: str):
    """Yield raw markdown link targets from inline links/images.

    This uses bounded linear scanning instead of a complex regex to keep behavior
    predictable on untrusted text.
    """
    idx = 0
    while idx < len(markdown):
        marker = markdown.find("](", idx)
        if marker < 0:
            break
        target_start = marker + 2
        target_end = target_start
        while target_end < len(markdown):
            ch = markdown[target_end]
            if ch == ")" and (target_end == target_start or markdown[target_end - 1] != "\\"):
                break
            target_end += 1
        if target_end >= len(markdown):
            break
        target = markdown[target_start:target_end].strip()
        if target:
            yield target
        idx = target_end + 1


def _normalize_link_target(raw: str) -> str:
    token = str(raw or "").strip()
    if not token:
        return ""
    if token.startswith("<") and token.endswith(">"):
        token = token[1:-1].strip()
    if not token:
        return ""
    for sep in (" ", "\t"):
        split_idx = token.find(sep)
        if split_idx > 0:
            token = token[:split_idx].strip()
            break
    if "#" in token:
        token = token.split("#", 1)[0].strip()
    if "?" in token:
        token = token.split("?", 1)[0].strip()
    return token


def _validate_body_links(*, body: str, lesson_path: Path, course_dir: Path, errors: list[str]) -> None:
    for raw_target in _iter_markdown_link_targets(body):
        target = _normalize_link_target(raw_target)
        if not target:
            continue
        lower_target = target.lower()
        if target.startswith("#") or lower_target.startswith(("mailto:", "tel:", "data:")):
            continue
        if target.startswith("/"):
            # Absolute app paths are runtime routes, not local content files.
            continue
        parsed = urlsplit(target)
        if parsed.scheme:
            continue
        target_path = Path(target)
        if target_path.is_absolute():
            errors.append(f"{lesson_path}: markdown link target must be relative: '{target}'")
            continue
        resolved = (lesson_path.parent / target_path).resolve()
        try:
            resolved.relative_to(course_dir.resolve())
        except ValueError:
            errors.append(f"{lesson_path}: markdown link escapes course directory: '{target}'")
            continue
        if not resolved.exists():
            errors.append(f"{lesson_path}: markdown link target not found: '{target}'")


def read_lesson_front_matter(root, rel):
    path = _file(root.resolve(), rel, "lesson file")
    raw = path.read_text(encoding="utf-8")
    parts = raw.split("---", 2)
    if len(parts) != 3 or parts[0] or not parts[1].startswith("\n") or not parts[1].endswith("\n") or not parts[2].startswith("\n"):
        raise ValueError(f"{path}: missing or malformed front matter delimiters")
    if not parts[2].strip():
        raise ValueError(f"{path}: empty markdown body")
    return _yaml(parts[1], f"{path}: front matter"), parts[2]


def validate_coursepack(course_dir: Path, course_slug: str) -> tuple[dict, list[str]]:
    """Validate the candidate against the intended slug (not the staging directory name)."""
    try:
        return _validate(Path(course_dir), course_slug)
    except (OSError, RuntimeError, UnicodeError) as exc:
        raise ValueError(f"{course_dir}: {exc}") from exc


def _validate(root, course_slug):
    if not isinstance(course_slug, str) or not COURSE_SLUG_RE.fullmatch(course_slug) or root.is_symlink():
        raise ValueError("Invalid course slug or symlinked course directory")
    root = root.resolve()
    path = _file(root, "course.yaml", "course.yaml")
    manifest = _yaml(path.read_text(encoding="utf-8"), path)
    if _text(manifest, "slug", path, limit=103) != course_slug:
        raise ValueError(f"{path}: slug does not match {course_slug!r}")
    _text(manifest, "title", path, limit=200)
    if "format_version" in manifest and str(manifest["format_version"]) != "1":
        raise ValueError(f"{path}: unsupported format_version")
    _metadata(manifest, path)
    warnings = [] if "ui_level" in manifest else ["course.yaml: legacy pack without ui_level"]
    slugs, sessions, files = set(), set(), set()
    for index, lesson in enumerate(_list(manifest.get("lessons"), f"{path}: lessons", required=True), 1):
        ref = f"{path}: lessons[{index}]"
        _mapping(lesson, ref)
        slug = _text(lesson, "slug", ref, limit=120)
        if not re.fullmatch(r"[A-Za-z0-9_-]+", slug) or len(f"/course/{course_slug}/{slug}") > 200:
            raise ValueError(f"{ref}: invalid lesson slug")
        session = _number(lesson, "session", ref) if "session" in lesson else None
        prefix = f"Session {session}: " if session else ""
        _text(lesson, "title", ref, limit=200-len(prefix))
        rel = _text(lesson, "file", ref)
        lesson_path = _file(root, rel, ref)
        if not rel.startswith("lessons/") or not rel.endswith(".md") or not lesson_path.is_relative_to(root / "lessons"):
            raise ValueError(f"{ref}: expected a markdown file under lessons/")
        if slug in slugs or lesson_path in files or (session is not None and session in sessions):
            raise ValueError(f"{ref}: duplicate lesson slug, file or session")
        slugs.add(slug)
        files.add(lesson_path)
        _metadata(lesson, ref)
        fm, body = read_lesson_front_matter(root, rel)
        _text(fm, "title", lesson_path)
        if _text(fm, "slug", lesson_path) != slug:
            raise ValueError(f"{lesson_path}: front matter slug mismatch")
        for key in ({"course", "course_slug"} & fm.keys()) or {"course"}:
            if _text(fm, key, lesson_path) != course_slug:
                raise ValueError(f"{lesson_path}: front matter {key} mismatch")
        if "session" in fm:
            number = _number(fm, "session", lesson_path)
            if session is not None and number != session or number in sessions:
                raise ValueError(f"{lesson_path}: duplicate or mismatched front matter session")
            session = number
        if session is not None:
            sessions.add(session)
        _metadata(fm, lesson_path)
        _activities(fm, lesson_path, root)
        errors = []
        _validate_body_links(body=body, lesson_path=lesson_path, course_dir=root, errors=errors)
        if errors:
            raise ValueError("\n".join(errors))
    return manifest, warnings
