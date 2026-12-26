"""Bookmaker odds for the coming matches, shown next to the forecasts for comparison only.

Source: football-data.co.uk fixtures.csv (top five leagues and Greece, updated about twice a week). Kept: two bookmakers,
the market average and the market's highest price. No links, no offers. The odds never feed the forecast of their own match.
"""
from __future__ import annotations
import json
from datetime import date, datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.request import Request, urlopen
from .refresh import FD_LEAGUES, UK, fd_date, parse_fd_csv, utc
from .forecast import LEAGUE_CODES

PATH = Path(__file__).resolve().parent.parent / 'data' / 'odds' / 'latest.json'
URL = 'https://football-data.co.uk/fixtures.csv'
BOOKS = {'bet365': 'B365', 'bwin': 'BW', 'average': 'Avg', 'highest': 'Max'}


def _prices(row: dict, keys: tuple) -> list[float] | None:
    try:
        v = [float(row[k]) for k in keys]
    except (KeyError, TypeError, ValueError):
        return None
    return v if all(1 < x < 1000 for x in v) else None


def parse(rows: list[dict], names_by_league: dict, as_of: str) -> list[dict]:
    out = []
    for r in rows:
        league = FD_LEAGUES.get(r.get('Div', ''))
        if not league:
            continue
        books = {}
        for book, k in BOOKS.items():
            entry = {'1x2': _prices(r, (f'{k}H', f'{k}D', f'{k}A')), 'ou25': _prices(r, (f'{k}>2.5', f'{k}<2.5'))}
            entry = {a: b for a, b in entry.items() if b}
            if entry:
                books[book] = entry
        if '1x2' not in books.get('average', {}):
            continue
        n = names_by_league.get(league, {})
        day = utc(fd_date(r['Date']), r.get('Time') or '12:00', UK)[0]
        out.append({'league': LEAGUE_CODES[league], 'date': day, 'home': n.get(r['HomeTeam'], r['HomeTeam']), 'away': n.get(r['AwayTeam'], r['AwayTeam']),
                    'as_of': as_of, 'books': books})
    return out


def merge(old: list[dict], new: list[dict], today: date) -> list[dict]:
    """New prices replace old ones; matches already played are dropped."""
    key = lambda m: (m['league'], m['home'], m['away'])
    rows = {key(m): m for m in old} | {key(m): m for m in new}
    return sorted((m for m in rows.values() if m['date'] >= today.isoformat()), key=lambda m: (m['date'], m['league'], m['home']))


def load(path: Path = PATH) -> list[dict]:
    return json.loads(path.read_text(encoding='utf-8'))['matches'] if path.is_file() else []


def refresh_odds(names_by_league: dict, today: date, path: Path = PATH) -> list[str]:
    old = load(path)
    try:
        with urlopen(Request(URL, headers={'User-Agent': 'Mozilla/5.0 (compatible; Tiki-Data-Learning-Engine/1.1)'}), timeout=30) as r:
            raw, stamp = r.read(3_000_000), r.headers.get('Last-Modified')
        when = (parsedate_to_datetime(stamp) if stamp else datetime.now(timezone.utc)).astimezone(timezone.utc)
        new, note = parse(parse_fd_csv(raw), names_by_league, when.strftime('%Y-%m-%dT%H:%MZ')), ''
    except Exception as exc:
        new, note = [], f' (source unavailable: {exc.__class__.__name__}; kept existing)'
    rows = merge(old, new, today)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({'source': 'football-data.co.uk fixtures.csv; decimal odds as published at as_of, they may have changed since', 'matches': rows},
                               ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    return [f'odds: {len(rows)} coming matches with bookmaker odds{note}']
