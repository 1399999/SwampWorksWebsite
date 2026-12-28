import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.test import SimpleTestCase

from ..version import main_commit_count


class ConsoleVersionTests(SimpleTestCase):
    @patch.dict(os.environ, SWAMPWORKS_MAIN_COMMIT='105')
    def test_release_override(self):
        self.assertEqual(main_commit_count(), 105)

    @patch.dict(os.environ, SWAMPWORKS_MAIN_COMMIT='')
    def test_source_only_and_shallow_deployments(self):
        with TemporaryDirectory() as directory, self.settings(BASE_DIR=Path(directory) / 'src'):
            self.assertIsNone(main_commit_count())
            Path(directory, '.git').mkdir()
            with patch('dashboard.version.subprocess.run') as git:
                git.return_value.returncode = 0
                git.return_value.stdout = 'true\nrevision\n'
                self.assertIsNone(main_commit_count())

    @patch.dict(os.environ, SWAMPWORKS_MAIN_COMMIT='')
    @patch('dashboard.version.subprocess.check_output', return_value='93\n')
    @patch('dashboard.version.subprocess.run')
    def test_counts_main_instead_of_current_branch(self, git, count):
        with TemporaryDirectory() as directory, self.settings(BASE_DIR=Path(directory) / 'src'):
            Path(directory, '.git').mkdir()
            git.return_value.returncode = 0
            git.return_value.stdout = 'false\nrevision\n'
            self.assertEqual(main_commit_count(), 93)
            self.assertEqual(git.call_args.args[0][-1], 'refs/heads/main')
            self.assertEqual(count.call_args.args[0][-1], 'revision')
