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

    function print(text, style = '') {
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
        for (const image of project.images) add(images, image.name, {image: image.url});
        for (const [name, text] of Object.entries(project.files)) add(dir, name, {text});
        add(dir, 'team', {team: project.team});
    }

    const loading = document.getElementById('source-loading');
    let pendingRequests = 0;

    async function source(project, path = '') {
        pendingRequests++;
        loading.hidden = false;
        try {
            loading.scrollIntoView({block: 'nearest'});
            return await fetchSource(project, path);
        } finally {
            pendingRequests--;
            loading.hidden = pendingRequests === 0;
        }
    }

    async function fetchSource(project, path) {
        const body = new FormData();
        body.set('csrfmiddlewaretoken', footer.querySelector('[name=csrfmiddlewaretoken]').value);
        body.set('token', terminal.dataset.token);
        body.set('path', path);
        const url = terminal.dataset.source.replace(/0\/$/, project + '/');
        const response = await fetch(url, {method:'POST', body});
        const type = response.headers.get('content-type') || '';
        if (response.ok && path && /^(image\/|application\/(pdf|octet-stream)$)/.test(type)) {
            return {blob: await response.blob()};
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

    function table(rows) {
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
            let tab = /\.(?:pdf|png|apng|jpe?g|jfif|gif|webp|avif|bmp|ico|svg)$/i.test(path) ? previewTab() : null;
            try {
                const node = await resolve(path);
                if (node.children) throw new Error(path + ' is a directory');
                const file = node.path ? await source(node.project, node.path) : node;
                if (node.image || file.blob) {
                    preview(tab || previewTab(), node, file.blob);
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
            print('Read-only console. Quote paths with spaces.', 'path');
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
        output.append(line);
        const command = input.value.trim();
        if (command) commands.push(input.value);
        position = commands.length;
        draft = '';
        input.value = '';
        input.readOnly = true;
        try {
            const [name, ...args] = tokenize(command);
            const item = registry.get(name);
            if (name && !item) print(name + ': command not found', 'error');
            else if (item && args.some(arg => arg === '-h' || arg === '--help')) help([name]);
            else if (item) await item.run(args);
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
