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

    function test(args) {
        if (!args.length) {
            print('Usage', 'path');
            print('  test       Show this help');
            print('  test -a    Run all ' + sections.length + ' sections');
            print('  test 1-9   Run one section by number (example: test 3)');
            numbered.forEach((section, index) => print('    ' + (index + 1) + '  ' + section.title));
            return;
        }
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
        if (event.isComposing || !['ArrowUp', 'ArrowDown'].includes(event.key)) return;
        event.preventDefault();
        if (position === commands.length) draft = input.value;
        const step = event.key === 'ArrowUp' ? -1 : 1;
        position = Math.max(0, Math.min(commands.length, position + step));
        input.value = commands[position] ?? draft;
        input.setSelectionRange(input.value.length, input.value.length);
    });

    form.addEventListener('submit', event => {
        event.preventDefault();
        const line = document.createElement('div');
        line.append(prompt.cloneNode(true), ' ', input.value);
        output.append(line);
        const command = input.value.trim();
        if (command) commands.push(input.value);
        position = commands.length;
        draft = '';
        input.value = '';
        const [name, ...args] = command.split(/\s+/);
        if (name === 'test') test(args);
        else if (name) print(name + ': command not found', 'error');
        if (!form.hidden) {
            input.focus();
            form.scrollIntoView({block:'nearest'});
        }
    });
})();
