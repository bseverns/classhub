"""Live coursepack import helpers for admin/management workflows."""

from __future__ import annotations

from contextlib import ExitStack
import hashlib
import shutil
import tempfile
import uuid
import zipfile
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path, PurePosixPath

import yaml
from django.conf import settings
from django.core.files import File
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import DatabaseError, transaction
from django.utils._os import safe_join

from hub.models import Class, LessonAsset, LessonAssetFolder, Material, Module, Organization
from hub.services.coursepack_publication import check_publication, publication_lock, staging_root
from hub.services.coursepack_protection import locked_replacement_impact
from hub.services.coursepack_validation import read_lesson_front_matter, validate_coursepack
from hub.services.coursepack_registry import (
    CoursepackRegistryError,
    fetch_registry_artifact,
    read_registry_document,
    select_registry_entry,
)
from hub.services.syllabus_ingest_contracts import COURSE_SLUG_RE
from hub.services.syllabus_ingest import SyllabusIngestError, ingest_uploaded_syllabus

_SUPPORT_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".webp"}
_MAX_ZIP_FILES = 500
_MAX_EXTRACTED_BYTES = 50 * 1024 * 1024


class CoursepackImportError(Exception):
    """Raised when a coursepack cannot be safely imported."""


@dataclass(frozen=True)
class CoursepackImportResult:
    course_slug: str
    course_title: str
    classroom: Class
    course_dir: Path
    created_modules: int
    created_materials: int
    created_assets: int
    extracted_files: int = 0
    source_kind: str = "coursepack_zip"
    source_files: tuple[str, ...] = ()
    source_metadata: dict = field(default_factory=dict)


def courses_dir() -> Path:
    return Path(getattr(settings, "CONTENT_ROOT", Path.cwd() / "content")) / "courses"


def _registry_download_filename() -> str:
    return "registry-import.zip"


def _load_manifest(course_slug: str) -> dict:
    if not COURSE_SLUG_RE.fullmatch(str(course_slug or "")):
        raise CoursepackImportError("Course slug can use lowercase letters, numbers, underscores, and dashes.")
    try:
        manifest, _ = validate_coursepack(courses_dir() / course_slug, course_slug)
        return manifest
    except ValueError as exc:
        raise CoursepackImportError(str(exc)) from exc


def _read_front_matter(course_dir: Path, rel_path: str) -> dict:
    try:
        fm, _ = read_lesson_front_matter(course_dir, rel_path)
        return fm
    except (OSError, ValueError, RuntimeError) as exc:
        raise CoursepackImportError(str(exc)) from exc


def _normalize_submission_extensions(submission: dict, naming: str) -> list[str]:
    accepted = submission.get("accepted") or []
    if isinstance(accepted, str):
        accepted = [p.strip() for p in accepted.replace("|", ",").split(",") if p.strip()]

    exts = []
    for raw in accepted:
        ext = str(raw).strip().lower()
        if not ext:
            continue
        if not ext.startswith("."):
            ext = "." + ext
        if ext not in exts:
            exts.append(ext)

    if not exts and naming:
        maybe_ext = Path(naming).suffix.strip().lower()
        if maybe_ext.startswith("."):
            exts.append(maybe_ext)

    return exts


def _normalize_support_image_paths(raw_value) -> list[str]:
    rows = raw_value if isinstance(raw_value, list) else ([raw_value] if isinstance(raw_value, str) else [])
    output: list[str] = []
    for row in rows:
        rel = str(row or "").strip().replace("\\", "/")
        if not rel or rel.startswith("/"):
            continue
        if rel not in output:
            output.append(rel)
    return output


def _safe_course_file(course_dir: Path, rel_path: str) -> Path | None:
    course_dir = course_dir.resolve()
    rel = str(rel_path or "").strip()
    if not rel:
        return None
    try:
        joined = safe_join(str(course_dir), rel)
    except Exception:
        return None
    candidate = Path(joined).resolve()
    if not candidate.is_relative_to(course_dir):
        return None
    if not candidate.exists() or not candidate.is_file():
        return None
    if candidate.suffix.lower() not in _SUPPORT_IMAGE_EXTENSIONS:
        return None
    return candidate


def _title_from_filename(filename: str) -> str:
    stem = Path(str(filename or "").strip()).stem
    text = " ".join(stem.replace("_", " ").replace("-", " ").split())
    return text.title() if text else "Support Image"


