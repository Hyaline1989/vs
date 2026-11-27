"""Изолированные проверки результативности: без приложения, БД и API."""
import ast
from collections import defaultdict
from datetime import date
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[1]
scope = dict(re=re, defaultdict=defaultdict, date=date,
             EXCLUDED_SOURCES=[], SOURCE_AGENT='agent', SOURCE_BISHKEK='bishkek',
             SOURCE_POTOK='potok', FIELD_AGENT_FIO='agent_name',
             FIELD_CC_OPERATOR_REPORT='manager', FIELD_DATE_DIRECTED='directed_date',
             CHECK_IN_FIELD='check_in', SHIFT_1_FIELD='shift1', SHIFT_5_FIELD='shift5')
efficiency = ast.parse((ROOT / 'manager_efficiency.py').read_text(encoding='utf-8-sig'))
nodes = [n for n in efficiency.body if
         isinstance(n, ast.FunctionDef) and n.name == 'is_excluded_manager'
         or isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and
            t.id.startswith('EXCLUDED_MANAGER_') for t in n.targets)]
exec(compile(ast.Module(body=nodes, type_ignores=[]), 'manager_efficiency.py', 'exec'), scope)
tree = ast.parse((ROOT / 'manager_results.py').read_text(encoding='utf-8-sig'))
exec(compile(ast.Module(body=[n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.Assign))],
                        type_ignores=[]), 'manager_results.py', 'exec'), scope)


class DepartmentTests(unittest.TestCase):
    def test_allowed_prefixes(self):
        for prefix in ('Нижегородская', 'Виртуальный', 'Поток'):
            for marker in ('', '(bitrix24) ', '(BITRIX24) '):
                self.assertTrue(scope['eligible_name'](marker + prefix + ' Иванов Иван'))

    def test_other_names_and_partial_prefixes_excluded(self):
        for name in ('Чинарова Яна', 'Сервис Иванов Иван', 'Комплект Иванов Иван',
                     'Опер Иванов Иван', 'Спутник Иванов Иван', 'Потоковый Иван',
                     'Поток', ''):
            self.assertFalse(scope['eligible_name']('(bitrix24) ' + name))

    def test_calls_deals_totals_and_display(self):
        calls = [dict(employee_name='(bitrix24) Виртуальный Иванов Иван', system='Комплект', count=10),
                 dict(employee_name='(bitrix24) Чинарова Яна', system='Комплект', count=1)]
        deals = [dict(manager=name, directed_date='2026-10-01', shift1='2026-10-02')
                 for name in ('Виртуальный Иванов Иван', 'Чинарова Яна', 'Сервис Петров Петр')]
        rows, totals = scope['build_manager_results'](calls, deals)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['manager'], 'Виртуальный Иванов Иван')
        self.assertEqual(totals['calls'], 10)
        self.assertEqual(totals['directed'], 1)
        self.assertEqual(totals['shift_1'], 1)
        self.assertEqual(totals['rates']['directed'], 0.1)


if __name__ == '__main__':
    unittest.main()
