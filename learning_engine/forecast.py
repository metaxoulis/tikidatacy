"""Pre-match forecasts for upcoming fixtures, from the trained Poisson model.

Every run writes data/predictions/latest.json and keeps a dated copy in data/predictions/archive/.
The archive is the independent pre-match log: a forecast counts as "logged before kick-off" only
when its run date is earlier than the fixture date, and it is scored once the final result exists.
"""
from __future__ import annotations
import json
from datetime import date, timedelta
from pathlib import Path
from .model import predict
from .sources import Match, parse_dataset

FIXTURE_DIR = Path(__file__).resolve().parent.parent / 'data' / 'fixtures'
PREDICTION_DIR = Path(__file__).resolve().parent.parent / 'data' / 'predictions'
HORIZON_DAYS = 21
LEAGUE_CODES = {'en.1': 'epl', 'es.1': 'laliga', 'it.1': 'seriea', 'de.1': 'bundesliga', 'fr.1': 'ligue1', 'gr.1': 'greece', 'cy.1': 'cyprus'}  # cups: europe.CUPS


def load_fixtures(season: str, base: Path = FIXTURE_DIR) -> list[Match]:
    """Upcoming fixtures that OpenFootball's football.json does not carry (scores are never read)."""
    out = []
    folder = base / season
    if not folder.is_dir():
        return out
    for path in sorted(folder.glob('*.json')):
        league = path.stem
        rows = parse_dataset(path.read_bytes(), season, league)
        out += [Match(m.league, m.season, m.day, m.home, m.away, None, None, f'fixtures/{season}/{league}.json') for m in rows]
    return out


def upcoming(games: list[Match], extra: list[Match], asof: date, horizon: int = HORIZON_DAYS) -> list[Match]:
    """Unplayed fixtures from today to today + horizon. A pairing already played this season is skipped.
    Where data/fixtures has a file for a league, its dates replace OpenFootball's (which go stale)."""
    played = {(m.league, m.season, m.home, m.away) for m in games if m.finished}
    own = {(m.league, m.season) for m in extra}
    pool = [m for m in games if (m.league, m.season) not in own] + extra
    seen, out = set(), []
    for m in sorted(pool, key=lambda x: (x.day, x.league, x.home)):
        key = (m.league, m.season, m.home, m.away)
        if m.finished or key in played or key in seen or not asof <= m.day <= asof + timedelta(days=horizon):
            continue
        seen.add(key)
        out.append(m)
    return out


def forecast(games: list[Match], fixtures: list[Match], *, asof: date, prior: float, decay: float) -> dict:
    history = [m for m in games if m.finished]
    rows, skipped = [], []
    for m in fixtures:
        r = predict(history, m, prior=prior, decay_days=decay)
        if r is None:  # too little history for this league or team (promoted club, new league)
            skipped.append({'league': LEAGUE_CODES.get(m.league, m.league), 'date': m.day.isoformat(), 'home': m.home, 'away': m.away})
            continue
        p = r['p']
        rows.append({'league': LEAGUE_CODES.get(m.league, m.league), 'date': m.day.isoformat(), 'home': m.home, 'away': m.away,
                     'p1': round(p['home'], 4), 'px': round(p['draw'], 4), 'p2': round(p['away'], 4),
                     'over25': round(p['over25'], 4), 'btts': round(p['btts'], 4),
                     'xg_home': round(r['xg']['home'], 3), 'xg_away': round(r['xg']['away'], 3),
                     'samples': r['history']})
    return {'model': 'Tiki-Data learning engine — time-decayed Poisson; team strength from the expected goals implied by past closing odds, or from goals where there are none (Cyprus); Poisson ratings with a league coefficient (European cups)',
            'generated_for': asof.isoformat(), 'horizon_days': HORIZON_DAYS,
            'parameters': {'prior': prior, 'decay_days': decay},
            'kind': 'pre-match only; not updated during matches',
            'count': len(rows), 'predictions': rows, 'skipped_insufficient_history': skipped}


def write_predictions(result: dict, base: Path = PREDICTION_DIR) -> None:
    (base / 'archive').mkdir(parents=True, exist_ok=True)
    text = json.dumps(result, ensure_ascii=False, indent=1, sort_keys=True) + '\n'
    (base / 'latest.json').write_text(text, encoding='utf-8')
    (base / 'archive' / f"{result['generated_for']}.json").write_text(text, encoding='utf-8')


def prospective_record(games: list[Match], base: Path = PREDICTION_DIR) -> dict:
    """Score archived forecasts that were made before their fixture date and now have a final result."""
    finals = {(m.home, m.away): m for m in games if m.finished and m.season == '2026-27'}
    first: dict[tuple, dict] = {}
    for path in sorted((base / 'archive').glob('*.json')) if (base / 'archive').is_dir() else []:
        run = json.loads(path.read_text(encoding='utf-8'))
        for p in run.get('predictions', []):
            key = (p['home'], p['away'])
            if key not in first and run['generated_for'] < p['date']:
                first[key] = p
    n = right = 0
    for key, p in first.items():
        m = finals.get(key)
        if m is None:
            continue
        outcome = 'p1' if m.home_goals > m.away_goals else 'px' if m.home_goals == m.away_goals else 'p2'
        n += 1
        right += max(('p1', 'px', 'p2'), key=lambda k: p[k]) == outcome
    return {'evaluated': n, 'correct': right, 'accuracy': round(right / n, 4) if n else None}
