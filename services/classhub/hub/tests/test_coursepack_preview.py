import json
import shutil
import tempfile
from contextlib import nullcontext
from io import StringIO
from pathlib import Path

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection, transaction
from django.test.utils import CaptureQueriesContext
from django.test import TestCase, override_settings

from hub.models import Class, Material, Module, StudentIdentity, StudentMaterialResponse, StudentOutcomeEvent, Submission


class ImportPreviewTests(TestCase):
    def test_plan_matches_import_without_creating_class_or_files(self):
        slug = "demo_classhub_quickstart"
        source = Path(__file__).resolve().parents[4] / "demo_coursepack" / slug
        with tempfile.TemporaryDirectory() as tmp, override_settings(CONTENT_ROOT=Path(tmp), MEDIA_ROOT=Path(tmp) / "uploads"):
            shutil.copytree(source, Path(tmp) / "courses" / slug)
            before = {p.relative_to(tmp): p.read_bytes() for p in Path(tmp).rglob("*") if p.is_file()}
            opts = dict(course_slug=slug, class_name="Preview cohort", create_class=True)
            out = StringIO()
            call_command("import_coursepack", dry_run=True, stdout=out, **opts)
            plan = json.loads(out.getvalue())
            self.assertEqual(plan["blocking"], [])
            self.assertFalse(Class.objects.filter(name="Preview cohort").exists())
            self.assertEqual(before, {p.relative_to(tmp): p.read_bytes() for p in Path(tmp).rglob("*") if p.is_file()})
            call_command("import_coursepack", stdout=StringIO(), **opts)
            cohort = Class.objects.get(name="Preview cohort")
            self.assertCountEqual([row["title"] for row in plan["modules_to_create"]],
                                  Module.objects.filter(classroom=cohort).values_list("title", flat=True))
            self.assertCountEqual([title for row in plan["modules_to_create"] for title in row["materials"]],
                                  Material.objects.filter(module__classroom=cohort).values_list("title", flat=True))
            again = StringIO()
            call_command("import_coursepack", dry_run=True, replace=True, stdout=again, **opts)
            impact = json.loads(again.getvalue())
            self.assertEqual(impact["modules_to_remove"], cohort.modules.count())
            self.assertEqual(impact["shared_classrooms"], 1)
    def preview(self, *, blocked=False, **opts):
        out = StringIO()
        with CaptureQueriesContext(connection) as queries:
            with self.assertRaises(CommandError) if blocked else nullcontext():
                call_command("import_coursepack", dry_run=True, stdout=out, **opts)
        self.assertTrue(all(q["sql"].lstrip().upper().startswith("SELECT") for q in queries))
        return json.loads(out.getvalue())

    def test_shared_links_and_protected_work(self):
        slug = "demo_classhub_quickstart"
        root = Path(__file__).resolve().parents[4] / "demo_coursepack"
        with tempfile.TemporaryDirectory() as tmp, override_settings(CONTENT_ROOT=Path(tmp)):
            shutil.copytree(root / slug, Path(tmp) / "courses" / slug)
            target = Class.objects.create(name="Target")
            module = target.modules.create(title="Original")
            link = f"/course/{slug}/lesson"
            material = module.materials.create(title="Task", url=link)
            other = Class.objects.create(name="Other").modules.create(title="Other")
            for title in ("First", "Second"):
                other.materials.create(title=title, url=link)
            Class.objects.create(name="Unrelated").modules.create(title="Elsewhere").materials.create(
                title="Different pack", url=f"/course/{slug}_other/lesson")
            student = StudentIdentity.objects.create(classroom=target, display_name="Student")
            opts = dict(course_slug=slug, class_code=target.join_code)
            counts = dict(submissions=0, responses=0, linked_outcomes=0)
            for key, create in (
                ("submissions", lambda: Submission.objects.create(student=student, material=material, file="example.txt")),
                ("responses", lambda: StudentMaterialResponse.objects.create(student=student, material=material)),
                ("linked_outcomes", lambda: StudentOutcomeEvent.objects.create(student=student, classroom=target,
                    module=module, material=material, event_type="session_completed")),
            ):
                with self.subTest(key=key), transaction.atomic():
                    create()
                    plan = self.preview(blocked=True, replace=True, **opts)
                    self.assertEqual(plan["student_work_at_risk"], {**counts, key: 1})
                    self.assertEqual((plan["modules_to_remove"], plan["materials_to_remove"]), (1, 1))
                    self.assertEqual(plan["shared_classrooms"], 2)
                    self.assertTrue(plan["blocking"])
                    self.assertTrue(any("other classroom" in w for w in plan["warnings"]))
                    self.assertIn("course.yaml: legacy pack without ui_level", plan["warnings"])
                    self.assertFalse(self.preview(**opts)["blocking"])
                    transaction.set_rollback(True)
            self.assertTrue(self.preview(blocked=True, course_slug=slug, class_code="UNKNOWN", create_class=True)["blocking"])
            (Path(tmp) / "courses" / slug / "course.yaml").write_text("[]")
            self.assertIn("course.yaml", self.preview(blocked=True, **opts)["blocking"][0])
