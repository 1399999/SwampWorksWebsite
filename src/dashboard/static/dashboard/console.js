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

    const io = {capture: null};

    function print(text, style = '') {
        if (io.capture) {
            if (io.capture.parts.length) io.capture.parts.push('\n');
            io.capture.parts.push(text);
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

    const loading = document.getElementById('source-loading');
    let pendingRequests = 0;

    async function source(project, path = '', fields = {}, upload) {
        pendingRequests++;
        loading.hidden = !!io.capture || (!!fields.target && fields.target !== 'src');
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

    function download(name, blob) {
        const link = document.createElement('a');
        link.href = URL.createObjectURL(blob);
        link.download = name;
        link.click();
        setTimeout(() => URL.revokeObjectURL(link.href), 60000);
    }

    function finishDownload() {
        if (!io.capture) return;
        download(io.capture.name + '.txt', new Blob(io.capture.parts));
        io.capture = null;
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
            for (const [name, item] of registry) print('  ' + name.padEnd(9) + item.forms[0].description.split(". ")[0]);
            return;
        }
        const item = registry.get(args[0]);
        if (!item) throw new Error('Unknown command: ' + args[0]);
        for (const {usage, description, example} of item.forms) {
            print('Usage: ' + usage, 'path');
            print(description);
            if (example) print('Example: ' + example);
        }
        if (args[0] === 'test') testHelp();
        if (args[0] === 'git') gitHelp();
        if (args[0] === 'list') print(collections.join(', '));
        print('Append -d or --down to download output.');
    }

    function single(args, fallback) {
        if (args.length > 1) throw new Error('Expected one path. Quote names containing spaces.');
        return args[0] ?? fallback;
    }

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


    // The same catalog supplies the manual, help, completion and dispatch.
    const registry = new Map();
    const groups = JSON.parse(document.getElementById('console-commands').textContent);
    for (const group of Object.values(groups)) {
        for (const [usage, description, example] of group) {
            const name = usage.split(' ')[0];
            if (!registry.has(name)) registry.set(name, {forms: []});
            registry.get(name).forms.push({usage, description, example});
        }
    }

    function register(name, run) {
        const item = registry.get(name);
        if (!item || item.run) throw new Error('Invalid command registration: ' + name);
        item.run = run;
    }

    const nav = createConsoleNavigation({prompt, terminal, register, print, single, source, fetchSource});
    const {root, pages, ls, load, resolve, locationOf, readRoot} = nav;
    const files = createConsoleFiles({resolve, locationOf, readRoot, single, download, print, output, io, source, fetchSource});
    const {contents, fileAt, pickFile, edit, down, cat, table} = files;
    const scripts = createConsoleScripts({contents, fileAt, pickFile, registry, print, form, dispatch});
    const {tokenize, runScript} = scripts;
    const {git, gitHelp, gitUsage} = createConsoleGit({nav, scripts, print, source});

    register('list', listRecords);
    register('git', git);
    register('help', help);
    register('run', runScript);
    register('cat', cat);
    register('edit', edit);
    register('down', down);
    register('clear', () => output.replaceChildren());
    register('history', () => commands.forEach((line, i) => print((i+1) + '  ' + line)));
    register('test', test);
    for (const [name, item] of registry) {
        if (!item.run) throw new Error('Missing command handler: ' + name);
    }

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
        if ((scripts.active || form.hidden) && event.ctrlKey && event.key.toLowerCase() === 'c' && window.getSelection().isCollapsed) {
            event.preventDefault();
            if (scripts.active) scripts.active.cancelled = true;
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
        const outer = io.capture;
        if (args.at(-1) === '--down' || (args.at(-1) === '-d' && name !== 'git')) {
            args.pop();
            if (name !== 'down' || args.some(arg => ['-h','--help'].includes(arg))) {
                io.capture = {name, parts:[]};
            }
        }
        try {
            if (name !== 'git' && args.some(arg => arg === '-h' || arg === '--help')) help([name]);
            else await item.run(args);
        } catch (error) {
            if (!io.capture || io.capture === outer) throw error;
            print(error.message, 'error');
            if (scripts.active) throw error;
        } finally {
            if (io.capture !== outer) finishDownload();
            io.capture = outer;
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
