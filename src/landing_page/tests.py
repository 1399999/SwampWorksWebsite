from datetime import date, time, timedelta
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import ClubMeeting, DocumentChange, Project


@override_settings(GITHUB_ORG='club')
class ApprovedProjectAccessTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='member', role='user')
        self.project = Project.objects.create(title='Boat', description='First', is_approved=True,
                                              files_name='Boat', github_repo_id=123)
        self.member = self.project.members.create(user=self.user, name='member', role='Member')
        self.edit = reverse('landing_page:edit_project', args=[self.project.pk])
        self.files = reverse('landing_page:project_files', args=[self.project.pk])
        self.client.force_login(self.user)

    def test_member_and_admin_see_same_file_controls(self):
        detail = reverse('landing_page:project_detail', args=[self.project.pk])
        admin = get_user_model().objects.create_user(username='admin', role='admin')
        for user in (self.user, admin):
            self.client.force_login(user)
            for url in (detail, self.edit):
                page = self.client.get(url)
                self.assertContains(page, 'Edit files')
                self.assertContains(page, f'href="{self.files}"')
        self.project.github_repo_id = None
        self.project.save()
        self.client.force_login(self.user)
        page = self.client.get(self.edit)
        self.assertContains(page, 'Project files')
        self.assertContains(page, 'disabled>Edit files')
        self.assertContains(page, 'no connected GitHub repository')
        self.assertNotContains(page, self.files)

    @patch('landing_page.github.sync_files', return_value={'sha': 'b' * 40})
    def test_member_can_edit_published_project_and_files(self, sync):
        from .history import available

        page = self.client.get(reverse('landing_page:projects'))
        self.assertContains(page, self.edit)
        self.assertNotContains(page, 'Delete project')
        self.assertContains(self.client.get(self.edit), self.files)
        self.assertContains(self.client.get(self.files), 'File actions')
        response = self.client.post(self.edit, {
            'title': 'Boat', 'description': 'Updated', 'status': 'completed',
            'members-TOTAL_FORMS': 1, 'members-INITIAL_FORMS': 1,
            'members-0-id': self.member.pk, 'members-0-person': self.user.pk, 'members-0-role': 'Member',
        })
        self.assertRedirects(response, reverse('landing_page:project_detail', args=[self.project.pk]))
        self.assertContains(self.client.get(response.url), self.edit)
        self.assertIsNotNone(available(self.user, f'project-{self.project.pk}', 'undo'))
        result = self.client.post(self.files, {'action': 'upload', 'sha': 'a' * 40,
                                              'file': SimpleUploadedFile('notes.txt', b'updated')})
        self.assertEqual(result.json()['sha'], 'b' * 40)
        self.assertEqual(sync.call_args.args[:2], (123, 'Boat'))
        self.client.post(reverse('landing_page:delete_project', args=[self.project.pk]))
        self.project.refresh_from_db()
        self.assertTrue(self.project.is_approved)
        self.assertEqual(self.project.description, 'Updated')

    @patch('landing_page.github.sync_files')
    def test_removed_member_and_guest_cannot_edit(self, sync):
        self.member.user = None
        self.member.save()
        for logged_in in (True, False):
            if not logged_in:
                self.client.logout()
            self.assertNotContains(self.client.get(reverse('landing_page:projects')), self.edit)
            detail = reverse('landing_page:project_detail', args=[self.project.pk])
            self.assertNotContains(self.client.get(detail), self.files)
            self.assertEqual(self.client.get(self.edit).status_code, 302)
            self.assertEqual(self.client.post(self.files, {'action': 'list'}).status_code, 302)
            self.client.post(reverse('landing_page:update_project_status', args=[self.project.pk]),
                             {'status': 'completed'})
        sync.assert_not_called()
        self.project.refresh_from_db()
        self.assertEqual(self.project.status, 'ongoing')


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
        from .github import compare_versions, file_history, restore_file, RepositoryError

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
        from .github import read_text_file, RepositoryError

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
        from .github import cancel_saved_upload, sync_files, RepositoryError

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
        from .github import cancel_saved_upload, RepositoryError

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

    @override_settings(GITHUB_INSTALLATION_ID='456')
    @patch('landing_page.github_client.requests.get')
    def test_token_validation_diagnostics(self, get):
        from .github_client import _token_error
        response = Mock(status_code=422)
        response.json.return_value = {'message': 'Validation Failed', 'errors': ['Invalid repository ID']}
        get.return_value.status_code = 200
        info = {'permissions': {}, 'repository_selection': 'selected'}
        get.return_value.json.return_value = info
        self.assertIn('permission: none', _token_error(response, 'jwt', 'Boat', 'read'))
        info['permissions']['contents'] = 'read'
        self.assertIn('permission: read', _token_error(response, 'jwt', 'Boat', 'write'))
        self.assertIn('selected repositories', _token_error(response, 'jwt', 'Boat', 'read'))
        info['repository_selection'] = 'all'
        self.assertIn('Invalid repository ID', _token_error(response, 'jwt', 'Boat', 'read'))

    @override_settings(GITHUB_ORG='club', STORAGES={
        'default': {'BACKEND': 'django.core.files.storage.InMemoryStorage'},
        'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
    })
    @patch('landing_page.views.notify_project')
    @patch('landing_page.github.create_repository', return_value=456)
    def test_create_repository_and_submit_for_approval(self, create, notify):
        from io import BytesIO
        from PIL import Image

        self.client.force_login(get_user_model().objects.create_user(username='submitter'))
        projects = reverse('landing_page:projects')
        page = self.client.get(projects)
        url = page.context['files_url']
        token = page.context['files_draft']
        data = {'files_name': 'Boat'}
        data['confirm'] = self.client.post(url, data).context['confirmation']
        self.assertRedirects(self.client.post(url, data), url)
        self.assertNotContains(self.client.get(projects), token)
        form = {'title': 'Boat', 'description': 'Prototype', 'draft': token,
                'members-TOTAL_FORMS': 0, 'members-INITIAL_FORMS': 0}
        self.assertContains(self.client.post(projects, form), 'Project not submitted')
        photo = BytesIO()
        Image.new('RGB', (2, 2)).save(photo, 'PNG')
        form['new_images'] = SimpleUploadedFile('boat.png', photo.getvalue(), 'image/png')
        self.assertEqual(self.client.post(projects, form).status_code, 302)
        project = Project.objects.get(github_repo_id=456, is_approved=False)
        self.assertEqual(project.files_name, 'Boat')
        self.assertNotIn(456, self.client.session.values())
        self.client.force_login(get_user_model().objects.create_user(username='reviewer', role='admin'))
        self.assertIn(project, self.client.get(reverse('dashboard:admin')).context['pending_projects'])

    @override_settings(GITHUB_ORG='club', GITHUB_APP_ID='123', GITHUB_INSTALLATION_ID='456',
                       GITHUB_PRIVATE_KEY_PATH='test.pem')
    @patch('landing_page.github_repositories.cache.add', return_value=True)
    @patch('landing_page.github_client.requests.post')
    @patch('landing_page.github_client.requests.get')
    def test_create_private_repository_on_confirmation(self, get, post, cache_add):
        get.return_value.status_code = 200
        get.return_value.json.return_value = {'account': {'login': 'club', 'type': 'Organization'}}
        self.client.force_login(get_user_model().objects.create_user(username='student'))
        url = self.client.get(reverse('landing_page:projects')).context['files_url']
        review = self.client.post(url, {'files_name': 'MyProject'})
        self.assertContains(review, 'club/MyProject')
        post.assert_not_called()
        auth = Mock(status_code=201)
        auth.json.return_value = {'token': 'installation-token'}
        created = Mock(status_code=201)
        created.json.return_value = {'id': 789}
        post.side_effect = [auth, Mock(status_code=422), auth, created]
        data = {'files_name': 'MyProject', 'confirm': review.context['confirmation']}
        signer = Mock()
        signer.encode.return_value = 'app-token'
        with patch.dict('sys.modules', jwt=signer), patch('landing_page.github_client.Path.read_bytes', return_value=b'key'):
            self.assertContains(self.client.post(url, data), 'GitHub rejected')
            self.assertContains(self.client.get(url), 'Name your project files')
            self.assertRedirects(self.client.post(url, data), url)
            self.client.post(url, data)
        self.assertEqual(post.call_count, 4)
        self.assertEqual(post.call_args_list[0].args[0], 'https://api.github.com/app/installations/456/access_tokens')
        self.assertEqual(post.call_args_list[0].kwargs['json'], {
            'permissions': {'repository_creation': 'write'},
        })
        self.assertEqual(post.call_args.args[0], 'https://api.github.com/orgs/club/repos')
        self.assertEqual(post.call_args.kwargs['headers']['Authorization'], 'Bearer installation-token')
        self.assertEqual(post.call_args.kwargs['json'], {'name': 'MyProject', 'private': True, 'auto_init': True})
        with patch('landing_page.github.sync_files', return_value={'sha': 'a' * 40}) as sync:
            response = self.client.post(url, {'action': 'upload', 'file': SimpleUploadedFile('x', b'x')})
            self.assertEqual(response.json()['sha'], 'a' * 40)
            self.assertEqual(sync.call_args.args[:2], (789, 'MyProject'))

    @override_settings(GITHUB_ORG='club', GITHUB_INSTALLATION_ID='456')
    @patch('landing_page.github_client._app_token', return_value='app')
    @patch('landing_page.github_client.requests')
    def test_file_sync(self, requests, app_token):
        requests.RequestException = OSError
        self.client.force_login(get_user_model().objects.create_user(username='viewer'))
        project = Project.objects.create(files_name='Linked', github_repo_id=789)
        url = reverse('landing_page:project_files', args=[project.pk])
        self.assertEqual(self.client.post(url, {'action': 'list'}).status_code, 302)
        requests.post.assert_not_called()
        self.client.force_login(get_user_model().objects.create_user(username='editor', role='admin'))
        session = self.client.session
        session['is_admin'] = True
        session.save()
        requests.post.return_value.status_code = 201
        requests.post.return_value.json.return_value = {'token': 'scoped'}
        requests.get.return_value.status_code = 404
        requests.get.return_value.json.return_value = {'message': 'This repository is empty.'}
        self.assertEqual(self.client.post(url, {'action': 'list'}).json()['files'], [])
        requests.get.return_value.status_code = 200
        entry = dict(name='a #.bin', size=2, sha='a' * 40)
        old_date = '2026-01-02T15:00:00Z'
        new_date = '2026-03-05T16:30:00Z'
        requests.get.return_value.json.side_effect = [
            [dict(entry, type='file'), {'type': 'dir'}],
            [{'commit': {'committer': {'date': old_date}}}],
        ]
        self.assertEqual(self.client.post(url, {'action': 'list'}).json()['files'], [dict(entry, date_added=old_date)])
        self.assertEqual(requests.get.call_args.kwargs['params'], {'path': entry['name'], 'per_page': 1})
        requests.put.return_value.status_code = 200
        requests.put.return_value.json.return_value = {
            'content': {'sha': 'b' * 40}, 'commit': {'committer': {'date': new_date}}}
        data = {'action': 'upload', 'sha': entry['sha'], 'repo_id': '123',
                'file': SimpleUploadedFile(entry['name'], b'\x00\xff')}
        self.assertEqual(self.client.post(url, data).json(), {'sha': 'b' * 40, 'date_added': new_date})
        self.assertEqual(requests.post.call_args.kwargs['json'],
                         {'repository_ids': [789], 'permissions': {'contents': 'write'}})
        self.assertEqual(requests.put.call_args.args[0], 'https://api.github.com/repos/club/Linked/contents/a%20%23.bin')
        body = requests.put.call_args.kwargs['json']
        self.assertEqual(body['content'], 'AP8=')
        self.assertEqual(body['sha'], entry['sha'])
        requests.get.return_value.json.side_effect = [[dict(entry, type='file', sha='b' * 40)]]
        self.assertEqual(self.client.post(url, {'action': 'list'}).json()['files'][0]['date_added'], new_date)
        requests.put.return_value.status_code = 409
        data['file'] = SimpleUploadedFile(entry['name'], b'new')
        self.assertEqual(self.client.post(url, data).status_code, 400)

    @patch('landing_page.github_client.requests.get')
    def test_personal_installation_requires_matching_owner(self, get):
        from .github_repositories import RepositoryError, _repository_path

        get.return_value.status_code = 200
        get.return_value.json.return_value = {'account': {'login': '123456', 'type': 'User'}}
        self.assertEqual(_repository_path('456', 'jwt', '123456'), '/user/repos')
        with self.assertRaisesMessage(RepositoryError, 'GITHUB_ORG'):
            _repository_path('456', 'jwt', 'another-owner')

    @override_settings(GITHUB_ORG='club')
    @patch('landing_page.github.create_repository')
    def test_existing_project_cannot_create_or_link_repository(self, create):
        self.client.force_login(get_user_model().objects.create_user(username='owner', role='admin'))
        session = self.client.session
        session['is_admin'] = True
        session.save()
        project = Project.objects.create(title='Old Project')
        url = reverse('landing_page:project_files', args=[project.pk])
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.post(url, {'files_name': 'Archive'}).status_code, 404)
        project.files_name = 'Archive'
        project.save()
        self.assertEqual(self.client.post(url, {'action': 'link'}).status_code, 404)
        project.refresh_from_db()
        self.assertIsNone(project.github_repo_id)
        create.assert_not_called()

    def test_confirmation_locks_only_this_draft(self):
        self.client.force_login(get_user_model().objects.create_user(username='member'))
        projects = reverse('landing_page:projects')
        url = self.client.get(projects).context['files_url']
        self.assertContains(self.client.get(url), 'Name your project files')
        self.assertNotContains(self.client.post(url, {'files_name': '  '}), 'File actions')
        review = self.client.post(url, {'files_name': 'MyProject'})
        self.assertContains(review, 'Are you sure about that?')
        self.assertNotContains(review, 'File actions')
        data = {'files_name': 'MyProject', 'confirm': review.context['confirmation']}
        self.assertRedirects(self.client.post(url, data), url)
        self.assertContains(self.client.get(url), 'File actions')
        self.client.post(url, {'files_name': 'Other'})
        self.assertIn('MyProject', self.client.session.values())
        other = self.client.get(projects).context['files_url']
        self.assertContains(self.client.get(other), 'Name your project files')


