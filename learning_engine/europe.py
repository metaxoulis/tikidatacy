"""European cups (UCL, UEL, UECL): one Poisson rating over domestic leagues and cup games, with a league coefficient.

    log E[home goals] = mu + home_adv + att(home) - def(away),   att(t) = A[league(t)] + a[t],  def(t) = D[league(t)] + d[t]

Within a domestic league both teams share A and D, so a team's own a/d measure it against its league. The league
coefficients A and D are learned only from cross-league cup games: that is why a dominant champion of a weak league
(Omonia in Cyprus) still comes out well behind a top side of a strong one (Real Madrid in Spain).
Ridge penalties shrink a/d towards the league and A/D towards the average league; clubs from leagues we do not
follow share one 'other' coefficient and are rated from their cup games alone.

Results come from ESPN's public scoreboards (same team ids in domestic and cup games), kept in
data/europe/results.json; Cyprus comes from the penzcentrum.hu supplements, with the six clubs that play in Europe
mapped to their ESPN ids. Only games finished in 90 minutes are used (extra time/penalties are left out).
"""
from __future__ import annotations
import json
from collections import Counter
from datetime import date, datetime, timedelta
from math import exp, isfinite
from pathlib import Path
from urllib.request import Request, urlopen
from .model import LAG_DAYS, score_probabilities, metrics
from .refresh import BUDAPEST, UK, fd_date, fetch, parse_cyprus, parse_fd_csv, utc
from .sources import Match

DATA = Path(__file__).resolve().parent.parent / 'data' / 'europe' / 'results.json'
ESPN = 'https://site.api.espn.com/apis/site/v2/sports/soccer/{lg}/scoreboard?dates={ym}&limit=500'
CUPS = {'uefa.champions': 'ucl', 'uefa.europa': 'uel', 'uefa.europa.conf': 'uecl'}
# Qualifying rounds teach the league coefficients (cross-league games); they are not forecast or scored themselves.
QUALIFIERS = ('uefa.champions_qual', 'uefa.europa_qual', 'uefa.europa.conf_qual')
CROSS_LEAGUE = frozenset(CUPS) | frozenset(QUALIFIERS)
# Leagues the main source stopped covering: Israel after 2024-25, Romania and Switzerland after September 2025.
FD_EXTRA = {'rou.1': 'https://www.football-data.co.uk/new/ROU.csv', 'sui.1': 'https://www.football-data.co.uk/new/SWZ.csv'}
IL_PAGE = 'https://www.penzcentrum.hu/sporteredmenyek/israel-premier-league/{slug}'
IL_SLUGS = ('2025-2026', '2026-2027')
NAMES = Path(__file__).resolve().parent.parent / 'data' / 'names' / 'europe.json'
DOMESTIC = ('eng.1', 'esp.1', 'ger.1', 'ita.1', 'fra.1', 'gre.1', 'por.1', 'ned.1', 'bel.1', 'tur.1', 'sco.1',
            'aut.1', 'sui.1', 'den.1', 'nor.1', 'swe.1', 'isr.1', 'rou.1')
FIRST_MONTH = (2024, 7)
FINAL = {'STATUS_FULL_TIME', 'STATUS_FINAL'}
CYPRUS_ESPN = {'Pafos FC': '22281', 'Omonia Nicosia FC': '617', 'APOEL Nicosia': '2497', 'AEK Larnaca': '4039',
                'Apollon Limassol FC': '525', 'Aris Limassol': '21530'}
# Chosen on 2025-26 cup games (validation), then checked on 2026-27 cup games (holdout); see docs in README.
DECAY_DAYS, TEAM_RIDGE, LEAGUE_RIDGE = 450.0, 3.0, 1.0
MIN_GAMES = 5


