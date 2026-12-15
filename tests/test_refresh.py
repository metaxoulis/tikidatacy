import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from learning_engine.refresh import apply_fd_fixtures, fd_results, parse_cyprus, safe_to_replace, utc, UK, BUDAPEST

PAGE = '''<div>2026. október 18. vasárnap</div><span>17:00</span><span>17:00</span><b>Omonia Aradippou</b>
<i>0</i><i>2</i><b>AEL Limassol</b><span>18:00</span><span>18:00</span><b>Aris Limassol</b><i>1</i><i>1</i><b>AEK Larnaca</b>
<div>2026. december 19. szombat</div><span>16:00</span><span>16:00</span><b>Pafos FC</b><b>Nea Salamis</b>
<script>var x = "2026. május 1. 12:00";</script><p>Tabella</p><p>1</p><p>2</p>'''


class CyprusParserTests(unittest.TestCase):
    def test_results_and_fixtures_are_read_with_their_day(self):
        rows = parse_cyprus(PAGE)
        self.assertEqual([(r['day'], r['home'], r['away'], r['hg'], r['ag']) for r in rows], [
            ('2026-10-18', 'Omonia Aradippou', 'AEL Limassol', 0, 2),
            ('2026-10-18', 'Aris Limassol', 'AEK Larnaca', 1, 1),
            ('2026-12-19', 'Pafos FC', 'Nea Salamis', None, None)])

    def test_budapest_and_uk_times_become_utc(self):
        self.assertEqual(utc('2026-10-18', '17:00', BUDAPEST), ('2026-10-18', '15:00'))  # CEST, UTC+2
        self.assertEqual(utc('2026-12-19', '16:00', BUDAPEST), ('2026-12-19', '15:00'))  # CET, UTC+1
        self.assertEqual(utc('2026-12-19', '15:00', UK), ('2026-12-19', '15:00'))


class FootballDataTests(unittest.TestCase):
    def test_results_are_mapped_and_disputed_or_unplayed_rows_left_out(self):
        rows = [{'Date': '07/11/2026', 'HomeTeam': 'Mainz', 'AwayTeam': 'Bayern Munich', 'FTHG': '1', 'FTAG': '2'},
                {'Date': '08/11/2026', 'HomeTeam': 'Dortmund', 'AwayTeam': 'Mainz', 'FTHG': '3', 'FTAG': '0', 'Time': '17:30'},
                {'Date': '09/11/2026', 'HomeTeam': 'Dortmund', 'AwayTeam': 'Promoted', 'FTHG': '', 'FTAG': ''}]
        with patch('learning_engine.refresh.DISPUTED', {'D1': {('2026-11-07', 'Mainz', 'Bayern Munich')}}):
            out, unmapped = fd_results('D1', rows, {'Dortmund': 'Borussia Dortmund', 'Mainz': '1. FSV Mainz 05'})
        self.assertEqual(out, [{'date': '2026-11-08', 'team1': 'Borussia Dortmund', 'team2': '1. FSV Mainz 05', 'score': {'ft': [3, 0]}, 'time': '17:30'}])
        self.assertEqual(unmapped, [])

    def test_fixture_dates_move_only_for_coming_matches(self):
        fixtures = {'en.1': {'matches': [{'date': '2026-12-20', 'team1': 'Arsenal FC', 'team2': 'Chelsea FC'}]}}
        rows = [{'Div': 'E0', 'Date': '21/12/2026', 'Time': '20:00', 'HomeTeam': 'Arsenal', 'AwayTeam': 'Chelsea'},
                {'Div': 'E0', 'Date': '10/12/2026', 'Time': '20:00', 'HomeTeam': 'Fulham', 'AwayTeam': 'Chelsea'}]
        moved = apply_fd_fixtures(rows, {'en.1': {'Arsenal': 'Arsenal FC', 'Chelsea': 'Chelsea FC'}}, fixtures, date(2026, 12, 13))
        self.assertEqual(moved, 1)
        self.assertEqual(fixtures['en.1']['matches'], [{'date': '2026-12-21', 'team1': 'Arsenal FC', 'team2': 'Chelsea FC', 'time': '20:00', 'timezone': 'UTC'}])

    def test_a_short_download_never_replaces_a_fuller_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / 'x.json'
            p.write_text(json.dumps({'matches': [{}] * 100}))
            self.assertFalse(safe_to_replace(p, 50))
            self.assertTrue(safe_to_replace(p, 100))
            self.assertTrue(safe_to_replace(Path(tmp) / 'absent.json', 1))


if __name__ == '__main__':
    unittest.main()
