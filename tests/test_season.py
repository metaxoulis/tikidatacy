import unittest
from datetime import date

from learning_engine.season import build
from learning_engine.sources import Match

M = lambda n, h, a, hg, ag, season='2026-27', lg='gr.1': Match(lg, season, date(2026, 11, n), h, a, hg, ag, 'x')


class SeasonTests(unittest.TestCase):
    def test_only_finished_games_of_this_season_up_to_today(self):
        doc = build([M(8, 'B', 'A', 1, 1), M(1, 'A', 'B', 2, 0), M(9, 'A', 'C', None, None), M(2, 'A', 'B', 5, 5, '2025-26'), M(20, 'A', 'B', 1, 0)], date(2026, 11, 10))
        lg = doc['leagues']['greece']
        self.assertEqual(lg['teams'], ['A', 'B'])
        self.assertEqual(lg['rows'], [['2026-11-01', 0, 1, 2, 0], ['2026-11-08', 1, 0, 1, 1]])
        self.assertIn('Volos NFC', lg['deductions'])


if __name__ == '__main__':
    unittest.main()
