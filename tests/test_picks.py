import json
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from learning_engine.picks import choose, form, likeliest_score, lock, score, wins

NOW = datetime(2026, 12, 26, 14, 0, tzinfo=timezone.utc)


def row(home, p1, px, p2, over=.5, btts=.5, day='2026-12-27', **k):
    return {'league': 'epl', 'date': day, 'home': home, 'away': home + ' rival', 'p1': p1, 'px': px, 'p2': p2, 'over25': over, 'btts': btts, 'xg_home': 1.6, 'xg_away': .9} | k


ROWS = [row('A', .7, .2, .1, over=.45), row('B', .3, .32, .38, over=.64, btts=.61), row('C', .2, .2, .6), row('D', .5, .26, .24)]


class PicksTests(unittest.TestCase):
    def test_highest_probability_wins_each_category(self):
        got = {p['cat']: p for p in choose(ROWS, lambda r: {})}
        self.assertEqual([(l['home'], l['sel']) for l in got['triple']['legs']], [('A', '1'), ('C', '2'), ('D', '1')])
        self.assertAlmostEqual(got['double']['p'], .42)
        self.assertEqual((got['std']['legs'][0]['home'], got['over']['legs'][0]['home'], got['gg']['legs'][0]['home'], got['draw']['legs'][0]['home']), ('A', 'B', 'B', 'B'))

    def test_form_never_replaces_the_team_names(self):
        leg = choose(ROWS, lambda r: {'home': {'form': 'WWWWW'}, 'away': None})[0]['legs'][0]
        self.assertEqual((leg['home'], leg['away'], leg['home_form'], 'away_form' in leg), ('A', 'A rival', {'form': 'WWWWW'}, False))

    def test_no_pick_below_even_chances_and_none_on_a_thin_day(self):
        cats = {p['cat'] for p in choose([r | {'over25': .4} for r in ROWS], lambda r: {})}
        self.assertNotIn('over', cats)
        self.assertEqual(choose(ROWS[:2], lambda r: {}), [])

    def test_outcomes(self):
        self.assertTrue(wins('1', 2, 1) and wins('X', 0, 0) and wins('O', 2, 1) and wins('GG', 1, 1) and wins('2-1', 2, 1))
        self.assertFalse(wins('O', 1, 1) or wins('GG', 3, 0) or wins('2-1', 1, 2) or wins('2', 1, 1))
        self.assertEqual(likeliest_score(1.6, .9)[0], '1-0')

    def test_locked_day_is_never_rewritten_and_started_matches_are_left_out(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            today = [r | {'date': '2026-12-26', 'kickoff': k} for r, k in zip(ROWS, ('2026-12-26T12:30Z', '2026-12-26T15:00Z', '2026-12-26T17:30Z', '2026-12-26T20:00Z'))]
            self.assertEqual(lock(ROWS + today, {}, NOW, base, {}), ['2026-12-26', '2026-12-27'])
            doc = json.loads((base / 'days' / '2026-12-26.json').read_text(encoding='utf-8'))
            self.assertNotIn('A', [l['home'] for p in doc['picks'] for l in p['legs']])  # kicked off at 12:30
            self.assertEqual(lock([r | {'p1': .01} for r in ROWS], {}, NOW + timedelta(hours=7), base, {}), [])

    def test_scoring_counts_losses_and_voids(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            lock(ROWS, {}, NOW, base, {})
            d = date(2026, 12, 27)
            res = {'epl': [(d, 'A', 'A rival', 2, 0), (d, 'C', 'C rival', 1, 1), (d, 'B', 'B rival', 2, 2)]}
            out = score(res, date(2026, 12, 28), base)
            state = {p['cat']: p['result'] for p in out['days'][0]['picks']}
            self.assertEqual((state['std'], state['over'], state['gg'], state['draw'], state['double'], state['triple']), ('won', 'won', 'won', 'won', 'lost', 'lost'))
            self.assertEqual(out['summary']['std'], {'won': 1, 'settled': 1, 'expected': .7})
            late = score({}, date(2027, 1, 10), base)
            self.assertEqual({p['result'] for p in late['days'][0]['picks']}, {'void'})
            self.assertEqual(late['summary']['std']['settled'], 0)

    def test_form_uses_only_earlier_games(self):
        rows = [(date(2026, 12, i), 'A', 'B', 1, 0) for i in range(1, 7)] + [(date(2026, 12, 27), 'A', 'B', 0, 9)]
        self.assertEqual(form(rows, 'A', date(2026, 12, 27)), {'form': 'WWWWW', 'games': 6, 'scored': 1.0, 'conceded': 0.0})


if __name__ == '__main__':
    unittest.main()
