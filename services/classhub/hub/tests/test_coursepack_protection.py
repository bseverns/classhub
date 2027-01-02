from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import OperationalError, connection, connections
from django.db.models import QuerySet
from django.test import TransactionTestCase, override_settings, skipUnlessDBFeature

from hub.models import Class, Material, Module, StudentIdentity, StudentMaterialResponse, StudentOutcomeEvent, Submission
from hub.services.coursepack_import import CoursepackImportError, import_coursepack_to_class


class ReplacementTests(TransactionTestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(override_settings(MEDIA_ROOT=root / "media", CONTENT_ROOT=root))
        pack = root / "courses" / "sample"
        (pack / "lessons").mkdir(parents=True)
        (pack / "course.yaml").write_text("slug: sample\ntitle: Sample\nlessons: [{slug: new, title: New, file: lessons/new.md}]")
        (pack / "lessons/new.md").write_text("---\ncourse: sample\nslug: new\ntitle: New\n---\n# New")
        self.classroom = Class.objects.create(name="Section")
        self.module = self.classroom.modules.create(title="Original")
        self.material = self.module.materials.create(title="Original task")
        self.student = StudentIdentity.objects.create(classroom=self.classroom, display_name="Student")

    def replace(self):
        return import_coursepack_to_class(course_slug="sample", class_code=self.classroom.join_code, replace=True)

    def test_empty_replacement(self):
        self.replace()
        self.assertEqual(list(self.classroom.modules.values_list("title", flat=True)), ["New"])
        self.assertFalse(Material.objects.filter(pk=self.material.pk).exists())

    def test_submission_block_preserves_file(self):
        row = Submission.objects.create(material=self.material, student=self.student,
                                        file=SimpleUploadedFile("project.txt", b"student work"))
        with self.assertRaisesRegex(CoursepackImportError, "1 submissions.*0 responses.*new class.*without replace"):
            self.replace()
        row.refresh_from_db()
        self.assertEqual(Path(row.file.path).read_bytes(), b"student work")
        self.assertEqual(row.material.module_id, self.module.pk)

    def test_response_alone_blocks_and_preserves_feedback(self):
        row = StudentMaterialResponse.objects.create(material=self.material, student=self.student, rubric_feedback="Keep me")
        with self.assertRaisesRegex(CoursepackImportError, "0 submissions.*1 responses"):
            self.replace()
        row.refresh_from_db()
        self.assertEqual(row.rubric_feedback, "Keep me")

    def test_linked_outcome_keeps_evidence_links(self):
        row = StudentOutcomeEvent.objects.create(module=self.module, material=self.material, classroom=self.classroom,
                                                student=self.student, event_type="session_completed")
        with self.assertRaisesRegex(CoursepackImportError, "1 linked outcomes"):
            self.replace()
        row.refresh_from_db()
        self.assertEqual((row.module_id, row.material_id), (self.module.pk, self.material.pk))

    @skipUnlessDBFeature("has_select_for_update")
    def test_new_response_cannot_commit_between_check_and_cascade(self):
        def competing_write():
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SET lock_timeout = '500ms'")
                StudentMaterialResponse.objects.create(material_id=self.material.pk, student_id=self.student.pk)
            finally:
                connections.close_all()

        delete = QuerySet.delete

        def delete_after_writer(query):
            if query.model is Module:
                with ThreadPoolExecutor(max_workers=1) as worker, self.assertRaises(OperationalError) as error:
                    worker.submit(competing_write).result(timeout=5)
                self.assertEqual(error.exception.__cause__.sqlstate, "55P03")
            return delete(query)

        with patch.object(QuerySet, "delete", delete_after_writer):
            self.replace()

class ClassroomCreationTests(TransactionTestCase):
    @skipUnlessDBFeature("has_select_for_update")
    def test_class_is_not_visible_to_students_until_import_succeeds(self):
        from django.contrib.auth import get_user_model
        from hub.tests._shared import _force_login_staff_verified

        admin = get_user_model().objects.create_superuser(username="teacher")
        _force_login_staff_verified(self.client, admin)

        def visible_to_student(pk):
            try:
                return Class.objects.filter(pk=pk).exists()
            finally:
                connections.close_all()

        def reject_import(**kwargs):
            classroom = Class.objects.get(name="Unpublished")
            with ThreadPoolExecutor(max_workers=1) as worker:
                self.assertFalse(worker.submit(visible_to_student, classroom.pk).result(timeout=5))
            raise CoursepackImportError("Rejected")

        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(override_settings(CONTENT_ROOT=root))
        source = b"# Sample\n\nSession 01: First Build\n\nMission: Make a prototype.\n"
        for url, fields, expected_status in (
            ("/teach/create-class", {"name": "Unpublished", "class_content_import": SimpleUploadedFile("sample.md", source)}, 302),
            ("/admin/hub/class/import-coursepack/", {"class_name": "Unpublished", "create_class": "on",
             "coursepack_zip": SimpleUploadedFile("sample.md", source)}, 200),
        ):
            with self.subTest(url=url), patch.object(Module.objects, "create", side_effect=reject_import) as writer:
                response = self.client.post(url, fields)
                writer.assert_called_once()
                self.assertEqual(response.status_code, expected_status)
                self.assertFalse(Class.objects.filter(name="Unpublished").exists())
                self.assertEqual(list((root / "courses").iterdir()), [])
