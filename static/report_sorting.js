/* Сортировка только отображения. Перемещаем узлы вместе с обработчиками и цветами. */
(() => {
    const collator = new Intl.Collator('ru', {numeric: true, sensitivity: 'base'});
    function value(text) {
        const raw = String(text).trim();
        if (!raw || /^(—|–|-|Нет данных)$/i.test(raw)) return null;
        const date = raw.match(/^(\d{2})\.(\d{2})\.(\d{4})$/);
        if (date) return {number: Number(date[3] + date[2] + date[1])};
        const duration = raw.match(/^(\d+):(\d{2})(?::(\d{2}))?$/);
        if (duration) return {number: duration[3] === undefined
            ? Number(duration[1]) * 60 + Number(duration[2])
            : Number(duration[1]) * 3600 + Number(duration[2]) * 60 + Number(duration[3])};
        const numeric = raw.replace(/[\s\u00a0\u202f]/g, '').replace(/⚠/g, '')
            .replace(/(?:₽|%|чел\.)$/, '').replace(',', '.').replace('−', '-');
        if (/^[+-]?\d+(\.\d+)?$/.test(numeric)) return {number: Number(numeric)};
        return {text: raw.replace(/^[🔴⚠\s]+/u, '')};
    }
    function compare(a, b, descending) {
        if (a === null || b === null) return a === b ? 0 : a === null ? 1 : -1;
        const result = a.number !== undefined && b.number !== undefined
            ? a.number - b.number : collator.compare(a.text ?? String(a.number), b.text ?? String(b.number));
        return descending ? -result : result;
    }
    if (typeof module !== 'undefined' && module.exports) module.exports = {value, compare};
    if (typeof document === 'undefined') return;
    const initialized = new WeakSet();
    const observer = new MutationObserver(schedule);
    let queued = false;
    function cellValue(cell) {
        if (!cell) return null;
        if (cell.dataset.sortValue !== undefined) return value(cell.dataset.sortValue);
        const copy = cell.cloneNode(true);
        copy.querySelectorAll('small, .report-sort-marker').forEach(n => n.remove());
        return value(copy.textContent);
    }
    function initTable(table) {
        if (initialized.has(table) || !table.tHead || !table.tBodies.length) return;
        const headers = Array.from(table.tHead.rows).flatMap(r => Array.from(r.cells));
        // Не угадываем индексы объединённых заголовков.
        if (headers.some(h => h.colSpan !== 1 || h.rowSpan !== 1) || table.tHead.rows.length !== 1) return;
        initialized.add(table);
        const original = new WeakMap();
        let serial = 0;
        for (const body of table.tBodies) for (const row of body.rows) original.set(row, serial++);
        let active = -1, descending = true;
        headers.forEach((header, index) => {
            header.tabIndex = 0;
            header.style.cursor = 'pointer';
            header.setAttribute('aria-sort', 'none');
            header.title = 'Сортировать по столбцу. Повторное нажатие меняет направление.';
            const marker = document.createElement('span');
            marker.className = 'report-sort-marker';
            marker.textContent = ' ↕'; marker.setAttribute('aria-hidden', 'true');
            header.appendChild(marker);
            const sort = () => {
                const sample = Array.from(table.tBodies).flatMap(b => Array.from(b.rows))
                    .map(r => cellValue(r.cells[index])).find(v => v !== null);
                descending = active === index ? !descending : sample?.number !== undefined;
                active = index;
                headers.forEach((h, i) => {
                    h.setAttribute('aria-sort', i === index ? (descending ? 'descending' : 'ascending') : 'none');
                    h.querySelector('.report-sort-marker').textContent = i === index ? (descending ? ' ▼' : ' ▲') : ' ↕';
                });
                for (const body of table.tBodies) {
                    let batch = [];
                    const flush = before => {
                        batch.sort((a, b) => compare(cellValue(a.cells[index]), cellValue(b.cells[index]), descending)
                            || (original.get(a) ?? 0) - (original.get(b) ?? 0));
                        batch.forEach(r => body.insertBefore(r, before)); batch = [];
                    };
                    for (const row of Array.from(body.rows)) {
                        const label = row.cells[0]?.textContent.trim() || '';
                        const fixed = row.cells.length !== headers.length || Array.from(row.cells).some(c => c.colSpan > 1)
                            || /^(Итого|Всего)(\s|$)/i.test(label);
                        if (fixed) flush(row); else batch.push(row);
                    }
                    flush(null);
                }
            };
            header.addEventListener('click', sort);
            header.addEventListener('keydown', event => {
                if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); sort(); }
            });
        });
    }
    function initList(list) {
        if (initialized.has(list)) return;
        const rows = Array.from(list.children).filter(n => n.matches('.object-row'));
        if (rows.length < 2) return;
        initialized.add(list);
        const label = document.createElement('label');
        label.textContent = 'Сортировка: ';
        label.style.cssText = 'display:block;margin:8px 0;font-size:14px';
        const select = document.createElement('select');
        [['default','Как в отчёте'],['count-desc','Количество ↓'],['count-asc','Количество ↑'],
            ['name-asc','Название А–Я'],['name-desc','Название Я–А']].forEach(([v, text]) => select.add(new Option(text, v)));
        label.appendChild(select); list.prepend(label);
        select.addEventListener('change', () => {
            const sorted = rows.slice();
            if (select.value !== 'default') {
                const [field, order] = select.value.split('-');
                const get = row => cellValue(row.querySelector(field === 'count' ? '.object-value' : '.object-name'));
                sorted.sort((a, b) => compare(get(a), get(b), order === 'desc') || rows.indexOf(a) - rows.indexOf(b));
            }
            sorted.forEach(row => list.appendChild(row));
        });
    }
    function scan() {
        queued = false;
        observer.disconnect();
        document.querySelectorAll('table').forEach(initTable);
        document.querySelectorAll('.office-objects').forEach(initList);
        observer.observe(document.body, {childList: true, subtree: true});
    }
    function schedule() {
        if (!queued) { queued = true; requestAnimationFrame(scan); }
    }
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', scan);
    else scan();
})();
