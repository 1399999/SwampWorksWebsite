import json

from django.urls import reverse

from accounts.models import User
from .base import ConsoleCase


class ConsoleAccountTests(ConsoleCase):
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
