import ast
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path


def repository_root():
    return Path(subprocess.run(
        ['git', 'rev-parse', '--show-toplevel'],
        cwd=Path.cwd(),
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip())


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

        self.assertEqual(ast.literal_eval(version), (2, 5, 0))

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