def _upsert_lesson_support_asset(
    *,
    folder: LessonAssetFolder,
    course_slug: str,
    lesson_slug: str,
    source_path: Path,
    rollback: ExitStack,
) -> tuple[LessonAsset, bool]:
    original_name = source_path.name[:255]
    matches = LessonAsset.objects.filter(folder=folder, course_slug=course_slug,
                                         lesson_slug=lesson_slug, original_filename=original_name)
    with source_path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").digest()
        for asset in matches.filter(is_active=True):
            with asset.file.open("rb") as stored:
                if hashlib.file_digest(stored, "sha256").digest() == digest:
                    return asset, False
        stream.seek(0)
        asset = LessonAsset(folder=folder, course_slug=course_slug, lesson_slug=lesson_slug,
                            original_filename=original_name, title=_title_from_filename(original_name)[:200],
                            description="Imported from syllabus source zip.")
        # Unique import-owned names allow offline reconciliation after a process crash.
        filename = f"import-{uuid.uuid4().hex}{source_path.suffix.lower()}"
        field = asset.file.field
        name = field.generate_filename(asset, filename)
        if field.storage.exists(name):
            raise CoursepackImportError("Import asset name collision; retry the import.")
        rollback.callback(field.storage.delete, name)
        asset.file.save(filename, File(stream), save=False)
        if asset.file.name != name:
            rollback.callback(field.storage.delete, asset.file.name)
        asset.save()
        return asset, True


def _resolve_classroom(
    *,
    manifest: dict,
    class_code: str = "",
    class_name: str = "",
    create_class: bool = False,
    organization: Organization | None = None,
) -> Class:
    class_code = str(class_code or "").strip().upper()
    class_name = str(class_name or "").strip()

    if class_code and class_name:
        raise CoursepackImportError("Use class code or class name, not both.")

    classroom = None
    if class_code:
        classroom = Class.objects.filter(join_code=class_code).first()
        if not classroom:
            raise CoursepackImportError("No class found for that code. Create one first or use create class.")
    elif class_name:
        classroom = Class.objects.filter(name=class_name).first()
        if not classroom and not create_class:
            raise CoursepackImportError("No class found for that name. Enable create class to create it.")
        if not classroom:
            classroom = Class.objects.create(name=class_name, organization=organization)
    else:
        default_name = (manifest.get("title") or manifest.get("slug") or "Imported Course").strip()
        classroom = Class.objects.filter(name=default_name).first()
        if not classroom and not create_class:
            raise CoursepackImportError(
                "No class found for course title. Enable create class, or specify class code / class name."
            )
        if not classroom:
            classroom = Class.objects.create(name=default_name, organization=organization)

    if organization and classroom.organization_id is None:
        classroom.organization = organization
        classroom.save(update_fields=["organization"])
    return classroom


def import_coursepack_to_class(*, course_slug: str, **class_options) -> CoursepackImportResult:
    return _publish_to_class(course_slug.strip(), None, False, class_options)


def _publish_to_class(slug, candidate, overwrite, class_options):
    root = courses_dir()
    try:
        with publication_lock(root), ExitStack() as rollback:
            if candidate is None:
                manifest = _load_manifest(slug)
                destination = root / slug
            else:
                manifest, destination = check_publication(candidate, root, slug, overwrite)
            if not transaction.get_autocommit() and not transaction.get_connection().in_atomic_block:
                raise CoursepackImportError("Course publication requires autocommit.")
            commit_probe = None
            try:
                with transaction.atomic(durable=True):
                    # Disarm rollback before any later on_commit hook can fail.
                    transaction.on_commit(rollback.pop_all)
                    new_classroom = class_options.pop("new_classroom", None)
                    if new_classroom is not None:
                        new_classroom.save(force_insert=True)
                    result, last_module = _import_class_rows(course_slug=slug, course_dir=candidate or destination,
                                                manifest=manifest, rollback=rollback, **class_options)
                    if candidate is not None and not destination.exists():
                        candidate.rename(destination)
                        rollback.callback(shutil.rmtree, destination)
                    commit_probe = last_module.pk
            except BaseException:
                if commit_probe is not None:
                    # COMMIT may have succeeded even if its acknowledgement was lost.
                    try:
                        committed = Module.objects.filter(pk=commit_probe).exists()
                    except DatabaseError:
                        committed = True  # Keep possible orphans until the DB is available.
                    if committed:
                        rollback.pop_all()
                raise
            rollback.pop_all()
            return result
    except (DatabaseError, OSError, ValueError) as exc:
        raise CoursepackImportError(str(exc)) from exc


