# SwampWorks Coding Club

SwampWorks is Green Level High School’s coding club website. Members can find meetings, pitch ideas, publish team projects and work on GitHub files together. Club admins review submissions, manage accounts, run checks and use a browser-based console.

[Access](#access) · [Club website](#club-website) · [Project files](#project-files) · [Debugging](#debugging) · [Admin console](#admin-console) · [Setup](#setup) · [Development](#development)

## Access

| Role | Available actions |
| --- | --- |
| Visitor | Browse meetings, approved projects, ideas and contacts. Register, sign in or request a password reset. |
| Signed-in user | Submit projects, post ideas, open the dashboard and undo eligible changes. |
| Linked team member | View and edit the team’s pending and approved projects, change status and manage connected files. |
| Club admin | Manage all projects, review submissions, manage accounts and roles, maintain meetings and contacts, remove ideas and run checks. The console requires a separate unlock. |
| Django staff | Use the separate Django administration site at `/admin/` according to Django permissions. |

**To edit an approved project**, sign in with the account listed on its team, open the project and choose **Edit** or **Edit files**. A matching display name alone does not grant access. If the project has no connected repository, file editing is disabled.

## Club website

### Club home, navigation and layout

Home and About Us share `/` and `/about/`.

- The home page and About Us route present the club, its purpose and meeting information. View Projects and Share an Idea lead to the relevant pages.
- Responsive Bootstrap layout with SwampWorks branding, green primary controls, active navigation links and a collapsible menu for smaller screens.
- Projects dropdown links to All Projects and individual approved projects, grouped into Current and Previous Projects and sorted by title within groups.
- Navigation includes Project Ideas and Contact. Visitors see Log In and Sign Up. Signed-in users see their full name or username, history controls, Admin access and a Log Out confirmation dialog.
- Admins see a pending-project badge beside Admin when submissions await review. Counts above 99 display as 99+.
- Shared footer contains club and school information, navigation links and a contact strip populated from the contact directory. The file manager uses its own toolbar instead of the standard navigation and footer.

### Meetings and calendar

- The home page shows the next scheduled meeting and a list of meetings dated today or later, ordered by date and time. Empty states explain when none are scheduled.
- Sunday-first monthly calendar highlights today and shows meeting badges on the corresponding dates. A day can contain multiple meetings.
- Previous and Next controls cross year boundaries. Month and year are in the URL. The calendar updates without reloading the whole page, supports browser Back and Forward, and falls back to normal navigation if the fetch fails.
- Admins can add meetings with a title, date, optional time and description. Saving takes them to the meeting month. They can remove a meeting from its calendar badge. Meeting changes support site undo and redo.

### Accounts and administration

Use `/accounts/register/`, `/accounts/login/` and `/dashboard/` for membership. The club admin area is at `/dashboard/admin/`.

- Registration collects first and last names, username, email, password and confirmation. Forms report validation errors, including username conflicts and mismatched passwords. Successful registration signs the user in.
- Username/password login reports invalid credentials. Signed-in users visiting login or registration go to the restricted dashboard, which greets the user and provides a logout link.
- **Forgot password?** Request a reset at `/accounts/password-reset/`. Follow the email link, choose and confirm a new password, then sign in. Repeated requests for the same address are limited to one per minute.
- **Admin activation.** A signed-in user can open `/accounts/admin-login/`, enter the admin passkey and verify a six-digit email code to gain a persistent admin role. Existing admins skip activation. Role changes take effect on the next request.
- **Email codes** for admin activation and console access are single-use, tied to the current session and valid for ten minutes. Each allows five attempts. Wait one minute before requesting another code.
- **User directory.** Admins can create accounts and see usernames, full names, email addresses, roles and join dates. Archived accounts are hidden.
- **Role changes.** An admin can request another account’s promotion. The requesting admin confirms a one-use email link, then the recipient signs in and accepts a separate invitation. Each step has a 48-hour window. The site checks that the requester is still an active admin.
- Admins can confirm demotion without an email. Demotion clears pending promotion details. The dashboard prevents changing one's own role or deleting one's own account.
- Confirmed account deletion disables and archives the user for the one-day undo window. Restoration reactivates the account as appropriate. Expired archives are removed during cleanup.
- The separate Django admin registers users, projects, ideas, meetings and contacts. Project administration includes approval and status filters, project images and team members.

### Project showcase and submissions

Browse `/projects/`, open `/projects/<id>/` for details or use `/projects/<id>/edit/` to make changes.

- Public project listings separate ongoing and completed work. Cards open the full project page. Cards and details present titles, descriptions, photos, technology badges, team names and roles where supplied.
- Multi-image projects have a photo carousel with indicators and previous/next controls. Comma-separated technology names become individual badges.
- Signed-in users can submit a title, description, technologies, one or more photos, a team and optional GitHub files. At least one photo is required. Repository files do not count as project photos.
- Team selection uses searchable account dropdowns. Duplicate display names are distinguished by username. Faded spare rows become active as users fill them in. Extra rows are added dynamically and unused rows can stay blank. In the Add Project picker, Enter selects the first match and Down Arrow moves focus into the results without submitting the form.
- Each person can appear only once per project. Roles are Member and Leader, with at most one Leader. Editing also supports older manually entered names and roles, adding members, changing assignments and removing team members.
- Form errors are shown on the page. Successful submission displays a receipt message and places the project in the approval queue.
- A configured admin mailbox receives the title, description and review link. A submission can still be saved if notification delivery fails.
- The Awaiting Approval section is limited to projects linked to the signed-in member. Admins can review all pending submissions. Pending detail pages are restricted to the team and admins.
- Admins can review, edit, approve or reject submissions. Approval records the approving admin and time and publishes the project. Rejection removes it after confirmation. Admins can also confirm deletion of a listed project.
- Linked team members and admins can edit descriptions, titles, technologies, status, team assignments and photos before or after approval. They can add photos or mark existing ones for removal. Status can also be updated from the project listing.
- Edit access depends on the linked user account. A matching display name alone does not grant access. Team membership does not grant moderation privileges.
- Connected projects offer Edit files from the detail and edit pages. The edit page explains when no repository is connected and disables the button.

### Project ideas and contacts

Visit `/ideas/` and `/contact/`.

- Anyone can browse ideas, newest first. Signed-in users can post a text description without an image. Ideas appear immediately, without project approval. Line breaks are preserved.
- The configured admin mailbox receives a separate idea notification with the idea text and a link. Admins can confirm removal of ideas.
- The public contact directory lists names, roles and clickable email addresses. Admins can create, edit and confirm removal of contacts.
- The footer uses the first matching President and Vice President entries, ignoring role capitalization. Changes to those contacts update the footer.

### Website undo and redo

- Signed-in users have per-user undo and redo controls. Buttons indicate whether an eligible action is available and update as history expires.
- `Ctrl+Z` and `Ctrl+Y` operate on the current page or project. `Ctrl+Shift+Z` and `Ctrl+Shift+Y` operate across pages and return to the affected page. The affected section is highlighted in yellow and fades back to normal.
- Website shortcuts leave typing and editing shortcuts to focused form fields.
- Tracked changes include meeting creation/removal, project submission, editing, status, moderation and deletion, ideas, contacts, user creation, account deletion and role changes. Related project photos and team records are grouped with their project change.
- History lasts one day. New changes clear redo entries for that document. Unchanged saves do not create entries. The site checks permissions, current membership, related accounts and record state before restoring a change. It skips stale entries that would overwrite subsequent changes.
- Restoring admin privileges still requires email confirmation. Site history is separate from text-editor undo and GitHub file versions.

## Project files

Open **Add files** during submission at `/projects/new/files/` or **Edit files** on a connected project at `/projects/<id>/files/`.

### GitHub repositories and project drafts

- Add files opens a dedicated tab during project creation. Each draft uses a signed identifier and session data to keep its file selection separate.
- A naming dialog can suggest the project title without spaces. Users can revise the name or confirm it. GitHub names are validated and the confirmed repository name stays fixed even when the project title changes.
- With GitHub configured, confirmation immediately creates an initialized private repository under the configured account or organization. Creation does not wait for project submission or approval.
- The site stores the repository name and GitHub ID with the submitted project. There is no picker for attaching an existing repository or creating one on an existing project's edit page. Leaving a draft or removing a website project does not automatically delete the GitHub repository.
- The GitHub App uses installation credentials and repository-scoped access for file operations. Creation includes account checks, throttling, duplicate request protection and errors for unavailable names or missing permissions.
- File actions require a signed-in user with the relevant draft, team access or admin access. The app reports missing connections and installation or Contents permission problems. Uploads are disabled without an active link.

### File browsing, selection and search

- The manager lists files and folders in a table with selection controls, file name, type, date added, size and actions. Files and folders have distinct icons. Folder rows have a pale green background.
- Date added uses the GitHub committer timestamp for the latest commit at the path. Dates are cached by repository, path and file version. They can be retrieved again after refresh. Missing dates sort last.
- Click a column heading to cycle through ascending, descending and original order. Names and types use case-insensitive natural sorting. Dates and sizes use their underlying values. New uploads respect the active sort.
- Open a folder in its own directory view. Click slash-separated breadcrumbs to return to a parent or the repository root. Folder URLs support browser Back and Forward, including during an upload.
- The toolbar Back button retraces folder visits. A yellow border indicates that the next click attempts to close the tab. The original project form can retain unsaved work in its tab.
- Individual checkboxes and a select-all checkbox support multiple selection. The header shows a partial selection when appropriate.
- Case-insensitive search filters names in the current directory. Search subdirectories loads nested listings and shows paths to distinguish matches. Click the X or press Escape to clear. Empty directories disable search. If a nested listing fails, the page warns that results may be incomplete.
- A right-click menu offers actions for empty space, selections, individual rows and uploads. It supports keyboard navigation, Escape and outside-click dismissal. Text fields and dialogs retain their normal context menus.

### Creating, uploading and managing files

- Create file and Create folder dialogs accept a name in the current directory. The app checks for conflicts and reserved paths. New files start empty. Empty folders use a hidden .gitkeep placeholder.
- One Upload menu offers multiple files or a folder. Folder uploads retain nested paths. Empty local directories are not included in a folder upload. Existing folder names are protected against accidental merging.
- Uploads are queued and committed to GitHub one file at a time. The limit is 10 MiB per file. Replacing an existing file requires confirmation and its current GitHub version. Invalid paths and reserved names are rejected.
- Pending rows show a name, progress bar, percentage, transferred/total bytes and Cancel. A folder aggregates child progress. Open it during transfer to inspect subfolders and individual files.
- The status line distinguishes transfer from saving to GitHub. Stable progress rows, fixed counter space and automatic scrolling help follow the queue. Completed items return to the regular columns and briefly flash green.
- Cancel removes queued work. For saves already in progress the site can use signed upload receipts to remove newly committed files or restore replaced content. Folder cancellation covers previously saved children in that batch. Version conflicts and unsuccessful rollbacks are reported.
- The page warns before leaving during active uploads and summarizes successes, cancellations and errors at the end of the batch.
- Green arrow: download a single file directly or a folder/multiple items as a ZIP. Selecting a folder and its descendants avoids duplicate entries.
- Blue pencil: rename one file or folder. The control is disabled for checked items in a multi-selection. A conflicting destination name is rejected.
- Gray list: open a file's version history. The button remains visible and disabled on folder rows so the action columns stay aligned.
- Red trash can: confirm deletion of the selected paths, including folder contents. Download and delete apply to the checked group when invoked on a checked row. Rename and delete update GitHub through commits and check for conflicting changes.

### Text editing and previews

- Click a text filename to open a near-full-screen editor over a blurred background. The full repository path is shown at the top. Text editing supports UTF-8 files up to 10 MiB. Binary content is not editable as text.
- A scroll-synchronized gutter displays line numbers. Extension-based syntax highlighting colors keywords, comments, literals, strings, types, functions and markup in common programming, configuration and web formats. Files over 250,000 characters keep line numbers without highlighting.
- The editor autosaves after 1.2 seconds of inactivity. Ctrl+S or Cmd+S saves immediately. Writes are serialized, use the previous GitHub file version and preserve the detected line ending and UTF-8 byte order mark.
- Undo and redo buttons and keyboard shortcuts operate within the open file. `Ctrl+Z` undoes, `Ctrl+Y` or `Ctrl+Shift+Z` redoes, and the editor also supports Command-key equivalents. A new edit clears the redo stack. History survives autosave. The X or Escape saves and closes the editor, clearing that editing session's history.
- Failed saves leave the editor open for retry. Users can explicitly discard unsaved changes after a failure. Leaving with unsaved edits triggers a browser warning.
- Markdown files have Edit and Preview tabs. Preview renders the latest text, including unsaved edits, with tables, strikethrough, formatted code and supported relative assets. Raw HTML is disabled.
- Supported images open in new tabs, including PNG, APNG, JPEG, GIF, WebP, AVIF, BMP, ICO and SVG. SVG responses are sandboxed.
- PDFs open in the browser's own viewer. Available annotation or editing tools depend on the browser. Browser PDF edits do not autosave to GitHub.

### GitHub file version history

- The history dialog shows timestamped commits for the selected path. Current is the rightmost tab in the scrolling strip. Load older retrieves additional batches of 25 commits. Left and Right Arrow switch between loaded revisions. History errors offer retry and a current-file fallback.
- Text revisions open read-only with line numbers and syntax highlighting. Binary revisions show file information instead of a text comparison.
- See changes starts off. Turning it on compares the pinned current snapshot directly with the selected revision. The full file stays visible with old and new line numbers, syntax highlighting and addition/deletion totals. Red minus lines would be removed by reverting. Green plus lines would be restored. Comparing Current with itself shows no changes.
- The dated Revert button requests confirmation. Restoration writes a new GitHub commit, preserving intervening history. The site checks the current file version and disables reverting to identical content.

## Debugging

Open **Admin → Debugging** at `/dashboard/admin/`. Choose **Test all** or the **Test** button beside one section. Confirm the run in the dialog. A full run can take longer than an individual section.

- Results appear as checks finish. Green checks indicate passes, red crosses and shaded rows indicate failures, and unavailable checks have no confirmed result. Each section shows its last run time. Results expire after seven days, while the timestamp remains.
- A fixed progress footer shows completed and total checks across pages. Navigation remains available while other actions are disabled for the tester. **Cancel** stops the worker and keeps the previous saved reports.
- At completion the footer turns green, yellow or red according to the results, then fades away. The console’s `test` command streams results in the terminal without the website progress footer.
- Checks use a disposable worker, temporary data and an offline browser fixture. Browser checks require a compatible Chromium-based browser. Set `TEST_BROWSER` to its executable if automatic detection fails.
- **GitHub version history** can give inconsistent results during **Test all**. Run that section separately to confirm a failure.

### Check sections

| Console shortcut | Section | Checks |
| --- | --- | ---: |
| `test 1` | Navigation and layout | 6 |
| `test 2` | Meetings and calendar | 4 |
| `test 3` | Accounts and administration | 11 |
| `test 4` | Projects and teams | 14 |
| `test 5` | Ideas and contacts | 6 |
| `test 6` | Website undo and redo | 10 |
| `test 7` | GitHub repositories and drafts | 8 |
| `test 8` | File browsing and search | 9 |
| `test 9` | Uploads and file operations | 11 |
| Dashboard or `test -a` | Editor and previews | 9 |
| Dashboard or `test -a` | GitHub version history | 5 |
| Dashboard or `test -a` | Operation and maintenance | 5 |

## Admin console

Choose **Launch console** in Debugging or open `/dashboard/admin/console/`. Enter the separate console passkey and the verification code sent to your account. **Go to docs** and `docs` open the searchable console manual in a new tab at `/dashboard/admin/console/docs/`. **Download all docs** saves the reference as a standalone HTML file.

The terminal shows the main commit count and current directory. Press **Enter** on a blank line for a fresh prompt, **Up/Down** to recall commands and **Tab** to complete commands, paths and supported arguments. Quote names containing spaces. Append `-d` or `--down` to download command output. For Git use `--down` because `-d` can be a Git option.

### Directory layout

| Path | Contents |
| --- | --- |
| `~/meeting`, `~/users`, `~/ideas` | JSON records for meetings, accounts and project ideas. |
| `~/history` | Website undo and redo records. Editing these can disrupt history. |
| `~/PROJECT/` | A directory for each project, including pending submissions. |
| `src/` | The project’s linked GitHub source tree, loaded on demand, or an empty directory when unlinked. |
| `images/` | Project photos, separate from repository files. |
| `title`, `status`, `about`, `built` | Project title, status, description and technologies. |
| `team` | A two-column name and role table. Changes to membership affect project access. |

For example, to inspect a project without changing it, replace `Boat Club` with a name from `ls`.

```text
ls
cd "Boat Club"
cat about team
tree src
find src -name "*.py"
```

### Command reference

#### Console basics

- `run [-f PATH | --file PATH]` — Run a trusted UTF-8 text script with one console command per line. Use run to choose a local file or supply a SwampWorks path with -f or --file. Blank lines, # comments and shebangs are ignored. Commands share the current directory and wait for tests and editors. Errors stop the script and report a line number. Ctrl+C skips remaining commands. Earlier changes are kept. Shell programs, pipes, variables and nested scripts are unsupported. For example, `run -f "src/checks.sh"`.
- `docs` — Open this reference in a new tab. Download all docs saves a searchable HTML copy for offline use.
- `help [COMMAND]` — List commands or explain one command. COMMAND -h and COMMAND --help also show usage. For example, `help edit`.
- `history` — Show commands entered in this tab. Use the up and down arrows to recall them. Use list history for website changes.
- `clear` — Clear terminal output while keeping command history.

#### Navigation

- `pwd` — Print the current directory, starting at ~.
- `ls [-a] [-l] [-1] [PATH ...]` — List one or more paths, or the current folder. -a includes hidden names, -l labels files and directories, and -1 uses the default single-column layout. Combine flags freely. For example, `ls -al src images`.
- `cd [PATH]` — Enter a directory. No argument, / or ~ returns to the root. Use .. for the parent, . for the current directory and - for the previous directory. For example, `cd "Boat Club/src"`.
- `pushd PATH` — Save the current directory on the stack and enter PATH. For example, `pushd ~/`.
- `popd` — Remove the most recently saved directory from the stack and return to it.
- `dirs` — Print the current directory followed by saved directories, newest first.
- `tree [PATH]` — Show the complete directory tree, including hidden entries. Defaults to the current folder. For example, `tree src`.
- `find [PATH] [-name PATTERN]` — Search recursively from PATH or the current directory. Match names with `*` for any sequence and `?` for one character. Put -name last with its pattern. For example, `find src -name "*.py"`.
- `goto [PAGE | -u URL | --url URL]` — Open a page in a new tab. Use a navbar title, Projects/NAME, or -u / --url with a same-site URL. Without arguments, open Admin at root, the files page inside src, or the project editor elsewhere in a project. For example, `goto "Project Ideas"`.

#### Files and tables

- `cat [-f | --full] FILE [FILE ...]` — Read the first 50 lines of each file. -f or --full shows all lines. Team data appears as a table. Binary files, images and PDFs open in a new tab. For example, `cat -f src/README.md`.
- `down FILE` — Download the complete file with its original name. The team table downloads as CSV and root records as JSON. For example, `down /ideas`.
- `edit [FILE] [-o | --open | -f SOURCE | --file SOURCE | -a | --all]` — Open a file in the editor or enter a path when prompted. Ctrl+O or Ctrl+S saves and Ctrl+X exits. Binary content uses Base64. Use -o or --open to replace from your computer, or -f or --file to copy a SwampWorks path. Both preserve the destination name. Use -a or --all for the full team CSV or root JSON. Removing team rows revokes access. Editing history can disrupt undo and redo. For example, `edit -a team`.
- `edit team ROW COLUMN VALUE` — Use zero-based indexes without the header. Column 0 takes a full name and column 1 takes Member or Leader. To assign an account in column 0, use -u or --username before a username, or -e or --email before an email. Changes save immediately. For example, `edit team 0 0 -u alex`.
- `edit /users [-u USERNAME | --username USERNAME | -e EMAIL | --email EMAIL]` — Open one account by unique username or email, keeping both names visible. Omit the selector to edit the complete users file. Keep read-only fields and row order intact. For example, `edit /users --email alex@example.org`.

#### Administration

- `list [CATEGORY]` — Show available categories or list records. Categories include projects, pending, approved, repositories, ideas (project ideas), users, admins, meetings (meeting), contacts, teams, images, history, pages, tests, files and commands. For example, `list pending`.
- `reject [NAME | #ID]` — Reject a pending project by exact title or numeric ID. Omit the argument for the current project. Confirming removes the project. Use undo -p Admin to restore it. For example, `reject #42`.
- `undo [-a | --all | -p [PAGE] | --page [PAGE]]` — Undo your latest available website change. -a or --all is the default. -p or --page limits the action to one page. An empty page selects all pages. Use list pages to see titles. For example, `undo -p "Project Ideas"`.
- `redo [-a | --all | -p [PAGE] | --page [PAGE]]` — Reapply an undone website change. The default and -a or --all cover all pages. Use -p or --page with a title or Projects/NAME for one page. For example, `redo --page Admin`.
- `test [-a | 1-9]` — Without arguments, show the numbered sections. -a runs every section, including those beyond 9. Choose a number from the [check sections](#check-sections) table for one section. Results stream in the terminal. Ctrl+C cancels when no text is selected. For example, `test 1`.

### Git working copies

Use `git COMMAND [ARGS ...]` to run Git commands inside a linked project. The console creates a private working copy per user and repository, under `~/.swampworks-git` by default. Once the working copy exists, console source edits stay there until you stage, commit and push them. The website file manager commits directly to GitHub. Fetch or pull remote changes before continuing work in an older copy.

Only the linked `origin` is available. The console supports a restricted set of Git commands and flags. Use `git help` or `git help COMMAND` to check syntax. `clean` is preview-only and `format-patch` writes to command output.

Supported subcommands include `add`, `bisect`, `blame`, `branch`, `checkout`, `cherry-pick`, `clean`, `clone`, `commit`, `describe`, `diff`, `fetch`, `format-patch`, `grep`, `log`, `ls-files`, `merge`, `mv`, `notes`, `pull`, `push`, `rebase`, `reflog`, `remote`, `reset`, `restore`, `rev-parse`, `revert`, `rm`, `shortlog`, `show`, `stash`, `status`, `switch`, `tag`.

## Setup

From the repository root, create a Python virtual environment and install the dependencies. Git is required for console Git operations. The web interface uses Django and Bootstrap 5 without an npm build.

```bash
cd src
python -m venv env
# Windows PowerShell
.\env\Scripts\Activate.ps1
# macOS or Linux users can instead run source env/bin/activate
python -m pip install -r requirements.txt
python manage.py migrate
python manage.py runserver
```

Open [the local site](http://127.0.0.1:8000/). Configure the integrations below in `src/.env` or the process environment and restart the server after changes. Keep credentials and private keys out of version control.

### Configuration

| Settings | Purpose |
| --- | --- |
| `DEBUG`, `SECRET_KEY` | Use `DEBUG=True` for local SQLite and local media under `src/media/`. Set a private secret key. |
| `ADMIN_PASSKEY`, `CONSOLE_PASSKEY` | Set distinct values for admin enrollment and console access. Both flows require working email delivery. |
| `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `EMAIL_USE_TLS`, `DEFAULT_FROM_EMAIL` | SMTP delivery for password resets, verification codes, role confirmations and notifications. SMTP is used in development too. The default port is 587 and TLS defaults to enabled. |
| `ADMIN_EMAIL` | Optional recipient for project submissions and idea notifications. |
| `GITHUB_ORG`, `GITHUB_APP_ID`, `GITHUB_INSTALLATION_ID`, `GITHUB_PRIVATE_KEY_PATH` | GitHub account or organization, App ID, installation ID and path to the App’s private key. The owner must match the installation. |
| `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST`, `DB_PORT` | PostgreSQL connection when `DEBUG=False`. |
| `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_STORAGE_BUCKET_NAME`, `AWS_S3_REGION_NAME` | S3 storage for deployed media and static assets. |

**GitHub setup.** The App needs permission to create private repositories and read and write repository contents. Its installation must cover newly created repositories. An installation limited to selected repositories can leave a new project without file access. If a repository is created but listing or uploading fails, check installation coverage and Contents permissions.

### Console version and static assets

The console displays the number of commits reachable from local `main`, falling back to `origin/main` if the local branch is absent. For a shallow clone or a deployment without Git history, set `SWAMPWORKS_MAIN_COMMIT` to the output of `git rev-list --count main` from a full checkout during the build. This override takes precedence. Without a reliable count the console displays "unavailable".

Local JavaScript and CSS links use the `versioned_static` Django tag. It derives the cache key from the file contents. No manual version bump is needed.

## Development

Run these commands from `src/` with the virtual environment active. The console tests require Node.js.

```bash
python manage.py check
python manage.py test accounts dashboard.tests landing_page.tests
node --test dashboard/console_script.test.cjs
python -m dashboard.check_worker all
```

### Code map

| Location | Responsibilities |
| --- | --- |
| [accounts](src/accounts/) | User model, registration, login, password recovery, permissions and email challenges. |
| [landing_page](src/landing_page/) | Public views, projects, team forms, history, GitHub client, project files, reusable templates and static assets. |
| [dashboard](src/dashboard/) | Moderation, debugging, reports, console, record tables and Git working copies. |
| [swamp_works](src/swamp_works/) | Settings, URLs, shared constants, email notifications and JSON errors. |
| [Console catalog](src/dashboard/console_commands.json) and [Git commands](src/dashboard/console_git.py) | Command forms, help, examples and supported Git options. |
| [Checklist](src/dashboard/checklist.py) | Debugging sections and the probes behind each row. |

The site uses Bootstrap 5, a shared theme and Django template partials for navigation, project cards, photo carousels, team selection and the footer. The file manager and console have dedicated layouts.

### Maintenance

Expired history and archived users are cleaned up during history processing. `python manage.py clear_meeting_history` also runs cleanup. The `rename` management command renames the Django project itself and is separate from editing a club project or its files.

Originally based on the MIT-licensed django-quickstart template. See [LICENSE](LICENSE).
