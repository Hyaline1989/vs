"""Отчёты VIP, доступные администраторам с отдельным разрешением."""

import hmac
import logging
import os
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Lock
from datetime import date
from io import BytesIO

from flask import Blueprint, jsonify, request, send_file
from flask_login import current_user

from report_refresh_store import finish_refresh
from shift_attendance_store import report_for_period, validate_snapshot, write_snapshot
import rotation_duration
from report_refresh_store import get_refresh, advance_rotation_refresh


service_reports_bp = Blueprint('service_reports', __name__, url_prefix='/api/service')
logger = logging.getLogger(__name__)

_recruitment_pool = ThreadPoolExecutor(max_workers=1)
_recruitment_jobs = {}
_recruitment_lock = Lock()


def _calculate_recruitment(start, end):
    from config import BITRIX_WEBHOOK_URL
    from bitrix_api import ShiftReportAPI
    from recruitment_results import build_recruitment_results
    deals = ShiftReportAPI(BITRIX_WEBHOOK_URL).get_manager_result_deals(start.isoformat(), end.isoformat())
    return build_recruitment_results(deals, start, end)


@service_reports_bp.get('/recruitment')
def get_recruitment():
    denied = _can_view_shifts()
    if denied is not None:
        return denied
    try:
        start = date.fromisoformat(request.args.get('from', ''))
        end = date.fromisoformat(request.args.get('to', ''))
        if start > end or (end - start).days > 365:
            raise ValueError
    except ValueError:
        return jsonify(error='Выберите корректный период не более 366 дней'), 400
    key = (start, end)
    with _recruitment_lock:
        now = time.monotonic()
        for old_key, (created, future) in list(_recruitment_jobs.items()):
            if future.done() and now - created > (30 if future.exception() else 900):
                del _recruitment_jobs[old_key]
        if key not in _recruitment_jobs:
            if len(_recruitment_jobs) >= 32:
                return jsonify(error='Очередь отчётов заполнена. Повторите позже.'), 429
            _recruitment_jobs[key] = (now, _recruitment_pool.submit(_calculate_recruitment, start, end))
        future = _recruitment_jobs[key][1]
    if not future.done():
        return jsonify(status='loading'), 202
    try:
        return jsonify(status='ready', **future.result())
    except Exception:
        logger.exception('Ошибка результатов подбора')
        return jsonify(error='Не удалось загрузить результаты подбора. Повторите через минуту.'), 502


def _load_rotations():
    try:
        start = date.fromisoformat(request.args.get('from', ''))
        end = date.fromisoformat(request.args.get('to', ''))
    except ValueError:
        raise ValueError('Выберите даты периода') from None
    if not 2020 <= start.year <= end.year <= 2099:
        raise ValueError('Некорректный год')
    return rotation_duration.build_report(start, end, request.args.get('cohort', ''),
                                          request.args.get('mode', 'objects'))


