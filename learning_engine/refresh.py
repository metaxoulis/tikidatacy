"""Refresh the engine's results and fixtures before each training run.

* football-data.co.uk 2026-27 results for the top five leagues and Greece -> data/supplemental/2026-27/<league>.json
* football-data.co.uk fixtures.csv (the coming week, UK time) -> corrected dates in data/fixtures/2026-27/<league>.json
* penzcentrum.hu Cyprus First Division pages (Budapest time), three seasons -> data/supplemental/<season>/cy.1.json,
  and the 2026-27 matches not yet played -> data/fixtures/2026-27/cy.1.json

Club names from football-data.co.uk are mapped to OpenFootball's with data/names/football-data.json; a club not in the
map keeps its own name (promoted clubs, which only ever appear under that name). A source that fails or returns far fewer
rows than the file already holds leaves the file untouched, so a bad download can never erase results.
"""
from __future__ import annotations
import csv
import io
import json
import re
from datetime import date, datetime, timezone
from html import unescape
from pathlib import Path
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent / 'data'
FD_RESULTS = 'https://www.football-data.co.uk/mmz4281/2627/{code}.csv'
FD_PAST = 'https://www.football-data.co.uk/mmz4281/{yy}/{code}.csv'
# Finished seasons with results OpenFootball never recorded: fetched once. FC Nantes - Toulouse FC (2026-05-17) was
# abandoned; football-data.co.uk lists it as 0-0, so French 2025-26 is deliberately not filled from there.
PAST_GAPS = (('2024-25', 'I1'), ('2025-26', 'G1'))
FD_FIXTURES = 'https://www.football-data.co.uk/fixtures.csv'
CY_PAGE = 'https://www.penzcentrum.hu/sporteredmenyek/cypriot-first-division/{slug}'
FD_LEAGUES = {'E0': 'en.1', 'D1': 'de.1', 'SP1': 'es.1', 'I1': 'it.1', 'F1': 'fr.1', 'G1': 'gr.1'}
FD_NAMES = {'E0': 'English Premier League 2026/27', 'D1': 'Deutsche Bundesliga 2026/27', 'SP1': 'Spain Primera División 2026/27',
            'I1': 'Italian Serie A 2026/27', 'F1': 'French Ligue 1 2026/27', 'G1': 'Greek Super League 2026/27'}
# Results to leave out because sources disagree: {code: {(day, home, away)}}. The two Bundesliga games of 2026-11-07 that
# were here are settled: two independent sources agree on them (Paderborn - Frankfurt 2-2, Mainz - Bayern 1-2).
DISPUTED: dict = {}
CY_SEASONS = ('2024-25', '2025-26', '2026-27')
# The same club under an older name in the source's finished seasons.
CY_RENAMED = {'Omonia 29is Maiou': 'PAC Omonia 29M'}
HU_MONTHS = {m: i + 1 for i, m in enumerate(('január', 'február', 'március', 'április', 'május', 'június', 'július',
                                               'augusztus', 'szeptember', 'október', 'november', 'december'))}
MAX_BYTES = 3_000_000
UK, BUDAPEST = ZoneInfo('Europe/London'), ZoneInfo('Europe/Budapest')


def fetch(url: str, timeout: int = 30) -> bytes:
    req = Request(url, headers={'User-Agent': 'Mozilla/5.0 (compatible; Tiki-Data-Learning-Engine/1.1)'})
    with urlopen(req, timeout=timeout) as r:
        data = r.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError(f'{url}: unexpectedly large')
    return data


def utc(day: str, hhmm: str, zone: ZoneInfo) -> tuple[str, str]:
    t = datetime.fromisoformat(f'{day}T{hhmm}').replace(tzinfo=zone).astimezone(timezone.utc)
    return t.date().isoformat(), t.strftime('%H:%M')


def fd_date(d: str) -> str:
    a, b, c = d.split('/')
    return f"{'20' + c if len(c) == 2 else c}-{b}-{a}"


def read_json(path: Path) -> dict | None:
    return json.loads(path.read_text(encoding='utf-8')) if path.is_file() else None


