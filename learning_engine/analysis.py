"""Facts behind each coming match, for the analysis on its page: table, home and away records, last games, goals, head to
head and market odds. Only numbers that can be checked; the site turns them into sentences. Injuries, suspensions and
line-ups are not in our sources and are therefore never mentioned as if we knew them.
"""
from __future__ import annotations
import json
from datetime import date
from pathlib import Path
from .forecast import LEAGUE_CODES
from .sources import Match

PATH = Path(__file__).resolve().parent.parent / 'data' / 'analysis' / 'latest.json'
SEASON = '2026-27'
# Points taken away by the authorities this season, checked by hand (Volos: final after the appeal was rejected).
DEDUCTIONS = {'greece': {'Volos NFC': 3}}


def table(season_games: list[tuple], deductions: dict | None = None) -> dict[str, dict]:
    """Points table from the results we hold: three points a win; ties by goal difference, then goals scored."""
    t: dict[str, list] = {}
    for _, h, a, hg, ag in season_games:
        for team, f, g in ((h, hg, ag), (a, ag, hg)):
            r = t.setdefault(team, [0, 0, 0, 0])
            r[0] += 1; r[1] += 3 if f > g else 1 if f == g else 0; r[2] += f; r[3] += g
    for team, n in (deductions or {}).items():
        if team in t:
            t[team][1] -= n
    order = sorted(t, key=lambda k: (-t[k][1], t[k][3] - t[k][2], -t[k][2], k))
    return {k: {'pos': i + 1, 'of': len(order), 'played': t[k][0], 'points': t[k][1]} for i, k in enumerate(order)}


def record(rows: list[tuple], team: str) -> dict:
    out = {'w': 0, 'd': 0, 'l': 0, 'gf': 0, 'ga': 0}
    for _, h, a, hg, ag in rows:
        f, g = (hg, ag) if h == team else (ag, hg)
        out['w' if f > g else 'd' if f == g else 'l'] += 1; out['gf'] += f; out['ga'] += g
    return out


def side(rows: list[tuple], season: list[tuple], team: str, venue: int) -> dict:
    """venue 1: at home, 2: away (the index of the team in a result row)."""
    mine = [r for r in rows if team in (r[1], r[2])]
    last = mine[-10:]
    out = {'last': [{'date': r[0].isoformat(), 'home': r[1], 'away': r[2], 'score': [r[3], r[4]]} for r in mine[-5:]],
           'ten': {'n': len(last), 'over25': sum(r[3] + r[4] > 2 for r in last), 'btts': sum(r[3] > 0 and r[4] > 0 for r in last),
                   'clean': sum((r[4] if r[1] == team else r[3]) == 0 for r in last)}}
    at = [r for r in season if r[venue] == team]
    if at:
        out['venue'] = record(at, team)
    return out


def build(predictions: list[dict], games: list[Match], results: dict, odds: list[dict]) -> list[dict]:
    season: dict[str, list] = {}
    for m in games:
        if m.finished and m.season == SEASON:
            season.setdefault(LEAGUE_CODES.get(m.league, m.league), []).append((m.day, m.home, m.away, m.home_goals, m.away_goals))
    tables = {lg: table(rows, DEDUCTIONS.get(lg)) for lg, rows in season.items()}
    price = {(o['league'], o['home'], o['away']): o for o in odds}
    out = []
    for p in predictions:
        lg, day = p['league'], date.fromisoformat(p['date'])
        rows = [r for r in results.get(lg, []) if r[0] < day]
        this = [r for r in season.get(lg, []) if r[0] < day]
        h, a = side(rows, this, p['home'], 1), side(rows, this, p['away'], 2)
        for s, team in ((h, p['home']), (a, p['away'])):
            if team in tables.get(lg, {}):
                s['table'] = tables[lg][team]
        doc = {'league': lg, 'date': p['date'], 'home': p['home'], 'away': p['away'], 'h': h, 'a': a}
        met = [r for r in rows if {r[1], r[2]} == {p['home'], p['away']}][-5:]
        if met:
            doc['h2h'] = [{'date': r[0].isoformat(), 'home': r[1], 'away': r[2], 'score': [r[3], r[4]]} for r in met]
        o = price.get((lg, p['home'], p['away']))
        if o and abs((date.fromisoformat(o['date']) - day).days) <= 1:
            doc['odds'] = {'as_of': o['as_of'], 'books': o['books']}
        out.append(doc)
    return out


def write(rows: list[dict], asof: date, path: Path = PATH) -> list[str]:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({'generated_for': asof.isoformat(), 'matches': rows}, ensure_ascii=False, separators=(',', ':')) + '\n', encoding='utf-8')
    return [f"analysis: {len(rows)} matches, {sum('odds' in r for r in rows)} with bookmaker odds"]
