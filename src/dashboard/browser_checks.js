// Executed only against an offline copy of the rendered template.
window.addEventListener('load', async () => {
    const results = {};
    const byId = id => document.getElementById(id);
    const wait = (ms = 20) => new Promise(resolve => setTimeout(resolve, ms));
    const key = (target, key, options = {}) => target.dispatchEvent(
        new KeyboardEvent('keydown', {key, bubbles:true, cancelable:true, ...options}));
    const check = async (name, probe) => {
        if (!requested.includes('ui_' + name)) return;
        try {
            results['ui_' + name] = await probe() === true;
        } catch {
            results['ui_' + name] = false;
        }
        // The final DOM snapshot also carries all results if a progress update fails.
        const body = JSON.stringify(['ui_' + name, results['ui_' + name]]);
        await window.sendProgress({method:'POST', body}).catch(() => {});
    };
    const output = document.createElement('output');
    output.id = 'check-results';
    document.body.append(output);
    const giveResults = () => output.textContent = JSON.stringify(results);
    try {
        const historyForm = byId('document-history');
        let clicked = '';
        const keys = ['Control+Z','Control+Y','Control+Shift+Z','Control+Shift+Y'];
        for (const shortcut of keys) {
            const control = document.createElement('button');
            control.type = 'button';
            control.dataset.expires = Date.now()/1000 + 60;
            control.setAttribute('aria-keyshortcuts', shortcut);
            control.onclick = () => clicked = shortcut;
            historyForm.append(control);
        }
        await check('shortcuts', () => keys.every(shortcut => {
            key(document.body, shortcut.slice(-1), {ctrlKey:true, shiftKey:shortcut.includes('Shift')});
            return clicked === shortcut;
        }));
        await check('fields', () => {
            clicked = '';
            key(byId('file-search'), 'z', {ctrlKey:true});
            return !clicked;
        });
        const file = (name, size) => ({name, size, sha:'new', date_added:'2025-04-0'+size+'T12:00:00Z'});
        const entries = [{name:'docs',directory:true},file('z.js',8),file('a.md',3),
                         file('pic.png',4),file('book.pdf',2)];
        const map = files => new Map(files.map(item => [item.name,item]));
        const row = name => versions.get(name).row;
        const action = (name, kind) => row(name).querySelector('[data-action='+kind+']');
        const calls = [];
        let failHistory = false;
        const source = '\uFEFFconst x = 1;\r\nlet y = 2;';
        window.fetch = async (_, {body}) => {
            const kind = body.get('action');
            calls.push(body);
            if (kind === 'history' && failHistory) return Response.json({error:'offline'}, {status:503});
            const responses = {
                list:{files:entries}, read:{text:source,sha:'new'}, upload:{sha:'saved'},
                'preview-markdown':{html:'<h1>Draft</h1>'},
                history:{commits:['new','old'].map((ref,i) => ({ref,message:ref,date:'2025-01-0'+(2-i)}))},
                revision:{text:'let a = 1;',sha:body.get('ref')},
                diff:{runs:[[' ',['same']],['-',['removed']],['+',['added']]],additions:1,deletions:1,sha:'old'},
                restore:{sha:'restored'}
            };
            return Response.json(responses[kind] || {ok:true});
        };
        const reset = () => {
            directories.set('',map(entries));
            directories.set('docs',map([file('z.js',1)]));
            directory = '';
            search.value = '';
            recursive.checked = false;
            jobs = [];
            versions.clear();
            render();
        };
        reset();
        await check('table', () => list.rows.length === 5 && row('docs').matches('.folder-row') &&
            [...list.rows].every(r => r.querySelector('.entry-icon') && r.querySelectorAll('[data-action]').length === 4));
        await check('dates', () => row('z.js').cells[3].textContent.includes('2025') &&
            row('docs').cells[3].textContent === '-');
        await check('sort', () => {
            const order = () => [...list.rows].map(r => r.cells[1].textContent).join('|');
            return sortButtons.length === 4 && [...sortButtons].every(b => {
                const base = order();
                b.click();
                const asc = order();
                b.click();
                const desc = order();
                b.click();
                return asc !== desc && base === order() && !b.parentElement.hasAttribute('aria-sort');
            });
        });
        await check('select', () => {
            selections[0].click();
            const partial = selectAll.indeterminate;
            selectAll.click();
            return partial && selections.every(box => box.checked);
        });
        reset();
        await check('search', async () => {
            search.value = 'Z.JS';
            search.dispatchEvent(new Event('input'));
            const local = list.rows.length === 1;
            recursive.click();
            await wait(300);
            return local && versions.has('docs/z.js') && list.rows.length === 2;
        });
        await check('clear', () => {
            search.value = 'missing';
            search.dispatchEvent(new Event('input'));
            clearSearch.click();
            const cleared = !search.value;
            search.value = 'missing';
            search.dispatchEvent(new Event('input'));
            key(search,'Escape');
            return cleared && !search.value && list.rows.length === entries.length;
        });
        reset();
        await check('menu', () => {
            list.dispatchEvent(new MouseEvent('contextmenu',{bubbles:true,cancelable:true}));
            key(fileMenu,'End');
            const shown = fileMenu.matches(':popover-open') && fileMenu.contains(document.activeElement);
            dismissMenu();
            return shown && !fileMenu.matches(':popover-open');
        });
        await check('back', () => {
            const warning = backButton.matches('.closes-tab');
            history.replaceState({hasPreviousFolder:true},'');
            updateBackButton();
            return warning && !backButton.matches('.closes-tab');
        });
        await check('folder', () => {
            row('docs').querySelector('a').click();
            return directory === 'docs' && crumbs.querySelectorAll('a').length === 2 &&
                location.search.includes('folder=docs') && versions.has('z.js');
        });
        reset();
        await check('create', async () => {
            for (const kind of ['file','folder']) {
                document.querySelector('[data-create='+kind+']').click();
                entryName.value = 'fresh-'+kind;
                submitEntry.click();
                await wait();
                if (!versions.has(entryName.value || 'fresh-'+kind)) return false;
            }
            return calls.at(-1).get('file').name === '.gitkeep';
        });
        await check('upload', async () => {
            const sent = [];
            window.XMLHttpRequest = class {
                upload = {};
                open() {}
                send(body) {
                    sent.push(body.get('directory'));
                    this.status = 200;
                    this.response = {sha:'saved',receipt:'receipt'};
                    this.upload.onload();
                    this.onload();
                }
            };
            const nested = new File(['test'],'child.js');
            Object.defineProperty(nested,'webkitRelativePath',{value:'nested/child.js'});
            await startBatch({files:[new File(['text'],'test.txt'),nested]});
            return sent.join(',') === ',nested' && directories.get('nested').has('child.js') &&
                syncStatus.textContent.includes('2 file(s)');
        });
        await check('limits', async () => {
            let prompted = false;
            window.confirm = () => {prompted = true; return false;};
            await startBatch({files:[{name:'large',size:10485761},new File(['a'],'z.js')]});
            return prompted && syncStatus.textContent.includes('10 MiB');
        });
        reset();
        const queue = () => {
            jobs = ['one','two'].map(name => ({path:'queued/'+name,file:{size:10},sent:5}));
            render();
        };
        await check('progress', () => {
            queue();
            return pending.rows.length === 1 && pending.querySelector('progress').value === 50 &&
                pending.querySelector('output').textContent.includes('10 / 20');
        });
        await check('layout', () => {
            queue();
            const count = pending.querySelector('output');
            const width = count.style.width;
            jobs[0].sent = 10;
            refreshProgress();
            entries[1].fresh = true;
            renderFiles(true);
            return !!width && count.style.width === width && row('z.js').matches('.uploaded');
        });
        await check('leave', () => {
            queue();
            return !window.dispatchEvent(new Event('beforeunload',{cancelable:true}));
        });
        await check('cancel', () => {
            queue();
            const queued = jobs.slice();
            pending.querySelector('button').click();
            return queued.every(j => j.cancelled && j.removed);
        });
        reset();
        await check('rename', async () => {
            window.prompt = () => 'renamed.js';
            await runAction('rename', selections[1]);
            const sent = calls.some(body => body.get('new_name') === 'renamed.js');
            selectAll.click();
            return sent && action('z.js','rename').disabled && !action('z.js','download').disabled;
        });
        reset();
        await check('history', () => action('docs','history').disabled && !action('z.js','history').disabled);
        await check('delete', async () => {
            const messages = [];
            window.confirm = message => {messages.push(message); return false;};
            const before = calls.length;
            await runAction('delete',selections[1]);
            selectAll.click();
            await runAction('delete',selections[0]);
            return messages.length === 2 && messages[1].includes('contents') && calls.length === before;
        });
        reset();
        for (const [kind,name] of [['image','pic.png'],['pdf','book.pdf']]) {
            await check(kind, () => {
                const link = row(name).querySelector('a.edit-file');
                return link.target === '_blank' && new URL(link.href).searchParams.get('view') === name;
            });
        }
        const edit = byId('editor-text');
        const change = value => {
            edit.value = value;
            edit.dispatchEvent(new Event('input'));
        };
        const close = async () => {
            byId('editor-close').click();
            await wait();
        };
        for (const [name, probe] of Object.entries({
            editor: () => byId('file-editor').open && byId('editor-path').textContent.endsWith('/z.js') && !edit.readOnly,
            colors: () => byId('editor-lines').textContent.includes('2') && !!byId('editor-colors').querySelector('span') &&
                !supportsCodeColors('x'.repeat(250001),'js'),
            undo: () => {
                const original = edit.value;
                change('new');
                byId('editor-undo').click();
                const undone = edit.value === original;
                byId('editor-redo').click();
                return undone && edit.value === 'new';
            },
            save: async () => {
                const count = calls.length;
                change('save');
                await wait(1300);
                return calls.length > count && calls.at(-1).get('action') === 'upload';
            },
            eol: async () => {
                change('A\nB');
                await close();
                const bytes = await calls.at(-1).get('file').arrayBuffer();
                return new TextDecoder('utf-8',{ignoreBOM:true}).decode(bytes) === '\uFEFFA\r\nB';
            },
            close: async () => {
                change('unsaved');
                const warned = !window.dispatchEvent(new Event('beforeunload',{cancelable:true}));
                await close();
                return warned && !byId('file-editor').open && calls.at(-1).get('action') === 'upload';
            },
            markdown: async () => {
                change('# Draft');
                byId('editor-preview').click();
                await wait();
                return !byId('editor-tabs').hidden && byId('editor-rendered').querySelector('h1').textContent === 'Draft';
            }
        })) {
            await check(name, async () => {
                const path = name === 'markdown' ? 'a.md' : 'z.js';
                await openEditor(path,file(path,10));
                try { return await probe(); }
                finally { if (byId('file-editor').open) await close(); }
            });
        }
        const strip = byId('version-strip');
        const historyReady = async predicate => {
            const deadline = performance.now() + 750;
            while (!predicate()) {
                if (performance.now() >= deadline) throw new Error('History state did not settle');
                await wait(10);
            }
        };
        const currentReady = () => strip.children.length === 2 &&
            byId('version-status').textContent === 'new';
        for (const name of ['tabs','retry','revision','diff','restore']) {
            await check(name, async () => {
                failHistory = name === 'retry';
                const previousConfirm = window.confirm;
                openHistory('z.js',file('z.js',10));
                try {
                    if (failHistory) {
                        await historyReady(() => !byId('version-more').disabled &&
                            byId('version-more').textContent.includes('Retry') &&
                            byId('version-status').textContent.includes('Showing current file'));
                        failHistory = false;
                        byId('version-more').click();
                        await historyReady(currentReady);
                        return byId('version-more').hidden;
                    }
                    await historyReady(currentReady);
                    key(strip.lastElementChild,'ArrowLeft');
                    await historyReady(() => byId('version-status').textContent === 'old');
                    if (name === 'tabs') return strip.lastElementChild.textContent.includes('Current') &&
                        strip.firstElementChild.getAttribute('aria-selected') === 'true';
                    if (name === 'revision') return byId('version-text').readOnly && byId('version-text').value === 'let a = 1;';
                    if (name === 'diff') {
                        byId('version-changes').click();
                        await historyReady(() => byId('version-diff').querySelector('.diff-lines'));
                        const diff = byId('version-diff').textContent;
                        const comparison = calls.findLast(body => body.get('action') === 'diff');
                        return comparison?.get('current_ref') === 'new' && comparison.get('ref') === 'old' &&
                            ['same','removed','added'].every(line => diff.includes(line));
                    }
                    let confirmed = false;
                    window.confirm = () => confirmed = true;
                    byId('version-revert').click();
                    await historyReady(() => !byId('version-close').disabled && currentReady());
                    return confirmed && calls.some(b => b.get('action') === 'restore' && b.get('ref') === 'old');
                } finally {
                    failHistory = false;
                    window.confirm = previousConfirm;
                    byId('version-close').click();
                }
            });
        }
    } finally {
        giveResults();
    }
});
