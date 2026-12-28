"""Tests for term dates and pausing workflows in the holidays (GitHub and git are simulated)."""
import json
import os
import sys
import tempfile
import unittest
from datetime import date
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import check_sentral_api  # noqa: E402
import generate_calendar  # noqa: E402
import holiday_mode  # noqa: E402
import school_terms  # noqa: E402

TERMS = school_terms.load_terms(os.path.join(ROOT, 'config.json'), 'does-not-exist.json')


class TermStatusTests(unittest.TestCase):
    def status(self, iso, terms=TERMS):
        return school_terms.get_status(terms, date.fromisoformat(iso))[0]

    def test_manual_dates_cover_this_holiday(self):
        self.assertEqual(self.status('2026-12-17'), 'term')
        self.assertEqual(self.status('2026-12-18'), 'holiday')
        self.assertEqual(self.status('2027-01-27'), 'holiday')
        self.assertEqual(self.status('2027-01-28'), 'term')

    def test_unknown_when_next_term_or_a_term_between_is_missing(self):
        self.assertEqual(self.status('2027-12-20'), 'unknown')
        self.assertEqual(self.status('2027-05-10', [t for t in TERMS if t['term'] != 2]), 'unknown')
        self.assertEqual(self.status('2027-01-05', []), 'unknown')

    def test_health_check_warns_only_when_next_term_is_unknown(self):
        self.assertEqual(check_sentral_api.check_terms(TERMS, date(2027, 9, 1)), [])
        self.assertTrue(check_sentral_api.check_terms(TERMS, date(2027, 11, 1)))

    def test_fetch_keeps_saved_terms_when_sentral_is_down(self):
        client = mock.Mock()
        client._make_request.return_value = {'data': [
            {'attributes': {'year': 2028, 'term': 1, 'startDate': '2028-01-31', 'endDate': '2028-04-07'}},
            {'attributes': {'year': 2028, 'term': 2, 'startDate': None, 'endDate': '2028-07-07'}}]}
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'terms.json')
            fetched = school_terms.fetch_terms(client, date(2027, 12, 1))
            self.assertEqual(len(fetched), 1)
            self.assertTrue(school_terms.update_terms_file(fetched, path))
            self.assertFalse(school_terms.update_terms_file(fetched, path))
            client._make_request.return_value = None
            self.assertFalse(school_terms.update_terms_file(school_terms.fetch_terms(client, date(2027, 12, 1)), path))
            self.assertEqual(school_terms.load_terms('missing.json', path), fetched)


class HolidayModeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.states = {w: 'active' for w in holiday_mode.MANAGED}
        self.ran, self.failing = [], set()

        def api(workflow, action='', method='GET', *extra):
            if method == 'PUT':
                self.states[workflow] = 'disabled_manually' if action == '/disable' else 'active'
            return json.dumps({'state': self.states[workflow]})

        def run_and_wait(workflow):
            self.assertEqual(self.states[workflow], 'active')
            self.ran.append(workflow)
            return workflow not in self.failing

        for target, value in {'PAUSED_FILE': os.path.join(self.tmp.name, 'paused.json'), 'workflow_api': api,
                              'run_and_wait': run_and_wait, 'run': lambda *a: ''}.items():
            patcher = mock.patch.object(holiday_mode, target, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def on(self, iso):
        with mock.patch.object(school_terms, 'sydney_today', return_value=date.fromisoformat(iso)), \
                mock.patch.object(school_terms, 'load_terms', return_value=TERMS):
            return holiday_mode.main()

    def test_pauses_everything_then_restarts_and_runs_it_once(self):
        self.assertEqual(self.on('2026-12-18'), 0)
        self.assertEqual(self.on('2026-12-19'), 0)
        self.assertEqual(set(self.states.values()), {'disabled_manually'})
        self.assertEqual(self.ran, [])
        self.assertEqual(self.on('2027-01-28'), 0)
        self.assertEqual(set(self.states.values()), {'active'})
        self.assertEqual(self.ran, holiday_mode.MANAGED)
        self.on('2027-01-29')
        self.assertEqual(self.ran, holiday_mode.MANAGED)

    def test_does_not_turn_on_a_workflow_somebody_turned_off(self):
        self.states['keep-alive.yml'] = 'disabled_manually'
        self.on('2026-12-18')
        self.on('2027-01-28')
        self.assertEqual(self.states['keep-alive.yml'], 'disabled_manually')
        self.assertNotIn('keep-alive.yml', self.ran)

    def test_retries_the_weekly_update_until_it_succeeds(self):
        self.on('2026-12-18')
        self.failing = {holiday_mode.WEEKLY}
        self.assertEqual(self.on('2027-01-28'), 1)
        self.failing, self.ran = set(), []
        self.assertEqual(self.on('2027-01-28'), 0)
        self.assertEqual(self.ran, [holiday_mode.WEEKLY])

    def test_restarts_if_the_dates_run_out_while_paused(self):
        self.on('2026-12-18')
        self.on('2028-01-05')
        self.assertEqual(set(self.states.values()), {'active'})


class CalendarDayNumberTests(unittest.TestCase):
    def generate(self, day_id):
        record = {'attributes': {'date': '2027-02-03', 'cycle': 2, 'interval': 1, 'isDailyTimetable': True},
                  'relationships': {'day': {'data': {'id': day_id}}}}
        client = mock.Mock()
        client.get_timetable_calendar_dates.return_value = [record]
        with mock.patch.object(generate_calendar.SentralAPIClient, 'from_config', return_value=client), \
                mock.patch.object(generate_calendar, 'load_day_type_mapping', return_value={'8': 'WedB'}), \
                mock.patch.object(generate_calendar, 'load_xml_calendar_fallback', return_value={}):
            return generate_calendar.generate_calendar_json()[0][0]

    def test_uses_the_timetable_day_and_never_the_week_counter(self):
        self.assertEqual((self.generate('8')['day_name'], self.generate('8')['day_number']), ('WedB', 8))
        self.assertEqual(self.generate('99')['day_number'], 0)


if __name__ == '__main__':
    unittest.main()
