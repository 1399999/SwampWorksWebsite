function setupVersionHistory(repo, request, refresh) {
    const dialog = document.getElementById('version-history');
    const get = id => document.getElementById('version-' + id);
    const strip = get('strip'), changes = get('changes');
    const revert = get('revert'), close = get('close'), status = get('status');
    const more = get('more');
    const text = get('text'), code = get('code'), diff = get('diff');
    const paint = setupCodeDisplay(text, get('lines'), get('colors'));
    const dates = new Intl.DateTimeFormat(undefined, {dateStyle:'medium', timeStyle:'medium'});
    let session;

    function showDiff(result, filename) {
        diff.replaceChildren();
        if (result.runs === null) {
            diff.textContent = 'Binary file. No text comparison available.';
            return;
        }
        const rows = fullDiffRows(result.runs);
        const extension = filename.split('.').pop().toLowerCase();
        // Tokenize each side independently so multiline strings and comments
        // keep their original scope, even across a replacement.
        const oldLines = rows.filter(row => row.before).map(row => row.value);
        const newLines = rows.filter(row => row.after).map(row => row.value);
        const before = highlightedLines(oldLines, extension);
        const after = highlightedLines(newLines, extension);
        const lines = document.createElement('div');
        lines.className = 'diff-lines';
        for (const item of rows) {
            const row = document.createElement('div');
            const left = document.createElement('span'), right = document.createElement('span');
            const marker = document.createElement('span');
            left.textContent = item.before || '';
            right.textContent = item.after || '';
            marker.textContent = item.kind;
            if (item.kind === '+') row.className = 'diff-add';
            if (item.kind === '-') row.className = 'diff-remove';
            const tokens = item.after ? after[item.after - 1] : before[item.before - 1];
            row.append(left, right, marker);
            for (const token of tokens) row.append(token);
            lines.append(row);
        }
        diff.append(lines);
        diff.scrollTop = diff.scrollLeft = 0;
        if (!rows.length && !result.deletions) diff.textContent = 'Empty file';
    }

    async function snapshotFor(s, commit) {
        if (s.snapshot?.ref === commit.ref) return s.snapshot;
        const data = await request('revision', {path:s.path, ref:commit.ref});
        // Keep only the most recently viewed file, regardless of history length.
        if (session === s && s.selected === commit) s.snapshot = {ref:commit.ref, ...data};
        return data;
    }

    async function select(commit) {
        const s = session;
        if (!s || s.saving || !commit) return;
        const serial = ++s.serial;
        s.selected = commit;
        for (const item of s.commits) {
            item.tab.setAttribute('aria-selected', String(item === commit));
            item.tab.tabIndex = item === commit ? 0 : -1;
        }
        const compare = changes.checked;
        code.hidden = true;
        diff.hidden = false;
        diff.textContent = '';
        status.textContent = 'Loading version…';
        revert.disabled = true;
        revert.textContent = 'Revert to ' + commit.label;
        try {
            const result = compare ? await request('diff', {
                path:s.path, current_ref:s.commits[0].ref, ref:commit.ref
            }) : await snapshotFor(s, commit);
            if (s !== session || serial !== s.serial) return;
            commit.sha = result.sha;
            if (compare) {
                showDiff(result, s.entry.name);
                const summary = result.runs === null ? 'Binary file' :
                    result.additions || result.deletions ? '+' + result.additions + ' / -' + result.deletions : 'No changes';
                status.textContent = 'Current → ' + commit.label + ' · ' + summary;
            } else {
                if (result.text === null) {
                    diff.textContent = 'Binary file · ' + result.size.toLocaleString() + ' bytes';
                } else {
                    code.hidden = false;
                    diff.hidden = true;
                    text.value = result.text;
                    text.scrollTop = text.scrollLeft = 0;
                    paint(s.entry.name);
                }
                status.textContent = commit.message;
            }
            revert.disabled = commit === s.commits[0] || commit.sha === s.entry.sha;
        } catch (error) {
            if (s !== session || serial !== s.serial) return;
            if (!compare && commit === s.commits[0]) {
                await showCurrent(s, serial, error.message);
            } else {
                status.textContent = error.message;
                diff.textContent = 'Click the timestamp again to retry.';
            }
        }
    }

    async function showCurrent(s, serial, reason) {
        status.textContent = reason;
        diff.textContent = 'Loading current file…';
        try {
            const result = await request('read', {path:s.path});
            if (s !== session || s.serial !== serial) return;
            code.hidden = false;
            diff.hidden = true;
            text.value = result.text;
            text.scrollTop = text.scrollLeft = 0;
            paint(s.entry.name);
            status.textContent = 'Showing current file. ' + reason;
        } catch (error) {
            if (s === session && s.serial === serial) diff.textContent = error.message;
        }
    }

    async function load(s) {
        strip.replaceChildren();
        s.commits = [];
        s.page = 1;
        s.serial++;
        s.selected = null;
        revert.disabled = changes.disabled = true;
        revert.textContent = 'Revert';
        code.hidden = true;
        diff.hidden = false;
        diff.textContent = '';
        status.textContent = 'Loading commit history…';
        await loadPage(s);
    }

    async function loadPage(s) {
        const loadingId = ++s.loading;
        more.disabled = true;
        more.hidden = s.page === 1;
        more.textContent = 'Loading…';
        try {
            const result = await request('history', {path:s.path, page:s.page});
            if (session !== s || s.loading !== loadingId) return;
            const fragment = document.createDocumentFragment();
            for (const commit of result.commits) {
                const isCurrent = !s.commits.length;
                const tab = document.createElement('button');
                const timestamp = Date.parse(commit.date);
                commit.label = Number.isFinite(timestamp) ? dates.format(timestamp) : commit.ref.slice(0, 8);
                commit.tab = tab;
                tab.type = 'button';
                tab.textContent = (isCurrent ? 'Current · ' : '') + commit.label;
                tab.title = commit.message + ' (' + commit.ref.slice(0, 8) + ')';
                tab.setAttribute('role', 'tab');
                tab.setAttribute('aria-controls', 'version-panel');
                tab.setAttribute('aria-selected', 'false');
                tab.tabIndex = -1;
                tab.onclick = () => select(commit);
                tab.onkeydown = event => {
                    if (!['ArrowLeft','ArrowRight'].includes(event.key)) return;
                    event.preventDefault();
                    const index = s.commits.indexOf(commit) + (event.key === 'ArrowLeft' ? 1 : -1);
                    const next = s.commits[index];
                    if (next && !s.saving) { next.tab.focus(); select(next); }
                };
                fragment.prepend(tab);
                s.commits.push(commit);
            }
            const right = strip.scrollWidth - strip.scrollLeft;
            strip.prepend(fragment);
            strip.scrollLeft = strip.scrollWidth - right;
            if (!s.selected && s.commits.length) {
                strip.scrollLeft = strip.scrollWidth;
                changes.disabled = false;
                select(s.commits[0]);
            }
            more.hidden = !result.more;
            more.textContent = 'Load older';
            s.page++;
            if (!s.commits.length) await showCurrent(s, s.serial, 'No commits found for this path.');
        } catch (error) {
            if (session !== s || s.loading !== loadingId) return;
            more.hidden = false;
            more.textContent = 'Retry history';
            status.textContent = error.message;
            if (!s.commits.length) await showCurrent(s, s.serial, error.message);
        } finally {
            if (session === s && s.loading === loadingId) more.disabled = false;
        }
    }

    more.onclick = () => {
        if (!session || session.saving) return;
        if (session.commits.length) loadPage(session);
        else load(session);
    };
    changes.onchange = () => select(session?.selected);
    revert.onclick = async () => {
        const s = session, commit = s.selected;
        if (revert.disabled || !confirm('Restore ' + s.path + ' to ' + commit.label + ' in a new GitHub commit?')) return;
        s.saving = revert.disabled = changes.disabled = close.disabled = true;
        status.textContent = 'Restoring on GitHub…';
        try {
            const result = await request('restore', {path:s.path, ref:commit.ref, sha:s.entry.sha});
            Object.assign(s.entry, result, {fresh:true});
            refresh();
            changes.checked = false;
            load(s);
        } catch (error) {
            status.textContent = error.message;
            changes.disabled = revert.disabled = false;
        } finally {
            s.saving = close.disabled = false;
        }
    };
    dialog.oncancel = event => { if (session?.saving) event.preventDefault(); };
    close.onclick = () => dialog.close();
    dialog.onclose = () => {
        // A queued close event can arrive after the next file has opened.
        if (dialog.open) return;
        session = null;
        text.value = '';
        paint('');
        diff.replaceChildren();
        strip.replaceChildren();
    };
    return (path, entry) => {
        session = {path, entry, serial:0, loading:0};
        changes.checked = false;
        get('title').textContent = 'Version history · ' + repo + '/' + path;
        dialog.showModal();
        load(session);
    };
}

function fullDiffRows(runs) {
    const rows = [];
    let before = 1, after = 1;
    for (const [kind, lines] of runs) {
        for (const line of lines) {
            const value = line.replace(/(?:\r\n|\n|\r)$/, '');
            rows.push({kind, value, before: kind === '+' ? null : before++, after: kind === '-' ? null : after++});
        }
    }
    return rows;
}

function highlightedLines(lines, extension) {
    const source = lines.join('\n');
    if (!supportsCodeColors(source, extension)) return lines.map(line => [line]);
    const output = [[]];
    colorCode(source, extension, (value, kind) => {
        value.split('\n').forEach((part, index) => {
            if (index) output.push([]);
            if (part) output[output.length - 1].push(codeToken(part, kind));
        });
    });
    return output;
}
