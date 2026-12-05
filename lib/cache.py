import os
import re
import json
import shutil
import sqlite3
import stat
import os.path
import tempfile
import threading
from dataclasses import dataclass
from datetime import datetime
from glob import glob
from pathlib import Path

from calibre.utils.localization import _  # type: ignore

from .utils import size_by_unit
from .config import get_config


load_translations()  # type: ignore


LEGACY_CACHE_DIRNAME = 'com.bookfere.Calibre.EbookTranslator'
CACHE_COLUMNS = (
    'id', 'md5', 'raw', 'original', 'ignored', 'attributes', 'page',
    'translation', 'engine_name', 'target_lang')
INFO_COLUMNS = ('key', 'value')
CACHE_MIGRATION_VERSION = 1
CACHE_SCHEMA_VERSION = 1
CACHE_DATABASE_VALID = 'valid'
CACHE_DATABASE_INVALID = 'invalid'
CACHE_DATABASE_ERROR = 'error'


@dataclass(frozen=True)
class QualityRecord:
    flags: list
    details: dict
    review_state: str


class Paragraph:
    def __init__(
            self, id, md5, raw, original, ignored=False, attributes=None,
            page=None, translation=None, engine_name=None, target_lang=None):
        self.id = id
        self.md5 = md5
        self.raw = raw
        self.original = original
        self.ignored = ignored
        self.attributes = attributes
        self.page = page
        self.translation = translation
        self.engine_name = engine_name
        self.target_lang = target_lang

        self.row = -1
        self.is_cache = False
        self.error = None
        self.aligned = True
        self.quality_flags = []
        self.quality_details = {}
        self.review_state = 'unreviewed'

    def get_attributes(self) -> dict:
        if self.attributes:
            return json.loads(self.attributes)
        return {}

    def is_alignment(self, separator: str) -> bool:
        if self.translation is None or self.translation.strip() == '':
            return True
        pattern = re.compile(separator)
        count_original = len(pattern.split(self.original.strip()))
        count_translation = len(pattern.split(self.translation.strip()))
        return count_original == count_translation

    def do_aligment(self, separator: str) -> None:
        """Verify alignment status if the translation is misaligned."""
        # Check if translation is aligned with original
        if self.translation is None or self.is_alignment(separator):
            return
        # Auto-add line spacing to translation text
        single_saparator = separator[0]
        lines = self.translation.split(single_saparator)
        processed_lines = []
        # Add empty line after non-empty line if next line is also non-empty.
        for i, line in enumerate(lines):
            processed_lines.append(line)
            if (line.strip() and i + 1 < len(lines) and lines[i + 1].strip()):
                processed_lines.append('')
        self.translation = single_saparator.join(processed_lines)


def default_cache_path():
    from calibre.constants import cache_dir  # type: ignore

    path = os.path.join(cache_dir(), 'plugins', 'ebook-translator')
    os.makedirs(path, exist_ok=True)
    return path


def _is_legacy_cache_path(path):
    if os.path.islink(path):
        return False
    normalized = os.path.normcase(os.path.normpath(os.path.abspath(path)))
    legacy = os.path.normcase(os.path.normpath(os.path.abspath(
        os.path.join(tempfile.gettempdir(), LEGACY_CACHE_DIRNAME))))
    return normalized == legacy


def _discover_legacy_cache_roots_status(configured_path=None):
    candidates = []
    if configured_path and _is_legacy_cache_path(configured_path):
        candidates.append(configured_path)
    candidates.append(os.path.join(tempfile.gettempdir(), LEGACY_CACHE_DIRNAME))

    roots = []
    seen = set()
    completed = True
    for candidate in candidates:
        normalized = os.path.normpath(os.path.abspath(candidate))
        identity = os.path.normcase(normalized)
        if identity in seen:
            continue
        seen.add(identity)
        try:
            metadata = os.lstat(normalized)
        except FileNotFoundError:
            continue
        except OSError:
            completed = False
            continue
        if (not stat.S_ISDIR(metadata.st_mode)
                or stat.S_ISLNK(metadata.st_mode)):
            continue
        roots.append(normalized)
    return completed, roots


def discover_legacy_cache_roots(configured_path=None):
    return _discover_legacy_cache_roots_status(configured_path)[1]