@service_reports_bp.get('/rotations')
@service_reports_bp.get('/rotations.xlsx')
def get_rotations():
    denied = _can_view_shifts()
    if denied is not None:
        return denied
    try:
        report = _load_rotations()
        if request.path.endswith('.xlsx'):
            if report['status'] == 'not_loaded':
                return jsonify(error='Сводки продолжительности ещё не загружены'), 404
            output = rotation_duration.export_workbook(report)
            return send_file(output, as_attachment=True,
                             download_name=f"rotation_duration_{report['mode']}_{report['from']}_{report['to']}.xlsx",
                             mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        return jsonify(report)
    except ValueError as error:
        return jsonify(error=str(error)), 400
    except (OSError, KeyError, TypeError):
        logger.exception('Не удалось прочитать отчёт продолжительности')
        return jsonify(error='Не удалось прочитать сохранённый отчёт'), 500


@service_reports_bp.post('/rotations/import')
def import_rotations():
    expected = os.environ.get('PLANNED_DEPARTURES_IMPORT_KEY', '')
    provided = request.headers.get('X-Vector-Import-Key', '')
    if len(expected) < 32 or not hmac.compare_digest(provided.encode(), expected.encode()):
        return jsonify(error='Unauthorized'), 401
    if request.content_length is None or request.content_length > 8 * 1024 * 1024:
        return jsonify(error='Слишком большой отчёт'), 413
    try:
        payload = request.get_json(silent=True)
        part = rotation_duration.validate_part(payload)
        cursor = payload.get('cursor')
        if type(cursor) is not int or not 0 <= cursor < len(part['expected_objects']):
            raise ValueError('Некорректный номер табеля')
        if part['object']['name'] != part['expected_objects'][cursor]:
            raise ValueError('Порядок табелей изменился')
        task = get_refresh('rotations', part['month'], part['batch_id'])
        if not task or task['status'] != 'pending' or task.get('cursor', 0) != cursor:
            return jsonify(error='Запрос устарел'), 409
        completed = rotation_duration.save_part(part)
        if completed:
            finish_refresh('rotations', part['month'], part['batch_id'], 'completed')
        else:
            advance_rotation_refresh(part['month'], part['batch_id'], cursor)
        return jsonify(status='completed' if completed else 'saved')
    except ValueError as error:
        return jsonify(error=str(error)), 400
    except OSError:
        logger.exception('Не удалось сохранить продолжительность вахт')
        return jsonify(error='Не удалось сохранить отчёт'), 500


class InvalidPeriod(ValueError):
    pass


def _load_requested_shifts():
    """Одинаковая проверка периода для экрана и Excel."""
    requested_from = request.args.get('from', '')
    requested_to = request.args.get('to', '')
    try:
        start = date.fromisoformat(requested_from)
        end = date.fromisoformat(requested_to)
        if (start.isoformat() != requested_from or end.isoformat() != requested_to or
                not 2020 <= start.year <= 2099 or not 2020 <= end.year <= 2099):
            raise ValueError
    except ValueError:
        raise InvalidPeriod('Некорректный период') from None
    if end < start:
        raise InvalidPeriod('Дата «По» раньше даты «С»')
    if (end - start).days > 365:
        raise InvalidPeriod('Выберите период не более 366 дней')
    return report_for_period(start, end, show_inactive=request.args.get('show_inactive') == '1')


def _can_view_shifts():
    if not current_user.is_authenticated:
        return jsonify(error='Unauthorized'), 401
    if not current_user.can_view_vip():
        return jsonify(error='Forbidden'), 403
    return None


@service_reports_bp.post('/table.xlsx')
def export_vip_table():
    denied = _can_view_shifts()
    if denied is not None:
        return denied
    if request.content_length is None or request.content_length > 12 * 1024 * 1024:
        return jsonify(error='Слишком большой отчёт'), 413
    from vip_table_export import build_vip_table_xlsx
    try:
        output, filename = build_vip_table_xlsx(request.get_json(silent=True))
    except (ValueError, KeyError, TypeError, AttributeError):
        return jsonify(error='Некорректные данные. Загрузите отчёт заново.'), 400
    return send_file(output, as_attachment=True, download_name=filename,
                     mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')


@service_reports_bp.get('/shifts')
def get_shifts():
    denied = _can_view_shifts()
    if denied is not None:
        return denied
    try:
        report = _load_requested_shifts()
    except InvalidPeriod as error:
        return jsonify(error=str(error)), 400
    except (OSError, ValueError) as error:
        logger.error('Не удалось прочитать сводку смен за %s — %s: %s',
                     request.args.get('from'), request.args.get('to'), error)
        return jsonify(error='Не удалось прочитать сохранённый отчёт'), 500
    return jsonify(report)


@service_reports_bp.get('/demand-history')
def get_demand_history():
    denied = _can_view_shifts()
    if denied is not None:
        return denied
    import sqlite3
    from database.db_core import DB_NAME
    from demand_history import report_for_period as demand_report
    try:
        start = date.fromisoformat(request.args.get('from', ''))
        end = date.fromisoformat(request.args.get('to', ''))
        if not 2020 <= start.year <= end.year <= 2099:
            raise ValueError('Некорректный год')
        return jsonify(demand_report(DB_NAME, start, end))
    except ValueError:
        return jsonify(error='Выберите корректный период не более 366 дней'), 400
    except sqlite3.OperationalError:
        logger.exception('Архив потребности недоступен')
        return jsonify(error='Архив потребности недоступен. Проверьте выполнение миграции.'), 503


@service_reports_bp.get('/shifts.xlsx')
def export_shifts_xlsx():
    denied = _can_view_shifts()
    if denied is not None:
        return denied
    try:
        report = _load_requested_shifts()
    except InvalidPeriod as error:
        return jsonify(error=str(error)), 400
    except (OSError, ValueError) as error:
        logger.error('Не удалось прочитать сводку смен для Excel: %s', error)
        return jsonify(error='Не удалось прочитать сохранённый отчёт'), 500
    if report['status'] == 'not_loaded':
        return jsonify(error='Сводки за выбранный период ещё не загружены'), 404

    from openpyxl import Workbook
    from openpyxl.comments import Comment
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = 'Смены по табелям'
    sheet.freeze_panes = 'B2'
    sheet.append(['Объект', *(date.fromisoformat(day) for day in report['dates'])])
    sheet.column_dimensions['A'].width = 34
    header_fill = PatternFill('solid', fgColor='E9DCE0')
    stripe_fill = PatternFill('solid', fgColor='EDF5FF')
    missing_fill = PatternFill('solid', fgColor='FFF1CF')
    reason_labels = {
        'sheet_missing': 'В табеле нет листа за выбранный месяц',
        'sheet_ambiguous': 'В табеле несколько подходящих листов за месяц',
        'layout_unknown': 'Не удалось распознать ФИО или календарь',
        'calendar_incomplete': 'Этой даты нет в шапке календаря',
        'source_unavailable': 'Не удалось открыть табель',
        'month_not_loaded': 'Сводка за этот месяц ещё не загружена',
        'object_missing': 'Объект отсутствует в сводке за этот месяц',
    }
    for cell in sheet[1]:
        cell.fill = header_fill
        cell.font = Font(bold=True)
        cell.alignment = Alignment(horizontal='center')
    for index, day in enumerate(report['dates'], start=2):
        sheet.cell(1, index).number_format = 'dd.mm.yyyy'
        sheet.column_dimensions[get_column_letter(index)].width = 13
    for row_index, item in enumerate(report['objects'], start=2):
        name_cell = sheet.cell(row_index, 1, item['name'])
        name_cell.data_type = 's'  # Название из табеля не должно стать формулой Excel.
        for day_index, count in enumerate(item['counts']):
            cell = sheet.cell(row_index, day_index + 2, count if count is not None else '—')
            cell.alignment = Alignment(horizontal='center')
            if count is None:
                cell.fill = missing_fill
                cell.comment = Comment(reason_labels.get(item['reasons'][day_index], 'Нет данных'), 'Вектор')
            elif row_index % 2 == 0:
                cell.fill = stripe_fill
        if row_index % 2 == 0:
            name_cell.fill = stripe_fill
    total_row = len(report['objects']) + 2
    sheet.cell(total_row, 1, 'Итого')
    for cell in sheet[total_row]:
        cell.fill = header_fill
        cell.font = Font(bold=True)
    for day_index, total in enumerate(report['totals']):
        cell = sheet.cell(total_row, day_index + 2, total if total is not None else '—')
        cell.alignment = Alignment(horizontal='center')
        if report['incomplete'][day_index]:
            cell.fill = missing_fill
            cell.comment = Comment('Неполный итог: нет данных по одному или нескольким объектам', 'Вектор')
    sheet.sheet_view.showGridLines = False
    output = BytesIO()
    workbook.save(output)
    output.seek(0)
    filename = f"smeny_po_tabelyam_{report['from']}_{report['to']}.xlsx"
    return send_file(output, as_attachment=True, download_name=filename,
                     mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')


@service_reports_bp.post('/shifts/import')
def import_shifts():
    expected = os.environ.get('PLANNED_DEPARTURES_IMPORT_KEY', '')
    if len(expected) < 32:
        return jsonify(error='Приём отчёта не настроен'), 503
    provided = request.headers.get('X-Vector-Import-Key', '')
    if not hmac.compare_digest(provided.encode(), expected.encode()):
        return jsonify(error='Unauthorized'), 401
    if request.content_length is not None and request.content_length > 256 * 1024:
        return jsonify(error='Слишком большой отчёт'), 413
    try:
        snapshot = validate_snapshot(request.get_json(silent=True))
        write_snapshot(snapshot)
    except ValueError as error:
        return jsonify(error=str(error)), 400
    except OSError as error:
        logger.error('Не удалось сохранить сводку смен: %s', error)
        return jsonify(error='Не удалось сохранить отчёт'), 500
    refresh_id = request.headers.get('X-Vector-Refresh-Id', '')
    if refresh_id:
        try:
            finish_refresh('shifts', snapshot['month'], refresh_id, 'completed')
        except OSError as error:
            logger.error('Не удалось отметить обновление сводки смен: %s', error)
    return jsonify(status='saved', month=snapshot['month'], objects=len(snapshot['objects']))
