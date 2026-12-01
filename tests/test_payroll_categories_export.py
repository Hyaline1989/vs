import unittest
from unittest.mock import patch
from datetime import date
from openpyxl import load_workbook
import payroll_calculation
from payroll_export import build_payroll_xlsx


class FakeConnection:
    def close(self): pass
    def execute(self, query):
        if 'objects_settings' in query: return [(1, 'Форум Авто')]
        if 'candidate_rates' in query:
            return [(1, '2026-10-01', 2500, 'priority'), (1, '2026-10-02', 2500, 'manual'),
                    (1, '2026-10-03', 4000, 'priority'), (1, '2026-10-04', 5000, 'manual')]
        return [('2026-10-01', 'Форум Авто', 0), ('2026-10-03', 'Форум Авто', 1),
                ('2026-10-04', 'Форум Авто', 1)]


class CategoryExportTests(unittest.TestCase):
    def report(self):
        deals = [dict(deal_id=i, candidate='=Кандидат', staff='Анна', object_name='Форум Авто',
                      directed_date=f'2026-10-0{i}', shift_date='2026-10-10') for i in range(1, 6)]
        with patch.object(payroll_calculation.sqlite3, 'connect', return_value=FakeConnection()):
            report = payroll_calculation.calculate('unused', deals, today=date(2026, 11, 1))
        report['month'] = '2026-10'
        return report

    def test_categories_are_disjoint_and_amounts_unchanged(self):
        report = self.report()
        self.assertEqual(report['totals']['priority_candidates'], 3)
        self.assertEqual(report['totals']['regular_candidates'], 2)
        self.assertEqual(report['totals']['candidates'], 5)
        self.assertEqual(report['totals']['amount'], 16500)

    def test_excel_matches_counts_and_protects_text(self):
        output, name = build_payroll_xlsx(self.report())
        wb = load_workbook(output)
        self.assertEqual(wb.sheetnames, ['Начисления', 'Кандидаты'])
        self.assertEqual([wb['Начисления'].cell(3,c).value for c in range(2,6)], [3,2,0,16500])
        self.assertEqual(wb['Кандидаты']['B3'].data_type, 's')
        self.assertEqual(wb['Кандидаты']['D3'].number_format, 'dd.mm.yyyy')
        self.assertEqual(name, 'payroll_komplekt_2026-10.xlsx')


if __name__ == '__main__': unittest.main()
