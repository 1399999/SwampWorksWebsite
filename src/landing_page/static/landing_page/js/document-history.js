(() => {
    const form = document.getElementById('document-history');
    const buttons = form.getElementsByTagName('button');
    let timer;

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
    });
    document.addEventListener('keydown', event => {
        if (event.defaultPrevented || !event.ctrlKey || event.altKey || event.shiftKey ||
            event.metaKey || event.repeat || event.isComposing || event.target.isContentEditable ||
            event.target.closest('input, textarea, select, [role="textbox"]')) return;
        const key = event.key.toLowerCase();
        if (key !== 'z' && key !== 'y') return;
        refresh();
        const button = buttons[key === 'z' ? 0 : 1];
        if (button.disabled) return;
        event.preventDefault();
        button.click();
    });
})();
