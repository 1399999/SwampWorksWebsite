from difflib import SequenceMatcher

from django.conf import settings

from .github_client import valid_name
from .github_files import _check_ref, read_file, sync_files, validate_directory
from . import github_client as client
from .github_client import RepositoryError


def file_history(repo_id, name, path, page=1):
    """List commits for this file, newest first."""
    validate_directory(path)
    if not path or not repo_id or not valid_name(name) or page < 1:
        raise RepositoryError('Invalid history request.')
    try:
        options = client._contents_options(repo_id, name, 'read')
        url = f'https://api.github.com/repos/{settings.GITHUB_ORG}/{name}/commits'
        params = {'page': page, 'per_page': 25, 'path': path}
        response = client.requests.get(url, params=params, **options)
        if response.status_code != 200:
            raise RepositoryError(f'GitHub could not load history (HTTP {response.status_code}).')
        commits = []
        for record in response.json():
            commit = record['commit']
            date = (commit.get('committer') or {}).get('date') or (commit.get('author') or {}).get('date')
            commits.append({'ref': record['sha'], 'date': date,
                            'message': (commit.get('message') or '').partition('\n')[0][:250]})
        return {'more': 'next' in response.links, 'commits': commits}
    except (client.requests.RequestException, KeyError, ValueError, TypeError):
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
