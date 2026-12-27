"""Restricted Git porcelain for the console's per-admin project working copies."""
import base64
import hashlib
import json
import os
import re
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path

from django.conf import settings

from landing_page import github
from landing_page.file_limits import check_size

# Help and completion use the same inventory as the dispatcher.
USAGE = {
    'bisect': 'start [BAD GOOD] | good [REF] | bad [REF] | skip [REF] | log | reset',
    'notes': 'list | show [REF] | add -m "TEXT" [REF] | append -m "TEXT" [REF] | remove REF',
    'format-patch': '[-N] [REF]  (stdout only)',
    'clone': '[origin]  (the linked repository only, automatic on first use)',
    'status': '[-s] [-b] [--porcelain] [-- PATH...]',
    'add': '[-A | -u] [PATH...]',
    'rm': '[--cached] [-r] PATH...',
    'mv': 'SOURCE DESTINATION',
    'restore': '[--staged] [--worktree] [--source=REF] PATH...',
    'commit': '[-a] [--amend] -m "MESSAGE"',
    'log': '[--oneline] [--graph] [--all] [-N] [REF] [-- PATH...]',
    'show': '[--stat] [REF] [-- PATH...]',
    'diff': '[--staged] [--stat] [REF [REF]] [-- PATH...]',
    'blame': '[REF] PATH',
    'grep': '[-i] [-n] PATTERN [-- PATH...]',
    'branch': '[-a | -r | -v | -d | -m] [NAME] [START]',
    'switch': '[-c] BRANCH [START]',
    'checkout': '[-b] BRANCH [START] | -- PATH...',
    'tag': '[-l | -d] [NAME] [REF]',
    'merge': '[--ff-only | --no-ff] REF | --abort | --continue',
    'rebase': 'REF | --abort | --continue | --skip',
    'cherry-pick': 'REF | --abort | --continue | --skip',
    'revert': 'REF | --abort | --continue | --skip',
    'reset': '[--soft | --mixed | --hard] [REF] [-- PATH...]',
    'stash': '[push [-m "MESSAGE"] | list | show | pop | apply | drop] [stash@{N}]',
    'fetch': '[--prune] [origin [BRANCH]]',
    'pull': '[--ff-only | --rebase] [origin [BRANCH]]',
    'push': '[-u] [origin [BRANCH]]',
    'remote': '[-v]',
    'describe': '[--tags] [--always] [REF]',
    'shortlog': '[-sn] [REF]',
    'reflog': '[--oneline] [-N]',
    'ls-files': '[--stage] [-- PATH...]',
    'rev-parse': '[--short] REF | --abbrev-ref HEAD',
    'clean': '-n [-d]  (preview only)',
}
FLAGS = {
    'status': '-s -b -sb --short --branch --porcelain --ignored',
    'add': '-A -u --all --update', 'rm': '-r --cached',
    'restore': '-S -W --staged --worktree',
    'commit': '-a --all --amend --no-edit --allow-empty',
    'log': '--oneline --graph --decorate --all --stat --name-only --name-status -p --reverse --first-parent',
    'show': '--stat --oneline --name-only --name-status -s',
    'diff': '--stat --cached --staged --name-only --name-status -w --shortstat',
    'branch': '-a -r -v -vv -av -d -m --list --all --merged --no-merged --show-current',
    'switch': '-c --create --detach', 'checkout': '-b --detach',
    'tag': '-l -d --list', 'merge': '--ff-only --no-ff --abort --continue',
    'reset': '--soft --mixed --hard', 'fetch': '--prune -p --tags',
    'pull': '--ff-only --rebase', 'push': '-u --set-upstream --tags',
    'remote': '-v --verbose', 'describe': '--tags --always --long',
    'shortlog': '-s -n -sn -ns', 'reflog': '--oneline',
    'ls-files': '--stage -s', 'rev-parse': '--short --abbrev-ref',
    'clean': '-n -nd -dn --dry-run -d', 'grep': '-i -n -in -l -F',
    'blame': '-w -s', 'stash': '--stat -u --include-untracked',
    **{cmd: '--abort --continue --skip' for cmd in ('rebase', 'revert', 'cherry-pick')},
}
PATH_COMMANDS = {'add', 'rm', 'mv', 'restore', 'ls-files', 'status', 'clean'}
WITH_PATHS = PATH_COMMANDS | {'log', 'show', 'diff', 'checkout', 'reset', 'blame', 'grep'}
NETWORK = {'clone', 'fetch', 'pull', 'push'}
Error = github.RepositoryError


def check_path(path):
    if path == '.':
        return
    github.validate_directory(path.rstrip('/'), allow_github=True)
    if (not path or path.startswith('/') or ':' in path or
            any(part.rstrip(' .').lower() in ('', '.git', 'git~1') for part in path.split('/') if part)):
        raise Error('Use paths inside the project working directory.')


