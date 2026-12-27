const createButtons = document.querySelectorAll('[data-create]');
const dialog = document.getElementById('create-dialog');
const entryName = document.getElementById('entry-name');
const createError = document.getElementById('create-error');
const submitEntry = document.getElementById('create-submit');
const cancelEntry = document.getElementById('create-cancel');
let creating = false;

function updateButtons() {
    uploadButton.disabled = actionBusy || creating || !syncEnabled || jobs.length > 0 || !directories.has(directory);
    createButtons.forEach(button => button.disabled = uploadButton.disabled);
    updateSelection();
}

createButtons.forEach(button => button.addEventListener('click', () => {
    dialog.dataset.kind = button.dataset.create;
    document.getElementById('create-title').textContent = 'Create ' + dialog.dataset.kind;
    document.getElementById('create-location').textContent = directory ? join(repo, directory) : repo;
    entryName.value = '';
    entryName.placeholder = dialog.dataset.kind === 'file' ? 'Example.txt' : 'New folder';
    createError.textContent = '';
    dialog.showModal();
}));
cancelEntry.addEventListener('click', () => dialog.close());
dialog.addEventListener('cancel', event => { if (creating) event.preventDefault(); });
document.getElementById('create-form').addEventListener('submit', async event => {
    event.preventDefault();
    if (creating || uploadButton.disabled) return;
    const name = entryName.value.trim();
    const folder = dialog.dataset.kind === 'folder';
    const base = directory;
    const path = join(base, name);
    const entries = directories.get(base);
    if (!name || /[\\/\x00-\x1f]/.test(name) ||
        ['.', '..', '.git', '.github', '.gitkeep'].includes(name.toLowerCase())) {
        createError.textContent = 'Enter a non-reserved name without slashes.';
        return;
    }
    if (entries.has(name)) {
        createError.textContent = 'This name is already in use. Choose another name.';
        return;
    }
    creating = entryName.disabled = submitEntry.disabled = cancelEntry.disabled = true;
    updateButtons();
    createError.textContent = '';
    submitEntry.textContent = 'Saving…';
    try {
        // GitHub tracks files only. Never send a replacement SHA for a new entry.
        const file = new File([], folder ? '.gitkeep' : name);
        const result = await githubRequest('upload', null, null, folder ? path : base, file);
        if (!result.sha) throw new Error('GitHub did not confirm creation.');
        entries.set(name, {name, directory:folder, size:folder ? null : 0,
            sha:folder ? null : result.sha, date_added:result.date_added, fresh:true});
        if (folder) directories.delete(path);
        dialog.close();
        if (directory === base) {
            searchGeneration++;
            clearTimeout(searchTimer);
            searching = false;
            search.value = '';
            render(true);
            syncStatus.textContent = 'Created ' + path + ' on GitHub.';
        }
    } catch (error) {
        createError.textContent = error.message;
    } finally {
        creating = entryName.disabled = submitEntry.disabled = cancelEntry.disabled = false;
        submitEntry.textContent = 'Create';
        updateButtons();
    }
});
