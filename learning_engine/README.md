# Tiki-Data Learning Engine v1

**QA candidate training only — no automatic production model release.**

1. GitHub Actions fetches 17 allowlisted OpenFootball CC0 league/season datasets with SHA-256 checksums (2024/25 through 2026/27).
2. Parses final scores strictly; missing results are missing, not 0:0.
3. Runs chronological rolling Poisson (home/away goal strengths, time decay, empirical-Bayes shrinkage), with a three-day result buffer.
4. Selects hyperparameters by Brier score on 2025/26 validation and checks untouched 2026/27 holdout against baseline, recording log loss and first-pick accuracy.
5. Blocks candidate approval for less than 85% recent final-score completeness (21–3 days before run), weak results, or fewer than 100 *independently logged pre-match* predictions.
6. Archives candidate model weights/profiles and audit reports as GitHub Actions artifacts for manual review (30-day retention).

**Important:** All historical backtests use archives fetched *today*, not as-of archives recorded before those historical kickoffs. These scores DO NOT represent verified live accuracy. OpenFootball is not a live events or lineup provider. The existing `tiki-data.pages.dev` prediction engine is separate and untouched.

## Run locally

```bash
python -m unittest discover -s tests -v
python -m learning_engine.pipeline --output learning-engine-output
```

No third-party Python dependencies or secrets. Network access is needed only for ingestion. Workflow scheduling starts after this PR is merged to the default branch because GitHub Actions cron runs there; branch push/PR runs tests before approval.


## Research v2: penalized Dixon–Coles low-score correction

Added `learning_engine/advanced.py`, a no-dependency experimental model that **starts from the existing shrinkage/time-decayed Poisson team strengths** and fits a league-level low-score interaction parameter `rho`. The parameter is estimated from historical final scores via **bounded Newton–Raphson on a ridge-penalized log likelihood**. The joint Poisson score distribution is normalized and produces mutually consistent 1X2, Over/Under 2.5, BTTS, clean-sheet probabilities, expected goals and five likely scorelines.

Important safeguards: strict three-calendar-day result cutoff, minimum 80 prior league results and five venue results per team, no made-up predictions for unknown/promoted/cross-division opponents. Higher mathematical complexity alone does NOT imply better forecasts.

`pipeline.py` selects independent-Poisson parameters using retrospective 2025/26 validation, then evaluates Dixon–Coles **on the same prediction cohort** against that independent Poisson and on the **later 2026/27 holdout**. The advanced candidate cannot be promoted unless both Brier score and log loss improve by at least 0.002 on both periods, the fresh-results checks pass, and 100 independently recorded pre-match predictions exist. The comparison uses the latest fetched retrospective archive, **not** true archived pre-match snapshots.

**The public production predictions continue to use their existing independent API.** This new algorithm is a QA-only research candidate; it does not replace the API or change betting recommendations. GitHub Actions produces candidate and audit artifacts, never automatically deploys a model.

Data source is currently problematic: on 2026-10-16 the existing Cloudflare D1 `tiki_data_lab` contained 5,674 rows, 4,031 finished scores and latest scored fixture 2026-09-20. More advanced mathematics cannot compensate for missing results. Update and independently verify the source snapshots before discussing production use.

## Pre-match forecasts (2026-12-13)

Each run on `main` (06:20 and 16:20 UTC, and on pushes that change the engine or its data) also forecasts every
unplayed fixture in the next 21 days with the selected time-decayed Poisson parameters, and commits them to
`data/predictions/latest.json` plus a dated copy in `data/predictions/archive/`. Forecasts are **pre-match only**:
1X2, Over 2.5, BTTS and expected goals, never updated during a match.

- Fixture dates come from `data/fixtures/2026-27/*.json` (OpenFootball names, dates corrected from football-data.co.uk),
  because OpenFootball's own 2026-27 dates have gone stale. A league with no fixture file falls back to OpenFootball.
- A fixture is skipped, not guessed, when its league has under 80 prior results or a team has under five venue games.
  Cyprus has no history source in the engine yet, so it gets no forecasts.
- The Git history of `archive/` is the independent pre-match log: a forecast counts only if it was written on an
  earlier date than its fixture. Once scored, those count towards the 100-prediction promotion gate.
- The Dixon-Coles candidate stays research-only; the published forecasts use the independent Poisson model, which beat
  the base-rate baseline on the 2026-27 holdout (Brier 0.589 vs 0.643, top-pick 53.4% vs 45.5%, N=616; retrospective).

## Automatic data refresh and Cyprus (2026-12-13)

`python -m learning_engine.pipeline --refresh ...` first runs `learning_engine/refresh.py`, and the scheduled job on
`main` commits whatever it changed:

- **Results**, top five leagues and Greece: football-data.co.uk 2026-27 CSVs → `data/supplemental/2026-27/*.json`, club
  names mapped with `data/names/football-data.json` (built from matches both sources record with the same date and score).
- **Fixture dates**: football-data.co.uk `fixtures.csv` (the coming week, UK time → UTC) updates `data/fixtures/2026-27/*.json`.
- **Cyprus First Division** (`cy.1`): penzcentrum.hu results for 2024-25, 2025-26 and 2026-27 (Budapest time → UTC) and the
  2026-27 matches still to play. OpenFootball has no recent Cypriot seasons. The 28 Cypriot results in the site's public
  prediction log all agree with this source.
- A failed or short download leaves the existing file untouched (a results file never shrinks by more than 10%).

## Sharper team strength and European cups with a league coefficient (2026-12-14)