class CalendarHistoryTests(TestCase):
    def setUp(self):
        self.login_admin('one')
        self.meeting = ClubMeeting.objects.create(
            title='Club', date=date.today(), time=time(15, 30), description='Details',
        )
        self.entry = self.remove(self.meeting)

    def login_admin(self, name):
        self.client.force_login(get_user_model().objects.create_user(username=name, role='admin'))

    def remove(self, meeting):
        self.client.post(reverse('landing_page:delete_meeting', args=[meeting.pk]))
        return DocumentChange.objects.latest('pk')

    def act(self, action, entry):
        return self.client.post(reverse('landing_page:apply_change', args=['calendar', action, entry.pk]))

    def test_round_trip(self):
        self.assertFalse(ClubMeeting.objects.exists())
        self.assertContains(self.client.get(reverse('landing_page:index')), 'formaction="' +
                            reverse('landing_page:apply_change', args=['calendar', 'undo', self.entry.pk]) + '"')
        self.act('undo', self.entry)
        self.assertEqual(ClubMeeting.objects.get().created_at, self.meeting.created_at)
        self.assertEqual(ClubMeeting.objects.get().time, self.meeting.time)
        self.act('redo', self.entry)
        self.assertFalse(ClubMeeting.objects.exists())
        self.act('undo', self.entry)
        self.assertTrue(ClubMeeting.objects.filter(pk=self.meeting.pk).exists())

    def test_stack_and_branch(self):
        other = ClubMeeting.objects.create(title='Second', date=date.today())
        second = self.remove(other)
        self.act('undo', self.entry)
        self.assertFalse(ClubMeeting.objects.exists())
        self.act('undo', second)
        self.act('undo', self.entry)
        self.act('redo', self.entry)
        self.assertEqual(ClubMeeting.objects.get(), other)
        self.remove(other)
        self.assertFalse(DocumentChange.objects.filter(pk=second.pk).exists())

    def test_expired_redo_preserves_meeting(self):
        self.act('undo', self.entry)
        DocumentChange.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        self.act('redo', self.entry)
        self.assertFalse(DocumentChange.objects.exists())
        self.assertEqual(ClubMeeting.objects.get(), self.meeting)

    def test_other_admin_cannot_undo(self):
        self.login_admin('two')
        self.act('undo', self.entry)
        self.assertFalse(ClubMeeting.objects.exists())


