import json
import tempfile

from django.test import override_settings

from accounts.models import User
from .base import ConsoleCase


class ConsoleGitTests(ConsoleCase):
    @override_settings(GITHUB_ORG='Example')
    def test_git_working_copy(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        from .. import console_git as git
        user = User.objects.get(username='reader')
        self.project.files_name = 'Boat'
        self.project.github_repo_id = 42
        self.project.save()
        token = self.unlock()['console_token']

        def command(*args):
            response = self.client.post(self.url, {'token': token, 'action': 'git', 'args': json.dumps(args)})
            result = response.json()
            self.assertEqual(response.status_code, 200, result)
            self.assertFalse(result.get('failed'), result)
            return result['text']

        with tempfile.TemporaryDirectory() as tmp, override_settings(CONSOLE_GIT_ROOT=tmp):
            root = git.workspace(user, 42)
            root.mkdir(parents=True)
            self.assertEqual(git.run(root, ['init', '-b', 'main'], user)[0], 0)
            (root / 'note.txt').write_bytes(b'original')
            command('add', '.')
            command('commit', '-m', 'Initial')
            command('switch', '-c', 'topic')
            data = {'token': token, 'path': 'note.txt', 'raw': '1'}
            read = self.client.post(self.url, data)
            self.assertEqual(read.content, b'original')
            data.update(target='src', sha=read['X-File-Sha'])
            for status in (200, 400):
                data['file'] = SimpleUploadedFile('replacement', b'updated')
                self.assertEqual(self.client.post(self.url, data).status_code, status)
            self.assertIn('+updated', command('diff'))
            command('add', 'note.txt')
            self.assertIn('note.txt', command('diff', '--staged', '--name-only'))
            command('commit', '-m', 'Updated')
            self.assertIn('Updated', command('log', '--oneline', '-1'))
            command('switch', 'main')
            self.assertEqual((root / 'note.txt').read_bytes(), b'original')
            command('merge', '--ff-only', 'topic')
            self.assertEqual((root / 'note.txt').read_bytes(), b'updated')
            self.assertEqual(command('status', '--short'), '')

    def test_git_arguments(self):
        from .. import console_git as git
        for args in [['push', 'elsewhere'], ['push', '--force'], ['add', '../other'],
                     ['add', '.git/config'], ['config', 'x'], ['log', '--output=file'],
                     ['clone', 'https://example.org'], ['diff', '--no-index'], ['clean', '-f']]:
            with self.subTest(args=args), self.assertRaises(git.Error):
                git.parse(args)
