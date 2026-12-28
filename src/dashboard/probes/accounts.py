import re
from datetime import timedelta
from unittest.mock import patch

from django.conf import settings
from django.contrib import admin
from django.core import mail
from django.core.management import call_command
from django.utils import timezone

from accounts.models import User
from landing_page.models import ClubMeeting, Contact, Idea, Project
from .base import ScenarioCase, url


class AccountChecks(ScenarioCase):
    def test_signup(self):
        self.assertContains(self.client.post(url('accounts:login'), {'username':'member','password':'bad'}),
                            'Invalid username and/or password')
        self.client.post(url('accounts:register'), self.signup)
        self.assertEqual(int(self.client.session['_auth_user_id']), User.objects.get(username='visitor').pk)

    def test_login(self):
        self.assertEqual(self.client.get(url('dashboard:index')).status_code, 302)
        self.client.force_login(self.member)
        self.page('dashboard:index')
        self.assertEqual(self.client.get(url('accounts:login')).status_code, 302)
        self.client.get(url('accounts:logout'))
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_passkey(self):
        self.client.force_login(self.member)
        for key, expected in [('bad', False), (settings.ADMIN_PASSKEY, True)]:
            self.client.post(url('accounts:admin_login'), {'passkey':key})
            if expected:
                self.member.refresh_from_db()
                self.assertEqual(self.member.role, 'user')
                code = re.search(r'\b\d{6}\b', mail.outbox[-1].body)[0]
                self.client.post(url('accounts:admin_login'), {'code': code})
            self.member.refresh_from_db()
            self.assertEqual(self.member.role == 'admin', expected)
            self.assertEqual(bool(self.client.session.get('is_admin')), expected)

    def test_admin_access(self):
        self.client.force_login(self.member)
        self.assertEqual(self.client.get(url('dashboard:admin')).status_code, 302)
        self.client.force_login(self.actor)
        self.assertIn('member', self.page('dashboard:admin'))

    def promote(self):
        self.client.force_login(self.actor)
        self.client.post(url('dashboard:request_admin_role', self.member.pk))
        self.member.refresh_from_db()

    def test_promotion(self):
        with patch('swamp_works.notifications.send_mail', side_effect=OSError):
            self.promote()
            self.assertFalse(self.member.admin_confirmation_pending)
        self.promote()
        self.assertEqual(mail.outbox[-1].to, [self.actor.email])
        self.assertTrue(self.member.admin_confirmation_pending)
        self.member.admin_token_created -= timedelta(hours=48)
        self.assertFalse(self.member.admin_confirmation_pending)

    def test_confirmation(self):
        self.promote()
        link = next(line for line in mail.outbox[-1].body.splitlines() if line.startswith('http'))
        self.actor.role = 'user'
        self.actor.save()
        self.assertFalse(self.client.get(link).context['valid'])
        self.actor.role = 'admin'
        self.actor.save()
        self.assertTrue(self.client.post(link).context['invited'])
        self.member.refresh_from_db()
        self.assertEqual(self.member.role, 'user')
        self.assertEqual(mail.outbox[-1].to, [self.member.email])
        invitation = next(line for line in mail.outbox[-1].body.splitlines() if line.startswith('http'))
        self.assertFalse(self.client.post(invitation).context['valid'])
        self.client.force_login(self.member)
        self.assertTrue(self.client.post(invitation).context['confirmed'])
        self.assertFalse(self.client.post(invitation).context['valid'])
        self.assertFalse(self.client.get(link).context['valid'])

    def test_demotion(self):
        self.promote()
        self.client.post(url('dashboard:make_regular_user', self.member.pk))
        self.member.refresh_from_db()
        self.assertFalse(self.member.admin_confirmation_pending)
        self.member.role = 'admin'
        self.member.save()
        self.client.post(url('dashboard:make_regular_user', self.member.pk))
        self.member.refresh_from_db()
        self.assertEqual(self.member.role, 'user')

    def test_self_guard(self):
        self.client.force_login(self.actor)
        for name in ('make_regular_user', 'admin_delete_user'):
            self.client.post(url('dashboard:'+name, self.actor.pk))
        self.actor.refresh_from_db()
        self.assertTrue(self.actor.is_active and self.actor.role == 'admin')

    def test_expiry(self):
        self.member.archive(timezone.now()-timedelta(seconds=1))
        call_command('clear_meeting_history')
        self.assertFalse(User.objects.filter(pk=self.member.pk).exists())
        self.assertTrue(User.objects.filter(pk=self.actor.pk).exists())

    def test_registrations(self):
        registered = admin.site._registry[Project]
        self.assertIn('is_approved', registered.list_filter)
        self.assertEqual(len(registered.inlines), 2)
        for model in (ClubMeeting, Contact, Idea):
            self.assertTrue(admin.site.is_registered(model))
