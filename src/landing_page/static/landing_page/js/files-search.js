function filterFiles() {
    const generation = ++searchGeneration;
    clearTimeout(searchTimer);
    searchError = '';
    searching = recursive.checked && !!search.value.trim();
    renderFiles();
    if (!searching) return;
    // Fetch each uncached folder once, then reuse its listing as the query changes.
    searchTimer = setTimeout(async () => {
        const folders = [directory];
        for (const folder of folders) {
            if (!directories.has(folder)) {
                try {
                    const {files} = await githubRequest('list', null, null, folder);
                    if (generation !== searchGeneration) return;
                    directories.set(folder, new Map(files.map(file => [file.name, file])));
                } catch {
                    if (generation !== searchGeneration) return;
                    searchError = 'Results are incomplete. Some folders could not be searched.';
                }
            }
            for (const file of directories.get(folder)?.values() || []) {
                if (file.directory) folders.push(join(folder, file.name));
            }
        }
        searching = false;
        renderFiles();
    }, 250);
}

search.addEventListener('input', filterFiles);
recursive.addEventListener('change', filterFiles);
clearSearch.addEventListener('click', () => {
    search.value = '';
    filterFiles();
    search.focus();
});
search.addEventListener('keydown', event => {
    if (event.key === 'Escape') clearSearch.click();
});
