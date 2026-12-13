(() => {
    const form = document.getElementById('document-history');
    const buttons = form.getElementsByTagName('button');
    let timer;

    function highlightChange(marker) {
        const model = marker.split('-')[0];
        const target = document.querySelector(`[data-history-target="${CSS.escape(marker)}"]`)
            || document.querySelector(`[data-history-fallback="${CSS.escape(model)}"]`)
            || document.querySelector('[data-history-section]')
            || document.querySelector('main');
        if (!target) return;
        target.scrollIntoView({block: 'nearest', behavior: 'instant'});
        // Inset shadows also work on Bootstrap table cells with !important backgrounds.
        const surfaces = target.cells || [target];
        for (const surface of surfaces) {
            const shadow = getComputedStyle(surface).boxShadow;
            const original = shadow === 'none' ? '' : ', ' + shadow;
            surface.animate([
                {boxShadow: 'inset 0 0 0 100vmax #ffeb3b' + original},
                {boxShadow: 'inset 0 0 0 100vmax transparent' + original},
            ], 1000);
        }
        target.animate([{outline: '3px solid #ffda00'}, {outline: '3px solid transparent'}], 1000);
    }

    // A later redo may still be valid when the first one expires. Keep drafts intact.
    async function updateButtons() {
        try {
            const response = await fetch(location.href, {cache: 'no-store'});
            if (!response.ok || response.redirected) return;
            const page = new DOMParser().parseFromString(await response.text(), 'text/html');
            const updated = page.getElementById('document-history');
            if (updated) {
                form.replaceChildren(...updated.childNodes);
                refresh();
            }
        } catch {
            // Expired controls stay disabled when offline.
        }
    }

    function refresh() {
        clearTimeout(timer);
        const now = Date.now();
        let next = Infinity;
        for (const button of buttons) {
            const expiry = Number(button.dataset.expires) * 1000;
            if (expiry > now) {
                next = Math.min(next, expiry);
            } else {
                button.disabled = true;
                button.classList.replace('text-dark', 'text-secondary');
            }
        }
        if (Number.isFinite(next)) {
            timer = setTimeout(() => {
                refresh();
                updateButtons();
            }, next - now + 1000);
        }
    }

    window.addEventListener('pageshow', event => {
        refresh();
        if (event.persisted) updateButtons();
        else if (form.dataset.highlight) highlightChange(form.dataset.highlight);
    });
    document.addEventListener('keydown', event => {
        if (event.defaultPrevented || !event.ctrlKey || event.altKey ||
            event.metaKey || event.repeat || event.isComposing || event.target.isContentEditable ||
            event.target.closest('input, textarea, select, [role="textbox"]')) return;
        const key = event.key.toLowerCase();
        if (key !== 'z' && key !== 'y') return;
        refresh();
        const shortcut = (event.shiftKey ? 'Control+Shift+' : 'Control+') + key.toUpperCase();
        const button = form.querySelector(`[aria-keyshortcuts="${shortcut}"]`);
        if (!button || button.disabled) return;
        event.preventDefault();
        button.click();
    });
})();
