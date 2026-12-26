"""CC0 OpenFootball ingestion with strict validation and source provenance."""
from __future__ import annotations
import hashlib
import json
import time
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen
from typing import Any

SEASONS = ('2024-25', '2025-26', '2026-27')
LEAGUES = ('en.1', 'de.1', 'es.1', 'it.1', 'fr.1')
DATASETS = tuple((season, league) for season in SEASONS for league in LEAGUES) + (
    ('2024-25', 'gr.1'),)
RAW_BASE = 'https://raw.githubusercontent.com/openfootball/football.json/master/'
MAX_DOWNLOAD = 1_500_000


@dataclass(frozen=True)
class Match:
    league: str
    season: str
    day: date
    home: str
    away: str
    home_goals: int | None
    away_goals: int | None
    dataset: str
    # Expected goals the betting market implied before kick-off (learning_engine/market.py); finished matches only.
    market_home: float | None = None
    market_away: float | None = None

    @property
    def finished(self) -> bool:
        return self.home_goals is not None and self.away_goals is not None


def read_scores(value: Any) -> tuple[int | None, int | None]:
    if isinstance(value, dict):
        value = value.get('ft')
    if isinstance(value, list) and len(value) == 2 and all(type(x) is int and 0 <= x <= 20 for x in value):
        return value[0], value[1]
    return None, None


def parse_dataset(content: bytes, season: str, league: str) -> list[Match]:
    payload = json.loads(content)
    if not isinstance(payload, dict) or not isinstance(payload.get('matches'), list):
        raise ValueError('Expected OpenFootball JSON with matches list')
    fixtures = payload['matches']
    if not 1 <= len(fixtures) <= 2000:
        raise ValueError('Suspicious OpenFootball fixture count')
    out: list[Match] = []
    seen: set[tuple] = set()
    for row in fixtures:
        if not isinstance(row, dict):
            raise ValueError('Invalid fixture row')
        try:
            dt = date.fromisoformat(row['date'])
            home = row['team1'].strip()
            away = row['team2'].strip()
        except (TypeError, ValueError, AttributeError, KeyError) as exc:
            raise ValueError('Fixture missing valid date/team names') from exc
        if not home or not away or home == away or len(home) > 150 or len(away) > 150:
            raise ValueError('Invalid team names')
        if dt.year < int(season[:4]) or dt.year > int(season[:4]) + 1:
            raise ValueError('Fixture date inconsistent with season')
        key = (dt, home, away)
        if key in seen:
            raise ValueError('Duplicate fixture identity')
        seen.add(key)
        home_g, away_g = read_scores(row.get('score'))
        out.append(Match(league, season, dt, home, away, home_g, away_g, f'{season}/{league}.json'))
    return out


def download_dataset(season: str, league: str, *, timeout: int = 20) -> tuple[list[Match], dict]:
    if (season, league) not in DATASETS:
        raise ValueError('Dataset not on approved allowlist')
    path = f'{season}/{league}.json'
    url = RAW_BASE + path
    req = Request(url, headers={'Accept': 'application/json', 'User-Agent': 'Tiki-Data-Learning-Engine/1.0'})
    for attempt in range(4):  # one dropped connection must not cancel a whole run (and its pre-match forecasts)
        try:
            with urlopen(req, timeout=timeout) as reply:
                if reply.status != 200:
                    raise OSError(f'OpenFootball source HTTP {reply.status}')
                data = reply.read(MAX_DOWNLOAD + 1)
            break
        except OSError:
            if attempt == 3:
                raise
            time.sleep(2 ** attempt * 3)
    if len(data) > MAX_DOWNLOAD:
        raise ValueError('Unexpectedly large source dataset')
    matches = parse_dataset(data, season, league)
    meta = {'path': path, 'url': url, 'sha256': hashlib.sha256(data).hexdigest(),
            'records': len(matches), 'finished': sum(m.finished for m in matches),
            'fetched_at_utc': datetime.now(timezone.utc).isoformat(timespec='seconds')}
    return matches, meta


def dataset_integrity(all_matches: list[Match]) -> None:
    if not all_matches:
        raise ValueError('Zero matches')
    seen = set()
    for m in all_matches:
        key = (m.dataset, m.day, m.home, m.away)
        if key in seen:
            raise ValueError('Duplicate across downloaded dataset')
        seen.add(key)


# --- Supplemental results -------------------------------------------------------------------
# OpenFootball stopped recording 2026-27 scores after 2026-09-20, and the live API stopped
# answering on 2026-12-02. data/supplemental/<season>/<league>.json holds final scores from
# football-data.co.uk with club names mapped to OpenFootball's. They only FILL scores that
# OpenFootball lacks; they never overwrite a recorded score.
SUPPLEMENT_DIR = Path(__file__).resolve().parent.parent / 'data' / 'supplemental'
# Seasons with supplemental results but no OpenFootball file yet.
SUPPLEMENT_ONLY = (('2026-27', 'gr.1'),
                   # OpenFootball's Greek 2025-26 file stops on 2025-11-03 and lacks the play-offs. Play-offs repeat a
                   # home/away pairing, so filling by pairing would be wrong: the full season comes from one source.
                   ('2025-26', 'gr.1'),
                   # Cyprus First Division: penzcentrum.hu results (OpenFootball has no recent Cypriot seasons)
                   ('2024-25', 'cy.1'), ('2025-26', 'cy.1'), ('2026-27', 'cy.1'))


def load_supplement(season: str, league: str, base: Path = SUPPLEMENT_DIR) -> tuple[list[Match], dict | None]:
    path = base / season / f'{league}.json'
    if not path.is_file():
        return [], None
    data = path.read_bytes()
    if len(data) > MAX_DOWNLOAD:
        raise ValueError('Unexpectedly large supplemental dataset')
    rows = [m for m in parse_dataset(data, season, league) if m.finished]
    rows = [Match(m.league, m.season, m.day, m.home, m.away, m.home_goals, m.away_goals,
                  f'supplemental/{season}/{league}.json') for m in rows]
    meta = {'path': f'data/supplemental/{season}/{league}.json', 'sha256': hashlib.sha256(data).hexdigest(),
            'records': len(rows), 'finished': len(rows), 'source': json.loads(data).get('source')}
    return rows, meta


def merge_supplement(matches: list[Match], extra: list[Match]) -> tuple[list[Match], dict]:
    """Fill missing scores by (home, away) pairing; add results whose pairing is absent.
    A league season has each home/away pairing once, so the pairing identifies the fixture
    even when it was rescheduled; the played date from the supplement is kept."""
    by_pair = {(m.home, m.away): m for m in extra}
    out, filled, kept, used = [], 0, 0, set()
    for m in matches:
        s = by_pair.get((m.home, m.away))
        if s is None:
            out.append(m)
            continue
        used.add((m.home, m.away))
        if m.finished:
            kept += 1
            out.append(m)
        else:
            filled += 1
            out.append(Match(m.league, m.season, s.day, m.home, m.away, s.home_goals, s.away_goals, s.dataset))
    added = [m for m in extra if (m.home, m.away) not in used]
    return out + added, {'filled': filled, 'already_scored': kept, 'added': len(added)}
