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
        with patch('swamp_works.notifications.send_mail', side_effect=OSError):
            self.assertContains(self.start(), 'could not send')
        self.user.email = ''
        self.user.save()
        self.assertContains(self.start(), 'valid email address')
        self.assertFalse(EmailChallenge.objects.exists())
        self.assert_locked()


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class PasswordResetTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='alex', first_name='Alex', last_name='Chen', password='Old-test-231!',
            email=f'{self._testMethodName}@example.org',
        )
        self.url = reverse('accounts:password_reset')

    def request_link(self):
        self.assertRedirects(self.client.post(self.url, {'email': self.user.email}),
                             reverse('accounts:password_reset_done'))
        self.assertEqual(mail.outbox[0].to, [self.user.email])
        return next(line for line in mail.outbox[0].body.splitlines() if line.startswith('http'))

    def test_reset_password_and_reject_reuse(self):
        self.assertContains(self.client.get(reverse('accounts:login')), self.url)
        self.assertContains(self.client.get(self.url), 'Send reset link')
        link = self.request_link()
        self.client.post(self.url, {'email': self.user.email.upper()})
        self.assertEqual(len(mail.outbox), 1)
        form = self.client.get(link, follow=True)
        self.assertContains(form, 'Choose a new password')
        password = 'Replaced-621!test'
        response = self.client.post(form.request['PATH_INFO'], {
            'new_password1': password, 'new_password2': password,
        })
        self.assertRedirects(response, reverse('accounts:password_reset_complete'))
        self.assertContains(self.client.get(link), 'no longer valid')
        self.assertFalse(self.client.login(username='alex', password='Old-test-231!'))
        self.assertTrue(self.client.login(username='alex', password=password))

    def test_archived_and_unknown(self):
        link = self.request_link()
        self.user.archive(timezone.now() + timedelta(hours=1))
        self.assertContains(self.client.get(link), 'no longer valid')
        for email in ['missing@example.org', self.user.email]:
            self.assertRedirects(self.client.post(self.url, {'email': email}),
                                 reverse('accounts:password_reset_done'))
        self.assertEqual(len(mail.outbox), 1)

    def test_expiry(self):
        link = self.request_link()
        with self.settings(PASSWORD_RESET_TIMEOUT=-1):
            self.assertContains(self.client.get(link), 'no longer valid')

    def test_admin_full_name_column(self):
        self.client.force_login(User.objects.create_user(username='owner', role='admin'))
        page = self.client.get(reverse('dashboard:admin'))
        self.assertContains(page, '<th>Full name</th>')
        self.assertContains(page, '<td>Alex Chen</td>')
