const backButton = document.getElementById('files-back');
function updateBackButton() {
    const closesTab = !history.state?.hasPreviousFolder;
    backButton.classList.toggle('closes-tab', closesTab);
    backButton.title = closesTab ? 'Close files tab' : 'Back to previous folder';
    backButton.setAttribute('aria-label', backButton.title);
}

function folderLink(path, label) {
    const link = document.createElement('a');
    const url = new URL(location.href);
    if (path) url.searchParams.set('folder', path);
    else url.searchParams.delete('folder');
    link.href = url.href;
    link.textContent = label;
    link.addEventListener('click', event => {
        if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
        event.preventDefault();
        if (path === directory) return;
        history.pushState({hasPreviousFolder: true}, '', link.href);
        openDirectory();
    });
    return link;
}

async function openDirectory() {
    if (dialog.open && !creating) dialog.close();
    searchGeneration++;
    clearTimeout(searchTimer);
    searching = false;
    search.value = '';
    recursive.checked = false;
    updateBackButton();
    const serial = ++navigation;
    versions.clear();
    directory = new URL(location.href).searchParams.get('folder') || '';
    crumbs.replaceChildren(folderLink('', repo));
    let path = '';
    for (const part of directory.split('/').filter(Boolean)) {
        path = join(path, part);
        crumbs.append(' / ', folderLink(path, part));
    }
    document.title = join(repo, directory);
    render();
    if (!directories.has(directory)) {
        syncStatus.textContent = 'Loading GitHub files…';
        try {
            const {files} = await githubRequest('list', null, null, directory);
            if (serial !== navigation) return;
            directories.set(directory, new Map(files.map(file => [file.name, file])));
            render();
        } catch (error) {
            if (serial === navigation) syncStatus.textContent = error.message;
            return;
        }
    }
    syncStatus.textContent = jobs.length ? 'Uploading files…' : 'Uploads commit directly to GitHub · 10 MiB per file';
}


backButton.addEventListener('click', event => {
    event.preventDefault();
    if (history.state?.hasPreviousFolder) {
        history.back();
        return;
    }
    window.close();
    // A browser may refuse to close a manually opened tab.
    if (!window.closed && !window.opener && !jobs.length) location.assign(backButton.href);
});
