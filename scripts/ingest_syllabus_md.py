#!/usr/bin/env python3
"""
Parse a syllabus Markdown or DOCX file and scaffold a course.

Inputs:
  --sessions-md  Teacher-facing session plan (.md or .docx) (required)
  --overview-md  Public-facing syllabus (.md or .docx) (optional)

Output:
  services/classhub/content/courses/<slug>/course.yaml
  services/classhub/content/courses/<slug>/lessons/*.md
"""
from __future__ import annotations

import argparse
import re
import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "services" / "classhub"))
from hub.services.coursepack_paths import course_path, rooted_path
from hub.services.coursepack_publication import publish_standalone, staging_root
from hub.services.syllabus_ingest_contracts import COURSE_SLUG_RE

COURSES_ROOT = Path("services/classhub/content/courses")

SESSION_TEMPLATE_RE = re.compile(
    r"^\s{0,3}(?:#\s*)?(?:session|topic)\s*(\d{0,2})\s*:\s*(.+?)\s*$",
    re.IGNORECASE,
)
SESSION_VERBOSE_RE = re.compile(
    r"^\s{0,3}(?:#{1,6}\s*)?(?:session|topic)\s*(\d{0,2})\s*[:\-–—]\s*(.+?)\s*$",
    re.IGNORECASE,
)
HEADING_RE = re.compile(r"^(#{2,6})\s+(.*)")
BULLET_RE = re.compile(r"^\s*[-*•]\s+(.*)")
NUMBERED_RE = re.compile(r"^\s*\d+[.)]\s+(.*)")
META_RE = re.compile(r"^\*{0,2}(.+?)\*{0,2}\s*:\s*(.+)$")
GRADE_RANGE_RE = re.compile(r"\b(k|\d{1,2})\s*(?:-|to|through|–|—)\s*(\d{1,2})\b", re.IGNORECASE)
AGE_RANGE_RE = re.compile(r"\bages?\s*(\d{1,2})\s*(?:-|to|through|–|—)\s*(\d{1,2})\b", re.IGNORECASE)
SESSION_COUNT_RE = re.compile(r"(\d{1,2})\s*(?:sessions?|meetings?|weeks?)\b", re.IGNORECASE)
LESSON_SLUG_RE = re.compile(r"^s(?P<session>\d{2})-[a-z0-9]+(?:-[a-z0-9]+)*$")

UI_LEVEL_VALUES = {"elementary", "secondary", "advanced"}
HANDOUT_READING_LEVELS = ("simple", "standard")
UI_LEVEL_ALIASES = {
    "elementary": "elementary",
    "primary": "elementary",
    "k5": "elementary",
    "k_5": "elementary",
    "k-5": "elementary",
    "k6": "elementary",
    "k_6": "elementary",
    "k-6": "elementary",
    "secondary": "secondary",
    "middle": "secondary",
    "middle_school": "secondary",
    "high": "secondary",
    "high_school": "secondary",
    "advanced": "advanced",
    "adult": "advanced",
    "college": "advanced",
    "post_secondary": "advanced",
}

META_KEY_ALIASES = {
    "grade level": "grade_band",
    "grade band": "grade_band",
    "grades": "grade_band",
    "age band": "age_band",
    "ages": "age_band",
    "meeting time": "meeting_time",
    "meetingtime": "meeting_time",
    "session length": "session_length",
    "duration": "duration",
    "total sessions": "total_sessions",
    "sessions": "total_sessions",
    "program profile": "program_profile",
    "ui level": "ui_level",
    "learner level": "learner_level",
    "platform": "platform",
}

SECTION_NAMES = {
    "teacher prep",
    "materials",
    "agenda",
    "checkpoints",
    "common stuck points + fixes",
    "common stuck points",
    "stuck points",
    "extensions",
    "local anchors",
    "example variants",
    "community glossary",
    "offline handout",
    "submission",
    "classhub materials",
}


def _slugify(text: str) -> str:
    text = text.lower()
    text = re.sub(r"[^a-z0-9]+", "-", text)
    text = text.strip("-")
    return text or "session"


def _yaml_quote(value: str) -> str:
    escaped = value.replace('"', '\\"')
    return f"\"{escaped}\""


