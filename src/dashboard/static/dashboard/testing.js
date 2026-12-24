(() => {
    const panel = document.getElementById('testing');
    const footer = document.getElementById('test-progress');
    const status = panel?.querySelector('[role=status]');
    const buttons = panel?.querySelectorAll('[data-check]') || [];
    const cancelButton = footer.querySelector('button');
    const progress = footer.querySelector('[role=progressbar]');
    const label = footer.querySelector('[role=status]');
    const storageKey = 'debugging-run-' + footer.dataset.user;
    let animation;
    let timer;
    let saved = panel ? JSON.parse(document.getElementById('testing-reports').textContent) : {};
    let activeRun;

    function display(reports) {
        if (!panel) return;
        clearTimeout(timer);
        const now = Date.now();
        let next = Infinity;
        let latest = 0;
        for (const group of panel.querySelectorAll('[data-section]')) {
            const report = reports[group.dataset.section];
            const live = activeRun?.results[group.dataset.section];
            if (!report) {
                for (const row of group.querySelectorAll('li')) {
                    paint(row, live?.[row.lastElementChild.textContent]);
                }
                continue;
            }
            const stamp = new Date(report.finished);
            latest = Math.max(latest, stamp.getTime());
            report.deadline ??= now + report.remaining;
            const active = report.deadline > now;
            const warning = group.querySelector('[data-history-warning]');
            if (warning) warning.hidden = !!live || !active || !Object.values(report.results).includes(false);
            const missing = active && Object.values(report.results).includes(null);
            group.querySelector('small').textContent = 'Last tested ' + stamp.toLocaleString() +
                (missing ? ' · Browser checks unavailable' : '');
            if (active) next = Math.min(next, report.deadline);
            for (const row of group.querySelectorAll('li')) {
                const label = row.lastElementChild.textContent;
                paint(row, live ? live[label] : active ? report.results[label] : undefined);
            }
        }
        panel.querySelector('#last-test').textContent = latest ?
            'Last test ' + new Date(latest).toLocaleString() : 'No tests run yet';
        if (Number.isFinite(next)) timer = setTimeout(() => display(reports), next - now);
    }

    function paint(row, result) {
        const icon = row.firstElementChild;
        icon.title = result === null ? 'Headless browser unavailable' : '';
        row.style.backgroundColor = result === false ? '#ffe5e5' : '';
        icon.classList.toggle('text-success', result === true);
        icon.classList.toggle('text-danger', result === false);
        icon.textContent = result === true ? '✓' : result === false ? '✗' : '•';
        icon.setAttribute('aria-label', result === true ? 'Passed' : result === false ? 'Failed' : icon.title || 'Untested');
    }

    display(saved);
    const dialog = panel?.querySelector('#test-confirmation');
    const modal = dialog && bootstrap.Modal.getOrCreateInstance(dialog);
    let selected;
    dialog?.addEventListener('hidden.bs.modal', () => selected?.focus());

    for (const button of buttons) {
        button.addEventListener('click', () => {
            if (activeRun) {
                if (activeRun.section === button.dataset.check) cancel();
                return;
            }
            selected = button;
            panel.querySelector('#test-title').textContent = button.dataset.check === 'all'
                ? 'Run all tests?' : 'Test ' + button.closest('[data-section]').querySelector('h3').textContent + '?';
            modal.show();
        });
    }

    function request(run, action) {
        const body = new FormData();
        body.set('csrfmiddlewaretoken', footer.querySelector('[name=csrfmiddlewaretoken]').value);
        body.set('action', action);
        body.set('section', run.section);
        body.set('run_id', run.id);
        if (run.consoleOnly) body.set('console_only', '1');
        return fetch(footer.dataset.url, {method:'POST', body, keepalive:action === 'launch'});
    }

    function updateProgress(run, count) {
        progress.setAttribute('aria-valuemax', run.total);
        progress.setAttribute('aria-valuenow', count);
        progress.firstElementChild.style.width = (100 * count / run.total) + '%';
        if (!run.cancelling) {
            label.textContent = count + ' of ' + run.total + ' completed · ' + (run.total - count) + ' left';
        }
    }

    const controls = 'a[href], button, input:not([type=hidden]), textarea, select, [contenteditable], [role=button], [data-test-locked]';
    const lockedControls = new Map();

    function allowed(control) {
        if (control === cancelButton || control === activeRun?.button) return true;
        if (control.matches('.navbar-toggler, [data-bs-dismiss="modal"]')) return true;
        if (!control.matches('a[href]') || control.matches('[data-test-action], [download], .edit-file, [data-bs-toggle="modal"]')) return false;
        return control.origin === location.origin && control.getAttribute('href') !== '#';
    }

    function lockControl(control) {
        if (!lockedControls.has(control)) {
            if (allowed(control)) return;
            const state = {};
            for (const attr of ['disabled', 'aria-disabled', 'href', 'tabindex', 'contenteditable']) {
                state[attr] = control.getAttribute(attr);
            }
            lockedControls.set(control, state);
            control.dataset.testLocked = '';
            control.setAttribute('aria-disabled', 'true');
            control.setAttribute('tabindex', '-1');
            if (control.hasAttribute('contenteditable')) control.contentEditable = 'false';
            if (control === document.activeElement) control.blur();
        }
        if ('disabled' in control && !control.disabled) control.disabled = true;
        if (control.hasAttribute('href')) control.removeAttribute('href');
    }

    // File lists, calendar pages and history buttons can update during a run.
    const additions = new MutationObserver(changes => {
        if (!activeRun) return;
        for (const change of changes) {
            if (change.type === 'attributes') {
                const control = change.target;
                const state = lockedControls.get(control);
                if (state && change.attributeName === 'disabled' && !control.disabled) {
                    state.disabled = null;
                }
                if (state && change.attributeName === 'href' && control.hasAttribute('href')) {
                    state.href = control.getAttribute('href');
                }
                if (control.matches(controls)) lockControl(control);
                continue;
            }
            for (const node of change.addedNodes) {
                if (!(node instanceof Element)) continue;
                if (node.matches(controls)) lockControl(node);
                node.querySelectorAll(controls).forEach(lockControl);
            }
        }
    });

    function blockAction(event) {
        if (!activeRun) return;
        if (event.type === 'contextmenu') {
            // Leave the browser's own navigation menu available.
            event.stopImmediatePropagation();
            return;
        }
        if (event.type === 'keydown') {
            if (!(event.ctrlKey || event.metaKey) || !['z', 'y'].includes(event.key.toLowerCase())) return;
        } else if (event.type === 'click' || event.type === 'auxclick') {
            const control = event.target.closest(controls);
            if (!control || (!lockedControls.has(control) && allowed(control))) return;
        }
        event.preventDefault();
        event.stopImmediatePropagation();
    }

    function setNavigationOnly(locked) {
        for (const type of ['submit', 'click', 'auxclick', 'drop', 'change', 'beforeinput', 'keydown', 'contextmenu']) {
            if (locked) window.addEventListener(type, blockAction, true);
            else window.removeEventListener(type, blockAction, true);
        }
        if (locked) {
            document.querySelectorAll(controls).forEach(lockControl);
            additions.observe(document.body, {
                subtree:true, childList:true, attributeFilter:['href', 'disabled']
            });
        } else {
            additions.disconnect();
            for (const [control, state] of lockedControls) {
                for (const [name, value] of Object.entries(state)) {
                    if (value === null) control.removeAttribute(name);
                    else control.setAttribute(name, value);
                }
                delete control.dataset.testLocked;
            }
            lockedControls.clear();
        }
    }

    function begin(info) {
        const run = activeRun = {...info, results:{}};
        animation?.cancel();
        footer.hidden = !!run.consoleOnly;
        cancelButton.hidden = cancelButton.disabled = false;
        if (status && !run.consoleOnly) status.textContent = 'Running tests…';
        for (const button of buttons) {
            button.disabled = button.dataset.check !== run.section;
            if (button.disabled || run.consoleOnly) continue;
            const original = button.cloneNode(true);
            run.restore = () => {
                button.textContent = original.textContent;
                button.className = original.className;
                if (original.hasAttribute('aria-label')) button.setAttribute('aria-label', original.getAttribute('aria-label'));
                else button.removeAttribute('aria-label');
            };
            run.button = button;
            button.classList.remove('btn-primary', 'btn-outline-primary');
            button.classList.add('btn-danger');
            button.textContent = 'Cancel';
            button.setAttribute('aria-label', 'Cancel tests');
        }
        for (const group of panel?.querySelectorAll('[data-section]') || []) {
            if (run.section === 'all' || run.section === group.dataset.section) run.results[group.dataset.section] = {};
        }
        setNavigationOnly(true);
        if (!run.consoleOnly) display(saved);
        updateProgress(run, info.count || 0);
        footer.dispatchEvent(new CustomEvent('checks-start', {detail:info}));
        return run;
    }

    function applyPartial(run, partial) {
        for (const [key, results] of Object.entries(partial)) {
            const previous = run.results[key] ??= {};
            for (const [name, value] of Object.entries(results)) {
                if (previous[name] === value) continue;
                previous[name] = value;
                footer.dispatchEvent(new CustomEvent('check-result', {detail:{key, name, value}}));
            }
            if (run.consoleOnly) continue;
            const group = panel?.querySelector('[data-section="' + key + '"]');
            for (const row of group?.querySelectorAll('li') || []) {
                const name = row.lastElementChild.textContent;
                if (Object.hasOwn(results, name)) paint(row, results[name]);
            }
        }
        const count = Object.values(run.results).reduce((n, results) => n + Object.keys(results).length, 0);
        updateProgress(run, count);
    }

    function finish(run, data) {
        if (run !== activeRun) return;
        activeRun = null;
        setNavigationOnly(false);
        run.restore?.();
        buttons.forEach(button => button.disabled = false);
        cancelButton.hidden = true;
        const stored = current();
        if (stored?.id === run.id) localStorage.removeItem(storageKey);
        let color;
        if (data.reports) {
            saved = data.reports;
            // Some checks, including unavailable browser tests, only appear at completion.
            const final = {};
            for (const [key, report] of Object.entries(saved)) {
                if (run.section === 'all' || key === run.section) final[key] = report.results;
            }
            applyPartial(run, final);
            const selectedReports = run.section === 'all' ? Object.values(saved) : [saved[run.section]];
            const values = selectedReports.flatMap(report => Object.values(report.results));
            const passed = values.filter(v => v === true).length;
            const missing = values.filter(v => v === null).length;
            const failed = values.length - missing - passed;
            run.cancelling = false;
            updateProgress(run, run.total);
            label.textContent = passed + ' of ' + run.total + ' passed' +
                (failed ? ' · ' + failed + ' failed' : '') + (missing ? ' · ' + missing + ' unavailable' : '');
            color = passed === run.total ? '#a3e6b7' : passed ? '#ffe28a' : '#ffabab';
        } else {
            label.textContent = data.cancelled ? 'Tests cancelled. Previous results kept.' : data.error;
            color = data.cancelled ? 'var(--bs-secondary-bg)' : '#ffabab';
        }
        if (status && !run.consoleOnly) status.textContent = label.textContent;
        if (!run.consoleOnly) display(saved);
        footer.dispatchEvent(new CustomEvent('checks-end', {detail:label.textContent}));
        if (run.consoleOnly) return;
        animation = footer.animate([
            {backgroundColor:getComputedStyle(footer).backgroundColor, opacity:1},
            {backgroundColor:color, opacity:1, offset:0.5},
            {backgroundColor:color, opacity:0}
        ], {duration:2000, easing:'linear'});
        animation.onfinish = () => { if (!activeRun) footer.hidden = true; };
    }

    async function cancel() {
        const run = activeRun;
        if (!run || run.cancelling) return;
        run.cancelling = cancelButton.disabled = true;
        if (run.button) run.button.disabled = true;
        label.textContent = 'Cancelling tests…';
        try {
            for (let attempt = 0; attempt < 4 && activeRun === run; attempt++) {
                const response = await request(run, 'cancel');
                if (response.ok && (await response.json()).cancelling) return;
                if (response.status !== 409) break;
                await new Promise(resolve => setTimeout(resolve, 200));
            }
        } catch {
            // The result stream still reports whether cancellation succeeded.
        }
        if (activeRun === run) {
            run.cancelling = cancelButton.disabled = false;
            if (run.button) run.button.disabled = false;
            label.textContent = 'Could not confirm cancellation. Try again.';
        }
    }
    cancelButton.addEventListener('click', cancel);

    function current() {
        let info;
        try {
            info = JSON.parse(localStorage.getItem(storageKey));
        } catch {
            return null;
        }
        return info && Date.now() - info.started < 120000 ? info : null;
    }

    async function follow(run) {
        while (run === activeRun) {
            try {
                const response = await request(run, 'progress');
                if (response.ok) {
                    const data = await response.json();
                    if (run !== activeRun) return;
                    if (data.reports || data.cancelled || data.error) return finish(run, data);
                    applyPartial(run, data.partial);
                } else if (response.status === 403 || (response.status === 404 && Date.now() - run.started > 5000)) {
                    break;
                }
            } catch {
                // Retry after a transient network interruption.
            }
            if (Date.now() - run.started > 120000) break;
            await new Promise(resolve => setTimeout(resolve, 250));
        }
        finish(run, {error:'Could not reconnect to the test run.'});
    }

    async function launch(run) {
        try {
            const response = await request(run, 'launch');
            if (!response.ok) return finish(run, await response.json());
            const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
            let buffer = '';
            while (run === activeRun) {
                const {done, value} = await reader.read();
                if (done) break;
                buffer += value;
                const lines = buffer.split('\n');
                buffer = lines.pop();
                for (const line of lines) {
                    if (activeRun !== run) return;
                    const event = JSON.parse(line);
                    if (!event.section) return finish(run, event);
                    applyPartial(run, {[event.section]:event.results});
                }
            }
        } catch {
            // The worker continues even if navigation interrupts the stream.
        }
        if (run === activeRun) follow(run);
    }

    panel?.querySelector('#confirm-tests').addEventListener('click', () => {
        if (activeRun || !selected) return;
        const section = selected.dataset.check;
        const total = (section === 'all' ? panel : selected.closest('[data-section]')).querySelectorAll('li').length;
        modal.hide();
        start(section, total);
    });

    footer.startChecks = start;
    footer.cancelChecks = cancel;

    function start(section, total, consoleOnly = false) {
        if (activeRun) throw new Error('Tests are already running.');
        const id = Array.from(crypto.getRandomValues(new Uint8Array(16)),
            byte => byte.toString(16).padStart(2, '0')).join('');
        const info = {section, id, total, consoleOnly, started:Date.now()};
        try {
            localStorage.setItem(storageKey, JSON.stringify(info));
        } catch {
            // Storage is optional. The server also tracks active runs.
        }
        launch(begin(info));
    }

    function resume() {
        const info = current();
        if (info && !activeRun) follow(begin(info));
    }
    window.addEventListener('storage', event => {
        if (event.key === storageKey && event.newValue) resume();
    });
    window.addEventListener('pageshow', event => {
        if (event.persisted && activeRun) follow(activeRun);
        else resume();
    });
    const initial = JSON.parse(document.getElementById('active-test').textContent);
    if (initial) follow(begin(initial));
    else resume();
})();
