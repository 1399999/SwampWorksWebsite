import base64
from difflib import SequenceMatcher
import re
import time
from hashlib import sha256
from pathlib import Path
from urllib.parse import quote

import requests
from django.conf import settings
from django.core.cache import cache


class RepositoryError(Exception):
    pass


def enabled():
    return any((settings.GITHUB_ORG, settings.GITHUB_APP_ID,
                settings.GITHUB_INSTALLATION_ID, settings.GITHUB_PRIVATE_KEY_PATH))


def valid_name(name):
    return bool(re.fullmatch(r'[A-Za-z0-9_.-]{1,100}', name)) and (
        name not in {'.', '..'} and not name.lower().endswith('.git')
    )


def _post(path, bearer, body):
    return requests.post(
        'https://api.github.com' + path,
        headers={'Authorization': f'Bearer {bearer}', 'Accept': 'application/vnd.github+json'},
        json=body, timeout=(4, 12), allow_redirects=False,
    )


def _repository_path(installation, bearer, owner):
    response = requests.get(
        f'https://api.github.com/app/installations/{installation}',
        headers={'Authorization': f'Bearer {bearer}', 'Accept': 'application/vnd.github+json'},
        timeout=(4, 12), allow_redirects=False,
    )
    if response.status_code != 200:
        raise RepositoryError(f'GitHub installation lookup failed ({response.status_code}). Check the App and installation IDs.')
    account = response.json()['account']
    if account['login'].casefold() != owner.casefold():
        raise RepositoryError('GITHUB_ORG must match the account where this GitHub App installation is installed.')
    if account['type'] == 'User':
        return '/user/repos'
    if account['type'] == 'Organization':
        return f'/orgs/{owner}/repos'
    raise RepositoryError('Use a personal or organization GitHub App installation.')


def _app_token():
    try:
        import jwt
    except ImportError:
        raise RepositoryError('The server needs PyJWT with crypto support. Contact the site administrator.') from None

    org = settings.GITHUB_ORG
    installation = settings.GITHUB_INSTALLATION_ID
    app = settings.GITHUB_APP_ID
    error = 'Check the GitHub App configuration with the site administrator.'
    if not (re.fullmatch(r'[A-Za-z0-9-]+', org) and installation.isdigit()
            and app.isdigit() and settings.GITHUB_PRIVATE_KEY_PATH):
        raise RepositoryError(error)
    now = int(time.time())
    try:
        pem = Path(settings.GITHUB_PRIVATE_KEY_PATH).read_bytes()
        bearer = jwt.encode({'iat': now - 60, 'exp': now + 540, 'iss': app}, pem, algorithm='RS256')
    except (OSError, ValueError, TypeError, jwt.PyJWTError, NotImplementedError):
        raise RepositoryError(error) from None

    return bearer


def create_repository(name, key, user_id):
    bearer = _app_token()
    installation = settings.GITHUB_INSTALLATION_ID
    org = settings.GITHUB_ORG
    if not cache.add(f'github:user:{user_id}', True, timeout=10):
        raise RepositoryError('Please wait 10 seconds before trying again.')
    lock = f'github:create:{key}'
    if not cache.add(lock, True, timeout=60):
        raise RepositoryError('Repository creation is in progress. Reload in a minute.')
    try:
        path = _repository_path(installation, bearer, org)
        auth = _post(f'/app/installations/{installation}/access_tokens', bearer,
                     {'permissions': {'repository_creation': 'write'}})
        if auth.status_code != 201:
            raise RepositoryError('Check GitHub App repository creation permissions.')
        result = _post(path, auth.json()['token'], {'name': name, 'private': True, 'auto_init': True})
        if result.status_code == 422:
            raise RepositoryError('GitHub rejected this name. It may already be taken.')
        if result.status_code == 429 or (result.status_code == 403 and (
                result.headers.get('X-RateLimit-Remaining') == '0' or 'Retry-After' in result.headers)):
            raise RepositoryError('GitHub rate limit reached. Please retry later.')
        if result.status_code == 403:
            raise RepositoryError('GitHub denied creation (403). Check Repository creation write access and private repository policies.')
        if result.status_code != 201:
            raise RepositoryError(f'GitHub repository creation failed (HTTP {result.status_code}). Check the installation and account settings.')
        return int(result.json()['id'])
    except (requests.RequestException, KeyError, ValueError, TypeError):
        cache.delete(lock)
        raise RepositoryError('Could not verify creation. Check GitHub before retrying.') from None
    except RepositoryError:
        cache.delete(lock)
        raise


