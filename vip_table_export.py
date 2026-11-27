"""Excel-снимок показанной таблицы VIP. Не обращается к БД или внешним API."""
from datetime import date
from io import BytesIO
from math import isfinite
import re


def build_vip_table_xlsx(data):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    titles = {'demand': 'История потребности', 'recruitment': 'Результаты подбора'}
    kind = data['kind']
    if kind not in titles:
        raise ValueError('Неизвестный отчёт')
    start, end = date.fromisoformat(data['from']), date.fromisoformat(data['to'])
    headers, rows = data['headers'], data['rows']
    if start > end or (end - start).days > 365 or not isinstance(headers, list) or not 1 <= len(headers) <= 370:
        raise ValueError('Некорректный период или столбцы')
    if not isinstance(rows, list) or len(rows) > 5000 or len(rows) * len(headers) > 200000:
        raise ValueError('Слишком большой отчёт')
    wb = Workbook()
    ws = wb.active
    ws.title = titles[kind]
    def text(cell, value):
        cell.value = str(value)[:1000]
        cell.data_type = 's'  # Имена, начинающиеся с =, не становятся формулами.
    text(ws.cell(1, 1), titles[kind])
    text(ws.cell(2, 1), f'Период: {start:%d.%m.%Y} — {end:%d.%m.%Y}')
    for i, header in enumerate(headers, 1):
        text(ws.cell(4, i), header)
        ws.cell(4, i).fill = PatternFill('solid', fgColor='DCE6F1')
        ws.cell(4, i).font = Font(bold=True)
    for r, row in enumerate(rows, 5):
        if not isinstance(row, list) or len(row) != len(headers):
            raise ValueError('Некорректная строка')
        for c, item in enumerate(row, 1):
            cell = ws.cell(r, c)
            value = item['value']
            if value is None:
                text(cell, '—')
            elif type(value) in (int, float) and isfinite(value):
                cell.value = value
                cell.number_format = '0.0%' if item.get('percent') else '#,##0.##'
            elif isinstance(value, str):
                text(cell, value)
            else:
                raise ValueError('Некорректное значение')
            color = item.get('color', 'FFFFFF')
            if not isinstance(color, str) or not re.fullmatch('[0-9A-Fa-f]{6}', color):
                raise ValueError('Некорректный цвет')
            cell.fill = PatternFill('solid', fgColor=color)
            cell.font = Font(bold=bool(item.get('bold')))
    for row in ws.iter_rows(min_row=4):
        for cell in row:
            cell.alignment = Alignment(horizontal='left' if cell.column == 1 else 'center', vertical='center', wrap_text=True)
    ws.row_dimensions[4].height = 65
    ws.column_dimensions['A'].width = 44
    for c in range(2, len(headers) + 1):
        ws.column_dimensions[get_column_letter(c)].width = 21 if kind == 'recruitment' else 13
    notes = data.get('notes', [])
    if not isinstance(notes, list) or len(notes) > 30:
        raise ValueError('Некорректные примечания')
    for note in notes:
        ws.append([str(note)[:2000]])
        ws.cell(ws.max_row, 1).data_type = 's'
    ws.freeze_panes = 'B5'
    output = BytesIO()
    wb.save(output)
    output.seek(0)
    return output, f'{kind}_{start}_{end}.xlsx'
