const sortButtons = document.querySelectorAll('button[data-sort]');
const collator = new Intl.Collator(undefined, {sensitivity: 'base', numeric: true});
let sortKey = null;
let direction = 0;

function orderFiles() {
    // Map insertion order preserves the original position even on replacement.
    const entries = Array.from(versions.values());
    if (direction) {
        entries.sort((a, b) => {
            const left = a[sortKey], right = b[sortKey];
            // GitHub's directory listing omits modification timestamps.
            if (left == null || right == null) return Number(left == null) - Number(right == null);
            return direction * (typeof left === 'number' ? left - right : collator.compare(left, right));
        });
    }
    entries.forEach(({row}, index) => {
        if (list.rows[index] !== row) list.insertBefore(row, list.rows[index]);
    });
}

function updateSortButtons() {
    sortButtons.forEach(button => {
        const active = button.dataset.sort === sortKey;
        const next = !active ? 'Sort ascending' : direction === 1 ? 'Sort descending' : 'Restore default order';
        button.title = next;
        button.setAttribute('aria-label', button.textContent + ' - ' + next);
        if (active) button.parentElement.setAttribute('aria-sort', direction === 1 ? 'ascending' : 'descending');
        else button.parentElement.removeAttribute('aria-sort');
    });
}

sortButtons.forEach(button => button.addEventListener('click', () => {
    direction = sortKey !== button.dataset.sort ? 1 : direction === 1 ? -1 : 0;
    sortKey = direction ? button.dataset.sort : null;
    updateSortButtons();
    orderFiles();
}));
updateSortButtons();

function showFile(file, sha, dateAdded = file.date_added) {
    const timestamp = Date.parse(dateAdded);
    const added = Number.isFinite(timestamp) ? timestamp : null;
    let row = versions.get(file.name)?.row;
    if (!row) {
        const box = document.createElement('input');
        box.type = 'checkbox';
        box.className = 'form-check-input';
        box.setAttribute('aria-label', 'Select ' + file.name);
        box.addEventListener('change', updateSelection);
        selections.push(box);
        row = list.insertRow();
        row.insertCell().append(box);
    }
    while (row.cells.length > 1) row.deleteCell(1);
    const values = [
            file.name,
            file.directory ? 'Folder' : file.type || file.name.match(/\.([^.]+)$/)?.[1]?.toUpperCase() || 'Unknown',
            added == null ? '-' : dateFormat.format(added),
            file.directory ? '—' : file.size.toLocaleString() + (file.size === 1 ? ' byte' : ' bytes'),
            '',
        ];
    versions.set(file.name, {row, sha, name: file.name, type: values[1], added, size: file.size});
    values.forEach(value => {
        row.insertCell().textContent = value;
    });
    return row;
}

function decorateEntry(row, label, folder) {
    if (folder) row.classList.add('folder-row');
    const icon = document.getElementById(folder ? 'folder-icon' : 'file-icon');
    label.prepend(icon.content.cloneNode(true));
}

const inlineExtensions = new Set(JSON.parse(document.getElementById('inline-extensions').textContent));
function inlineUrl(path) {
    if (!inlineExtensions.has(path.split('.').pop().toLowerCase())) return null;
    const url = new URL(location.href);
    url.searchParams.set('view', path);
    return url.href;
}

async function runAction(action, box) {
    if (actionBusy || creating || jobs.length) return;
    if (action === 'history') return openHistory(box.item.path, box.entry);
    const items = (box.checked ? selections.filter(b => b.checked) : [box]).map(b => b.item);
    const body = requestBody(action);
    body.append('items', JSON.stringify(items));
    if (action === 'rename') {
        if (items.length !== 1) return;
        const original = leaf(items[0].path);
        const name = prompt('Rename ' + items[0].path, original)?.trim();
        if (!name || name === original) return;
        body.append('new_name', name);
    }
    if (action === 'delete') {
        const paths = items.map(item => item.path + (item.folder ? '/' : '')).join('\n');
        const warning = items.some(item => item.folder) ? ' All contents of selected folders will be deleted.' : '';
        if (!confirm('Delete from GitHub?' + warning + '\n\n' + paths)) return;
    }
    actionBusy = true;
    updateButtons();
    list.inert = true;
    syncStatus.textContent = action === 'download' ? 'Preparing download…' : 'Saving changes to GitHub…';
    try {
        const response = await fetch(location.href, {method:'POST', body, redirect:'error'});
        if (!response.ok) throw new Error((await response.json()).error || 'GitHub action failed.');
        if (action === 'download') {
            const link = document.createElement('a');
            link.href = URL.createObjectURL(await response.blob());
            link.download = items.length > 1 ? repo + '.zip' : leaf(items[0].path) + (items[0].folder ? '.zip' : '');
            link.click();
            setTimeout(() => URL.revokeObjectURL(link.href), 60000);
            syncStatus.textContent = 'Download started.';
        } else {
            if (!(await response.json()).ok) throw new Error('Refresh to check the repository.');
            directories.clear();
            await openDirectory();
        }
    } catch (error) {
        syncStatus.textContent = error.message;
    } finally {
        actionBusy = false;
        list.inert = false;
        updateButtons();
    }
}

function renderFiles(highlight = false) {
    dismissMenu();
    const entries = directories.get(directory);
    search.disabled = recursive.disabled = !entries?.size;
    clearSearch.disabled = !search.value;
    const query = search.value.trim().toLocaleLowerCase();
    const checked = new Set([...versions.values()].filter(v => v.row.cells[0].firstChild.checked).map(v => v.name));
    list.replaceChildren();
    selections.length = 0;
    versions.clear();
    const folders = [directory];
    for (const folder of folders) {
        for (const file of directories.get(folder)?.values() || []) {
            const path = join(folder, file.name);
            if (query && recursive.checked && file.directory) folders.push(path);
            if (!file.name.toLocaleLowerCase().includes(query)) continue;
            const name = directory ? path.slice(directory.length + 1) : path;
            const row = showFile({...file, name}, file.sha);
            const box = row.cells[0].firstChild;
            box.checked = checked.has(name);
            box.item = {path, folder:!!file.directory, sha:file.sha};
            box.entry = file;
            row.cells[5].append(document.getElementById('row-actions').content.cloneNode(true));
            box.actions = row.cells[5].querySelectorAll('[data-action]');
            box.actions.forEach(button => button.onclick = () => runAction(button.dataset.action, box));
            if (file.directory) {
                row.cells[1].replaceChildren(folderLink(path, name));
            } else {
                const url = inlineUrl(path);
                const edit = document.createElement(url ? 'a' : 'button');
                edit.className = 'edit-file';
                edit.textContent = file.name;
                if (url) {
                    edit.href = url;
                    edit.target = '_blank';
                    edit.rel = 'noopener noreferrer';
                    edit.title = 'Open ' + path + ' in a new tab';
                } else {
                    edit.type = 'button';
                    edit.title = 'Edit ' + path;
                    edit.addEventListener('click', () => openEditor(path, file));
                }
                row.cells[1].replaceChildren();
                if (folder !== directory) row.cells[1].append(folderLink(folder, parentOf(name)), ' / ');
                row.cells[1].append(edit);
            }
            decorateEntry(row, row.cells[1], file.directory);
            if (highlight && file.fresh) row.classList.add('uploaded');
            file.fresh = false;
        }
    }
    updateSelection();
    if (direction) orderFiles();
    summary.textContent = !query ? '' : searching ? 'Searching subdirectories…' : searchError ||
        (versions.size ? versions.size + (versions.size === 1 ? ' match' : ' matches') : 'No matches');
}
