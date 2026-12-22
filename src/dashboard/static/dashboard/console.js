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

    for (const project of projects) {
        const dir = folder(root, project.name);
        const src = folder(dir, 'src');
        if (project.linked) src.project = project.id;
        const images = folder(dir, 'images');
        for (const image of project.images) add(images, image.name, {image: image.url, project:project.id, target:'image:' + image.id});
        for (const [name, text] of Object.entries(project.files)) add(dir, name, {text, project:project.id});
        add(dir, 'team', {team: project.team, project:project.id});
    }

    const loading = document.getElementById('source-loading');
    let pendingRequests = 0;

    async function source(project, path = '', fields = {}, upload) {
        pendingRequests++;
        loading.hidden = !!capture || (!!fields.target && fields.target !== 'src');
        try {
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
        const {entries} = await source(node.project);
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


    function csv(rows) {
        return [['Name', 'Role'], ...rows].map(row => row.map(value =>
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

    function pickFile() {
        return new Promise(resolve => {
            const picker = document.createElement('input');
            picker.type = 'file';
            picker.onchange = () => resolve(picker.files[0]);
            picker.oncancel = () => resolve(null);
            picker.click();
        });
    }

    async function write(node, blob, sha) {
        const fields = {target:node.target || node.name};
        if (!node.path && !node.image) fields.original = JSON.stringify(node.team ?? node.text);
        if (node.path) Object.assign(fields, {target:'src', sha});
        const saved = await source(node.project, node.path || '', fields, blob);
        if (node.team) node.team = saved.team;
        else if (node.image) node.image = saved.image;
        else if (!node.path) node.text = saved.text;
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
        status.textContent = node.team ? 'Name,Role • Use account names and Member or Leader. Removing rows removes access.' :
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
        let mode, from;
        for (let i = 0; i < args.length; i++) {
            const flag = args[i];
            if (!['-o','--open','-f','--file','-a','--all'].includes(flag)) {
                paths.push(flag);
                continue;
            }
            if (mode) throw new Error('Choose one edit mode.');
            mode = flag.replace(/^-+/, '')[0];
            if (mode === 'f' && !(from = args[++i])) throw new Error('Specify a source after ' + flag);
        }
        const path = single(paths) ?? window.prompt('SwampWorks file to edit');
        if (!path) return;
        // Open the picker before a GitHub tree request can consume browser activation.
        const picked = mode === 'o' ? pickFile() : null;
        const node = await fileAt(path);
        if (node.team && mode !== 'a') throw new Error('Use edit -a ' + path + ' to edit the table as CSV.');
        if (!node.team && mode === 'a') throw new Error('-a requires a table.');
        if (!mode || mode === 'a') return openEditor(node, await contents(node));
        const blob = from ? (await contents(await fileAt(from))).blob : await picked;
        if (!blob) return;
        const sha = node.path ? (await contents(node)).sha : undefined;
        await write(node, blob, sha);
        print('Saved ' + locationOf(node), 'host');
    }

    function table(rows) {
        if (capture) return print(csv(rows));
        const table = document.createElement('table');
        for (const [index, row] of [['Name', 'Role'], ...rows].entries()) {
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
                const file = node.path ? await source(node.project, node.path) : node;
                if (node.image || file.blob) {
                    if (capture) {
                        const blob = file.blob || (await contents(node)).blob;
                        if (paths.length === 1) {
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

    function tokenize(value, partial = false) {
        const words = [];
        let word = '', quote = '', started = false, escape = false;
        for (const ch of value) {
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
        numbered.forEach((section, index) => print('    ' + (index + 1) + '  ' + section.title));
    }

    function help(args) {
        if (!args.length) {
            print('Quote paths with spaces.', 'path');
            print('Append -d or --down to download command output instead of printing it.');
            print('Use help COMMAND, COMMAND -h or COMMAND --help for details.');
            print('Start with ls, then cd "Project Title". Use Tab to complete a path.');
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
    register('help [COMMAND]', 'List commands or show help for one command.', help);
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
        print('Without FILE, enter the destination when prompted. Binary files use Base64.');
        print('-o, --open        Replace from a local file picker, keeping the destination name.');
        print('-f, --file PATH   Replace from another SwampWorks path, keeping the destination name.');
        print('-a, --all         Edit the entire team table as Name,Role CSV. Removed members lose access.');
    });
    register('down FILE', 'Download the complete original file. Team tables download as CSV.', down);
    register('clear', 'Clear the screen and keep command history.', () => output.replaceChildren());
    register('history', 'Show commands entered in this tab.', () => commands.forEach((line, i) => print((i+1) + '  ' + line)));
    register('test [-a | 1-9]', 'Run all ' + sections.length + ' sections with test -a or one numbered section with test 1 through test 9.', test, testHelp);

    async function complete() {
        const original = input.value;
        const words = tokenize(original, true);
        const word = words[0] === 'cd' && words.length > 1 ? words.splice(1).join(' ') : words.pop();
        const start = word.lastIndexOf('/') + 1;
        const base = word.slice(0, start);
        let choices;
        if (!words.length || words[0] === 'help') choices = [...registry.keys()];
        else {
            const node = await resolve(base || '.', true);
            await load(node);
            choices = [...node.children.values()]
                .filter(child => words[0] !== 'cd' || child.children)
                .map(child => base + child.name + (child.children ? '/' : ''));
        }
        if (original !== input.value || input.disabled) return;
        const matches = choices.filter(name => name.startsWith(word));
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
            print('test: expected -a or a number from 1 to 9. Type test for help.', 'error');
            return;
        }
        const selected = numbered[Number(option) - 1];
        const section = selected?.key ?? 'all';
        const total = selected?.count ?? sections.reduce((sum, item) => sum + item.count, 0);
        if (typeof footer.startChecks !== 'function') {
            print('Test runner did not load. Reload this tab and try again.', 'error');
            return;
        }
        try {
            footer.startChecks(section, total);
        } catch (error) {
            print('Could not start tests: ' + error.message, 'error');
        }
    }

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
        finishDownload();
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

    form.addEventListener('submit', async event => {
        event.preventDefault();
        if (input.readOnly || input.disabled) return;
        const line = document.createElement('div');
        line.append(prompt.cloneNode(true), ' ', input.value);
        const command = input.value.trim();
        if (!/\s(?:-d|--down)$/.test(command)) output.append(line);
        if (command) commands.push(input.value);
        position = commands.length;
        draft = '';
        input.value = '';
        input.readOnly = true;
        try {
            const [name, ...args] = tokenize(command);
            if (['-d', '--down'].includes(args.at(-1))) {
                args.pop();
                if (name !== 'down' || args.some(arg => ['-h','--help'].includes(arg))) {
                    capture = {name, parts:[]};
                }
            }
            const item = registry.get(name);
            if (name && !item) print(name + ': command not found', 'error');
            else if (item && args.some(arg => arg === '-h' || arg === '--help')) help([name]);
            else if (item) await item.run(args);
        } catch (error) {
            print(error.message, 'error');
        } finally {
            if (!form.hidden) finishDownload();
            input.readOnly = false;
        }
        if (!form.hidden) {
            input.focus();
            form.scrollIntoView({block:'nearest'});
        }
    });
})();
