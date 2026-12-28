"""This season's finished league results in one small file, for the tables and team pages of the site.

Only what happened: date, teams and score. The site counts everything else (table, home and away, averages) from these rows.
"""
from __future__ import annotations
import json
from datetime import date
from pathlib import Path
from .analysis import DEDUCTIONS, SEASON
from .forecast import LEAGUE_CODES
from .sources import Match

PATH = Path(__file__).resolve().parent.parent / 'data' / 'season' / 'latest.json'


def build(games: list[Match], asof: date) -> dict:
    out: dict[str, dict] = {}
    for m in sorted(games, key=lambda m: (m.day, m.home)):
        if m.season != SEASON or not m.finished or m.day > asof:
            continue
        lg = out.setdefault(LEAGUE_CODES.get(m.league, m.league), {'teams': [], 'rows': []})
        for team in (m.home, m.away):
            if team not in lg['teams']:
                lg['teams'].append(team)
        lg['rows'].append([m.day.isoformat(), lg['teams'].index(m.home), lg['teams'].index(m.away), m.home_goals, m.away_goals])
    for key, minus in DEDUCTIONS.items():
        if key in out:
            out[key]['deductions'] = minus
    return {'season': SEASON, 'generated_for': asof.isoformat(), 'leagues': out}


def write(games: list[Match], asof: date, path: Path = PATH) -> list[str]:
    doc = build(games, asof)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, ensure_ascii=False, separators=(',', ':')) + '\n', encoding='utf-8')
    return [f"season: {len(v['rows'])} {k} results, last {v['rows'][-1][0]}" for k, v in doc['leagues'].items()]
