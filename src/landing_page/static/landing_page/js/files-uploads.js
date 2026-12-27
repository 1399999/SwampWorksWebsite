function cancelGroup(group) {
    for (const job of group) {
        job.cancelled = true;
        if (!job.finished && job !== active) job.removed = true;
        if (job === active) githubRequest('cancel', job.id).catch(() => {});
    }
    render();
}

function refreshProgress() {
    for (const {group, bar, count, button} of progressRows) {
        const total = group.reduce((sum, job) => sum + job.file.size, 0);
        const sent = group.reduce((sum, job) => sum + job.sent, 0);
        const cancelling = group.every(job => job.cancelled);
        button.disabled = cancelling;
        bar.value = total ? Math.floor(100 * sent / total) : 0;
        count.textContent = cancelling ? 'Cancelling…' : bar.value + '% · ' +
            sent.toLocaleString() + ' / ' + total.toLocaleString() + ' bytes';
    }
}

function render(highlight = false) {
    renderFiles(highlight);
    pending.replaceChildren();
    progressRows = [];
    const groups = new Map();
    for (const job of jobs) {
        if (!within(job.path, directory) || job.removed) continue;
        const name = job.path.slice(directory ? directory.length + 1 : 0).split('/')[0];
        if (!groups.has(name)) groups.set(name, []);
        groups.get(name).push(job);
    }
    for (const [name, group] of groups) {
        if (!group.some(j => !j.finished || (j.cancelled && j.receipt && !j.undoFailed))) continue;
        const path = join(directory, name);
        const folder = group[0].path !== path;
        const row = pending.insertRow();
        const cell = row.insertCell();
        cell.colSpan = 6;
        cell.innerHTML = '<div class="upload-line"><span></span><progress max="100" value="0"></progress>' +
            '<output></output><button type="button" class="btn btn-sm btn-outline-danger">Cancel</button></div>';
        const label = cell.querySelector('span');
        label.append(folder ? folderLink(path, name + '/') : name);
        decorateEntry(row, label, folder);
        const bar = cell.querySelector('progress');
        const button = cell.querySelector('button');
        bar.setAttribute('aria-label', 'Uploading ' + name);
        button.setAttribute('aria-label', 'Cancel upload of ' + name);
        button.onclick = () => cancelGroup(group);
        const count = cell.querySelector('output');
        const total = group.reduce((sum, job) => sum + job.file.size, 0);
        count.style.width = (18 + 2 * total.toLocaleString().length) + 'ch';
        progressRows.push({row, group, bar, button, count});
    }
    refreshProgress();
    updateButtons();
}

function remember(job, result) {
    const {file, path} = job;
    job.receipt = result.receipt;
    job.sent = file.size;
    directories.get(parentOf(path)).set(file.name, {
        name:file.name, size:file.size, type:file.type, sha:result.sha, date_added:result.date_added, fresh:true
    });
}

// Publish a folder row only once all of its children have settled.
function finishFolders() {
    for (const [path, children] of folderJobs) {
        if (children.some(j => !j.finished)) continue;
        const saved = children.filter(j => j.receipt);
        const parent = directories.get(parentOf(path));
        if (saved.length && !parent.has(leaf(path))) {
            const last = saved[saved.length - 1];
            parent.set(leaf(path), {name:leaf(path), directory:true, size:null, fresh:true,
                date_added:directories.get(parentOf(last.path)).get(last.file.name).date_added});
        } else if (!saved.length) {
            parent.delete(leaf(path));
        }
    }
}

function uploadFile(job, sha) {
    const body = requestBody('upload', job.id);
    body.append('directory', parentOf(job.path));
    if (sha) body.append('sha', sha);
    body.append('file', job.file);
    return new Promise((resolve, reject) => {
        const xhr = new XMLHttpRequest();
        xhr.open('POST', location.href);
        xhr.responseType = 'json';
        xhr.upload.onprogress = event => {
            if (event.lengthComputable && event.total) {
                job.sent = Math.floor(job.file.size * event.loaded / event.total);
                refreshProgress();
            }
        };
        xhr.upload.onload = () => {
            job.sent = job.file.size;
            syncStatus.textContent = 'Saving to GitHub · ' + job.path;
            refreshProgress();
        };
        xhr.onload = () => {
            const data = xhr.response;
            if (xhr.status === 200 && (data?.sha || data?.cancelled)) resolve(data);
            else reject(new Error(data?.error || 'Could not verify upload. Refresh to check GitHub.'));
        };
        xhr.onerror = () => reject(new Error('Connection lost. Refresh to check GitHub.'));
        xhr.send(body);
    });
}