def _yaml_list(key: str, items: list[str], indent: int = 0) -> str:
    if not items:
        return ""
    pad = " " * indent
    out = f"{pad}{key}:\n"
    for item in items:
        out += f"{pad}  - {_yaml_quote(item)}\n"
    return out


def _yaml_mapping_list(key: str, rows: list[dict[str, str]], indent: int = 0) -> str:
    if not rows:
        return ""
    pad = " " * indent
    out = f"{pad}{key}:\n"
    for row in rows:
        term = str(row.get("term") or "").strip()
        definition = str(row.get("definition") or "").strip()
        if not term or not definition:
            continue
        out += f"{pad}  - term: {_yaml_quote(term)}\n"
        out += f"{pad}    definition: {_yaml_quote(definition)}\n"
    return out


def _yaml_offline_handout_fields(offline_handout: dict[str, list[str] | str], *, indent: int) -> str:
    pad = " " * indent
    out = ""
    for key in ("title", "subtitle", "goal"):
        value = str(offline_handout.get(key) or "").strip()
        if value:
            out += f"{pad}{key}: {_yaml_quote(value)}\n"
    for key in ("do_now", "safety", "submit", "comment"):
        items = [str(item).strip() for item in (offline_handout.get(key) or []) if str(item).strip()]
        if items:
            out += _yaml_list(key, items, indent=indent)
    return out


def _yaml_offline_handout(offline_handout: dict[str, list[str] | str]) -> str:
    if not offline_handout:
        return ""
    out = "offline_handout:\n"
    out += _yaml_offline_handout_fields(offline_handout, indent=2)
    reading_levels = offline_handout.get("reading_levels")
    if isinstance(reading_levels, dict):
        reading_level_lines = ""
        for reading_level in HANDOUT_READING_LEVELS:
            selected = reading_levels.get(reading_level)
            if not isinstance(selected, dict):
                continue
            body = _yaml_offline_handout_fields(selected, indent=6)
            if not body:
                continue
            reading_level_lines += f"    {reading_level}:\n{body}"
        if reading_level_lines:
            out += "  reading_levels:\n"
            out += reading_level_lines
    localized = offline_handout.get("localized")
    if isinstance(localized, dict):
        localized_lines = ""
        for language_code in ("es", "so", "ksw"):
            selected = localized.get(language_code)
            if not isinstance(selected, dict):
                continue
            body = _yaml_offline_handout_fields(selected, indent=6)
            if body:
                localized_lines += f"    {language_code}:\n{body}"
        if localized_lines:
            out += "  localized:\n"
            out += localized_lines
    return out


def _yaml_submission(submission: dict) -> str:
    if not submission:
        return ""
    out = "submission:\n"
    for key in ("type", "naming"):
        value = str(submission.get(key) or "").strip()
        if value:
            out += f"  {key}: {_yaml_quote(value)}\n"
    out += _yaml_list("accepted", list(submission.get("accepted") or []), indent=2)
    return out


def _yaml_materials(rows: list[dict]) -> str:
    if not rows:
        return ""
    out = "materials:\n"
    for row in rows:
        out += f"  - type: {_yaml_quote(str(row['type']))}\n"
        out += f"    title: {_yaml_quote(str(row['title']))}\n"
        if row.get("prompt"):
            out += f"    prompt: {_yaml_quote(str(row['prompt']))}\n"
        for key in ("items", "criteria", "accepted"):
            if row.get(key):
                out += _yaml_list(key, list(row[key]), indent=4)
        for key in ("scale_max", "max_upload_mb"):
            if row.get(key):
                out += f"    {key}: {int(row[key])}\n"
    return out


def _extract_bullets(lines: list[str]) -> list[str]:
    items = []
    for line in lines:
        m = BULLET_RE.match(line) or NUMBERED_RE.match(line)
        if m:
            items.append(m.group(1).strip())
            continue
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and not stripped.startswith("**"):
            items.append(stripped)
    return items


def _normalize_meta_key(raw: str) -> str:
    token = re.sub(r"\s+", " ", str(raw or "").strip().lower())
    token = token.replace("_", " ").replace("/", " ")
    token = re.sub(r"\s+", " ", token).strip()
    if not token:
        return ""
    if token in META_KEY_ALIASES:
        return META_KEY_ALIASES[token]
    return token.replace("-", " ").replace(" ", "_")


