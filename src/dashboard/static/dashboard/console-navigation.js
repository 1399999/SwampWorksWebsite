function createConsoleNavigation({prompt, terminal, register, print, single, source, fetchSource}) {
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

    function dirs() {
        print([cwd, ...stack.slice().reverse()].map(locationOf).join('  '));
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

    register('docs', () => {
        window.open(terminal.dataset.docs, '_blank', 'noopener,noreferrer');
    });
    register('pwd', () => print(locationOf(cwd)));
    register('ls', ls);
    register('cd', async args => {
        const path = single(args, '~');
        move(path === '-' ? previous : await resolve(path, true));
        if (path === '-') print(locationOf(cwd));
    });
    register('pushd', async args => {
        if (!args.length) throw new Error('Specify a directory.');
        const dest = await resolve(single(args), true);
        stack.push(cwd);
        move(dest);
        dirs();
    });
    register('popd', () => {
        if (!stack.length) throw new Error('Directory stack is empty.');
        move(stack.pop());
        dirs();
    });
    register('dirs', dirs);
    register('tree', async args => {
        await walk(await resolve(single(args, '.')), list);
    });
    register('find', async args => {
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

    register('undo', args => change('undo', args));
    register('redo', args => change('redo', args));
    register('goto', gotoPage);
    register('reject', reject);

    async function reloadSource(src) {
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
    }

    return {root, pages, ls, load, resolve, locationOf, readRoot, projectOf, reloadSource, get cwd() { return cwd; }};
}
