"""Self-contained reference shared by the online and downloadable console manual."""
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache

from .checklist import SECTIONS
from .console_git import FLAGS, USAGE


# Each entry has a synopsis, argument notes and an optional example.
GROUPS = {
    'Console basics': [
        ('run [-f PATH | --file PATH]', 'Run a trusted UTF-8 text script with one console command per line. Use run to choose a local file or supply a SwampWorks path with -f or --file. Blank lines, # comments and shebangs are ignored. Commands share the current directory and wait for tests and editors. Errors stop the script and report a line number. Ctrl+C skips remaining commands. Earlier changes are kept. Shell programs, pipes, variables and nested scripts are unsupported.', 'run -f "src/checks.sh"'),
        ('docs', 'Open this reference in a new tab. Download all docs saves a searchable HTML copy for offline use.', ''),
        ('help [COMMAND]', 'List commands or explain one command. COMMAND -h and COMMAND --help also show usage.', 'help edit'),
        ('history', 'Show commands entered in this tab. Use the up and down arrows to recall them. Use list history for website changes.', ''),
        ('clear', 'Clear terminal output while keeping command history.', ''),
    ],
    'Navigation': [
        ('pwd', 'Print the current directory, starting at ~.', ''),
        ('ls [-a] [-l] [-1] [PATH ...]', 'List one or more paths, or the current folder. -a includes hidden names, -l labels files and directories, and -1 uses the default single-column layout. Combine flags freely.', 'ls -al src images'),
        ('cd [PATH]', 'Enter a directory. No argument, / or ~ returns to the root. Use .. for the parent, . for the current directory and - for the previous directory.', 'cd "Boat Club/src"'),
        ('pushd PATH', 'Save the current directory on the stack and enter PATH.', 'pushd ~/'),
        ('popd', 'Remove the most recently saved directory from the stack and return to it.', ''),
        ('dirs', 'Print the current directory followed by saved directories, newest first.', ''),
        ('tree [PATH]', 'Show the complete directory tree, including hidden entries. Defaults to the current folder.', 'tree src'),
        ('find [PATH] [-name PATTERN]', 'Search recursively from PATH or the current directory. Match names with * for any sequence and ? for one character. Put -name last with its pattern.', 'find src -name "*.py"'),
        ('goto [PAGE | -u URL | --url URL]', 'Open a page in a new tab. Use a navbar title, Projects/NAME, or -u / --url with a same-site URL. Without arguments, open Admin at root, the files page inside src, or the project editor elsewhere in a project.', 'goto "Project Ideas"'),
    ],
    'Files and tables': [
        ('cat [-f | --full] FILE [FILE ...]', 'Read the first 50 lines of each file. -f or --full shows all lines. Team data appears as a table. Binary files, images and PDFs open in a new tab.', 'cat -f src/README.md'),
        ('down FILE', 'Download the complete file with its original name. The team table downloads as CSV and root records as JSON.', 'down /ideas'),
        ('edit [FILE] [-o | --open | -f SOURCE | --file SOURCE | -a | --all]', 'Open a file in the editor or enter a path when prompted. Ctrl+O or Ctrl+S saves and Ctrl+X exits. Binary content uses Base64. Use -o or --open to replace from your computer, or -f or --file to copy a SwampWorks path. Both preserve the destination name. Use -a or --all for the full team CSV or root JSON. Removing team rows revokes access. Editing history can disrupt undo and redo.', 'edit -a team'),
        ('edit team ROW COLUMN VALUE', 'Use zero-based indexes without the header. Column 0 takes a full name and column 1 takes Member or Leader. To assign an account in column 0, use -u or --username before a username, or -e or --email before an email. Changes save immediately.', 'edit team 0 0 -u alex'),
        ('edit /users [-u USERNAME | --username USERNAME | -e EMAIL | --email EMAIL]', 'Open one account by unique username or email, keeping both names visible. Omit the selector to edit the complete users file. Keep read-only fields and row order intact.', 'edit /users --email alex@example.org'),
    ],
    'Administration': [
        ('list [CATEGORY]', 'Show available categories or list records. Categories include projects, pending, approved, repositories, ideas (project ideas), users, admins, meetings (meeting), contacts, teams, images, history, pages, tests, files and commands.', 'list pending'),
        ('reject [NAME | #ID]', 'Reject a pending project by exact title or numeric ID. Omit the argument for the current project. Confirming removes the project. Use undo -p Admin to restore it.', 'reject #42'),
        ('undo [-a | --all | -p [PAGE] | --page [PAGE]]', 'Undo your latest available website change. -a or --all is the default. -p or --page limits the action to one page. An empty page selects all pages. Use list pages to see titles.', 'undo -p "Project Ideas"'),
        ('redo [-a | --all | -p [PAGE] | --page [PAGE]]', 'Reapply an undone website change. The default and -a or --all cover all pages. Use -p or --page with a title or Projects/NAME for one page.', 'redo --page Admin'),
        ('test [-a | 1-9]', 'Without arguments, show the numbered sections. -a runs every section, including those beyond 9. Choose a number below for one section. Results stream in the terminal. Ctrl+C cancels when no text is selected.', 'test 1'),
    ],
    'Git': [
        ('git COMMAND [ARGS ...]', 'Run inside a linked project. The first operation creates a private working copy. Edits then stay local until staged, committed and pushed. Only origin is available. REF means a branch, tag or revision. Use -- before literal file paths. Use git help or git help COMMAND for usage.', 'git log --oneline -5'),
    ],
}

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
def reference(request):
    if not request.session.get('is_admin'):
        return redirect('accounts:admin_login')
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
