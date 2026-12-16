import re
import time
from pathlib import Path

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


def create_repository(name, key, user_id):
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
            raise RepositoryError(error)
        result = _post(path, auth.json()['token'], {'name': name, 'private': True})
        if result.status_code == 422:
            raise RepositoryError('GitHub rejected this name. It may already be taken.')
        if result.status_code == 429 or (result.status_code == 403 and (
                result.headers.get('X-RateLimit-Remaining') == '0' or 'Retry-After' in result.headers)):
            raise RepositoryError('GitHub rate limit reached. Please retry later.')
        if result.status_code == 403:
            raise RepositoryError('GitHub denied creation (403). Check Repository creation write access and private repository policies.')
        if result.status_code != 201:
            raise RepositoryError(f'GitHub repository creation failed (HTTP {result.status_code}). Check the installation and account settings.')
    except (requests.RequestException, KeyError, ValueError, TypeError):
        cache.delete(lock)
        raise RepositoryError('Could not verify creation. Check GitHub before retrying.') from None
    except RepositoryError:
        cache.delete(lock)
        raise
