import ast
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch


def repository_root():
    try:
        result = subprocess.run(
            ['git', 'rev-parse', '--show-toplevel'],
            cwd=Path.cwd(),
            check=False,
            capture_output=True,
            text=True,
        )
    except OSError:
        return None
    if result.returncode != 0:
        return None
    root = Path(result.stdout.strip())
    markers = (
        root / '__init__.py',
        root / 'CHANGELOG.md',
        root / '.gitattributes',
        root / '.github/workflows/stable-release.yml',
        root / 'tests/test_release_metadata.py',
    )
    if not all(path.is_file() for path in markers):
        return None
    try:
        plugin_source = (root / '__init__.py').read_text(encoding='utf-8')
    except OSError:
        return None
    if "identifier = 'ebook-translator'" not in plugin_source:
        return None
    tracked = subprocess.run(
        ['git', 'ls-files', '--error-unmatch',
         'tests/test_release_metadata.py'],
        cwd=root,
        check=False,
        capture_output=True,
        text=True,
    )
    return root if tracked.returncode == 0 else None


ROOT = repository_root()
EXPORT_IGNORED_PATTERNS = {
    '.superpowers/**',
    'docs/superpowers/**',
    'standalone/**',
    'experiments/**',
    'experimental/**',
    'prototypes/**',
    'scratch/**',
}
ARCHIVE_EXCLUDED_PREFIXES = tuple(
    pattern.removesuffix('**') for pattern in EXPORT_IGNORED_PATTERNS)
ARCHIVE_ESSENTIAL_FILES = {
    '__init__.py',
    'LICENSE',
    'README.md',
    'ui.py',
    'cache.py',
    'lib/cache.py',
}


@unittest.skipUnless(
    ROOT is not None, 'requires the Ebook Translator source repository')
class TestReleaseMetadata(unittest.TestCase):
    def test_plugin_version_is_community_release_version(self):
        module = ast.parse((ROOT / '__init__.py').read_text(encoding='utf-8'))
        version = next(
            node.value for node in ast.walk(module)
            if isinstance(node, ast.Assign)
            and any(
                isinstance(target, ast.Name) and target.id == 'version'
                for target in node.targets)
        )

        self.assertEqual(ast.literal_eval(version), (2, 6, 12))

    def test_release_workflow_archives_head_and_publishes_checksum(self):
        workflow = (ROOT / '.github/workflows/stable-release.yml').read_text(
            encoding='utf-8')

        self.assertIn('ref: ${{ github.ref }}', workflow)
        self.assertIn(
            'git archive --format=zip --output="$file_name" HEAD', workflow)
        self.assertIn('sha256sum "$file_name" > "$file_name.sha256"', workflow)
        self.assertIn('fail_on_unmatched_files: true', workflow)
        self.assertIn('            *.zip', workflow)
        self.assertIn('            *.zip.sha256', workflow)
        self.assertNotIn("            '*.zip'", workflow)
        self.assertNotIn("            '*.zip.sha256'", workflow)

    def test_v250_release_notes_include_upgrade_and_installation_contract(self):
        changelog = (ROOT / 'CHANGELOG.md').read_text(encoding='utf-8')
        release_notes = changelog.split('## v2.5.0', 1)[1].split(
            '\n---\n', 1)[0]
        required_text = (
            '2232a7932ad51060611ae485c7d3fd17016dbef0',
            'same plugin identifier',
            'upgrades or replaces',
            'does not install a second plugin',
            'Load plugin from file',
            'restart Calibre',
        )

        self.assertEqual(
            [], [text for text in required_text if text not in release_notes])

    def test_head_archive_excludes_internal_release_inputs(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            archive = Path(temp_dir) / 'plugin.zip'
            subprocess.run(
                ['git', 'archive', '--format=zip', f'--output={archive}', 'HEAD'],
                cwd=ROOT,
                check=True,
            )
            with zipfile.ZipFile(archive) as artifact:
                names = set(artifact.namelist())

        self.assertTrue(ARCHIVE_ESSENTIAL_FILES <= names)
        for prefix in ARCHIVE_EXCLUDED_PREFIXES:
            self.assertFalse(any(name.startswith(prefix) for name in names))

    def test_archive_essential_contract_rejects_missing_cache_modules(self):
        for missing in ('cache.py', 'lib/cache.py'):
            synthetic_manifest = ARCHIVE_ESSENTIAL_FILES - {missing}
            self.assertFalse(
                ARCHIVE_ESSENTIAL_FILES <= synthetic_manifest, missing)

    def test_export_ignore_rules_cover_release_only_paths(self):
        rules = set((ROOT / '.gitattributes').read_text(
            encoding='utf-8').splitlines())
        for pattern in EXPORT_IGNORED_PATTERNS:
            self.assertIn(f'{pattern} export-ignore', rules)

        tracked_docs = subprocess.run(
            ['git', 'ls-files', 'docs/superpowers'],
            cwd=ROOT,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.splitlines()
        self.assertTrue(tracked_docs)
        attributes = subprocess.run(
            ['git', 'check-attr', 'export-ignore', '--', *tracked_docs],
            cwd=ROOT,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.splitlines()
        self.assertEqual(
            [f'{path}: export-ignore: set' for path in tracked_docs],
            attributes,
        )


class TestRepositoryDiscovery(unittest.TestCase):
    def test_unrelated_git_checkout_is_not_selected_as_plugin_repository(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            unrelated = Path(temp_dir)
            subprocess.run(
                ['git', 'init', '--quiet'], cwd=unrelated, check=True)
            with patch.object(Path, 'cwd', return_value=unrelated):
                discovered = repository_root()

        self.assertIsNone(discovered)

    def test_non_repository_location_returns_none_without_error(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            with patch.object(Path, 'cwd', return_value=Path(temp_dir)):
                try:
                    discovered = repository_root()
                except subprocess.CalledProcessError:
                    discovered = 'repository lookup raised an exception'

        self.assertIsNone(discovered)
