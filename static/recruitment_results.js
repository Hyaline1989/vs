(() => {
    const form = document.getElementById('recruitmentForm');
    const target = document.getElementById('recruitmentResult');
    const colors = {'Виртуальный':'#dce1f3','Нижегородская':'#e2efda',
        'Поток':'#fff59d','Бишкек':'#bdd7ee','Сервис':'#ddd'};
    let generation = 0;
    let timer;
    function render(data) {
        const wrap = document.createElement('div');
        wrap.className = 'service-table-wrap';
        const table = document.createElement('table');
        table.className = 'service-table';
        const header = table.createTHead().insertRow();
        ['Сотрудник', 'Направлено', 'Заселено', 'Отработали 1 смену', 'Адаптированы (5 смен)',
            'Направлены → заселены', 'Направлены → 1 смена', 'Заселены → 1 смена',
            'Направлены → адаптированы'].forEach(label => {
            const cell = document.createElement('th');
            cell.scope = 'col'; cell.textContent = label;
            cell.style.whiteSpace = 'normal'; header.appendChild(cell);
        });
        function addRow(section, item, color) {
            const row = section.insertRow();
            const name = document.createElement('th');
            name.scope = 'row'; name.textContent = item.name;
            name.style.backgroundColor = color || colors[item.department] || 'white';
            row.appendChild(name);
            ['directed','checked_in','shift_1','shift_5'].forEach(key => {
                row.insertCell().textContent = item[key];
            });
            ['settled','first','settled_first','adapted'].forEach(key => {
                const cell = row.insertCell();
                const rate = item.rates[key];
                cell.dataset.excelValue = JSON.stringify(rate);
                cell.dataset.excelPercent = 'true';
                cell.textContent = rate === null ? '—' : (rate * 100).toLocaleString('ru-RU', {maximumFractionDigits:1}) + '%';
                if (rate !== null) {
                    const width = Math.max(0, Math.min(100, rate * 100));
                    cell.style.background = `linear-gradient(to right, #a9d8b5 ${width}%, #fff4cc ${width}%)`;
                }
            });
        }
        const body = table.createTBody();
        data.rows.forEach(item => addRow(body, item));
        const foot = table.createTFoot();
        addRow(foot, data.recruitment, '#f4d6d8');
        addRow(foot, data.agents, '#ffe08a');
        addRow(foot, data.total, '#f4d6d8');
        wrap.appendChild(table); target.replaceChildren(wrap);
        if (!data.total.directed) {
            const message = document.createElement('p');
            message.textContent = 'За выбранный период подходящих направлений нет.';
            target.prepend(message);
        }
    }
    form.addEventListener('submit', event => {
        event.preventDefault(); clearTimeout(timer);
        const id = ++generation;
        const from = document.getElementById('recruitmentFrom').value;
        const to = document.getElementById('recruitmentTo').value;
        if (!from || !to || from > to) {
            target.textContent = 'Укажите корректный период.'; return;
        }
        target.textContent = 'Загрузка направлений из Битрикс24…';
        target.dataset.reportFrom = from;
        target.dataset.reportTo = to;
        const started = Date.now();
        async function poll() {
            try {
                const response = await fetch(`/api/service/recruitment?from=${encodeURIComponent(from)}&to=${encodeURIComponent(to)}`);
                const data = await response.json().catch(() => ({}));
                if (id !== generation) return;
                if (!response.ok) throw new Error(data.error || `Ошибка сервера (${response.status})`);
                if (response.status === 202) {
                    if (Date.now() - started > 15 * 60 * 1000) throw new Error('Расчёт занимает слишком долго. Попробуйте меньший период.');
                    timer = setTimeout(poll, 5000); return;
                }
                render(data);
            } catch (error) {
                if (id === generation) target.textContent = 'Ошибка загрузки: ' + error.message;
            }
        }
        poll();
    });
})();