def _import_class_rows(
    *, course_slug, course_dir, manifest, rollback,
    class_code: str = "", class_name: str = "", create_class: bool = False,
    replace: bool = False, organization: Organization | None = None,
) -> tuple[CoursepackImportResult, Module]:
    lessons = manifest.get("lessons") or []
    if not lessons:
        raise CoursepackImportError("Manifest has no lessons.")

    classroom = _resolve_classroom(
        manifest=manifest,
        class_code=class_code,
        class_name=class_name,
        create_class=create_class,
        organization=organization,
    )

    if replace:
        impact = locked_replacement_impact(classroom)
        if impact["submissions"] or impact["responses"] or impact["linked_outcomes"]:
            raise CoursepackImportError(
                "Replacement blocked: {submissions} submissions, {responses} responses (including feedback), "
                "and {linked_outcomes} linked outcomes. Import into a new class or append without replace.".format(**impact)
            )
        classroom.modules.all().delete()

    created_modules = 0
    created_materials = 0
    created_assets = 0
    support_folder = LessonAssetFolder.objects.get_or_create(
        path=f"coursepack/{course_slug}",
        defaults={"display_name": f"{course_slug} imported support"},
    )[0]

    for lesson in lessons:
        session = int(lesson.get("session") or 0)
        lesson_slug = (lesson.get("slug") or "").strip()
        title = (lesson.get("title") or lesson_slug).strip()
        rel_path = (lesson.get("file") or "").strip()

        if not lesson_slug or not rel_path:
            continue

        module_title = f"Session {session}: {title}" if session else title
        mod = Module.objects.create(classroom=classroom, title=module_title, order_index=session)
        created_modules += 1

        Material.objects.create(
            module=mod,
            title="Open lesson",
            type=Material.TYPE_LINK,
            url=f"/course/{course_slug}/{lesson_slug}",
            order_index=0,
        )
        created_materials += 1

        fm = _read_front_matter(course_dir, rel_path)
        makes = (fm.get("makes") or "").strip()
        submission = fm.get("submission") or {}
        naming = (submission.get("naming") or "").strip()
        submission_type = str(submission.get("type") or "").strip().lower()
        exts = _normalize_submission_extensions(submission, naming)
        support_image_paths = _normalize_support_image_paths(fm.get("support_images"))
        declared_materials = fm.get("materials") or []
        if not isinstance(declared_materials, list):
            raise CoursepackImportError(f"Lesson '{lesson_slug}' materials must be a list.")

        if submission_type == "file":
            Material.objects.create(
                module=mod,
                title="Homework dropbox",
                type=Material.TYPE_UPLOAD,
                accepted_extensions=",".join(exts or [".sb3"]),
                max_upload_mb=50,
                order_index=2,
            )
            created_materials += 1

        summary_lines = []
        if makes:
            summary_lines.append(f"Makes: {makes}")
        if naming:
            summary_lines.append(f"Submit: {naming}")
        elif exts:
            summary_lines.append(f"Submit: {', '.join(exts)}")

        if summary_lines:
            Material.objects.create(
                module=mod,
                title="Today at a glance",
                type=Material.TYPE_TEXT,
                body="\n".join(summary_lines),
                order_index=1,
            )
            created_materials += 1

        material_types = {
            "checklist": Material.TYPE_CHECKLIST,
            "reflection": Material.TYPE_REFLECTION,
            "rubric": Material.TYPE_RUBRIC,
            "gallery": Material.TYPE_GALLERY,
        }
        for order_index, row in enumerate(declared_materials, start=3):
            if not isinstance(row, dict):
                raise CoursepackImportError(f"Lesson '{lesson_slug}' material entries must be mappings.")
            material_type = str(row.get("type") or "").strip().lower()
            title = str(row.get("title") or "").strip()
            if material_type not in material_types or not title:
                raise CoursepackImportError(
                    f"Lesson '{lesson_slug}' material needs a title and a supported type: "
                    "checklist, reflection, rubric, or gallery."
                )

            material = Material(module=mod, title=title, type=material_types[material_type], order_index=order_index)
            if material_type in {"checklist", "rubric"}:
                values = row.get("items") if material_type == "checklist" else row.get("criteria")
                if not isinstance(values, list) or not all(str(value).strip() for value in values):
                    raise CoursepackImportError(f"Lesson '{lesson_slug}' {material_type} needs a non-empty list.")
                material.body = "\n".join(str(value).strip() for value in values)
            elif material_type == "reflection":
                material.body = str(row.get("prompt") or "").strip()
                if not material.body:
                    raise CoursepackImportError(f"Lesson '{lesson_slug}' reflection needs a prompt.")
            else:
                material.accepted_extensions = ",".join(
                    _normalize_submission_extensions({"accepted": row.get("accepted")}, "")
                )
                material.max_upload_mb = max(1, int(row.get("max_upload_mb") or 50))
            if material_type == "rubric":
                material.rubric_scale_max = max(2, min(int(row.get("scale_max") or 4), 10))
            material.save()
            created_materials += 1

        support_order_index = 10
        for rel_image_path in support_image_paths:
            source_path = _safe_course_file(course_dir, rel_image_path)
            if source_path is None:
                continue
            asset, created = _upsert_lesson_support_asset(
                rollback=rollback,
                folder=support_folder,
                course_slug=course_slug,
                lesson_slug=lesson_slug,
                source_path=source_path,
            )
            created_assets += int(created)
            Material.objects.create(
                module=mod,
                title=f"Support image: {asset.title}",
                type=Material.TYPE_LINK,
                url=f"/lesson-asset/{asset.id}/download",
                order_index=support_order_index,
            )
            created_materials += 1
            support_order_index += 1

    return CoursepackImportResult(
        course_slug=course_slug,
        course_title=(manifest.get("title") or course_slug).strip(),
        classroom=classroom,
        course_dir=courses_dir() / course_slug,
        created_modules=created_modules,
        created_materials=created_materials,
        created_assets=created_assets,
    ), mod


