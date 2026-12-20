(() => {
    const panel = document.getElementById('testing');
    const form = panel.querySelector('form');
    const status = form.querySelector('[role=status]');
    const buttons = panel.querySelectorAll('[data-check]');
    let timer;

    function display(reports) {
        clearTimeout(timer);
        const now = Date.now();
        let next = Infinity;
        let latest = 0;
        for (const group of panel.querySelectorAll('[data-section]')) {
            const report = reports[group.dataset.section];
            if (!report) continue;
            const stamp = new Date(report.finished);
            latest = Math.max(latest, stamp.getTime());
            report.deadline ??= now + report.remaining;
            const active = report.deadline > now;
            const missing = active && Object.values(report.results).includes(null);
            group.querySelector('small').textContent = 'Last tested ' + stamp.toLocaleString() +
                (missing ? ' · Browser checks unavailable' : '');
            if (active) next = Math.min(next, report.deadline);
            for (const row of group.querySelectorAll('li')) {
                const icon = row.firstElementChild;
                const result = active ? report.results[row.lastElementChild.textContent] : undefined;
                icon.title = result === null ? 'Headless browser unavailable' : '';
                row.style.backgroundColor = result === false ? '#ffe5e5' : '';
                icon.classList.toggle('text-success', result === true);
                icon.classList.toggle('text-danger', result === false);
                icon.textContent = result === true ? '✓' : result === false ? '✗' : '•';
                icon.setAttribute('aria-label', result === true ? 'Passed' : result === false ? 'Failed' : icon.title || 'Untested');
            }
        }
        panel.querySelector('#last-test').textContent = latest ?
            'Last test ' + new Date(latest).toLocaleString() : 'No tests run yet';
        if (Number.isFinite(next)) timer = setTimeout(() => display(reports), next - now);
    }

    display(JSON.parse(document.getElementById('testing-reports').textContent));
    for (const button of buttons) {
        button.addEventListener('click', async () => {
            buttons.forEach(item => item.disabled = true);
            status.textContent = 'Running tests…';
            const body = new FormData(form);
            body.set('section', button.dataset.check);
            try {
                const response = await fetch(form.action, {method: 'POST', body});
                const data = await response.json();
                if (!response.ok) {
                    status.textContent = data.error;
                    return;
                }
                display(data);
                const results = button.dataset.check === 'all' ? Object.values(data) : [data[button.dataset.check]];
                const values = results.flatMap(report => Object.values(report.results));
                const failures = values.filter(v => v === false).length;
                const missing = values.filter(v => v === null).length;
                status.textContent = failures || missing ? failures + ' failed' : 'All selected checks passed';
                if (missing) status.textContent += '. Headless browser unavailable for ' + missing + ' checks.';
            } catch {
                status.textContent = 'Could not load test results. Please try again.';
            } finally {
                buttons.forEach(item => item.disabled = false);
            }
        });
    }
})();
