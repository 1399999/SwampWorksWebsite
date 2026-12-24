"""Additional isolated scenarios for the admin checklist."""
import os
import re
import runpy
import tempfile
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from django.conf import settings
from django.contrib import admin
from django.core import mail
from django.core.management import call_command
from django.test import TestCase
from django.test.client import RequestFactory
from django.urls import reverse
from django.utils import timezone

from accounts.forms import CustomUserCreationForm
from accounts.models import User
from landing_page import github, views
from landing_page.file_actions import _download, _selection
from landing_page.forms import ProjectForm, ProjectMemberFormSet, user_name_choices
from landing_page.models import ClubMeeting, Contact, Idea, Project


def url(name, *args):
    return reverse(name if ':' in name else 'landing_page:' + name, args=args)


class Scenarios(TestCase):
    def setUp(self):
        self.actor = User.objects.create_user(username='actor', role='admin', email='actor@example.com')
        self.member = User.objects.create_user(username='member', email='member@example.com')
        self.signup = dict(username='visitor', first_name='Jo', last_name='Doe',
                           email='jo@example.com', password1='Blue-test42!', password2='Blue-test42!')

    def page(self, name, *args):
        response = self.client.get(url(name, *args))
        self.assertEqual(response.status_code, 200)
        return response.content.decode()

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
        with patch('dashboard.views.send_mail', side_effect=OSError):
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
        self.assertIn('ArrowDown', self.page('projects'))

    def test_rows(self):
        p = Project.objects.create(title='Boat')
        p.members.create(user=self.member, name='Sam', role='Member')
        self.client.force_login(self.member)
        html = self.page('edit_project', p.pk)
        self.assertIn('members-0-DELETE', html)
        self.assertIn('members-TOTAL_FORMS', html)

    def test_members(self):
        for person, role in [(self.actor, 'Member'), (self.member, 'Leader')]:
            form = ProjectMemberFormSet({'members-TOTAL_FORMS':2,'members-INITIAL_FORMS':0,
                'members-0-person':str(self.actor.pk),'members-0-role':'Leader',
                'members-1-person':str(person.pk),'members-1-role':role})
            self.assertTrue(form.non_form_errors())

    def test_notification(self):
        views._notify_admin_of_new_project(RequestFactory().get('/'), Project(title='Test'))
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

    def test_draft(self):
        self.client.force_login(self.member)
        response = self.client.get(url('projects'))
        self.assertContains(response, 'target="_blank"')
        self.assertEqual(self.client.get(response.context['files_url']+'bad').status_code, 404)

    def test_names(self):
        self.assertTrue(github.valid_name('Club-1'))
        self.assertFalse(github.valid_name('bad/name'))

    def test_paths(self):
        github.validate_directory('project/docs')
        for path in ('../dir', '.git', 'dir/.github'):
            with self.assertRaises(github.RepositoryError):
                github.validate_directory(path)

    def test_actions(self):
        selection = '[{"path":"src"},{"path":"src/a"}]'
        self.assertEqual(list(_selection(selection,'delete')), ['src'])
        with self.assertRaises(github.RepositoryError):
            _selection(selection,'rename')

    def test_download(self):
        tree = {'src':{'type':'tree'}, 'src/a':{'type':'blob','sha':'abc'}}
        def api(path):
            return {'content':'SGk='}
        for path in tree:
            response = _download(api, tree, [path], 'Repo')
            with response.file_to_stream as stream:
                if path == 'src':
                    self.assertEqual(ZipFile(stream).read('src/a'), b'Hi')
                else:
                    self.assertEqual(stream.read(), b'Hi')
            response.close()

    def configuration(self, debug):
        with patch.dict(os.environ, DEBUG=str(debug)):
            return runpy.run_path(str(settings.BASE_DIR/'swamp_works/settings.py'))

    def test_databases(self):
        for mode, engine in [(True, 'sqlite3'), (False, 'postgresql')]:
            self.assertTrue(self.configuration(mode)['DATABASES']['default']['ENGINE'].endswith(engine))

    def test_storage(self):
        self.assertIn('MEDIA_ROOT', self.configuration(True))
        for backend in self.configuration(False)['STORAGES'].values():
            self.assertIn('s3', backend['BACKEND'].lower())

    def test_email(self):
        with patch.dict(os.environ, EMAIL_USE_TLS='True', ADMIN_EMAIL='test@example.com'):
            config = self.configuration(False)
        self.assertTrue(config['EMAIL_USE_TLS'])
        self.assertIn('smtp', config['EMAIL_BACKEND'])
        self.assertEqual(config['ADMIN_EMAIL'], 'test@example.com')

    def test_rename(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        root = Path(workspace.name)
        (root/'before').mkdir()
        (root/'before/module.py').write_text('before')
        (root/'manage.py').write_text('before')
        previous = Path.cwd()
        try:
            os.chdir(root)
            call_command('rename', 'before', 'after')
            self.assertEqual(Path('after/module.py').read_text(), 'after')
            self.assertEqual(Path('manage.py').read_text(), 'after')
        finally:
            os.chdir(previous)
