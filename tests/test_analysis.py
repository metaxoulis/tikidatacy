import unittest
from datetime import date

from learning_engine.analysis import build, record, table
from learning_engine.odds import merge, parse
from learning_engine.sources import Match

D = lambda n: date(2026, 11, n)
ROWS = [(D(1), 'A', 'B', 2, 0), (D(8), 'B', 'A', 1, 1), (D(15), 'A', 'C', 0, 3), (D(22), 'C', 'B', 1, 0)]
GAMES = [Match('en.1', '2026-27', *r[:1], r[1], r[2], r[3], r[4], 'x') for r in ROWS]


class AnalysisTests(unittest.TestCase):
    def test_table_orders_by_points_then_goal_difference(self):
        t = table(ROWS)
        self.assertEqual([k for k, _ in sorted(t.items(), key=lambda kv: kv[1]['pos'])], ['C', 'A', 'B'])
        self.assertEqual(t['A'], {'pos': 2, 'of': 3, 'played': 3, 'points': 4})
        self.assertEqual(table(ROWS, {'A': 3, 'Unknown': 1})['A']['points'], 1)

    def test_record_counts_from_the_teams_side(self):
        self.assertEqual(record(ROWS[:3], 'A'), {'w': 1, 'd': 1, 'l': 1, 'gf': 3, 'ga': 4})

    def test_facts_use_only_earlier_games_and_the_right_venue(self):
        later = ROWS + [(D(29), 'A', 'B', 9, 0)]
        odds = [{'league': 'epl', 'date': '2026-11-29', 'home': 'A', 'away': 'B', 'as_of': 'x', 'books': {}}]
        doc = build([{'league': 'epl', 'date': '2026-11-29', 'home': 'A', 'away': 'B'}], GAMES, {'epl': later}, odds)[0]
        self.assertEqual(doc['h']['venue'], {'w': 1, 'd': 0, 'l': 1, 'gf': 2, 'ga': 3})
        self.assertEqual(doc['a']['venue'], {'w': 0, 'd': 0, 'l': 2, 'gf': 0, 'ga': 3})
        self.assertEqual((len(doc['h']['last']), len(doc['h2h']), doc['h']['ten']), (3, 2, {'n': 3, 'over25': 1, 'btts': 1, 'clean': 1}))
        self.assertIn('odds', doc)


class OddsTests(unittest.TestCase):
    ROW = {'Div': 'E0', 'Date': '27/12/2026', 'Time': '14:00', 'HomeTeam': 'Coventry', 'AwayTeam': 'Chelsea', 'B365H': '4.5', 'B365D': '4.5', 'B365A': '1.65',
           'AvgH': '4.62', 'AvgD': '4.27', 'AvgA': '1.63', 'Avg>2.5': '1.5', 'Avg<2.5': '2.48', 'BWH': '', 'BWD': '4.2', 'BWA': '1.65'}

    def test_prices_are_mapped_and_incomplete_books_left_out(self):
        got = parse([self.ROW, self.ROW | {'Div': 'E1'}, self.ROW | {'AvgH': ''}], {'en.1': {'Coventry': 'Coventry City FC'}}, 'T')
        self.assertEqual(len(got), 1)
        self.assertEqual((got[0]['league'], got[0]['home'], sorted(got[0]['books'])), ('epl', 'Coventry City FC', ['average', 'bet365']))
        self.assertEqual(got[0]['books']['average'], {'1x2': [4.62, 4.27, 1.63], 'ou25': [1.5, 2.48]})

    def test_merge_replaces_prices_and_drops_played_matches(self):
        m = lambda home, day, tag: {'league': 'epl', 'date': day, 'home': home, 'away': 'Z', 'as_of': tag, 'books': {}}
        got = merge([m('A', '2026-12-25', 'old'), m('B', '2026-12-27', 'old'), m('C', '2026-12-28', 'old')], [m('B', '2026-12-27', 'new')], date(2026, 12, 26))
        self.assertEqual([(x['home'], x['as_of']) for x in got], [('B', 'new'), ('C', 'old')])


if __name__ == '__main__':
    unittest.main()
