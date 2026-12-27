function createConsoleFiles({resolve, locationOf, readRoot, single, download, print, output, io, source, fetchSource}) {
    function csv(rows, columns = ['Name', 'Role']) {
        return [columns, ...rows].map(row => row.map(value =>
            /[",\r\n]/.test(value) ? '"' + value.replaceAll('"', '""') + '"' : value
        ).join(',')).join('\r\n') + '\r\n';
    }

    async function fileAt(path) {
        if (!path) throw new Error('Specify a file.');
        const node = await resolve(path);
        if (node.children) throw new Error(path + ' is a directory');
        return node;
    }

    async function contents(node) {
        if (node.rootFile) {
            const {text, sha, editable} = await readRoot(node);
            return {blob:new Blob([text]), sha, editable};
        }
        if (node.path || node.image) {
            const result = await source(node.project, node.path || '', {raw:'1', target:node.target || 'src'});
            if (!result.blob) throw new Error('File unavailable.');
            return result;
        }
        return {blob:new Blob([node.team ? csv(node.team) : node.text])};
    }

    async function down(args) {
        const node = await fileAt(single(args));
        const {blob} = await contents(node);
        download(node.name, blob);
    }

    function pickFile(accept = '') {
        return new Promise(resolve => {
            const picker = document.createElement('input');
            picker.type = 'file';
            picker.accept = accept;
            picker.onchange = () => resolve(picker.files[0]);
            picker.oncancel = () => resolve(null);
            picker.click();
        });
    }

    async function write(node, blob, sha) {
        const fields = {target:node.target || node.name};
        if (node.rootFile) Object.assign(fields, {sha}, node.selector);
        else if (!node.path && !node.image) fields.original = JSON.stringify(node.team ?? node.text);
        if (node.path) Object.assign(fields, {target:'src', sha});
        const saved = await source(node.project, node.path || '', fields, blob);
        if (saved.working) print('Saved locally. Commit and push to publish.', 'unavailable');
        if (node.team) node.team = saved.team;
        else if (node.image) node.image = saved.image;
        else if (!node.path) node.text = saved.text;
        if (node.selector) node.selector.value = JSON.parse(saved.text)[0][node.selector.lookup];
        return saved.sha;
    }

    async function editable(node, blob) {
        const bytes = new Uint8Array(await blob.arrayBuffer());
        if (!node.image && !bytes.includes(0)) {
            try {
                const text = new TextDecoder('utf-8', {fatal:true, ignoreBOM:true}).decode(bytes);
                const newline = text.match(/\r\n?|\n/)?.[0] || '\n';
                return {text, encode:value => new Blob([value.replaceAll('\n', newline)])};
            } catch {
                // Non-UTF-8 content uses a reversible representation.
            }
        }
        let raw = '';
        for (let i = 0; i < bytes.length; i += 8192) raw += String.fromCharCode(...bytes.subarray(i, i + 8192));
        return {text:btoa(raw), binary:true, encode:value =>
            new Blob([Uint8Array.from(atob(value), ch => ch.charCodeAt(0))])};
    }

    async function openEditor(node, original) {
        const view = await editable(node, original.blob);
        const dialog = document.getElementById('editor');
        const area = dialog.querySelector('textarea');
        const status = dialog.querySelector('[role=status]');
        const save = dialog.querySelector('#write');
        const exit = dialog.querySelector('#exit');
        dialog.querySelector('header').textContent = 'SwampWorks   ' + locationOf(node) +
            (node.team ? '   [CSV]' : view.binary ? '   [Base64]' : '');
        area.value = view.text;
        let clean = area.value;
        status.textContent = node.rootFile ? 'JSON • Editable fields: ' + original.editable +
            (node.name === 'history' ? ' • Changing history can break undo/redo.' : '') :
            node.team ? 'Name,Role • Use account names and Member or Leader. Removing rows removes access.' :
            view.binary ? 'Binary file • Edit Base64 or replace with -o or -f.' : 'Ctrl+O to save • Ctrl+X to exit';
        status.className = 'path';
        dialog.showModal();
        area.focus();
        area.setSelectionRange(0, 0);
        return new Promise(resolve => {
            save.onclick = async () => {
                if (area.readOnly) return;
                area.readOnly = save.disabled = exit.disabled = true;
                status.className = 'path';
                status.textContent = 'Saving…';
                try {
                    original.sha = await write(node, view.encode(area.value), original.sha);
                    if (node.team) area.value = csv(node.team);
                    else if (!node.path && !node.image) area.value = node.text;
                    clean = area.value;
                    status.textContent = 'Saved';
                    print('Saved ' + locationOf(node), 'host');
                } catch (error) {
                    status.className = 'error';
                    status.textContent = error.message;
                } finally {
                    area.readOnly = save.disabled = exit.disabled = false;
                    area.focus();
                }
            };
            exit.onclick = () => {
                if (area.readOnly || (area.value !== clean && !confirm('Discard unsaved changes?'))) return;
                dialog.close();
                dialog.onkeydown = dialog.oncancel = save.onclick = exit.onclick = null;
                area.value = '';
                resolve();
            };
            dialog.oncancel = event => { event.preventDefault(); exit.click(); };
            dialog.onkeydown = event => {
                const key = event.key.toLowerCase();
                if (!event.ctrlKey || !['o','s','x'].includes(key)) return;
                event.preventDefault();
                (key === 'x' ? exit : save).click();
            };
        });
    }

    async function edit(args) {
        const paths = [];
        let mode, from, lookup;
        for (let i = 0; i < args.length; i++) {
            const flag = args[i];
            if (['-u','--username','-e','--email'].includes(flag)) {
                if (lookup) throw new Error('Choose one account lookup option.');
                lookup = flag === '-u' || flag === '--username' ? 'username' : 'email';
                continue;
            }
            if (!['-o','--open','-f','--file','-a','--all'].includes(flag)) {
                paths.push(flag);
                continue;
            }
            if (mode) throw new Error('Choose one edit mode.');
            mode = flag.replace(/^-+/, '')[0];
            if (mode === 'f' && !(from = args[++i])) throw new Error('Specify a source after ' + flag);
        }
        if (lookup && !mode && paths.length === 2 && paths[0].split('/').at(-1) === 'users') {
            const file = await fileAt(paths[0]);
            if (!file.rootFile) throw new Error('Use /users to edit accounts.');
            const node = {...file, selector:{lookup, value:paths[1]}};
            return openEditor(node, await contents(node));
        }
        if (!mode && paths.length > 1 && paths[0].split('/').at(-1) === 'team') {
            const [path, row, column, ...words] = paths;
            const node = await fileAt(path);
            const value = words.join(' ').trim();
            if (!node.team || !/^\d+$/.test(row) || !/^[01]$/.test(column) || !value) {
                throw new Error('Usage: edit team ROW COLUMN VALUE (0 = Name, 1 = Role)');
            }
            const index = Number(row);
            if (index >= node.team.length) throw new Error('No team member at row ' + row + '.');
            if (lookup) {
                if (column !== '0') throw new Error('Account lookup requires column 0 (Name).');
                const result = await fetchSource(node.project, '', {
                    action:'assign_member', row, lookup, value, original:JSON.stringify(node.team),
                });
                node.team = result.team;
            } else {
                const rows = node.team.map(cells => cells.slice());
                rows[index][column] = value;
                await write(node, new Blob([csv(rows)]));
            }
            print('Saved ' + locationOf(node) + ' [' + index + ', ' + column + ']', 'host');
            return;
        }
        if (lookup) throw new Error('Use edit /users -u USERNAME or edit team ROW 0 -e EMAIL.');
        const path = single(paths) ?? window.prompt('SwampWorks file to edit');
        if (!path) return;
        // Open the picker before a GitHub tree request can consume browser activation.
        const picked = mode === 'o' ? pickFile() : null;
        const node = await fileAt(path);
        if (node.team && mode !== 'a') throw new Error('Use edit ' + path + ' ROW COLUMN VALUE or edit -a ' + path + '.');
        if (!node.team && !node.rootFile && mode === 'a') throw new Error('-a requires a table.');
        if (node.name === 'history' && !confirm('Editing history can break undo/redo. Continue?')) return;
        if (!mode || mode === 'a') return openEditor(node, await contents(node));
        const blob = from ? (await contents(await fileAt(from))).blob : await picked;
        if (!blob) return;
        const sha = node.path || node.rootFile ? (await contents(node)).sha : undefined;
        await write(node, blob, sha);
        print('Saved ' + locationOf(node), 'host');
    }

    function table(rows, columns = ['Name', 'Role']) {
        if (io.capture) return print(csv(rows, columns));
        const table = document.createElement('table');
        for (const [index, row] of [columns, ...rows].entries()) {
            const tr = table.insertRow();
            for (const value of row) {
                const cell = document.createElement(index ? 'td' : 'th');
                cell.textContent = value;
                tr.append(cell);
            }
        }
        output.append(table);
    }

    function previewTab() {
        const tab = window.open('about:blank', '_blank');
        if (tab) {
            tab.opener = null;
            tab.document.body.textContent = 'Loading preview…';
        }
        return tab;
    }

    function preview(tab, node, blob) {
        if (!tab || tab.closed) {
            const link = document.createElement('a');
            link.href = '#';
            link.textContent = 'Open ' + node.name + ' in a new tab';
            link.onclick = event => {
                event.preventDefault();
                const retry = previewTab();
                if (retry) preview(retry, node, blob);
            };
            const line = document.createElement('div');
            line.append(link);
            output.append(line);
            return;
        }
        if (blob?.type === 'application/pdf') {
            const url = URL.createObjectURL(blob);
            tab.location.replace(url);
            setTimeout(() => URL.revokeObjectURL(url), 120000);
            return;
        }
        const doc = tab.document;
        doc.title = node.name;
        doc.body.replaceChildren();
        doc.body.style.cssText = 'background:#0d1117;color:#e6edf3;font:16px monospace';
        const url = node.image || tab.URL.createObjectURL(blob);
        if (node.image || blob.type.startsWith('image/')) {
            // Render SVG in image context so embedded scripts cannot run.
            const image = doc.createElement('img');
            image.src = url;
            image.alt = node.name;
            image.style.cssText = 'display:block;max-width:100%;margin:auto';
            doc.body.append(image);
        } else {
            const link = doc.createElement('a');
            link.href = url;
            link.download = node.name;
            link.style.color = '#79c0ff';
            link.textContent = 'Download ' + node.name + ' (' + blob.size.toLocaleString() + ' bytes)';
            const bytes = doc.createElement('pre');
            doc.body.append(link, bytes);
            blob.slice(0, 1024).arrayBuffer().then(buffer => {
                const hex = Array.from(new Uint8Array(buffer), b => b.toString(16).padStart(2, '0'));
                const rows = [];
                while (hex.length) rows.push(hex.splice(0, 16).join(' '));
                bytes.textContent = 'Hex preview (first ' + buffer.byteLength + ' bytes)\n\n' + rows.join('\n');
            });
        }
    }

    const lineLimit = 50;

    function printFile(text, full) {
        if (full) return print(text);
        const lines = text.split(/\r\n|\r|\n/);
        if (lines.at(-1) === '') lines.pop();
        if (lines.length <= lineLimit) return print(text);
        print(lines.slice(0, lineLimit).join('\n'));
        const omitted = lines.length - lineLimit;
        print('[Truncated: ' + omitted + (omitted === 1 ? ' line' : ' lines') + ' omitted]', 'unavailable');
    }

    async function cat(args) {
        const full = args.includes('-f') || args.includes('--full');
        const paths = args.filter(arg => arg !== '-f' && arg !== '--full');
        if (!paths.length) throw new Error('Specify a file.');
        for (const path of paths) {
            // Reserve a tab during the Enter gesture, before GitHub responds.
            let tab = !io.capture && /\.(?:pdf|png|apng|jpe?g|jfif|gif|webp|avif|bmp|ico|svg)$/i.test(path) ? previewTab() : null;
            try {
                const node = await resolve(path);
                if (node.children) throw new Error(path + ' is a directory');
                const file = node.rootFile ? await readRoot(node) : node.path ? await source(node.project, node.path) : node;
                if (node.image || file.blob) {
                    if (io.capture) {
                        const blob = file.blob || (await contents(node)).blob;
                        if (paths.length === 1 && io.capture.name !== 'run') {
                            download(node.name, blob);
                            io.capture = null;
                        } else print(blob);
                    } else preview(tab || previewTab(), node, file.blob);
                    tab = null;
                } else if (node.team) table(node.team);
                else printFile(file.text, full);
            } finally {
                tab?.close();
            }
        }
    }

    return {contents, fileAt, pickFile, edit, down, cat, table};
}
