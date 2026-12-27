function setupFileEditor({repo, maxFileBytes, read, save, refresh, preview, inlineUrl}) {
    const dialog = document.getElementById('file-editor');
    const control = name => document.getElementById('editor-' + name);
    const text = control('text');
    const paint = setupCodeDisplay(text);
    const status = control('status');
    const undo = control('undo');
    const redo = control('redo');
    const close = control('close');
    const discard = control('discard');
    const tabs = control('tabs');
    const editTab = control('edit');
    const previewTab = control('preview');
    const sourcePanel = control('source');
    const rendered = control('rendered');
    let session;

    function selectPreview(show) {
        sourcePanel.hidden = show;
        rendered.hidden = !show;
        editTab.setAttribute('aria-selected', String(!show));
        previewTab.setAttribute('aria-selected', String(show));
        editTab.tabIndex = show ? -1 : 0;
        previewTab.tabIndex = show ? 0 : -1;
        controls();
    }

    editTab.onclick = () => {
        selectPreview(false);
        text.focus();
    };
    previewTab.onclick = async () => {
        const s = session;
        if (!s?.ready || close.disabled) return;
        const version = ++s.previewVersion;
        selectPreview(true);
        rendered.textContent = 'Rendering Markdown…';
        try {
            const result = await preview(text.value);
            if (session !== s || version !== s.previewVersion || rendered.hidden) return;
            // The server renders Markdown with raw HTML disabled. Resolve repository
            // assets before mounting the fragment so they use authenticated URLs.
            const template = document.createElement('template');
            template.innerHTML = result.html;
            const base = 'https://repository.invalid/' + s.path.split('/').map(encodeURIComponent).join('/');
            for (const node of template.content.querySelectorAll('img, a')) {
                const attr = node.tagName === 'IMG' ? 'src' : 'href';
                const raw = node.getAttribute(attr);
                node.removeAttribute(attr);
                if (!raw) continue;
                try {
                    const url = new URL(raw, base);
                    if (url.origin === 'https://repository.invalid') {
                        const local = inlineUrl(decodeURIComponent(url.pathname.slice(1)));
                        if (local) node.setAttribute(attr, local);
                    } else if (['https:', 'http:', 'mailto:'].includes(url.protocol)) {
                        node.setAttribute(attr, url.href);
                    }
                } catch { continue; }
                node.referrerPolicy = 'no-referrer';
                if (attr === 'href') {
                    node.target = '_blank';
                    node.rel = 'noopener noreferrer';
                }
            }
            rendered.replaceChildren(template.content);
            rendered.scrollTop = 0;
        } catch (error) {
            if (session === s && version === s.previewVersion) rendered.textContent = error.message;
        }
    };
    tabs.addEventListener('keydown', event => {
        if (!['ArrowLeft', 'ArrowRight'].includes(event.key)) return;
        event.preventDefault();
        const next = rendered.hidden ? previewTab : editTab;
        next.click();
        next.focus();
    });

    function message(value, error = false) {
        status.textContent = value;
        status.classList.toggle('text-danger', error);
        discard.hidden = !error || !session?.ready;
    }

    function controls() {
        undo.disabled = text.readOnly || sourcePanel.hidden || !session.past.length;
        redo.disabled = text.readOnly || sourcePanel.hidden || !session.future.length;
    }

    function dirty() {
        return session?.ready && session.value !== session.saved;
    }

    // Serialize writes so each commit uses the SHA returned by the previous one.
    async function flush() {
        const s = session;
        clearTimeout(s.timer);
        if (s.writing) return s.writing;
        s.writing = (async () => {
            while (dirty()) {
                const snapshot = s.value;
                const content = s.bom + snapshot.replace(/\n/g, s.eol);
                const file = new File([content], s.entry.name, {type: 'text/plain'});
                if (file.size > maxFileBytes) throw new Error('File exceeds 10 MiB.');
                message('Saving to GitHub…');
                const result = await save(s.path, file, s.sha);
                if (!result.sha) throw new Error('GitHub did not confirm the save.');
                s.sha = result.sha;
                s.saved = snapshot;
                Object.assign(s.entry, {sha: result.sha, size: file.size, date_added: result.date_added});
                s.changed = true;
            }
            message('Saved to GitHub');
            return true;
        })().catch(error => {
            clearTimeout(s.timer);
            message('Save failed. ' + error.message + ' Click × to retry.', true);
            return false;
        }).finally(() => { s.writing = null; });
        return s.writing;
    }

    function schedule() {
        paint();
        clearTimeout(session.timer);
        controls();
        if (session.writing) return;
        if (!dirty()) return message('Saved to GitHub');
        message('Unsaved changes');
        session.timer = setTimeout(flush, 1200);
    }

    // Keep only changed ranges. Autosaving does not reset local edit history.
    text.addEventListener('input', () => {
        if (text.readOnly || text.value === session.value) return;
        const before = session.value;
        const after = text.value;
        let start = 0;
        while (start < before.length && before[start] === after[start]) start++;
        let a = before.length, b = after.length;
        while (a > start && b > start && before[a - 1] === after[b - 1]) { a--; b--; }
        session.past.push({start, removed: before.slice(start, a), inserted: after.slice(start, b)});
        session.future.length = 0;
        session.value = after;
        schedule();
    });

    function step(forward) {
        if (text.readOnly || sourcePanel.hidden) return;
        const change = (forward ? session.future : session.past).pop();
        if (!change) return;
        const {start, removed, inserted} = change;
        text.setRangeText(forward ? inserted : removed, start,
            start + (forward ? removed : inserted).length, 'end');
        (forward ? session.past : session.future).push(change);
        session.value = text.value;
        text.focus();
        schedule();
    }

    undo.onclick = () => step(false);
    redo.onclick = () => step(true);
    text.addEventListener('beforeinput', event => {
        if (event.inputType === 'historyUndo' || event.inputType === 'historyRedo') {
            event.preventDefault();
            step(event.inputType === 'historyRedo');
        }
    });
    dialog.addEventListener('keydown', event => {
        if (!(event.ctrlKey || event.metaKey) || event.altKey || event.isComposing) return;
        const key = event.key.toLowerCase();
        if (!['z', 'y', 's'].includes(key)) return;
        event.preventDefault();
        if (text.readOnly) return;
        if (key === 's') flush();
        else step(key === 'y' || event.shiftKey);
    });

    function finish() {
        const s = session;
        clearTimeout(s.timer);
        selectPreview(false);
        tabs.hidden = true;
        rendered.replaceChildren();
        session = null;
        text.value = '';
        paint('');
        text.readOnly = true;
        undo.disabled = redo.disabled = true;
        dialog.close();
        if (s.changed) refresh();
    }

    async function saveAndClose() {
        if (close.disabled || !session) return;
        if (!session.ready) return finish();
        close.disabled = text.readOnly = true;
        controls();
        const ok = await flush();
        close.disabled = false;
        if (ok) return finish();
        text.readOnly = false;
        selectPreview(false);
        text.focus();
    }
    close.onclick = saveAndClose;
    dialog.addEventListener('cancel', event => {
        event.preventDefault();
        saveAndClose();
    });
    discard.onclick = () => {
        if (!session.writing && confirm('Discard unsaved changes and close the editor?')) finish();
    };
    window.addEventListener('beforeunload', event => {
        if (dirty() || session?.writing) {
            event.preventDefault();
            event.returnValue = true;
        }
    });

    return async function openEditor(path, entry) {
        if (session) return;
        const s = {path, entry, past: [], future: [], previewVersion: 0};
        session = s;
        control('path').textContent = repo + '/' + path;
        message('Loading from GitHub…');
        dialog.showModal();
        try {
            const result = await read(path);
            if (session !== s) return;
            s.sha = result.sha;
            s.bom = result.text.startsWith('\uFEFF') ? '\uFEFF' : '';
            s.eol = result.text.match(/\r\n|\r|\n/)?.[0] || '\n';
            text.value = result.text.slice(s.bom.length);
            text.scrollTop = text.scrollLeft = 0;
            paint(entry.name);
            s.value = s.saved = text.value;
            s.ready = true;
            tabs.hidden = !/\.(md|markdown)$/i.test(entry.name);
            text.readOnly = false;
            text.focus();
            controls();
            message('Autosave on');
        } catch (error) {
            if (session === s) message(error.message, true);
        }
    };
}
function setupCodeDisplay(text, lines = document.getElementById('editor-lines'),
                          colors = document.getElementById('editor-colors')) {
    const lineHeight = parseFloat(getComputedStyle(text).lineHeight);
    let count = 1;
    let first = -1;
    let last = -1;
    let extension = '';

    // Only draw the visible part of the gutter, even for very large files.
    function syncScroll() {
        const start = Math.max(0, Math.floor(text.scrollTop / lineHeight) - 1);
        const end = Math.min(count, start + Math.ceil(text.clientHeight / lineHeight) + 2);
        if (start !== first || end !== last) {
            first = start;
            last = end;
            lines.textContent = Array.from({length: end - start}, (_, i) => start + i + 1).join('\n');
        }
        lines.style.height = text.clientHeight + 'px';
        lines.scrollTop = text.scrollTop - start * lineHeight;
        colors.style.width = text.clientWidth + 'px';
        colors.style.height = text.clientHeight + 'px';
        colors.scrollTop = text.scrollTop;
        colors.scrollLeft = text.scrollLeft;
    }

    function paint(filename) {
        if (filename !== undefined) extension = filename.split('.').pop().toLowerCase();
        const source = text.value;
        count = 1;
        for (let i = 0; i < source.length; i++) if (source.charCodeAt(i) === 10) count++;
        lines.style.width = 'calc(' + Math.max(2, String(count).length) + 'ch + 26px)';
        const colored = supportsCodeColors(source, extension);
        if (colored) {
            const fragment = document.createDocumentFragment();
            colorCode(source, extension, (value, kind) => fragment.append(codeToken(value, kind)));
            fragment.append('\n');
            colors.replaceChildren(fragment);
        }
        else colors.replaceChildren();
        text.classList.toggle('colored', colored);
        syncScroll();
    }
    text.addEventListener('scroll', syncScroll);
    new ResizeObserver(syncScroll).observe(text);
    return paint;
}