def ref(value):
    if not re.fullmatch(r'[a-zA-Z0-9_][a-zA-Z0-9_./~^+-]*|stash@\{\d+\}', value):
        raise Error('Expected a branch, tag or revision.')
    return value


def parse(args):
    if (not isinstance(args, list) or not args or len(args) > 100 or
            any(not isinstance(v, str) or not v or len(v) > 4096 or '\0' in v for v in args)):
        raise Error('Invalid Git arguments.')
    cmd, *rest = args
    if cmd not in USAGE:
        raise Error('Unsupported command. Use git help.')
    flags, values, paths = [], [], []
    after = False
    while rest:
        arg = rest.pop(0)
        if after:
            paths.append(arg)
        elif arg == '--' and cmd in WITH_PATHS:
            after = True
        elif arg in ('-m', '-am') and (cmd == 'commit' or arg == '-m' and cmd in ('stash', 'notes')) and rest:
            flags.extend([arg, rest.pop(0)])
        elif cmd in ('log', 'reflog', 'format-patch') and re.fullmatch(r'-\d{1,6}|--max-count=\d{1,6}', arg):
            flags.append(arg)
        elif cmd == 'log' and arg == '-n' and rest and re.fullmatch(r'\d{1,6}', rest[0]):
            flags.extend([arg, rest.pop(0)])
        elif cmd == 'restore' and arg.startswith('--source='):
            flags.append('--source=' + ref(arg[9:]))
        elif arg in FLAGS.get(cmd, '').split():
            flags.append(arg)
        elif arg.startswith('-') and arg != '-':
            raise Error('Unsupported option. Use git help ' + cmd)
        else:
            values.append(arg)
    if cmd == 'bisect' and (not values or values[0] not in ('start', 'good', 'bad', 'skip', 'log', 'reset')):
        raise Error('Use git help bisect.')
    if cmd == 'notes':
        verb = values.pop(0) if values else 'list'
        if verb not in ('list', 'show', 'add', 'append', 'remove') or len(values) > 1:
            raise Error('Use git help notes.')
        if (verb in ('add', 'append')) != bool(flags):
            raise Error('Use -m with notes add or append.')
        return [cmd, verb, *flags, *map(ref, values)]
    if cmd == 'format-patch':
        flags.append('--stdout')
    if cmd in NETWORK:
        if values and values[0] != 'origin' or len(values) > (1 if cmd == 'clone' else 2):
            raise Error('Only the linked origin is available.')
        if len(values) == 2:
            ref(values[1])
        return [cmd, *flags, *values]
    if cmd in PATH_COMMANDS:
        paths = values + paths
        values = []
    if cmd == 'blame' and not paths and values:
        paths.append(values.pop())
    if cmd == 'grep':
        if not values:
            raise Error('Specify a search pattern.')
        flags.extend(['-e', values.pop(0)])
        paths = values + paths
        values = []
    for path in paths:
        check_path(path)
    if cmd == 'stash':
        verb = values.pop(0) if values else 'push'
        if verb not in ('push', 'list', 'show', 'apply', 'pop', 'drop') or len(values) > 1:
            raise Error('Use git help stash.')
        if values and not re.fullmatch(r'stash@\{\d+\}', values[0]):
            raise Error('Expected stash@{N}.')
        return [cmd, verb, *flags, *values]
    if cmd in ('remote', 'reflog', 'commit') and values:
        raise Error('Use git help ' + cmd)
    if cmd == 'commit' and not any(x in flags for x in ('-m', '-am', '--no-edit')):
        raise Error('Provide a commit message with -m.')
    if cmd == 'clean' and not any('n' in f for f in flags):
        raise Error('Only git clean previews are supported.')
    if cmd == 'shortlog' and not values:
        values.append('HEAD')
    for value in values:
        if value == '-' and cmd in ('switch', 'checkout'):
            continue
        if cmd == 'show' and ':' in value:
            revision, path = value.split(':', 1)
            ref(revision)
            check_path(path)
            continue
        if cmd in ('diff', 'log', 'show', 'blame', 'reset') and not after and (
                ' ' in value or value.startswith('.') or value.endswith('/')):
            check_path(value)
            continue
        if any(part in ('..', '.git') for part in value.lower().split('/')):
            raise Error('Invalid repository path.')
        ref(value)
    return [cmd, *flags, *values, *(['--', *paths] if paths or after else [])]


def workspace(user, repo):
    base = Path(getattr(settings, 'CONSOLE_GIT_ROOT', Path.home() / '.swampworks-git'))
    return base / str(user.pk) / str(repo)


