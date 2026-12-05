import os
import shutil
import sqlite3
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from ...lib import cache as cache_module
from ...lib.cache import Paragraph, TranslationCache


LEGACY_CACHE_DIRNAME = 'com.bookfere.Calibre.EbookTranslator'


def cache_row(identity, md5, translation=None, engine_name=None,
              target_lang=None):
    return (
        identity,
        md5,
        '<p>Original %s</p>' % identity,
        'Original %s' % identity,
        0,
        None,
        'chapter.xhtml',
        translation,
        engine_name,
        target_lang,
    )


def create_cache_database(path, rows=(), info=()):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    connection = sqlite3.connect(path)
    try:
        connection.execute(
            'CREATE TABLE cache('
            'id UNIQUE, md5 UNIQUE, raw, original, ignored, '
            'attributes DEFAULT NULL, page DEFAULT NULL, '
            'translation DEFAULT NULL, engine_name DEFAULT NULL, '
            'target_lang DEFAULT NULL)')
        connection.execute('CREATE TABLE info(key UNIQUE, value)')
        connection.executemany(
            'INSERT INTO cache VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
            rows)
        connection.executemany('INSERT INTO info VALUES (?, ?)', info)
        connection.commit()
    finally:
        connection.close()


def read_cache_database(path):
    connection = sqlite3.connect(path)
    try:
        rows = connection.execute(
            'SELECT * FROM cache ORDER BY id').fetchall()
        info = connection.execute(
            'SELECT * FROM info ORDER BY key').fetchall()
        return rows, info
    finally:
        connection.close()


def read_file_bytes(path):
    with open(path, 'rb') as stream:
        return stream.read()


def create_cache_database_with_constraints(
        path, id_declaration='id UNIQUE', md5_declaration='md5 UNIQUE',
        info_key_declaration='key UNIQUE', cache_constraint=None,
        info_constraint=None, indexes=()):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    cache_parts = [
        id_declaration,
        md5_declaration,
        'raw',
        'original',
        'ignored',
        'attributes DEFAULT NULL',
        'page DEFAULT NULL',
        'translation DEFAULT NULL',
        'engine_name DEFAULT NULL',
        'target_lang DEFAULT NULL',
    ]
    if cache_constraint:
        cache_parts.append(cache_constraint)
    info_parts = [info_key_declaration, 'value']
    if info_constraint:
        info_parts.append(info_constraint)
    connection = sqlite3.connect(path)
    try:
        connection.execute(
            'CREATE TABLE cache(%s)' % ', '.join(cache_parts))
        connection.execute(
            'CREATE TABLE info(%s)' % ', '.join(info_parts))
        for statement in indexes:
            connection.execute(statement)
        connection.commit()
    finally:
        connection.close()


class TestParagraph(unittest.TestCase):
    def setUp(self):
        self.paragraph = Paragraph(
            1, 'TEST', 'a\n\nb\n\nc', 'a\n\nb\n\nc\n\n',
            translation='A\n\nB\n\nC', attributes='{"class": "test"}')

    def test_created_paragraph(self):
        self.assertIsInstance(self.paragraph, Paragraph)
        self.assertFalse(self.paragraph.is_cache)
        self.assertIsNone(self.paragraph.error)
        self.assertTrue(self.paragraph.aligned)

    def test_get_attributes(self):
        self.assertEqual({'class': 'test'}, self.paragraph.get_attributes())

    def test_check_translation(self):
        self.assertTrue(self.paragraph.is_alignment('\n\n'))

        self.paragraph.original = 'a\n\nb\n\nc'
        self.paragraph.translation = 'A\n\nB\nC\n\n'
        self.assertFalse(self.paragraph.is_alignment('\n\n'))

    def test_is_alignment(self):
        # Test with empty translation.
        self.paragraph.translation = None
        self.assertTrue(self.paragraph.is_alignment('\n\n'))

        self.paragraph.translation = ''
        self.assertTrue(self.paragraph.is_alignment('\n\n'))

        self.paragraph.translation = '   '
        self.assertTrue(self.paragraph.is_alignment('\n\n'))

        self.paragraph.original = 'a\n\nb\n\nc'
        self.paragraph.translation = 'A\n\nB\n\nC'
        self.assertTrue(self.paragraph.is_alignment('\n\n'))

        # Alignment determination ignores line breaks at the start and end.
        self.paragraph.translation = '\n\nA\n\nB\n\nC\n\n'
        self.assertTrue(self.paragraph.is_alignment('\n\n'))

        self.paragraph.original = 'a\n\nb'
        self.paragraph.translation = 'A\n\nB\n\nC'
        self.assertFalse(self.paragraph.is_alignment('\n\n'))

        self.paragraph.original = 'a\n\nb\n\nc'
        self.paragraph.translation = 'A\n\nB'
        self.assertFalse(self.paragraph.is_alignment('\n\n'))

    def test_do_alignment(self):
        # Test with empty translation
        self.paragraph.translation = None
        self.paragraph.do_aligment('\n\n')
        self.assertIsNone(self.paragraph.translation)

        self.paragraph.translation = ''
        self.paragraph.do_aligment('\n\n')
        self.assertEqual('', self.paragraph.translation)

        self.paragraph.translation = '   '
        self.paragraph.do_aligment('\n\n')
        self.assertEqual('   ', self.paragraph.translation)

        # Test with no alignment needed.
        self.paragraph.original = 'a\n\nb\n\nc'
        self.paragraph.translation = 'A\n\nB\n\nC'
        self.paragraph.do_aligment('\n')
        self.assertEqual('A\n\nB\n\nC', self.paragraph.translation)

        self.paragraph.translation = 'A\n\nB\nC'
        self.paragraph.do_aligment('\n\n')
        self.assertEqual('A\n\nB\n\nC', self.paragraph.translation)


