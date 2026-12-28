from datetime import timedelta

from django.conf import settings
from django.core import mail
from django.test.client import RequestFactory
from django.utils import timezone

from accounts.models import User
from landing_page import views
from landing_page.forms import ProjectForm, ProjectMemberFormSet, user_name_choices
from landing_page.models import Contact, Idea, Project
from .base import ScenarioCase, url


class ProjectChecks(ScenarioCase):
    def test_listing(self):
        for status in ('ongoing', 'completed'):
            p = Project.objects.create(title=status, status=status, is_approved=True)
            self.assertIn(url('project_detail', p.pk), self.page('projects'))
            self.page('project_detail', p.pk)

    def test_cards(self):
        p = Project.objects.create(title='Boat', technologies='Python', is_approved=True)
        p.members.create(name='Sam', role='Leader')
        for i in range(2):
            p.images.create(image=f'{i}.png')
        html = self.page('projects')
        for label in ('Python', 'Sam', 'carousel-control-next'):
            self.assertIn(label, html)

    def test_photo(self):
        self.assertIn('new_images', ProjectForm({'title':'Boat','description':'Blue'}).errors)
        self.client.post(url('projects'), {'title':'Boat'})
        self.assertFalse(Project.objects.exists())

    def test_team(self):
        User.objects.update(first_name='Jo')
        self.assertIn((str(self.member.pk), 'Jo (member)'), user_name_choices())
        self.client.force_login(self.member)
        from django.contrib.staticfiles import finders
        from pathlib import Path
        script = 'landing_page/js/team-members.js'
        self.assertIn(script + '?v=', self.page('projects'))
        self.assertIn('ArrowDown', Path(finders.find(script)).read_text(encoding='utf8'))

    def test_rows(self):
        p = Project.objects.create(title='Boat')
        p.members.create(user=self.member, name='Sam', role='Member')
        self.client.force_login(self.member)
        html = self.page('edit_project', p.pk)
        self.assertIn('landing_page/js/team-members.js?v=', html)
        self.assertIn('members-0-DELETE', html)
        self.assertIn('members-TOTAL_FORMS', html)

    def test_members(self):
        for person, role in [(self.actor, 'Member'), (self.member, 'Leader')]:
            form = ProjectMemberFormSet({'members-TOTAL_FORMS':2,'members-INITIAL_FORMS':0,
                'members-0-person':str(self.actor.pk),'members-0-role':'Leader',
                'members-1-person':str(person.pk),'members-1-role':role})
            self.assertTrue(form.non_form_errors())

    def test_notification(self):
        views.notify_project(RequestFactory().get('/'), Project(title='Test'))
        self.assertIn(url('dashboard:admin'), mail.outbox[-1].body)
        self.assertEqual(mail.outbox[-1].to, [settings.ADMIN_EMAIL])

    def test_pending(self):
        p = Project.objects.create(title='Boat')
        self.assertEqual(self.client.get(url('project_detail', p.pk)).status_code, 404)
        p.members.create(user=self.member, name='Sam', role='Member')
        for user in (self.member, self.actor):
            self.client.force_login(user)
            self.page('project_detail', p.pk)

    def test_approval(self):
        p = Project.objects.create(title='Boat')
        self.client.force_login(self.actor)
        self.client.post(url('approve_project', p.pk))
        p.refresh_from_db()
        self.assertTrue(p.is_approved and p.admin_approved_at)
        self.assertEqual(p.admin_approved_by, self.actor)

    def test_ideas(self):
        earlier = Idea.objects.create(description='Earlier')
        Idea.objects.filter(pk=earlier.pk).update(created_at=timezone.now()-timedelta(days=1))
        Idea.objects.create(description='Later\nSecond')
        html = self.page('ideas')
        self.assertLess(html.index('Later<br>Second'), html.index('Earlier'))

    def test_publish(self):
        for user in (None, self.member):
            if user:
                self.client.force_login(user)
            self.client.post(url('ideas'), {'description':'Launch'})
            self.assertEqual(Idea.objects.exists(), bool(user))
        self.assertIn('Launch', self.page('ideas'))

    def test_idea_mail(self):
        self.client.force_login(self.actor)
        self.client.post(url('ideas'), {'description':'Launch'})
        self.assertEqual(mail.outbox[-1].to, [settings.ADMIN_EMAIL])
        self.assertIn('Delete idea', self.page('ideas'))
        self.client.post(url('delete_idea', Idea.objects.get().pk))
        self.assertFalse(Idea.objects.exists())

    def test_contacts(self):
        data = dict(name='Sam', role='Member', email='sam@example.com')
        self.client.post(url('contact'), data)
        self.assertFalse(Contact.objects.exists())
        Contact.objects.create(**data)
        self.assertIn('mailto:sam@example.com', self.page('contact'))

    def test_officers(self):
        for role in ('President', 'Vice President'):
            person = Contact.objects.create(name='Officer', role=role, email='office@example.com')
            self.assertIn('office@example.com', self.page('index'))
            person.delete()
            self.assertNotIn('office@example.com', self.page('index'))