def _zip_member_path(raw_name: str) -> PurePosixPath | None:
    name = str(raw_name or "").replace("\\", "/")
    path = PurePosixPath(name)
    if not name or path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
        return None
    return path


def _find_manifest_root(infos: list[zipfile.ZipInfo]) -> PurePosixPath:
    manifest_paths = []
    for info in infos:
        if info.is_dir():
            continue
        path = _zip_member_path(info.filename)
        if path and path.name == "course.yaml":
            manifest_paths.append(path)
    if not manifest_paths:
        raise CoursepackImportError("Coursepack ZIP must contain exactly one course.yaml file.")
    if len(manifest_paths) > 1:
        raise CoursepackImportError("Coursepack ZIP has multiple course.yaml files; upload one course at a time.")
    return manifest_paths[0].parent


def _load_manifest_from_zip(archive: zipfile.ZipFile, manifest_root: PurePosixPath) -> dict:
    manifest_name = "course.yaml" if str(manifest_root) == "." else f"{manifest_root}/course.yaml"
    try:
        raw = archive.read(manifest_name)
    except KeyError as exc:
        raise CoursepackImportError("Coursepack ZIP manifest could not be read.") from exc
    try:
        manifest = yaml.safe_load(raw.decode("utf-8"))
    except (UnicodeError, yaml.YAMLError) as exc:
        raise CoursepackImportError(f"Invalid course.yaml: {exc}") from exc
    if not isinstance(manifest, dict):
        raise CoursepackImportError("course.yaml must be a mapping.")
    slug = str(manifest.get("slug") or "").strip()
    if not slug:
        raise CoursepackImportError("course.yaml must include a slug.")
    if not COURSE_SLUG_RE.fullmatch(slug):
        raise CoursepackImportError("Course slug can use lowercase letters, numbers, underscores, and dashes.")
    if not manifest.get("lessons"):
        raise CoursepackImportError("course.yaml must include at least one lesson.")
    return manifest