def _read_docx_text(path: Path) -> str:
    with zipfile.ZipFile(path) as zf:
        xml_data = zf.read("word/document.xml")
    root = ET.fromstring(xml_data)
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    paragraphs = []
    for para in root.findall(".//w:p", ns):
        texts = [node.text for node in para.findall(".//w:t", ns) if node.text]
        if texts:
            paragraphs.append("".join(texts))
    return "\n".join(paragraphs)


def _read_text(path: Path) -> str:
    if path.suffix.lower() == ".docx":
        return _read_docx_text(path)
    return path.read_text(encoding="utf-8")


def _session_header_match(line: str, session_parse_mode: str):
    mode = (session_parse_mode or "auto").strip().lower()
    if mode == "template":
        return SESSION_TEMPLATE_RE.match(line)
    if mode == "verbose":
        return SESSION_VERBOSE_RE.match(line)
    return SESSION_VERBOSE_RE.match(line) or SESSION_TEMPLATE_RE.match(line)


def _parse_inline_metadata(
    raw: str,
    *,
    stop_on_session_header: bool = False,
    session_parse_mode: str = "auto",
    line_limit: int = 220,
) -> dict[str, str]:
    info: dict[str, str] = {}
    lines = raw.splitlines()
    for idx, line in enumerate(lines):
        if line_limit and idx >= line_limit:
            break
        if stop_on_session_header and _session_header_match(line, session_parse_mode):
            break
        m = META_RE.match(line.strip())
        if not m:
            continue
        key = _normalize_meta_key(m.group(1))
        value = m.group(2).strip()
        if key and value:
            info[key] = value
    return info


def _first_h1_title(raw: str) -> str:
    for line in raw.splitlines():
        stripped = line.strip()
        if stripped.startswith("# "):
            return stripped[2:].strip()
    return ""


def _collect_sections(lines: list[str]) -> dict[str, list[str]]:
    sections: dict[str, list[str]] = {}
    current = None
    for line in lines:
        heading = HEADING_RE.match(line)
        if heading:
            title = heading.group(2).strip().lower()
            current = title
            sections.setdefault(current, [])
            continue
        stripped = line.strip().rstrip(":").lower()
        if any(stripped.startswith(name) for name in SECTION_NAMES):
            current = next((name for name in SECTION_NAMES if stripped.startswith(name)), stripped)
            sections.setdefault(current, [])
            continue
        if current is not None:
            sections[current].append(line)
    return sections


def _find_section(sections: dict[str, list[str]], keyword: str) -> list[str]:
    for key, lines in sections.items():
        if keyword in key:
            return lines
    return []


