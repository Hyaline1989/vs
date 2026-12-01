import sqlite3
from urllib.parse import urlsplit
from flask import Blueprint, request, jsonify, send_file
from flask_login import current_user
from database.db_core import DB_NAME
import candidate_rates as store
import payroll_calculation
from bitrix_api import ShiftReportAPI
from config import BITRIX_WEBHOOK_URL

candidate_rates_bp = Blueprint('candidate_rates', __name__, url_prefix='/api/reports/candidate-rates')


@candidate_rates_bp.before_request
def access():
    if not current_user.is_authenticated:
        return jsonify(error='Требуется вход'), 401
    if not current_user.can_view_module('payroll'):
        return jsonify(error='Нет доступа к расчёту зарплаты'), 403
    if request.method == 'POST':
        origin = request.headers.get('Origin')
        if not request.is_json or (origin and urlsplit(origin).netloc != request.host):
            return jsonify(error='Недопустимый запрос'), 403


@candidate_rates_bp.errorhandler(ValueError)
def invalid(error):
    return jsonify(error=str(error)), 409 if isinstance(error, store.RatesConflict) else 400


@candidate_rates_bp.errorhandler(sqlite3.Error)
def database_error(error):
    from flask import current_app
    current_app.logger.exception('Ошибка базы ставок')
    return jsonify(error='Не удалось прочитать или сохранить ставки. Проверьте подготовку базы ставок.'), 503


@candidate_rates_bp.errorhandler(RuntimeError)
def bitrix_error(error):
    return jsonify(error=str(error)), 502


@candidate_rates_bp.get('')
def calendar():
    return jsonify(store.read_calendar(DB_NAME, request.args.get('month')))


def selection():
    try:
        oid = int(request.args.get('object_id', ''))
    except ValueError:
        raise ValueError('Выберите объект')
    return oid, request.args.get('from'), request.args.get('to')


@candidate_rates_bp.get('/preview')
def preview():
    return jsonify(store.read_preview(DB_NAME, *selection()))


@candidate_rates_bp.get('/history')
def history():
    return jsonify(rows=store.read_history(DB_NAME, *selection()))


@candidate_rates_bp.get('/calculation')
def calculation():
    month = request.args.get('month', '')
    department = request.args.get('department', 'komplekt')
    if department not in ('komplekt', 'potok'):
        raise ValueError('Расчёт для этого подразделения пока недоступен')
    import calendar
    from datetime import date
    try:
        first = date.fromisoformat(month + '-01')
    except ValueError:
        raise ValueError('Выберите месяц расчёта')
    last = date(first.year, first.month, calendar.monthrange(first.year, first.month)[1])
    deals = ShiftReportAPI(BITRIX_WEBHOOK_URL).get_payroll_deals(first.isoformat(), last.isoformat(), department=department)
    result = payroll_calculation.calculate(DB_NAME, deals)
    result['month'] = month
    result['department'] = department
    return jsonify(result)


@candidate_rates_bp.post('')
def save():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ValueError('Ожидаются данные ставки')
    return jsonify(store.save_rates(DB_NAME, data, current_user.id, current_user.full_name or current_user.username))


@candidate_rates_bp.post('/calculation.xlsx')
def export_calculation():
    if request.content_length is None or request.content_length > 12 * 1024 * 1024:
        return jsonify(error='Слишком большой отчёт'), 413
    from payroll_export import build_payroll_xlsx
    try:
        output, filename = build_payroll_xlsx(request.get_json(silent=True))
    except (ValueError, TypeError, KeyError, AttributeError):
        return jsonify(error='Загрузите начисления заново и повторите выгрузку'), 400
    return send_file(output, as_attachment=True, download_name=filename,
                     mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
