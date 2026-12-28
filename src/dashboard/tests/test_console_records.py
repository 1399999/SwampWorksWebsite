import json

from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from .base import ConsoleCase


class ConsoleRecordTests(ConsoleCase):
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
