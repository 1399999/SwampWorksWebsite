import json
import re
import tempfile
import time
from pathlib import Path
from threading import Event, Timer
from datetime import timedelta
from unittest.mock import patch

from django.core import mail
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from .checklist import SECTIONS
from .models import TestReport
from .testing import reports


class AdminTestingTests(TestCase):
    def test_console_docs(self):
        from .console_docs import GROUPS
        from .console_git import USAGE
        url = reverse('dashboard:console_docs')
        panel = self.client.get(reverse('dashboard:admin')).content.decode()
        self.assertLess(panel.index('Launch console'), panel.index('Go to docs'))
        self.assertIn(f'href="{url}"', panel)
        page = self.client.get(url)
        self.assertContains(page, 'Download all docs')
        self.assertContains(page, 'id="search"')
        saved = self.client.get(url, {'download': '1'})
        self.assertEqual(saved['Content-Disposition'], 'attachment; filename="SwampWorks-Console-Docs.html"')
        self.assertNotContains(saved, 'data-token=')
        self.assertNotContains(saved, '<script src=')
        script = '\n'.join(p.read_text(encoding='utf8') for p in
                           (Path(__file__).parent / 'static/dashboard').glob('console*.js'))
        commands = set(re.findall(r"register\('([\w-]+)", script))
        self.assertEqual(commands, {usage.split()[0] for group in GROUPS.values() for usage, _, _ in group})
        for response in (page, saved):
            for name in USAGE:
                self.assertContains(response, f'id="git-{name}"')
            for title, _ in list(SECTIONS.values())[:9]:
                self.assertContains(response, title)
        self.client.force_login(User.objects.create_user(username='member'))
        self.assertRedirects(self.client.get(url, {'download': '1'}), reverse('accounts:admin_login'),
                             fetch_redirect_response=False)

    def setUp(self):
        self.url = reverse('dashboard:run_checks')
        self.admin = User.objects.create_user(username='reviewer', role='admin', email='reviewer@example.org')
        self.client.force_login(self.admin)

    @override_settings(CONSOLE_PASSKEY='console-key', ADMIN_PASSKEY='admin-key')
    def test_console_access_and_launch(self):
        url = reverse('dashboard:admin_console')
        html = self.client.get(reverse('dashboard:admin')).content.decode()
        self.assertIn(f'href="{url}"', html)
        self.assertLess(html.index('target="_blank" rel="noopener">Launch console'), html.index('>Test all'))
        login = self.client.get(url)
        self.assertContains(login, 'Console passkey')
        self.assertNotContains(login, 'console-sections')
        for key in ('', 'wrong', 'admin-key'):
            denied = self.client.post(url, {'passkey': key})
            self.assertContains(denied, 'Incorrect console passkey')
            self.assertNotContains(denied, 'console-sections')
        challenge = self.client.post(url, {'passkey': 'console-key'})
        self.assertContains(challenge, 'Verify your email')
        self.assertNotContains(challenge, 'console-sections')
        self.assertEqual(mail.outbox[-1].to, [self.admin.email])
        code = re.search(r'\b\d{6}\b', mail.outbox[-1].body)[0]
        self.assertNotContains(self.client.post(url, {'code': 'invalid'}), 'console-sections')
        page = self.client.post(url, {'code': code})
        self.assertNotContains(self.client.post(url, {'code': code}), 'console-sections')
        self.assertIn('no-store', page['Cache-Control'])
        self.assertNotContains(page, 'console-key')
        self.assertNotContains(self.client.get(url), 'console-sections')
        self.assertContains(page, f"1399999/SwampWorksWebsite Main Commit {page.context['version']}")
        self.assertContains(page, 'id="editor"')
        self.assertContains(page, 'reviewer@swampworks')
        self.assertContains(page, '<span class="path">~</span>')
        self.assertContains(page, 'id="console-sections"')
        sections = page.context['sections']
        self.assertEqual([item['key'] for item in sections], list(SECTIONS))
        self.assertEqual(sum(item['count'] for item in sections), 98)
        self.client.force_login(User.objects.create_user(username='visitor'))
        self.assertRedirects(self.client.get(url), reverse('accounts:admin_login'), fetch_redirect_response=False)
        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 302)

    def test_console_requires_distinct_configured_key(self):
        url = reverse('dashboard:admin_console')
        for key in ('', 'admin-key'):
            with self.settings(CONSOLE_PASSKEY=key, ADMIN_PASSKEY='admin-key'):
                page = self.client.post(url, {'passkey': key})
                self.assertContains(page, 'Set CONSOLE_PASSKEY')
                self.assertNotContains(page, 'console-sections')

    @patch('dashboard.testing.execute_checks')
    def test_access(self, worker):
        self.assertEqual(self.client.get(self.url).status_code, 405)
        self.assertEqual(self.client.post(self.url, {'section': 'other'}).status_code, 400)
        self.client.force_login(User.objects.create_user(username='member'))
        self.assertEqual(self.client.post(self.url, {'section': 'all'}).status_code, 403)
        self.client.logout()
        self.assertEqual(self.client.post(self.url, {'section': 'all'}).status_code, 302)
        worker.assert_not_called()

    @patch('dashboard.testing.execute_checks')
    def test_sections(self, worker):
        outcomes = {name: True for _, rows in SECTIONS.values()
                    for _, spec in rows for name in spec.split('+')}
        outcomes.update(home=False, ui_table=None)
        def run(section, marker):
            yield 'home', outcomes['home']
            return outcomes

        worker.side_effect = run
        response = self.client.post(self.url, {'section': 'all'}).json()
        self.assertEqual(set(response), set(SECTIONS))
        self.assertEqual(sum(len(group['results']) for group in response.values()), 98)
        self.assertIsNone(response['browsing']['results'][SECTIONS['browsing'][1][0][0]])
        label = SECTIONS['navigation'][1][0][0]
        self.assertFalse(response['navigation']['results'][label])
        outcomes['home'] = True
        updated = self.client.post(self.url, {'section': 'navigation'}).json()
        self.assertTrue(updated['navigation']['results'][label])
        self.assertEqual(updated['calendar']['finished'], response['calendar']['finished'])
        page = self.client.get(reverse('dashboard:admin'))
        self.assertContains(page, 'data-check=', count=13)
        self.assertContains(page, 'testing-reports')
        self.assertContains(page, 'Debugging</h2>')
        self.assertContains(page, 'These tests may take a long time')
        self.assertContains(page, 'id="test-confirmation"', count=1)

    def test_expiry_keeps_timestamp(self):
        now = timezone.now()
        for section, days in [('navigation', 7), ('calendar', 6)]:
            TestReport.objects.create(section=section, finished=now-timedelta(days=days),
                                      results={'passed':True, 'failed':False})
        data = reports()
        self.assertEqual(data['navigation']['results'], {})
        self.assertTrue(data['navigation']['finished'])
        self.assertEqual(data['calendar']['results'], {'passed':True, 'failed':False})

    def test_isolated_worker(self):
        users = list(User.objects.values())
        response = self.client.post(self.url, {'section': 'accounts'})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(all(response.json()['accounts']['results'].values()))
        self.assertEqual(list(User.objects.values()), users)

    @patch('dashboard.testing.execute_checks')
    def test_cancel_wins_before_report_save(self, worker):
        previous = TestReport.objects.create(section='navigation', finished=timezone.now(),
                                             results={'previous': False})
        data = {'section': 'navigation', 'run_id': 'a'*32}

        def cancel(section, marker):
            yield 'home', True
            self.assertTrue(marker.exists())
            wrong = dict(data, action='cancel', run_id='b'*32)
            self.assertEqual(self.client.post(self.url, wrong).status_code, 409)
            self.assertTrue(marker.exists())
            response = self.client.post(self.url, dict(data, action='cancel'))
            self.assertTrue(response.json()['cancelling'])
            self.assertFalse(marker.exists())
            return {}

        worker.side_effect = cancel
        self.assertEqual(self.client.post(self.url, data).json(), {'cancelled': True})
        current = TestReport.objects.get()
        self.assertEqual(current.finished, previous.finished)
        self.assertEqual(current.results, previous.results)

    def test_cancel_stops_worker(self):
        from .testing import execute_checks
        with tempfile.TemporaryDirectory() as root:
            marker = Path(root) / 'running'
            marker.touch()
            timer = Timer(0.1, marker.unlink)
            timer.start()
            try:
                self.assertEqual(list(execute_checks('all', marker)), [])
            finally:
                timer.join()

    def test_live_results_before_report_is_saved(self):
        response = self.client.post(self.url, {'section': 'accounts'},
                                    HTTP_ACCEPT='application/x-ndjson')
        events = (json.loads(line) for line in response.streaming_content)
        first = next(events)
        self.assertEqual(first['section'], 'accounts')
        self.assertEqual(len(first['results']), 1)
        self.assertFalse(TestReport.objects.exists())
        remaining = list(events)
        self.assertGreater(len(remaining), 1)
        self.assertEqual(remaining[-1]['reports']['accounts']['results'], TestReport.objects.get().results)

    def test_multi_probe_rows_wait_for_success_and_fail_early(self):
        from .testing import row_results
        rows = [('feature', 'first+second')]
        self.assertEqual(row_results(rows, {'first': True}), {})
        self.assertEqual(row_results(rows, {'first': False}), {'feature': False})
        self.assertEqual(row_results(rows, {'first': True, 'second': True}), {'feature': True})

    def test_footer_on_admin_and_public_pages_for_admin_only(self):
        for name in ('dashboard:admin', 'landing_page:index', 'landing_page:projects'):
            page = self.client.get(reverse(name))
            self.assertContains(page, 'id="test-progress"', count=1)
            self.assertContains(page, 'dashboard/testing.js', count=1)
        self.client.logout()
        self.assertNotContains(self.client.get(reverse('landing_page:index')), 'id="test-progress"')

    @patch('dashboard.testing.execute_checks')
    def test_leave_admin_and_cancel_from_another_page(self, worker):
        release = Event()

        def checks(section, marker):
            yield 'home', True
            release.wait(5)
            return None

        worker.side_effect = checks
        run = {'section': 'navigation', 'run_id': 'd'*32}
        response = self.client.post(self.url, dict(run, action='launch'))
        try:
            first = json.loads(next(iter(response.streaming_content)))
            response.close()
            page = self.client.get(reverse('landing_page:index'))
            self.assertContains(page, 'id="active-test"')
            self.assertContains(page, run['run_id'])
            self.assertEqual(self.client.post(reverse('landing_page:ideas'),
                                              {'description': 'Locked'}).status_code, 423)
            self.assertEqual(self.client.get(reverse('accounts:logout')).status_code, 423)
            snapshot = self.client.post(self.url, dict(run, action='progress')).json()
            self.assertEqual(snapshot['partial']['navigation'], first['results'])
            self.assertTrue(self.client.post(self.url, dict(run, action='cancel')).json()['cancelling'])
        finally:
            release.set()
        for _ in range(50):
            state = self.client.post(self.url, dict(run, action='progress')).json()
            if state.get('cancelled'):
                break
            time.sleep(0.02)
        self.assertTrue(state.get('cancelled'))
        self.assertFalse(TestReport.objects.exists())

        self.assertEqual(self.client.post(reverse('landing_page:ideas'),
                                          {'description': 'Unlocked'}).status_code, 302)

    def test_navigation_only_during_run(self):
        from django.core.cache import cache
        from landing_page.models import Project, Idea
        from .middleware import RUN_LOCK

        other = Client()
        other.force_login(User.objects.create_user(username='another'))
        project = Project.objects.create(title='Boat', files_name='Boat', github_repo_id=1)
        files = reverse('landing_page:project_files', args=[project.pk])
        cache.set(RUN_LOCK, {'user': self.admin.pk}, timeout=30)
        self.addCleanup(cache.delete, RUN_LOCK)
        for name in ('dashboard:admin', 'landing_page:index', 'landing_page:projects'):
            self.assertEqual(self.client.get(reverse(name)).status_code, 200)
        for action in ('upload', 'delete', 'download', 'rename', 'restore', 'read'):
            self.assertEqual(self.client.post(files, {'action': action}).status_code, 423)
        self.assertEqual(self.client.get(files, {'view':'a.pdf'}).status_code, 423)
        with patch('landing_page.github.enabled', return_value=True), \
                patch('landing_page.github.sync_files', return_value=[]):
            self.assertEqual(self.client.post(files, {'action':'list'}).status_code, 200)
        self.assertEqual(self.client.post(self.url, {'section': 'all'}).status_code, 423)
        self.assertEqual(other.post(reverse('landing_page:ideas'), {'description':'Other'}).status_code, 302)
        self.assertTrue(Idea.objects.filter(description='Other').exists())

