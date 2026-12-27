"""Self-contained reference shared by the online and downloadable console manual."""
import json
from pathlib import Path

from django.contrib.auth.decorators import login_required

from accounts.permissions import admin_required
from django.shortcuts import render
from django.views.decorators.cache import never_cache

from .checklist import SECTIONS
from .console_git import FLAGS, USAGE


# Each entry has a synopsis, argument notes and an optional example.
GROUPS = json.loads(Path(__file__).with_name('console_commands.json').read_text(encoding='utf8'))

GIT_NOTES = {
    'clone': 'Create the working copy from the linked origin.',
    'status': 'Show changed files. Use short, branch, machine-readable or ignored-file output.',
    'add': 'Stage paths. -A stages all changes and -u updates tracked paths.',
    'rm': 'Remove tracked paths. --cached keeps disk copies. -r includes folders.',
    'mv': 'Move or rename a tracked file or directory.',
    'restore': 'Restore files from the index or --source=REF. -S targets staged changes and -W the working tree. Local edits can be lost.',
    'commit': 'Record staged changes. -a includes tracked changes. -am combines that with a message. --amend replaces the last commit. --no-edit reuses its message.',
    'log': 'Browse commit history. Limit results with -N, -n N or --max-count=N. -p includes patches.',
    'show': 'Inspect a revision or REF:path. -s hides the patch.',
    'diff': 'Compare files or revisions. --cached and --staged show staged changes. -w ignores whitespace.',
    'blame': 'Show the last commit for each line. -w ignores whitespace and -s hides author and date.',
    'grep': 'Search tracked files. -i ignores case, -n adds line numbers, -l lists filenames and -F matches literal text.',
    'branch': 'List or create branches. -a includes remote branches, -r selects remote branches, -v adds detail, -d deletes a merged branch and -m renames.',
    'switch': 'Change branches. -c creates one from START. --detach checks out a revision directly.',
    'checkout': 'Check out a branch, create one with -b, or restore paths after --. Restoring discards unstaged changes.',
    'tag': 'List tags with -l, create a tag at REF, or remove a local tag with -d.',
    'merge': 'Combine histories. --ff-only requires a fast-forward and --no-ff creates a merge commit.',
    'rebase': 'Replay commits onto REF. This rewrites local history.',
    'cherry-pick': 'Apply the changes introduced by a selected commit.',
    'revert': 'Create a commit that reverses an earlier commit.',
    'reset': 'Move the branch or unstage paths. --soft keeps the index, --mixed resets it and --hard also discards tracked working changes.',
    'stash': 'Save changes with push, inspect with list or show, restore with apply or pop, or discard with drop. -u includes untracked files. N starts at 0.',
    'fetch': 'Update remote references. --prune removes stale references and --tags includes tags.',
    'pull': 'Fetch and integrate remote changes. Choose fast-forward only or replay local commits with --rebase.',
    'push': 'Publish commits to origin. -u sets the upstream branch and --tags publishes tags.',
    'remote': 'List remotes. -v includes URLs.',
    'describe': 'Name a revision using a nearby tag. --always falls back to the commit ID.',
    'shortlog': 'Group commits by author. -s shows totals and -n sorts by count.',
    'reflog': 'Show local reference movements. Limit entries with -N or --max-count=N.',
    'ls-files': 'List indexed paths. -s includes staging information.',
    'rev-parse': 'Resolve a revision. --short abbreviates its ID and --abbrev-ref HEAD shows the branch.',
    'clean': 'Preview untracked files. -d includes directories. Deletion is disabled.',
    'bisect': 'Start a search for a regression. Mark revisions good or bad, skip uncertain revisions, view the log or reset to finish.',
    'notes': 'List, show, add, append or remove commit notes. Supply text with -m.',
    'format-patch': 'Print patches for a revision range. Limit output with -N or --max-count=N.',
}


def sidebar_name(usage):
    words = usage.split()
    if words[0] == 'edit' and words[1] in ('team', '/users'):
        return ' '.join(words[:2])
    return words[0]


@never_cache
@login_required
@admin_required()
def reference(request):
    download = request.GET.get('download') == '1'
    response = render(request, 'dashboard/console_docs.html', {
        'groups': {
            group: [(sidebar_name(usage), usage, notes, example) for usage, notes, example in entries]
            for group, entries in GROUPS.items()
        },
        'tests': [title for title, _ in SECTIONS.values()][:9],
        'git': [(name, usage, GIT_NOTES[name], FLAGS.get(name)) for name, usage in sorted(USAGE.items())],
        'download': download,
    })
    if download:
        response['Content-Disposition'] = 'attachment; filename="SwampWorks-Console-Docs.html"'
    return response
