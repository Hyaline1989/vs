import unittest
from openpyxl import load_workbook
from vip_table_export import build_vip_table_xlsx


class VipExportTests(unittest.TestCase):
    def payload(self):
        return dict(kind='recruitment', **{'from':'2026-10-01', 'to':'2026-10-31'},
                    headers=['Сотрудник', 'Конверсия'], rows=[[
                        dict(value='=Иванов', color='DCE1F3'),
                        dict(value=1/3, percent=True, color='D9EAD3')]], notes=['Период по дате направления'])

    def test_types_precision_colors_and_formula_safety(self):
        output, name = build_vip_table_xlsx(self.payload())
        ws = load_workbook(output).active
        self.assertEqual(ws['A5'].data_type, 's')
        self.assertEqual(ws['A5'].value, '=Иванов')
        self.assertAlmostEqual(ws['B5'].value, 1/3)
        self.assertEqual(ws['B5'].number_format, '0.0%')
        self.assertEqual(ws['A5'].fill.fgColor.rgb, '00DCE1F3')
        self.assertIn('2026-10-31', name)

    def test_missing_is_not_zero(self):
        data = self.payload()
        data['kind'] = 'demand'
        data['rows'][0][1]['value'] = None
        output, _ = build_vip_table_xlsx(data)
        self.assertEqual(load_workbook(output).active['B5'].value, '—')

    def test_invalid_period_and_numbers(self):
        data = self.payload()
        data['rows'][0][1]['value'] = float('nan')
        with self.assertRaises(ValueError): build_vip_table_xlsx(data)
        data = self.payload()
        data['to'] = '2026-09-01'
        with self.assertRaises(ValueError): build_vip_table_xlsx(data)


if __name__ == '__main__':
    unittest.main()