def _safe_extract_coursepack_zip(*, source_bytes: bytes, stage: Path) -> tuple[str, Path, int]:
    if not source_bytes:
        raise CoursepackImportError("Uploaded coursepack ZIP is empty.")

    try:
        with zipfile.ZipFile(BytesIO(source_bytes)) as archive:
            infos = [info for info in archive.infolist() if not info.is_dir()]
            if len(infos) > _MAX_ZIP_FILES:
                raise CoursepackImportError("Coursepack ZIP has too many files to import safely.")
            total_size = sum(int(info.file_size or 0) for info in infos)
            if total_size > _MAX_EXTRACTED_BYTES:
                raise CoursepackImportError("Coursepack ZIP is too large to import safely.")

            manifest_root = _find_manifest_root(infos)
            manifest = _load_manifest_from_zip(archive, manifest_root)
            course_slug = str(manifest.get("slug") or "").strip()
            tmp_dir = stage / course_slug
            tmp_dir.mkdir()
            extracted_files = 0
            for info in infos:
                path = _zip_member_path(info.filename)
                if path is None:
                    continue
                try:
                    rel_path = path.relative_to(manifest_root)
                except ValueError:
                    continue
                if rel_path.name == "":
                    continue
                try:
                    target = Path(safe_join(str(tmp_dir), str(rel_path))).resolve()
                except Exception as exc:
                    raise CoursepackImportError("Coursepack ZIP contains an unsafe file path.") from exc
                if not target.is_relative_to(tmp_dir):
                    raise CoursepackImportError("Coursepack ZIP contains an unsafe file path.")
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(info, "r") as source, target.open("xb") as output:
                    shutil.copyfileobj(source, output)
                extracted_files += 1
    except zipfile.BadZipFile as exc:
        raise CoursepackImportError("Invalid coursepack ZIP.") from exc

    return course_slug, tmp_dir, extracted_files


def _zip_contains_coursepack_manifest(source_bytes: bytes) -> bool:
    try:
        with zipfile.ZipFile(BytesIO(source_bytes)) as archive:
            infos = [info for info in archive.infolist() if not info.is_dir()]
            return any((_zip_member_path(info.filename) or PurePosixPath()).name == "course.yaml" for info in infos)
    except zipfile.BadZipFile:
        return False


def import_coursepack_zip(
    *,
    source_upload,
    expected_slug: str | None = None,
    class_code: str = "",
    class_name: str = "",
    create_class: bool = True,
    replace: bool = False,
    overwrite_content: bool = False,
    organization: Organization | None = None,
) -> CoursepackImportResult:
    source_name = str(getattr(source_upload, "name", "") or "").strip()
    if not source_name.lower().endswith(".zip"):
        raise CoursepackImportError("Upload a .zip coursepack.")
    options = dict(class_code=class_code, class_name=class_name, create_class=create_class,
                   replace=replace, organization=organization)
    return _import_zip_bytes(source_name, source_upload.read(), overwrite_content, options, expected_slug)


def _import_zip_bytes(source_name, source_bytes, overwrite_content, options, expected_slug=None):
    try:
        with staging_root(courses_dir()) as stage:
            course_slug, candidate, extracted_files = _safe_extract_coursepack_zip(source_bytes=source_bytes, stage=stage)
            if expected_slug is not None and course_slug != expected_slug:
                raise CoursepackImportError("Artifact course slug does not match the selected registry entry.")
            result = _publish_to_class(course_slug, candidate, overwrite_content, options)
    except OSError as exc:
        raise CoursepackImportError(str(exc)) from exc
    return CoursepackImportResult(
        course_slug=result.course_slug,
        course_title=result.course_title,
        classroom=result.classroom,
        course_dir=result.course_dir,
        created_modules=result.created_modules,
        created_materials=result.created_materials,
        created_assets=result.created_assets,
        extracted_files=extracted_files,
        source_kind="coursepack_zip",
        source_files=(source_name,),
        source_metadata={"upload_name": source_name},
    )


