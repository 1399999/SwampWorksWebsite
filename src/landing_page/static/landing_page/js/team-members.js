(function () {
    var memberList = document.getElementById('team-members');
    var totalForms = document.getElementById('id_members-TOTAL_FORMS');
    var rowTemplate = document.getElementById('member-row-template');
    if (!memberList || !totalForms || !rowTemplate) return;

    // how see-through each faded row is, from the top one down
    var ROW_OPACITY = [0.6, 0.35, 0.15];

    // each person dropdown becomes a searchable list; the hidden <select> underneath is what gets submitted
    function enhancePersonPicker(row) {
        var select = row.querySelector('select[name$="-person"]');
        if (!select || select.dataset.enhanced) return;
        select.dataset.enhanced = '1';

        var picker = document.createElement('div');
        picker.className = 'dropdown';

        var toggle = document.createElement('button');
        toggle.type = 'button';
        toggle.className = 'form-select text-start';
        toggle.setAttribute('data-bs-toggle', 'dropdown');
        toggle.setAttribute('data-bs-auto-close', 'outside');
        toggle.setAttribute('aria-expanded', 'false');
        toggle.textContent = select.options[select.selectedIndex].text;

        var menu = document.createElement('div');
        menu.className = 'dropdown-menu w-100 p-2';

        var search = document.createElement('input');
        search.type = 'text';
        search.className = 'form-control form-control-sm mb-2';
        search.placeholder = 'Search people...';
        search.autocomplete = 'off';

        var results = document.createElement('div');
        results.style.maxHeight = '14rem';
        results.style.overflowY = 'auto';

        var none = document.createElement('div');
        none.className = 'dropdown-item-text text-secondary small d-none';
        none.textContent = 'No matching people';

        function visibleItems() {
            return Array.prototype.filter.call(results.querySelectorAll('.dropdown-item'), function (item) {
                return !item.classList.contains('d-none');
            });
        }

        function filter() {
            var query = search.value.trim().toLowerCase();
            var shown = 0;
            Array.prototype.forEach.call(results.querySelectorAll('.dropdown-item'), function (item) {
                var isBlank = item.dataset.value === '';
                var show = query === '' || (!isBlank && item.textContent.toLowerCase().indexOf(query) !== -1);
                item.classList.toggle('d-none', !show);
                if (show && !isBlank) shown++;
            });
            none.classList.toggle('d-none', query === '' || shown > 0);
        }

        function choose(item) {
            select.value = item.dataset.value;
            toggle.textContent = item.textContent;
            Array.prototype.forEach.call(results.querySelectorAll('.dropdown-item'), function (other) {
                other.classList.toggle('active', other === item);
            });
            if (window.bootstrap) bootstrap.Dropdown.getOrCreateInstance(toggle).hide();
        }

        Array.prototype.forEach.call(select.options, function (option) {
            var item = document.createElement('button');
            item.type = 'button';
            item.className = 'dropdown-item' + (option.selected && option.value ? ' active' : '');
            item.textContent = option.text;
            item.dataset.value = option.value;
            item.addEventListener('click', function () { choose(item); });
            results.appendChild(item);
        });

        search.addEventListener('input', filter);
        search.addEventListener('keydown', function (event) {
            if (event.key === 'Enter') {
                // never submit the form from here; pick the first match instead
                event.preventDefault();
                var first = visibleItems().filter(function (item) { return item.dataset.value !== ''; })[0];
                if (first) choose(first);
            } else if (event.key === 'ArrowDown') {
                event.preventDefault();
                var next = visibleItems()[0];
                if (next) next.focus();
            }
        });
        picker.addEventListener('shown.bs.dropdown', function () {
            search.value = '';
            filter();
            search.focus();
        });

        menu.appendChild(search);
        menu.appendChild(results);
        menu.appendChild(none);
        picker.appendChild(toggle);
        picker.appendChild(menu);

        select.classList.add('d-none');
        select.parentNode.insertBefore(picker, select);
    }
    memberRows().forEach(enhancePersonPicker);

    function memberRows() { return Array.prototype.slice.call(memberList.querySelectorAll('[data-row]')); }

    function hasContent(row) {
        var name = row.querySelector('select[name$="-person"]');
        var role = row.querySelector('select[name$="-role"]');
        return (name && name.value !== '')
            || (role && role.value !== 'Member')
            || row.querySelector('.text-danger') !== null;
    }

    // only one row may be the leader: once chosen, "Leader" is disabled in every other row
    function syncLeaderOptions() {
        var selects = Array.prototype.slice.call(memberList.querySelectorAll('select[name$="-role"]'));
        var leader = selects.filter(function (select) { return select.value === 'Leader'; })[0];
        selects.forEach(function (select) {
            Array.prototype.forEach.call(select.options, function (option) {
                if (option.value === 'Leader') option.disabled = !!leader && select !== leader;
            });
        });
    }

    function addFadedRow() {
        var index = parseInt(totalForms.value, 10);
        var holder = document.createElement('div');
        holder.innerHTML = rowTemplate.innerHTML.replace(/__prefix__/g, index).trim();
        var newRow = holder.firstElementChild;
        memberList.appendChild(newRow);
        enhancePersonPicker(newRow);
        totalForms.value = index + 1;
    }

    function refresh() {
        while (memberList.querySelectorAll('.is-faded').length < ROW_OPACITY.length) addFadedRow();
        memberList.querySelectorAll('.is-faded').forEach(function (row, i) {
            if (i < ROW_OPACITY.length) {
                row.classList.remove('d-none');
                row.style.setProperty('--fade', ROW_OPACITY[i]);
            } else {
                row.classList.add('d-none');
            }
        });
    }

    function activate(row) {
        if (!row.classList.contains('is-faded')) return;
        row.classList.remove('is-faded');
        row.classList.add('is-active');
        refresh();
        syncLeaderOptions();
    }

    // memberRows that already hold data (e.g. after a validation error) start out solid
    memberRows().forEach(function (row, i) {
        if (i > 0 && hasContent(row)) {
            row.classList.remove('is-faded');
            row.classList.add('is-active');
        }
    });
    refresh();
    syncLeaderOptions();

    // clicking or typing solidifies a row and adds a new faded one; hovering only previews it
    memberList.addEventListener('pointerdown', function (event) {
        var field = event.target.closest('input, select, button');
        if (field) activate(field.closest('[data-row]'));
    });
    memberList.addEventListener('change', syncLeaderOptions);
    memberList.addEventListener('input', function (event) {
        var row = event.target.closest('[data-row]');
        if (row) activate(row);
    });
})();
