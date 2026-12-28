import os
import runpy
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.core.management import call_command

from .base import ScenarioCase


class ConfigurationChecks(ScenarioCase):
    def configuration(self, debug):
        with patch.dict(os.environ, DEBUG=str(debug)):
            return runpy.run_path(str(settings.BASE_DIR/'swamp_works/settings.py'))

    def test_databases(self):
        for mode, engine in [(True, 'sqlite3'), (False, 'postgresql')]:
            self.assertTrue(self.configuration(mode)['DATABASES']['default']['ENGINE'].endswith(engine))

    def test_storage(self):
        self.assertIn('MEDIA_ROOT', self.configuration(True))
        for backend in self.configuration(False)['STORAGES'].values():
            self.assertIn('s3', backend['BACKEND'].lower())

    def test_email(self):
        with patch.dict(os.environ, EMAIL_USE_TLS='True', ADMIN_EMAIL='test@example.com'):
            config = self.configuration(False)
        self.assertTrue(config['EMAIL_USE_TLS'])
        self.assertIn('smtp', config['EMAIL_BACKEND'])
        self.assertEqual(config['ADMIN_EMAIL'], 'test@example.com')

    def test_rename(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        root = Path(workspace.name)
        (root/'before').mkdir()
        (root/'before/module.py').write_text('before')
        (root/'manage.py').write_text('before')
        previous = Path.cwd()
        try:
            os.chdir(root)
            call_command('rename', 'before', 'after')
            self.assertEqual(Path('after/module.py').read_text(), 'after')
            self.assertEqual(Path('manage.py').read_text(), 'after')
        finally:
            os.chdir(previous)
