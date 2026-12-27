const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const template = fs.readFileSync(require.resolve('./templates/dashboard/console.html'), 'utf8');
const source = [...template.matchAll(/static 'dashboard\/(console[\w-]*\.js)'/g)]
    .map(([, file]) => fs.readFileSync(require.resolve('./static/dashboard/' + file), 'utf8')).join('\n');

function consolePage(script) {
    class Element {
        dataset = {};
        value = '';
        children = [];
        nodes = {};
        querySelector(key) { return this.nodes[key] ??= new Element(); }
        append(...items) { this.children.push(...items); }
        cloneNode() { return new Element(); }
        addEventListener(type, handler) { this[type] = handler; }
        focus() {}
        scrollIntoView() {}
        click() {
            if (script === null) return this.oncancel();
            this.files = [Object.assign(new Blob([script]), {name:'local.sh'})];
            this.onchange();
        }
    }
    const document = new Element();
    const get = id => document.querySelector(id);
    document.getElementById = get;
    document.createElement = () => new Element();
    document.documentElement = {scrollHeight:10};
    get('console-sections').textContent = '[{"key":"one","title":"First","count":1}]';
    get('console-tables').textContent = JSON.stringify({roots:['meeting', 'users', 'history', 'ideas'], lists:['projects']});
    get('console-commands').textContent = JSON.stringify(require('./console_commands.json'));
    get('git-usage').textContent = '{}';
    get('console-projects').textContent = JSON.stringify([{
        id:1, name:'Boat Club', files:{about:script}, team:[], images:[], linked:true,
    }]);
    get('main').dataset.source = '/source/0/';
    const form = get('command-line');
    form.querySelector('.prompt').querySelector('.path').textContent = '~';
    const footer = get('test-progress');
    const fetch = async (url, {body}) => {
        assert.equal(url, '/source/1/');
        if (!body.get('path')) return Response.json({entries:[{path:'check list.sh'}]});
        assert.equal(body.get('path'), 'check list.sh');
        return new Response(new Blob([script], {type:'application/octet-stream'}));
    };
    const window = {scrollTo(){}, getSelection:() => ({isCollapsed:true})};
    vm.runInNewContext(source, {document, window, Blob, FormData, TextDecoder, fetch, setTimeout});
    return {
        footer, document,
        async submit(command) {
            get('command').value = command;
            await form.submit({preventDefault(){}});
            return get('history').children.map(item => item.textContent).filter(Boolean);
        },
    };
}

test('local script keeps directory state, ignores comments and waits for tests', async () => {
    const page = consolePage('#!/bin/bash\r\n# info\r\ncd "Boat Club" # comment\r\n\ntest 1\npwd');
    page.footer.startChecks = (section, total) => {
        page.footer['checks-start']({detail:{section, total}});
        setTimeout(() => page.footer['checks-end']({detail:'Finished'}), 10);
    };
    const lines = await page.submit('run');
    assert.deepEqual(lines.slice(-3), ['Finished', '$ pwd', '~/Boat Club']);
});

test('both file flags read a quoted source path', async () => {
    for (const option of ['-f','--file']) {
        const page = consolePage('cd "Boat Club/src"\npwd');
        const lines = await page.submit('run ' + option + ' "Boat Club/src/check list.sh"');
        assert.equal(lines.at(-1), '~/Boat Club/src');
    }
});

test('picker cancellation, missing paths, parse errors and runtime errors', async () => {
    assert.deepEqual(await consolePage(null).submit('run'), []);
    assert.match((await consolePage('').submit('run -f')).at(-1), /Usage/);
    for (const command of ['cd missing', 'cd "missing', 'run', 'unknown']) {
        const result = await consolePage('# comment\n' + command + '\npwd').submit('run');
        assert.match(result.at(-1), /local.sh:2:/);
        assert.ok(!result.includes('$ pwd'));
    }
});

test('Ctrl+C stops the remaining commands', async () => {
    const page = consolePage('test 1\npwd');
    page.footer.startChecks = () => {
        page.footer['checks-start']({detail:{section:'one',total:1}});
        page.document.keydown({key:'c',ctrlKey:true,preventDefault(){}});
    };
    page.footer.cancelChecks = () => page.footer['checks-end']({detail:'Cancelled'});
    const lines = await page.submit('run');
    assert.equal(lines.at(-1), 'Script cancelled.');
    assert.ok(!lines.includes('$ pwd'));
});

test('catalog supplies help for every command form and Tab completion', async () => {
    const page = consolePage('');
    for (const group of Object.values(require('./console_commands.json'))) {
        for (const [usage, description] of group) {
            const lines = await page.submit('help ' + usage.split(' ')[0]);
            assert.ok(lines.includes('Usage: ' + usage), usage);
            assert.ok(lines.includes(description), usage);
        }
    }
    const input = page.document.getElementById('command');
    input.value = 'rej';
    input.keydown({key:'Tab', preventDefault(){}});
    assert.equal(input.value, 'reject ');
});

test('navigation and file commands share the current project', async () => {
    const page = consolePage('Project information');
    await page.submit('pushd "Boat Club"');
    assert.ok((await page.submit('cat about')).includes('Project information'));
    await page.submit('popd');
    assert.equal((await page.submit('pwd')).at(-1), '~');
});
