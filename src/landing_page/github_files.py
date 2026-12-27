import base64
import re
from hashlib import sha256
from urllib.parse import quote

from django.conf import settings
from django.core.cache import cache

from .file_limits import check_size
from .github_client import valid_name
from . import github_client as client
from .github_client import RepositoryError


def cancel_saved_upload(repo_id, name, filename, current, previous):
    """Undo only the version confirmed by GitHub for this upload."""
    if current == previous:
        return
    try:
        options = client._contents_options(repo_id, name, 'write')
        base = f'https://api.github.com/repos/{settings.GITHUB_ORG}/{name}'
        url = base + '/contents/' + quote(filename, safe='/')
        body = {'message': f'Cancel upload of {filename}', 'sha': current}
        if previous:
            blob = client.requests.get(base + '/git/blobs/' + previous, **options)
            if blob.status_code != 200:
                raise RepositoryError('Could not retrieve the previous file. Refresh to check GitHub.')
            body['content'] = blob.json()['content']
            result = client.requests.put(url, json=body, **options)
        else:
            result = client.requests.delete(url, json=body, **options)
        if result.status_code != 200:
            raise RepositoryError('Could not undo the upload. The file may have changed. Refresh to check GitHub.')
    except (client.requests.RequestException, KeyError, ValueError, TypeError):
        raise RepositoryError('Could not verify cancellation. Refresh to check GitHub.') from None


def _date_key(repo_id, filename, sha):
    return f'github:date:{repo_id}:{sha256(filename.encode()).hexdigest()}:{sha}'


def _file_date(repo_id, item, url, options):
    key = _date_key(repo_id, item['name'], item['sha'])
    date = cache.get(key)
    if date:
        return date
    try:
        history = client.requests.get(url.removesuffix('/contents') + '/commits',
                               params={'path': item['name'], 'per_page': 1}, **options)
        if history.status_code == 200:
            date = history.json()[0]['commit']['committer']['date']
            cache.set(key, date, timeout=86400)
            return date
    except (client.requests.RequestException, IndexError, KeyError, ValueError, TypeError):
        # A missing timestamp shouldn't prevent access to the file.
        return None


def validate_directory(directory, *, allow_github=False):
    reserved = {'', '.', '..', '.git'}
    if not allow_github:
        reserved.add('.github')
    if directory and (len(directory) > 4096 or any(
            part.lower() in reserved or re.search(r'[\\\x00-\x1f]', part)
            for part in directory.split('/'))):
        raise RepositoryError('Invalid or reserved folder path.')


def _check_ref(ref):
    if not re.fullmatch('[0-9a-f]{40}', ref):
        raise RepositoryError('Invalid commit ID.')


def read_file(repo_id, name, path, ref='', *, allow_github=False):
    validate_directory(path, allow_github=allow_github)
    if not path or not repo_id or not valid_name(name):
        raise RepositoryError('Invalid repository or file path.')
    try:
        options = client._contents_options(repo_id, name, 'read')
        base = f'https://api.github.com/repos/{settings.GITHUB_ORG}/{name}'
        if ref:
            _check_ref(ref)
        response = client.requests.get(base + '/contents/' + quote(path, safe='/'),
                                params={'ref': ref} if ref else None, **options)
        if ref and response.status_code == 404:
            raise RepositoryError('This file was deleted or moved in this commit.')
        if response.status_code != 200:
            raise RepositoryError('Could not open this file. Refresh the folder and try again.')
        item = response.json()
        if not isinstance(item, dict) or item.get('type') != 'file' or item.get('submodule_git_url'):
            raise RepositoryError('Only regular files can be opened.')
        check_size(item['size'], RepositoryError)
        sha = item['sha']
        # Larger files have metadata only in the Contents response.
        if item.get('encoding') != 'base64':
            blob = client.requests.get(base + '/git/blobs/' + sha, **options)
            if blob.status_code != 200:
                raise RepositoryError('Could not download the file contents.')
            item = blob.json()
        if item.get('encoding') != 'base64':
            raise RepositoryError('GitHub did not return the file contents.')
        return base64.b64decode(''.join(item['content'].split()), validate=True), sha
    except (client.requests.RequestException, KeyError, ValueError, TypeError):
        raise RepositoryError('Could not read the file from GitHub.') from None


def read_text_file(repo_id, name, path):
    data, sha = read_file(repo_id, name, path)
    try:
        text = data.decode('utf-8')
        if '\x00' in text:
            raise RepositoryError('Binary files cannot be edited as text.')
        return {'text': text, 'sha': sha}
    except UnicodeDecodeError:
        raise RepositoryError('The editor supports UTF-8 text files only.') from None


