document.addEventListener('DOMContentLoaded', () => {
    const el = id => document.getElementById(id);
    const money = value => Number(value).toLocaleString('ru-RU') + ' ₽';
    const date = value => value.split('-').reverse().join('.');
    let loadedReport = null;
    let department = 'komplekt', requestSerial = 0;
    const departmentNames = {komplekt: 'Комплект', potok: 'Поток', bishkek: 'Бишкек', service: 'Сервис'};
    const exportButton = document.createElement('button');
    exportButton.type = 'button'; exportButton.textContent = 'Скачать Excel'; exportButton.disabled = true;
    el('payrollLoad').after(exportButton);
    const exportStatus = document.createElement('p');
    exportStatus.setAttribute('role', 'status'); el('payrollStatus').after(exportStatus);
    exportButton.addEventListener('click', async () => {
        if (!loadedReport) return;
        const report = loadedReport;
        exportButton.disabled = true;
        try {
            const response = await fetch('/api/reports/candidate-rates/calculation.xlsx', {
                method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(report)
            });
            if (!response.ok) {
                const error = await response.json().catch(() => ({}));
                throw new Error(error.error || `Ошибка сервера (${response.status})`);
            }
            if (!(response.headers.get('content-type') || '').includes('spreadsheetml')) throw new Error('Сервер не вернул Excel. Проверьте вход.');
            const url = URL.createObjectURL(await response.blob());
            const link = document.createElement('a'); link.href = url; link.download = `payroll_${report.department || 'komplekt'}_${report.month}.xlsx`;
            document.body.appendChild(link); link.click(); link.remove(); setTimeout(() => URL.revokeObjectURL(url), 10000);
            exportStatus.textContent = `Excel за ${report.month} подготовлен.`;
        } catch (error) { exportStatus.textContent = 'Ошибка выгрузки: ' + error.message; }
        finally { exportButton.disabled = !loadedReport; }
    });
    function table(headers, rows) {
        const result = document.createElement('table');
        result.className = 'in-transit-table payroll-result-table';
        const head = result.createTHead().insertRow();
        headers.forEach(text => { const th = document.createElement('th'); th.textContent = text; head.appendChild(th); });
        const body = result.createTBody();
        rows.forEach(row => { const tr = body.insertRow(); row.forEach((text, index) => { const cell = tr.insertCell(); cell.textContent = text; if (index === row.length - 1) cell.className = 'money-cell'; }); });
        return result;
    }
    el('payrollMonth').value = getTodayDate().slice(0, 7);
    el('payrollDepartments').addEventListener('click', event => {
        const tab = event.target.closest('[data-department]');
        if (!tab || tab.dataset.department === department) return;
        department = tab.dataset.department;
        requestSerial++;
        loadedReport = null; exportButton.disabled = true; exportStatus.textContent = '';
        el('payrollLoad').disabled = false;
        el('payrollDepartments').querySelectorAll('button').forEach(button => button.setAttribute('aria-pressed', String(button === tab)));
        el('payrollDepartmentTitle').textContent = 'Начисления сотрудникам — ' + departmentNames[department];
        const active = ['komplekt', 'potok'].includes(department);
        el('payrollActiveContent').hidden = !active;
        el('payrollPlaceholder').hidden = active;
        el('payrollSummary').replaceChildren(); el('payrollDetails').replaceChildren(); el('payrollDetailsTitle').hidden = true;
        el('payrollStatus').textContent = 'Выберите месяц и нажмите «Рассчитать».';
    });
    el('payrollLoad').addEventListener('click', async () => {
        if (!['komplekt', 'potok'].includes(department)) return;
        const serial = ++requestSerial;
        const button = el('payrollLoad');
        if (!el('payrollMonth').value) { el('payrollStatus').textContent = 'Выберите месяц.'; return; }
        button.disabled = true;
        loadedReport = null; exportButton.disabled = true; exportStatus.textContent = '';
        el('payrollStatus').textContent = 'Получаем данные из Битрикс24 и рассчитываем начисления...';
        el('payrollSummary').replaceChildren(); el('payrollDetails').replaceChildren(); el('payrollDetailsTitle').hidden = true;
        try {
            const response = await fetch('/api/reports/candidate-rates/calculation?' + new URLSearchParams({month: el('payrollMonth').value, department}));
            const data = await response.json();
            if (serial !== requestSerial) return;
            if (!response.ok) throw new Error(data.error || 'Не удалось выполнить расчёт');
            loadedReport = data; exportButton.disabled = false;
            const summary = data.summary.map(row => [row.staff, String(row.priority_candidates), String(row.regular_candidates), row.unrated ? String(row.unrated) : '0', money(row.amount)]);
            if (summary.length) el('payrollSummary').replaceChildren(table(['Сотрудник','Кандидатов с 1 сменой — приоритет','Кандидатов с 1 сменой','Без ставки','Начислено'], summary));
            const details = data.rows.map(row => [row.staff,row.candidate,row.object,date(row.directed_date),date(row.shift_date),row.category,row.amount === null ? row.problem : money(row.amount)]);
            if (details.length) {
                el('payrollDetailsTitle').hidden = false;
                el('payrollDetails').replaceChildren(table(['Сотрудник','Кандидат','Объект','Направлен','1 смена','Категория','Начисление'], details));
            }
            el('payrollStatus').textContent = summary.length
                ? `Кандидатов: ${data.totals.candidates}. Начислено: ${money(data.totals.amount)}. Без ставки: ${data.totals.unrated}.`
                : 'За выбранный месяц нет кандидатов, отработавших первую смену.';
            if (data.excluded?.length) {
                el('payrollStatus').appendChild(document.createTextNode(` Не начислено из-за некорректных дат: ${data.excluded.length}.`));
                const heading = document.createElement('h3'); heading.textContent = 'Проверить даты в Битрикс24';
                el('payrollDetails').append(heading, table(['ID сделки', 'Кандидат', 'Причина'], data.excluded.map(row => [row.deal_id, row.candidate, row.problem])));
            }
        } catch (error) {
            if (serial !== requestSerial) return;
            el('payrollStatus').textContent = 'Ошибка: ' + error.message;
        } finally { if (serial === requestSerial) button.disabled = false; }
    });
});