def _read_only_cache_database(path):
    uri = Path(path).absolute().as_uri() + '?mode=ro'
    return sqlite3.connect(uri, uri=True)


def _single_column_unique_columns(connection, table):
    table_info = connection.execute(
        'PRAGMA table_info(%s)' % table).fetchall()
    primary_key = sorted(
        ((row[5], row[1]) for row in table_info if row[5]),
        key=lambda item: item[0])
    unique_columns = set()
    if len(primary_key) == 1:
        unique_columns.add(primary_key[0][1])

    for index in connection.execute(
            'PRAGMA index_list(%s)' % table).fetchall():
        is_unique = bool(index[2])
        is_partial = bool(index[4]) if len(index) > 4 else False
        if not is_unique or is_partial:
            continue
        index_name = str(index[1]).replace('"', '""')
        index_terms = [
            row for row in connection.execute(
                'PRAGMA index_xinfo("%s")' % index_name).fetchall()
            if len(row) < 6 or row[5]]
        if (len(index_terms) == 1
                and index_terms[0][1] >= 0
                and index_terms[0][2] is not None):
            unique_columns.add(index_terms[0][2])
    return unique_columns


def _sqlite_error_status(error):
    error_code = getattr(error, 'sqlite_errorcode', None)
    if error_code is not None:
        primary_code = error_code & 0xff
        invalid_codes = {
            getattr(sqlite3, 'SQLITE_CORRUPT', 11),
            getattr(sqlite3, 'SQLITE_NOTADB', 26),
        }
        if primary_code in invalid_codes:
            return CACHE_DATABASE_INVALID
        return CACHE_DATABASE_ERROR

    if isinstance(error, sqlite3.OperationalError):
        return CACHE_DATABASE_ERROR
    if isinstance(error, sqlite3.DatabaseError):
        message = str(error).strip().casefold()
        if message in {
                'file is not a database',
                'database disk image is malformed'}:
            return CACHE_DATABASE_INVALID
    return CACHE_DATABASE_ERROR


