(() => {
    const terminal = document.querySelector('main');
    const output = document.getElementById('history');
    const form = document.getElementById('command-line');
    const prompt = form.querySelector('.prompt');
    const input = document.getElementById('command');
    const footer = document.getElementById('test-progress');
    const sections = JSON.parse(document.getElementById('console-sections').textContent);
    const numbered = sections.slice(0, 9);
    const commands = [];
    let position = 0;
    let draft = '';

    let capture = null;

    function print(text, style = '') {
        if (capture) {
            if (capture.parts.length) capture.parts.push('\n');
            capture.parts.push(text);
            return;
        }
        const line = document.createElement('div');
        line.className = style;
        line.textContent = text;
        output.append(line);
    }

    function title(key) {
        return sections.find(section => section.key === key)?.title || 'All sections';
    }

    const pathLabel = prompt.querySelector('.path');
    const home = pathLabel.textContent;
    const projects = JSON.parse(document.getElementById('console-projects').textContent);
    const root = {name: home, children: new Map()};
    const stack = [];
    let cwd = root;
    let previous;

    function add(parent, name, properties = {}) {
        const node = {parent, name, ...properties};
        parent.children.set(name, node);
        return node;
    }

    function folder(parent, name) {
        return parent.children.get(name) || add(parent, name, {children: new Map()});
    }

    for (const name of ['meeting', 'users', 'history', 'ideas']) {
        add(root, name, {rootFile:true, project:0, target:name});
    }

    async function readRoot(node) {
        return source(0, '', {target:node.name, ...node.selector});
    }

    function mount(project) {
        const dir = folder(root, project.name);
        dir.info = project;
        const src = folder(dir, 'src');
        if (project.linked) src.project = project.id;
        const images = folder(dir, 'images');
        for (const image of project.images) add(images, image.name, {image: image.url, project:project.id, target:'image:' + image.id});
        for (const [name, text] of Object.entries(project.files)) add(dir, name, {text, project:project.id});
        add(dir, 'team', {team: project.team, project:project.id});
    }

    projects.forEach(mount);

    const titles = {'About Us':'calendar', Projects:'projects', 'All Projects':'projects',
        'Project Ideas':'ideas', Contact:'contact', Admin:'admin'};

    function pages() {
        const result = Object.entries(titles).map(([name, document]) =>
            ({name, document, url:terminal.dataset[document]}));
        for (const dir of root.children.values()) {
            if (!dir.info) continue;
            const page = {document:'project-' + dir.info.id, url:dir.info.detail};
            result.push({...page, name:dir.name}, {...page, name:'Projects/' + dir.name});
        }
        return result;
    }

    function pageFor(value) {
        const key = value.replace(/^~?\//, '').replace(/\/$/, '').toLowerCase();
        const page = pages().find(item => item.name.toLowerCase() === key);
        if (!page) throw new Error('Unknown page. Press Tab for page titles.');
        return page;
    }

    function projectOf(node) {
        while (node && !node.info) node = node.parent;
        return node;
    }

    function refreshProjects(updated) {
        const old = [...root.children.values()].filter(node => node.info);
        for (const dir of old) root.children.delete(dir.name);
        updated.forEach(mount);
        const byId = new Map([...root.children.values()].filter(node => node.info)
            .map(node => [node.info.id, node]));
        // Keep loaded GitHub folders and navigation references across project renames.
        for (const dir of old) {
            const fresh = byId.get(dir.info.id);
            const src = dir.children.get('src');
            if (fresh && src.project === fresh.children.get('src').project) {
                src.parent = fresh;
                fresh.children.set('src', src);
            }
        }
        const replacement = node => {
            const dir = projectOf(node);
            if (!dir) return node;
            const fresh = byId.get(dir.info.id);
            if (!fresh) return root;
            if (fresh === dir) return node;
            return node === dir ? fresh : fresh.children.get(node.name) || fresh;
        };
        previous = replacement(previous);
        stack.forEach((node, i) => stack[i] = replacement(node));
        cwd = replacement(cwd);
        pathLabel.textContent = locationOf(cwd);
    }

    async function change(action, args) {
        let document = 'all';
        if (['-p','--page'].includes(args[0])) {
            const title = args.slice(1).join(' ');
            if (title && !['~','/','~/'].includes(title)) document = pageFor(title).document;
        } else if (args.length && (args.length !== 1 || !['-a','--all'].includes(args[0]))) {
            throw new Error('Use ' + action + ' -h for options.');
        }
        const result = await fetchSource(0, '', {action, document});
        if (result.projects) refreshProjects(result.projects);
        print(result.message);
    }

    function gotoPage(args) {
        let destination;
        if (['-u','--url'].includes(args[0])) {
            if (args.length !== 2 || !args[1]) throw new Error('Specify one SwampWorks URL.');
            destination = args[1];
        } else if (args.length) destination = pageFor(args.join(' ')).url;
        else {
            const dir = projectOf(cwd);
            destination = dir ? dir.info.edit : terminal.dataset.admin;
            if (dir) {
                const parts = [];
                let node = cwd;
                while (node !== dir && node !== dir.children.get('src')) {
                    parts.unshift(node.name);
                    node = node.parent;
                }
                if (node !== dir) destination = dir.info.filesUrl +
                    (parts.length ? '?folder=' + encodeURIComponent(parts.join('/')) : '');
            }
        }
        const url = new URL(destination, location.origin + '/');
        if (!['http:', 'https:'].includes(url.protocol) || url.origin !== location.origin ||
            url.username || url.password) throw new Error('Only SwampWorks URLs are allowed.');
        window.open(url.href, '_blank', 'noopener,noreferrer');
    }

    const loading = document.getElementById('source-loading');
    let pendingRequests = 0;

    async function source(project, path = '', fields = {}, upload) {
        pendingRequests++;
        loading.hidden = !!capture || (!!fields.target && fields.target !== 'src');
        try {
            if (!loading.hidden) loading.textContent = fields.action === 'git' ? 'Running Git…' : 'Loading from GitHub…';
            if (!loading.hidden) loading.scrollIntoView({block: 'nearest'});
            return await fetchSource(project, path, fields, upload);
        } finally {
            pendingRequests--;
            loading.hidden = pendingRequests === 0;
        }
    }

    async function fetchSource(project, path, fields, upload) {
        const body = new FormData();
        body.set('csrfmiddlewaretoken', footer.querySelector('[name=csrfmiddlewaretoken]').value);
        body.set('token', terminal.dataset.token);
        body.set('path', path);
        for (const [key, value] of Object.entries(fields)) body.set(key, value);
        if (upload) body.set('file', upload, 'replacement');
        const url = terminal.dataset.source.replace(/0\/$/, project + '/');
        const response = await fetch(url, {method:'POST', body});
        const type = response.headers.get('content-type') || '';
        if (response.ok && (path || fields.raw) && /^(image\/|application\/(pdf|octet-stream)$)/.test(type)) {
            return {blob: await response.blob(), sha: response.headers.get('X-File-Sha')};
        }
        if (!type.includes('application/json')) {
            throw new Error('Reopen the console and sign in again.');
        }
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || 'GitHub request failed.');
        return data;
    }

    async function load(node) {
        if (!node.children || !node.project || node.loaded) return;
        const {entries, working} = await source(node.project);
        node.working = !!working;
        if (working && !node.announced) {
            print('Git working copy active. Edits require git add, commit and push.', 'unavailable');
            node.announced = true;
        }
        for (const entry of entries) {
            const parts = entry.path.split('/');
            const leaf = parts.pop();
            const parent = parts.reduce(folder, node);
            if (entry.directory) folder(parent, leaf);
            else add(parent, leaf, {project: node.project, path: entry.path});
        }
        node.loaded = true;
    }

    function locationOf(node) {
        const parts = [];
        while (node) {
            parts.unshift(node.name);
            node = node.parent;
        }
        return parts.join('/');
    }

    async function resolve(path, directory = false) {
        let node = cwd;
        if (path === home || path.startsWith(home + '/')) path = '/' + path.slice(home.length);
        if (path.startsWith('/')) node = root;
        for (const part of path.split('/')) {
            if (!part) continue;
            if (!node.children) throw new Error(node.name + ' is not a directory');
            if (part === '.') continue;
            if (part === '..') {
                node = node.parent || root;
                continue;
            }
            await load(node);
            node = node.children.get(part);
            if (!node) throw new Error(path + ': no such file or directory');
        }
        if ((directory || path.endsWith('/')) && !node.children) throw new Error(path + ' is not a directory');
        return node;
    }

    function move(node) {
        if (!node) throw new Error('No previous directory');
        previous = cwd;
        cwd = node;
        pathLabel.textContent = locationOf(cwd);
    }

    function list(node, prefix = '') {
        print(prefix + node.name + (node.children ? '/' : ''), node.children ? 'path' : '');
    }

    async function ls(args) {
        const options = args.filter(arg => /^-[al1]+$/.test(arg)).join('');
        const paths = args.filter(arg => !/^-[al1]+$/.test(arg));
        for (const path of paths.length ? paths : ['.']) {
            const node = await resolve(path);
            if (!node.children) {
                list(node);
                continue;
            }
            await load(node);
            if (paths.length > 1) print(path + ':', 'path');
            if (options.includes('a')) print('./  ../', 'path');
            for (const entry of node.children.values()) {
                if (entry.name.startsWith('.') && !options.includes('a')) continue;
                list(entry, options.includes('l') ? (entry.children ? 'dir   ' : 'file  ') : '');
            }
        }
    }


    function csv(rows, columns = ['Name', 'Role']) {
        return [columns, ...rows].map(row => row.map(value =>
            /[",\r\n]/.test(value) ? '"' + value.replaceAll('"', '""') + '"' : value
        ).join(',')).join('\r\n') + '\r\n';
    }

    function download(name, blob) {
        const link = document.createElement('a');
        link.href = URL.createObjectURL(blob);
        link.download = name;
        link.click();
        setTimeout(() => URL.revokeObjectURL(link.href), 60000);
    }

    function finishDownload() {
        if (!capture) return;
        download(capture.name + '.txt', new Blob(capture.parts));
        capture = null;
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
        if (capture) return print(csv(rows, columns));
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
            let tab = !capture && /\.(?:pdf|png|apng|jpe?g|jfif|gif|webp|avif|bmp|ico|svg)$/i.test(path) ? previewTab() : null;
            try {
                const node = await resolve(path);
                if (node.children) throw new Error(path + ' is a directory');
                const file = node.rootFile ? await readRoot(node) : node.path ? await source(node.project, node.path) : node;
                if (node.image || file.blob) {
                    if (capture) {
                        const blob = file.blob || (await contents(node)).blob;
                        if (paths.length === 1 && capture.name !== 'run') {
                            download(node.name, blob);
                            capture = null;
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

    async function walk(node, visit, prefix = '') {
        visit(node, prefix);
        if (!node.children) return;
        try {
            await load(node);
        } catch (error) {
            print(locationOf(node) + ': ' + error.message, 'error');
            return;
        }
        for (const child of node.children.values()) await walk(child, visit, prefix + '  ');
    }

    function tokenize(value, partial = false, script = false) {
        const words = [];
        let word = '', quote = '', started = false, escape = false;
        let offset = 0;
        for (const ch of value) {
            if (script && ch === '#' && !started) {
                const rest = value.slice(offset);
                if (!/^#\d+(?:\s|$)/.test(rest)) break;
            }
            offset += ch.length;
            if (escape) { word += ch; escape = false; }
            else if (ch === '\\' && quote !== "'") escape = true;
            else if (quote) {
                if (ch === quote) quote = '';
                else word += ch;
            } else if (ch === '"' || ch === "'") quote = ch;
            else if (/\s/.test(ch)) {
                if (started) words.push(word);
                word = '';
                started = false;
                continue;
            } else word += ch;
            started = true;
        }
        if (!partial && (quote || escape)) throw new Error('Unfinished quote or escape.');
        if (started || partial) words.push(word);
        return words;
    }

    function testHelp() {
        print('Results stream in the console. Press Ctrl+C to cancel.');
        numbered.forEach((section, index) => print('    ' + (index + 1) + '  ' + section.title));
    }

    function help(args) {
        if (!args.length) {
            print('Quote paths with spaces.', 'path');
            print('Append -d or --down to download command output instead of printing it.');
            print('Use help COMMAND, COMMAND -h or COMMAND --help for details.');
            print('Start with ls, then cd "Project Title". Use Tab to complete a path.');
            print('Root JSON files: meeting, users, history (undo/redo), ideas. Use edit FILE or down FILE.');
            print('Each project contains src/, images/, title, status, about, built and team.');
            for (const [name, item] of registry) print('  ' + name.padEnd(9) + item.description);
            return;
        }
        const item = registry.get(args[0]);
        if (!item) throw new Error('Unknown command: ' + args[0]);
        print('Usage: ' + item.usage, 'path');
        print(item.description);
        if (item.details) item.details();
        print('Append -d or --down to download output.');
    }

    function single(args, fallback) {
        if (args.length > 1) throw new Error('Expected one path. Quote names containing spaces.');
        return args[0] ?? fallback;
    }

    function dirs() {
        print([cwd, ...stack.slice().reverse()].map(locationOf).join('  '));
    }

    // This registry drives dispatch, help, --help and command completion.
    const registry = new Map();
    function register(usage, description, run, details) {
        registry.set(usage.split(' ')[0], {usage, description, run, details});
    }
    for (const action of ['undo', 'redo']) {
        register(action + ' [-a | --all | -p [PAGE] | --page [PAGE]]',
            (action === 'undo' ? 'Undo' : 'Redo') + ' your latest available website change across all pages.',
            args => change(action, args), () => {
                print('-a, --all is the default. -p, --page limits history to a page. An empty page means all pages.');
                print('Press Tab for page titles or use Projects/NAME for a specific project.');
            });
    }
    register('goto [PAGE | -u URL | --url URL]', 'Open a navbar page or a same-site URL in a new tab.', gotoPage,
        () => print('Without arguments, open Admin at root, project files under src, or the project editor elsewhere. Tab lists pages.'));
    const collections = ['projects', 'pending', 'approved', 'repositories', 'ideas', 'users',
        'admins', 'meetings', 'contacts', 'teams', 'images', 'history', 'pages', 'tests', 'files', 'commands'];

    async function listRecords(args) {
        if (!args.length) return print('Available lists: ' + collections.join(', '));
        let target = args.join(' ').toLowerCase();
        if (target === 'project ideas') target = 'ideas';
        if (target === 'meeting') target = 'meetings';
        if (!collections.includes(target)) throw new Error('Type list to see available lists.');
        if (target === 'files') return ls(['-a']);
        if (target === 'commands') return help([]);
        if (target === 'pages') return table(pages().map(p => [p.name, p.url]), ['Page', 'URL']);
        if (target === 'tests') return table(sections.map(s => [s.title, String(s.count)]), ['Section', 'Checks']);
        const {columns, rows} = await fetchSource(0, '', {action:'list', target});
        if (!rows.length) return print('No records found.');
        table(rows.map(row => row.map(value => String(value ?? ''))),
            columns.map(key => key.replaceAll('__', ' ').replaceAll('_', ' ')));
    }

    async function reject(args) {
        const value = args.join(' ');
        const {rows} = await fetchSource(0, '', {action:'list', target:'pending'});
        const id = value ? (/^#?\d+$/.test(value) ? Number(value.replace('#', '')) : null) : projectOf(cwd)?.info.id;
        const matches = rows.filter(row => id != null ? row[0] === id : value && row[1] === value);
        if (matches.length !== 1) throw new Error('Choose one pending project. Use list pending for IDs.');
        const [projectId, title] = matches[0];
        if (!window.confirm('Reject and remove ' + title + ' (#' + projectId + ')?')) return print('Cancelled.');
        const result = await fetchSource(projectId, '', {action:'reject'});
        refreshProjects(result.projects);
        print('Rejected ' + title + '. Use undo -p Admin to restore it.');
    }

    register('list [CATEGORY]', 'Show available lists or display all records in a category.', listRecords,
        () => print(collections.join(', ')));
    register('reject [NAME | #ID]', 'Reject a pending project by name or ID. Defaults to the current project.', reject,
        () => print('Use list pending for IDs. Confirm to remove the project. Undo with undo -p Admin.'));
    const gitUsage = JSON.parse(document.getElementById('git-usage').textContent);
    function gitHelp(command) {
        if (command && !Object.hasOwn(gitUsage, command)) throw new Error('Unsupported Git command. Use git help.');
        print('Run inside a project. The first Git command creates a private working copy of src.');
        print('Edits then stay local until git add, git commit and git push. Only the linked origin is available.');
        for (const [name, usage] of Object.entries(gitUsage)) {
            if (!command || name === command) print('  git ' + name + ' ' + usage);
        }
    }

    async function git(args) {
        const [command, ...options] = args;
        if (!command || command === 'help') return gitHelp(options[0]);
        if (args.includes('-h') || args.includes('--help')) return gitHelp(command.startsWith('-') ? null : command);
        if (!Object.hasOwn(gitUsage, command)) throw new Error('Unsupported Git command. Use git help.');
        const dir = projectOf(cwd);
        if (!dir?.info.linked) throw new Error('Enter a project with a linked GitHub repository.');
        const src = dir.children.get('src');
        const parts = [];
        let folder = cwd;
        while (folder !== dir && folder !== src) {
            parts.unshift(folder.name);
            folder = folder.parent;
        }
        const path = folder === src ? parts.join('/') : '';
        if ((command === 'reset' && options.includes('--hard') ||
            command === 'restore' || command === 'checkout' && options.includes('--') ||
            command === 'stash' && options.includes('drop')) &&
            !confirm('This can discard local changes. Continue?')) return;
        const result = await source(dir.info.id, path, {action:'git', args:JSON.stringify(args)});
        if (result.text) print(result.text, result.failed ? 'error' : '');
        if (result.failed && !result.text) print('Git command exited unsuccessfully.', 'error');
        src.children.clear();
        src.loaded = false;
        await load(src);
        function remap(node) {
            const names = [];
            for (let p = node; p; p = p.parent) {
                if (p === src) {
                    let dest = src;
                    for (const name of names) {
                        const child = dest.children.get(name);
                        if (!child?.children) break;
                        dest = child;
                    }
                    return dest;
                }
                names.unshift(p.name);
            }
            return node;
        }
        cwd = remap(cwd);
        previous = remap(previous);
        stack.forEach((node, i) => stack[i] = remap(node));
        pathLabel.textContent = locationOf(cwd);
        if (result.failed && activeScript) throw new Error('Git command failed.');
    }
    register('git COMMAND [ARGS...]', 'Use Git in the current project. Run git help for supported commands.', git, () => gitHelp());

    register('help [COMMAND]', 'List commands or show help for one command.', help);
    let activeScript = null;

    async function runScript(args) {
        if (activeScript) throw new Error('Nested scripts are not supported.');
        if (args.length && (args.length !== 2 || !['-f', '--file'].includes(args[0]) || !args[1])) {
            throw new Error('Usage: run or run -f PATH or run --file PATH');
        }
        const blob = args.length ? (await contents(await fileAt(args[1]))).blob :
            await pickFile('.sh,.sw,.txt,text/plain,text/x-shellscript');
        if (!blob) return;
        const name = args[1] || blob.name;
        let text;
        try {
            text = new TextDecoder('utf-8', {fatal:true}).decode(await blob.arrayBuffer());
        } catch {
            throw new Error(name + ': expected a UTF-8 text script.');
        }
        if (text.includes('\0')) throw new Error(name + ': expected a text script.');
        const steps = [];
        let line = 0;
        try {
            // Validate command names and quoting before running any lines.
            for (const raw of text.split(/\r\n?|\n/)) {
                line++;
                const command = raw.trim();
                if (!command || command.startsWith('#')) continue;
                const words = tokenize(command, false, true);
                if (!registry.has(words[0])) throw new Error(words[0] + ': command not found');
                if (words[0] === 'run') throw new Error('Nested scripts are not supported.');
                steps.push({line, command, words});
            }
            if (!steps.length) return print('No commands in ' + name + '.');
            activeScript = {cancelled:false};
            for (const step of steps) {
                line = step.line;
                if (activeScript.cancelled) break;
                print('$ ' + step.command, 'path');
                await dispatch(step.words);
                form.scrollIntoView({block:'nearest'});
                await new Promise(resolve => setTimeout(resolve, 0));
            }
            if (activeScript.cancelled) print('Script cancelled.', 'unavailable');
        } catch (error) {
            throw new Error(name + ':' + line + ': ' + error.message);
        } finally {
            activeScript = null;
        }
    }

    register('run [-f PATH | --file PATH]', 'Run a UTF-8 SwampWorks command script.', runScript, () => {
        print('run opens a local file picker. Use run -f "src/checks.sh" for a console path.');
        print('One command per line. Blank lines, # comments and shebangs are ignored.');
        print('Only console commands run. No OS shell or nested scripts. Ctrl+C stops the remaining commands.');
    });
    register('docs', 'Open the complete console reference in a new tab.', () => {
        window.open(terminal.dataset.docs, '_blank', 'noopener,noreferrer');
    });
    register('pwd', 'Print the current directory.', () => print(locationOf(cwd)));
    register('ls [-a] [-l] [PATH ...]', 'List entries. -a includes hidden files and -l shows entry types.', ls);
    register('cd [PATH]', 'Change directory. Use .. for parent, - for previous, / or ~ for projects.', async args => {
        const path = single(args, '~');
        move(path === '-' ? previous : await resolve(path, true));
        if (path === '-') print(locationOf(cwd));
    });
    register('pushd PATH', 'Save the current directory and enter another.', async args => {
        if (!args.length) throw new Error('Specify a directory.');
        const dest = await resolve(single(args), true);
        stack.push(cwd);
        move(dest);
        dirs();
    });
    register('popd', 'Return to the last directory saved by pushd.', () => {
        if (!stack.length) throw new Error('Directory stack is empty.');
        move(stack.pop());
        dirs();
    });
    register('dirs', 'Print the current and saved directories.', dirs);
    register('tree [PATH]', 'Show a directory and its contents recursively, including hidden files.', async args => {
        await walk(await resolve(single(args, '.')), list);
    });
    register('find [PATH] [-name PATTERN]', 'Find paths recursively. Use * and ? to match names.', async args => {
        const index = args.indexOf('-name');
        if (index !== -1 && index !== args.length - 2) throw new Error('Expected -name PATTERN.');
        const pattern = index === -1 ? '*' : args[index + 1];
        const path = single(index === -1 ? args : args.slice(0, index), '.');
        const expression = pattern.replace(/[.+^$(){}|[\]\\]/g, '\\$&').replaceAll('*', '.*').replaceAll('?', '.');
        const match = new RegExp('^' + expression + '$', 'u');
        await walk(await resolve(path), node => {
            if (match.test(node.name)) print(locationOf(node));
        });
    });
    register('cat [-f | --full] FILE [FILE ...]', 'Display 50 lines per text file by default. Use -f or --full for all lines. Show team as a table. Open images, PDFs and other binary files in a new tab.', cat);
    register('edit [FILE] [-o | -f SOURCE | -a]', 'Edit a file. Ctrl+O saves and Ctrl+X exits.', edit, () => {
        print('edit team ROW COLUMN VALUE   Rows start at 0, excluding the header. Column 0 = account name, 1 = role.');
        print('Example: edit team 0 1 Leader. Changing the name changes project access.');
        print('edit /users -u USERNAME or edit /users -e EMAIL opens one account with both names visible.');
        print('edit team ROW 0 -u USERNAME or -e EMAIL assigns that account and displays its full name.');
        print('Long options: --username and --email.');
        print('Without FILE, enter the destination when prompted. Binary files use Base64.');
        print('-o, --open        Replace from a local file picker, keeping the destination name.');
        print('-f, --file PATH   Replace from another SwampWorks path, keeping the destination name.');
        print('-a, --all         Edit root JSON records or the team table as Name,Role CSV. Removed members lose access.');
    });
    register('down FILE', 'Download the complete original file. Team tables download as CSV.', down);
    register('clear', 'Clear the screen and keep command history.', () => output.replaceChildren());
    register('history', 'Show commands entered in this tab.', () => commands.forEach((line, i) => print((i+1) + '  ' + line)));
    register('test [-a | 1-9]', 'Run all ' + sections.length + ' sections with test -a or one numbered section with test 1 through test 9.', test, testHelp);

    async function complete() {
        const original = input.value;
        const words = tokenize(original, true);
        const pageStart = words[0] === 'goto' && words.length > 1 && !words[1].startsWith('-') ? 1 :
            ['undo','redo'].includes(words[0]) && ['-p','--page'].includes(words[1]) && words.length > 2 ? 2 : 0;
        const word = pageStart ? words.splice(pageStart).join(' ') : ['cd','reject'].includes(words[0]) && words.length > 1 ? words.splice(1).join(' ') : words.pop();
        const start = word.lastIndexOf('/') + 1;
        const base = word.slice(0, start);
        let choices;
        if (words[0] === 'run' && words.length === 1) choices = ['-f', '--file'];
        else if (words[0] === 'git' && (words.length === 1 || words[1] === 'help')) choices = ['help', ...Object.keys(gitUsage)];
        else if (words[0] === 'list') choices = collections;
        else if (words[0] === 'reject') choices = [...root.children.values()]
            .filter(dir => dir.info && !dir.info.approved).map(dir => dir.name === dir.info.files.title && !/^#?\d+$/.test(dir.name) ? dir.name : '#' + dir.info.id);
        else if (pageStart) {
            const prefix = word.match(/^~?\//)?.[0] || '';
            choices = pages().map(page => prefix + page.name);
        } else if (!words.length || words[0] === 'help') choices = [...registry.keys()];
        else {
            const node = await resolve(base || '.', true);
            await load(node);
            choices = [...node.children.values()]
                .filter(child => words[0] !== 'cd' || child.children)
                .map(child => base + child.name + (child.children ? '/' : ''));
        }
        if (original !== input.value || input.disabled) return;
        const matches = choices.filter(name => pageStart ? name.toLowerCase().startsWith(word.toLowerCase()) : name.startsWith(word));
        if (matches.length === 1) {
            input.value = [...words, matches[0]].map(value =>
                /[\s\\'"]/.test(value) ? '"' + value.replace(/[\\"]/g, '\\$&') + '"' : value
            ).join(' ');
            if (!matches[0].endsWith('/')) input.value += ' ';
        } else if (matches.length) print(matches.join('  '), 'path');
        form.scrollIntoView({block:'nearest'});
    }

    function test(args) {
        if (!args.length) return help(['test']);
        const option = args[0];
        if (args.length !== 1 || !/^(-a|[1-9])$/.test(option)) {
            throw new Error('test: expected -a or a number from 1 to 9. Type test for help.');
        }
        const selected = numbered[Number(option) - 1];
        const section = selected?.key ?? 'all';
        const total = selected?.count ?? sections.reduce((sum, item) => sum + item.count, 0);
        if (typeof footer.startChecks !== 'function') {
            throw new Error('Test runner did not load. Reload this tab and try again.');
        }
        return new Promise((resolve, reject) => {
            finishTest = resolve;
            try {
                footer.startChecks(section, total, true);
            } catch (error) {
                finishTest = null;
                reject(error);
            }
        });
    }

    let finishTest = null;
    document.addEventListener('keydown', event => {
        if ((activeScript || form.hidden) && event.ctrlKey && event.key.toLowerCase() === 'c' && window.getSelection().isCollapsed) {
            event.preventDefault();
            if (activeScript) activeScript.cancelled = true;
            if (form.hidden) footer.cancelChecks();
        }
    });

    footer.addEventListener('checks-start', ({detail}) => {
        form.hidden = true;
        print('Running ' + title(detail.section) + ' (' + detail.total + ' checks)', 'path');
        window.scrollTo(0, document.documentElement.scrollHeight);
    });

    footer.addEventListener('check-result', ({detail:{key, name, value}}) => {
        const follow = document.documentElement.scrollHeight - window.scrollY - window.innerHeight < 50;
        const [tag, style] = value === true ? ['PASS', 'host'] :
            value === false ? ['FAIL', 'error'] : ['UNAVAILABLE', 'unavailable'];
        print('[' + tag + '] ' + title(key) + ' / ' + name, style);
        if (follow) window.scrollTo(0, document.documentElement.scrollHeight);
    });

    footer.addEventListener('checks-end', ({detail}) => {
        print(detail, 'path');
        finishTest?.();
        finishTest = null;
        form.hidden = false;
        input.focus();
        form.scrollIntoView({block:'nearest'});
    });

    terminal.addEventListener('click', () => {
        if (window.getSelection().isCollapsed) input.focus();
    });

    input.addEventListener('keydown', event => {
        if (input.readOnly) return;
        if (event.key === 'Tab' && !event.shiftKey && input.value) {
            event.preventDefault();
            complete().catch(error => print(error.message, 'error'));
            return;
        }
        if (event.isComposing || !['ArrowUp', 'ArrowDown'].includes(event.key)) return;
        event.preventDefault();
        if (position === commands.length) draft = input.value;
        const step = event.key === 'ArrowUp' ? -1 : 1;
        position = Math.max(0, Math.min(commands.length, position + step));
        input.value = commands[position] ?? draft;
        input.setSelectionRange(input.value.length, input.value.length);
    });

    async function dispatch([name, ...args]) {
        if (!name) return;
        const item = registry.get(name);
        if (!item) throw new Error(name + ': command not found');
        const outer = capture;
        if (args.at(-1) === '--down' || (args.at(-1) === '-d' && name !== 'git')) {
            args.pop();
            if (name !== 'down' || args.some(arg => ['-h','--help'].includes(arg))) {
                capture = {name, parts:[]};
            }
        }
        try {
            if (name !== 'git' && args.some(arg => arg === '-h' || arg === '--help')) help([name]);
            else await item.run(args);
        } catch (error) {
            if (!capture || capture === outer) throw error;
            print(error.message, 'error');
            if (activeScript) throw error;
        } finally {
            if (capture !== outer) finishDownload();
            capture = outer;
        }
    }

    form.addEventListener('submit', async event => {
        event.preventDefault();
        if (input.readOnly || input.disabled) return;
        const line = document.createElement('div');
        line.append(prompt.cloneNode(true), ' ', input.value);
        const command = input.value.trim();
        if (!/\s(?:-d|--down)$/.test(command) || /^git\s.*\s-d$/.test(command)) output.append(line);
        if (command) commands.push(input.value);
        position = commands.length;
        draft = '';
        input.value = '';
        input.readOnly = true;
        try {
            await dispatch(tokenize(command));
        } catch (error) {
            print(error.message, 'error');
        } finally {
            input.readOnly = false;
        }
        if (!form.hidden) {
            input.focus();
            form.scrollIntoView({block:'nearest'});
        }
    });
})();