class TestTranslationCacheRecovery(unittest.TestCase):
    def setUp(self):
        self.temp_dir = TemporaryDirectory()
        self.original_paths = (
            TranslationCache.dir_path,
            TranslationCache.cache_path,
            TranslationCache.temp_path,
        )
        TranslationCache.dir_path = self.temp_dir.name
        TranslationCache.cache_path = os.path.join(
            self.temp_dir.name, 'cache')
        TranslationCache.temp_path = os.path.join(
            self.temp_dir.name, 'temp')

    def tearDown(self):
        (
            TranslationCache.dir_path,
            TranslationCache.cache_path,
            TranslationCache.temp_path,
        ) = self.original_paths
        self.temp_dir.cleanup()

    def test_reopens_small_cache_with_completed_translation(self):
        cache = TranslationCache('small-book')
        cache.save([(
            1, 'paragraph-md5', '<p>Hello</p>', 'Hello', False, None,
            'chapter.xhtml')])
        paragraph = cache.paragraph(1)
        paragraph.translation = '你好'
        paragraph.engine_name = 'Primary'
        paragraph.target_lang = 'Chinese'
        cache.update_paragraph(paragraph)
        cache_path = cache.file_path
        cache.close()

        self.assertLess(os.path.getsize(cache_path), 50000)
        reopened = TranslationCache('small-book')
        try:
            self.assertFalse(reopened.is_fresh())
            self.assertEqual('你好', reopened.paragraph(1).translation)
        finally:
            reopened.close()

    def test_update_paragraph_recovers_after_cache_directory_deleted(self):
        cache = TranslationCache('moved-book')
        try:
            cache.save([
                (1, 'paragraph-md5-1', '<p>Hello</p>', 'Hello', False, None,
                 'chapter.xhtml'),
                (2, 'paragraph-md5-2', '<p>World</p>', 'World', False, None,
                 'chapter.xhtml'),
            ])
            paragraph_1 = cache.paragraph(1)
            paragraph_1.translation = '你好'
            paragraph_1.engine_name = 'Primary'
            paragraph_1.target_lang = 'Chinese'
            cache.update_paragraph(paragraph_1)

            shutil.rmtree(self.temp_dir.name)

            paragraph_2 = cache.paragraph(2)
            paragraph_2.translation = '世界'
            paragraph_2.engine_name = 'Primary'
            paragraph_2.target_lang = 'Chinese'
            cache.update_paragraph(paragraph_2)

            self.assertTrue(os.path.exists(cache.file_path))
        finally:
            cache.close()

        reopened = TranslationCache('moved-book')
        try:
            self.assertEqual('你好', reopened.paragraph(1).translation)
            self.assertEqual('世界', reopened.paragraph(2).translation)
        finally:
            reopened.close()

    def test_set_info_recovers_after_cache_file_renamed(self):
        cache = TranslationCache('renamed-book')
        try:
            os.rename(cache.file_path, cache.file_path + '.old')
            cache.set_info('title', 'x')
            self.assertTrue(os.path.exists(cache.file_path))
            self.assertEqual('x', cache.get_info('title'))
        finally:
            cache.close()

    def test_readonly_error_not_from_move_is_raised(self):
        cache = TranslationCache('readonly-book')
        real_connection = cache.connection
        try:
            mock_connection = Mock()
            mock_connection.execute.side_effect = sqlite3.OperationalError(
                'attempt to write a readonly database')
            cache.connection = mock_connection
            with self.assertRaises(sqlite3.OperationalError):
                cache.update_paragraph(Paragraph(
                    1, 'md5', '<p>Hello</p>', 'Hello',
                    translation='你好', engine_name='Primary',
                    target_lang='Chinese'))
        finally:
            cache.connection = real_connection
            cache.close()


