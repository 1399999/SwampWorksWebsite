from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from ..models import Project


@override_settings(GITHUB_ORG='club')
class ApprovedProjectAccessTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='member', role='user')
        self.project = Project.objects.create(title='Boat', description='First', is_approved=True,
                                              files_name='Boat', github_repo_id=123)
        self.member = self.project.members.create(user=self.user, name='member', role='Member')
        self.edit = reverse('landing_page:edit_project', args=[self.project.pk])
        self.files = reverse('landing_page:project_files', args=[self.project.pk])
        self.client.force_login(self.user)

    def test_member_and_admin_see_same_file_controls(self):
        detail = reverse('landing_page:project_detail', args=[self.project.pk])
        admin = get_user_model().objects.create_user(username='admin', role='admin')
        for user in (self.user, admin):
            self.client.force_login(user)
            for url in (detail, self.edit):
                page = self.client.get(url)
                self.assertContains(page, 'Edit files')
                self.assertContains(page, f'href="{self.files}"')
        self.project.github_repo_id = None
        self.project.save()
        self.client.force_login(self.user)
        page = self.client.get(self.edit)
        self.assertContains(page, 'Project files')
        self.assertContains(page, 'disabled>Edit files')
        self.assertContains(page, 'no connected GitHub repository')
        self.assertNotContains(page, self.files)

    @patch('landing_page.github.sync_files', return_value={'sha': 'b' * 40})
    def test_member_can_edit_published_project_and_files(self, sync):
        from ..history import available

        page = self.client.get(reverse('landing_page:projects'))
        self.assertContains(page, self.edit)
        self.assertNotContains(page, 'Delete project')
        self.assertContains(self.client.get(self.edit), self.files)
        self.assertContains(self.client.get(self.files), 'File actions')
        response = self.client.post(self.edit, {
            'title': 'Boat', 'description': 'Updated', 'status': 'completed',
            'members-TOTAL_FORMS': 1, 'members-INITIAL_FORMS': 1,
            'members-0-id': self.member.pk, 'members-0-person': self.user.pk, 'members-0-role': 'Member',
        })
        self.assertRedirects(response, reverse('landing_page:project_detail', args=[self.project.pk]))
        self.assertContains(self.client.get(response.url), self.edit)
        self.assertIsNotNone(available(self.user, f'project-{self.project.pk}', 'undo'))
        result = self.client.post(self.files, {'action': 'upload', 'sha': 'a' * 40,
                                              'file': SimpleUploadedFile('notes.txt', b'updated')})
        self.assertEqual(result.json()['sha'], 'b' * 40)
        self.assertEqual(sync.call_args.args[:2], (123, 'Boat'))
        self.client.post(reverse('landing_page:delete_project', args=[self.project.pk]))
        self.project.refresh_from_db()
        self.assertTrue(self.project.is_approved)
        self.assertEqual(self.project.description, 'Updated')

    @patch('landing_page.github.sync_files')
    def test_removed_member_and_guest_cannot_edit(self, sync):
        self.member.user = None
        self.member.save()
        for logged_in in (True, False):
            if not logged_in:
                self.client.logout()
            self.assertNotContains(self.client.get(reverse('landing_page:projects')), self.edit)
            detail = reverse('landing_page:project_detail', args=[self.project.pk])
            self.assertNotContains(self.client.get(detail), self.files)
            self.assertEqual(self.client.get(self.edit).status_code, 302)
            self.assertEqual(self.client.post(self.files, {'action': 'list'}).status_code, 302)
            self.client.post(reverse('landing_page:update_project_status', args=[self.project.pk]),
                             {'status': 'completed'})
        sync.assert_not_called()
        self.project.refresh_from_db()
        self.assertEqual(self.project.status, 'ongoing')
