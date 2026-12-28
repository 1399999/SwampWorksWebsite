from datetime import date, timedelta

from django.test.client import RequestFactory

from accounts.forms import CustomUserCreationForm
from landing_page.models import ClubMeeting, Project
from .base import ScenarioCase, url


class PageChecks(ScenarioCase):
    def test_home(self):
        for name in ('index', 'about'):
            html = self.page(name)
            self.assertIn('View Projects', html)
            self.assertIn('Share an Idea', html)

    def test_responsive(self):
        html = self.page('ideas')
        self.assertIn('navbar-toggler', html)
        self.assertIn('id="mainNav"', html)
        self.assertIn('nav-link active', html)

    def test_menu(self):
        self.assertIn('No projects yet', self.page('index'))
        for title in ['Zulu', 'Alpha']:
            Project.objects.create(title=title, is_approved=True)
        html = self.page('index')
        self.assertLess(html.index('Alpha'), html.index('Zulu'))

    def test_badge(self):
        self.client.force_login(self.actor)
        self.assertNotIn('projects awaiting approval', self.page('index'))
        Project.objects.bulk_create([Project(title=str(i)) for i in range(100)])
        self.assertIn('99+', self.page('index'))

    def test_footer(self):
        self.assertIn('<footer', self.page('index'))
        from django.template.loader import render_to_string
        html = render_to_string('landing_page/project_files.html', request=RequestFactory().get('/'))
        self.assertNotIn('<footer', html)
        self.assertNotIn('id="mainNav"', html)

    def test_upcoming(self):
        self.assertIn('No upcoming meetings yet', self.page('index'))
        for n in (2, 1, -1):
            ClubMeeting.objects.create(title=str(n), date=date.today()+timedelta(days=n))
        response = self.client.get(url('index'))
        self.assertEqual([m.title for m in response.context['upcoming_meetings']], ['1', '2'])

    def test_calendar(self):
        for title in ('A', 'B'):
            ClubMeeting.objects.create(title=title, date=date.today())
        ctx = self.client.get(url('index')).context
        self.assertEqual(ctx['weekday_labels'][0], 'Sun')
        self.assertEqual([len(d['meetings']) for w in ctx['weeks'] for d in w if d['is_today']], [2])

    def test_months(self):
        response = self.client.get(url('index'), {'year': 2025, 'month': 13})
        self.assertEqual((response.context['year'], response.context['month']), (2026, 1))
        self.assertContains(response, 'popstate')
        self.assertContains(response, 'pushState')

    def test_validation(self):
        self.assertTrue(CustomUserCreationForm(self.signup).is_valid())
        form = CustomUserCreationForm(dict(self.signup, username='member', password2='bad', last_name=''))
        self.assertTrue({'username', 'password2', 'last_name'} <= set(form.errors))
