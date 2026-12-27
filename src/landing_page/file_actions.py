"""Repository actions scoped to a project's GitHub installation token."""
import base64
import json
from pathlib import PurePosixPath
from tempfile import SpooledTemporaryFile
from urllib.parse import quote
from zipfile import ZipFile

import requests
from django.conf import settings
from django.http import JsonResponse

from .file_service import file_response

from .github import RepositoryError, _contents_options, valid_name, validate_directory


def _selection(raw, action):
    items = json.loads(raw)
    if not isinstance(items, list) or not items or (action == 'rename' and len(items) != 1):
        raise RepositoryError('Select one item to rename or one or more items for other actions.')
    selected = {}
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get('path'), str) or not item['path']:
            raise RepositoryError('Invalid selection.')
        validate_directory(item['path'])
        selected[item['path']] = item
    # A selected folder already includes all selected descendants.
    return {path: item for path, item in selected.items()
            if not any(str(parent) in selected for parent in PurePosixPath(path).parents)}


def _download(api, tree, paths, name):
    single = len(paths) == 1 and tree[next(iter(paths))]['type'] == 'blob'
    output = SpooledTemporaryFile(max_size=8 * 1024 * 1024)
    try:
        if single:
            path = next(iter(paths))
            output.write(base64.b64decode(api('/git/blobs/' + tree[path]['sha'])['content']))
            filename = PurePosixPath(path).name
        else:
            filename = (PurePosixPath(next(iter(paths))).name if len(paths) == 1 else name) + '.zip'
            with ZipFile(output, 'w') as archive:
                for path, entry in tree.items():
                    if path not in paths and not any(str(p) in paths for p in PurePosixPath(path).parents):
                        continue
                    validate_directory(path)
                    if entry['type'] == 'tree':
                        archive.writestr(path + '/', b'')
                    elif entry['type'] == 'blob':
                        if path.endswith('/.gitkeep') and entry.get('size') == 0:
                            continue
                        archive.writestr(path, base64.b64decode(api('/git/blobs/' + entry['sha'])['content']))
        output.seek(0)
        return file_response(filename, output, 'application/octet-stream', attachment=True)
    except Exception:
        output.close()
        raise


def file_action(repo_id, name, action, raw, new_name):
    if not repo_id or not valid_name(name):
        raise RepositoryError('Invalid repository.')
    try:
        selected = _selection(raw, action)
        if action == 'rename':
            if not new_name or '/' in new_name or new_name.lower() == '.gitkeep':
                raise RepositoryError('Enter a single file or folder name.')
            validate_directory(new_name)
        options = _contents_options(repo_id, name, 'read' if action == 'download' else 'write')
        base = f'https://api.github.com/repos/{settings.GITHUB_ORG}/{name}'

        def api(endpoint, method='GET', data=None):
            response = requests.request(method, base + endpoint, json=data, **options)
            if response.status_code not in (200, 201):
                raise RepositoryError(f'GitHub returned HTTP {response.status_code}. Refresh and check the repository.')
            return response.json()

        branch = quote(api('')['default_branch'], safe='/')
        head = api('/git/ref/heads/' + branch)['object']['sha']
        root = api('/git/commits/' + head)['tree']['sha']
        snapshot = api('/git/trees/' + root + '?recursive=1')
        if snapshot.get('truncated'):
            raise RepositoryError('GitHub returned an incomplete folder listing. No changes were made.')
        tree = {item['path']: item for item in snapshot['tree']}
        changes = []
        for path, expected in selected.items():
            entry = tree.get(path)
            kind = 'tree' if expected.get('folder') else 'blob'
            if not entry or entry['type'] != kind or (expected.get('sha') and entry['sha'] != expected['sha']):
                raise RepositoryError(f'{path} has changed. Refresh before continuing.')
            changes.append(dict(path=path, mode=entry['mode'], type=kind, sha=None))
        if action == 'download':
            return _download(api, tree, selected, name)
        if action == 'rename':
            target = str(PurePosixPath(path).with_name(new_name))
            if target in tree:
                raise RepositoryError('That name is already in use.')
            changes.append(dict(path=target, mode=entry['mode'], type=kind, sha=entry['sha']))
            message = f'Rename {path} to {target}'
        elif action == 'delete':
            message = f'Delete {len(selected)} selected item(s)'
            # Preserve a folder when its last visible children are removed.
            parents = {path.rpartition('/')[0] for path in selected} - {''}
            remaining = {path.rpartition('/')[0] for path in tree if path not in selected}
            for parent in parents - remaining:
                changes.append(dict(path=parent + '/.gitkeep', mode='100644', type='blob', content=''))
        else:
            raise RepositoryError('Unknown file action.')
        updated = api('/git/trees', 'POST', {'base_tree': snapshot['sha'], 'tree': changes})
        commit = api('/git/commits', 'POST', {'message': message, 'tree': updated['sha'], 'parents': [head]})
        api('/git/refs/heads/' + branch, 'PATCH', {'sha': commit['sha'], 'force': False})
        return JsonResponse({'ok': True})
    except (requests.RequestException, KeyError, ValueError, TypeError):
        raise RepositoryError('Could not verify the GitHub action. Refresh before retrying.') from None