def run(directory, args, user, auth=None):
    # No inherited Git config, credentials, external diff drivers, hooks or interactive prompts.
    env = {k: v for k, v in os.environ.items() if k.upper() in
           ('PATH', 'SYSTEMROOT', 'WINDIR', 'TEMP', 'TMP', 'TMPDIR', 'LANG')}
    env.update(GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT='0',
               GIT_EDITOR='true', GIT_MERGE_AUTOEDIT='no', GIT_ALLOW_PROTOCOL='https',
               GIT_LITERAL_PATHSPECS='1', GIT_PAGER='cat', GIT_ATTR_NOSYSTEM='1')
    if auth:
        env.update(GIT_CONFIG_COUNT='1', GIT_CONFIG_KEY_0='http.https://github.com/.extraHeader',
                   GIT_CONFIG_VALUE_0='Authorization: Basic ' + auth)
    command = ['git', '--no-pager', '-c', 'core.hooksPath=' + os.devnull,
               '-c', 'core.symlinks=false', '-c', 'http.followRedirects=false',
               '-c', 'credential.helper=', '-c', 'user.name=' + user.username,
               '-c', f'user.email=swampworks-{user.pk}@users.noreply.github.com', *args]
    with tempfile.TemporaryFile() as output:
        result = subprocess.run(command, cwd=directory, env=env, stdin=subprocess.DEVNULL,
                                stdout=output, stderr=subprocess.STDOUT, timeout=90)
        output.seek(0)
        text = output.read(1024 * 1024).decode('utf-8', 'replace')
        if output.read(1):
            text += '\n[Output truncated at 1 MiB]'
    if auth:
        text = text.replace(auth, '[redacted]')
    return result.returncode, text.rstrip('\n')


def credentials(repo, name, write=False):
    options = github._contents_options(repo, name, 'write' if write else 'read')
    token = options['headers']['Authorization'].split(' ', 1)[1]
    return base64.b64encode(('x-access-token:' + token).encode()).decode()


@contextmanager
def locked(root):
    root.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    lock = root.with_suffix('.lock')
    try:
        lock.mkdir()
    except FileExistsError:
        raise Error('Another Git operation is running. Try again shortly.') from None
    try:
        yield
    finally:
        lock.rmdir()


def execute(request, project):
    repo, name = project.github_repo_id, project.files_name
    if not repo or not github.valid_name(name) or not re.fullmatch(r'[a-zA-Z0-9_-]+', settings.GITHUB_ORG):
        raise Error('This project needs a linked GitHub repository.')
    args = parse(json.loads(request.POST['args']))
    root = workspace(request.user, repo)
    url = f'https://github.com/{settings.GITHUB_ORG}/{name}.git'
    with locked(root):
        created = not root.exists()
        if created:
            with tempfile.TemporaryDirectory(dir=root.parent) as tmp:
                code, text = run(root.parent, ['clone', '--no-local', '--', url, tmp],
                                 request.user, credentials(repo, name))
                if code:
                    raise Error(text or 'Clone failed.')
                Path(tmp).rename(root)
        if not (root / '.git').is_dir():
            raise Error('Working copy is unavailable.')
        if args[0] == 'clone':
            return {'text': 'Cloned origin.' if created else 'Working copy already exists.', 'created': created}
        auth = None
        if args[0] in NETWORK:
            if run(root, ['remote', 'get-url', 'origin'], request.user) != (0, url):
                raise Error('The linked origin has changed.')
            auth = credentials(repo, name, args[0] == 'push')
        folder = request.POST.get('path') or '.'
        check_path(folder)
        cwd = root / folder
        if not cwd.is_dir() or not cwd.resolve().is_relative_to(root.resolve()):
            raise Error('Folder unavailable. Run Git from src.')
        code, text = run(cwd, args, request.user, auth)
        return {'text': text, 'failed': bool(code), 'created': created}


def tree(root):
    entries = []
    for directory, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d.lower() != '.git')
        for name in dirs + sorted(files):
            path = (Path(directory) / name).relative_to(root).as_posix()
            entries.append({'path': path, 'directory': name in dirs})
    return entries


def file_contents(root, path, upload=None, sha=None):
    check_path(path)
    file = root / path
    if not file.is_file() or file.is_symlink() or not file.resolve().is_relative_to(root.resolve()):
        raise Error('File unavailable in working copy.')
    check_size(file.stat().st_size, Error)
    if upload:
        check_size(upload.size, Error)
    data = file.read_bytes()
    version = hashlib.sha256(data).hexdigest()
    if upload is not None:
        github.validate_directory(path)
        if sha != version:
            raise Error('File changed. Reopen it before saving.')
        data = upload.read()
        file.write_bytes(data)
        version = hashlib.sha256(data).hexdigest()
    return data, version
