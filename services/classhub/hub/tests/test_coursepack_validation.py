from pathlib import Path
from tempfile import TemporaryDirectory

import yaml
from django.test import SimpleTestCase

from hub.services.coursepack_import import CoursepackImportError, _load_manifest


class CoursepackValidationTests(SimpleTestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.pack = root / "courses" / "studio"
        (self.pack / "lessons").mkdir(parents=True)
        self.enterContext(self.settings(CONTENT_ROOT=root))
        self.lesson = {"slug": "first", "title": "Build", "session": 1, "file": "lessons/one.md"}
        self.manifest = {"slug": "studio", "title": "Studio", "lessons": [self.lesson]}
        self.fm = {"slug": "first", "title": "Build", "course_slug": "studio", "session": 1}
        self.path = self.pack / self.lesson["file"]

    def write(self, manifest=None, fm=None, body="Build it."):
        (self.pack / "course.yaml").write_text(yaml.safe_dump(self.manifest if manifest is None else manifest))
        self.path.write_text("---\n" + yaml.safe_dump(self.fm if fm is None else fm) + "---\n" + body)

    def test_invalid_directory_never_reaches_importer(self):
        for field, overrides, diagnostic in [
            ("manifest", {"slug": "other"}, "slug"), ("manifest", {"title": [1]}, "title"),
            ("manifest", {"format_version": 99}, "format_version"), ("manifest", {"lessons": []}, "lessons"),
            ("manifest", {"lessons": [self.lesson, self.lesson]}, "duplicate"),
            ("manifest", {"ui_level": "bogus"}, "ui_level"),
            ("lesson", {"file": "lessons/gone.md"}, "gone.md"), ("lesson", {"slug": "../bad"}, "slug"),
            ("lesson", {"session": True}, "session"), ("fm", {"course": "other"}, "course"),
            ("fm", {"session": 2}, "session"), ("fm", {"slug": "wrong"}, "slug"),
            ("fm", {"makes": []}, "makes"), ("fm", {"submission": []}, "submission"),
            ("fm", {"submission": {"type": "nope"}}, "type"),
            ("fm", {"submission": {"accepted": [False]}}, "accepted"),
            ("fm", {"submission": {"naming": {}}}, "naming"),
            ("fm", {"support_images": ["gone.png"]}, "gone.png"),
            ("fm", {"support_images": ["course.yaml"]}, "support_images"),
            ("fm", {"materials": [False]}, "materials"),
            *[("fm", {"materials": [dict(type=kind, title="Task", **values)]}, key) for kind, values, key in [
                ("rubric", {"criteria": ["x"], "scale_max": "bad"}, "scale_max"),
                ("checklist", {"items": []}, "items"), ("reflection", {}, "prompt"),
                ("gallery", {"max_upload_mb": -1}, "max_upload_mb"), ("bad", {}, "type"),
            ]],
        ]:
            with self.subTest(field=field, overrides=overrides):
                manifest = self.manifest | overrides if field == "manifest" else self.manifest
                if field == "lesson":
                    manifest = manifest | {"lessons": [self.lesson | overrides]}
                self.write(manifest, self.fm | overrides if field == "fm" else self.fm)
                with self.assertRaisesRegex(CoursepackImportError, diagnostic):
                    _load_manifest("studio")

    def test_links_may_reference_parent_assets_but_manifest_files_must_be_direct(self):
        asset = self.pack / "diagram.png"
        asset.write_bytes(b"diagram")
        self.write(body="![Diagram](../diagram.png)")
        self.assertEqual(_load_manifest("studio"), self.manifest)
        alias = self.pack / "lessons" / "alias.md"
        alias.symlink_to(self.path.name)
        self.write(self.manifest | {"lessons": [self.lesson | {"file": "lessons/alias.md"}]})
        with self.assertRaisesRegex(CoursepackImportError, "unsafe|linked"):
            _load_manifest("studio")

    def test_missing_malformed_and_duplicate_documents(self):
        self.write()
        for raw, diagnostic in [("plain body", "front matter"), ("---\n{}", "front matter"),
                                ("---\n[]\n---\nbody", "mapping"), ("---\n[:\n---\nbody", "YAML"),
                                ("---\nslug: one\nslug: two\n---\nbody", "duplicate")]:
            with self.subTest(raw=raw):
                self.path.write_text(raw)
                with self.assertRaisesRegex(CoursepackImportError, diagnostic):
                    _load_manifest("studio")
        (self.pack / "course.yaml").unlink()
        with self.assertRaisesRegex(CoursepackImportError, "course.yaml"):
            _load_manifest("studio")

    def test_staging_name_independent_and_real_packs(self):
        from hub.services.coursepack_validation import validate_coursepack

        self.write()
        staged = self.pack.rename(self.pack.with_name("staged"))
        manifest, warnings = validate_coursepack(staged, "studio")
        self.assertEqual(manifest, self.manifest)
        self.assertTrue(any("ui_level" in message for message in warnings))
        service = Path(__file__).resolve().parents[2]
        for root in (service / "content/courses", service.parents[1] / "demo_coursepack"):
            for pack in sorted(root.glob("*/course.yaml")):
                with self.subTest(course=pack.parent.name):
                    manifest, _ = validate_coursepack(pack.parent, pack.parent.name)
                    self.assertEqual(manifest["slug"], pack.parent.name)