@override_settings(CONSOLE_PASSKEY='console-key', ADMIN_PASSKEY='admin-key')
class ConsoleDirectoryTests(TestCase):
    def setUp(self):
        from landing_page.models import Project
        self.client.force_login(User.objects.create_user(username='reader', role='admin', email='reader@example.org'))
        self.project = Project.objects.create(title='Boat Club', description='Test boat',
                                              technologies='Django, JS', status='completed')
        self.url = reverse('dashboard:console_source', args=[self.project.pk])

    def unlock(self):
        if not hasattr(self, 'console_context'):
            url = reverse('dashboard:admin_console')
            self.client.post(url, {'passkey': 'console-key'})
            code = re.search(r'\b\d{6}\b', mail.outbox[-1].body)[0]
            self.console_context = self.client.post(url, {'code': code}).context
        return self.console_context

    def test_project_data(self):
        from landing_page.models import Project
        self.project.images.create(image='projects/boat.png')
        self.project.members.create(name='Sam', role='Leader')
        Project.objects.create(title='Boat Club')
        directories = self.unlock()['projects']
        self.assertEqual(len({entry['name'] for entry in directories}), len(directories))
        directory = next(entry for entry in directories if entry['id'] == self.project.pk)
        self.assertEqual(directory['files'], {'title':'Boat Club', 'about':'Test boat',
                         'built':'Django, JS', 'status':'Completed'})
        self.assertEqual(directory['team'], [['Sam', 'Leader']])
        self.assertEqual(directory['images'][0]['name'], 'boat.png')
        self.assertFalse(directory['linked'])

    @patch('landing_page.github.console_tree')
    def test_blank_and_access(self, tree):
        self.assertEqual(self.client.post(self.url).status_code, 403)
        token = self.unlock()['console_token']
        self.assertEqual(self.client.post(self.url, {'token':token}).json(), {'entries':[]})
        self.client.force_login(User.objects.create_user(username='another', role='admin'))
        self.assertEqual(self.client.post(self.url, {'token':token}).status_code, 403)
        tree.assert_not_called()

    @patch('landing_page.github_client._contents_options', return_value={})
    @patch('landing_page.github_client.requests.get')
    def test_source_is_read_only(self, get, options):
        from unittest.mock import Mock
        self.project.files_name = 'Boat'
        self.project.github_repo_id = 45
        self.project.save()
        data = {'token':self.unlock()['console_token']}
        def response(payload, status=200):
            return Mock(status_code=status, json=Mock(return_value=payload))
        get.side_effect = [
            response({'message':'Git Repository is empty.'}, 409),
            response([{'commit':{'tree':{'sha':'abc'}}}]),
            response({'tree':[{'path':'lib','type':'tree'}, {'path':'lib/x.py','type':'blob'}]}),
            response({'type':'file','encoding':'base64','sha':'abc','size':2,'content':'SGk='}),
        ]
        self.assertEqual(self.client.post(self.url,data).json()['entries'], [])
        entries = self.client.post(self.url,data).json()['entries']
        self.assertEqual(entries, [{'path':'lib','directory':True},{'path':'lib/x.py','directory':False}])
        self.assertEqual(self.client.post(self.url,dict(data,path='lib/x.py')).json()['text'],'Hi')
        self.assertEqual(self.client.post(self.url,dict(data,path='../bad')).status_code,400)
        self.assertTrue(all(call.args == (45, 'Boat', 'read') for call in options.call_args_list))

    @patch('landing_page.github.read_file')
    def test_console_binary_previews(self, read):
        self.project.files_name = 'Boat'
        self.project.github_repo_id = 45
        self.project.save()
        token = self.unlock()['console_token']
        for name, content, mime in [
            ('guide.PDF', b'%PDF-1.7', 'application/pdf'),
            ('photo.png', b'\x89PNG\x00', 'image/png'),
            ('drawing.svg', b'<svg/>', 'image/svg+xml'),
            ('raw.bin', b'\x00data', 'application/octet-stream'),
            ('unknown', b'\xff', 'application/octet-stream'),
        ]:
            read.return_value = (content, 'abc')
            response = self.client.post(self.url, {'token':token, 'path':name})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response['Content-Type'], mime)
            self.assertEqual(response.content, content)
            self.assertIn('no-store', response['Cache-Control'])

    def replace(self, target, content, **fields):
        from django.core.files.uploadedfile import SimpleUploadedFile
        return self.client.post(self.url, {
            'token': self.unlock()['console_token'], 'target': target,
            'file': SimpleUploadedFile('replacement', content), **fields,
        })

    def test_console_metadata_edits(self):
        import json
        for target, old, new in [('title', 'Boat Club', 'Boat'), ('built', 'Django, JS', 'Python'),
                                 ('about', 'Test boat', 'Two lines\nhere'), ('status', 'Completed', 'Ongoing')]:
            response = self.replace(target, new.encode(), original=json.dumps(old))
            self.assertEqual(response.json(), {'text': new})
            self.assertEqual(self.replace(target, b'stale', original=json.dumps(old)).status_code, 400)
        self.assertEqual(self.replace('status', b'Unknown', original='"Ongoing"').status_code, 400)
        self.assertEqual(self.replace('is_approved', b'1').status_code, 400)
        self.project.refresh_from_db()
        self.assertEqual(self.project.title, 'Boat')
        self.assertEqual(self.project.status, 'ongoing')
        self.assertFalse(self.project.is_approved)

    def test_console_team_csv(self):
        person = User.objects.create_user(username='sam')
        self.project.members.create(name='Sam, S', role='Member', user=person)
        original = '[["Sam, S","Member"]]'
        content = b'Name,Role\r\n"Sam, S",Leader\r\n'
        self.assertEqual(self.replace('team', content + b'reader,Leader', original=original).status_code, 400)
        self.assertEqual(self.project.members.get().role, 'Member')
        response = self.replace('team', content + b'reader,Member', original=original)
        self.assertEqual(response.json(), {'team': [['Sam, S', 'Leader'], ['reader', 'Member']]})
        self.assertEqual(self.project.members.get(role='Leader').user, person)
        self.assertEqual(self.replace('team', b'Name,Role', original=original).status_code, 400)

    @patch('landing_page.github.sync_files')
    @patch('landing_page.github.read_file')
    def test_console_source_replace(self, read, sync):
        self.project.files_name = 'Boat'
        self.project.github_repo_id = 45
        self.project.save()
        sha = 'a' * 40
        read.return_value = (b'\xef\xbb\xbfHi\r\n', sha)
        response = self.client.post(self.url, {'token': self.unlock()['console_token'],
                                              'path': 'lib/test.txt', 'raw': '1'})
        self.assertEqual(response.content, read.return_value[0])
        self.assertEqual(response['X-File-Sha'], sha)
        sync.return_value = {'sha': 'b' * 40}
        self.assertEqual(self.replace('src', b'new', path='../test.txt', sha=sha).status_code, 400)
        self.assertEqual(self.replace('src', b'new', path='lib/test.txt').status_code, 400)
        sync.assert_not_called()
        self.assertEqual(self.replace('src', b'new', path='lib/test.txt', sha=sha).json(), sync.return_value)
        self.assertEqual(sync.call_args.args[2].name, 'test.txt')
        self.assertEqual(sync.call_args.args[3], sha)
        self.assertEqual(sync.call_args.kwargs, {'directory': 'lib'})

    @override_settings(STORAGES={
        'default': {'BACKEND': 'django.core.files.storage.InMemoryStorage'},
        'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
    })
    def test_console_image_replace(self):
        import io
        from PIL import Image
        image = self.project.images.create(image='projects/boat.png')
        target = f'image:{image.pk}'
        data = io.BytesIO()
        Image.new('RGB', (1, 1)).save(data, 'PNG')
        self.assertEqual(self.replace(target, b'not an image').status_code, 400)
        response = self.replace(target, data.getvalue())
        self.assertTrue(response.json()['image'].endswith('/boat.png'))
        read = self.client.post(self.url, {'token': self.unlock()['console_token'], 'target': target})
        self.assertEqual(read.content, data.getvalue())

    def test_console_root_files(self):
        import json
        from django.core.files.uploadedfile import SimpleUploadedFile
        from django.utils import timezone
        from landing_page.models import ClubMeeting, DocumentChange, Idea

        url = reverse('dashboard:console_source', args=[0])
        self.assertEqual(self.client.post(url, {'target': 'users'}).status_code, 403)
        token = self.unlock()['console_token']
        user = User.objects.get(username='reader')
        meeting = ClubMeeting.objects.create(title='Club', date='2026-12-21')
        idea = Idea.objects.create(description='Boat')
        action = DocumentChange.objects.create(user=user, document='ideas', model='idea',
                                               object_id=idea.pk, label='Add', expires_at=timezone.now())
        for target, obj, field, value in [
            ('meeting', meeting, 'title', 'Robotics'),
            ('ideas', idea, 'description', 'New boat'),
            ('users', user, 'first_name', 'Sam'),
            ('history', action, 'undone', True),
        ]:
            data = {'token': token, 'target': target}
            result = self.client.post(url, data).json()
            rows = json.loads(result['text'])
            if target == 'users':
                self.assertNotIn('password', rows[0])
                self.assertNotIn('admin_token_hash', rows[0])
            rows[0][field] = value
            data['sha'] = result['sha']
            for status in (200, 400):
                data['file'] = SimpleUploadedFile('replacement', json.dumps(rows).encode())
                response = self.client.post(url, data)
                self.assertEqual(response.status_code, status, response.content)
            obj.refresh_from_db()
            self.assertEqual(getattr(obj, field), value)

    def test_console_history_scope(self):
        from landing_page.history import change
        from landing_page.models import Idea
        actor = User.objects.get(username='reader')
        idea = Idea(description='One')
        with change(actor, 'ideas', idea, 'idea submission'):
            idea.save()
        with change(actor, 'projects', self.project, 'project edit'):
            self.project.title = 'Updated'
            self.project.save()
        url = reverse('dashboard:console_source', args=[0])
        data = {'action': 'undo', 'document': 'ideas'}
        self.assertEqual(self.client.post(url, data).status_code, 403)
        data['token'] = self.unlock()['console_token']
        self.assertEqual(self.client.post(url, data).json()['message'], 'Undid idea submission.')
        self.assertFalse(Idea.objects.exists())
        data['action'] = 'redo'
        self.client.post(url, data)
        self.assertTrue(Idea.objects.exists())
        data.update(action='undo', document='all')
        self.assertEqual(self.client.post(url, data).json()['projects'][0]['name'], 'Boat Club')
        data['action'] = 'redo'
        self.assertEqual(self.client.post(url, data).json()['projects'][0]['name'], 'Updated')

    def test_console_lists_and_rejection(self):
        url = reverse('dashboard:console_source', args=[0])
        token = self.unlock()['console_token']
        for target in ('projects', 'pending', 'approved', 'repositories', 'ideas', 'users',
                       'admins', 'meetings', 'contacts', 'teams', 'images', 'history'):
            data = self.client.post(url, {'action': 'list', 'target': target, 'token': token}).json()
            self.assertIn('rows', data)
            self.assertNotIn('password', data['columns'])
            if target == 'pending':
                self.assertEqual(data['rows'][0][0], self.project.pk)
        self.assertEqual(self.client.post(self.url, {'action': 'reject'}).status_code, 403)
        self.project.is_approved = True
        self.project.save()
        reject = {'action': 'reject', 'token': token}
        self.assertEqual(self.client.post(self.url, reject).status_code, 409)
        self.project.is_approved = False
        self.project.save()
        self.assertEqual(self.client.post(self.url, reject).json()['projects'], [])
        restored = self.client.post(url, {'action': 'undo', 'document': 'admin', 'token': token})
        self.assertEqual(restored.json()['projects'][0]['id'], self.project.pk)

    @override_settings(GITHUB_ORG='Example')
    def test_git_working_copy(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from . import console_git as git
        user = User.objects.get(username='reader')
        self.project.files_name = 'Boat'
        self.project.github_repo_id = 42
        self.project.save()
        token = self.unlock()['console_token']

        def command(*args):
            response = self.client.post(self.url, {'token': token, 'action': 'git', 'args': json.dumps(args)})
            result = response.json()
            self.assertEqual(response.status_code, 200, result)
            self.assertFalse(result.get('failed'), result)
            return result['text']

        with tempfile.TemporaryDirectory() as tmp, override_settings(CONSOLE_GIT_ROOT=tmp):
            root = git.workspace(user, 42)
            root.mkdir(parents=True)
            self.assertEqual(git.run(root, ['init', '-b', 'main'], user)[0], 0)
            (root / 'note.txt').write_bytes(b'original')
            command('add', '.')
            command('commit', '-m', 'Initial')
            command('switch', '-c', 'topic')
            data = {'token': token, 'path': 'note.txt', 'raw': '1'}
            read = self.client.post(self.url, data)
            self.assertEqual(read.content, b'original')
            data.update(target='src', sha=read['X-File-Sha'])
            for status in (200, 400):
                data['file'] = SimpleUploadedFile('replacement', b'updated')
                self.assertEqual(self.client.post(self.url, data).status_code, status)
            self.assertIn('+updated', command('diff'))
            command('add', 'note.txt')
            self.assertIn('note.txt', command('diff', '--staged', '--name-only'))
            command('commit', '-m', 'Updated')
            self.assertIn('Updated', command('log', '--oneline', '-1'))
            command('switch', 'main')
            self.assertEqual((root / 'note.txt').read_bytes(), b'original')
            command('merge', '--ff-only', 'topic')
            self.assertEqual((root / 'note.txt').read_bytes(), b'updated')
            self.assertEqual(command('status', '--short'), '')

    def test_git_arguments(self):
        from . import console_git as git
        for args in [['push', 'elsewhere'], ['push', '--force'], ['add', '../other'],
                     ['add', '.git/config'], ['config', 'x'], ['log', '--output=file'],
                     ['clone', 'https://example.org'], ['diff', '--no-index'], ['clean', '-f']]:
            with self.subTest(args=args), self.assertRaises(git.Error):
                git.parse(args)

    def test_account_selectors(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        account = User.objects.create_user(username='alex', email='alex@example.org',
                                           first_name='Alex', last_name='Chen')
        url = reverse('dashboard:console_source', args=[0])
        token = self.unlock()['console_token']
        for field, value in [('username', 'alex'), ('email', 'Alex@example.org')]:
            data = dict(token=token, target='users', lookup=field, value=value)
            result = self.client.post(url, data).json()
            rows = json.loads(result['text'])
            self.assertEqual(len(rows), 1)
            self.assertEqual((rows[0]['first_name'], rows[0]['last_name']), ('Alex', 'Chen'))
        rows[0]['email'] = 'new@example.org'
        data.update(sha=result['sha'], file=SimpleUploadedFile('users', json.dumps(rows).encode()))
        self.assertEqual(self.client.post(url, data).status_code, 200)
        account.refresh_from_db()
        self.assertEqual(account.email, 'new@example.org')
        member = self.project.members.create(name='Previous', role='Leader')
        data = dict(token=token, action='assign_member', lookup='email', value=account.email,
                    row='0', original='[["Previous","Leader"]]')
        User.objects.create_user(username='other', email=account.email)
        self.assertEqual(self.client.post(self.url, data).status_code, 400)
        data.update(lookup='username', value='alex')
        self.assertEqual(self.client.post(self.url, data).json()['team'], [['Alex Chen', 'Leader']])
        member.refresh_from_db()
        self.assertEqual(member.user, account)
