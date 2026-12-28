"""Console release label for checkouts and source-only deployments."""
import os
import subprocess

from django.conf import settings


def main_commit_count():
    configured = os.environ.get('SWAMPWORKS_MAIN_COMMIT', '').strip()
    if configured.isdecimal():
        return int(configured)
    root = settings.BASE_DIR.parent
    if not (root / '.git').exists():
        return None
    # A shallow clone only knows part of the history.
    try:
        for ref in ('refs/heads/main', 'refs/remotes/origin/main'):
            result = subprocess.run(
                ['git', 'rev-parse', '--is-shallow-repository', '--verify', ref],
                cwd=root, capture_output=True, text=True, timeout=2,
            )
            if result.returncode:
                continue
            shallow, revision = result.stdout.splitlines()
            if shallow != 'false':
                return None
            count = subprocess.check_output(
                ['git', 'rev-list', '--count', revision], cwd=root,
                stderr=subprocess.DEVNULL, text=True, timeout=2,
            )
            return int(count)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    return None
