<p align="center">
  <a href="https://tiki-data.com/"><img src="docs/brand/logo.svg" alt="Tiki-Data" width="360"></a>
</p>

<p align="center">
  <b>Football probabilities you can check.</b><br>
  1X2, Over/Under 2.5 and both-teams-to-score probabilities, logged publicly before kick-off.
</p>

<p align="center">
  <a href="https://tiki-data.com/">tiki-data.com</a> ·
  <a href="https://tiki-data.com/#/transparency">Transparency report</a> ·
  <a href="learning_engine/README.md">Learning engine</a> ·
  <a href="https://github.com/metaxoulis/tikidatacy/actions/workflows/learning-engine.yml">Retraining runs</a>
</p>

<p align="center">
  <a href="https://github.com/metaxoulis/tikidatacy/actions/workflows/learning-engine.yml"><img src="https://github.com/metaxoulis/tikidatacy/actions/workflows/learning-engine.yml/badge.svg?branch=main" alt="Learning engine"></a>
</p>

> **Ελληνικά:** Το Tiki-Data δημοσιεύει πιθανότητες 1X2, Over/Under 2,5 και G/G για ποδοσφαιρικούς αγώνες. Το μοντέλο
> εκπαιδεύεται εδώ δύο φορές τη μέρα και κάθε πρόβλεψη καταγράφεται δημόσια πριν τη σέντρα, ώστε να μπορεί να ελεγχθεί
> μετά το τελικό σφύριγμα. Δεν είναι στοιχηματική συμβουλή. 18+.

## Competitions

| League | Code | European cups | Code |
|---|---|---|---|
| Super League (Greece) | `greece` | UEFA Champions League | `ucl` |
| Cyprus First Division | `cyprus` | UEFA Europa League | `uel` |
| Premier League | `epl` | UEFA Conference League | `uecl` |
| La Liga | `laliga` | | |
| Serie A | `seriea` | | |
| Bundesliga | `bundesliga` | | |
| Ligue 1 | `ligue1` | | |

## How it works

```mermaid
flowchart LR
  A[Results and fixtures<br>OpenFootball · football-data.co.uk<br>penzcentrum.hu · ESPN] --> B[Learning engine<br>GitHub Actions, 06:20 and 16:20 UTC]
  B --> C[Unit tests<br>leakage and sanity gates]
  C --> D[Retrain and check<br>validation 2025/26 · holdout 2026/27]
  D --> E[data/predictions/latest.json<br>+ dated archive]
  E --> F[tiki-data.com]
  F --> G[Forecast logged before kick-off]
  G --> H[Final score → hit or miss<br>in the transparency report]
```

1. **Refresh.** Each run downloads new results and fixture dates and commits them under `data/`.
2. **Test.** The unit tests check that no result from the future and nothing from the last three days before a match
   reaches the model. If a test fails, nothing is published.
3. **Train and check.** Settings are chosen on the 2025/26 season and then checked on 2026/27 games the choice never saw.
4. **Publish.** Forecasts for every fixture in the next 21 days go to `data/predictions/latest.json`, with a dated copy in
   `data/predictions/archive/`. They are pre-match only and never change during a match.
5. **Log and score.** The site stores each forecast with a timestamp before kick-off. After the final whistle it is
   marked as a hit or a miss. Only forecasts logged before kick-off count; none are made up after the fact.

## The models

**Leagues: time-decayed Poisson.** Each team gets an attack and a defence rating from all of its games in the league,
compared with the league's home and away averages. Older games count less (300-day decay), and teams with little
history are pulled towards the league average. The two expected-goal rates give a full score grid, from which come
1X2, Over 2.5 and BTTS.

**European cups: ratings with a league coefficient.** One rating model covers 18 domestic leagues and the three UEFA
cups. A club's strength is its league's coefficient plus its own strength inside that league. The coefficient is
learned only from games between clubs of different countries. So the champion of a weaker league is still rated below
a good club from a stronger one: Omonia dominate Cyprus, but Real Madrid are clear favourites against them.

### Checked on games the model had not seen (2026/27)

| | Games | 1X2 top pick | Brier score | Base rate (Brier) |
|---|---:|---:|---:|---:|
| Leagues | 697 | 56.5% | 0.567 | 0.645 |
| European cups | 250 | 58.0% | 0.552 | 0.632 |

Lower Brier is better. These are back-tests on results downloaded today, not a live record. The live record of
forecasts logged before kick-off is in the [transparency report](https://tiki-data.com/#/transparency).

## Repository layout

| Path | What it holds |
|---|---|
| `learning_engine/` | Data refresh, models, evaluation and forecasts (Python, standard library only) |
| `tests/` | Unit tests for the engine and the front-end checks |
| `data/fixtures/`, `data/supplemental/` | Fixture dates and results that fill gaps in OpenFootball |
| `data/europe/` | ESPN results and cup fixtures for the European model |
| `data/predictions/` | `latest.json` and the dated archive of every published forecast |
| `.github/workflows/learning-engine.yml` | Twice-daily retraining and publishing |
| `frontend/`, `frontend-v13/`, `matchcenter/`, `workers/` | Earlier Match Center experiments and their workers |
| `docs/` | Setup notes, source reviews and experiment write-ups |

## Run it locally

```bash
python -m unittest discover -s tests -p 'test_*.py' -v
python -m learning_engine.pipeline --output learning-engine-output --predictions data/predictions
```

Python 3.12, no third-party packages and no secrets. Add `--refresh` to download new results first.

## Data sources

- [OpenFootball/football.json](https://github.com/openfootball/football.json) (CC0-1.0): past seasons.
- [football-data.co.uk](https://www.football-data.co.uk/): 2026/27 results and fixture dates for the top five leagues and Greece.
- [penzcentrum.hu](https://www.penzcentrum.hu/): Cyprus First Division results and fixtures.
- ESPN public scoreboards: European cups and the domestic leagues used by the league coefficient.

## Safety

- The Cloudflare production project `tiki-data` never deploys automatically from this repository. The site only reads
  the published forecasts file.
- Do not commit secrets, API keys, `.dev.vars` or real user information.
- Probabilities, not betting advice. 18+. Play responsibly.

<p align="center"><img src="docs/brand/logo-ball.svg" alt="" width="56"></p>
