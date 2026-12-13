import json
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from learning_engine.forecast import forecast, prospective_record, upcoming, write_predictions
from learning_engine.sources import Match


def m(home, away, day, hg=None, ag=None, league='en.1', ds='of'):
    return Match(league, '2026-27', day, home, away, hg, ag, ds)


def season(start=date(2026, 8, 1)):
    """A round robin of 10 teams, twice, with plausible scores: enough history for predict()."""
    teams = [f'T{i}' for i in range(10)]
    rows, d = [], start
    for k in range(2):
        for i, h in enumerate(teams):
            for j, a in enumerate(teams):
                if h != a and (i + j + k) % 2 == 0:
                    rows.append(m(h, a, d, (i * 7 + j) % 4, (j * 3 + i) % 3))
                    d += timedelta(hours=6)
    return [Match(r.league, r.season, r.day if isinstance(r.day, date) else r.day.date(), r.home, r.away, r.home_goals, r.away_goals, r.dataset) for r in rows]


class UpcomingTests(unittest.TestCase):
    def test_window_played_pairings_and_fixture_files_override_dates(self):
        today = date(2026, 12, 13)
        games = [m('A', 'B', date(2026, 12, 12)),            # stale OpenFootball date, really played later
                 m('C', 'D', date(2026, 12, 20)),
                 m('E', 'F', date(2026, 10, 1), 1, 0),        # played
                 m('G', 'H', date(2026, 12, 15), league='de.1')]
        extra = [m('A', 'B', date(2026, 12, 14), ds='fix'), m('E', 'F', date(2026, 12, 16), ds='fix'),
                 m('I', 'J', date(2027, 3, 1), ds='fix')]     # outside the 21-day window
        got = {(x.home, x.away, x.day) for x in upcoming(games, extra, today)}
        self.assertEqual(got, {('A', 'B', date(2026, 12, 14)), ('G', 'H', date(2026, 12, 15))})


class ForecastTests(unittest.TestCase):
    def test_probabilities_are_valid_and_unknown_teams_are_skipped(self):
        hist = season()
        target = hist[-1].day + timedelta(days=10)
        out = forecast(hist, [m('T1', 'T2', target), m('T1', 'Promoted', target)], asof=target - timedelta(days=1), prior=6, decay=180)
        self.assertEqual(out['count'], 1)
        p = out['predictions'][0]
        self.assertAlmostEqual(p['p1'] + p['px'] + p['p2'], 1, places=3)
        self.assertTrue(all(0 < p[k] < 1 for k in ('p1', 'px', 'p2', 'over25', 'btts')))
        self.assertEqual(out['skipped_insufficient_history'][0]['away'], 'Promoted')

    def test_only_forecasts_made_before_the_fixture_date_are_scored(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            pred = lambda h, a, d, p1: {'home': h, 'away': a, 'date': d, 'p1': p1, 'px': .2, 'p2': .8 - p1}
            write_predictions({'generated_for': '2026-12-10', 'predictions': [pred('A', 'B', '2026-12-12', .6), pred('C', 'D', '2026-12-10', .6)]}, base)
            write_predictions({'generated_for': '2026-12-11', 'predictions': [pred('A', 'B', '2026-12-12', .1)]}, base)
            finals = [m('A', 'B', date(2026, 12, 12), 2, 0), m('C', 'D', date(2026, 12, 10), 0, 1)]
            # A-B: the earliest pre-match forecast (home win) counts and is right; C-D was made on match day, so it is not counted.
            self.assertEqual(prospective_record(finals, base), {'evaluated': 1, 'correct': 1, 'accuracy': 1.0})
            self.assertTrue(json.loads((base / 'latest.json').read_text())['generated_for'] == '2026-12-11')


if __name__ == '__main__':
    unittest.main()