# --- data -----------------------------------------------------------------------------------------------
def _months(first: tuple[int, int], last: tuple[int, int]) -> list[str]:
    (y, m), out = first, []
    while (y, m) <= last:
        out.append(f'{y}{m:02d}')
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def _get(url: str) -> dict | None:
    req = Request(url, headers={'User-Agent': 'Mozilla/5.0 (Tiki-Data learning engine)', 'Accept': 'application/json'})
    for _ in range(3):
        try:
            with urlopen(req, timeout=25) as r:
                return json.loads(r.read(5_000_000))
        except Exception:
            continue
    return None


def _rows(payload: dict, lg: str) -> list[list]:
    out = []
    for e in (payload or {}).get('events', []):
        c = (e.get('competitions') or [{}])[0]
        side = {x.get('homeAway'): x for x in c.get('competitors', [])}
        if 'home' not in side or 'away' not in side:
            continue
        st = (e.get('status') or {}).get('type') or {}
        h, a = side['home'], side['away']
        done = st.get('name') in FINAL and st.get('completed')
        out.append([e['id'], e['date'], lg, h['team']['id'], a['team']['id'],
                    int(h['score']) if done else None, int(a['score']) if done else None,
                    1 if c.get('neutralSite') else 0, st.get('state'), h['team']['displayName'], a['team']['displayName']])
    return out


def load(path: Path = DATA) -> dict:
    if not path.is_file():
        return {'teams': {}, 'events': {}}
    raw = json.loads(path.read_text(encoding='utf-8'))
    return {'teams': raw['teams'], 'events': {r[0]: r for r in raw['events']}}


def refresh_europe(asof: date, path: Path = DATA) -> list[str]:
    """Fetch ESPN months: everything since FIRST_MONTH on the first run, else last month, this month and
    (for cups, for fixtures) next month. Rows are replaced by event id, so rescheduled games move."""
    store = load(path)
    nxt = (asof.year + (asof.month == 12), asof.month % 12 + 1)
    prev = (asof.year - (asof.month == 1), (asof.month - 2) % 12 + 1)
    have = {r[2] for r in store['events'].values()}
    changed = 0
    for lg in DOMESTIC + tuple(CUPS) + QUALIFIERS:
        first = prev if lg in have else FIRST_MONTH
        for ym in _months(first, nxt if lg in CUPS else (asof.year, asof.month)):
            payload = _get(ESPN.format(lg=lg, ym=ym))
            if payload is None:
                continue
            for r in _rows(payload, lg):
                store['teams'][r[3]] = r[9]; store['teams'][r[4]] = r[10]
                row = r[:9]
                if store['events'].get(r[0]) != row:
                    store['events'][r[0]] = row; changed += 1
    extra, notes = _extra_leagues()
    changed += merge_extra(store, extra)
    path.parent.mkdir(parents=True, exist_ok=True)
    events = sorted(store['events'].values(), key=lambda r: (r[1], r[0]))
    path.write_text(json.dumps({'source': 'ESPN public scoreboards (site.api.espn.com), finished games and cup fixtures; ids starting '
                                          '"x:" come from football-data.co.uk (Romania, Switzerland) and penzcentrum.hu (Israel)',
                                'teams': dict(sorted(store['teams'].items())), 'events': events},
                               ensure_ascii=False, separators=(',', ':')) + '\n', encoding='utf-8')
    return [f'europe: {changed} new or changed games, {len(events)} stored'] + notes


