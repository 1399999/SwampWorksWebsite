const openHistory = setupVersionHistory(repo,
    (action, extra) => githubRequest(action, null, null, '', null, extra),
    () => renderFiles(true));
const openEditor = setupFileEditor({
    repo, maxFileBytes,
    inlineUrl,
    preview: source => githubRequest('preview-markdown', null, null, '', new File([source], 'preview.md')),
    read: path => githubRequest('read', null, null, '', null, {path}),
    save: (path, file, sha) => githubRequest('upload', null, null, parentOf(path), file, {sha}),
    refresh: () => renderFiles(true)
});
if (syncEnabled) openDirectory();
else updateBackButton();
