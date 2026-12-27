from django.conf import settings
from django.core.cache import cache

from . import github_client as client
from .github_client import RepositoryError


def _repository_path(installation, bearer, owner):
    response = client.requests.get(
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
    bearer = client._app_token()
    installation = settings.GITHUB_INSTALLATION_ID
    org = settings.GITHUB_ORG
    if not cache.add(f'github:user:{user_id}', True, timeout=10):
        raise RepositoryError('Please wait 10 seconds before trying again.')
    lock = f'github:create:{key}'
    if not cache.add(lock, True, timeout=60):
        raise RepositoryError('Repository creation is in progress. Reload in a minute.')
    try:
        path = _repository_path(installation, bearer, org)
        auth = client._post(f'/app/installations/{installation}/access_tokens', bearer,
                     {'permissions': {'repository_creation': 'write'}})
        if auth.status_code != 201:
            raise RepositoryError('Check GitHub App repository creation permissions.')
        result = client._post(path, auth.json()['token'], {'name': name, 'private': True, 'auto_init': True})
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
    except (client.requests.RequestException, KeyError, ValueError, TypeError):
        cache.delete(lock)
        raise RepositoryError('Could not verify creation. Check GitHub before retrying.') from None
    except RepositoryError:
        cache.delete(lock)
        raise