def _extra_leagues() -> tuple[list[tuple], list[str]]:
    """(league, UTC kick-off, home, away, home goals, away goals) for the leagues the main source stopped covering."""
    out, notes = [], []
    for lg, url in FD_EXTRA.items():
        try:
            rows = parse_fd_csv(fetch(url).replace(b',Home,Away,', b',HomeTeam,AwayTeam,', 1))
        except Exception as exc:
            notes.append(f'{lg}: source unavailable ({exc.__class__.__name__}); kept existing results')
            continue
        for r in rows:
            day = fd_date(r['Date'])
            if day >= '2024-07-01' and str(r.get('HG', '')).isdigit() and str(r.get('AG', '')).isdigit():
                d, t = utc(day, r.get('Time') or '12:00', UK)
                out.append((lg, f'{d}T{t}Z', r['HomeTeam'], r['AwayTeam'], int(r['HG']), int(r['AG'])))
    for slug in IL_SLUGS:
        try:
            rows = parse_cyprus(fetch(IL_PAGE.format(slug=slug)).decode('utf-8', errors='replace'))
        except Exception as exc:
            notes.append(f'isr.1 {slug}: source unavailable ({exc.__class__.__name__}); kept existing results')
            continue
        for r in rows:
            if r['hg'] is not None:
                d, t = utc(r['day'], r['time'], BUDAPEST)
                out.append(('isr.1', f'{d}T{t}Z', r['home'], r['away'], r['hg'], r['ag']))
    return out, notes


def merge_extra(store: dict, rows: list[tuple], names: dict | None = None) -> int:
    """Add results newer than the main source's last game in that league, under the same team ids. Never overwrites."""
    if names is None:
        names = json.loads(NAMES.read_text(encoding='utf-8'))
    last: dict[str, str] = {}
    for eid, when, lg, *_ in store['events'].values():
        if not eid.startswith('x:'):
            last[lg] = max(last.get(lg, ''), when[:10])
    added = 0
    for lg, when, home, away, hg, ag in rows:
        if when[:10] <= last.get(lg, ''):
            continue
        ids = []
        for name in (home, away):
            tid = names.get(lg, {}).get(name, f'x:{name}')
            store['teams'].setdefault(tid, name)
            ids.append(tid)
        eid = f'x:{lg}:{when[:10]}:{ids[0]}:{ids[1]}'
        row = [eid, when, lg, ids[0], ids[1], hg, ag, 0, 'post']
        if store['events'].get(eid) != row:
            store['events'][eid] = row
            added += 1
    return added


class Game:
    __slots__ = ('day', 'lg', 'home', 'away', 'hg', 'ag', 'neutral', 'kickoff')

    def __init__(self, day, lg, home, away, hg, ag, neutral, kickoff=None):
        self.day, self.lg, self.home, self.away, self.hg, self.ag, self.neutral, self.kickoff = day, lg, home, away, hg, ag, neutral, kickoff


def games(store: dict, cyprus: list[Match]) -> tuple[list[Game], list[Game]]:
    """(finished games, unplayed cup fixtures). Cyprus league games come from the supplement files."""
    done, todo = [], []
    for r in store['events'].values():
        eid, when, lg, h, a, hg, ag, neu, state = r
        day = datetime.fromisoformat(when.replace('Z', '+00:00')).date()
        if hg is not None and ag is not None and hg <= 12 and ag <= 12:
            done.append(Game(day, lg, h, a, hg, ag, bool(neu)))
        elif state == 'pre' and lg in CUPS:
            todo.append(Game(day, lg, h, a, None, None, bool(neu), when))
    for m in cyprus:
        if m.finished and m.league == 'cy.1':
            done.append(Game(m.day, 'cyp.1', CYPRUS_ESPN.get(m.home, 'cy:' + m.home), CYPRUS_ESPN.get(m.away, 'cy:' + m.away),
                             m.home_goals, m.away_goals, False))
    done.sort(key=lambda g: g.day)
    todo.sort(key=lambda g: (g.kickoff, g.home))
    return done, todo


