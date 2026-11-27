(() => {
    const configs = [
        ['demand', 'demandHistoryForm', 'demandHistoryResult'],
        ['recruitment', 'recruitmentForm', 'recruitmentResult']
    ];
    function color(cell) {
        // Градиент конверсии заменяется светло-зелёной заливкой в Excel.
        if (cell.dataset.excelPercent === 'true') return 'D9EAD3';
        let node = cell;
        while (node) {
            const bg = getComputedStyle(node).backgroundColor;
            const match = bg.match(/^rgb\((\d+), (\d+), (\d+)\)$/);
            if (match) return match.slice(1).map(v => Number(v).toString(16).padStart(2,'0')).join('');
            node = node.parentElement;
        }
        return 'FFFFFF';
    }
    function clean(cell) {
        const copy = cell.cloneNode(true);
        copy.querySelectorAll('.report-sort-marker').forEach(n => n.remove());
        return copy.textContent.trim();
    }
    for (const [kind, formId, resultId] of configs) {
        const form = document.getElementById(formId), root = document.getElementById(resultId);
        const button = document.createElement('button');
        button.type = 'button'; button.textContent = 'Скачать Excel'; form.appendChild(button);
        const status = document.createElement('p'); status.setAttribute('role','status'); form.after(status);
        button.addEventListener('click', async () => {
            const table = root.querySelector('table');
            if (!table) { status.textContent = 'Сначала сформируйте отчёт кнопкой «Показать».'; return; }
            button.disabled = true; status.textContent = 'Подготовка Excel…';
            try {
                const from = root.dataset.reportFrom, to = root.dataset.reportTo;
                const rows = [...table.tBodies].flatMap(b => [...b.rows]).concat(table.tFoot ? [...table.tFoot.rows] : []);
                const payload = {kind, from, to,
                    headers: [...table.tHead.rows[0].cells].map(clean),
                    rows: rows.map(row => [...row.cells].map((cell, index) => {
                        const raw = clean(cell);
                        let value = cell.dataset.excelValue !== undefined ? JSON.parse(cell.dataset.excelValue) : raw;
                        if (index && typeof value === 'string' && /^\d+$/.test(value)) value = Number(value);
                        if (value === '—') value = null;
                        return {value, percent: cell.dataset.excelPercent === 'true', color: color(cell), bold: row.parentElement === table.tFoot};
                    })),
                    notes: [...root.querySelectorAll('p'), ...root.closest('section').querySelectorAll(':scope > p')].filter(n => n !== status).map(n => n.textContent)
                };
                const response = await fetch('/api/service/table.xlsx', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload)});
                if (!response.ok) { const error = await response.json().catch(() => ({})); throw Error(error.error || `Ошибка сервера (${response.status})`); }
                if (!(response.headers.get('content-type') || '').includes('spreadsheetml')) throw Error('Сервер не вернул Excel. Проверьте вход в Вектор.');
                const url = URL.createObjectURL(await response.blob());
                const link = document.createElement('a'); link.href = url; link.download = `${kind}_${from}_${to}.xlsx`;
                document.body.appendChild(link); link.click(); link.remove(); setTimeout(() => URL.revokeObjectURL(url), 10000);
                status.textContent = 'Файл подготовлен.';
            } catch (error) { status.textContent = 'Ошибка: ' + error.message; }
            finally { button.disabled = false; }
        });
    }
})();