def _token_error(response, bearer, name, access):
    prefix = f'GitHub rejected {access} access to {name} (HTTP {response.status_code}).'
    if response.status_code == 422:
        # Check the actual installation grant without requesting a broader token.
        try:
            installation = requests.get(
                f'https://api.github.com/app/installations/{settings.GITHUB_INSTALLATION_ID}',
                headers={'Authorization': 'Bearer ' + bearer}, timeout=(4, 12), allow_redirects=False)
            if installation.status_code == 200:
                info = installation.json()
                granted = info.get('permissions', {}).get('contents', 'none')
                if granted in ('none', 'read') and granted != access:
                    return (f'{prefix} Installed Contents permission: {granted}. Set Contents to '
                            'Read and write in the GitHub App and approve the change on the installation.')
                if info.get('repository_selection') == 'selected':
                    return f'{prefix} Check that {name} is included in the installation’s selected repositories.'
        except (requests.RequestException, ValueError, AttributeError, TypeError):
            pass
    try:
        data = response.json()
        details = [data.get('message')]
        for error in data.get('errors') or []:
            details.append(error.get('message') if isinstance(error, dict) else error)
        reason = ' '.join(item for item in details if isinstance(item, str))
        if reason:
            return f'{prefix} {reason[:350]}'
    except (ValueError, AttributeError, TypeError):
        pass
    return f'{prefix} Check repository access and Contents permissions in the GitHub App installation.'


def _contents_options(repo_id, name, access):
    bearer = _app_token()
    auth = _post(f'/app/installations/{settings.GITHUB_INSTALLATION_ID}/access_tokens',
                 bearer, {'repository_ids': [repo_id], 'permissions': {'contents': access}})
    if auth.status_code != 201:
        raise RepositoryError(_token_error(auth, bearer, name, access))
    return dict(headers={'Authorization': 'Bearer ' + auth.json()['token'],
                         'Accept': 'application/vnd.github+json'},
                timeout=(5, 45), allow_redirects=False)


def cancel_saved_upload(repo_id, name, filename, current, previous):
    """Undo only the version confirmed by GitHub for this upload."""
    if current == previous:
        return
    try:
        options = _contents_options(repo_id, name, 'write')
        base = f'https://api.github.com/repos/{settings.GITHUB_ORG}/{name}'
        url = base + '/contents/' + quote(filename, safe='/')
        body = {'message': f'Cancel upload of {filename}', 'sha': current}
        if previous:
            blob = requests.get(base + '/git/blobs/' + previous, **options)
            if blob.status_code != 200:
                raise RepositoryError('Could not retrieve the previous file. Refresh to check GitHub.')
            body['content'] = blob.json()['content']
            result = requests.put(url, json=body, **options)
        else:
            result = requests.delete(url, json=body, **options)
        if result.status_code != 200:
            raise RepositoryError('Could not undo the upload. The file may have changed. Refresh to check GitHub.')
    except (requests.RequestException, KeyError, ValueError, TypeError):
        raise RepositoryError('Could not verify cancellation. Refresh to check GitHub.') from None


def _date_key(repo_id, filename, sha):
    return f'github:date:{repo_id}:{sha256(filename.encode()).hexdigest()}:{sha}'


