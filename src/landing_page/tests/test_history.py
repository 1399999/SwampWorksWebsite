from datetime import date, time, timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from ..models import ClubMeeting, DocumentChange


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
