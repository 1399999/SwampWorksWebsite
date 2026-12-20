import json
from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from .checklist import SECTIONS
from .models import TestReport
from .testing import reports


class AdminTestingTests(TestCase):
    def setUp(self):
        self.url = reverse('dashboard:run_checks')
        self.admin = User.objects.create_user(username='reviewer', role='admin')
        self.client.force_login(self.admin)

    @patch('dashboard.testing.subprocess.run')
    def test_access(self, worker):
        self.assertEqual(self.client.get(self.url).status_code, 405)
        self.assertEqual(self.client.post(self.url, {'section': 'other'}).status_code, 400)
        self.client.force_login(User.objects.create_user(username='member'))
        self.assertEqual(self.client.post(self.url, {'section': 'all'}).status_code, 403)
        self.client.logout()
        self.assertEqual(self.client.post(self.url, {'section': 'all'}).status_code, 302)
        worker.assert_not_called()

    @patch('dashboard.testing.subprocess.run')
    def test_sections(self, worker):
        outcomes = {name: True for _, rows in SECTIONS.values()
                    for _, spec in rows for name in spec.split('+')}
        outcomes.update(home=False, ui_table=None)
        worker.return_value.stdout = json.dumps(outcomes)
        response = self.client.post(self.url, {'section': 'all'}).json()
        self.assertEqual(set(response), set(SECTIONS))
        self.assertEqual(sum(len(group['results']) for group in response.values()), 98)
        self.assertIsNone(response['browsing']['results'][SECTIONS['browsing'][1][0][0]])
        label = SECTIONS['navigation'][1][0][0]
        self.assertFalse(response['navigation']['results'][label])
        worker.return_value.stdout = json.dumps(dict(outcomes, home=True))
        updated = self.client.post(self.url, {'section': 'navigation'}).json()
        self.assertTrue(updated['navigation']['results'][label])
        self.assertEqual(updated['calendar']['finished'], response['calendar']['finished'])
        page = self.client.get(reverse('dashboard:admin'))
        self.assertContains(page, 'data-check=', count=13)
        self.assertContains(page, 'testing-reports')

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
