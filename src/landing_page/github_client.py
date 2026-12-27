import re
import time
from pathlib import Path

import requests
from django.conf import settings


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
