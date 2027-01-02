from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection, IntegrityError, transaction
from django.test import TransactionTestCase

from hub.models import Class, LessonAsset
from hub.services.coursepack_import import CoursepackImportError, import_coursepack_zip


class PublicationTests(TransactionTestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.enterContext(self.settings(CONTENT_ROOT=self.root, MEDIA_ROOT=self.root / 'media'))
        self.live = self.root / 'courses' / 'publication'

    def load(self, body='hello', **opts):
        buf = BytesIO()
        with ZipFile(buf, 'w') as archive:
            archive.writestr('course.yaml', 'slug: publication\ntitle: Publication\nlessons:\n- {session: 1, slug: s01-test, title: Test, file: lessons/test.md}\n')
            archive.writestr('lessons/test.md', '---\ncourse: publication\nsession: 1\ntitle: Test\nslug: s01-test\nsupport_images: [picture.png]\n---\n' + body)
            archive.writestr('picture.png', b'picture')
        return import_coursepack_zip(source_upload=SimpleUploadedFile('pack.zip', buf.getvalue()), **opts)

    def test_rejected_class_has_no_publication(self):
        with self.assertRaises(CoursepackImportError):
            self.load(class_code='UNKNOWN')
        self.assertFalse(self.live.exists())

    def test_failed_commit_cleans_owned_files(self):
        with patch.object(connection, 'commit', side_effect=IntegrityError('commit failed')):
            with self.assertRaises((CoursepackImportError, IntegrityError)):
                self.load()
        self.assertFalse(self.live.exists())
        self.assertFalse(Class.objects.exists())
        self.assertFalse(any(p.is_file() for p in (self.root/'media').rglob('*')))

    def test_lost_commit_response_preserves_committed_files(self):
        commit = connection.commit

        def commit_then_disconnect():
            commit()
            raise IntegrityError('lost commit response')

        with patch.object(connection, 'commit', side_effect=commit_then_disconnect), self.assertRaises(CoursepackImportError):
            self.load()
        self.assertTrue(Class.objects.exists())
        self.assertTrue(self.live.exists())
        self.assertTrue(Path(LessonAsset.objects.get().file.path).is_file())

    def test_publish_rename_failure_rolls_back_rows_and_media(self):
        with patch.object(Path, 'rename', side_effect=OSError('rename failed')), self.assertRaisesRegex(CoursepackImportError, 'rename failed'):
            self.load()
        self.assertFalse(Class.objects.exists())
        self.assertFalse(self.live.exists())
        self.assertFalse(any(p.is_file() for p in (self.root/'media').rglob('*')))

    def test_validation_failure_cleans_stage(self):
        with patch('hub.services.coursepack_validation.validate_coursepack', side_effect=ValueError('invalid lesson')), self.assertRaisesRegex(CoursepackImportError, 'invalid lesson'):
            self.load()
        self.assertFalse(Class.objects.exists())
        self.assertEqual(list(self.live.parent.iterdir()), [])

    def test_reuse_preserves_shared_file(self):
        first = self.load()
        asset = LessonAsset.objects.get()
        again = self.load(class_name='Other class', overwrite_content=True)
        self.assertEqual((first.created_assets, again.created_assets), (1, 0))
        self.assertEqual(LessonAsset.objects.get().file.name, asset.file.name)
        with self.assertRaises(CoursepackImportError):
            self.load('changed', overwrite_content=True)
        self.assertTrue((self.live/'lessons/test.md').read_text().endswith('hello'))

    def test_interrupted_stage_is_not_a_course_and_retry_publishes(self):
        import subprocess
        import sys
        from hub.services.syllabus_exports import list_syllabus_courses
        from hub.views.content_catalog import iter_course_lesson_options

        # Exit without context-manager cleanup, as on process death before rename.
        probe = """import os, sys
from pathlib import Path
from hub.services.coursepack_publication import staging_root
with staging_root(Path(sys.argv[1])) as stage:
    candidate = stage / 'publication'
    candidate.mkdir()
    (candidate / 'course.yaml').write_text('slug: publication')
    os._exit(17)
"""
        proc = subprocess.run([sys.executable, "-c", probe, str(self.live.parent)], cwd=Path(__file__).resolve().parents[2])
        self.assertEqual(proc.returncode, 17)
        self.assertEqual(len(list(self.live.parent.glob('.stage-*/publication/course.yaml'))), 1)
        self.assertEqual(list_syllabus_courses(), [])
        self.assertEqual(iter_course_lesson_options(), [])
        self.assertFalse(Class.objects.exists())
        self.load()
        self.assertEqual([row['slug'] for row in list_syllabus_courses()], ['publication'])

    def test_outer_transaction_rejected(self):
        with transaction.atomic(), self.assertRaises((CoursepackImportError, RuntimeError)):
            self.load()
        self.assertFalse(self.live.exists())