- **Leagues:** a team's attack and defence now come from all of its games (home and away), as ratios to the
  league's venue averages, instead of only its same-venue games. The 2025/26 validation picks prior 4 and a 300-day
  decay from a wider grid. On the untouched 2026/27 holdout (N≈700): Brier 0.590 → 0.567, top pick 53.4% → 56.4%.
  The probabilities stay calibrated: confidence rises only as far as the results support it.
- **UEFA Champions, Europa and Conference League** (`learning_engine/europe.py`): one Poisson rating model over 18
  domestic leagues plus the three cups (results since July 2024 in `data/europe/results.json`, Cyprus from the
  penzcentrum.hu supplements). Each club's strength is its league's coefficient plus its own strength inside the
  league. The coefficient is learned only from cross-league cup games, so the champion of a weak league is still
  rated below a good club of a strong league. Cup games, chosen on 2025/26 and checked on 2026/27:
  validation N=468, Brier 0.569 (base rate 0.618), top pick 57.1% (49.2%); holdout N=250, Brier 0.552 (0.632),
  top pick 58.0% (46.4%). Without the league coefficient the same model scored Brier 0.587 on validation.
- Cup forecasts go into `latest.json` with league `ucl`, `uel` or `uecl` and a `league_factor` field; the fitted
  coefficients are under `europe.league_coefficients`.

## Filling the gaps in the training results (2026-12-15)

An audit of every league and season the engine trains on found results that were never recorded. Added:

- **Greece 2025-26**: the full season (236 games; only 62 were there, none after 2025-11-03). Every score matches a second source.
- **Serie A 2024-25**: the last round (10 games). **Bundesliga 2026-27**: two games left out on 2026-11-07 because sources disagreed;
  two independent sources now agree.
- **European cups model**: qualifying rounds since 2024 (1,160 games decided in 90 minutes), Israel 2025-27, Romania and Switzerland
  since October 2025. The Cypriot clubs Apollon and Aris are linked to their European games.
- **Not added**: Nantes - Toulouse (2026-05-17). It was abandoned, although one source lists it as 0-0.

Effect on the same games (positive = better, 95% bootstrap interval): cups 2025/26 N=468, Brier 0.5688 → 0.5642
(-0.003 to +0.012); cups 2026/27 N=250, 0.5516 → 0.5451 (-0.003 to +0.016); Greece 2026/27 N=71, 0.505 → 0.495
(-0.012 to +0.032). The direction is consistent, but the samples are too small to prove it. Other leagues are unchanged.
These results train the model only: no forecast was added to the public log for a game already played.

## Compared with bookmaker odds, and learning from past ones (2026-12-26)

**Benchmark.** Six leagues with odds (top five and Greece), margin removed, same matches:

| Season | N | Model before | Model now | Average closing odds |
|---|---|---|---|---|
| 2025/26 | 1,837 | Brier 0.595 | 0.583 | 0.577 |
| 2026/27 | 722 | 0.569 | 0.566 | 0.552 |

The odds forecast better than the model, before and after this change. Backing every outcome where the new model saw at
least 5% "value" at average odds would have lost 16% (2025/26, 966 bets) and 21% (2026/27, 449 bets). **The forecasts are
not a way to beat a bookmaker, and nothing here may claim that.**

**What changed** (`learning_engine/market.py`). Goals are a noisy measure of strength. For past matches the closing odds
are turned into the expected goals they imply, and attack and defence are learned from those (prior 0.5, 180-day decay,
chosen on 2025/26). The odds of the match being forecast are never used, and the three-day buffer applies. Only the derived
figures are stored (`data/market/expected.json`), not the odds. Cyprus and the European cups still learn from goals.

- All leagues incl. Cyprus: 2025/26 N=2048, Brier 0.591 → 0.580; 2026/27 N=827, 0.5675 → 0.5652.
- Six leagues: the 2025/26 gain is beyond chance (95% interval +0.007 to +0.017); the 2026/27 gain is not proven (-0.006 to +0.010).
- On 2026/27 the top pick was right slightly less often (55.3% against 55.9%), while the probabilities were better.
- Tried and rejected: shots on target. They helped on 2025/26 but made 2026/27 worse.

## Picks of the day (2026-12-26)

`learning_engine/picks.py` takes, for each category, the outcome with the highest model probability: 1X2 (`std`), over 2.5,
both teams to score, draw, exact score, and the two and three likeliest 1X2 outcomes together (`double`, `triple`).
No person chooses. `std`, `over` and `gg` are skipped when nothing is above 50%, and a day with under three matches has none.

- **Locked:** `data/picks/days/<date>.json` is written once, the day before, and never rewritten. Git shows when.
  If that run was missed, the day's own run may write it, only from matches starting at least 30 minutes later.
- **Scored in public:** `data/picks/latest.json` has every pick with its result and the totals of each category next to the
  number the probabilities promised. A match with no 90-minute result within a week is void. The record starts empty;
  days already played are never added.
- **Not a way to beat a bookmaker:** see the benchmark above. In a back-test (205 match days, average odds) no category had
  a return distinguishable from zero except under 2.5, which clearly lost and is therefore not offered.

## Match analysis and bookmaker odds (2026-12-26)

- `learning_engine/analysis.py` writes `data/analysis/latest.json`: for every coming match the league position, home and away
  records, last five games, how often the last ten had over 2.5 goals or both teams scoring, and head to head since 2024.
  The site turns these into sentences. Injuries, suspensions and line-ups are not in the sources, and the site says so.
- `learning_engine/odds.py` writes `data/odds/latest.json`: Bet365, bwin, the market average and the market's highest price
  for the coming matches of the top five leagues and Greece, from football-data.co.uk (updated about twice a week, each row
  with its time). They are shown for comparison, without links, and never feed the forecast of their own match.
