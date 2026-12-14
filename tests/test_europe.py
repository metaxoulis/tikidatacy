import unittest
from datetime import date, timedelta

from learning_engine.europe import Game, fit, probabilities, games


def league(prefix, lg, start, scores):
    """A double round robin of four clubs; scores[i] is club i's typical goals."""
    out, day = [], start
    teams = [f'{prefix}{i}' for i in range(4)]
    for _ in range(4):
        for i, h in enumerate(teams):
            for j, a in enumerate(teams):
                if i != j:
                    out.append(Game(day, lg, h, a, scores[i], scores[j], False))
                    day += timedelta(days=1)
    return out


class EuropeTests(unittest.TestCase):
    def setUp(self):
        start = date(2025, 8, 1)
        # Same shape of domestic results in both leagues: club 0 dominates its own league.
        self.history = league('S', 'esp.1', start, [3, 1, 1, 0]) + league('C', 'cyp.1', start, [3, 1, 1, 0])
        # In cup games the strong league's clubs beat the weak league's clubs.
        day = start + timedelta(days=60)
        for i in range(4):
            for j in range(4):
                self.history.append(Game(day, 'uefa.champions', f'S{i}', f'C{j}', 2, 0, False))
                self.history.append(Game(day + timedelta(days=7), 'uefa.champions', f'C{j}', f'S{i}', 0, 1, False))
                day += timedelta(days=1)
        self.asof = day + timedelta(days=10)

    def test_league_coefficient_puts_weak_league_champion_behind_strong_club(self):
        r = fit(self.history, self.asof, iters=60)
        self.assertGreater(r.coefficient('S1'), r.coefficient('C0'))
        # the Cypriot champion away at a middling Spanish club is the underdog
        p = probabilities(r, 'S1', 'C0')['p']
        self.assertGreater(p['home'], p['away'])

    def test_no_games_within_three_days_are_used(self):
        r1 = fit(self.history, self.asof, iters=20)
        late = [Game(self.asof - timedelta(days=1), 'uefa.champions', 'C0', 'S0', 9, 0, False)]
        r2 = fit(self.history + late, self.asof, iters=20)
        self.assertEqual(probabilities(r1, 'S0', 'C0'), probabilities(r2, 'S0', 'C0'))

    def test_unknown_team_is_skipped_not_guessed(self):
        r = fit(self.history, self.asof, iters=10)
        self.assertIsNone(probabilities(r, 'S0', 'Nobody'))

    def test_only_cup_fixtures_are_forecast(self):
        store = {'teams': {}, 'events': {
            '1': ['1', '2026-12-17T17:45Z', 'uefa.europa.conf', 'a', 'b', None, None, 0, 'pre'],
            '2': ['2', '2026-12-17T17:45Z', 'eng.1', 'c', 'd', None, None, 0, 'pre'],
            '3': ['3', '2026-12-10T17:45Z', 'uefa.europa.conf', 'a', 'd', 2, 1, 0, 'post']}}
        done, todo = games(store, [])
        self.assertEqual([(g.home, g.away) for g in todo], [('a', 'b')])
        self.assertEqual([(g.hg, g.ag) for g in done], [(2, 1)])


if __name__ == '__main__':
    unittest.main()
