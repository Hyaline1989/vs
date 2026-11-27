"""Без сети, приложения и базы данных."""
import ast
from pathlib import Path
from datetime import date
from collections import defaultdict
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
scope = dict(re=re, date=date, defaultdict=defaultdict,
             FIELD_CC_OPERATOR_REPORT='manager', FIELD_AGENT_FIO='agent',
             FIELD_DATE_DIRECTED='directed', SOURCE_AGENT='agent_source',
             EXCLUDED_SOURCES=['repeat'], CHECK_IN_FIELD='settled',
             SHIFT_1_FIELD='first', SHIFT_5_FIELD='fifth')
tree = ast.parse((ROOT / 'recruitment_results.py').read_text(encoding='utf-8'))
exec(compile(ast.Module(body=[n for n in tree.body if isinstance(n, (ast.Assign, ast.FunctionDef))],
                        type_ignores=[]), 'recruitment_results.py', 'exec'), scope)


class RecruitmentTests(unittest.TestCase):
    def report(self, deals):
        return scope['build_recruitment_results'](deals, date(2026, 10, 1), date(2026, 10, 31))

    def deal(self, name, **kwargs):
        return dict(manager=name, directed='2026-10-10', **kwargs)

    def test_departments_and_later_stages(self):
        deals = [self.deal('(bitrix24) ' + d + ' Иванов Иван', settled='2026-10-11',
                           first='2026-11-02', fifth='2026-11-07')
                 for d in scope['DEPARTMENTS']]
        data = self.report(deals)
        self.assertEqual(len(data['rows']), 5)
        self.assertEqual(data['total']['shift_5'], 5)
        self.assertTrue(all('(bitrix24)' not in r['name'] for r in data['rows']))

    def test_agents_and_exclusions(self):
        data = self.report([self.deal('Сервис Иван', agent='Агент Один'),
                            self.deal('', SOURCE_ID='agent_source'),
                            self.deal('Опер Иван'), self.deal('Спутник Иван'),
                            self.deal('Виртуальный Тест'), self.deal('Тест', agent='Агент'),
                            self.deal('Сервис Иван', SOURCE_ID='repeat')])
        self.assertEqual(data['agents']['directed'], 2)
        self.assertEqual(data['recruitment']['directed'], 0)
        self.assertEqual(data['total']['directed'], 2)

    def test_weighted_totals_and_zero_denominator(self):
        data = self.report([self.deal('Поток Иван', settled='2026-10-12'),
                            self.deal('Сервис Петр'), self.deal('Сервис Петр')])
        self.assertEqual(data['total']['rates']['settled'], 1 / 3)
        self.assertIsNone(data['agents']['rates']['first'])

    def test_period_deduplication_and_bad_stage(self):
        deal = self.deal('Поток Иван', ID='1', first='2026-09-01', fifth='N')
        outside = dict(deal, ID='2', directed='2026-09-30')
        data = self.report([deal, deal, outside])
        self.assertEqual(data['total']['directed'], 1)
        self.assertEqual(data['total']['shift_1'], 0)

    def test_endpoint_checks_vip_before_loading(self):
        tree = ast.parse((ROOT / 'routes/service_reports.py').read_text(encoding='utf-8-sig'))
        fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'get_recruitment')
        fn.decorator_list = []
        sentinel = object()
        namespace = {'_can_view_shifts': lambda: sentinel}
        exec(compile(ast.Module(body=[fn], type_ignores=[]), 'route', 'exec'), namespace)
        self.assertIs(namespace['get_recruitment'](), sentinel)


if __name__ == '__main__':
    unittest.main()
