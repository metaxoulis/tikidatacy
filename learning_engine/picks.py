"""Picks of the day: chosen by rule from the published forecasts, locked before kick-off, scored in public.

For each category the outcome with the highest probability is taken. No person chooses, and nothing is changed afterwards:
data/picks/days/<date>.json is written once, on the day before (or, if that run was missed, on the day itself from matches
that start at least 30 minutes later) and never rewritten. Results go to a separate file, data/picks/latest.json, together
with the record of every category, wins and losses alike. Nothing is ever added for a day that has already been played.
"""
from __future__ import annotations
import json
from datetime import date, datetime, timedelta, timezone
from math import prod
from pathlib import Path
from .forecast import FIXTURE_DIR, LEAGUE_CODES
from .sources import Match

DIR = Path(__file__).resolve().parent.parent / 'data' / 'picks'
CATEGORIES = ('std', 'over', 'gg', 'draw', 'score', 'double', 'triple')
MIN_MATCHES = 3      # fewer matches than this leave nothing to choose from
MIN_YES = .5         # 'std', 'over' and 'gg' are only given when the outcome is more likely than not
VOID_AFTER = 7       # days without a 90-minute result (postponed, abandoned, extra time)
KEEP_DAYS = 45


def likeliest_score(lh: float, la: float) -> tuple[str, float]:
    from math import exp, factorial
    f = lambda l, k: exp(-l) * l**k / factorial(k)
    i, j = max(((i, j) for i in range(8) for j in range(8)), key=lambda s: f(lh, s[0]) * f(la, s[1]))
    return f'{i}-{j}', f(lh, i) * f(la, j)


def wins(sel: str, hg: int, ag: int) -> bool:
    if sel in ('1', 'X', '2'):
        return sel == ('1' if hg > ag else 'X' if hg == ag else '2')
    if sel == 'O':
        return hg + ag > 2
    if sel == 'GG':
        return hg > 0 and ag > 0
    return sel == f'{hg}-{ag}'


def form(results: list[tuple], team: str, before: date) -> dict | None:
    """Last ten games of a team in the competition's results: form of the last five (latest last), goals per game."""
    mine = [r for r in results if team in (r[1], r[2]) and r[0] < before][-10:]
    if len(mine) < 5:
        return None
    gf = [r[3] if r[1] == team else r[4] for r in mine]
    ga = [r[4] if r[1] == team else r[3] for r in mine]
    return {'form': ''.join('W' if f > a else 'D' if f == a else 'L' for f, a in zip(gf, ga))[-5:], 'games': len(mine),
            'scored': round(sum(gf) / len(mine), 2), 'conceded': round(sum(ga) / len(mine), 2)}


def choose(rows: list[dict], history) -> list[dict]:
    """rows: forecasts of one day. history(row) -> {'home': form, 'away': form}."""
    if len(rows) < MIN_MATCHES:
        return []

    def leg(r, sel, p):
        out = {k: r[k] for k in ('league', 'date', 'home', 'away')} | {'sel': sel, 'p': round(p, 4), 'xg_home': r['xg_home'], 'xg_away': r['xg_away']}
        if r.get('kickoff'):
            out['kickoff'] = r['kickoff']
        return out | {f'{side}_form': v for side, v in history(r).items() if v}
    top = lambda opts: max(opts, key=lambda o: (o[2], o[0]['home']))
    result = sorted((max(((r, s, r[k]) for s, k in (('1', 'p1'), ('X', 'px'), ('2', 'p2'))), key=lambda o: o[2]) for r in rows), key=lambda o: (-o[2], o[0]['home']))
    found = {'std': result[0], 'over': top([(r, 'O', r['over25']) for r in rows]), 'gg': top([(r, 'GG', r['btts']) for r in rows]),
             'draw': top([(r, 'X', r['px']) for r in rows]), 'score': top([(r, *likeliest_score(r['xg_home'], r['xg_away'])) for r in rows])}
    picks = [{'cat': c, 'p': round(o[2], 4), 'legs': [leg(*o)]} for c, o in found.items() if c in ('draw', 'score') or o[2] >= MIN_YES]
    for c, n in (('double', 2), ('triple', 3)):
        legs = [leg(*o) for o in result[:n]]
        picks.append({'cat': c, 'p': round(prod(l['p'] for l in legs), 4), 'legs': legs})
    return picks