def sync_files(repo_id, name, upload=None, sha='', *, cancel_key=None, directory='', restore_ref=''):
    validate_directory(directory)
    prefix = directory + '/' if directory else ''
    if not repo_id or not valid_name(name):
        raise RepositoryError('This project has no verified GitHub repository.')
    if upload is not None:
        check_size(upload.size, RepositoryError)
        if (upload.name.lower() in {'.git', '.github', '.', '..'} or
                re.search(r'[\\/\x00-\x1f]', upload.name)):
            raise RepositoryError('Invalid file name.')
        if sha and not re.fullmatch('[0-9a-f]{40}', sha):
            raise RepositoryError('Invalid file version. Refresh the page.')
    try:
        options = client._contents_options(repo_id, name, 'write' if upload is not None else 'read')
        url = f'https://api.github.com/repos/{settings.GITHUB_ORG}/{name}/contents'
        if upload is None:
            result = client.requests.get(url + ('/' + quote(directory, safe='/') if directory else ''), **options)
            if result.status_code == 404:
                # A newly created repository may have no default branch yet.
                if 'empty' in result.json().get('message', '').lower():
                    return []
                commits = client.requests.get(url.removesuffix('/contents') + '/commits?per_page=1', **options)
                if commits.status_code == 409 and 'empty' in commits.json().get('message', '').lower():
                    return []
            if result.status_code == 200:
                entries = result.json()
                if not isinstance(entries, list):
                    raise RepositoryError('This path is not a folder.')
                files = []
                for item in entries:
                    if item['type'] not in ('file', 'dir') or not item.get('name'):
                        continue
                    if item['type'] == 'file' and item['name'] == '.gitkeep' and item['size'] == 0:
                        continue
                    path = prefix + item['name']
                    entry = dict(name=item['name'], size=item['size'], sha=item['sha'],
                                 date_added=_file_date(repo_id, dict(item, name=path), url, options))
                    if item['type'] == 'dir':
                        entry.update(directory=True, size=None)
                    files.append(entry)
                return files
        else:
            path = prefix + upload.name
            body = {'message': f'Upload {path} via SwampWorks',
                    'content': base64.b64encode(upload.read()).decode('ascii')}
            if restore_ref:
                body['message'] = f'Restore {path} from {restore_ref[:12]}'
            if sha:
                body['sha'] = sha
            if cancel_key and cache.get(cancel_key):
                return None
            result = client.requests.put(url + '/' + quote(path, safe='/'), json=body, **options)
            if result.status_code in (200, 201):
                saved = result.json()
                current = saved['content']['sha']
                date = saved.get('commit', {}).get('committer', {}).get('date')
                if date:
                    cache.set(_date_key(repo_id, path, current), date, timeout=86400)
                return {'sha': current, 'date_added': date}
            if result.status_code in (409, 422):
                raise RepositoryError('GitHub rejected this file or its version changed. Refresh before retrying.')
        raise RepositoryError(f'GitHub returned HTTP {result.status_code}. Check repository access and branch rules.')
    except (client.requests.RequestException, KeyError, ValueError, TypeError):
        raise RepositoryError('Could not verify the GitHub response. Refresh before retrying.') from None


def console_tree(repo_id, name):
    """List the default branch without looking up a commit date for every file."""
    if not repo_id or not valid_name(name):
        raise RepositoryError('Invalid repository.')
    try:
        options = client._contents_options(repo_id, name, 'read')
        base = f'https://api.github.com/repos/{settings.GITHUB_ORG}/{name}'
        head = client.requests.get(base + '/commits', params={'per_page': 1}, **options)
        if head.status_code in (404, 409) and 'empty' in head.json().get('message', '').lower():
            return []
        if head.status_code != 200:
            raise RepositoryError('Could not read the default branch.')
        commits = head.json()
        if not commits:
            return []
        root = commits[0]['commit']['tree']['sha']
        response = client.requests.get(base + '/git/trees/' + root, params={'recursive': '1'}, **options)
        if response.status_code != 200:
            raise RepositoryError('Could not list the repository.')
        tree = response.json()
        if tree.get('truncated'):
            raise RepositoryError('GitHub returned an incomplete repository tree.')
        return [{'path': entry['path'], 'directory': entry['type'] == 'tree'}
                for entry in tree['tree'] if entry['type'] in ('tree', 'blob')
                and not (entry['path'].split('/')[-1] == '.gitkeep' and entry.get('size') == 0)]
    except (client.requests.RequestException, KeyError, ValueError, TypeError, IndexError):
        raise RepositoryError('Could not load the GitHub file list.') from None
