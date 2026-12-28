import json
from unittest.mock import patch

from django.test import override_settings

from accounts.models import User
from .base import ConsoleCase


class ConsoleFileTests(ConsoleCase):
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
