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
        self.assertIn("'*.zip.sha256'", workflow)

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

        self.assertIn('__init__.py', names)
        self.assertIn('LICENSE', names)
        self.assertFalse(any(name.startswith('standalone/') for name in names))
        self.assertFalse(any(name.startswith('docs/superpowers/') for name in names))
        self.assertFalse(any(name.startswith('.superpowers/') for name in names))
