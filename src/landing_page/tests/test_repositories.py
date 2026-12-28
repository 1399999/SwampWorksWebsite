from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from ..models import Project


@override_settings(GITHUB_ORG='', GITHUB_APP_ID='', GITHUB_INSTALLATION_ID='', GITHUB_PRIVATE_KEY_PATH='')
class RepositoryTests(TestCase):
    @override_settings(GITHUB_INSTALLATION_ID='456')
    @patch('landing_page.github_client.requests.get')
    def test_token_validation_diagnostics(self, get):
        from ..github_client import _token_error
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
        from ..github_repositories import RepositoryError, _repository_path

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
