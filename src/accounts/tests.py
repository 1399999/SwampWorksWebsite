import re
from datetime import timedelta
from unittest.mock import patch

from django.core import mail
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import EmailChallenge, User


@override_settings(ADMIN_PASSKEY='admin-test-key', CONSOLE_PASSKEY='console-test-key')
class AdminVerificationTests(TestCase):
    def setUp(self):
        self.url = reverse('accounts:admin_login')
        self.user = User.objects.create_user(username='member', email='member@example.org')
        self.client.force_login(self.user)

    def start(self):
        return self.client.post(self.url, {'passkey': 'admin-test-key'})

    def code(self):
        return re.search(r'\b\d{6}\b', mail.outbox[-1].body)[0]

    def assert_locked(self):
        self.user.refresh_from_db()
        self.assertEqual(self.user.role, 'user')
        self.assertFalse(self.client.session.get('is_admin'))

    def test_code_is_session_bound(self):
        self.client.post(self.url, {'code': '123456'})
        self.client.post(self.url, {'resend': '1'})
        self.assertFalse(mail.outbox)
        self.assertContains(self.start(), 'Verify your email')
        self.assert_locked()
        other = Client()
        other.force_login(self.user)
        other.post(self.url, {'code': self.code()})
        self.assert_locked()
        self.assertRedirects(self.client.post(self.url, {'code': self.code()}),
                             reverse('dashboard:admin'), fetch_redirect_response=False)
        self.assertTrue(self.client.session['is_admin'])
        self.assertEqual(EmailChallenge.objects.get().digest, '')

    def test_attempts_and_expiry(self):
        self.start()
        for _ in range(5):
            self.client.post(self.url, {'code': 'wrong'})
        self.client.post(self.url, {'code': self.code()})
        self.assert_locked()
        EmailChallenge.objects.update(sent_at=timezone.now() - timedelta(minutes=2))
        self.start()
        with patch('accounts.email_codes.timezone.now', return_value=timezone.now() + timedelta(minutes=11)):
            self.client.post(self.url, {'code': self.code()})
        self.assert_locked()

    @patch('accounts.email_codes.secrets.randbelow', side_effect=[123456, 234567])
    def test_resend_replaces_old_code(self, generate):
        self.start()
        self.client.post(self.url, {'resend': '1'})
        self.assertEqual(len(mail.outbox), 1)
        with patch('accounts.email_codes.timezone.now', return_value=timezone.now() + timedelta(seconds=61)):
            self.client.post(self.url, {'resend': '1'})
        self.assertEqual(len(mail.outbox), 2)
        self.client.post(self.url, {'code': '123456'})
        self.assert_locked()
        self.client.post(self.url, {'code': '234567'})
        self.assertTrue(self.client.session['is_admin'])

    def test_failed_delivery_and_missing_address(self):
        with patch('accounts.email_codes.send_mail', side_effect=OSError):
            self.assertContains(self.start(), 'could not send')
        self.user.email = ''
        self.user.save()
        self.assertContains(self.start(), 'valid email address')
        self.assertFalse(EmailChallenge.objects.exists())
        self.assert_locked()
