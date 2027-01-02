"""Read-only snapshot for the installed-course import command. Apply rechecks all guards."""

from hub.models import Class, Material
from hub.services.coursepack_import import (
    COURSE_SLUG_RE, _normalize_submission_extensions, _normalize_support_image_paths,
    _title_from_filename, courses_dir,
)
from hub.services.coursepack_protection import replacement_impact
from hub.services.coursepack_validation import read_lesson_front_matter, validate_coursepack


def preview_coursepack(*, course_slug, class_code, class_name, create_class, replace):
    plan = dict(modules_to_create=[], modules_to_remove=0, materials_to_remove=0,
                student_work_at_risk={}, shared_classrooms=0, blocking=[], warnings=[])
    course_slug = course_slug.strip()
    if not COURSE_SLUG_RE.fullmatch(course_slug):
        plan["blocking"].append("Invalid course slug.")
        return plan
    root = courses_dir() / course_slug
    try:
        manifest, warnings = validate_coursepack(root, course_slug)
    except ValueError as exc:
        plan["blocking"].append(str(exc))
        return plan
    plan["warnings"].extend(warnings)
    name = class_name.strip() or manifest["title"].strip()
    code = class_code.strip().upper()
    classroom = Class.objects.filter(join_code=code).first() if code else Class.objects.filter(name=name).first()
    references = Material.objects.filter(url__startswith=f"/course/{course_slug}/").order_by()
    plan["shared_classrooms"] = references.values("module__classroom_id").distinct().count()
    others = references.exclude(module__classroom=classroom) if classroom else references
    if others.exists():
        plan["warnings"].append("This course is also referenced by other classrooms.")
    if not classroom and (code or not create_class):
        plan["blocking"].append("No matching classroom. Select an existing class code or use --class-name and --create-class.")
    if replace and classroom:
        impact = replacement_impact(classroom)
        plan["modules_to_remove"] = impact.pop("modules")
        plan["materials_to_remove"] = impact.pop("materials")
        plan["student_work_at_risk"] = impact
        if any(impact.values()):
            plan["blocking"].append("Replacement would remove student work. Create another classroom instead.")
    for lesson in manifest["lessons"]:
        try:
            fm, _ = read_lesson_front_matter(root, lesson["file"].strip())
        except (OSError, ValueError, RuntimeError) as exc:
            plan["blocking"].append(str(exc))
            return plan
        submission = fm.get("submission") or {}
        titles = ["Open lesson"]
        if str(submission.get("type", "")).strip().lower() == "file":
            titles.append("Homework dropbox")
        naming = (submission.get("naming") or "").strip()
        if (fm.get("makes") or "").strip() or naming or _normalize_submission_extensions(submission, naming):
            titles.append("Today at a glance")
        titles.extend(row["title"].strip() for row in fm.get("materials") or [])
        titles.extend(f"Support image: {_title_from_filename(path)[:200]}"
                      for path in _normalize_support_image_paths(fm.get("support_images")))
        title = lesson["title"].strip()
        session = int(lesson.get("session") or 0)
        plan["modules_to_create"].append({"title": f"Session {session}: {title}" if session else title, "materials": titles})
    return plan