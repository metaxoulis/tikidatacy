"""What the betting market expected in PAST matches, as a cleaner measure of team strength than goals alone.

Closing average odds (football-data.co.uk) of finished matches are stripped of the bookmaker margin and turned into the
two expected-goal figures that reproduce them under the same Poisson score model. The league model then learns attack and
defence from those figures instead of the (much noisier) goals scored. A match's own odds are never used to forecast it:
the three-day result buffer applies to these figures exactly as it does to results.
Only the derived figures are stored (data/market/expected.json), not the odds.
"""
from __future__ import annotations
import json
from dataclasses import replace
from datetime import date
from math import exp, log
from pathlib import Path
from .model import score_probabilities
from .refresh import FD_LEAGUES, fd_date, fetch, parse_fd_csv
from .sources import SEASONS, Match

STORE = Path(__file__).resolve().parent.parent / 'data' / 'market' / 'expected.json'
URL = 'https://football-data.co.uk/mmz4281/{yy}/{code}.csv'
LOW, HIGH = .15, 4.0


def fair(odds: list[float]) -> list[float]:
    """Probabilities from decimal odds with the margin removed proportionally."""
    q = [1 / o for o in odds]
    return [x / sum(q) for x in q]


def implied_goals(p_home: float, p_away: float, p_over: float) -> tuple[float, float]:
    """Expected goals (home, away) whose Poisson score table best matches the three probabilities (Gauss-Newton)."""
    goal = (p_home, p_away, p_over)
    x = [log(1.5), log(1.2)]
    clamp = lambda v: max(log(LOW), min(log(HIGH), v))

    def f(a, b):
        s = score_probabilities(exp(a), exp(b))
        return s['home'], s['away'], s['over25']
    for _ in range(25):
        y = f(*x)
        e = 1e-4
        ja = [(u - v) / e for u, v in zip(f(x[0] - e, x[1]), y)]  # step down: the upper bound is exactly HIGH
        jb = [(u - v) / e for u, v in zip(f(x[0], x[1] - e), y)]
        ja, jb = [-v for v in ja], [-v for v in jb]
        r = [t - v for t, v in zip(goal, y)]
        aa, bb, ab = sum(v*v for v in ja), sum(v*v for v in jb), sum(u*v for u, v in zip(ja, jb))
        ra, rb = sum(u*v for u, v in zip(ja, r)), sum(u*v for u, v in zip(jb, r))
        det = aa*bb - ab*ab
        if det < 1e-12:
            break
        da, db = (bb*ra - ab*rb)/det, (aa*rb - ab*ra)/det
        new = [clamp(x[0] + max(-.5, min(.5, da))), clamp(x[1] + max(-.5, min(.5, db)))]
        done = max(abs(new[0]-x[0]), abs(new[1]-x[1])) < 1e-7
        x = new
        if done:
            break
    return exp(x[0]), exp(x[1])


def _odds(row: dict, keys: tuple) -> list[float] | None:
    try:
        v = [float(row[k]) for k in keys]
    except (KeyError, TypeError, ValueError):
        return None
    return v if all(1 < x < 1000 for x in v) else None


def rows_from_csv(rows: list[dict], names: dict) -> list[list]:
    out = []
    for r in rows:
        if not (str(r.get('FTHG', '')).isdigit() and str(r.get('FTAG', '')).isdigit()):
            continue
        o = _odds(r, ('AvgCH', 'AvgCD', 'AvgCA')) or _odds(r, ('AvgH', 'AvgD', 'AvgA'))
        g = _odds(r, ('AvgC>2.5', 'AvgC<2.5')) or _odds(r, ('Avg>2.5', 'Avg<2.5'))
        if not o or not g:
            continue
        p = fair(o)
        eh, ea = implied_goals(p[0], p[2], fair(g)[0])
        out.append([fd_date(r['Date']), names.get(r['HomeTeam'], r['HomeTeam']), names.get(r['AwayTeam'], r['AwayTeam']), round(eh, 3), round(ea, 3)])
    return sorted(out)


def load(path: Path = STORE) -> dict:
    return json.loads(path.read_text(encoding='utf-8'))['leagues'] if path.is_file() else {}


def refresh_market(names_by_league: dict, path: Path = STORE) -> list[str]:
    """Finished seasons are fetched once; the current one on every run. A failed or short download keeps what we have."""
    store, notes = load(path), []
    for code, league in FD_LEAGUES.items():
        for season in SEASONS:
            old = store.get(league, {}).get(season, [])
            if old and season != SEASONS[-1]:
                continue
            try:
                new = rows_from_csv(parse_fd_csv(fetch(URL.format(yy=season[2:4] + season[5:7], code=code))), names_by_league.get(league, {}))
            except Exception as exc:
                notes.append(f'market {league} {season}: unavailable ({exc.__class__.__name__}); kept {len(old)} matches')
                continue
            if len(new) >= len(old) * .9 and new:
                store.setdefault(league, {})[season] = new
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({'source': 'Derived from football-data.co.uk average closing odds of finished matches, margin removed. '
                                          'Row: date, home, away, expected home goals, expected away goals. Not odds.',
                                'leagues': store}, ensure_ascii=False, separators=(',', ':')) + '\n', encoding='utf-8')
    notes.append(f"market: {sum(len(r) for s in store.values() for r in s.values())} matches with market expectations")
    return notes


def attach(games: list[Match], store: dict) -> list[Match]:
    """Copy the market figures onto finished matches (same league and pairing, dates at most three days apart:
    Greek play-offs repeat a pairing within a season)."""
    index: dict[tuple, list] = {}
    for league, seasons in store.items():
        for rows in seasons.values():
            for day, home, away, eh, ea in rows:
                index.setdefault((league, home, away), []).append((date.fromisoformat(day), eh, ea))
    out = []
    for m in games:
        near = [r for r in index.get((m.league, m.home, m.away), []) if abs((r[0] - m.day).days) <= 3] if m.finished else []
        if near:
            _, eh, ea = min(near, key=lambda r: abs((r[0] - m.day).days))
            m = replace(m, market_home=eh, market_away=ea)
        out.append(m)
    return out


def strip(games: list[Match]) -> list[Match]:
    return [replace(m, market_home=None, market_away=None) if m.market_home is not None else m for m in games]