def _parse_glossary_entries(lines: list[str]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for item in _extract_bullets(lines):
        term, _, definition = item.partition(":")
        term = term.strip()
        definition = definition.strip()
        if not term or not definition:
            continue
        rows.append({"term": term, "definition": definition})
    return rows


def _parse_offline_handout(lines: list[str]) -> dict[str, list[str] | str]:
    parsed: dict[str, list[str] | str] = {}
    scalar_fields = {"title", "subtitle", "goal"}
    list_fields = {"do_now", "safety", "submit", "comment"}
    for item in _extract_bullets(lines):
        key_raw, _, value = item.partition(":")
        key = _normalize_meta_key(key_raw)
        text = value.strip()
        if not key or not text:
            continue
        reading_level = ""
        for candidate in HANDOUT_READING_LEVELS:
            prefix = f"{candidate}_"
            if key.startswith(prefix):
                reading_level = candidate
                key = key[len(prefix) :]
                break
        localized_language = ""
        for label, code in (("spanish", "es"), ("somali", "so"), ("sgaw_karen", "ksw"), ("karen", "ksw")):
            prefix = f"{label}_"
            if key.startswith(prefix):
                localized_language = code
                key = key[len(prefix) :]
                break
        if key not in scalar_fields and key not in list_fields:
            continue
        target = parsed
        if localized_language:
            localized = parsed.setdefault("localized", {})
            if not isinstance(localized, dict):
                continue
            target = localized.setdefault(localized_language, {})
            if not isinstance(target, dict):
                continue
        if reading_level:
            reading_levels = parsed.setdefault("reading_levels", {})
            if not isinstance(reading_levels, dict):
                continue
            target = reading_levels.setdefault(reading_level, {})
            if not isinstance(target, dict):
                continue
        if key in scalar_fields:
            target[key] = text
            continue
        target.setdefault(key, [])
        cast_list = target[key]
        if isinstance(cast_list, list):
            cast_list.append(text)
    return parsed


def _parse_submission(lines: list[str]) -> dict:
    parsed: dict = {}
    for item in _extract_bullets(lines):
        key_raw, _, value = item.partition(":")
        key = _normalize_meta_key(key_raw)
        value = value.strip()
        if key in {"type", "naming"} and value:
            parsed[key] = value.lower() if key == "type" else value
        elif key == "accepted" and value:
            parsed[key] = [part.strip() for part in re.split(r"[,|]", value) if part.strip()]
    return parsed


def _parse_classhub_materials(lines: list[str]) -> list[dict]:
    rows: list[dict] = []
    for item in _extract_bullets(lines):
        parts = [part.strip() for part in item.split("|")]
        if len(parts) < 3:
            continue
        material_type, title, body = parts[:3]
        material_type = material_type.lower()
        if material_type == "checklist":
            rows.append({"type": material_type, "title": title, "items": [v.strip() for v in body.split(";") if v.strip()]})
        elif material_type == "reflection":
            rows.append({"type": material_type, "title": title, "prompt": body})
        elif material_type == "rubric":
            rows.append({"type": material_type, "title": title, "criteria": [v.strip() for v in body.split(";") if v.strip()], "scale_max": int(parts[3]) if len(parts) > 3 and parts[3].isdigit() else 4})
        elif material_type == "gallery":
            rows.append({"type": material_type, "title": title, "accepted": [v.strip() for v in re.split(r"[,;]", body) if v.strip()], "max_upload_mb": int(parts[3]) if len(parts) > 3 and parts[3].isdigit() else 50})
    return rows


_METADATA_ONLY_SECTIONS = {
    "local anchors",
    "example variants",
    "community glossary",
    "offline handout",
    "submission",
    "classhub materials",
}


def _strip_front_matter_sections(body_lines: list[str]) -> list[str]:
    cleaned: list[str] = []
    current_chunk: list[str] = []
    current_is_metadata = False

    def flush_chunk() -> None:
        if current_chunk and not current_is_metadata:
            cleaned.extend(current_chunk)
        current_chunk.clear()

    for line in body_lines:
        heading = HEADING_RE.match(line)
        stripped = line.strip().rstrip(":").lower()
        section_name = ""
        if heading:
            section_name = heading.group(2).strip().lower()
        elif stripped in _METADATA_ONLY_SECTIONS:
            section_name = stripped
        if section_name:
            flush_chunk()
            current_is_metadata = section_name in _METADATA_ONLY_SECTIONS
            current_chunk.append(line)
            continue
        current_chunk.append(line)
    flush_chunk()
    return cleaned


def _parse_sessions(raw: str, *, session_parse_mode: str = "auto") -> list[dict]:
    lines = raw.splitlines()
    indices = []
    session_counter = 1
    headers: dict[int, tuple[int, str]] = {}
    for idx, line in enumerate(lines):
        m = _session_header_match(line, session_parse_mode)
        if m:
            indices.append(idx)
            num_str = m.group(1)
            header_num = int(num_str) if num_str else 0
            if header_num == 0:
                header_num = session_counter
            headers[idx] = (header_num, m.group(2).strip())
            if header_num >= session_counter:
                session_counter = header_num + 1

    sessions = []
    for i, start in enumerate(indices):
        end = indices[i + 1] if i + 1 < len(indices) else len(lines)
        if start not in headers:
            continue
        session_num, title = headers[start]
        body_lines = lines[start + 1 : end]
        ui_level_override = _extract_session_ui_level(body_lines)
        sessions.append({
            "session": session_num,
            "title": title,
            "body_lines": body_lines,
            "ui_level_override": ui_level_override,
        })
    return sessions


def _has_session_headers(raw: str, *, session_parse_mode: str = "auto") -> bool:
    return any(_session_header_match(line, session_parse_mode) for line in raw.splitlines())


def _parse_overview(raw: str) -> dict:
    info = _parse_inline_metadata(raw)
    title = _first_h1_title(raw)
    if title and "title" not in info:
        info["title"] = title
    return info


def _extract_minutes(text: str) -> int | None:
    source = (text or "").lower()
    if not source:
        return None
    minutes = None
    m = re.search(r"(\d+)\s*(hour|hours|hr|hrs)", source)
    if m:
        minutes = int(m.group(1)) * 60
    m = re.search(r"(\d+)\s*(minute|minutes|min|mins)", source)
    if m:
        minutes = int(m.group(1))
    return minutes


def _extract_session_count(text: str) -> int | None:
    source = (text or "").lower()
    if not source:
        return None
    sessions = None
    m = re.search(r"for\s+(\d+)\s+weeks", source)
    if m:
        sessions = int(m.group(1))
    if sessions:
        return sessions
    m = SESSION_COUNT_RE.search(source)
    if m:
        return int(m.group(1))
    return None


def _normalize_ui_level(raw: str) -> str:
    token = str(raw or "").strip().lower()
    if not token:
        return ""
    token = token.replace("/", "_").replace("-", "_").replace(" ", "_")
    token = re.sub(r"_+", "_", token).strip("_")
    if token in UI_LEVEL_VALUES:
        return token
    return UI_LEVEL_ALIASES.get(token, "")


def _grade_token_to_int(raw: str) -> int | None:
    token = str(raw or "").strip().lower()
    if token == "k":
        return 0
    if token.isdigit():
        return int(token)
    return None


def _infer_ui_level_from_grade_band(raw: str) -> str:
    text = str(raw or "").strip().lower().replace("–", "-").replace("—", "-")
    text = re.sub(r"(st|nd|rd|th)", "", text)
    match = GRADE_RANGE_RE.search(text)
    if not match:
        return ""
    start = _grade_token_to_int(match.group(1))
    end = _grade_token_to_int(match.group(2))
    if start is None or end is None:
        return ""
    high = max(start, end)
    if high <= 5:
        return "elementary"
    if high <= 12:
        return "secondary"
    return "advanced"


def _infer_ui_level_from_age_band(raw: str) -> str:
    text = str(raw or "").strip().lower().replace("–", "-").replace("—", "-")
    match = AGE_RANGE_RE.search(text)
    if not match:
        return ""
    low = int(match.group(1))
    high = int(match.group(2))
    if high <= 10:
        return "elementary"
    if low >= 11 and high <= 18:
        return "secondary"
    if low >= 18:
        return "advanced"
    return ""


def _pick_first(meta: dict[str, str], *keys: str) -> str:
    for key in keys:
        value = str(meta.get(key) or "").strip()
        if value:
            return value
    return ""


def _resolve_ui_level(meta: dict[str, str], *, default_ui_level: str) -> str:
    explicit = _pick_first(meta, "ui_level", "program_profile", "learner_level")
    normalized = _normalize_ui_level(explicit)
    if normalized:
        return normalized
    grade_band = _pick_first(meta, "grade_band", "grade_level")
    inferred_grade = _infer_ui_level_from_grade_band(grade_band)
    if inferred_grade:
        return inferred_grade
    age_band = _pick_first(meta, "age_band", "ages")
    inferred_age = _infer_ui_level_from_age_band(age_band)
    if inferred_age:
        return inferred_age
    fallback = _normalize_ui_level(default_ui_level)
    return fallback or "secondary"


def _extract_session_ui_level(body_lines: list[str]) -> str:
    for line in body_lines[:30]:
        m = META_RE.match(line.strip())
        if not m:
            continue
        key = _normalize_meta_key(m.group(1))
        if key not in {"ui_level", "program_profile", "learner_level", "grade_band", "age_band"}:
            continue
        normalized = _normalize_ui_level(m.group(2))
        if normalized:
            return normalized
        inferred = _infer_ui_level_from_grade_band(m.group(2)) or _infer_ui_level_from_age_band(m.group(2))
        if inferred:
            return inferred
    return ""


def _lesson_slug(session: dict) -> str:
    for line in list(session.get("body_lines") or [])[:40]:
        match = META_RE.match(line.strip())
        if not match:
            continue
        key = _normalize_meta_key(match.group(1))
        if key not in {"lesson_slug", "lesson_slug_(for_course.yaml)"}:
            continue
        value = match.group(2).strip()
        slug_match = LESSON_SLUG_RE.fullmatch(value)
        session_num = int(session["session"])
        if not slug_match:
            raise ValueError(
                f"Lesson slug for session {session_num:02d} must use sNN-lowercase-dashes format."
            )
        if int(slug_match.group("session")) != session_num:
            raise ValueError(f"Lesson slug '{value}' does not match session {session_num:02d}.")
        return value
    session_num = int(session["session"])
    return f"s{session_num:02d}-{_slugify(str(session['title']))}"


def _validate_final_lesson_slugs(sessions: list[dict]) -> None:
    seen: set[str] = set()
    for session in sessions:
        lesson_slug = _lesson_slug(session)
        if lesson_slug in seen:
            raise ValueError(f"Duplicate lesson slug: {lesson_slug}")
        seen.add(lesson_slug)


def _strip_session_config_lines(body_lines: list[str]) -> list[str]:
    out: list[str] = []
    for line in body_lines:
        m = META_RE.match(line.strip())
        if m:
            key = _normalize_meta_key(m.group(1))
            if key in {"ui_level", "program_profile", "learner_level", "grade_band", "age_band", "lesson_slug", "lesson_slug_(for_course.yaml)"}:
                continue
        out.append(line)
    return out


def _build_lesson_front_matter(
    course_slug: str,
    session_num: int,
    title: str,
    duration: int,
    mission: str,
    needs: list[str],
    checkpoints: list[str],
    quick_fixes: list[str],
    extensions: list[str],
    teacher_prep: list[str],
    ui_level_override: str = "",
    local_anchors: list[str] | None = None,
    example_variants: list[str] | None = None,
    community_glossary: list[dict[str, str]] | None = None,
    offline_handout: dict[str, list[str] | str] | None = None,
    lesson_slug: str = "",
    submission: dict | None = None,
    materials: list[dict] | None = None,
) -> str:
    out = "---\n"
    out += f"course: {course_slug}\n"
    out += f"session: {session_num}\n"
    out += f"slug: {lesson_slug or f's{session_num:02d}-{_slugify(title)}'}\n"
    out += f"title: {_yaml_quote(title)}\n"
    out += f"duration_minutes: {duration}\n"
    if ui_level_override:
        out += f"ui_level: {ui_level_override}\n"
    if mission:
        out += f"makes: {_yaml_quote(mission)}\n"
    out += _yaml_list("needs", needs)
    out += _yaml_list("done_looks_like", checkpoints)
    if quick_fixes:
        out += "help:\n"
        out += _yaml_list("quick_fixes", quick_fixes, indent=2)
    out += _yaml_list("extend", extensions)
    if teacher_prep:
        out += "teacher_panel:\n"
        out += _yaml_list("prep", teacher_prep, indent=2)
    out += _yaml_list("local_anchors", local_anchors or [])
    out += _yaml_list("example_variants", example_variants or [])
    out += _yaml_mapping_list("community_glossary", community_glossary or [])
    out += _yaml_offline_handout(offline_handout or {})
    out += _yaml_submission(submission or {})
    out += _yaml_materials(materials or [])
    out += "---\n"
    return out


def _render_course_yaml(
    slug: str,
    title: str,
    sessions: list[dict],
    duration: int,
    grade_band: str,
    age_band: str,
    needs: list[str],
    ui_level: str,
    program_profile: str,
) -> str:
    lesson_entries = []
    for session in sessions:
        session_num = session["session"]
        lesson_title = session["title"]
        lesson_slug = _lesson_slug(session)
        filename = f"{session_num:02d}-{_slugify(lesson_title)}.md"
        lesson_entries.append(
            f"""  - session: {session_num}
    slug: {lesson_slug}
    title: {_yaml_quote(lesson_title)}
    file: lessons/{filename}"""
        )

    lines = [
        f"slug: {slug}",
        f"title: {_yaml_quote(title)}",
        f"ui_level: {ui_level}",
        f"program_profile: {program_profile}",
        f"sessions: {len(sessions)}",
        f"default_duration_minutes: {duration}",
    ]
    if grade_band:
        lines.append(f"grade_band: {_yaml_quote(grade_band)}")
    if age_band:
        lines.append(f"age_band: {_yaml_quote(age_band)}")
    needs_block = _yaml_list("needs", needs).rstrip()
    if needs_block:
        lines.append(needs_block)
    lines.append(f"helper_reference: {slug}")
    lines.append("lessons:")
    lines.append(chr(10).join(lesson_entries))
    return "\n".join(lines) + "\n"


def _build_lesson_payload(course_slug: str, session: dict, duration: int) -> dict[str, str]:
    session_num = int(session["session"])
    lesson_title = str(session["title"]).strip()
    filename = f"{session_num:02d}-{_slugify(lesson_title)}.md"
    body_lines = list(session.get("body_lines") or [])

    mission = ""
    for line in body_lines:
        m = re.search(r"(?:\*{0,2})Mission(?:\*{0,2})\s*:\s*(.+)", line, re.IGNORECASE)
        if m:
            mission = m.group(1).strip()
            break

    sections = _collect_sections(body_lines)
    needs_items = _extract_bullets(sections.get("materials", []))
    checkpoints = _extract_bullets(_find_section(sections, "checkpoints"))
    quick_fixes = _extract_bullets(_find_section(sections, "common stuck points"))
    if not quick_fixes:
        quick_fixes = _extract_bullets(_find_section(sections, "stuck points"))
    extensions = _extract_bullets(_find_section(sections, "extensions"))
    teacher_prep = _extract_bullets(_find_section(sections, "teacher prep"))
    local_anchors = _extract_bullets(_find_section(sections, "local anchors"))
    example_variants = _extract_bullets(_find_section(sections, "example variants"))
    community_glossary = _parse_glossary_entries(_find_section(sections, "community glossary"))
    offline_handout = _parse_offline_handout(_find_section(sections, "offline handout"))
    submission = _parse_submission(sections.get("submission", []))
    materials = _parse_classhub_materials(sections.get("classhub materials", []))

    ui_level_override = str(session.get("ui_level_override") or "").strip()
    front_matter = _build_lesson_front_matter(
        course_slug,
        session_num,
        lesson_title,
        duration,
        mission,
        needs_items,
        checkpoints,
        quick_fixes,
        extensions,
        teacher_prep,
        ui_level_override=ui_level_override,
        local_anchors=local_anchors,
        example_variants=example_variants,
        community_glossary=community_glossary,
        offline_handout=offline_handout,
        lesson_slug=_lesson_slug(session),
        submission=submission,
        materials=materials,
    )
    cleaned_body = "\n".join(_strip_front_matter_sections(_strip_session_config_lines(body_lines))).strip()
    if not cleaned_body:
        cleaned_body = f"# {lesson_title}\n\n(Write lesson body.)"
    return {
        "filename": filename,
        "front_matter": front_matter,
        "body": cleaned_body + "\n",
    }


def _write_course(
    slug: str,
    title: str,
    sessions: list[dict],
    duration: int,
    grade_band: str,
    age_band: str,
    needs: list[str],
    ui_level: str,
    program_profile: str,
    *, overwrite: bool = False,
) -> Path:
    _validate_final_lesson_slugs(sessions)
    if not COURSE_SLUG_RE.fullmatch(slug):
        raise ValueError("Invalid course slug.")
    with staging_root(COURSES_ROOT) as stage:
        course_dir = stage / "candidate"
        lessons_dir = course_dir / "lessons"
        lessons_dir.mkdir(parents=True, exist_ok=True)

        for session in sessions:
            payload = _build_lesson_payload(slug, session, duration)
            rooted_path(lessons_dir, payload["filename"]).write_text(
                payload["front_matter"] + payload["body"],
                encoding="utf-8",
            )

        course_yaml = _render_course_yaml(
            slug,
            title,
            sessions,
            duration,
            grade_band,
            age_band,
            needs,
            ui_level,
            program_profile,
        )
        (course_dir / "course.yaml").write_text(course_yaml, encoding="utf-8")
        return publish_standalone(course_dir, COURSES_ROOT, slug, overwrite)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sessions-md", required=True)
    parser.add_argument("--overview-md")
    parser.add_argument("--slug", required=True)
    parser.add_argument("--title")
    parser.add_argument("--sessions", type=int)
    parser.add_argument("--duration", type=int)
    parser.add_argument("--grade-band", default="")
    parser.add_argument("--age-band", default="")
    parser.add_argument("--default-ui-level", default="secondary")
    parser.add_argument(
        "--session-parse-mode",
        choices=["auto", "template", "verbose"],
        default="auto",
        help="Header parser mode for session boundaries.",
    )
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    sessions_path = Path(args.sessions_md)
    sessions_raw = _read_text(sessions_path)
    if not _has_session_headers(sessions_raw, session_parse_mode=args.session_parse_mode):
        print("[warn] No session headers found. Expected lines like: 'Session 01: Title' or '## Session 1: Title'.")
    sessions = _parse_sessions(sessions_raw, session_parse_mode=args.session_parse_mode)
    if not sessions:
        raise SystemExit("No sessions found. Expected headings like: Session 01: Title")

    overview_info: dict[str, str] = {}
    if args.overview_md:
        overview_raw = _read_text(Path(args.overview_md))
        overview_info = _parse_overview(overview_raw)

    sessions_preamble_info = _parse_inline_metadata(
        sessions_raw,
        stop_on_session_header=True,
        session_parse_mode=args.session_parse_mode,
    )
    merged_info = {**overview_info, **sessions_preamble_info}
    default_ui_level = _normalize_ui_level(args.default_ui_level) or "secondary"
    ui_level = _resolve_ui_level(merged_info, default_ui_level=default_ui_level)
    explicit_program_profile = _normalize_ui_level(_pick_first(merged_info, "program_profile"))
    program_profile = explicit_program_profile or ui_level

    title = args.title or _pick_first(merged_info, "title") or _first_h1_title(sessions_raw)
    if not title:
        raise SystemExit("Missing course title. Provide --title or include a top-level # Title in overview.md")

    duration_candidates = [
        _pick_first(merged_info, "meeting_time"),
        _pick_first(merged_info, "session_length"),
        _pick_first(merged_info, "duration"),
    ]
    derived_duration = next((m for m in (_extract_minutes(text) for text in duration_candidates) if m), None)

    session_candidates = [
        _pick_first(merged_info, "total_sessions"),
        _pick_first(merged_info, "meeting_time"),
    ]
    derived_sessions = next((s for s in (_extract_session_count(text) for text in session_candidates) if s), None)

    duration = args.duration or derived_duration or 75
    grade_band = args.grade_band or _pick_first(merged_info, "grade_band", "grade_level")
    age_band = args.age_band or _pick_first(merged_info, "age_band")
    needs = []
    platform = _pick_first(merged_info, "platform")
    if platform:
        needs.append(platform)

    expected_sessions = args.sessions or derived_sessions
    if expected_sessions and expected_sessions != len(sessions):
        print(f"[warn] Parsed {len(sessions)} sessions, but metadata indicates {expected_sessions}.")

    try:
        _validate_final_lesson_slugs(sessions)
        course_dir = course_path(COURSES_ROOT, args.slug)
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc

    if course_dir.exists() and any(course_dir.iterdir()) and not args.force:
        raise SystemExit(f"Course folder already exists: {course_dir} (use --force only to reuse identical content)")

    if args.dry_run:
        print("[dry-run] course.yaml:")
        print(
            _render_course_yaml(
                args.slug,
                title,
                sessions,
                duration,
                grade_band,
                age_band,
                needs,
                ui_level,
                program_profile,
            )
        )
        for session in sessions:
            payload = _build_lesson_payload(args.slug, session, duration)
            print(f"[dry-run] lessons/{payload['filename']}:")
            print(payload["front_matter"] + payload["body"].rstrip("\n"))
        return 0

    _write_course(
        args.slug,
        title,
        sessions,
        duration,
        grade_band,
        age_band,
        needs,
        ui_level,
        program_profile,
        overwrite=args.force,
    )
    print(f"Created course at {course_dir}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError) as exc:
        raise SystemExit(str(exc)) from exc