function supportsCodeColors(source, extension) {
    return source.length > 0 && source.length <= 250000 &&
        /^(js|mjs|cjs|jsx|ts|tsx|pyw?|cs|c|cpp|cc|h|hpp|java|kt|go|rs|swift|php|rb|sh|bash|ps1|jsonc?|ya?ml|toml|sql|s?css|less|html?|xml|svg|vue|svelte|r|pl|ini|dockerfile)$/.test(extension);
}

function codeToken(value, kind) {
    if (!kind) return value;
    const span = document.createElement('span');
    span.className = kind;
    span.textContent = value;
    return span;
}

function colorCode(source, extension, emit) {
    const keywords = new Set(('abstract as async await break case catch class const continue def default ' +
        'delegate delete do elif else enum except export extends finally for foreach from function if implements ' +
        'import in instanceof interface internal is lambda let namespace new not of or and override pass private ' +
        'protected public raise readonly return static struct switch throw try typeof using var while with yield ' +
        'auto extern final fn func go include match mod mut package pub require self super this trait use virtual ' +
        'select insert update where join group order by into values create table end then fi done').split(' '));
    const types = new Set('bool boolean byte char decimal double float int long object short string uint void'.split(' '));
    const markup = /^(html?|xml|svg|vue|svelte|jsx|tsx)$/.test(extension);
    const hash = /^(pyw?|rb|sh|bash|ps1|ya?ml|toml|r|pl|php|ini|dockerfile)$/.test(extension);
    const sql = extension === 'sql';
    const style = /^(s?css|less)$/.test(extension);
    const comment = sql ? /--[^\n]*|\/\*[\s\S]*?(?:\*\/|$)/ :
        hash ? /#[^\n]*/ : /\/\/[^\n]*|\/\*[\s\S]*?(?:\*\/|$)/;
    const rules = [
        ['comment', markup && /<!--[\s\S]*?(?:-->|$)/],
        ['comment', comment],
        ['string', hash && /"""[\s\S]*?(?:"""|$)|'''[\s\S]*?(?:'''|$)/],
        ['string', /"(?:\\[\s\S]|[^"\\\n])*(?:"|$)|'(?:\\[\s\S]|[^'\\\n])*(?:'|$)|`(?:\\[\s\S]|[^`\\])*(?:`|$)/],
        ['tag', markup && /<\/?[\w:-]+/],
        ['literal', style && /#[\da-fA-F]{3,8}\b/],
        ['literal', /\b(?:true|false|null|None|True|False|undefined|NaN|0[xX][\da-fA-F]+|\d+(?:\.\d+)?)\b/],
        ['word', style ? /[a-zA-Z_$][\w$-]*/ : /[a-zA-Z_$][\w$]*/]
    ].filter(([, rule]) => rule);
    const tokens = new RegExp(rules.map(([, rule]) => '(' + rule.source + ')').join('|'), 'g');
    let offset = 0;
    for (const match of source.matchAll(tokens)) {
        const value = match[0];
        let kind = rules[match.slice(1).findIndex(part => part !== undefined)][0];
        if (kind === 'word') {
            if (keywords.has(sql ? value.toLowerCase() : value)) kind = 'keyword';
            else if (types.has(value) || /^[A-Z]/.test(value)) kind = 'type';
            else if (source[match.index + value.length] === '(') kind = 'function';
            else if (style && source[match.index + value.length] === ':') kind = 'literal';
            else continue;
        }
        emit(source.slice(offset, match.index));
        emit(value, kind);
        offset = match.index + value.length;
    }
    emit(source.slice(offset));
}
