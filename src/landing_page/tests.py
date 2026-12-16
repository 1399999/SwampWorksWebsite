from datetime import date, time, timedelta
from unittest.mock import Mock, patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import ClubMeeting, DocumentChange, Project


@override_settings(GITHUB_ORG='', GITHUB_APP_ID='', GITHUB_INSTALLATION_ID='', GITHUB_PRIVATE_KEY_PATH='')
class ProjectFilesTests(TestCase):
    @override_settings(GITHUB_ORG='club', GITHUB_APP_ID='123', GITHUB_INSTALLATION_ID='456',
                       GITHUB_PRIVATE_KEY_PATH='test.pem')
    @patch('landing_page.github.cache.add', return_value=True)
    @patch('landing_page.github.requests.post')
    @patch('landing_page.github.requests.get')
    def test_create_private_repository_on_confirmation(self, get, post, cache_add):
        get.return_value.status_code = 200
        get.return_value.json.return_value = {'account': {'login': 'club', 'type': 'Organization'}}
        self.client.force_login(get_user_model().objects.create_user(username='student'))
        url = self.client.get(reverse('landing_page:projects')).context['files_url']
        review = self.client.post(url, {'files_name': 'MyProject'})
        self.assertContains(review, 'club/MyProject')
        post.assert_not_called()
        auth = Mock(status_code=201)
        auth.json.return_value = {'token': 'installation-token'}
        post.side_effect = [auth, Mock(status_code=422), auth, Mock(status_code=201)]
        data = {'files_name': 'MyProject', 'confirm': review.context['confirmation']}
        signer = Mock()
        signer.encode.return_value = 'app-token'
        with patch.dict('sys.modules', jwt=signer), patch('landing_page.github.Path.read_bytes', return_value=b'key'):
            self.assertContains(self.client.post(url, data), 'GitHub rejected')
            self.assertContains(self.client.get(url), 'Name your project files')
            self.assertRedirects(self.client.post(url, data), url)
            self.client.post(url, data)
        self.assertEqual(post.call_count, 4)
        self.assertEqual(post.call_args_list[0].args[0], 'https://api.github.com/app/installations/456/access_tokens')
        self.assertEqual(post.call_args_list[0].kwargs['json'], {
            'permissions': {'repository_creation': 'write'},
        })
        self.assertEqual(post.call_args.args[0], 'https://api.github.com/orgs/club/repos')
        self.assertEqual(post.call_args.kwargs['headers']['Authorization'], 'Bearer installation-token')
        self.assertEqual(post.call_args.kwargs['json'], {'name': 'MyProject', 'private': True})

    @patch('landing_page.github.requests.get')
    def test_personal_installation_requires_matching_owner(self, get):
        from .github import RepositoryError, _repository_path

        get.return_value.status_code = 200
        get.return_value.json.return_value = {'account': {'login': '123456', 'type': 'User'}}
        self.assertEqual(_repository_path('456', 'jwt', '123456'), '/user/repos')
        with self.assertRaisesMessage(RepositoryError, 'GITHUB_ORG'):
            _repository_path('456', 'jwt', 'another-owner')

    def test_existing_project_requires_a_permanent_files_name(self):
        self.client.force_login(get_user_model().objects.create_user(username='owner', role='admin'))
        session = self.client.session
        session['is_admin'] = True
        session.save()
        project = Project.objects.create(title='Old Project')
        url = reverse('landing_page:project_files', args=[project.pk])
        prompt = self.client.get(url)
        self.assertContains(prompt, 'value="OldProject"')
        self.assertNotContains(prompt, 'File actions')
        review = self.client.post(url, {'files_name': 'Archive'})
        project.refresh_from_db()
        self.assertEqual(project.files_name, '')
        self.assertRedirects(self.client.post(url, {
            'files_name': 'Archive', 'confirm': review.context['confirmation'],
        }), url)
        project.refresh_from_db()
        self.assertEqual(project.files_name, 'Archive')
        self.assertEqual(project.title, 'Old Project')
        self.assertContains(self.client.get(url), 'File actions')
        self.assertContains(self.client.post(url, {'files_name': 'Other'}), 'Archive')

    def test_confirmation_locks_only_this_draft(self):
        self.client.force_login(get_user_model().objects.create_user(username='member'))
        projects = reverse('landing_page:projects')
        url = self.client.get(projects).context['files_url']
        self.assertContains(self.client.get(url), 'Name your project files')
        self.assertNotContains(self.client.post(url, {'files_name': '  '}), 'File actions')
        review = self.client.post(url, {'files_name': 'MyProject'})
        self.assertContains(review, 'Are you sure about that?')
        self.assertNotContains(review, 'File actions')
        data = {'files_name': 'MyProject', 'confirm': review.context['confirmation']}
        self.assertRedirects(self.client.post(url, data), url)
        self.assertContains(self.client.get(url), 'File actions')
        self.client.post(url, {'files_name': 'Other'})
        self.assertIn('MyProject', self.client.session.values())
        other = self.client.get(projects).context['files_url']
        self.assertContains(self.client.get(other), 'Name your project files')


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