class HistoryVisibilityTests(TestCase):
    def test_navbar_history_visibility(self):
        url = reverse('landing_page:index')
        controls = ('aria-keyshortcuts="Control+Z"', 'aria-keyshortcuts="Control+Y"',
                    'document-history.js')
        guest = self.client.get(url)
        for control in controls:
            self.assertNotContains(guest, control)
        for role in ('user', 'admin'):
            with self.subTest(role=role):
                self.client.force_login(get_user_model().objects.create_user(username=role, role=role))
                response = self.client.get(url)
                for control in controls:
                    self.assertContains(response, control)


class DocumentTests(TestCase):
    def setUp(self):
        self.actor = get_user_model().objects.create_user(
            username='editor', email='editor@example.com', role='admin',
        )
        self.client.force_login(self.actor)

    def act(self, entry, action='undo', document=None):
        return self.client.post(reverse('landing_page:apply_change', args=[
            document or entry.document, action, entry.pk,
        ]))

    def test_cross_page_history(self):
        from .models import Contact
        contacts = reverse('landing_page:contact')
        self.client.post(contacts, {'name': 'Alex', 'role': 'Leader', 'email': 'alex@example.com'})
        first = DocumentChange.objects.get()
        meeting = ClubMeeting.objects.create(title='Club', date=date.today())
        self.client.post(reverse('landing_page:delete_meeting', args=[meeting.pk]))
        second = DocumentChange.objects.latest('pk')
        page = self.client.get(contacts)
        for scope, entry in [('contact', first), ('all', second)]:
            self.assertContains(page, reverse('landing_page:apply_change', args=[scope, 'undo', entry.pk]))
        self.act(first, document='all')
        self.assertTrue(Contact.objects.filter(pk=first.object_id).exists())
        calendar = reverse('landing_page:index') + meeting.date.strftime('?year=%Y&month=%m#calendar-section')
        self.assertEqual(self.act(second, document='all').url, calendar)
        day = f'day-{meeting.date.day}'
        page = self.client.get(calendar)
        self.assertContains(page, f'data-highlight="{day}"')
        self.assertContains(page, f'data-history-target="{day}"')
        self.assertNotContains(self.client.get(calendar), 'data-highlight=')
        self.assertEqual(self.act(first, document='all').url, contacts)
        self.assertFalse(Contact.objects.filter(pk=first.object_id).exists())
        self.assertEqual(self.act(first, 'redo', 'all').url, contacts)
        page = self.client.get(contacts)
        self.assertContains(page, f'data-highlight="contact-{first.object_id}"')
        self.assertContains(page, f'data-history-target="contact-{first.object_id}"')
        self.assertEqual(self.act(second, 'redo', 'all').url, calendar)
        self.assertFalse(ClubMeeting.objects.filter(pk=meeting.pk).exists())

    def test_document_isolation(self):
        from .models import Idea
        self.actor.role = 'user'
        self.actor.save()
        url = reverse('landing_page:ideas')
        self.client.post(url, {'description': 'Idea'})
        entry = DocumentChange.objects.get()
        self.assertContains(self.client.get(url), 'Undo idea submission')
        self.assertNotContains(self.client.get(reverse('landing_page:index')), 'Undo idea submission')
        self.act(entry, document='calendar')
        self.assertTrue(Idea.objects.exists())
        self.act(entry)
        self.assertFalse(Idea.objects.exists())
        self.assertNotContains(self.client.get(url), 'data-highlight=')
        self.assertContains(self.client.get(url), 'Redo idea submission')
        self.act(entry, 'redo')
        self.assertEqual(Idea.objects.get().description, 'Idea')

    def test_contact_stack_and_conflict(self):
        from .models import Contact
        details = {'name': 'Alex', 'role': 'Leader', 'email': 'alex@example.com'}
        self.client.post(reverse('landing_page:contact'), details)
        person = Contact.objects.get(email=details['email'])
        self.client.post(reverse('landing_page:edit_contact', args=[person.pk]),
                         dict(details, name='Casey'))
        edit = DocumentChange.objects.latest('pk')
        self.client.post(reverse('landing_page:delete_contact', args=[person.pk]))
        deletion = DocumentChange.objects.latest('pk')
        self.act(deletion)
        person.refresh_from_db()
        self.assertEqual(person.name, 'Casey')
        self.act(edit)
        person.refresh_from_db()
        self.assertEqual(person.name, 'Alex')
        self.client.post(reverse('landing_page:ideas'), {'description': 'Different page'})
        self.act(edit, 'redo')
        person.refresh_from_db()
        self.assertEqual(person.name, 'Casey')
        person.name = 'Someone else edited this'
        person.save()
        self.act(edit)
        self.assertEqual(Contact.objects.get(pk=person.pk).name, person.name)

    def test_project_relations_and_moderation(self):
        from .models import Project
        project = Project.objects.create(title='Widget', description='Version one')
        member = project.members.create(user=self.actor, name='editor', role='Leader')
        image = project.images.create(image='projects/test.png')
        self.client.post(reverse('landing_page:edit_project', args=[project.pk]), {
            'title': 'Widget', 'description': 'Version two', 'status': 'completed',
            'members-TOTAL_FORMS': 1, 'members-INITIAL_FORMS': 1,
            'members-0-id': member.pk, 'members-0-person': self.actor.pk,
            'members-0-role': 'Member', 'delete_images': [image.pk],
        })
        edit = DocumentChange.objects.get()
        self.assertEqual(edit.document, f'project-{project.pk}')
        self.assertFalse(project.images.exists())
        self.act(edit)
        self.assertEqual(project.images.get().image.name, image.image.name)
        self.assertEqual(project.members.get().role, 'Leader')
        self.act(edit, 'redo')
        self.assertEqual(project.members.get().role, 'Member')
        self.client.post(reverse('landing_page:approve_project', args=[project.pk]))
        approval = DocumentChange.objects.latest('pk')
        self.act(edit)
        project.refresh_from_db()
        self.assertTrue(project.is_approved)
        self.act(approval)
        project.refresh_from_db()
        self.assertFalse(project.is_approved)
        self.client.post(reverse('landing_page:reject_project', args=[project.pk]))
        self.assertFalse(Project.objects.exists())
        self.act(DocumentChange.objects.latest('pk'))
        self.assertEqual(project.members.get().user, self.actor)

    def test_account_archive(self):
        user = get_user_model().objects.create_user(username='member')
        project = Project.objects.create(title='Boat', is_approved=True)
        member = project.members.create(user=user, name='Archived Member', role='Member')
        project.members.create(name='Legacy Member', role='Member')
        detail = reverse('landing_page:project_detail', args=[project.pk])
        self.client.post(reverse('dashboard:admin_delete_user', args=[user.pk]))
        user.refresh_from_db()
        self.assertFalse(user.is_active)
        self.assertNotContains(self.client.get(detail), member.name)
        self.assertContains(self.client.get(detail), 'Legacy Member')
        self.assertNotContains(self.client.get(reverse('landing_page:projects')), member.name)
        edit = self.client.get(reverse('landing_page:edit_project', args=[project.pk]))
        self.assertEqual(edit.context['member_formset'].initial_form_count(), 1)
        entry = DocumentChange.objects.get()
        self.assertNotIn('password', entry.before)
        self.act(entry)
        user.refresh_from_db()
        self.assertTrue(user.is_active)
        self.assertContains(self.client.get(detail), member.name)
        self.assertEqual(project.members.get(user=user).pk, member.pk)
        self.act(entry, 'redo')
        self.assertNotContains(self.client.get(detail), member.name)
        get_user_model().objects.filter(pk=user.pk).update(delete_after=timezone.now())
        DocumentChange.purge_expired()
        self.assertFalse(get_user_model().objects.filter(pk=user.pk).exists())
        self.assertEqual(project.members.get().name, 'Legacy Member')

    def test_admin_role_requires_confirmation(self):
        from django.core import mail
        from urllib.parse import urlsplit
        user = get_user_model().objects.create_user(username='second', role='admin', email='second@example.org')
        self.client.post(reverse('dashboard:make_regular_user', args=[user.pk]))
        entry = DocumentChange.objects.get()
        self.act(entry)
        user.refresh_from_db()
        self.assertEqual(user.role, 'user')
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [self.actor.email])
        def confirm_message(client, message):
            link = next(line for line in message.body.splitlines() if line.startswith('http'))
            return client.post(urlsplit(link).path)

        self.assertTrue(confirm_message(self.client, mail.outbox[0]).context['invited'])
        user.refresh_from_db()
        self.assertEqual(user.role, 'user')
        self.assertEqual(len(mail.outbox), 2)
        self.assertEqual(mail.outbox[1].to, [user.email])
        recipient = self.client_class()
        recipient.force_login(user)
        self.assertTrue(confirm_message(recipient, mail.outbox[1]).context['confirmed'])
        user.refresh_from_db()
        self.assertEqual(user.role, 'admin')
        self.act(entry, 'redo')
        user.refresh_from_db()
        self.assertEqual(user.role, 'user')

    def test_account_creation(self):
        self.client.post(reverse('dashboard:admin'), {
            'username': 'newuser', 'first_name': 'Sam', 'last_name': 'River',
            'email': 'sam@example.com', 'password1': 'Example-test-8174',
            'password2': 'Example-test-8174',
        })
        entry = DocumentChange.objects.get()
        self.act(entry)
        self.assertFalse(get_user_model().objects.get(username='newuser').is_active)
        self.act(entry, 'redo')
        self.assertTrue(get_user_model().objects.get(username='newuser').is_active)

    def test_meeting_creation(self):
        self.client.post(reverse('landing_page:index'), {
            'title': 'Club', 'date': '2026-11-01', 'time': '17:30',
        })
        entry = DocumentChange.objects.get()
        self.act(entry)
        self.assertFalse(ClubMeeting.objects.exists())
        self.act(entry, 'redo')
        self.assertEqual(ClubMeeting.objects.get().time, time(17, 30))

    def test_project_submission_status_and_delete(self):
        from io import BytesIO
        from PIL import Image
        from django.core.files.uploadedfile import SimpleUploadedFile
        from .models import Project

        photo = BytesIO()
        Image.new('RGB', (2, 2)).save(photo, 'PNG')
        with self.settings(STORAGES={
            'default': {'BACKEND': 'django.core.files.storage.InMemoryStorage'},
            'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
        }):
            self.client.post(reverse('landing_page:projects'), {
                'title': 'Boat', 'description': 'Prototype',
                'new_images': SimpleUploadedFile('boat.png', photo.getvalue(), 'image/png'),
                'members-TOTAL_FORMS': 1, 'members-INITIAL_FORMS': 0,
                'members-0-person': self.actor.pk, 'members-0-role': 'Leader',
            })
            entry = DocumentChange.objects.get()
            self.act(entry)
            self.assertFalse(Project.objects.exists())
            self.act(entry, 'redo')
            project = Project.objects.get()
            self.assertEqual(project.images.get().image.read(), photo.getvalue())
            self.client.post(reverse('landing_page:update_project_status', args=[project.pk]),
                             {'status': 'completed'})
            status = DocumentChange.objects.latest('pk')
            self.client.post(reverse('landing_page:delete_project', args=[project.pk]))
            self.assertFalse(Project.objects.exists())
            self.act(DocumentChange.objects.latest('pk'))
            self.assertEqual(Project.objects.get().status, 'completed')
            self.act(status)
            self.assertEqual(Project.objects.get().status, 'ongoing')