def _cache_database_status(path):
    try:
        metadata = os.lstat(path)
    except OSError:
        return CACHE_DATABASE_ERROR
    if not stat.S_ISREG(metadata.st_mode):
        return CACHE_DATABASE_INVALID

    connection = None
    try:
        connection = _read_only_cache_database(path)
    except OSError:
        return CACHE_DATABASE_ERROR
    except sqlite3.DatabaseError as error:
        return _sqlite_error_status(error)

    try:
        if connection.execute('PRAGMA quick_check').fetchone() != ('ok',):
            return CACHE_DATABASE_INVALID
        tables = {
            row[0] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
        if not {'cache', 'info'}.issubset(tables):
            return CACHE_DATABASE_INVALID
        cache_columns = tuple(
            row[1] for row in connection.execute('PRAGMA table_info(cache)'))
        info_columns = tuple(
            row[1] for row in connection.execute('PRAGMA table_info(info)'))
        if cache_columns != CACHE_COLUMNS or info_columns != INFO_COLUMNS:
            return CACHE_DATABASE_INVALID
        cache_unique = _single_column_unique_columns(connection, 'cache')
        info_unique = _single_column_unique_columns(connection, 'info')
        if not {'id', 'md5'}.issubset(cache_unique):
            return CACHE_DATABASE_INVALID
        if 'key' not in info_unique:
            return CACHE_DATABASE_INVALID
        return CACHE_DATABASE_VALID
    except sqlite3.DatabaseError as error:
        return _sqlite_error_status(error)
    finally:
        if connection is not None:
            connection.close()


def _valid_cache_database(path):
    return _cache_database_status(path) == CACHE_DATABASE_VALID


def _same_regular_file(path, identity):
    try:
        metadata = os.lstat(path)
    except OSError:
        return False
    return (
        stat.S_ISREG(metadata.st_mode)
        and (metadata.st_dev, metadata.st_ino) == identity)


def _remove_created_staging(path, identity):
    if not _same_regular_file(path, identity):
        return
    try:
        os.unlink(path)
    except OSError:
        pass


def _copy_cache_database_atomically(source, destination):
    destination_dir = os.path.dirname(destination)
    staging = None
    staging_descriptor = None
    staging_identity = None
    source_connection = None
    staging_connection = None
    try:
        if destination_dir:
            os.makedirs(destination_dir, exist_ok=True)
            directory_metadata = os.lstat(destination_dir)
            if (not stat.S_ISDIR(directory_metadata.st_mode)
                    or stat.S_ISLNK(directory_metadata.st_mode)):
                return False

        try:
            os.lstat(destination)
        except FileNotFoundError:
            pass
        except OSError:
            return False
        else:
            return False

        staging_descriptor, staging = tempfile.mkstemp(
            prefix=os.path.basename(destination) + '.migrating.',
            dir=destination_dir or '.')
        staging_metadata = os.fstat(staging_descriptor)
        if not stat.S_ISREG(staging_metadata.st_mode):
            return False
        staging_identity = (
            staging_metadata.st_dev, staging_metadata.st_ino)

        source_connection = _read_only_cache_database(source)
        staging_connection = sqlite3.connect(staging)
        source_connection.backup(staging_connection)
        staging_connection.close()
        staging_connection = None
        os.fsync(staging_descriptor)

        if not _same_regular_file(staging, staging_identity):
            return False
        if not _valid_cache_database(staging):
            return False
        if not _same_regular_file(staging, staging_identity):
            return False
        try:
            os.lstat(destination)
        except FileNotFoundError:
            pass
        except OSError:
            return False
        else:
            return False
        os.replace(staging, destination)
        staging_identity = None
        return True
    except (OSError, sqlite3.DatabaseError):
        return False
    finally:
        if source_connection is not None:
            source_connection.close()
        if staging_connection is not None:
            staging_connection.close()
        if staging_descriptor is not None:
            os.close(staging_descriptor)
        if staging is not None and staging_identity is not None:
            _remove_created_staging(staging, staging_identity)


def _merge_cache_database(source, destination):
    if not _valid_cache_database(source):
        return False

    try:
        destination_metadata = os.lstat(destination)
    except FileNotFoundError:
        return _copy_cache_database_atomically(source, destination)
    except OSError:
        return False
    if not stat.S_ISREG(destination_metadata.st_mode):
        return False

    if not _valid_cache_database(destination):
        return False

    source_connection = None
    destination_connection = None
    try:
        source_connection = _read_only_cache_database(source)
        destination_connection = sqlite3.connect(destination)
        destination_connection.execute('BEGIN')
        placeholders = ', '.join(['?'] * len(CACHE_COLUMNS))
        columns = ', '.join(CACHE_COLUMNS)
        source_rows = source_connection.execute(
            'SELECT %s FROM cache' % columns).fetchall()
        for row in source_rows:
            matches = destination_connection.execute(
                'SELECT id, md5 FROM cache WHERE id=? OR md5=?',
                (row[0], row[1])).fetchall()
            if len(matches) > 1:
                continue
            if not matches:
                destination_connection.execute(
                    'INSERT INTO cache(%s) VALUES (%s) '
                    'ON CONFLICT DO NOTHING' % (columns, placeholders), row)
                continue
            translation = row[7]
            if translation is None or not str(translation).strip():
                continue
            match = matches[0]
            destination_connection.execute(
                'UPDATE cache '
                'SET translation=?, engine_name=?, target_lang=? '
                'WHERE id IS ? AND md5 IS ? '
                "AND (translation IS NULL OR TRIM(translation)='')",
                (translation, row[8], row[9], match[0], match[1]))

        for row in source_connection.execute(
                'SELECT key, value FROM info').fetchall():
            destination_connection.execute(
                'INSERT INTO info(key, value) VALUES (?, ?) '
                'ON CONFLICT DO NOTHING', row)
        destination_connection.commit()
        return True
    except (OSError, sqlite3.DatabaseError):
        if destination_connection is not None:
            try:
                destination_connection.rollback()
            except sqlite3.DatabaseError:
                pass
        return False
    finally:
        if source_connection is not None:
            source_connection.close()
        if destination_connection is not None:
            destination_connection.close()


def _legacy_cache_database_paths(root):
    cache_root = os.path.join(root, 'cache')
    try:
        metadata = os.lstat(cache_root)
    except FileNotFoundError:
        return True, []
    except OSError:
        return False, []
    if (not stat.S_ISDIR(metadata.st_mode)
            or stat.S_ISLNK(metadata.st_mode)):
        return True, []

    try:
        with os.scandir(cache_root) as entries:
            paths = [
                entry.path for entry in entries
                if entry.name.endswith('.db')]
    except OSError:
        return False, []
    return True, sorted(paths)


def migrate_legacy_caches(destination_root, legacy_roots=None):
    if legacy_roots is None:
        completed, roots = _discover_legacy_cache_roots_status()
    else:
        completed, roots = True, legacy_roots
    destination_cache = os.path.join(destination_root, 'cache')
    destination_identity = os.path.normcase(
        os.path.realpath(os.path.abspath(destination_root)))
    seen = set()
    for root in roots:
        root_identity = os.path.normcase(
            os.path.realpath(os.path.abspath(root)))
        if root_identity in seen or root_identity == destination_identity:
            continue
        seen.add(root_identity)
        enumerated, sources = _legacy_cache_database_paths(root)
        if not enumerated:
            completed = False
            continue
        for source in sources:
            source_status = _cache_database_status(source)
            if source_status == CACHE_DATABASE_INVALID:
                continue
            if source_status != CACHE_DATABASE_VALID:
                completed = False
                continue
            destination = os.path.join(
                destination_cache, os.path.basename(source))
            if not _merge_cache_database(source, destination):
                completed = False
    return completed


def custom_cache_path():
    config = get_config()
    path = config.get('cache_path')
    migration_version = config.get('cache_migration_version') or 0
    if (path and os.path.exists(path)
            and not _is_legacy_cache_path(path)):
        if migration_version < CACHE_MIGRATION_VERSION:
            config.save(cache_migration_version=CACHE_MIGRATION_VERSION)
        return path

    stable_path = default_cache_path()
    if migration_version < CACHE_MIGRATION_VERSION:
        migration_completed = migrate_legacy_caches(stable_path)
        if migration_completed:
            config.save(
                cache_path=stable_path,
                cache_migration_version=CACHE_MIGRATION_VERSION)
    elif path != stable_path:
        config.save(cache_path=stable_path)
    return stable_path


class TranslationCache:
    fresh = True
    dir_path = custom_cache_path()
    cache_path = os.path.join(dir_path, 'cache')
    temp_path = os.path.join(dir_path, 'temp')

    def __init__(self, identity, persistence=True):
        """:persistence: We use two types of cache, one is used temporarily for
        communication, and another one is used to cache translations, which
        avoids the need for retranslation.
        """
        self.identity = identity
        self.persistence = persistence
        self.file_path = self._path(identity)
        cache_existed = os.path.exists(self.file_path)
        self.cache_only = False
        self.lock = threading.RLock()
        self.connection = sqlite3.connect(
            self.file_path, check_same_thread=False)
        self.cursor = self.connection.cursor()
        self.cursor.execute(
            'CREATE TABLE IF NOT EXISTS cache('
            'id UNIQUE, md5 UNIQUE, raw, original, ignored, '
            'attributes DEFAULT NULL, page DEFAULT NULL,'
            'translation DEFAULT NULL, engine_name DEFAULT NULL, '
            'target_lang DEFAULT NULL)')
        self.cursor.execute(
            'CREATE TABLE IF NOT EXISTS info(key UNIQUE, value)')
        self.connection.commit()
        self._ensure_quality_schema()
        self._file_identity = self._current_identity()
        paragraph_count = self.cursor.execute(
            'SELECT COUNT(*) FROM cache').fetchone()[0]
        self.fresh = not cache_existed or paragraph_count == 0

    def _ensure_quality_schema(self):
        with self.lock:
            version = self.connection.execute(
                'PRAGMA user_version').fetchone()[0]
            has_quality_table = self.connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' "
                "AND name='quality'").fetchone() is not None
            if version >= CACHE_SCHEMA_VERSION and has_quality_table:
                return
            try:
                self.connection.execute('BEGIN IMMEDIATE')
                self.connection.execute(
                    'CREATE TABLE IF NOT EXISTS quality('
                    'paragraph_id UNIQUE NOT NULL, flags TEXT NOT NULL '
                    "DEFAULT '[]', details TEXT NOT NULL DEFAULT '{}', "
                    "review_state TEXT NOT NULL DEFAULT 'unreviewed', "
                    'updated_at TEXT)')
                if version < CACHE_SCHEMA_VERSION:
                    self.connection.execute(
                        'PRAGMA user_version=%s' % CACHE_SCHEMA_VERSION)
                self.connection.commit()
            except sqlite3.DatabaseError:
                self.connection.rollback()
                raise

    @classmethod
    def move(cls, dest):
        for dir_path in glob(os.path.join(cls.dir_path, '*')):
            if os.path.exists(dir_path):
                shutil.move(dir_path, dest)
        cls.dir_path = dest
        cls.cache_path = os.path.join(dest, 'cache')
        cls.temp_path = os.path.join(dest, 'temp')

    @classmethod
    def count(cls):
        total = 0
        for file_path in glob(os.path.join(cls.cache_path, '*.db')):
            total += os.path.getsize(file_path)
        return size_by_unit(total, 'MB')

    @classmethod
    def remove(cls, filename):
        file_path = os.path.join(cls.cache_path, filename)
        if os.path.exists(file_path):
            os.remove(file_path)

    @classmethod
    def clean(cls):
        for filename in os.listdir(cls.cache_path):
            cls.remove(filename)

    @classmethod
    def get_list(cls):
        names = []
        for file_path in glob(os.path.join(cls.cache_path, '*.db')):
            name = os.path.basename(file_path)
            cache = cls(os.path.splitext(name)[0])
            title = cache.get_info('title') or '[%s]' % _('Unknown')
            engine = cache.get_info('engine_name')
            lang = cache.get_info('target_lang')
            merge = int(cache.get_info('merge_length') or 0)
            size = size_by_unit(os.path.getsize(file_path), 'MB')
            time = datetime.fromtimestamp(os.path.getmtime(file_path)) \
                .strftime('%Y-%m-%d %H:%M:%S')
            names.append((title, engine, lang, merge, size, time, name))
            cache.close()
        return names

    def _path(self, name):
        os.makedirs(self.dir_path, exist_ok=True)
        cache_dir = self.cache_path
        if not self.is_persistence():
            cache_dir = self.temp_path
        os.makedirs(cache_dir, exist_ok=True)
        return os.path.join(cache_dir, '%s.db' % name)

    def _current_identity(self):
        try:
            metadata = os.stat(self.file_path)
        except OSError:
            return None
        return (metadata.st_dev, metadata.st_ino)

    def _database_moved(self, error=None):
        if getattr(error, 'sqlite_errorcode', None) == 1032:
            return True
        current_identity = self._current_identity()
        return (
            current_identity is None
            or current_identity != self._file_identity)

    def _recover_moved_database(self):
        cache_dir = os.path.dirname(self.file_path)
        if cache_dir:
            os.makedirs(cache_dir, exist_ok=True)
        fd, staging = tempfile.mkstemp(
            prefix=os.path.basename(self.file_path) + '.recover.',
            dir=cache_dir or '.')
        os.close(fd)
        recovered_connection = None
        try:
            recovered_connection = sqlite3.connect(staging)
            self.connection.backup(recovered_connection)
            recovered_connection.close()
            recovered_connection = None
            os.replace(staging, self.file_path)
        finally:
            if recovered_connection is not None:
                try:
                    recovered_connection.close()
                except sqlite3.DatabaseError:
                    pass
            if os.path.exists(staging):
                try:
                    os.unlink(staging)
                except OSError:
                    pass
        try:
            self.cursor.close()
        except sqlite3.DatabaseError:
            pass
        try:
            self.connection.close()
        except sqlite3.DatabaseError:
            pass
        self.connection = sqlite3.connect(
            self.file_path, check_same_thread=False)
        self.cursor = self.connection.cursor()
        self._file_identity = self._current_identity()

    def _write(self, operation):
        with self.lock:
            try:
                return operation()
            except sqlite3.OperationalError as error:
                try:
                    self.connection.rollback()
                except sqlite3.DatabaseError:
                    pass
                if not self._database_moved(error):
                    raise
                self._recover_moved_database()
                return operation()

    def size(self):
        return os.path.getsize(self.file_path)

    def is_fresh(self):
        return self.fresh

    def get_identity(self):
        return self.identity

    def is_persistence(self):
        return self.persistence

    def set_cache_only(self, cache_only):
        self.cache_only = cache_only

    def set_info(self, key, value):
        def operation():
            self.cursor.execute(
                'INSERT INTO info VALUES (?1, ?2) '
                'ON CONFLICT (KEY) DO UPDATE SET value=excluded.value',
                (key, value))
            self.connection.commit()
        self._write(operation)

    def get_info(self, key):
        resource = self.cursor.execute(
            'SELECT value FROM info WHERE key=?', (key,))
        result = resource.fetchone()
        return result[0] if result else None

    def del_info(self, key):
        def operation():
            self.cursor.execute(
                'DELETE FROM info WHERE key=?', (key,))
            self.connection.commit()
        self._write(operation)

    def save(self, original_group):
        if self.is_fresh():
            for original_unit in original_group:
                self.add(*original_unit)
            self._write(lambda: self.connection.commit())

    def all(self):
        resource = self.cursor.execute('SELECT * FROM cache WHERE NOT ignored')
        return resource.fetchall()

    def get_quality(self, paragraph_id):
        with self.lock:
            row = self.cursor.execute(
                'SELECT flags, details, review_state FROM quality '
                'WHERE paragraph_id=?', (paragraph_id,)).fetchone()
        if row is None:
            return None
        try:
            flags = json.loads(row[0])
            details = json.loads(row[1])
            if not isinstance(flags, list) or not isinstance(details, dict):
                raise ValueError('invalid quality JSON')
        except (TypeError, ValueError, json.JSONDecodeError):
            return QualityRecord(
                ['quality_data_invalid'], {}, 'needs_review')
        return QualityRecord(flags, details, row[2])

    def set_quality(self, paragraph_id, flags, details, review_state):
        if not isinstance(flags, list) or not isinstance(details, dict):
            raise ValueError('Quality flags and details must be JSON values.')

        def operation():
            self.cursor.execute(
                'INSERT INTO quality('
                'paragraph_id, flags, details, review_state, updated_at) '
                'VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP) '
                'ON CONFLICT(paragraph_id) DO UPDATE SET '
                'flags=excluded.flags, details=excluded.details, '
                'review_state=excluded.review_state, '
                'updated_at=excluded.updated_at',
                (paragraph_id, json.dumps(flags, sort_keys=True),
                 json.dumps(details, sort_keys=True), review_state))
            self.connection.commit()
        self._write(operation)

    def _apply_quality(self, paragraph):
        if paragraph.translation:
            from .repair import strip_repair_markers
            paragraph.translation = strip_repair_markers(paragraph.translation)
        quality = self.get_quality(paragraph.id)
        if quality is not None:
            paragraph.quality_flags = quality.flags
            paragraph.quality_details = quality.details
            paragraph.review_state = quality.review_state
        return paragraph

    def import_matching_translations(self, legacy_identity):
        legacy_path = os.path.join(self.cache_path, '%s.db' % legacy_identity)
        if legacy_path == self.file_path or not _valid_cache_database(legacy_path):
            return 0
        source = None
        try:
            source = _read_only_cache_database(legacy_path)
            rows = source.execute(
                'SELECT md5, original, translation, engine_name, target_lang '
                "FROM cache WHERE translation IS NOT NULL AND "
                "TRIM(translation) != ''").fetchall()
            imported = 0
            with self.lock:
                self.connection.execute('BEGIN IMMEDIATE')
                for md5, original, translation, engine_name, target_lang in rows:
                    match = self.cursor.execute(
                        'SELECT id, translation FROM cache '
                        'WHERE md5=? AND original=?',
                        (md5, original)).fetchone()
                    if match is None or (match[1] and str(match[1]).strip()):
                        continue
                    self.cursor.execute(
                        'UPDATE cache SET translation=?, engine_name=?, '
                        'target_lang=? WHERE id=?',
                        (translation, engine_name, target_lang, match[0]))
                    self.cursor.execute(
                        'INSERT INTO quality('
                        'paragraph_id, flags, details, review_state, '
                        'updated_at) VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP) '
                        'ON CONFLICT(paragraph_id) DO UPDATE SET '
                        'flags=excluded.flags, details=excluded.details, '
                        'review_state=excluded.review_state, '
                        'updated_at=excluded.updated_at',
                        (match[0], json.dumps(['legacy_profile_unknown']),
                         json.dumps({'legacy_profile_unknown': True}),
                         'needs_review'))
                    imported += 1
                self.connection.commit()
            return imported
        except (OSError, sqlite3.DatabaseError):
            with self.lock:
                self.connection.rollback()
            return 0
        finally:
            if source is not None:
                source.close()

    def get(self, ids):
        placeholders = ', '.join(['?'] * len(ids))
        resource = self.cursor.execute(
            'SELECT * FROM cache WHERE id IN (%s) ' % placeholders, tuple(ids))
        return resource.fetchall()

    def first(self, **kwargs):
        if kwargs:
            data = ' AND '.join(['%s=?' % column for column in kwargs])
            resource = self.cursor.execute(
                'SELECT * FROM cache WHERE %s' % data, tuple(kwargs.values()))
        else:
            resource = self.cursor.execute('SELECT * FROM cache LIMIT 1')
        return resource.fetchone()

    def add(self, id, md5, raw, original, ignored=False, attributes=None,
            page=None):
        self.cursor.execute(
            'INSERT INTO cache VALUES ('
            '?1, ?2, ?3, ?4, ?5, ?6, ?7, NULL, NULL, NULL'
            ') ON CONFLICT DO NOTHING',
            (id, md5, raw, original, ignored, attributes, page))
        # self.connection.commit()

    def update(self, ids, **kwargs):
        ids = ids if isinstance(ids, list) else [ids]
        data = ', '.join(['%s=?' % column for column in kwargs.keys()])
        placeholders = ', '.join(['?'] * len(ids))
        values = tuple(list(kwargs.values()) + ids)

        def operation():
            self.cursor.execute(
                'UPDATE cache SET %s WHERE id IN (%s)' % (data, placeholders),
                values)
            self.connection.commit()
        self._write(operation)

    def ignore(self, ids):
        self.update(ids, ignored=True)

    def delete(self, ids):
        placeholders = ', '.join(['?'] * len(ids))

        def operation():
            self.cursor.execute(
                'DELETE FROM quality WHERE paragraph_id IN (%s)' % placeholders,
                tuple(ids))
            self.cursor.execute(
                'DELETE FROM cache WHERE id IN (%s)' % placeholders, tuple(ids))
            self.connection.commit()
        self._write(operation)

    def close(self):
        self.cursor.close()
        self.connection.commit()
        self.connection.close()

    def destroy(self):
        self.close()
        if os.path.exists(self.file_path):
            os.remove(self.file_path)

    def done(self):
        if not self.persistence:
            self.destroy()

    def paragraph(self, id=None):
        return self._apply_quality(Paragraph(*self.first(id=id)))

    def get_paragraphs(self, ids):
        return [self._apply_quality(Paragraph(*item)) for item in self.get(ids)]

    def all_paragraphs(self):
        paragraphs = []
        for item in self.all():
            paragraph = self._apply_quality(Paragraph(*item))
            if self.cache_only and not paragraph.translation:
                continue
            paragraphs.append(paragraph)
        return paragraphs

    def update_paragraph(self, paragraph):
        def operation():
            try:
                self.connection.execute('BEGIN IMMEDIATE')
                self.cursor.execute(
                    'UPDATE cache SET translation=?, engine_name=?, '
                    'target_lang=? WHERE id=?',
                    (paragraph.translation, paragraph.engine_name,
                     paragraph.target_lang, paragraph.id))
                self.cursor.execute(
                    'INSERT INTO quality('
                    'paragraph_id, flags, details, review_state, updated_at) '
                    'VALUES (?, ?, ?, ?, CURRENT_TIMESTAMP) '
                    'ON CONFLICT(paragraph_id) DO UPDATE SET '
                    'flags=excluded.flags, details=excluded.details, '
                    'review_state=excluded.review_state, '
                    'updated_at=excluded.updated_at',
                    (paragraph.id,
                     json.dumps(paragraph.quality_flags, sort_keys=True),
                     json.dumps(paragraph.quality_details, sort_keys=True),
                     paragraph.review_state))
                self.connection.commit()
            except sqlite3.DatabaseError:
                self.connection.rollback()
                raise
        self._write(operation)

    def delete_paragraphs(self, paragraphs):
        self.delete([paragraph.id for paragraph in paragraphs])

    def ignore_paragraphs(self, paragraphs):
        self.ignore([paragraph.id for paragraph in paragraphs])


def get_cache(uid):
    config = get_config()
    return TranslationCache(uid, config.get('cache_enabled') or False)
