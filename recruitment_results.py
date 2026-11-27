"""Результаты подбора: одна сделка — одно направление, без UIS."""
import re
from datetime import date
from collections import defaultdict

from config import (FIELD_CC_OPERATOR_REPORT, FIELD_AGENT_FIO, FIELD_DATE_DIRECTED,
                    SOURCE_AGENT, EXCLUDED_SOURCES)
from bitrix_api import CHECK_IN_FIELD, SHIFT_1_FIELD, SHIFT_5_FIELD

DEPARTMENTS = ('Виртуальный', 'Нижегородская', 'Поток', 'Бишкек', 'Сервис')
METRICS = ('directed', 'checked_in', 'shift_1', 'shift_5')


def clean_name(value):
    return re.sub(r'^\(bitrix24\)\s*', '', re.sub(r'\s+', ' ', str(value or '').strip()),
                  flags=re.I).strip()


def summarize(name, counts, department=''):
    result = dict(name=name, department=department, **counts)
    result['rates'] = {key: counts[numerator] / counts[denominator] if counts[denominator] else None
                       for key, numerator, denominator in (
                           ('settled', 'checked_in', 'directed'),
                           ('first', 'shift_1', 'directed'),
                           ('settled_first', 'shift_1', 'checked_in'),
                           ('adapted', 'shift_5', 'directed'))}
    return result


def build_recruitment_results(deals, start, end):
    groups = defaultdict(lambda: dict.fromkeys(METRICS, 0))
    names, departments, seen = {}, {}, set()
    agents = dict.fromkeys(METRICS, 0)
    for deal in deals:
        identifier = str(deal.get('ID') or '')
        if identifier and identifier in seen:
            continue
        if identifier:
            seen.add(identifier)
        try:
            directed = date.fromisoformat(str(deal.get(FIELD_DATE_DIRECTED))[:10])
        except ValueError:
            continue
        if not start <= directed <= end or deal.get('SOURCE_ID') in EXCLUDED_SOURCES:
            continue
        name = clean_name(deal.get(FIELD_CC_OPERATOR_REPORT))
        agent = clean_name(deal.get(FIELD_AGENT_FIO))
        if any(re.search(r'(^|\W)(опер|спутник|тест\w*|test\w*)(\W|$)', n, re.I)
               for n in (name, agent)):
            continue
        if agent or deal.get('SOURCE_ID') == SOURCE_AGENT:
            counts = agents
        else:
            department = next((d for d in DEPARTMENTS if name.casefold().startswith(d.casefold() + ' ')), None)
            if not department:
                continue
            key = name.casefold()
            names[key], departments[key] = name, department
            counts = groups[key]
        counts['directed'] += 1
        for metric, field in (('checked_in', CHECK_IN_FIELD), ('shift_1', SHIFT_1_FIELD),
                              ('shift_5', SHIFT_5_FIELD)):
            try:
                reached = date.fromisoformat(str(deal.get(field))[:10]) >= directed
            except ValueError:
                reached = False
            counts[metric] += int(reached)
    keys = sorted(groups, key=lambda k: (DEPARTMENTS.index(departments[k]), k))
    rows = [summarize(names[k], groups[k], departments[k]) for k in keys]
    totals = {m: sum(row[m] for row in rows) for m in METRICS}
    return dict(rows=rows, recruitment=summarize('Итого подбор без агентов', totals),
                agents=summarize('Агенты', agents),
                total=summarize('Итого', {m: totals[m] + agents[m] for m in METRICS}))
