from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.test import SimpleTestCase

from ..templatetags.assets import versioned_static


class AssetVersionTests(SimpleTestCase):
    def test_asset_changes_invalidate_cache(self):
        with TemporaryDirectory() as directory:
            path = Path(directory, 'app.js')
            with patch('landing_page.templatetags.assets.finders.find', return_value=str(path)):
                path.write_bytes(b'first')
                first = versioned_static('app.js')
                self.assertIn('?v=', first)
                self.assertEqual(first, versioned_static('app.js'))
                path.write_bytes(b'second')
                self.assertNotEqual(first, versioned_static('app.js'))
