from zipfile import ZipFile

from landing_page import github
from landing_page.file_actions import _download, _selection
from .base import ScenarioCase, url


class FileChecks(ScenarioCase):
    def test_draft(self):
        self.client.force_login(self.member)
        response = self.client.get(url('projects'))
        self.assertContains(response, 'target="_blank"')
        self.assertEqual(self.client.get(response.context['files_url']+'bad').status_code, 404)

    def test_names(self):
        self.assertTrue(github.valid_name('Club-1'))
        self.assertFalse(github.valid_name('bad/name'))

    def test_paths(self):
        github.validate_directory('project/docs')
        for path in ('../dir', '.git', 'dir/.github'):
            with self.assertRaises(github.RepositoryError):
                github.validate_directory(path)

    def test_actions(self):
        selection = '[{"path":"src"},{"path":"src/a"}]'
        self.assertEqual(list(_selection(selection,'delete')), ['src'])
        with self.assertRaises(github.RepositoryError):
            _selection(selection,'rename')

    def test_download(self):
        tree = {'src':{'type':'tree'}, 'src/a':{'type':'blob','sha':'abc'}}
        def api(path):
            return {'content':'SGk='}
        for path in tree:
            response = _download(api, tree, [path], 'Repo')
            with response.file_to_stream as stream:
                if path == 'src':
                    self.assertEqual(ZipFile(stream).read('src/a'), b'Hi')
                else:
                    self.assertEqual(stream.read(), b'Hi')
            response.close()
