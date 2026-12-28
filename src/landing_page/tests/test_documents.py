from datetime import date, time

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from ..models import ClubMeeting, DocumentChange, Project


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
        from ..models import Contact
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
        from ..models import Idea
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
        from ..models import Contact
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
        from ..models import Project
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
        project = Project.objects.create(title='Boat', is_approved=True)
        member = project.members.create(user=user, name='Archived Member', role='Member')
        project.members.create(name='Legacy Member', role='Member')
        detail = reverse('landing_page:project_detail', args=[project.pk])
        self.client.post(reverse('dashboard:admin_delete_user', args=[user.pk]))
        user.refresh_from_db()
        self.assertFalse(user.is_active)
        self.assertNotContains(self.client.get(detail), member.name)
        self.assertContains(self.client.get(detail), 'Legacy Member')
        self.assertNotContains(self.client.get(reverse('landing_page:projects')), member.name)
        edit = self.client.get(reverse('landing_page:edit_project', args=[project.pk]))
        self.assertEqual(edit.context['member_formset'].initial_form_count(), 1)
        entry = DocumentChange.objects.get()
        self.assertNotIn('password', entry.before)
        self.act(entry)
        user.refresh_from_db()
        self.assertTrue(user.is_active)
        self.assertContains(self.client.get(detail), member.name)
        self.assertEqual(project.members.get(user=user).pk, member.pk)
        self.act(entry, 'redo')
        self.assertNotContains(self.client.get(detail), member.name)
        get_user_model().objects.filter(pk=user.pk).update(delete_after=timezone.now())
        DocumentChange.purge_expired()
        self.assertFalse(get_user_model().objects.filter(pk=user.pk).exists())
        self.assertEqual(project.members.get().name, 'Legacy Member')

    def test_admin_role_requires_confirmation(self):
        from django.core import mail
        from urllib.parse import urlsplit
        user = get_user_model().objects.create_user(username='second', role='admin', email='second@example.org')
        self.client.post(reverse('dashboard:make_regular_user', args=[user.pk]))
        entry = DocumentChange.objects.get()
        self.act(entry)
        user.refresh_from_db()
        self.assertEqual(user.role, 'user')
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [self.actor.email])
        def confirm_message(client, message):
            link = next(line for line in message.body.splitlines() if line.startswith('http'))
            return client.post(urlsplit(link).path)

        self.assertTrue(confirm_message(self.client, mail.outbox[0]).context['invited'])
        user.refresh_from_db()
        self.assertEqual(user.role, 'user')
        self.assertEqual(len(mail.outbox), 2)
        self.assertEqual(mail.outbox[1].to, [user.email])
        recipient = self.client_class()
        recipient.force_login(user)
        self.assertTrue(confirm_message(recipient, mail.outbox[1]).context['confirmed'])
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
        from ..models import Project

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
