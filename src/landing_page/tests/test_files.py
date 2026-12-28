from datetime import date
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from ..models import Project


@override_settings(GITHUB_ORG='', GITHUB_APP_ID='', GITHUB_INSTALLATION_ID='', GITHUB_PRIVATE_KEY_PATH='')
class ProjectFilesTests(TestCase):
    @override_settings(GITHUB_ORG='club')
    @patch('landing_page.github_client._contents_options', return_value={})
    @patch('landing_page.github_client.requests.get')
    def test_history_pages_return_json_with_missing_commit_metadata(self, get, options):
        project = Project.objects.create(files_name='Boat', github_repo_id=123)
        url = reverse('landing_page:project_files', args=[project.pk])
        self.client.force_login(get_user_model().objects.create_user(username='editor', role='admin'))
        response = get.return_value
        response.status_code = 200
        response.links = {'next': {}}
        response.json.return_value = [
            {'sha': f'{i:040x}', 'commit': {'committer': None, 'message': None}}
            for i in range(25)]
        data = self.client.post(url, {'action': 'history', 'page': '2', 'path': 'docs/test.md'}).json()
        self.assertEqual(len(data['commits']), 25)
        self.assertTrue(data['more'])
        self.assertEqual(get.call_args.kwargs['params'], {'page': 2, 'per_page': 25, 'path': 'docs/test.md'})

    @override_settings(GITHUB_ORG='club')
    @patch('landing_page.github_client._contents_options', return_value={})
    @patch('landing_page.github_client.requests')
    def test_file_history_diff_and_restore(self, requests, options):
        from ..github import compare_versions, file_history, restore_file, RepositoryError

        requests.RequestException = OSError
        ref, old, current = 'a' * 40, 'b' * 40, 'c' * 40
        path = 'docs/a #.txt'
        date = '2026-01-02T15:00:00Z'
        response = requests.get.return_value
        response.status_code = 200
        response.links = {'next': {}}
        response.json.return_value = [
            {'sha': ref, 'commit': {'committer': {'date': date}, 'message': 'First line\nDetails'}}]
        history = file_history(123, 'Boat', path)
        self.assertTrue(history['more'])
        self.assertEqual(history['commits'][0], {'date': date, 'ref': ref, 'message': 'First line'})
        self.assertEqual(requests.get.call_args.kwargs['params']['path'], path)
        response.links = {}
        with patch('landing_page.github_history.read_file') as read:
            read.side_effect = [(b'first\nnew\nlast\n', current), (b'first\nold\nlast\n', old)]
            diff = compare_versions(123, 'Boat', path, current, ref)
            self.assertEqual([call.args[-1] for call in read.call_args_list], [current, ref])
            self.assertEqual(diff['runs'], [(' ', ['first\n']), ('-', ['new\n']),
                                            ('+', ['old\n']), (' ', ['last\n'])])
            read.side_effect = [(b'first\nnew\nlast\n', current)]
            unchanged = compare_versions(123, 'Boat', path, current, current)
            self.assertEqual((unchanged['additions'], unchanged['deletions']), (0, 0))
        response.json.return_value = dict(type='file', sha=old, size=3, content='YWJj', encoding='base64')
        requests.put.return_value.status_code = 200
        requests.put.return_value.json.return_value = {'content': {'sha': old}}
        self.assertEqual(restore_file(123, 'Boat', path, ref, current)['size'], 3)
        self.assertEqual(requests.get.call_args.kwargs['params'], {'ref': ref})
        body = requests.put.call_args.kwargs['json']
        self.assertEqual(body['sha'], current)
        self.assertEqual(body['content'], 'YWJj')
        requests.put.return_value.status_code = 409
        with self.assertRaises(RepositoryError):
            restore_file(123, 'Boat', path, ref, current)
        with self.assertRaises(RepositoryError):
            restore_file(123, 'Boat', path, 'invalid', current)

    @override_settings(GITHUB_ORG='club')
    @patch('landing_page.github.read_file')
    def test_inline_files_and_markdown_preview(self, read_file):
        project = Project.objects.create(files_name='Boat', github_repo_id=123)
        url = reverse('landing_page:project_files', args=[project.pk])
        self.client.force_login(get_user_model().objects.create_user(username='editor', role='user'))
        self.assertEqual(self.client.get(url, {'view': 'manual.pdf'}).status_code, 302)
        read_file.assert_not_called()
        self.client.force_login(get_user_model().objects.create_user(username='admin', role='admin'))
        read_file.return_value = (b'\x00\xff', 'abc')
        for path, mime in [('docs/a #.PDF', 'application/pdf'), ('photo.png', 'image/png'),
                           ('logo.svg', 'image/svg+xml')]:
            response = self.client.get(url, {'view': path})
            read_file.assert_called_with(123, 'Boat', path)
            self.assertEqual(response.content, b'\x00\xff')
            self.assertEqual(response['Content-Type'], mime)
            self.assertTrue(response['Content-Disposition'].startswith('inline'))
        self.assertIn('sandbox', response['Content-Security-Policy'])
        self.assertEqual(self.client.get(url, {'view': 'page.html'}).status_code, 404)
        preview = self.client.post(url, {
            'action': 'preview-markdown',
            'file': SimpleUploadedFile('draft.md', b'# Draft\n\n<script>alert(1)</script>'),
        }).json()['html']
        self.assertIn('<h1>Draft</h1>', preview)
        self.assertNotIn('<script>', preview)

    @override_settings(GITHUB_ORG='club')
    @patch('landing_page.github_client._contents_options', return_value={})
    @patch('landing_page.github_client.requests')
    def test_editor_reads_nested_text_and_rejects_binary(self, requests, options):
        from ..github import read_text_file, RepositoryError

        requests.RequestException = OSError
        requests.get.return_value.status_code = 200
        item = dict(type='file', sha='abc', size=3, encoding='base64', content='YWJj')
        requests.get.return_value.json.return_value = item
        self.assertEqual(read_text_file(123, 'Boat', 'src/a #.txt'), {'text': 'abc', 'sha': 'abc'})
        options.assert_called_once_with(123, 'Boat', 'read')
        self.assertTrue(requests.get.call_args.args[0].endswith('/contents/src/a%20%23.txt'))
        item['content'] = 'AAAB'
        with self.assertRaises(RepositoryError):
            read_text_file(123, 'Boat', 'binary')
        with self.assertRaises(RepositoryError):
            read_text_file(123, 'Boat', '../other')

    @override_settings(GITHUB_ORG='club')
    @patch('landing_page.github_client._contents_options', return_value={})
    @patch('landing_page.github_client.requests')
    def test_nested_upload_listing_and_cancel(self, requests, options):
        from ..github import cancel_saved_upload, sync_files, RepositoryError

        requests.RequestException = OSError
        for directory in ('../outside', 'a//b', '/root', 'a/.git', '.github/workflows', 'a\\b'):
            with self.assertRaises(RepositoryError):
                sync_files(123, 'Boat', directory=directory)
        options.assert_not_called()
        requests.put.return_value.status_code = 201
        requests.put.return_value.json.return_value = {'content': {'sha': 'abc'}}
        sync_files(123, 'Boat', SimpleUploadedFile('a.txt', b'a'), directory='top #/sub')
        path = 'https://api.github.com/repos/club/Boat/contents/top%20%23/sub/a.txt'
        self.assertEqual(requests.put.call_args.args[0], path)
        requests.get.return_value.status_code = 200
        requests.get.return_value.json.side_effect = [
            [{'name': 'sub', 'type': 'dir', 'sha': 'tree', 'size': 0}],
            [{'commit': {'committer': {'date': '2026-01-01T12:00:00Z'}}}],
        ]
        folders = sync_files(123, 'Boat', directory='top #')
        self.assertTrue(folders[0]['directory'])
        self.assertEqual(requests.get.call_args.kwargs['params']['path'], 'top #/sub')
        requests.delete.return_value.status_code = 200
        cancel_saved_upload(123, 'Boat', 'top #/sub/a.txt', 'abc', '')
        self.assertEqual(requests.delete.call_args.args[0], path)

    @override_settings(GITHUB_ORG='club')
    @patch('landing_page.github_client._contents_options', return_value={})
    @patch('landing_page.github_client.requests')
    def test_cancel_saved_upload(self, requests, options):
        from ..github import cancel_saved_upload, RepositoryError

        requests.RequestException = OSError
        requests.delete.return_value.status_code = 200
        cancel_saved_upload(123, 'Boat', 'a b.txt', 'new', '')
        self.assertTrue(requests.delete.call_args.args[0].endswith('/contents/a%20b.txt'))
        self.assertEqual(requests.delete.call_args.kwargs['json']['sha'], 'new')
        requests.get.return_value.status_code = 200
        requests.get.return_value.json.return_value = {'content': 'YWJj'}
        requests.put.return_value.status_code = 200
        cancel_saved_upload(123, 'Boat', 'a b.txt', 'new', 'old')
        self.assertTrue(requests.get.call_args.args[0].endswith('/git/blobs/old'))
        self.assertEqual(requests.put.call_args.kwargs['json']['content'], 'YWJj')
        self.assertEqual(requests.put.call_args.kwargs['json']['sha'], 'new')
        requests.delete.return_value.status_code = 409
        with self.assertRaises(RepositoryError):
            cancel_saved_upload(123, 'Boat', 'a b.txt', 'new', '')

    @override_settings(GITHUB_ORG='club')
    @patch('landing_page.github.cancel_saved_upload')
    @patch('landing_page.github.sync_files', return_value={'sha': 'a' * 40})
    def test_cancel_requires_matching_upload_receipt(self, sync, undo):
        self.client.force_login(get_user_model().objects.create_user(username='editor', role='admin'))
        session = self.client.session
        session['is_admin'] = True
        session.save()
        project = Project.objects.create(files_name='Boat', github_repo_id=123)
        url = reverse('landing_page:project_files', args=[project.pk])
        upload = self.client.post(url, {'action': 'upload', 'upload_id': '1' * 32,
                                        'file': SimpleUploadedFile('a.txt', b'abc')})
        data = {'action': 'cancel', 'upload_id': '2' * 32, 'receipt': upload.json()['receipt']}
        self.assertEqual(self.client.post(url, data).status_code, 400)
        undo.assert_not_called()
        data['upload_id'] = '1' * 32
        self.assertTrue(self.client.post(url, data).json()['cancelled'])
        undo.assert_called_once_with(123, 'Boat', 'a.txt', 'a' * 40, '')