def _file_date(repo_id, item, url, options):
    key = _date_key(repo_id, item['name'], item['sha'])
    date = cache.get(key)
    if date:
        return date
    try:
        history = requests.get(url.removesuffix('/contents') + '/commits',
                               params={'path': item['name'], 'per_page': 1}, **options)
        if history.status_code == 200:
            date = history.json()[0]['commit']['committer']['date']
            cache.set(key, date, timeout=86400)
            return date
    except (requests.RequestException, IndexError, KeyError, ValueError, TypeError):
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


def file_history(repo_id, name, path, page=1):
    """List commits for this file, newest first."""
    validate_directory(path)
    if not path or not repo_id or not valid_name(name) or page < 1:
        raise RepositoryError('Invalid history request.')
    try:
        options = _contents_options(repo_id, name, 'read')
        url = f'https://api.github.com/repos/{settings.GITHUB_ORG}/{name}/commits'
        params = {'page': page, 'per_page': 25, 'path': path}
        response = requests.get(url, params=params, **options)
        if response.status_code != 200:
            raise RepositoryError(f'GitHub could not load history (HTTP {response.status_code}).')
        commits = []
        for record in response.json():
            commit = record['commit']
            date = (commit.get('committer') or {}).get('date') or (commit.get('author') or {}).get('date')
            commits.append({'ref': record['sha'], 'date': date,
                            'message': (commit.get('message') or '').partition('\n')[0][:250]})
        return {'more': 'next' in response.links, 'commits': commits}
    except (requests.RequestException, KeyError, ValueError, TypeError):
        raise RepositoryError('Could not read GitHub history.') from None


def compare_versions(repo_id, name, path, current_ref, target_ref):
    """Describe the changes a restore would make, independent of intervening commits."""
    _check_ref(current_ref)
    _check_ref(target_ref)
    current = read_file(repo_id, name, path, current_ref)
    target = current if current_ref == target_ref else read_file(repo_id, name, path, target_ref)
    result = {'sha': target[1], 'additions': 0, 'deletions': 0, 'runs': []}
    try:
        if b'\x00' in current[0] or b'\x00' in target[0]:
            return dict(result, runs=None)
        before = current[0].decode('utf-8').splitlines(keepends=True)
        after = target[0].decode('utf-8').splitlines(keepends=True)
    except UnicodeDecodeError:
        return dict(result, runs=None)

    # Keep unchanged text only once in the response and emit removals before additions.
    for tag, a, b, c, d in SequenceMatcher(None, before, after).get_opcodes():
        if tag == 'equal':
            result['runs'].append((' ', before[a:b]))
        if tag in ('replace', 'delete'):
            result['runs'].append(('-', before[a:b]))
            result['deletions'] += b - a
        if tag in ('replace', 'insert'):
            result['runs'].append(('+', after[c:d]))
            result['additions'] += d - c
    return result


def read_file(repo_id, name, path, ref='', *, allow_github=False):
    validate_directory(path, allow_github=allow_github)
    if not path or not repo_id or not valid_name(name):
        raise RepositoryError('Invalid repository or file path.')
    try:
        options = _contents_options(repo_id, name, 'read')
        base = f'https://api.github.com/repos/{settings.GITHUB_ORG}/{name}'
        if ref:
            _check_ref(ref)
        response = requests.get(base + '/contents/' + quote(path, safe='/'),
                                params={'ref': ref} if ref else None, **options)
        if ref and response.status_code == 404:
            raise RepositoryError('This file was deleted or moved in this commit.')
        if response.status_code != 200:
            raise RepositoryError('Could not open this file. Refresh the folder and try again.')
        item = response.json()
        if not isinstance(item, dict) or item.get('type') != 'file' or item.get('submodule_git_url'):
            raise RepositoryError('Only regular files can be opened.')
        if item['size'] > 10 * 1024 * 1024:
            raise RepositoryError('Files up to 10 MiB can be opened.')
        sha = item['sha']
        # Larger files have metadata only in the Contents response.
        if item.get('encoding') != 'base64':
            blob = requests.get(base + '/git/blobs/' + sha, **options)
            if blob.status_code != 200:
                raise RepositoryError('Could not download the file contents.')
            item = blob.json()
        if item.get('encoding') != 'base64':
            raise RepositoryError('GitHub did not return the file contents.')
        return base64.b64decode(''.join(item['content'].split()), validate=True), sha
    except (requests.RequestException, KeyError, ValueError, TypeError):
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


