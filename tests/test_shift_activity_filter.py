import unittest
from datetime import date
from unittest.mock import patch

from shift_attendance_store import report_for_period


class ActivityFilterTests(unittest.TestCase):
    def report(self, counts, today, start=date(2026, 11, 1), end=date(2026, 11, 5), reasons=None, **kwargs):
        snapshot = {'objects': [{'name': 'Объект', 'counts': counts,
                                 'reasons': reasons if reasons is not None else [None] * len(counts)}]}
        with patch('shift_attendance_store.read_snapshot', return_value=snapshot):
            return report_for_period(start, end, today=today, **kwargs)

    def test_before_tenth_visible(self):
        self.assertEqual(len(self.report([0]*30, date(2026, 11, 9))['objects']), 1)

    def test_tenth_hidden_and_checkbox_restores(self):
        report = self.report([0]*30, date(2026, 11, 10))
        self.assertEqual(report['objects'], [])
        self.assertEqual(report['totals'], [0]*5)
        self.assertEqual(report['hidden_count'], 1)
        self.assertEqual(len(self.report([0]*30, date(2026, 11, 10), show_inactive=True)['objects']), 1)

    def test_activity_outside_selected_days_restores(self):
        counts = [0]*30
        counts[14] = 2
        self.assertEqual(len(self.report(counts, date(2026, 11, 25))['objects']), 1)

    def test_future_activity_does_not_count(self):
        counts = [0]*30
        counts[29] = 2
        self.assertEqual(self.report(counts, date(2026, 11, 25))['objects'], [])

    def test_unknown_data_remains_visible(self):
        counts = [0]*30
        counts[0] = None
        self.assertEqual(len(self.report(counts, date(2026, 11, 25))['objects']), 1)

    def test_completed_month_whole_month(self):
        self.assertEqual(self.report([0]*30, date(2026, 12, 1))['objects'], [])
        counts = [0]*30
        counts[-1] = 1
        self.assertEqual(len(self.report(counts, date(2026, 12, 1))['objects']), 1)

    def test_missing_sheet_hidden_after_tenth_and_in_completed_month(self):
        for today in (date(2026, 11, 10), date(2026, 11, 25), date(2026, 12, 1)):
            with self.subTest(today=today):
                report = self.report([None]*30, today, reasons=['sheet_missing']*30)
                self.assertEqual(report['objects'], [])
                self.assertEqual(report['hidden_count'], 1)
                self.assertFalse(any(report['incomplete']))

    def test_missing_sheet_visible_before_tenth_and_with_checkbox(self):
        self.assertEqual(len(self.report([None]*30, date(2026, 11, 9),
                                        reasons=['sheet_missing']*30)['objects']), 1)
        self.assertEqual(len(self.report([None]*30, date(2026, 11, 25),
                                        reasons=['sheet_missing']*30,
                                        show_inactive=True)['objects']), 1)

    def test_other_errors_not_hidden(self):
        for reason in ('source_unavailable', 'layout_unknown', 'calendar_incomplete', 'sheet_ambiguous'):
            with self.subTest(reason=reason):
                self.assertEqual(len(self.report([None]*30, date(2026, 11, 25),
                                                reasons=[reason]*30)['objects']), 1)


if __name__ == '__main__':
    unittest.main()