def kickoffs(base: Path = FIXTURE_DIR / '2026-27') -> dict:
    out = {}
    for path in sorted(base.glob('*.json')) if base.is_dir() else []:
        for m in json.loads(path.read_text(encoding='utf-8'))['matches']:
            if m.get('time') and m.get('timezone') == 'UTC':
                out[LEAGUE_CODES.get(path.stem, path.stem), m['date'], m['team1'], m['team2']] = f"{m['date']}T{m['time']}Z"
    return out


def results_by_competition(games: list[Match], store: dict, cups: dict) -> dict:
    """{competition: [(day, home, away, home goals, away goals)]}, oldest first, 90-minute scores only."""
    out: dict[str, list] = {}
    for m in games:
        if m.finished:
            out.setdefault(LEAGUE_CODES.get(m.league, m.league), []).append((m.day, m.home, m.away, m.home_goals, m.away_goals))
    names = store.get('teams', {})
    for r in store.get('events', {}).values():
        if r[2] in cups and r[5] is not None:
            day = datetime.fromisoformat(r[1].replace('Z', '+00:00')).date()
            out.setdefault(cups[r[2]], []).append((day, names.get(r[3], r[3]), names.get(r[4], r[4]), r[5], r[6]))
    for rows in out.values():
        rows.sort(key=lambda r: r[0])
    return out


def lock(predictions: list[dict], results: dict, now: datetime, base: Path = DIR, times: dict | None = None) -> list[str]:
    """Write tomorrow's picks, and today's if no earlier run did. Existing files are never touched."""
    times = kickoffs() if times is None else times
    written = []
    for offset in (0, 1):
        day = (now.date() + timedelta(days=offset)).isoformat()
        path = base / 'days' / f'{day}.json'
        if path.is_file():
            continue
        rows = []
        for p in predictions:
            if p['date'] != day:
                continue
            ko = p.get('kickoff') or times.get((p['league'], day, p['home'], p['away']))
            if offset == 0 and (not ko or datetime.fromisoformat(ko.replace('Z', '+00:00')) < now + timedelta(minutes=30)):
                continue
            rows.append(p | ({'kickoff': ko} if ko else {}))
        history = lambda r: {s: form(results.get(r['league'], []), r[s], date.fromisoformat(day)) for s in ('home', 'away')}
        picks = choose(rows, history)
        if picks:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({'date': day, 'locked_at': now.isoformat(timespec='seconds'), 'matches_considered': len(rows), 'picks': picks},
                                       ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
            written.append(day)
    return written


def score(results: dict, today: date, base: Path = DIR) -> dict:
    """Mark every locked pick won, lost, pending or void, and total each category."""
    summary = {c: {'won': 0, 'settled': 0, 'expected': 0.} for c in CATEGORIES}
    days = []
    for path in sorted((base / 'days').glob('*.json')):
        doc = json.loads(path.read_text(encoding='utf-8'))
        for pick in doc['picks']:
            states = []
            for leg in pick['legs']:
                day = date.fromisoformat(leg['date'])
                hit = next((r for r in results.get(leg['league'], []) if r[1] == leg['home'] and r[2] == leg['away'] and abs((r[0] - day).days) <= 1), None)
                if hit:
                    leg['score'] = [hit[3], hit[4]]
                    leg['result'] = 'won' if wins(leg['sel'], hit[3], hit[4]) else 'lost'
                else:
                    leg['result'] = 'void' if (today - day).days > VOID_AFTER else 'pending'
                states.append(leg['result'])
            pick['result'] = next((s for s in ('lost', 'void', 'pending') if s in states), 'won')
            if pick['result'] in ('won', 'lost'):
                s = summary[pick['cat']]
                s['settled'] += 1; s['won'] += pick['result'] == 'won'; s['expected'] += pick['p']
        days.append(doc)
    for s in summary.values():
        s['expected'] = round(s['expected'], 2)
    return {'rule': 'highest model probability per category; locked before kick-off, never changed', 'first_day': days[0]['date'] if days else None,
            'summary': summary, 'days': days[-KEEP_DAYS:]}


def run(predictions: list[dict], games: list[Match], store: dict, cups: dict, now: datetime | None = None, base: Path = DIR) -> list[str]:
    now = now or datetime.now(timezone.utc)
    results = results_by_competition(games, store, cups)
    written = lock(predictions, results, now, base)
    out = score(results, now.date(), base)
    if out['days']:
        (base / 'latest.json').write_text(json.dumps(out, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    settled = sum(s['settled'] for s in out['summary'].values())
    return [f"picks: locked {', '.join(written) or 'nothing new'}; {settled} settled so far"]