def import_coursepack_registry(
    *,
    index_location: str,
    course_slug: str,
    version: str = "",
    class_code: str = "",
    class_name: str = "",
    create_class: bool = True,
    replace: bool = False,
    overwrite_content: bool = False,
    organization: Organization | None = None,
) -> CoursepackImportResult:
    try:
        payload, source = read_registry_document(index_location)
        entry = select_registry_entry(payload, slug=course_slug, version=version)
    except CoursepackRegistryError as exc:
        raise CoursepackImportError(str(exc)) from exc

    artifact = entry.get("artifact") or {}
    filename = str(artifact.get("filename") or "").strip() or f"{course_slug}.zip"
    if not filename.lower().endswith(".zip"):
        raise CoursepackImportError(
            f"Registry artifact for '{course_slug}' must be a .zip file (got '{filename}')."
        )

    with tempfile.TemporaryDirectory(prefix="coursepack-registry-import-") as tmp_dir:
        fetch_path = Path(tmp_dir) / _registry_download_filename(
        )
        try:
            fetch_result = fetch_registry_artifact(source, entry, output_path=fetch_path)
        except CoursepackRegistryError as exc:
            raise CoursepackImportError(str(exc)) from exc

        source_upload = SimpleUploadedFile(
            fetch_path.name,
            fetch_path.read_bytes(),
            content_type="application/zip",
        )
        result = import_coursepack_zip(
            expected_slug=entry["slug"],
            source_upload=source_upload,
            class_code=class_code,
            class_name=class_name,
            create_class=create_class,
            replace=replace,
            overwrite_content=overwrite_content,
            organization=organization,
        )

    return CoursepackImportResult(
        course_slug=result.course_slug,
        course_title=result.course_title,
        classroom=result.classroom,
        course_dir=result.course_dir,
        created_modules=result.created_modules,
        created_materials=result.created_materials,
        created_assets=result.created_assets,
        extracted_files=result.extracted_files,
        source_kind="coursepack_registry",
        source_files=(
            str(index_location),
            str(fetch_result.get("source_artifact_url") or fetch_path.name),
            str(entry.get("version") or "").strip(),
        ),
        source_metadata={
            "registry_index": str(index_location),
            "registry_version": str(entry.get("version") or "").strip(),
            "registry_title": str(entry.get("title") or "").strip(),
            "registry_source_url": str(entry.get("source_url") or "").strip(),
            "registry_release_channel": str(entry.get("release_channel") or "").strip(),
            "registry_artifact_url": str(fetch_result.get("source_artifact_url") or fetch_path.name),
            "registry_resolved_artifact_location": str(fetch_result.get("resolved_artifact_location") or ""),
            "registry_resolved_checksum_location": str(fetch_result.get("resolved_checksum_location") or ""),
            "registry_sha256": str(fetch_result.get("sha256") or ""),
            "registry_bytes": int(fetch_result.get("bytes") or 0),
        },
    )


def import_content_upload_to_class(
    *,
    source_upload,
    classroom: Class | None = None,
    class_code: str = "",
    class_name: str = "",
    create_class: bool = False,
    organization: Organization | None = None,
    course_slug: str = "",
    course_title: str = "",
    default_ui_level: str = "secondary",
    session_parse_mode: str = "auto",
    replace: bool = True,
    overwrite_content: bool = False,
) -> CoursepackImportResult:
    source_name = str(getattr(source_upload, "name", "") or "").strip()
    source_bytes = source_upload.read()
    source_suffix = Path(source_name).suffix.lower()
    if source_suffix not in {".zip", ".md", ".docx"}:
        raise CoursepackImportError("Upload a .zip, .docx, or .md source file.")

    if classroom is not None:
        class_code, organization = classroom.join_code, classroom.organization
    options = dict(class_code=class_code, class_name=class_name, create_class=create_class,
                   organization=organization, replace=replace)
    if classroom is not None and classroom.pk is None:
        options["new_classroom"] = classroom
    if source_suffix == ".zip" and _zip_contains_coursepack_manifest(source_bytes):
        return _import_zip_bytes(source_name, source_bytes, overwrite_content, options)

    try:
        with staging_root(courses_dir()) as stage:
            syllabus_result = ingest_uploaded_syllabus(
                source_name=source_name, source_bytes=source_bytes, course_slug=course_slug,
                course_title=course_title, default_ui_level=default_ui_level,
                session_parse_mode=session_parse_mode, courses_root=stage,
            )
            result = _publish_to_class(syllabus_result.course_slug, syllabus_result.course_dir, overwrite_content, options)
    except (SyllabusIngestError, OSError) as exc:
        raise CoursepackImportError(str(exc)) from exc
    return CoursepackImportResult(
        course_slug=result.course_slug,
        course_title=result.course_title,
        classroom=result.classroom,
        course_dir=result.course_dir,
        created_modules=result.created_modules,
        created_materials=result.created_materials,
        created_assets=result.created_assets,
        extracted_files=syllabus_result.lesson_count,
        source_kind=syllabus_result.source_kind,
        source_files=tuple(syllabus_result.source_files),
        source_metadata={"upload_name": source_name},
    )


__all__ = [
    "CoursepackImportError",
    "CoursepackImportResult",
    "courses_dir",
    "import_content_upload_to_class",
    "import_coursepack_registry",
    "import_coursepack_to_class",
    "import_coursepack_zip",
]
