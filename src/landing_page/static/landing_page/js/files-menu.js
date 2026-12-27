const fileMenu = document.getElementById('file-menu');
function menuAction(label, target, disabled = false, danger = false) {
    const option = document.createElement('button');
    option.type = 'button';
    option.setAttribute('role', 'menuitem');
    option.textContent = label;
    option.disabled = disabled || target.disabled;
    if (danger) option.className = 'danger';
    option.onclick = () => {
        fileMenu.hidePopover();
        if (target.isConnected) target.click();
    };
    fileMenu.append(option);
}

document.addEventListener('contextmenu', event => {
    const target = event.target;
    if (!fileMenu.showPopover || target.closest('dialog, textarea, input:not([type=checkbox]), [contenteditable]')) return;
    event.preventDefault();
    if (fileMenu.contains(target)) return;
    dismissMenu();
    fileMenu.replaceChildren();
    const row = target.closest('#file-list tr');
    const uploading = target.closest('#pending-files tr');
    const checked = selections.filter(box => box.checked);
    const box = row ? row.cells[0].firstChild : checked[0];
    if (uploading) {
        const link = uploading.querySelector('a');
        if (link) menuAction('Open folder', link);
        menuAction('Cancel upload', uploading.querySelector('button'), false, true);
    } else if (box) {
        const multi = box.checked && checked.length > 1;
        const suffix = multi ? ' (' + checked.length + ')' : '';
        if (row && !multi) {
            const open = row.cells[1].querySelector('.edit-file, a:last-child');
            if (open) menuAction(box.item.folder ? 'Open folder' : open.tagName === 'A' ?
                'Open in new tab' : 'Edit file', open, actionBusy);
        }
        for (const action of box.actions) {
            const kind = action.dataset.action;
            if (kind === 'history' && (!row || multi || box.item.folder)) continue;
            const label = {download:'Download' + suffix, rename:'Edit name', history:'Version history', delete:'Delete' + suffix}[kind];
            menuAction(label, action, false, kind === 'delete');
        }
    }
    if (fileMenu.childElementCount) fileMenu.append(document.createElement('hr'));
    menuAction('Upload files', document.querySelector('[data-picker="files"]'), uploadButton.disabled);
    menuAction('Upload folder', document.querySelector('[data-picker="folders"]'), uploadButton.disabled);
    menuAction('Create file', document.querySelector('[data-create="file"]'));
    menuAction('Create folder', document.querySelector('[data-create="folder"]'));
    fileMenu.append(document.createElement('hr'));
    menuAction(selectAll.checked ? 'Deselect all' : 'Select all', selectAll);
    fileMenu.showPopover();
    const bounds = target.getBoundingClientRect();
    const keyboard = !event.clientX && !event.clientY;
    const x = keyboard ? bounds.left : event.clientX;
    const y = keyboard ? bounds.bottom : event.clientY;
    fileMenu.style.left = Math.max(4, Math.min(x, window.innerWidth - fileMenu.offsetWidth - 6)) + 'px';
    fileMenu.style.top = Math.max(4, Math.min(y, window.innerHeight - fileMenu.offsetHeight - 6)) + 'px';
    fileMenu.querySelector('button:enabled')?.focus({preventScroll:true});
});
fileMenu.addEventListener('keydown', event => {
    if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) return;
    event.preventDefault();
    const options = [...fileMenu.querySelectorAll('button:enabled')];
    const index = options.indexOf(document.activeElement);
    const next = event.key === 'Home' ? 0 : event.key === 'End' ? options.length - 1 :
        (index + (event.key === 'ArrowDown' ? 1 : -1) + options.length) % options.length;
    options[next]?.focus();
});
function dismissMenu() {
    if (fileMenu.hidePopover && fileMenu.matches(':popover-open')) fileMenu.hidePopover();
}
window.addEventListener('resize', dismissMenu);
window.addEventListener('scroll', dismissMenu);
