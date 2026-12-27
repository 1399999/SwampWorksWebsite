const picker = document.getElementById('files');
const list = document.getElementById('file-list');
const selectAll = document.getElementById('select-all');
const selections = [];
const dateFormat = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' });

let actionBusy = false;
function updateSelection() {
    const count = selections.filter(box => box.checked).length;
    selectAll.disabled = !selections.length;
    selectAll.checked = count > 0 && count === selections.length;
    selectAll.indeterminate = count > 0 && count < selections.length;
    for (const box of selections) {
        const multi = box.checked && count > 1;
        for (const button of box.actions) {
            const action = button.dataset.action;
            if (action === 'history') {
                button.disabled = box.item.folder || actionBusy || jobs.length > 0 || creating;
                button.title = box.item.folder ? 'Version history is unavailable for folders' :
                    'Version history for ' + box.item.path;
                button.setAttribute('aria-label', button.title);
                continue;
            }
            const disabled = multi && action === 'rename';
            button.disabled = disabled || actionBusy || jobs.length > 0 || creating;
            const target = multi ? count + ' selected items' : box.item.path;
            button.title = disabled ? 'Select one item to rename' :
                action[0].toUpperCase() + action.slice(1) + ' ' + target;
            button.setAttribute('aria-label', button.title);
        }
    }
}

selectAll.addEventListener('change', () => {
    selections.forEach(box => { box.checked = selectAll.checked; });
    updateSelection();
});
const manager = document.getElementById('file-manager');
const syncEnabled = manager.dataset.sync === 'true';
const maxFileBytes = Number(manager.dataset.maxBytes);
const syncStatus = document.getElementById('sync-status');
const uploadButton = document.getElementById('upload-menu');
const versions = new Map();

function requestBody(action, id) {
    const body = new FormData();
    body.append('action', action);
    body.append('csrfmiddlewaretoken', document.querySelector('[name=csrfmiddlewaretoken]').value);
    if (id) body.append('upload_id', id);
    return body;
}

async function githubRequest(action, id, receipt, folder = '', file = null, extra = {}) {
    const body = requestBody(action, id);
    for (const [key, value] of Object.entries(extra)) body.append(key, value);
    if (file) body.append('file', file);
    if (folder) body.append('directory', folder);
    if (receipt) body.append('receipt', receipt);
    const response = await fetch(location.href, {method: 'POST', body, redirect: 'manual',
        headers: {Accept: 'application/json'}});
    if (response.type === 'opaqueredirect' || response.status === 401) {
        throw new Error('Access expired. Reopen the project and check your sign-in.');
    }
    if (!response.headers.get('content-type')?.includes('application/json')) {
        const reason = response.ok ? 'The server returned a web page instead of file data. Check that Django is running the latest code.' :
            response.status === 403 ? 'Access denied. Refresh the page and retry.' : 'The server could not complete the request.';
        throw new Error(action + ' (HTTP ' + response.status + '): ' + reason);
    }
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || 'GitHub sync failed.');
    return result;
}

const folderPicker = document.getElementById('folders');
const crumbs = document.getElementById('breadcrumbs');
const repo = crumbs.textContent;
const pending = document.getElementById('pending-files');
const directories = new Map();
const join = (parent, name) => parent ? parent + '/' + name : name;
const parentOf = path => path.split('/').slice(0, -1).join('/');
const leaf = path => path.split('/').pop();
const within = (path, dir) => !dir || path.startsWith(dir + '/');
let directory = '';
let jobs = [];
const folderJobs = new Map();
let active = null;
let progressRows = [];
let navigation = 0;

const search = document.getElementById('file-search');
const recursive = document.getElementById('search-subdirectories');
const clearSearch = document.getElementById('clear-search');
const summary = document.getElementById('search-summary');
let searchGeneration = 0;
let searchTimer;
let searching = false;
let searchError = '';
