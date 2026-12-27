function createConsoleScripts({contents, fileAt, pickFile, registry, print, form, dispatch}) {
    function tokenize(value, partial = false, script = false) {
        const words = [];
        let word = '', quote = '', started = false, escape = false;
        let offset = 0;
        for (const ch of value) {
            if (script && ch === '#' && !started) {
                const rest = value.slice(offset);
                if (!/^#\d+(?:\s|$)/.test(rest)) break;
            }
            offset += ch.length;
            if (escape) { word += ch; escape = false; }
            else if (ch === '\\' && quote !== "'") escape = true;
            else if (quote) {
                if (ch === quote) quote = '';
                else word += ch;
            } else if (ch === '"' || ch === "'") quote = ch;
            else if (/\s/.test(ch)) {
                if (started) words.push(word);
                word = '';
                started = false;
                continue;
            } else word += ch;
            started = true;
        }
        if (!partial && (quote || escape)) throw new Error('Unfinished quote or escape.');
        if (started || partial) words.push(word);
        return words;
    }

    let activeScript = null;

    async function runScript(args) {
        if (activeScript) throw new Error('Nested scripts are not supported.');
        if (args.length && (args.length !== 2 || !['-f', '--file'].includes(args[0]) || !args[1])) {
            throw new Error('Usage: run or run -f PATH or run --file PATH');
        }
        const blob = args.length ? (await contents(await fileAt(args[1]))).blob :
            await pickFile('.sh,.sw,.txt,text/plain,text/x-shellscript');
        if (!blob) return;
        const name = args[1] || blob.name;
        let text;
        try {
            text = new TextDecoder('utf-8', {fatal:true}).decode(await blob.arrayBuffer());
        } catch {
            throw new Error(name + ': expected a UTF-8 text script.');
        }
        if (text.includes('\0')) throw new Error(name + ': expected a text script.');
        const steps = [];
        let line = 0;
        try {
            // Validate command names and quoting before running any lines.
            for (const raw of text.split(/\r\n?|\n/)) {
                line++;
                const command = raw.trim();
                if (!command || command.startsWith('#')) continue;
                const words = tokenize(command, false, true);
                if (!registry.has(words[0])) throw new Error(words[0] + ': command not found');
                if (words[0] === 'run') throw new Error('Nested scripts are not supported.');
                steps.push({line, command, words});
            }
            if (!steps.length) return print('No commands in ' + name + '.');
            activeScript = {cancelled:false};
            for (const step of steps) {
                line = step.line;
                if (activeScript.cancelled) break;
                print('$ ' + step.command, 'path');
                await dispatch(step.words);
                form.scrollIntoView({block:'nearest'});
                await new Promise(resolve => setTimeout(resolve, 0));
            }
            if (activeScript.cancelled) print('Script cancelled.', 'unavailable');
        } catch (error) {
            throw new Error(name + ':' + line + ': ' + error.message);
        } finally {
            activeScript = null;
        }
    }

    return {runScript, tokenize, get active() { return activeScript; }};
}
