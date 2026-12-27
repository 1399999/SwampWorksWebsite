function createConsoleGit({nav, scripts, print, source}) {
    const gitUsage = JSON.parse(document.getElementById('git-usage').textContent);
    function gitHelp(command) {
        if (command && !Object.hasOwn(gitUsage, command)) throw new Error('Unsupported Git command. Use git help.');
        print('Run inside a project. The first Git command creates a private working copy of src.');
        print('Edits then stay local until git add, git commit and git push. Only the linked origin is available.');
        for (const [name, usage] of Object.entries(gitUsage)) {
            if (!command || name === command) print('  git ' + name + ' ' + usage);
        }
    }

    async function git(args) {
        const [command, ...options] = args;
        if (!command || command === 'help') return gitHelp(options[0]);
        if (args.includes('-h') || args.includes('--help')) return gitHelp(command.startsWith('-') ? null : command);
        if (!Object.hasOwn(gitUsage, command)) throw new Error('Unsupported Git command. Use git help.');
        const {cwd, projectOf} = nav;
        const dir = projectOf(cwd);
        if (!dir?.info.linked) throw new Error('Enter a project with a linked GitHub repository.');
        const src = dir.children.get('src');
        const parts = [];
        let folder = cwd;
        while (folder !== dir && folder !== src) {
            parts.unshift(folder.name);
            folder = folder.parent;
        }
        const path = folder === src ? parts.join('/') : '';
        if ((command === 'reset' && options.includes('--hard') ||
            command === 'restore' || command === 'checkout' && options.includes('--') ||
            command === 'stash' && options.includes('drop')) &&
            !confirm('This can discard local changes. Continue?')) return;
        const result = await source(dir.info.id, path, {action:'git', args:JSON.stringify(args)});
        if (result.text) print(result.text, result.failed ? 'error' : '');
        if (result.failed && !result.text) print('Git command exited unsuccessfully.', 'error');
        await nav.reloadSource(src);
        if (result.failed && scripts.active) throw new Error('Git command failed.');
    }

    return {git, gitHelp, gitUsage};
}