class TestTranslationCacheQuality(unittest.TestCase):
    def setUp(self):
        self.temp_dir = TemporaryDirectory()
        self.original_paths = (
            TranslationCache.dir_path,
            TranslationCache.cache_path,
            TranslationCache.temp_path,
        )
        TranslationCache.dir_path = self.temp_dir.name
        TranslationCache.cache_path = os.path.join(self.temp_dir.name, 'cache')
        TranslationCache.temp_path = os.path.join(self.temp_dir.name, 'temp')

    def tearDown(self):
        (
            TranslationCache.dir_path,
            TranslationCache.cache_path,
            TranslationCache.temp_path,
        ) = self.original_paths
        self.temp_dir.cleanup()

    def test_opening_legacy_cache_adds_quality_schema_without_row_changes(self):
        cache_path = os.path.join(TranslationCache.cache_path, 'legacy.db')
        row = cache_row(1, 'legacy-md5', 'Existing translation')
        create_cache_database(cache_path, [row], [('title', 'Legacy book')])

        cache = TranslationCache('legacy')
        try:
            tables = {
                item[0] for item in cache.connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'")}
            version = cache.connection.execute('PRAGMA user_version').fetchone()[0]
            rows, info = read_cache_database(cache_path)
        finally:
            cache.close()

        self.assertIn('quality', tables)
        self.assertEqual(1, version)
        self.assertEqual([row], rows)
        self.assertEqual([('title', 'Legacy book')], info)

    def test_schema_version_without_quality_table_is_repaired(self):
        cache_path = os.path.join(TranslationCache.cache_path, 'incomplete.db')
        create_cache_database(cache_path)
        connection = sqlite3.connect(cache_path)
        try:
            connection.execute('PRAGMA user_version=1')
            connection.commit()
        finally:
            connection.close()

        cache = TranslationCache('incomplete')
        try:
            tables = {
                item[0] for item in cache.connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'")}
        finally:
            cache.close()

        self.assertIn('quality', tables)

    def test_quality_round_trips_and_delete_removes_quality_record(self):
        cache = TranslationCache('quality')
        try:
            cache.save([(
                1, 'paragraph-md5', '<p>Hello</p>', 'Hello', False, None,
                'chapter.xhtml')])
            cache.set_quality(
                1, ['url_mismatch'], {'url_mismatch': {'expected': 1}},
                'needs_review')
            paragraph = cache.paragraph(1)
            self.assertEqual(['url_mismatch'], paragraph.quality_flags)
            self.assertEqual('needs_review', paragraph.review_state)
            cache.delete([1])
            self.assertIsNone(cache.get_quality(1))
        finally:
            cache.close()

    def test_cache_read_strips_translation_markers(self):
        cache = TranslationCache('marker-cache')
        try:
            cache.save([(
                1, 'paragraph-md5', '<p>Hello</p>', 'Hello', False, None,
                'chapter.xhtml')])
            cache.update_paragraph(Paragraph(
                1, 'paragraph-md5', '<p>Hello</p>', 'Hello', translation=
                '[[[TRANSLATION]]]译文'))

            paragraph = cache.paragraph(1)

            self.assertEqual('译文', paragraph.translation)
        finally:
            cache.close()

    def test_update_paragraph_commits_translation_and_quality_together(self):
        cache = TranslationCache('atomic-quality')
        try:
            cache.save([(
                1, 'paragraph-md5', '<p>Hello</p>', 'Hello', False, None,
                'chapter.xhtml')])
            paragraph = cache.paragraph(1)
            paragraph.translation = '你好'
            paragraph.engine_name = 'Test engine'
            paragraph.target_lang = 'Chinese'
            paragraph.quality_flags = ['unchanged_output']
            paragraph.quality_details = {'repaired': False}
            paragraph.review_state = 'needs_review'

            cache.update_paragraph(paragraph)
            restored = cache.paragraph(1)

            self.assertEqual('你好', restored.translation)
            self.assertEqual(['unchanged_output'], restored.quality_flags)
            self.assertEqual('needs_review', restored.review_state)
        finally:
            cache.close()

    def test_matching_legacy_translation_is_imported_and_marked_for_review(self):
        legacy_path = os.path.join(TranslationCache.cache_path, 'legacy.db')
        legacy_row = cache_row(
            1, 'shared-md5', 'Legacy translation', 'Legacy engine', 'Chinese')
        create_cache_database(legacy_path, [legacy_row])
        before = read_file_bytes(legacy_path)

        cache = TranslationCache('current')
        try:
            cache.save([(
                2, 'shared-md5', '<p>Original 1</p>', 'Original 1', False,
                None, 'chapter.xhtml')])
            self.assertEqual(1, cache.import_matching_translations('legacy'))
            paragraph = cache.paragraph(2)
            self.assertEqual('Legacy translation', paragraph.translation)
            self.assertEqual('Legacy engine', paragraph.engine_name)
            self.assertEqual('needs_review', paragraph.review_state)
            self.assertIn('legacy_profile_unknown', paragraph.quality_flags)
        finally:
            cache.close()

        self.assertEqual(before, read_file_bytes(legacy_path))

    def test_legacy_translation_with_different_original_is_not_imported(self):
        legacy_path = os.path.join(TranslationCache.cache_path, 'legacy.db')
        legacy_row = list(cache_row(1, 'shared-md5', 'Legacy translation'))
        legacy_row[3] = 'Different original'
        create_cache_database(legacy_path, [tuple(legacy_row)])

        cache = TranslationCache('current')
        try:
            cache.save([(
                2, 'shared-md5', '<p>Original 1</p>', 'Original 1', False,
                None, 'chapter.xhtml')])
            self.assertEqual(0, cache.import_matching_translations('legacy'))
            self.assertIsNone(cache.paragraph(2).translation)
        finally:
            cache.close()


class TestCacheStorage(unittest.TestCase):
    def test_default_path_uses_calibre_cache_directory(self):
        with TemporaryDirectory() as calibre_cache_dir:
            expected = os.path.join(
                calibre_cache_dir, 'plugins', 'ebook-translator')
            with patch(
                    'calibre.constants.cache_dir',
                    return_value=calibre_cache_dir):
                actual = cache_module.default_cache_path()

            self.assertEqual(expected, actual)
            self.assertTrue(os.path.isdir(actual))

    def test_configured_non_legacy_path_remains_selected_and_unmoved(self):
        with TemporaryDirectory() as configured_path:
            marker = os.path.join(configured_path, 'keep-me')
            with open(marker, 'w', encoding='utf-8') as stream:
                stream.write('custom cache')
            config = Mock()
            config.get.side_effect = {
                'cache_path': configured_path,
                'cache_migration_version': 0,
            }.get

            with patch.object(
                    cache_module, 'get_config', return_value=config), \
                    patch.object(cache_module, 'default_cache_path') \
                    as default_path, \
                    patch.object(
                        cache_module, 'migrate_legacy_caches', create=True) \
                    as migrate:
                selected = cache_module.custom_cache_path()

            self.assertEqual(configured_path, selected)
            self.assertTrue(os.path.exists(marker))
            default_path.assert_not_called()
            migrate.assert_not_called()

    def test_legacy_temp_roots_are_discovered_without_duplicates(self):
        self.assertTrue(hasattr(cache_module, 'discover_legacy_cache_roots'))
        with TemporaryDirectory() as temp_dir:
            legacy_root = os.path.join(temp_dir, LEGACY_CACHE_DIRNAME)
            os.makedirs(legacy_root)

            with patch.object(
                    cache_module.tempfile, 'gettempdir',
                    return_value=temp_dir):
                roots = cache_module.discover_legacy_cache_roots(legacy_root)

            self.assertEqual([legacy_root], roots)

    def test_legacy_root_lstat_failure_retries_then_migrates(self):
        with TemporaryDirectory() as temp_dir:
            temp_root = os.path.join(temp_dir, 'actual-temp')
            legacy_root = os.path.join(temp_root, LEGACY_CACHE_DIRNAME)
            stable_root = os.path.join(temp_dir, 'stable')
            source = os.path.join(legacy_root, 'cache', 'book.db')
            destination = os.path.join(stable_root, 'cache', 'book.db')
            create_cache_database(
                source, [cache_row(1, 'legacy-md5', 'Legacy translation')])
            source_before = read_file_bytes(source)
            values = {
                'cache_path': None,
                'cache_migration_version': 0,
            }
            config = Mock()
            config.get.side_effect = values.get
            config.save.side_effect = lambda **kwargs: values.update(kwargs)
            original_lstat = os.lstat
            failed = [False]

            def fail_legacy_root_once(path):
                if (os.path.normpath(path) == os.path.normpath(legacy_root)
                        and not failed[0]):
                    failed[0] = True
                    raise PermissionError(13, 'permission denied', path)
                return original_lstat(path)

            with patch.object(
                    cache_module.tempfile, 'gettempdir',
                    return_value=temp_root), \
                    patch.object(
                        cache_module, 'get_config', return_value=config), \
                    patch.object(
                        cache_module, 'default_cache_path',
                        return_value=stable_root), \
                    patch.object(
                        cache_module.os, 'lstat',
                        side_effect=fail_legacy_root_once):
                first = cache_module.custom_cache_path()
                first_values = dict(values)
                destination_after_first = os.path.exists(destination)
                second = cache_module.custom_cache_path()
                third = cache_module.custom_cache_path()

            self.assertTrue(failed[0])
            self.assertEqual(0, first_values['cache_migration_version'])
            self.assertIsNone(first_values['cache_path'])
            self.assertFalse(destination_after_first)
            self.assertEqual(stable_root, first)
            self.assertEqual(stable_root, second)
            self.assertEqual(stable_root, third)
            self.assertEqual(1, values['cache_migration_version'])
            self.assertEqual(stable_root, values['cache_path'])
            config.save.assert_called_once_with(
                cache_path=stable_root, cache_migration_version=1)
            self.assertTrue(os.path.exists(destination))
            self.assertEqual(source_before, read_file_bytes(source))

    def test_absent_legacy_root_completes_migration(self):
        with TemporaryDirectory() as temp_dir:
            temp_root = os.path.join(temp_dir, 'actual-temp')
            stable_root = os.path.join(temp_dir, 'stable')
            os.makedirs(temp_root)
            values = {
                'cache_path': None,
                'cache_migration_version': 0,
            }
            config = Mock()
            config.get.side_effect = values.get
            config.save.side_effect = lambda **kwargs: values.update(kwargs)

            with patch.object(
                    cache_module.tempfile, 'gettempdir',
                    return_value=temp_root), \
                    patch.object(
                        cache_module, 'get_config', return_value=config), \
                    patch.object(
                        cache_module, 'default_cache_path',
                        return_value=stable_root):
                selected = cache_module.custom_cache_path()

            self.assertEqual(stable_root, selected)
            self.assertEqual(1, values['cache_migration_version'])
            self.assertEqual(stable_root, values['cache_path'])
            config.save.assert_called_once_with(
                cache_path=stable_root, cache_migration_version=1)

    def test_arbitrary_same_basename_path_remains_custom(self):
        with TemporaryDirectory() as temp_dir:
            temp_root = os.path.join(temp_dir, 'actual-temp')
            configured_path = os.path.join(
                temp_dir, 'custom', LEGACY_CACHE_DIRNAME)
            os.makedirs(temp_root)
            os.makedirs(configured_path)
            marker = os.path.join(configured_path, 'keep-me')
            with open(marker, 'w', encoding='utf-8') as stream:
                stream.write('custom cache')
            config = Mock()
            config.get.side_effect = {
                'cache_path': configured_path,
                'cache_migration_version': 0,
            }.get

            with patch.object(
                    cache_module.tempfile, 'gettempdir',
                    return_value=temp_root), \
                    patch.object(
                        cache_module, 'get_config', return_value=config), \
                    patch.object(cache_module, 'default_cache_path') \
                    as default_path, \
                    patch.object(cache_module, 'migrate_legacy_caches') \
                    as migrate:
                selected = cache_module.custom_cache_path()

            self.assertEqual(configured_path, selected)
            self.assertTrue(os.path.exists(marker))
            default_path.assert_not_called()
            migrate.assert_not_called()

    def test_symlink_at_legacy_path_remains_custom_and_is_not_discovered(self):
        with TemporaryDirectory() as temp_dir:
            temp_root = os.path.join(temp_dir, 'actual-temp')
            target = os.path.join(temp_dir, 'custom-target')
            configured_path = os.path.join(temp_root, LEGACY_CACHE_DIRNAME)
            os.makedirs(temp_root)
            os.makedirs(target)
            marker = os.path.join(target, 'keep-me')
            with open(marker, 'w', encoding='utf-8') as stream:
                stream.write('custom cache')
            os.symlink(target, configured_path)
            config = Mock()
            config.get.side_effect = {
                'cache_path': configured_path,
                'cache_migration_version': 0,
            }.get

            with patch.object(
                    cache_module.tempfile, 'gettempdir',
                    return_value=temp_root), \
                    patch.object(
                        cache_module, 'get_config', return_value=config), \
                    patch.object(cache_module, 'default_cache_path') \
                    as default_path, \
                    patch.object(cache_module, 'migrate_legacy_caches') \
                    as migrate:
                roots = cache_module.discover_legacy_cache_roots(
                    configured_path)
                selected = cache_module.custom_cache_path()

            self.assertEqual([], roots)
            self.assertEqual(configured_path, selected)
            self.assertTrue(os.path.islink(configured_path))
            self.assertTrue(os.path.exists(marker))
            default_path.assert_not_called()
            migrate.assert_not_called()

    def test_legacy_migration_runs_once_and_records_its_version(self):
        self.assertTrue(hasattr(cache_module, 'migrate_legacy_caches'))
        with TemporaryDirectory() as temp_dir:
            temp_root = os.path.join(temp_dir, 'actual-temp')
            legacy_root = os.path.join(temp_root, LEGACY_CACHE_DIRNAME)
            stable_root = os.path.join(temp_dir, 'stable')
            os.makedirs(legacy_root)
            os.makedirs(stable_root)
            values = {
                'cache_path': legacy_root,
                'cache_migration_version': 0,
            }
            config = Mock()
            config.get.side_effect = values.get
            config.save.side_effect = lambda **kwargs: values.update(kwargs)

            with patch.object(
                    cache_module.tempfile, 'gettempdir',
                    return_value=temp_root), \
                    patch.object(
                        cache_module, 'get_config', return_value=config), \
                    patch.object(
                        cache_module, 'default_cache_path',
                        return_value=stable_root), \
                    patch.object(
                        cache_module, 'migrate_legacy_caches',
                        return_value=True) as migrate:
                first = cache_module.custom_cache_path()
                second = cache_module.custom_cache_path()

            self.assertEqual(stable_root, first)
            self.assertEqual(stable_root, second)
            migrate.assert_called_once_with(stable_root)
            config.save.assert_called_once_with(
                cache_path=stable_root, cache_migration_version=1)

    def test_operational_failure_retries_before_recording_version(self):
        with TemporaryDirectory() as temp_dir:
            temp_root = os.path.join(temp_dir, 'actual-temp')
            legacy_root = os.path.join(temp_root, LEGACY_CACHE_DIRNAME)
            stable_root = os.path.join(temp_dir, 'stable')
            source = os.path.join(legacy_root, 'cache', 'book.db')
            destination = os.path.join(stable_root, 'cache', 'book.db')
            create_cache_database(
                source, [cache_row(1, 'legacy-md5', 'Legacy translation')])
            source_before = read_file_bytes(source)
            values = {
                'cache_path': legacy_root,
                'cache_migration_version': 0,
            }
            config = Mock()
            config.get.side_effect = values.get
            config.save.side_effect = lambda **kwargs: values.update(kwargs)
            copy_database = cache_module._copy_cache_database_atomically
            copy_attempts = [0]

            def fail_first_copy(source_path, destination_path):
                copy_attempts[0] += 1
                if copy_attempts[0] == 1:
                    return False
                return copy_database(source_path, destination_path)

            with patch.object(
                    cache_module.tempfile, 'gettempdir',
                    return_value=temp_root), \
                    patch.object(
                        cache_module, 'get_config', return_value=config), \
                    patch.object(
                        cache_module, 'default_cache_path',
                        return_value=stable_root), \
                    patch.object(
                        cache_module, '_copy_cache_database_atomically',
                        side_effect=fail_first_copy):
                first = cache_module.custom_cache_path()
                self.assertEqual(0, values['cache_migration_version'])
                self.assertEqual(legacy_root, values['cache_path'])
                self.assertFalse(os.path.exists(destination))
                second = cache_module.custom_cache_path()
                third = cache_module.custom_cache_path()

            self.assertEqual(stable_root, first)
            self.assertEqual(stable_root, second)
            self.assertEqual(stable_root, third)
            self.assertEqual(1, values['cache_migration_version'])
            self.assertEqual(stable_root, values['cache_path'])
            config.save.assert_called_once_with(
                cache_path=stable_root, cache_migration_version=1)
            self.assertEqual(source_before, read_file_bytes(source))
            self.assertEqual(2, copy_attempts[0])
            self.assertTrue(os.path.exists(destination))

    def test_locked_database_retries_then_migrates_with_invalid_controls(self):
        with TemporaryDirectory() as temp_dir:
            temp_root = os.path.join(temp_dir, 'actual-temp')
            legacy_root = os.path.join(temp_root, LEGACY_CACHE_DIRNAME)
            stable_root = os.path.join(temp_dir, 'stable')
            source = os.path.join(legacy_root, 'cache', 'book.db')
            corrupt = os.path.join(legacy_root, 'cache', 'corrupt.db')
            wrong_schema = os.path.join(
                legacy_root, 'cache', 'wrong-schema.db')
            destination = os.path.join(stable_root, 'cache', 'book.db')
            create_cache_database(
                source, [cache_row(1, 'legacy-md5', 'Legacy translation')])
            with open(corrupt, 'wb') as stream:
                stream.write(b'not a sqlite database')
            create_cache_database_with_constraints(
                wrong_schema,
                id_declaration='id',
                md5_declaration='md5',
                info_key_declaration='key')
            source_bytes = {
                path: read_file_bytes(path)
                for path in (source, corrupt, wrong_schema)
            }
            values = {
                'cache_path': legacy_root,
                'cache_migration_version': 0,
            }
            config = Mock()
            config.get.side_effect = values.get
            config.save.side_effect = lambda **kwargs: values.update(kwargs)

            lock = sqlite3.connect(source)
            lock.execute('PRAGMA locking_mode=EXCLUSIVE')
            lock.execute('BEGIN EXCLUSIVE')

            def short_timeout_read_only(path):
                uri = cache_module.Path(path).absolute().as_uri() + '?mode=ro'
                return sqlite3.connect(
                    uri, uri=True, timeout=0.01)

            with patch.object(
                    cache_module.tempfile, 'gettempdir',
                    return_value=temp_root), \
                    patch.object(
                        cache_module, 'get_config', return_value=config), \
                    patch.object(
                        cache_module, 'default_cache_path',
                        return_value=stable_root), \
                    patch.object(
                        cache_module, '_read_only_cache_database',
                        side_effect=short_timeout_read_only):
                try:
                    locked_status = cache_module._cache_database_status(source)
                    first = cache_module.custom_cache_path()
                    first_values = dict(values)
                    destination_after_first = os.path.exists(destination)
                finally:
                    lock.rollback()
                    lock.close()
                second = cache_module.custom_cache_path()
                third = cache_module.custom_cache_path()

            self.assertEqual(
                cache_module.CACHE_DATABASE_ERROR, locked_status)
            self.assertEqual(0, first_values['cache_migration_version'])
            self.assertEqual(legacy_root, first_values['cache_path'])
            self.assertFalse(destination_after_first)
            self.assertEqual(stable_root, first)
            self.assertEqual(stable_root, second)
            self.assertEqual(stable_root, third)
            self.assertEqual(1, values['cache_migration_version'])
            self.assertEqual(stable_root, values['cache_path'])
            config.save.assert_called_once_with(
                cache_path=stable_root, cache_migration_version=1)
            self.assertTrue(os.path.exists(destination))
            self.assertFalse(os.path.exists(
                os.path.join(stable_root, 'cache', 'corrupt.db')))
            self.assertFalse(os.path.exists(
                os.path.join(stable_root, 'cache', 'wrong-schema.db')))
            for path, before in source_bytes.items():
                self.assertEqual(before, read_file_bytes(path))

    def test_no_code_sqlite_errors_skip_corrupt_and_retry_operational(self):
        class NoCodeDatabaseError(sqlite3.DatabaseError):
            pass

        class NoCodeOperationalError(sqlite3.OperationalError):
            pass

        with TemporaryDirectory() as temp_dir:
            temp_root = os.path.join(temp_dir, 'actual-temp')
            legacy_root = os.path.join(temp_root, LEGACY_CACHE_DIRNAME)
            stable_root = os.path.join(temp_dir, 'stable')
            source = os.path.join(legacy_root, 'cache', 'book.db')
            corrupt = os.path.join(legacy_root, 'cache', 'corrupt.db')
            destination = os.path.join(stable_root, 'cache', 'book.db')
            create_cache_database(
                source, [cache_row(1, 'legacy-md5', 'Legacy translation')])
            with open(corrupt, 'wb') as stream:
                stream.write(b'not a sqlite database')
            source_bytes = {
                path: read_file_bytes(path) for path in (source, corrupt)}
            values = {
                'cache_path': legacy_root,
                'cache_migration_version': 0,
            }
            config = Mock()
            config.get.side_effect = values.get
            config.save.side_effect = lambda **kwargs: values.update(kwargs)
            read_only = cache_module._read_only_cache_database
            operational_failed = [False]

            def no_code_read_only(path):
                if os.path.basename(path) == 'corrupt.db':
                    raise NoCodeDatabaseError('file is not a database')
                if not operational_failed[0]:
                    operational_failed[0] = True
                    raise NoCodeOperationalError('database is locked')
                return read_only(path)

            with patch.object(
                    cache_module.tempfile, 'gettempdir',
                    return_value=temp_root), \
                    patch.object(
                        cache_module, 'get_config', return_value=config), \
                    patch.object(
                        cache_module, 'default_cache_path',
                        return_value=stable_root), \
                    patch.object(
                        cache_module, '_read_only_cache_database',
                        side_effect=no_code_read_only):
                first = cache_module.custom_cache_path()
                first_values = dict(values)
                destination_after_first = os.path.exists(destination)
                second = cache_module.custom_cache_path()
                third = cache_module.custom_cache_path()

            self.assertTrue(operational_failed[0])
            self.assertEqual(0, first_values['cache_migration_version'])
            self.assertEqual(legacy_root, first_values['cache_path'])
            self.assertFalse(destination_after_first)
            self.assertEqual(stable_root, first)
            self.assertEqual(stable_root, second)
            self.assertEqual(stable_root, third)
            self.assertEqual(1, values['cache_migration_version'])
            self.assertEqual(stable_root, values['cache_path'])
            config.save.assert_called_once_with(
                cache_path=stable_root, cache_migration_version=1)
            self.assertTrue(os.path.exists(destination))
            self.assertFalse(os.path.exists(
                os.path.join(stable_root, 'cache', 'corrupt.db')))
            for path, before in source_bytes.items():
                self.assertEqual(before, read_file_bytes(path))

    def test_unreadable_cache_directory_retries_then_migrates(self):
        with TemporaryDirectory() as temp_dir:
            temp_root = os.path.join(temp_dir, 'actual-temp')
            legacy_root = os.path.join(temp_root, LEGACY_CACHE_DIRNAME)
            source_cache = os.path.join(legacy_root, 'cache')
            stable_root = os.path.join(temp_dir, 'stable')
            source = os.path.join(source_cache, 'book.db')
            destination = os.path.join(stable_root, 'cache', 'book.db')
            create_cache_database(
                source, [cache_row(1, 'legacy-md5', 'Legacy translation')])
            source_before = read_file_bytes(source)
            values = {
                'cache_path': legacy_root,
                'cache_migration_version': 0,
            }
            config = Mock()
            config.get.side_effect = values.get
            config.save.side_effect = lambda **kwargs: values.update(kwargs)

            with patch.object(
                    cache_module.tempfile, 'gettempdir',
                    return_value=temp_root), \
                    patch.object(
                        cache_module, 'get_config', return_value=config), \
                    patch.object(
                        cache_module, 'default_cache_path',
                        return_value=stable_root):
                os.chmod(source_cache, 0)
                try:
                    first = cache_module.custom_cache_path()
                    first_values = dict(values)
                    destination_after_first = os.path.exists(destination)
                finally:
                    os.chmod(source_cache, 0o700)
                second = cache_module.custom_cache_path()

            self.assertEqual(0, first_values['cache_migration_version'])
            self.assertEqual(legacy_root, first_values['cache_path'])
            self.assertFalse(destination_after_first)
            self.assertEqual(stable_root, first)
            self.assertEqual(stable_root, second)
            self.assertEqual(1, values['cache_migration_version'])
            config.save.assert_called_once_with(
                cache_path=stable_root, cache_migration_version=1)
            self.assertTrue(os.path.exists(destination))
            self.assertEqual(source_before, read_file_bytes(source))


class TestCacheDatabaseMigration(unittest.TestCase):
    def setUp(self):
        self.temp_dir = TemporaryDirectory()
        self.source_root = os.path.join(self.temp_dir.name, 'legacy')
        self.destination_root = os.path.join(self.temp_dir.name, 'stable')
        self.source_cache = os.path.join(self.source_root, 'cache')
        self.destination_cache = os.path.join(
            self.destination_root, 'cache')

    def tearDown(self):
        self.temp_dir.cleanup()

    def source_path(self, filename='book.db'):
        return os.path.join(self.source_cache, filename)

    def destination_path(self, filename='book.db'):
        return os.path.join(self.destination_cache, filename)

    def test_valid_source_database_copies_atomically_when_destination_absent(
            self):
        self.assertTrue(hasattr(cache_module, '_merge_cache_database'))
        source = self.source_path()
        destination = self.destination_path()
        create_cache_database(
            source,
            [cache_row(1, 'legacy-md5', 'Legacy translation',
                       'Legacy engine', 'Chinese')],
            [('title', 'Legacy book')])

        replace = os.replace
        with patch.object(cache_module.os, 'replace', wraps=replace) as mocked:
            migrated = cache_module._merge_cache_database(source, destination)

        self.assertTrue(migrated)
        self.assertEqual(
            read_cache_database(source), read_cache_database(destination))
        mocked.assert_called_once()
        staging, installed_destination = mocked.call_args.args
        self.assertEqual(destination, installed_destination)
        self.assertTrue(staging.startswith(destination + '.migrating.'))
        self.assertNotEqual(destination + '.migrating', staging)
        self.assertFalse(os.path.lexists(staging))

    def test_absent_destination_backup_includes_committed_wal_rows(self):
        source = self.source_path()
        destination = self.destination_path()
        create_cache_database(source)
        writer = sqlite3.connect(source)
        try:
            journal_mode = writer.execute(
                'PRAGMA journal_mode=WAL').fetchone()[0]
            self.assertEqual('wal', journal_mode.casefold())
            writer.execute(
                'INSERT INTO cache VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
                cache_row(1, 'wal-md5', 'Committed WAL translation',
                          'WAL engine', 'Chinese'))
            writer.execute(
                'INSERT INTO info VALUES (?, ?)', ('title', 'WAL book'))
            writer.commit()
            self.assertTrue(os.path.exists(source + '-wal'))

            migrated = cache_module._merge_cache_database(
                source, destination)

            self.assertTrue(migrated)
            rows, info = read_cache_database(destination)
            self.assertEqual(1, len(rows))
            self.assertEqual('Committed WAL translation', rows[0][7])
            self.assertEqual([('title', 'WAL book')], info)
        finally:
            writer.close()

    def test_stale_staging_symlink_is_preserved_without_blocking_copy(self):
        source = self.source_path()
        destination = self.destination_path()
        staging = destination + '.migrating'
        sentinel = os.path.join(self.temp_dir.name, 'sentinel')
        create_cache_database(
            source, [cache_row(1, 'legacy-md5', 'Legacy translation')])
        os.makedirs(self.destination_cache)
        with open(sentinel, 'wb') as stream:
            stream.write(b'sentinel bytes')
        source_before = read_file_bytes(source)
        sentinel_before = read_file_bytes(sentinel)
        os.symlink(sentinel, staging)

        migrated = cache_module._merge_cache_database(source, destination)

        self.assertIs(True, migrated)
        self.assertEqual(source_before, read_file_bytes(source))
        self.assertEqual(sentinel_before, read_file_bytes(sentinel))
        self.assertTrue(os.path.islink(staging))
        self.assertEqual(
            'Legacy translation', read_cache_database(destination)[0][0][7])

    def test_destination_symlink_is_rejected_without_touching_its_target(self):
        source = self.source_path()
        destination = self.destination_path()
        external = os.path.join(self.temp_dir.name, 'external.db')
        create_cache_database(
            source,
            [cache_row(1, 'shared-md5', 'Legacy translation',
                       'Legacy engine', 'Chinese')])
        create_cache_database(
            external,
            [cache_row(1, 'shared-md5', None, 'External engine', 'Japanese')])
        os.makedirs(self.destination_cache)
        source_before = read_file_bytes(source)
        external_before = read_file_bytes(external)
        os.symlink(external, destination)

        migrated = cache_module._merge_cache_database(source, destination)

        self.assertIs(False, migrated)
        self.assertEqual(source_before, read_file_bytes(source))
        self.assertEqual(external_before, read_file_bytes(external))
        self.assertTrue(os.path.islink(destination))

    def test_stale_regular_staging_file_is_preserved_without_blocking_copy(self):
        source = self.source_path()
        destination = self.destination_path()
        staging = destination + '.migrating'
        create_cache_database(
            source, [cache_row(1, 'legacy-md5', 'Legacy translation')])
        os.makedirs(self.destination_cache)
        with open(staging, 'wb') as stream:
            stream.write(b'stale staging bytes')
        source_before = read_file_bytes(source)
        staging_before = read_file_bytes(staging)

        migrated = cache_module._merge_cache_database(source, destination)

        self.assertIs(True, migrated)
        self.assertEqual(source_before, read_file_bytes(source))
        self.assertEqual(staging_before, read_file_bytes(staging))
        self.assertEqual(
            'Legacy translation', read_cache_database(destination)[0][0][7])

    def test_stale_staging_directory_is_preserved_without_recursive_changes(
            self):
        source = self.source_path()
        destination = self.destination_path()
        staging = destination + '.migrating'
        create_cache_database(
            source, [cache_row(1, 'legacy-md5', 'Legacy translation')])
        os.makedirs(staging)
        source_before = read_file_bytes(source)

        migrated = cache_module._merge_cache_database(source, destination)

        self.assertIs(True, migrated)
        self.assertEqual(source_before, read_file_bytes(source))
        self.assertEqual([], os.listdir(staging))
        self.assertEqual(
            'Legacy translation', read_cache_database(destination)[0][0][7])

    def test_existing_non_empty_translation_is_never_overwritten(self):
        self.assertTrue(hasattr(cache_module, '_merge_cache_database'))
        source = self.source_path()
        destination = self.destination_path()
        create_cache_database(
            source,
            [cache_row(1, 'shared-md5', 'Legacy translation',
                       'Legacy engine', 'Chinese')])
        create_cache_database(
            destination,
            [cache_row(1, 'shared-md5', 'New translation',
                       'New engine', 'Japanese')])

        self.assertTrue(
            cache_module._merge_cache_database(source, destination))

        rows, _ = read_cache_database(destination)
        self.assertEqual('New translation', rows[0][7])
        self.assertEqual('New engine', rows[0][8])
        self.assertEqual('Japanese', rows[0][9])

    def test_existing_empty_translation_is_filled_from_legacy(self):
        self.assertTrue(hasattr(cache_module, '_merge_cache_database'))
        source = self.source_path()
        destination = self.destination_path()
        create_cache_database(
            source,
            [cache_row(1, 'shared-md5', 'Legacy translation',
                       'Legacy engine', 'Chinese')])
        create_cache_database(
            destination,
            [cache_row(1, 'shared-md5', '   ',
                       'New engine', 'Japanese')])

        self.assertTrue(
            cache_module._merge_cache_database(source, destination))

        rows, _ = read_cache_database(destination)
        self.assertEqual('Legacy translation', rows[0][7])
        self.assertEqual('Legacy engine', rows[0][8])
        self.assertEqual('Chinese', rows[0][9])

    def test_split_id_and_md5_conflict_does_not_update_either_row(self):
        source = self.source_path()
        destination = self.destination_path()
        create_cache_database(
            source,
            [cache_row(1, 'md5-b', 'Legacy translation',
                       'Legacy engine', 'Chinese')])
        create_cache_database(destination, [
            cache_row(1, 'md5-a', None, 'Engine A', 'Japanese'),
            cache_row(2, 'md5-b', '   ', 'Engine B', 'Korean'),
        ])
        before = read_cache_database(destination)

        self.assertTrue(
            cache_module._merge_cache_database(source, destination))

        self.assertEqual(before, read_cache_database(destination))

    def test_existing_destination_adds_missing_rows_and_info(self):
        self.assertTrue(hasattr(cache_module, '_merge_cache_database'))
        source = self.source_path()
        destination = self.destination_path()
        create_cache_database(
            source,
            [cache_row(2, 'missing-md5', 'Legacy translation')],
            [('title', 'Legacy book'), ('target_lang', 'Chinese')])
        create_cache_database(
            destination,
            [cache_row(1, 'existing-md5', 'New translation')],
            [('title', 'New book')])

        self.assertTrue(
            cache_module._merge_cache_database(source, destination))

        rows, info = read_cache_database(destination)
        self.assertEqual([1, 2], [row[0] for row in rows])
        self.assertEqual(
            [('target_lang', 'Chinese'), ('title', 'New book')], info)

    def test_corrupt_and_wrong_schema_databases_are_skipped(self):
        self.assertTrue(hasattr(cache_module, '_valid_cache_database'))
        self.assertTrue(hasattr(cache_module, 'migrate_legacy_caches'))
        valid = self.source_path('valid.db')
        corrupt = self.source_path('corrupt.db')
        wrong_schema = self.source_path('wrong-schema.db')
        create_cache_database(valid, [cache_row(1, 'valid-md5')])
        os.makedirs(self.source_cache, exist_ok=True)
        with open(corrupt, 'wb') as stream:
            stream.write(b'not a sqlite database')
        connection = sqlite3.connect(wrong_schema)
        try:
            connection.execute('CREATE TABLE cache(id, translation)')
            connection.execute('CREATE TABLE info(key, value)')
            connection.commit()
        finally:
            connection.close()

        self.assertTrue(cache_module._valid_cache_database(valid))
        self.assertFalse(cache_module._valid_cache_database(corrupt))
        self.assertFalse(cache_module._valid_cache_database(wrong_schema))

        completed = cache_module.migrate_legacy_caches(
            self.destination_root, [self.source_root])

        self.assertIs(True, completed)
        self.assertTrue(os.path.exists(self.destination_path('valid.db')))
        self.assertFalse(os.path.exists(self.destination_path('corrupt.db')))
        self.assertFalse(
            os.path.exists(self.destination_path('wrong-schema.db')))

    def test_empty_readable_legacy_cache_directory_completes(self):
        os.makedirs(self.source_cache)

        completed = cache_module.migrate_legacy_caches(
            self.destination_root, [self.source_root])

        self.assertIs(True, completed)

    def test_source_validation_opens_database_read_only(self):
        self.assertTrue(hasattr(cache_module, '_valid_cache_database'))
        source = self.source_path()
        create_cache_database(source, [cache_row(1, 'valid-md5')])

        connect = sqlite3.connect
        with patch.object(
                cache_module.sqlite3, 'connect', wraps=connect) as mocked:
            self.assertTrue(cache_module._valid_cache_database(source))

        args, kwargs = mocked.call_args
        self.assertTrue(args[0].startswith('file:'))
        self.assertTrue(args[0].endswith('?mode=ro'))
        self.assertTrue(kwargs['uri'])

    def test_no_code_sqlite_errors_are_classified_compatibly(self):
        class NoCodeDatabaseError(sqlite3.DatabaseError):
            pass

        class NoCodeOperationalError(sqlite3.OperationalError):
            pass

        not_database = NoCodeDatabaseError('file is not a database')
        corrupt = NoCodeDatabaseError('database disk image is malformed')
        unknown_database = NoCodeDatabaseError('unknown database failure')
        locked = NoCodeOperationalError('database is locked')
        misleading_operational = NoCodeOperationalError(
            'file is not a database')
        for error in (
                not_database, corrupt, unknown_database, locked,
                misleading_operational):
            self.assertFalse(hasattr(error, 'sqlite_errorcode'))

        self.assertEqual(
            cache_module.CACHE_DATABASE_INVALID,
            cache_module._sqlite_error_status(not_database))
        self.assertEqual(
            cache_module.CACHE_DATABASE_INVALID,
            cache_module._sqlite_error_status(corrupt))
        self.assertEqual(
            cache_module.CACHE_DATABASE_ERROR,
            cache_module._sqlite_error_status(unknown_database))
        self.assertEqual(
            cache_module.CACHE_DATABASE_ERROR,
            cache_module._sqlite_error_status(locked))
        self.assertEqual(
            cache_module.CACHE_DATABASE_ERROR,
            cache_module._sqlite_error_status(misleading_operational))

    def test_reordered_cache_columns_are_rejected(self):
        source = self.source_path()
        os.makedirs(self.source_cache, exist_ok=True)
        connection = sqlite3.connect(source)
        try:
            connection.execute(
                'CREATE TABLE cache('
                'md5 UNIQUE, id UNIQUE, raw, original, ignored, '
                'attributes, page, translation, engine_name, target_lang)')
            connection.execute('CREATE TABLE info(key UNIQUE, value)')
            connection.commit()
        finally:
            connection.close()

        self.assertFalse(cache_module._valid_cache_database(source))

    def test_required_unique_constraints_are_validated(self):
        valid_primary = self.source_path('valid-primary.db')
        valid_indexes = self.source_path('valid-indexes.db')
        no_unique = self.source_path('no-unique.db')
        composite_only = self.source_path('composite-only.db')
        expression_composite = self.source_path(
            'expression-composite.db')
        partial_only = self.source_path('partial-only.db')
        create_cache_database_with_constraints(
            valid_primary,
            id_declaration='id PRIMARY KEY',
            md5_declaration='md5 UNIQUE',
            info_key_declaration='key PRIMARY KEY')
        create_cache_database_with_constraints(
            valid_indexes,
            id_declaration='id',
            md5_declaration='md5',
            info_key_declaration='key',
            indexes=(
                'CREATE UNIQUE INDEX cache_id_unique ON cache(id)',
                'CREATE UNIQUE INDEX cache_md5_unique ON cache(md5)',
                'CREATE UNIQUE INDEX info_key_unique ON info(key)',
            ))
        create_cache_database_with_constraints(
            no_unique,
            id_declaration='id',
            md5_declaration='md5',
            info_key_declaration='key')
        create_cache_database_with_constraints(
            composite_only,
            id_declaration='id',
            md5_declaration='md5',
            info_key_declaration='key',
            cache_constraint='UNIQUE(id, md5)',
            info_constraint='UNIQUE(key, value)')
        create_cache_database_with_constraints(
            expression_composite,
            id_declaration='id',
            md5_declaration='md5 UNIQUE',
            info_key_declaration='key UNIQUE',
            indexes=(
                'CREATE UNIQUE INDEX cache_id_expression_composite '
                'ON cache(id, lower(md5))',
            ))
        create_cache_database_with_constraints(
            partial_only,
            id_declaration='id',
            md5_declaration='md5 UNIQUE',
            info_key_declaration='key UNIQUE',
            indexes=(
                'CREATE UNIQUE INDEX cache_id_partial ON cache(id) '
                'WHERE id IS NOT NULL',
            ))

        self.assertTrue(cache_module._valid_cache_database(valid_primary))
        self.assertTrue(cache_module._valid_cache_database(valid_indexes))
        self.assertFalse(cache_module._valid_cache_database(no_unique))
        self.assertFalse(cache_module._valid_cache_database(composite_only))
        self.assertFalse(
            cache_module._valid_cache_database(expression_composite))
        self.assertFalse(cache_module._valid_cache_database(partial_only))

    def test_failed_merge_rolls_back_destination_changes(self):
        self.assertTrue(hasattr(cache_module, '_merge_cache_database'))
        source = self.source_path()
        destination = self.destination_path()
        create_cache_database(source, [
            cache_row(2, 'missing-md5', 'Inserted before failure'),
            cache_row(1, 'shared-md5', 'Legacy translation'),
        ])
        create_cache_database(
            destination, [cache_row(1, 'shared-md5', None)])
        connection = sqlite3.connect(destination)
        try:
            connection.execute(
                'CREATE TRIGGER fail_translation_update '
                'BEFORE UPDATE OF translation ON cache '
                'WHEN OLD.id=1 BEGIN '
                "SELECT RAISE(ABORT, 'forced merge failure'); END")
            connection.commit()
        finally:
            connection.close()

        completed = cache_module.migrate_legacy_caches(
            self.destination_root, [self.source_root])

        self.assertIs(False, completed)
        rows, _ = read_cache_database(destination)
        self.assertEqual([1], [row[0] for row in rows])
        self.assertIsNone(rows[0][7])

    def test_migration_leaves_every_source_database_in_place(self):
        self.assertTrue(hasattr(cache_module, 'migrate_legacy_caches'))
        sources = [
            self.source_path('first.db'),
            self.source_path('second.db'),
        ]
        for index, source in enumerate(sources, start=1):
            create_cache_database(
                source, [cache_row(index, 'md5-%s' % index)])

        completed = cache_module.migrate_legacy_caches(
            self.destination_root, [self.source_root])

        self.assertIs(True, completed)
        self.assertTrue(all(os.path.exists(source) for source in sources))

    def test_repeated_migration_produces_the_same_destination_state(self):
        self.assertTrue(hasattr(cache_module, 'migrate_legacy_caches'))
        source = self.source_path()
        destination = self.destination_path()
        create_cache_database(
            source,
            [cache_row(1, 'legacy-md5', 'Legacy translation')],
            [('title', 'Legacy book')])

        first_completed = cache_module.migrate_legacy_caches(
            self.destination_root, [self.source_root])
        first_state = read_cache_database(destination)
        second_completed = cache_module.migrate_legacy_caches(
            self.destination_root, [self.source_root])
        second_state = read_cache_database(destination)

        self.assertIs(True, first_completed)
        self.assertIs(True, second_completed)
        self.assertEqual(first_state, second_state)