# --- model ----------------------------------------------------------------------------------------------
class Ratings:
    def __init__(self, a, d, A, D, mu, h, league_of, counts):
        self.a, self.d, self.A, self.D, self.mu, self.h, self.league_of, self.counts = a, d, A, D, mu, h, league_of, counts

    def league(self, team):
        return self.league_of.get(team, 'other')

    def coefficient(self, team) -> float:
        """League coefficient on the log-goal scale: attack + defence of the team's league (0 = average league)."""
        lg = self.league(team)
        return self.A.get(lg, 0.) + self.D.get(lg, 0.)

    def rates(self, home, away, neutral=False) -> tuple[float, float]:
        lh, la = self.league(home), self.league(away)
        att_h = self.A.get(lh, 0.) + self.a.get(home, 0.); def_h = self.D.get(lh, 0.) + self.d.get(home, 0.)
        att_a = self.A.get(la, 0.) + self.a.get(away, 0.); def_a = self.D.get(la, 0.) + self.d.get(away, 0.)
        return (min(4., max(.15, exp(self.mu + (0 if neutral else self.h) + att_h - def_a))),
                min(4., max(.15, exp(self.mu + att_a - def_h))))


def fit(history: list[Game], asof: date, *, decay: float = DECAY_DAYS, team_ridge: float = TEAM_RIDGE,
        league_ridge: float = LEAGUE_RIDGE, iters: int = 120, warm: Ratings | None = None) -> Ratings:
    """Fit on finished games before asof - LAG_DAYS (the same three-day buffer as the league model)."""
    cutoff = asof - timedelta(days=LAG_DAYS)
    data = [g for g in history if g.day < cutoff]
    dom = {}
    for g in data:
        if g.lg not in CROSS_LEAGUE:
            dom.setdefault(g.home, Counter())[g.lg] += 1; dom.setdefault(g.away, Counter())[g.lg] += 1
    league_of = {t: c.most_common(1)[0][0] for t, c in dom.items()}
    counts = Counter()
    for g in data:
        counts[g.home] += 1; counts[g.away] += 1
    L = lambda t: league_of.get(t, 'other')
    rows = [(g.home, g.away, L(g.home), L(g.away), g.hg, g.ag, 0. if g.neutral else 1., exp(-(cutoff - g.day).days / decay)) for g in data]
    a = dict(warm.a) if warm else {}; d = dict(warm.d) if warm else {}
    A = dict(warm.A) if warm else {}; D = dict(warm.D) if warm else {}
    mu, h = (warm.mu, warm.h) if warm else (.25, .25)

    def residuals():
        out = []
        for hm, aw, lh, la, hg, ag, home, w in rows:
            eh = exp(mu + h*home + A.get(lh, 0.) + a.get(hm, 0.) - D.get(la, 0.) - d.get(aw, 0.))
            ea = exp(mu + A.get(la, 0.) + a.get(aw, 0.) - D.get(lh, 0.) - d.get(hm, 0.))
            out.append((w*(hg - eh), w*(ag - ea), w*eh, w*ea))
        return out

    def step(par, ridge, key_home, key_away, sign):
        g, H = Counter(), Counter()
        for row, (rh, ra, wh, wa) in zip(rows, residuals()):
            kh, ka = key_home(row), key_away(row)
            if sign > 0:   # attack: home side scores rh, away side scores ra
                g[kh] += rh; H[kh] += wh; g[ka] += ra; H[ka] += wa
            else:          # defence: home side concedes ra, away side concedes rh
                g[ka] -= rh; H[ka] += wh; g[kh] -= ra; H[kh] += wa
        for k in H:
            x = par.get(k, 0.)
            par[k] = x + max(-.5, min(.5, (g[k] - ridge*x) / (H[k] + ridge)))

    for _ in range(iters):
        step(a, team_ridge, lambda r: r[0], lambda r: r[1], 1)
        step(d, team_ridge, lambda r: r[0], lambda r: r[1], -1)
        step(A, league_ridge, lambda r: r[2], lambda r: r[3], 1)
        step(D, league_ridge, lambda r: r[2], lambda r: r[3], -1)
        res = residuals()
        mu += sum(x[0] + x[1] for x in res) / sum(x[2] + x[3] for x in res)
        res = residuals()
        h += sum(x[0]*r[6] for x, r in zip(res, rows)) / sum(x[2]*r[6] for x, r in zip(res, rows))
        # centre the league coefficients: 0 is the average league
        for par, s in ((A, 1), (D, -1)):
            m = sum(par.values()) / len(par) if par else 0.
            for k in par:
                par[k] -= m
            mu += s*m
    return Ratings(a, d, A, D, mu, h, league_of, counts)


