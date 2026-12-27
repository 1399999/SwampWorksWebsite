"""Repository operations shared by the file manager and the console.

Authorization and draft lookup stay with the caller. Only the console can
request a recursive tree or read reserved GitHub metadata.
"""
from dataclasses import dataclass

from django.http import FileResponse, HttpResponse
from django.utils.http import content_disposition_header

from . import github


INLINE_TYPES = {
    'png': 'image/png', 'apng': 'image/apng', 'jpg': 'image/jpeg', 'jpeg': 'image/jpeg',
    'jfif': 'image/jpeg', 'gif': 'image/gif', 'webp': 'image/webp', 'avif': 'image/avif',
    'bmp': 'image/bmp', 'ico': 'image/x-icon', 'svg': 'image/svg+xml', 'pdf': 'application/pdf',
}


def file_response(path, data, mime, *, attachment):
    response_type = FileResponse if hasattr(data, 'read') else HttpResponse
    response = response_type(data, content_type=mime)
    response['Content-Disposition'] = content_disposition_header(attachment, path.split('/')[-1])
    response['Cache-Control'] = 'private, no-store'
    response['X-Content-Type-Options'] = 'nosniff'
    if mime == 'image/svg+xml':
        response['Content-Security-Policy'] = "sandbox; default-src 'none'; style-src 'unsafe-inline'; img-src data:"
    return response


@dataclass(frozen=True)
class RepositoryFiles:
    repo_id: int
    name: str

    def entries(self, directory='', *, recursive=False):
        if recursive:
            return github.console_tree(self.repo_id, self.name)
        return github.sync_files(self.repo_id, self.name, directory=directory)

    def read(self, path, ref='', *, allow_github=False):
        if allow_github:
            return github.read_file(self.repo_id, self.name, path, allow_github=True)
        if ref:
            return github.read_file(self.repo_id, self.name, path, ref)
        return github.read_file(self.repo_id, self.name, path)

    def save(self, upload, sha, *, directory='', cancel_key=None):
        options = {'directory': directory}
        if cancel_key:
            options['cancel_key'] = cancel_key
        return github.sync_files(self.repo_id, self.name, upload, sha, **options)

    def replace(self, path, upload, sha):
        # Console replacements must preserve the selected name and file version.
        github.validate_directory(path)
        directory, _, filename = path.rpartition('/')
        if not filename or not sha:
            raise github.RepositoryError('Missing file or version.')
        upload.name = filename
        if upload.name != filename:
            raise github.RepositoryError('Invalid filename.')
        return self.save(upload, sha, directory=directory)
