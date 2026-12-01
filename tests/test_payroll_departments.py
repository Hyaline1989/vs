"""Проверка отбора без запуска приложения, сети и базы."""
import ast
from pathlib import Path
import unittest


tree = ast.parse((Path(__file__).resolve().parents[1] / 'bitrix_api.py').read_text(encoding='utf-8'))
method = next(n for cls in tree.body if isinstance(cls, ast.ClassDef)
              for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == 'get_payroll_deals')
scope = dict(SOURCE_AGENT='agent', SOURCE_BISHKEK='bishkek', SOURCE_POTOK='potok',
             FIELD_CC_OPERATOR_REPORT='staff', FIELD_COMPANY='company',
             FIELD_DATE_DIRECTED='directed', FIELD_WORKED_1_SHIFT='shift')
exec(compile(ast.Module(body=[method], type_ignores=[]), '<payroll>', 'exec'), scope)


class FakeAPI:
    get_payroll_deals = scope['get_payroll_deals']

    def _get_filtered_deals(self, *args):
        return [dict(ID=str(i), SOURCE_ID=src, staff=staff, company='1')
                for i, (src, staff) in enumerate([
                    ('other', 'Нижегородская Анна'), ('other', 'Виртуальный Ольга'),
                    ('other', 'Поток Ирина'), ('potok', 'Мария'),
                    ('potok', 'Сервис Елена'), ('agent', 'Поток Агент'),
                    ('bishkek', 'Поток Бишкек'), ('other', 'Бишкек Иван')])]

    def _get_companies_info(self, ids):
        return {'1': 'Объект'}

    def _extract_date(self, value):
        return ''


class DepartmentTests(unittest.TestCase):
    def test_disjoint_departments(self):
        api = FakeAPI()
        self.assertEqual([d['deal_id'] for d in api.get_payroll_deals('', '')], ['0', '1'])
        self.assertEqual([d['deal_id'] for d in api.get_payroll_deals('', '', 'potok')], ['2', '3'])

    def test_placeholders_cannot_calculate(self):
        for department in ('bishkek', 'service', 'unknown'):
            with self.assertRaises(ValueError):
                FakeAPI().get_payroll_deals('', '', department)


if __name__ == '__main__':
    unittest.main()
