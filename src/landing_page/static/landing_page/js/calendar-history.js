(() => {
    const form = document.getElementById('calendar-history');
    const buttons = form.querySelectorAll('button');
    let timer;

    function refresh() {
        clearTimeout(timer);
        const now = Date.now();
        let next = Infinity;
        for (const button of buttons) {
            const entry = Array.from(button.querySelectorAll('[data-expires]'))
                .find(item => Number(item.dataset.expires) * 1000 > now);
            button.disabled = !entry;
            if (entry) {
                button.formAction = entry.dataset.url;
                next = Math.min(next, Number(entry.dataset.expires) * 1000);
            }
        }
        if (Number.isFinite(next)) timer = setTimeout(refresh, next - now);
    }

    window.addEventListener('pageshow', event => {
        if (event.persisted) window.location.reload();
        else refresh();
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