def restore_file(repo_id, name, path, ref, sha):
    from django.core.files.base import ContentFile

    _check_ref(ref)
    if not sha:
        raise RepositoryError('Refresh the file listing before restoring.')
    data, version = read_file(repo_id, name, path, ref)
    if version == sha:
        raise RepositoryError('This version already matches the current file.')
    directory, _, filename = path.rpartition('/')
    result = sync_files(repo_id, name, ContentFile(data, name=filename), sha,
                        directory=directory, restore_ref=ref)
    return dict(result, size=len(data))


def sync_files(repo_id, name, upload=None, sha='', *, cancel_key=None, directory='', restore_ref=''):
    validate_directory(directory)
    prefix = directory + '/' if directory else ''
    if not repo_id or not valid_name(name):
        raise RepositoryError('This project has no verified GitHub repository.')
    if upload is not None:
        if upload.size > 10 * 1024 * 1024:
            raise RepositoryError('Select a file of 10 MiB or less.')
        if (upload.name.lower() in {'.git', '.github', '.', '..'} or
                re.search(r'[\\/\x00-\x1f]', upload.name)):
            raise RepositoryError('Invalid file name.')
        if sha and not re.fullmatch('[0-9a-f]{40}', sha):
            raise RepositoryError('Invalid file version. Refresh the page.')
    try:
        options = _contents_options(repo_id, name, 'write' if upload is not None else 'read')
        url = f'https://api.github.com/repos/{settings.GITHUB_ORG}/{name}/contents'
        if upload is None:
            result = requests.get(url + ('/' + quote(directory, safe='/') if directory else ''), **options)
            if result.status_code == 404:
                # A newly created repository may have no default branch yet.
                if 'empty' in result.json().get('message', '').lower():
                    return []
                commits = requests.get(url.removesuffix('/contents') + '/commits?per_page=1', **options)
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
            result = requests.put(url + '/' + quote(path, safe='/'), json=body, **options)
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
    except (requests.RequestException, KeyError, ValueError, TypeError):
        raise RepositoryError('Could not verify the GitHub response. Refresh before retrying.') from None


def console_tree(repo_id, name):
    """List the default branch without looking up a commit date for every file."""
    if not repo_id or not valid_name(name):
        raise RepositoryError('Invalid repository.')
    try:
        options = _contents_options(repo_id, name, 'read')
        base = f'https://api.github.com/repos/{settings.GITHUB_ORG}/{name}'
        head = requests.get(base + '/commits', params={'per_page': 1}, **options)
        if head.status_code in (404, 409) and 'empty' in head.json().get('message', '').lower():
            return []
        if head.status_code != 200:
            raise RepositoryError('Could not read the default branch.')
        commits = head.json()
        if not commits:
            return []
        root = commits[0]['commit']['tree']['sha']
        response = requests.get(base + '/git/trees/' + root, params={'recursive': '1'}, **options)
        if response.status_code != 200:
            raise RepositoryError('Could not list the repository.')
        tree = response.json()
        if tree.get('truncated'):
            raise RepositoryError('GitHub returned an incomplete repository tree.')
        return [{'path': entry['path'], 'directory': entry['type'] == 'tree'}
                for entry in tree['tree'] if entry['type'] in ('tree', 'blob')
                and not (entry['path'].split('/')[-1] == '.gitkeep' and entry.get('size') == 0)]
    except (requests.RequestException, KeyError, ValueError, TypeError, IndexError):
        raise RepositoryError('Could not load the GitHub file list.') from None
