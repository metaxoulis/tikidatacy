import unittest
from dataclasses import replace
from datetime import date, timedelta

from learning_engine.market import attach, fair, implied_goals, rows_from_csv, strip
from learning_engine.model import predict, score_probabilities
from learning_engine.sources import Match


def history(market=None):
    teams, out, day = [f'T{i}' for i in range(10)], [], date(2026, 1, 1)
    for i, h in enumerate(teams):
        for j, a in enumerate(teams):
            if h != a:
                m = Match('en.1', '2026-27', day, h, a, 1, 1, 'x')  # every result is 1-1
                out.append(replace(m, market_home=2.0 if i == 0 else 1.2, market_away=2.0 if j == 0 else 1.2) if market else m)
                day += timedelta(days=1)
    return out


class MarketTests(unittest.TestCase):
    def test_implied_goals_recover_the_rates_behind_the_probabilities(self):
        for lh, la in ((1.6, 1.1), (.5, 2.4), (3.3, .4)):
            s = score_probabilities(lh, la)
            eh, ea = implied_goals(s['home'], s['away'], s['over25'])
            self.assertAlmostEqual(eh, lh, places=3)
            self.assertAlmostEqual(ea, la, places=3)

    def test_margin_is_removed(self):
        self.assertAlmostEqual(sum(fair([1.9, 3.5, 4.0])), 1)

    def test_unplayed_or_incomplete_rows_are_left_out(self):
        ok = {'Date': '20/12/2026', 'HomeTeam': 'A', 'AwayTeam': 'B', 'FTHG': '1', 'FTAG': '0', 'AvgCH': '2', 'AvgCD': '3.4', 'AvgCA': '4', 'AvgC>2.5': '1.9', 'AvgC<2.5': '1.9'}
        rows = rows_from_csv([ok, ok | {'FTHG': ''}, ok | {'AvgCD': ''}], {'A': 'Alpha'})
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][:3], ['2026-12-20', 'Alpha', 'B'])

    def test_attach_uses_the_nearest_date_and_never_an_unplayed_match(self):
        d = date(2026, 3, 1)
        store = {'gr.1': {'2025-26': [['2025-11-01', 'A', 'B', 1.0, 1.0], ['2026-03-02', 'A', 'B', 2.0, .5]]}}
        done, todo = Match('gr.1', '2025-26', d, 'A', 'B', 1, 0, 'x'), Match('gr.1', '2025-26', d, 'A', 'B', None, None, 'x')
        got = attach([done, todo], store)
        self.assertEqual((got[0].market_home, got[0].market_away), (2.0, .5))
        self.assertIsNone(got[1].market_home)
        self.assertEqual(strip(got), [done, todo])

    def test_strength_comes_from_market_figures_but_not_inside_the_buffer(self):
        h = history(market=True)
        t = Match('en.1', '2026-27', h[-1].day + timedelta(days=10), 'T0', 'T5', None, None, 'x')
        strong, level = predict(h, t)['p'], predict(strip(h), t)['p']
        self.assertGreater(strong['home'], level['home'] + .1)
        late = Match('en.1', '2026-27', t.day - timedelta(days=1), 'T0', 'T6', 0, 5, 'x', .2, 4.0)
        self.assertEqual(predict(h + [late], t), predict(h, t))


if __name__ == '__main__':
    unittest.main()
