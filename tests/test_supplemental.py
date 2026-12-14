import json
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path

from learning_engine.sources import Match, load_supplement, merge_supplement


def m(home, away, day, hg=None, ag=None, ds='2026-27/en.1.json'):
    return Match('en.1', '2026-27', day, home, away, hg, ag, ds)


class SupplementTests(unittest.TestCase):
    def test_fills_only_missing_scores_and_keeps_recorded_ones(self):
        base = [m('A', 'B', date(2026, 10, 3)), m('C', 'D', date(2026, 9, 1), 2, 0)]
        extra = [m('A', 'B', date(2026, 10, 4), 1, 1, 'sup'), m('C', 'D', date(2026, 9, 1), 5, 5, 'sup')]
        out, stats = merge_supplement(base, extra)
        self.assertEqual(stats, {'filled': 1, 'already_scored': 1, 'added': 0})
        ab = next(x for x in out if x.home == 'A')
        self.assertEqual((ab.home_goals, ab.away_goals, ab.day), (1, 1, date(2026, 10, 4)))
        cd = next(x for x in out if x.home == 'C')
        self.assertEqual((cd.home_goals, cd.away_goals), (2, 0))

    def test_adds_pairings_missing_from_base(self):
        out, stats = merge_supplement([], [m('E', 'F', date(2026, 11, 1), 0, 3, 'sup')])
        self.assertEqual(stats['added'], 1)
        self.assertEqual(len(out), 1)

    def test_loader_rejects_bad_scores_and_skips_absent_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(load_supplement('2026-27', 'xx.1', Path(tmp)), ([], None))
            d = Path(tmp) / '2026-27'
            d.mkdir()
            (d / 'en.1.json').write_text(json.dumps({'matches': [
                {'date': '2026-10-01', 'team1': 'A', 'team2': 'B', 'score': {'ft': [1, 0]}},
                {'date': '2026-10-02', 'team1': 'C', 'team2': 'D', 'score': {'ft': [-1, 0]}}]}))
            rows, meta = load_supplement('2026-27', 'en.1', Path(tmp))
            self.assertEqual([(r.home, r.home_goals) for r in rows], [('A', 1)])
            self.assertEqual(meta['records'], 1)

    def test_shipped_files_have_no_future_scores(self):
        for f in (Path(__file__).resolve().parent.parent / 'data' / 'supplemental').glob('*/*.json'):
            season, league = f.parent.name, f.stem
            rows, _ = load_supplement(season, league, f.parent.parent)
            self.assertTrue(rows, f)
            # The files are refreshed twice a day, so the bound is today (UTC), not a fixed date.
            today = datetime.now(timezone.utc).date()
            self.assertTrue(all(r.day <= today for r in rows), f)


if __name__ == '__main__':
    unittest.main()