def write_json(path: Path, doc: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')


def safe_to_replace(path: Path, new_count: int) -> bool:
    """Never let a broken download shrink a results file."""
    old = read_json(path)
    return old is None or new_count >= len(old.get('matches', [])) * 0.9


# ---------------------------------------------------------------- football-data.co.uk
def parse_fd_csv(raw: bytes) -> list[dict]:
    text = raw.decode('utf-8-sig', errors='replace')
    return [r for r in csv.DictReader(io.StringIO(text)) if r.get('Date') and r.get('HomeTeam')]


def fd_results(code: str, rows: list[dict], names: dict) -> tuple[list[dict], list[str]]:
    unmapped, out = set(), []
    for r in rows:
        if not (str(r.get('FTHG', '')).isdigit() and str(r.get('FTAG', '')).isdigit()):
            continue
        day = fd_date(r['Date'])
        if (day, r['HomeTeam'], r['AwayTeam']) in DISPUTED.get(code, set()):
            continue
        for n in (r['HomeTeam'], r['AwayTeam']):
            if n not in names:
                unmapped.add(n)
        row = {'date': day, 'team1': names.get(r['HomeTeam'], r['HomeTeam']), 'team2': names.get(r['AwayTeam'], r['AwayTeam']),
               'score': {'ft': [int(r['FTHG']), int(r['FTAG'])]}}
        if r.get('Time'):
            row['time'] = r['Time']
        out.append(row)
    out.sort(key=lambda m: (m['date'], m.get('time', ''), m['team1']))
    return out, sorted(unmapped)


def refresh_football_data(names_by_league: dict, log: list) -> None:
    for code, league in FD_LEAGUES.items():
        path = ROOT / 'supplemental' / '2026-27' / f'{league}.json'
        try:
            rows, unmapped = fd_results(code, parse_fd_csv(fetch(FD_RESULTS.format(code=code))), names_by_league.get(league, {}))
        except Exception as exc:  # network or format problem: keep what we have
            log.append(f'{league}: football-data.co.uk unavailable ({exc.__class__.__name__}); kept existing results')
            continue
        if not safe_to_replace(path, len(rows)):
            log.append(f'{league}: download had only {len(rows)} results; kept existing file')
            continue
        write_json(path, {'name': FD_NAMES[code],
                          'source': f'football-data.co.uk ({FD_RESULTS.format(code=code)}), results only; club names mapped to OpenFootball names',
                          'retrieved': date.today().isoformat(), 'unmapped_clubs': unmapped,
                          'left_out_disputed': [' '.join(x) for x in sorted(DISPUTED.get(code, set()))], 'matches': rows})
        log.append(f'{league}: {len(rows)} results')


def refresh_past_gaps(names_by_league: dict, log: list) -> None:
    for season, code in PAST_GAPS:
        league = FD_LEAGUES[code]
        path = ROOT / 'supplemental' / season / f'{league}.json'
        if path.is_file():
            continue
        url = FD_PAST.format(yy=season[2:4] + season[5:7], code=code)
        try:
            rows, unmapped = fd_results(code, parse_fd_csv(fetch(url)), names_by_league.get(league, {}))
        except Exception as exc:
            log.append(f'{league} {season}: football-data.co.uk unavailable ({exc.__class__.__name__})')
            continue
        if len(rows) < 200:
            log.append(f'{league} {season}: only {len(rows)} results; not used')
            continue
        write_json(path, {'name': f'{league} {season}', 'source': f'football-data.co.uk ({url}), results only; club names mapped to OpenFootball names',
                          'retrieved': date.today().isoformat(), 'unmapped_clubs': unmapped, 'matches': rows})
        log.append(f'{league} {season}: {len(rows)} results')


def apply_fd_fixtures(rows: list[dict], names_by_league: dict, fixtures: dict[str, dict], today: date) -> int:
    """Move fixtures to the dates/times football-data.co.uk lists for the coming week (pairings are unique per season)."""
    moved = 0
    for r in rows:
        league = FD_LEAGUES.get(r.get('Div', ''))
        if league not in fixtures or not r.get('Time'):
            continue
        names = names_by_league.get(league, {})
        home, away = names.get(r['HomeTeam'], r['HomeTeam']), names.get(r['AwayTeam'], r['AwayTeam'])
        day, hhmm = utc(fd_date(r['Date']), r['Time'], UK)
        if day < today.isoformat():  # already kicked off: the results file decides, not the fixture list
            continue
        doc = fixtures[league]
        hit = next((m for m in doc['matches'] if m['team1'] == home and m['team2'] == away), None)
        if hit is None:
            hit = {'round': '2026-27', 'team1': home, 'team2': away}
            doc['matches'].append(hit)
        if (hit.get('date'), hit.get('time')) != (day, hhmm):
            hit.update({'date': day, 'time': hhmm, 'timezone': 'UTC'})
            moved += 1
    for doc in fixtures.values():
        doc['matches'].sort(key=lambda m: (m['date'], m.get('time', ''), m['team1']))
    return moved


def refresh_fd_fixtures(names_by_league: dict, log: list, today: date) -> None:
    folder = ROOT / 'fixtures' / '2026-27'
    fixtures = {l: d for l in FD_LEAGUES.values() if (d := read_json(folder / f'{l}.json'))}
    try:
        rows = parse_fd_csv(fetch(FD_FIXTURES))
    except Exception as exc:
        log.append(f'fixtures.csv unavailable ({exc.__class__.__name__}); fixture dates unchanged')
        return
    moved = apply_fd_fixtures(rows, names_by_league, fixtures, today)
    for league, doc in fixtures.items():
        write_json(folder / f'{league}.json', doc)
    log.append(f'fixtures.csv: {len(rows)} rows, {moved} fixture dates/times updated')


# ---------------------------------------------------------------- Cyprus (penzcentrum.hu)
DATE_RE = re.compile(r'^(\d{4})\. (' + '|'.join(HU_MONTHS) + r') (\d{1,2})\.')
TIME_RE = re.compile(r'^\d{1,2}:\d{2}$')


def tokens(html: str) -> list[str]:
    html = re.sub(r'<(script|style)\b.*?</\1>', ' ', html, flags=re.S | re.I)
    parts = (unescape(p).strip() for p in re.split(r'<[^>]+>', html))
    return [re.sub(r'\s+', ' ', p) for p in parts if p and p.strip()]


def parse_cyprus(html: str) -> list[dict]:
    """Rows of [date header] then repeated [time, time, home, (home goals, away goals)?, away]. Times are Budapest time."""
    t, out, i, day = tokens(html), [], 0, None
    while i < len(t):
        m = DATE_RE.match(t[i])
        if m:
            day = date(int(m.group(1)), HU_MONTHS[m.group(2)], int(m.group(3))).isoformat()
            i += 1
            continue
        if day and i + 3 < len(t) and TIME_RE.match(t[i]) and TIME_RE.match(t[i + 1]):
            home, rest = t[i + 2], t[i + 3:]
            if len(rest) >= 3 and rest[0].isdigit() and rest[1].isdigit() and not TIME_RE.match(rest[2]):
                out.append({'day': day, 'time': t[i], 'home': home, 'away': rest[2], 'hg': int(rest[0]), 'ag': int(rest[1])})
                i += 6
                continue
            if rest and not rest[0].isdigit() and not TIME_RE.match(rest[0]) and not DATE_RE.match(rest[0]):
                out.append({'day': day, 'time': t[i], 'home': home, 'away': rest[0], 'hg': None, 'ag': None})
                i += 4
                continue
        if day and not TIME_RE.match(t[i]):
            day = None if not DATE_RE.match(t[i]) else day
        i += 1
    seen, unique = set(), []
    for r in out:
        key = (r['day'], r['home'], r['away'])
        if key not in seen and r['home'] != r['away']:
            seen.add(key)
            unique.append(r)
    return unique


def refresh_cyprus(log: list, today: date) -> None:
    for season in CY_SEASONS:
        slug = f'{season[:4]}-{int(season[:4]) + 1}'
        path = ROOT / 'supplemental' / season / 'cy.1.json'
        current = season == CY_SEASONS[-1]
        if not current and path.is_file():
            continue  # finished seasons are fetched once
        try:
            rows = parse_cyprus(fetch(CY_PAGE.format(slug=slug)).decode('utf-8', errors='replace'))
        except Exception as exc:
            log.append(f'cy.1 {season}: penzcentrum.hu unavailable ({exc.__class__.__name__}); kept existing data')
            continue
        played = []
        for r in rows:
            if r['hg'] is None:
                continue
            day, hhmm = utc(r['day'], r['time'], BUDAPEST)
            played.append({'date': day, 'time': hhmm, 'timezone': 'UTC', 'team1': CY_RENAMED.get(r['home'], r['home']),
                           'team2': CY_RENAMED.get(r['away'], r['away']), 'score': {'ft': [r['hg'], r['ag']]}})
        played.sort(key=lambda m: (m['date'], m['time'], m['team1']))
        if len(played) < 20 or not safe_to_replace(path, len(played)):
            log.append(f'cy.1 {season}: only {len(played)} results parsed; kept existing file')
            continue
        write_json(path, {'name': f'Cyprus First Division {season.replace("-", "/")}', 'source': CY_PAGE.format(slug=slug) + ' (results only; kick-offs converted from Budapest time to UTC)',
                          'retrieved': today.isoformat(), 'matches': played})
        log.append(f'cy.1 {season}: {len(played)} results')
        if current:
            pairs = {(m['team1'], m['team2']) for m in played}
            upcoming = [{'round': '2026-27', 'date': r['day'], 'team1': r['home'], 'team2': r['away']} for r in rows
                        if r['hg'] is None and r['day'] >= today.isoformat() and (r['home'], r['away']) not in pairs]
            upcoming.sort(key=lambda m: (m['date'], m['team1']))
            write_json(ROOT / 'fixtures' / '2026-27' / 'cy.1.json', {
                'name': 'Cyprus First Division 2026/27 — remaining fixtures', 'source': CY_PAGE.format(slug=slug) + ' (dates only)',
                'matches': upcoming})
            log.append(f'cy.1 fixtures: {len(upcoming)} still to play')


def refresh(today: date | None = None) -> list[str]:
    today = today or datetime.now(timezone.utc).date()
    names = json.loads((ROOT / 'names' / 'football-data.json').read_text(encoding='utf-8'))['leagues']
    log: list[str] = []
    refresh_football_data(names, log)
    refresh_past_gaps(names, log)
    refresh_fd_fixtures(names, log, today)
    refresh_cyprus(log, today)
    return log


if __name__ == '__main__':
    for line in refresh():
        print(line)
