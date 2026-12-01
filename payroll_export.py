"""Excel из снимка рассчитанных начислений, без повторных запросов в CRM."""
from datetime import date
from io import BytesIO


def build_payroll_xlsx(data):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    month = data['month']
    department = data.get('department', 'komplekt')
    department_name = {'komplekt': 'Комплект', 'potok': 'Поток'}.get(department)
    if department_name is None:
        raise ValueError('Расчёт для этого подразделения пока недоступен')
    date.fromisoformat(month + '-01')
    rows = data['rows']
    if not isinstance(rows, list) or len(rows) > 20000:
        raise ValueError('Некорректный список кандидатов')
    wb = Workbook()
    summary = wb.active
    summary.title = 'Начисления'
    details = wb.create_sheet('Кандидаты')
    def append(ws, values):
        ws.append(values)
        for cell in ws[ws.max_row]:
            if isinstance(cell.value, str):
                cell.data_type = 's'
    append(summary, ['Начисления сотрудникам — ' + department_name, month])
    append(summary, ['Сотрудник', 'Кандидатов с 1 сменой — приоритет', 'Кандидатов с 1 сменой', 'Без ставки', 'Начислено'])
    append(details, ['Кандидаты — ' + department_name, month])
    append(details, ['Сотрудник', 'Кандидат', 'Объект', 'Направлен', '1 смена', 'Категория', 'Начислено', 'Примечание'])
    staff = {}
    for row in rows:
        amount = row['amount']
        priority = row['priority_candidate']
        if type(priority) is not bool or (amount is not None and (type(amount) is not int or not 0 <= amount <= 1000000)):
            raise ValueError('Некорректная ставка или категория')
        name = str(row['staff'])[:500]
        counts = staff.setdefault(name, [0, 0, 0, 0])
        counts[0 if priority else 1] += 1
        counts[2] += amount is None
        counts[3] += amount or 0
        append(details, [name, str(row['candidate'])[:500], str(row['object'])[:500],
                         date.fromisoformat(row['directed_date']), date.fromisoformat(row['shift_date']),
                         str(row['category'])[:100], amount, str(row.get('problem') or '')[:1000]])
        for col in (4, 5): details.cell(details.max_row, col).number_format = 'dd.mm.yyyy'
        details.cell(details.max_row, 7).number_format = '#,##0 "₽"'
    for name, counts in staff.items(): append(summary, [name, *counts])
    append(summary, ['Итого', *[sum(v[i] for v in staff.values()) for i in range(4)]])
    for ws in wb:
        ws.freeze_panes = 'B3'
        ws.auto_filter.ref = f'A2:{get_column_letter(ws.max_column)}{ws.max_row - (1 if ws == summary else 0)}'
        for row in ws.iter_rows(min_row=2):
            for cell in row:
                cell.alignment = Alignment(vertical='center', wrap_text=True)
                if cell.row == 2 or (ws == summary and cell.row == ws.max_row):
                    cell.fill = PatternFill('solid', fgColor='DCE6F1')
                    cell.font = Font(bold=True)
        ws.row_dimensions[2].height = 48
        for col in range(1, ws.max_column + 1):
            ws.column_dimensions[get_column_letter(col)].width = 32 if col == 1 else 24
    for row in range(3, summary.max_row + 1): summary.cell(row, 5).number_format = '#,##0 "₽"'
    excluded = data.get('excluded', [])
    if not isinstance(excluded, list) or len(excluded) > 20000:
        raise ValueError('Некорректные исключения')
    if excluded:
        sheet = wb.create_sheet('Проверить даты')
        append(sheet, ['ID сделки', 'Кандидат', 'Причина'])
        for row in excluded:
            append(sheet, [str(row.get(k) or '')[:1000] for k in ('deal_id', 'candidate', 'problem')])
        sheet.column_dimensions['A'].width = 18
        sheet.column_dimensions['B'].width = 40
        sheet.column_dimensions['C'].width = 90
    output = BytesIO()
    wb.save(output)
    output.seek(0)
    return output, f'payroll_{department}_{month}.xlsx'
