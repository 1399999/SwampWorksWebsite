import re

from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import User


@override_settings(CONSOLE_PASSKEY='console-key', ADMIN_PASSKEY='admin-key')
class ConsoleCase(TestCase):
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

    def replace(self, target, content, **fields):
        from django.core.files.uploadedfile import SimpleUploadedFile
        return self.client.post(self.url, {
            'token': self.unlock()['console_token'], 'target': target,
            'file': SimpleUploadedFile('replacement', content), **fields,
        })