def probabilities(r: Ratings, home: str, away: str, neutral: bool = False) -> dict | None:
    if min(r.counts.get(home, 0), r.counts.get(away, 0)) < MIN_GAMES:
        return None
    lh, la = r.rates(home, away, neutral)
    p = score_probabilities(lh, la)
    if any(not isfinite(z) for z in p.values()):
        raise ArithmeticError('Invalid probabilities')
    return {'p': p, 'xg': {'home': lh, 'away': la}}


def evaluate(history: list[Game], start: date, end: date, iters: int = 25) -> tuple[dict, dict]:
    """Cup games in [start, end): refit once per ISO week with data to (first game of the week - 3 days).
    Returns (model metrics, base-rate metrics) on the same games."""
    cups = [g for g in history if g.lg in CUPS and start <= g.day < end]
    weeks: dict[tuple, list[Game]] = {}
    for g in cups:
        weeks.setdefault(g.day.isocalendar()[:2], []).append(g)
    model, base, warm = [], [], None
    for key in sorted(weeks):
        week = weeks[key]
        asof = min(g.day for g in week)
        warm = fit(history, asof, iters=iters if warm else 120, warm=warm)
        prior = [g for g in history if g.lg in CUPS and g.day < asof - timedelta(days=LAG_DAYS)]
        if len(prior) < 80:
            continue
        cnt = Counter('home' if g.hg > g.ag else 'draw' if g.hg == g.ag else 'away' for g in prior)
        b = {k: (cnt[k] + 2) / (len(prior) + 6) for k in ('home', 'draw', 'away')}
        for g in week:
            r = probabilities(warm, g.home, g.away, g.neutral)
            if r is None:
                continue
            m = Match(g.lg, '', g.day, g.home, g.away, g.hg, g.ag, 'europe')
            model.append((r['p'], m)); base.append((b, m))
    return metrics(model), metrics(base)


def forecast(store: dict, cyprus: list[Match], asof: date, horizon: int = 21) -> tuple[list[dict], list[dict], dict]:
    """Forecast rows for cup fixtures from asof to asof + horizon, in the same shape as the league forecasts."""
    done, todo = games(store, cyprus)
    todo = [g for g in todo if asof <= g.day <= asof + timedelta(days=horizon)]
    if not todo:
        return [], [], {}
    r = fit(done, asof)
    names = store['teams']
    rows, skipped = [], []
    for g in todo:
        out = probabilities(r, g.home, g.away, g.neutral)
        base = {'league': CUPS[g.lg], 'date': g.day.isoformat(), 'home': names.get(g.home, g.home), 'away': names.get(g.away, g.away)}
        if out is None:
            skipped.append(base)
            continue
        p = out['p']
        rows.append(base | {'kickoff': g.kickoff, 'p1': round(p['home'], 4), 'px': round(p['draw'], 4), 'p2': round(p['away'], 4),
                            'over25': round(p['over25'], 4), 'btts': round(p['btts'], 4),
                            'xg_home': round(out['xg']['home'], 3), 'xg_away': round(out['xg']['away'], 3),
                            'league_factor': {'home': r.league(g.home), 'home_coef': round(r.coefficient(g.home), 3),
                                              'away': r.league(g.away), 'away_coef': round(r.coefficient(g.away), 3)},
                            'samples': {'home_games': r.counts[g.home], 'away_games': r.counts[g.away]}})
    table = {lg: round(r.A.get(lg, 0.) + r.D.get(lg, 0.), 3) for lg in sorted(set(r.A) | set(r.D))}
    return rows, skipped, dict(sorted(table.items(), key=lambda kv: -kv[1]))