async function startBatch(input) {
    const files = Array.from(input.files);
    input.value = '';
    if (jobs.length || !directories.has(directory)) return;
    const errors = [];
    const base = directory;
    const entries = directories.get(base);
    for (const file of files) {
        const relative = file.webkitRelativePath || file.name;
        const parts = relative.split('/');
        if (parts.some(part => !part || ['.', '..', '.git', '.github'].includes(part.toLowerCase()))) {
            errors.push('Skipped reserved path ' + relative);
            continue;
        }
        const existing = entries.get(parts[0]);
        if (existing && (parts.length > 1 || existing.directory)) {
            syncStatus.textContent = parts[0] + ' already exists. Choose a different folder name.';
            jobs = [];
            return;
        }
        const path = join(base, relative);
        const id = Array.from(crypto.getRandomValues(new Uint8Array(16)), b => b.toString(16).padStart(2, '0')).join('');
        jobs.push({path, base, file, id, previous:existing, sent:0});
    }
    for (const job of jobs) {
        for (let path = parentOf(job.path); path !== base; path = parentOf(path)) {
            if (!folderJobs.has(path)) folderJobs.set(path, []);
            folderJobs.get(path).push(job);
            if (!directories.has(path)) directories.set(path, new Map());
        }
    }
    syncStatus.classList.add('uploading');
    render();
    let lastScrolledRow;
    for (const job of jobs) {
        if (job.cancelled) {
            job.finished = true;
            job.removed = true;
            continue;
        }
        active = job;
        const current = progressRows.find(item => item.group.includes(job));
        if (current && current.row !== lastScrolledRow && document.documentElement.scrollHeight > window.innerHeight) {
            lastScrolledRow = current.row;
            current.row.scrollIntoView({block:'nearest', inline:'nearest', behavior:'smooth'});
        }
        try {
            if (job.file.size > maxFileBytes) throw new Error('Exceeds 10 MiB.');
            if (job.previous && !confirm('Replace ' + job.path + ' on GitHub?')) {
                job.cancelled = true;
            } else {
                syncStatus.textContent = 'Uploading ' + job.path + '…';
                const result = await uploadFile(job, job.previous?.sha);
                if (result.cancelled) job.cancelled = true;
                else remember(job, result);
            }
        } catch (error) {
            errors.push(job.path + ' — ' + error.message);
        }
        active = null;
        job.finished = true;
        // A folder cancellation includes children already committed earlier in this batch.
        let undo;
        while ((undo = jobs.find(j => j.cancelled && j.receipt && !j.undoFailed))) {
            try {
                await githubRequest('cancel', undo.id, undo.receipt);
                const parent = directories.get(parentOf(undo.path));
                if (undo.previous) parent.set(undo.file.name, undo.previous);
                else parent.delete(undo.file.name);
                undo.receipt = null;
            } catch (error) {
                undo.undoFailed = true;
                errors.push(undo.path + ' — ' + error.message);
            }
        }
        finishFolders();
        if (job.cancelled && !job.receipt) job.removed = true;
        // Keep the same progress bar and cancel button while a folder is in flight.
        const visible = progressRows.find(item => item.group.includes(job));
        if (!job.cancelled && visible?.group.some(child => !child.finished && !child.cancelled)) {
            refreshProgress();
        } else {
            render(true);
        }
    }
    if (jobs.some(j => j.removed)) { finishFolders(); render(true); }
    const saved = jobs.filter(j => j.receipt).length;
    const cancelled = jobs.filter(j => j.cancelled && !j.receipt).length;
    jobs = [];
    let destination = directory;
    for (const path of folderJobs.keys()) {
        if (directories.get(path).size === 0) {
            directories.delete(path);
            if (within(destination, path) || destination === path) destination = parentOf(path);
        }
    }
    folderJobs.clear();
    if (destination !== directory) {
        const url = new URL(location.href);
        if (destination) url.searchParams.set('folder', destination);
        else url.searchParams.delete('folder');
        history.replaceState(history.state, '', url);
        await openDirectory();
    }
    updateButtons();
    syncStatus.classList.remove('uploading');
    syncStatus.textContent = [saved + ' file(s) synced to GitHub.',
        cancelled ? cancelled + ' cancelled.' : '', ...errors].join(' ');
}

picker.addEventListener('change', () => startBatch(picker));
folderPicker.addEventListener('change', () => startBatch(folderPicker));
document.querySelectorAll('[data-picker]').forEach(button => {
    button.addEventListener('click', () => {
        if (!uploadButton.disabled) document.getElementById(button.dataset.picker).click();
    });
});
window.addEventListener('popstate', openDirectory);
window.addEventListener('beforeunload', event => {
    if (jobs.length) {
        event.preventDefault();
        event.returnValue = true;
    }
});