class DocumentTests(TestCase):
    def setUp(self):
        self.actor = get_user_model().objects.create_user(
            username='editor', email='editor@example.com', role='admin',
        )
        self.client.force_login(self.actor)

    def act(self, entry, action='undo', document=None):
        return self.client.post(reverse('landing_page:apply_change', args=[
            document or entry.document, action, entry.pk,
        ]))

    def test_cross_page_history(self):
        from .models import Contact
        contacts = reverse('landing_page:contact')
        self.client.post(contacts, {'name': 'Alex', 'role': 'Leader', 'email': 'alex@example.com'})
        first = DocumentChange.objects.get()
        meeting = ClubMeeting.objects.create(title='Club', date=date.today())
        self.client.post(reverse('landing_page:delete_meeting', args=[meeting.pk]))
        second = DocumentChange.objects.latest('pk')
        page = self.client.get(contacts)
        for scope, entry in [('contact', first), ('all', second)]:
            self.assertContains(page, reverse('landing_page:apply_change', args=[scope, 'undo', entry.pk]))
        self.act(first, document='all')
        self.assertTrue(Contact.objects.filter(pk=first.object_id).exists())
        calendar = reverse('landing_page:index') + meeting.date.strftime('?year=%Y&month=%m#calendar-section')
        self.assertEqual(self.act(second, document='all').url, calendar)
        day = f'day-{meeting.date.day}'
        page = self.client.get(calendar)
        self.assertContains(page, f'data-highlight="{day}"')
        self.assertContains(page, f'data-history-target="{day}"')
        self.assertNotContains(self.client.get(calendar), 'data-highlight=')
        self.assertEqual(self.act(first, document='all').url, contacts)
        self.assertFalse(Contact.objects.filter(pk=first.object_id).exists())
        self.assertEqual(self.act(first, 'redo', 'all').url, contacts)
        page = self.client.get(contacts)
        self.assertContains(page, f'data-highlight="contact-{first.object_id}"')
        self.assertContains(page, f'data-history-target="contact-{first.object_id}"')
        self.assertEqual(self.act(second, 'redo', 'all').url, calendar)
        self.assertFalse(ClubMeeting.objects.filter(pk=meeting.pk).exists())

    def test_document_isolation(self):
        from .models import Idea
        self.actor.role = 'user'
        self.actor.save()
        url = reverse('landing_page:ideas')
        self.client.post(url, {'description': 'Idea'})
        entry = DocumentChange.objects.get()
        self.assertContains(self.client.get(url), 'Undo idea submission')
        self.assertNotContains(self.client.get(reverse('landing_page:index')), 'Undo idea submission')
        self.act(entry, document='calendar')
        self.assertTrue(Idea.objects.exists())
        self.act(entry)
        self.assertFalse(Idea.objects.exists())
        self.assertNotContains(self.client.get(url), 'data-highlight=')
        self.assertContains(self.client.get(url), 'Redo idea submission')
        self.act(entry, 'redo')
        self.assertEqual(Idea.objects.get().description, 'Idea')

    def test_contact_stack_and_conflict(self):
        from .models import Contact
        details = {'name': 'Alex', 'role': 'Leader', 'email': 'alex@example.com'}
        self.client.post(reverse('landing_page:contact'), details)
        person = Contact.objects.get(email=details['email'])
        self.client.post(reverse('landing_page:edit_contact', args=[person.pk]),
                         dict(details, name='Casey'))
        edit = DocumentChange.objects.latest('pk')
        self.client.post(reverse('landing_page:delete_contact', args=[person.pk]))
        deletion = DocumentChange.objects.latest('pk')
        self.act(deletion)
        person.refresh_from_db()
        self.assertEqual(person.name, 'Casey')
        self.act(edit)
        person.refresh_from_db()
        self.assertEqual(person.name, 'Alex')
        self.client.post(reverse('landing_page:ideas'), {'description': 'Different page'})
        self.act(edit, 'redo')
        person.refresh_from_db()
        self.assertEqual(person.name, 'Casey')
        person.name = 'Someone else edited this'
        person.save()
        self.act(edit)
        self.assertEqual(Contact.objects.get(pk=person.pk).name, person.name)

    def test_project_relations_and_moderation(self):
        from .models import Project
        project = Project.objects.create(title='Widget', description='Version one')
        member = project.members.create(user=self.actor, name='editor', role='Leader')
        image = project.images.create(image='projects/test.png')
        self.client.post(reverse('landing_page:edit_project', args=[project.pk]), {
            'title': 'Widget', 'description': 'Version two', 'status': 'completed',
            'members-TOTAL_FORMS': 1, 'members-INITIAL_FORMS': 1,
            'members-0-id': member.pk, 'members-0-person': self.actor.pk,
            'members-0-role': 'Member', 'delete_images': [image.pk],
        })
        edit = DocumentChange.objects.get()
        self.assertEqual(edit.document, f'project-{project.pk}')
        self.assertFalse(project.images.exists())
        self.act(edit)
        self.assertEqual(project.images.get().image.name, image.image.name)
        self.assertEqual(project.members.get().role, 'Leader')
        self.act(edit, 'redo')
        self.assertEqual(project.members.get().role, 'Member')
        self.client.post(reverse('landing_page:approve_project', args=[project.pk]))
        approval = DocumentChange.objects.latest('pk')
        self.act(edit)
        project.refresh_from_db()
        self.assertTrue(project.is_approved)
        self.act(approval)
        project.refresh_from_db()
        self.assertFalse(project.is_approved)
        self.client.post(reverse('landing_page:reject_project', args=[project.pk]))
        self.assertFalse(Project.objects.exists())
        self.act(DocumentChange.objects.latest('pk'))
        self.assertEqual(project.members.get().user, self.actor)

    def test_account_archive(self):
        user = get_user_model().objects.create_user(username='member')
        self.client.post(reverse('dashboard:admin_delete_user', args=[user.pk]))
        user.refresh_from_db()
        self.assertFalse(user.is_active)
        entry = DocumentChange.objects.get()
        self.assertNotIn('password', entry.before)
        self.act(entry)
        user.refresh_from_db()
        self.assertTrue(user.is_active)
        self.act(entry, 'redo')
        get_user_model().objects.filter(pk=user.pk).update(delete_after=timezone.now())
        DocumentChange.purge_expired()
        self.assertFalse(get_user_model().objects.filter(pk=user.pk).exists())

    def test_admin_role_requires_confirmation(self):
        from django.core import mail
        from urllib.parse import urlsplit
        user = get_user_model().objects.create_user(username='second', role='admin')
        self.client.post(reverse('dashboard:make_regular_user', args=[user.pk]))
        entry = DocumentChange.objects.get()
        self.act(entry)
        user.refresh_from_db()
        self.assertEqual(user.role, 'user')
        link = next(line for line in mail.outbox[-1].body.splitlines() if line.startswith('http'))
        self.client.post(urlsplit(link).path)
        user.refresh_from_db()
        self.assertEqual(user.role, 'admin')
        self.act(entry, 'redo')
        user.refresh_from_db()
        self.assertEqual(user.role, 'user')

    def test_account_creation(self):
        self.client.post(reverse('dashboard:admin'), {
            'username': 'newuser', 'first_name': 'Sam', 'last_name': 'River',
            'email': 'sam@example.com', 'password1': 'Example-test-8174',
            'password2': 'Example-test-8174',
        })
        entry = DocumentChange.objects.get()
        self.act(entry)
        self.assertFalse(get_user_model().objects.get(username='newuser').is_active)
        self.act(entry, 'redo')
        self.assertTrue(get_user_model().objects.get(username='newuser').is_active)

    def test_meeting_creation(self):
        self.client.post(reverse('landing_page:index'), {
            'title': 'Club', 'date': '2026-11-01', 'time': '17:30',
        })
        entry = DocumentChange.objects.get()
        self.act(entry)
        self.assertFalse(ClubMeeting.objects.exists())
        self.act(entry, 'redo')
        self.assertEqual(ClubMeeting.objects.get().time, time(17, 30))

    def test_project_submission_status_and_delete(self):
        from io import BytesIO
        from PIL import Image
        from django.core.files.uploadedfile import SimpleUploadedFile
        from .models import Project

        photo = BytesIO()
        Image.new('RGB', (2, 2)).save(photo, 'PNG')
        with self.settings(STORAGES={
            'default': {'BACKEND': 'django.core.files.storage.InMemoryStorage'},
            'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
        }):
            self.client.post(reverse('landing_page:projects'), {
                'title': 'Boat', 'description': 'Prototype',
                'new_images': SimpleUploadedFile('boat.png', photo.getvalue(), 'image/png'),
                'members-TOTAL_FORMS': 1, 'members-INITIAL_FORMS': 0,
                'members-0-person': self.actor.pk, 'members-0-role': 'Leader',
            })
            entry = DocumentChange.objects.get()
            self.act(entry)
            self.assertFalse(Project.objects.exists())
            self.act(entry, 'redo')
            project = Project.objects.get()
            self.assertEqual(project.images.get().image.read(), photo.getvalue())
            self.client.post(reverse('landing_page:update_project_status', args=[project.pk]),
                             {'status': 'completed'})
            status = DocumentChange.objects.latest('pk')
            self.client.post(reverse('landing_page:delete_project', args=[project.pk]))
            self.assertFalse(Project.objects.exists())
            self.act(DocumentChange.objects.latest('pk'))
            self.assertEqual(Project.objects.get().status, 'completed')
            self.act(status)
            self.assertEqual(Project.objects.get().status, 'ongoing')
