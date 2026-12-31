# DECISIONS

Every default and modeling choice, with the reason. Tunables live in `config.yaml`; section names below match it.

## Rules research (verified 2026-11-05)

* **Overtime, regular season (2025 rule, unchanged in 2026):** one 10-minute period; both teams are guaranteed a
  possession; the second possession ends the game the moment the second team leads; if the second team's
  possession ends and it trails, the first team wins; level after both → sudden death; a defensive score ends
  the game; ties possible when time expires; 2 timeouts each; two-minute warning; no onside kicks.
  Source: [Football Zebras, 2025 OT rules](https://www.footballzebras.com/2025/04/everything-you-need-to-know-about-the-new-overtime-rules/),
  [NBC Sports / PFT](https://www.nbcsports.com/nfl/profootballtalk/news/2025-nfl-overtime-rules-how-does-it-work-rule-changes-for-2025-season-explained).
* **Overtime, postseason:** same possession rules, 15-minute periods, play continues until a winner; 3 timeouts per
  two-period "half". Implemented as `--playoff`.
* **Kickoffs:** dynamic kickoff since 2024. 2025: end-zone touchback to the 35 (verified in data: `yardline_100` 65
  after touchbacks), landing-zone touchback to the 20. 2026 changes ([Football Zebras 2026](https://www.footballzebras.com/2026/04/nfl-owners-approve-rule-changes-for-the-2026-season/)):
  onside kick may be declared at any time, touchback after a penalty-moved kickoff goes to the 20, receiving team
  setup zone limited to 5 players (5-3-2 returns). Data shows the return rate rose (73.9% → 79.7%) and touchbacks fell
  (20.9% → 16.3%) in 2026, so **2026 is its own kickoff era** (`kickoff_rules.eras`). If an era has fewer than
  `min_era_kickoffs` (400) kickoffs in the no-lookahead window, the previous era is added.
* **Spread convention:** nflverse `spread_line` is positive = home favored (verified against moneylines).
  `--spread` uses home perspective, negative = home favored, so `--spread = -spread_line`.

## Data (`data`)

* **Window:** target season (through `--through-week`) + 1 prior season, weights 1.0 / 0.35 (spec default).
  Weighted sampling (cumulative weights), never duplication. Postseason plays of prior seasons included at their
  season's weight (they are real football against good teams).
* **FG / XP / 2PT** use 3 prior seasons with weights 0.8^k: kicking rates need more data than one season gives
  and change slowly.
* **Garbage time** (Q4, offense wp < 0.05 or > 0.95) removed from outcome pools and play-call tendencies (spec).
  Kept for clock and special-teams pools and, since model 3 (December 2026), for the pass/run choice: without
  those snaps a team far ahead kept throwing (see *Play-calling: learning from the check-up's misses*).
* **Cache:** `data/cache/pbp_<season>.parquet`, `schedules.parquet`. Completed seasons never re-download; the
  current season re-downloads when older than 12 h. On network failure the stale cache is used with a warning.
* **End spot of every play comes from the next snap** (penalty enforcement, fumble recoveries, returns are all in
  it). See SCHEMA_NOTES.md for validation.

## Situation buckets (`buckets.py`)

Spec buckets: down 1–4; distance 1–2 / 3–6 / 7–10 / 11+; zone own 1–20 / own 21–50 / opp 49–21 / RZ 20–6 / goal-to-go 5–1;
score down 9+ / down 1–8 / tied / up 1–8 / up 9+; time normal / last 2:00 of a half / Q4 last 5:00 (outside 2:00).

**Score buckets are used for play calling but not outcomes.** Once play type, down, distance and field zone are
fixed, the score adds little to the outcome distribution and would thin every outcome cell 5×.

### Back-off chain (outcome pools)

Sampling a scrimmage outcome:
1. **Side:** offense's own plays with probability `w_off` (0.5), else plays the defense allowed.
2. **Team level:** the finest level with ≥ `min_bucket_n` (40) weighted plays, in order:
   `(down 1/2/3+4, distance 1–2/3–6/7+, field zone)` → `(early/late down, field zone)` → `(field zone)`, where the team
   field zone is outside the 20 / red zone 20–6 / goal-to-go 5–1. The last level is used however thin it is (its
   team weight n/(n + k) is then small); there is no all-field level.
3. **Team vs league:** with probability `n/(n + k_outcome)` (k = 60) sample the team pool at that level, else the
   league pool.
4. **League level:** the finest with ≥ `league_min_n` (40) weighted plays:
   `(down, distance, zone, time)` → `(down, distance, zone)` → `(early/late, distance, zone)` → `(distance, zone)` → `(zone)`.

Team pools always keep the red-zone **and goal-to-go** split, because rows sampled from farther out and applied
closer to the goal line overstate red-zone efficiency: a 4-yard run from the 15 applied at the 3 is a TD.
(Until 2026-11 the team chain was `(…, red zone y/n)` → … → `(all plays)`. The all-field fallback was hit whenever a
team had < 40 weighted red-zone plays, i.e. most of every early season, and red zone 20–6 and goal-to-go shared one
cell. Replaying every real 2024–26 snap through the model built before its week: goal-to-go designed-run TD rate
sim 52–54% vs actual 39–41%; red zone 20–6 8.1–8.3% vs 6.2–6.5%. With the 3-way field zone and no all-field level:
goal-to-go 44–47%, total backtest points −0.3 to −0.5 per team, 2024–25–26 total bias +0.29/+0.96/+1.05 →
−0.52/+0.34/+0.05, log loss −0.008/−0.003/−0.016. The remaining goal-line run excess comes from within-zone
mixing (rows from the 15 applied at the 8); not pursued because aggregate red-zone TD% is on target pooled over
2023–26 (−0.3%). It is not on target every season: −5% in 2024 (flagged), and field-goal attempts run +3.4% pooled,
+5% in 2024–25, since a goal-line TD that no longer happens is often a field goal instead. Both are on the open list.)

Diagnose splits `ypc` (all rushes incl. QB scrambles, the official definition, same in sim and data) into
`ypc_designed` (run pools) and `scramble_rate` (scrambles per dropback, QB pools): the aggregate mixes two sub-models.

### TD censoring (Kaplan-Meier extension)

A TD row only says the gain was ≥ its yard line. When such a row, sampled from closer to the goal line than the
sim's ball, is applied, the extra distance is drawn from P(G ≥ y | G ≥ c) using a weighted Kaplan-Meier survival
curve of gains, estimated **per field zone** (compressed field near the goal line). Without the extension, points
were −7.5% vs actual; with a single pooled curve +5%; per-zone is used.

## Play calling (`playcall`)

* League P(pass | down, distance, zone, score, time): hierarchical additive smoothing toward the parent cell
  (m = 25). On real 2025 Q1–Q3 situations the table predicts 60.4% pass vs 60.1% actual.
* Team offset in logit space = pass rate over expected, shrunk by n/(n + 300).
* 4th down: league P(go | distance, yardline bin, score, time) + shrunk team offset (k = 60 4th downs).
  FG vs punt by yardline, evaluated at a kicker-range-adjusted yardline. Forced logic: trailing in the last 2:00
  (or the second OT possession) → FG if within 3 and in range, else go; trailing by 9+ in the last 5:00 → go unless
  a FG makes it one score; tied in the last 2:00 and in range → FG. Never attempt a FG under 30% make probability.

## Clock (`clock`)

* Snap-to-snap deltas are split into **live duration** (from snaps after which the clock stopped anyway:
  incompletions, out of bounds inside the stop windows, timeout called, change of possession) and **runoff**
  (delta − mean duration of that play kind) for running-clock snaps, by tempo.
* Tempo: hurry = trailing in Q4/OT last 5:00 (or down 9+ in the last 10:00), tied in the last 2:00, everyone in the
  last 2:00 of the first half. Milk = leading in Q4 last 5:00 (or up 9+ in the last 10:00). Measured means:
  normal 31.7 s, hurry 21.4 s, milk 33.8 s runoff.
* Out of bounds stops the clock only in the last 2:00 of the first half and last 5:00 of the second half;
  otherwise the clock restarts on the ready signal (27.9 s runoff).
* Penalties: runoff after a foul is sampled only from fouls where the previous snap left the clock running.
* **Team pace:** each offense's neutral-situation runoff (normal tempo, score within 7) relative to league,
  shrunk with k = 150 snaps (2026 range: NO 0.94 to PIT 1.03).
* **`runoff_scale` = 1.03:** per-kind elapsed time matches data, but the sim's pass rate runs ~2–3% high (more
  incompletions → more clock stops), giving ~4% too many possessions. 1.03 brings drives/game to +1.6% and
  plays/game to −0.3% on the 2025 sanity run. Tunable in Phase 3.
* Two-minute warning: a play in progress at 2:00 completes; otherwise the clock stops at 2:00.

## Kicking (`kicking`)

* FG: logistic in distance and distance² (IRLS). Kicker logit offset = Σ(made − p)/(Σ p(1−p) + k_kicker), k = 15
  information units ≈ τ = 0.26 logits, "shrunk hard"; FG and XP attempts both inform it. Current kicker = the team's
  most recent FG/XP kicker in the window.
* Missed FG: ball at the spot of the kick (LOS + 7), or the 20 if the kick was from inside the 20. Blocked share of
  misses from data (12%); 8% of blocks returned for TDs (config).
* XP: league rate (95.2%) with kicker offset. 2PT: league rate (48%) over 3 seasons.
* 2-point chart (Q4+): go when the post-TD margin is −2, −5, −10, −13, +1, +5, +12; plus a 4% random rate elsewhere.
  Second OT possession down 1 or 2: go for 2.
* Punts: league rows by 5-yard line-of-scrimmage bin; net yards translated to the sim's spot; touchback if past
  the goal line; muffs/penalty retentions and return TDs from the row; punting-team net offset shrunk (k = 60).
* Kickoffs: league rows from the kickoff era only, kicking-team start-position offset shrunk (k = 150). Onside:
  Q4 trailing with ≤ 2:30 left, or trailing by 9+ with ≤ 5:30; outcomes pooled over 2024+ (129 attempts, 6% recovered).
* Safety free kick: receiving team starts 10 yards better (config) than a normal kickoff (too rare to sample).

## Pre-snap fouls

Separate per-snap event (2.6% offense, 0.5% defense league rates), team rates shrunk with k = 400 snaps; yardage
from league pre-snap rows; half-the-distance enforced near the goal lines.

## Home field (`home_field.tilt`)

Exponential tilt of scrimmage sampling weights by EPA: home offense × exp(+0.006·EPA), away offense × exp(−0.006·EPA).
Backtest sweep (2025 wk 3–18, same games/seeds): each +0.006 adds ≈ 1.75 pts of home margin. 0.006 ≈ 1.75 pts,
in line with the 2023–26 average home margin (1.9) and market HFA (~1.5–2). 2025 alone wanted more
(bias −1.2 pts at 0.006, 0 at 0.012) but Brier/log loss got slightly worse at 0.012 and 2025's home margin was
above the long-run average, so 0.006 is kept and left to the multi-season tuner.

## Additive matchup correction (`sim.matchup_strength`, `sim.k_team_epa`) — the biggest accuracy fix

The spec's matchup blend samples the offense's plays with prob w_off, else the defense's allowed plays. That is a
*mixture*: if the offense is +a better than average and the defense allows +b more, the mixture's mean shift is
w·a + (1−w)·b, i.e. **half** the additive matchup effect a + b. The first backtest showed exactly that: predicted
margins had sd 2.4 vs the market's 6.4.

Fix (keeps the mixture, so team-specific play *shapes* stay): sampled rows are EPA-tilted (rejection sampling,
accept ∝ exp(λ·EPA), EPA clipped to ±4) with λ solved per matchup and play type so the tilted mixture's mean EPA
equals league + strength × (shrunk offense effect + shrunk defense effect). The offense pass effect comes from the
*starting QB's* dropbacks (prior: backup level for a QB with no sample, fading to league average once he has
`backup_max_dropbacks`); shrinkage n/(n + k_team_epa), k = 300. λ is measured on 1,500 league-mix situations with a
separate RNG so the game stream is untouched. Weather and rest/travel shifts enter the same target.

| 2025 wk 3–18, 240 games, 300 sims | Brier | log loss | MAE margin | MAE total | corr vs spread | sd pred margin |
|---|---|---|---|---|---|---|
| mixture only (baseline) | 0.2339 | 0.6624 | 10.85 | 10.71 | 0.77 | 2.39 |
| + additive correction | **0.2087** | **0.6084** | **9.98** | 10.65 | 0.86 | 6.16 |
| closing market | 0.2151 | 0.6177 | 10.08 | 10.13 | — | 6.41 |

(First version shrank every QB toward the backup level, which tilted all matchups negative: INT rate +19% in the
sanity check. Fixed before the numbers above.) 80% interval coverage: margin 0.83, total 0.76, points 0.80.

## QB availability (`qb`)

Team-specific dropback samples come from the starting QB's own dropbacks (from any team in the window, so traded
QBs carry their history) with weight n/(n + k_qb), k = 100; otherwise from a league pool of low-sample QBs
(< 150 weighted dropbacks). Sack, INT and scramble rates therefore move with the QB. Default starter = the main
passer of the team's latest game. Backtests use the QB who actually started (public before kickoff); other
injuries are not replayed in backtests.

## Availability (`availability`)

Out / IR / reserve → 0; Doubtful → 0 (configurable); Questionable → 0.75, × 0.67 if the last practice was DNP,
× 1.15 (cap 0.95) if full; no game status yet: DNP → 0.5, Limited → 0.95. Roster status `INA` is last week's
game-day inactive list and is *not* treated as out. Each sim rolls availability independently. Overrides
(`overrides/<season>_wk<NN>.yaml`, `--out/--in`) always win; names are fuzzy-matched and fail loudly. Data freshness
printed every run (download time, latest injury week, depth-chart snapshot; nflverse release timestamps when the
GitHub API is reachable).

## Players (`players`)

Usage shares over the team's last 6 games, computed over the games each player appeared in (a missed game does not
dilute a healthy player's role); out players' shares are redistributed proportionally; players new to the team ramp
from a depth-chart prior. Yards-per-opportunity efficiency vs league, shrunk with k = 80, is applied as a
multiplier to positive gains and **normalized to a usage-weighted mean of 1 per team**, so team totals stay what
the pools say and player stats sum to the team box score. Not yet modeled: the team-efficiency effect of losing a
non-QB player (with/without splits are too noisy at this sample size; left for the tuner later).

## Kicking decisions (diagnose-driven fixes)

* Touchback yard line is per kickoff era (`legacy 25, dk2024 30, dk2025/dk2026 35`). One global 35 was wrong for 2024
  weeks: diagnose flagged kickoff start position at 8 SE.
* FG-vs-punt table smoothed ±1 yard (±3 leaked the 35–37 attempt rate across the range cliff) and the kicker range
  shift is relative to the *average current kicker* (survivorship: current kickers average +0.8 yd). 55–62-yard
  attempt rate: 23% → 17% (actual 17%). Sanity FGA +7.5% → +2.8%.

## Weather (`weather`)

Ridge-shrunk effects fit on 2022–26 outdoor games: FG/XP logit −0.010·(wind−8)·dist/40, −0.18 per 10°F below 45,
−0.04 for precipitation; dropback EPA −0.004 per mph over 8, −0.006 per 10°F below 45, −0.037 with precipitation
(a 25°F / 22 mph / rain game: FG −0.55 logit at 45 yd, −0.10 EPA per dropback). Upcoming games use Open-Meteo at
the stadium (lat/lon table in `weather.py`) averaged over kickoff +0–2 h; backtests use recorded game weather (the
schedule has temp/wind but no precipitation text, so backtests ignore rain). Domes, closed and retractable roofs
skip. `weather.strength` (default 1) is tunable.

## Rest / travel (`rest_travel`)

Off a bye +0.6 pts, short week −0.6, visitor −0.25 per time zone crossed (max 3), applied as EPA shifts (half to
each offense). Defaults from common estimates; `rest_travel.strength` is tunable and diagnose's residual breakdown
checks short-rest games.

## Coaching changes (`regime`)

`regime_changes.yaml` entries downweight a team's plays before the change date to 0.3 for play-call tendencies
only (pass rate over expected, 4th-down aggressiveness); outcome pools (talent) are unaffected.

## Reproducibility

Backtests must be identical across runs and worker counts or tuning compares noise. Found and fixed: polars joins do
not preserve order (re-sorted after every join; no join before index-sampled lists), polars group order is
thread-dependent (pool segments laid out in sorted key order with per-segment cumulative weights), tie-broken
sorts, rounded aggregate tables. Verified: identical results across 3 runs with 2 vs 3 workers.

## Markets (READ-ONLY)

Kalshi public market data only (GET, no key, no orders, no account). Series discovered by title, events matched by
team names + date. Fee = ceil_to_cent(0.07 × C × P × (1−P)) taker / 0.0175 maker (from Kalshi's fee schedule as
reported by several sources; verify on kalshi.com before relying on it — it is in config). Edge = sim prob −
(ask you'd actually pay + fee). Scanner rules in `scanner` config; a market type alerts only after ≥ 50 graded
signals with positive CLV.

## Sanity check (2025 regular season, every game × 8–20 sims, in-sample)

See `tests/test_sanity.py`. Latest: points +2.4%, plays −0.3%, pass rate +2.4%, sack rate −1.5%, INT rate −2.2%,
comp% +0.2%, YPA +0.6%, punts −4.2%, FGA +5.5%, FG% −1.7%, 3rd down −0.5%, RZ TD% +1.8%, turnovers 0.0%,
drives +1.6%, kickoff start −0.4%, punt start +0.9%.
Known: FGA runs ~5% high (FG attempts per drive +3%); the diagnose report will track it.

## Engineering

* One `numpy.random.Generator(seed)` per run; uniforms drawn in blocks of 65,536 and consumed in order, so a seed
  reproduces a run exactly (tested).
* Pools are flat Python lists of row ids and global running cumulative weights; sampling = `bisect` within a
  segment. 2,000 sims of one game take ~4–5 s.


## Tuning run 1 (2026-11-05): not promoted

`gridsim tune --train 2023-2024 --validate 2025 --trials 24 --sims 300` (every 2nd train game, weeks 3–18), output in
`tuning/20261105-074738/`. Objective = log loss + CRPS(margin)/10 + CRPS(total)/10.

| | train 2023–24 objective | validation 2025 objective | 2025 log loss | 2025 Brier | 2025 CRPS margin | 2025 CRPS total | 2025 MAE margin | 2025 MAE total |
|---|---|---|---|---|---|---|---|---|
| current config | 2.14565 | **2.08495** | **0.6143** | **0.2107** | **7.192** | **7.515** | **10.03** | 10.54 |
| best trial (11) | 2.09960 | 2.09523 | 0.6166 | 0.2135 | 7.220 | 7.567 | 10.06 | 10.54 |
| closing market (2025) | | | 0.6177 | 0.2151 | | | 10.08 | 10.13 |

The best trial (fewer passes, slower pace, less team shrinkage, more recency, more HFA) improved train by 0.046 but
validation got *worse* — flagged "likely overfit", config.yaml unchanged. With ~240 games per season the objective
noise between configs is comparable to the gains, so short tuning runs mostly chase noise; run the full
`--trials 150` with more train seasons overnight, or `--sampling-only` for a faster, lower-dimensional search.

**Held-out results for the current config (weeks 3–18, 240 games per season, no lookahead):**

| season | sim Brier | market Brier | sim log loss | market log loss | sim MAE margin | market | sim MAE total | market | sd pred margin (mkt) |
|---|---|---|---|---|---|---|---|---|---|
| 2025 | 0.2107 | 0.2151 | 0.614 | 0.618 | 10.03 | 10.08 | 10.54 | 10.13 | 6.05 (6.41) |
| 2024 | 0.2215 | 0.1933 | 0.634 | 0.572 | 10.51 | 9.55 | 9.87 | 9.79 | 4.65 (5.73) |
| both | 0.2161 | 0.2042 | 0.624 | 0.595 | 10.27 | 9.82 | 10.21 | 9.96 | |

**Honest read: the closing market is better on average.** 2025 looks slightly better than the market, 2024 clearly
worse (the market was unusually sharp in 2024, and the sim's margins were compressed: sd 4.65 vs 5.73). The likely
cause is information the model cannot see — offseason roster/QB changes (a QB new to a team with little recent
sample is shrunk toward backup level, e.g. 2024 MIN) and early-season reliance on last year's team. Treat sim-vs-market
gaps as hypotheses to grade live (`grade`, `scorecard`, signal CLV), not as edges. Totals are the main known weakness, together with the margin *shape*
(one-score games 45% sim vs 50% actual; margin exactly 3: 10.8% vs 14.2%), which diagnose now reports as "key numbers".

## Local settings and the no-console setup

- Changes made on the Settings page, and tuned settings you choose to use, are written to `config.local.yaml` (only the
  values that differ from `config.yaml`), merged over `config.yaml` at load time. It is git-ignored and not in the
  download, so updating GridSim never wipes it. With no local file the config hash is unchanged.
- Cached game results are keyed on the config hash, the two teams' lineup overrides and the modification times of the
  downloaded data files, so a data refresh or a lineup change for one game recomputes only what it affects.
- Scheduled tasks run `pythonw.exe -m gridsim ...` (no console window); output goes to `logs/scheduled.log`. Every
  `scan` saves a price snapshot, so closing-line value builds up without a separate `snapshot-markets` task.
- Setup accepts any 64-bit (win-amd64) Python 3.11+; ARM64 and 32-bit Pythons are rejected because pyarrow/polars
  wheels for them are missing or incomplete.

## Data safety (data folder, backups, recovery)

- Irreplaceable data lives in one data folder outside the code folder, `<user folder>/GridSim Data` (env
  `GRIDSIM_DATA` overrides). The spec asked for the location to be set in config, but config.yaml lives in the code
  folder that updates replace — a fixed default outside it means a fresh install finds the data with no restore
  step. It is deliberately not on OneDrive: the ledger is rewritten every 30 minutes and live-syncing a file being
  written risks conflicts; finished backup ZIPs go to OneDrive instead (written as `.partial`, then renamed).
- Configs and lineup overrides are not committed to the repository (the user updates by ZIP, not git); they are in
  the data folder and in every backup.
- Automatic backups: after predict-week (Friday's locked-in predictions are the most irreplaceable moment, so not
  only after weekly/grade as the spec listed), grade, weekly, reconstruct, lineup edits (≤ 1/h), before applying
  tuned settings or a reset, and at most once a day from scans and from opening the GUI. `backup.keep` = 30 (late-season backups are ~40 MB each because of the price snapshots, so 30 is ~1.2 GB on OneDrive).
- Restore and "import an old folder" are the same merge: frozen predictions and snapshots are only added (never
  replaced), CSV records are unioned by key (ledger: whole row; graded: ts+ticker+side; scorecards: game_id, the later
  pre-kickoff prediction winning), alert state is only seeded, your current settings are never changed (the imported
  ones are kept beside them as `config.local.yaml.from-import`; with none of your own, they are used unless you
  pressed Reset to defaults after they were saved), differing text files are kept beside yours as `*.from-import`. So restoring can never lose newer data, and running it twice
  changes nothing. Example runs shipped with the code and the developer's early week-9 test predictions are never
  imported.
- Reconstructed predictions go to `predictions/<season>/wk<NN>/reconstructed/` with `frozen.provenance =
  reconstructed` and are graded into `scorecard_reconstructed.csv`; the live grader only looks at the week folder
  itself and at files created before kickoff, so they can never enter the live scorecard or the signal trust gate.
- Backfilled Kalshi prices come from Kalshi's public hourly candlesticks: the last candle ending at or before
  kickoff gives the closing bid/ask. They are real exchange history, so they count for closing-line value; the
  snapshot file is marked `backfilled`.
- Lost-data detection (third design, after two adversarial review rounds): every backup's manifest carries an
  inventory of what it holds — the names of frozen predictions, price snapshots and run files (things GridSim never
  deletes), and for the append-only record files the row count + newest time stamp (ledger, graded) or the graded
  game IDs (scorecards). "Data looks lost" = some backup holds an item the folder no longer has, whatever has been
  added since. Counting totals (the first two designs) was defeated by routine scans/lock-ins that re-grew the totals
  after a partial loss. Backups considered: this computer's, this folder's own / known folders' (whatever the
  computer name — PCs get renamed), and other computers' backups made before this folder existed (a new PC).
  Backups made before inventories existed fall back to comparing totals. The inventory is built from the bytes
  actually zipped (no race with a scan writing meanwhile). Pruning deletes only this folder's own oldest backups and
  never one holding something missing; "start fresh" sets aside the existing backups by name (time zones and clock
  changes can't break it) and leaves the program folder's old data where it is. Ledger / graded / scorecard writes
  and merges share a small lock file so a restore never drops rows a scan is appending.
- Code-folder migration takes each file once (`.legacy_imported.json`: size + mtime), so resets and deletions stick
  while files an older GridSim copy writes there later are still picked up. Alert state is taken only if none exists.
- Scorecard: one row per game; when a game was graded in two installs the later pre-kickoff prediction counts
  (merge and readers both apply it; grade() skips games already graded).
- Resources: tuning ran one ~2.6 GB worker per CPU thread, which on the user's PC (30 workers) pushed memory to 99%
  and into swapping. Workers are now capped so the whole PC stays at or below `resources.max_ram_fraction` (0.8) of
  RAM at the start of the job and `resources.free_cores` (2) cores stay free; tuning runs at below-normal priority.
  Measured worker memory is ~1.9 / 3.1 / 3.5 GB holding 1 / 3 / 4 seasons, so the tuning pool now pins each worker to
  one season (when workers >= seasons), budgeting 1.5 + 0.55 GB per season held — about twice as many workers fit.
  These sections are excluded from the config hash.

## Lock-in days and daily price checks

- Every pre-kickoff lock-in is graded into `predictions/scorecard_by_lockin.csv` (tagged with its US-Eastern weekday
  and hours before kickoff); the live record (`scorecard.csv`) still uses only the last pre-kickoff lock-in per game.
  Each day is shown next to the final lock-in on the same games, so a day isn't flattered by its game mix.
- Signals are also summarised by the weekday they were first seen (each signal once per day).
- The scheduled Kalshi price check runs every day (was Mon + Thu–Sun), so early-week prices are recorded for
  closing-line value (`scanner.schedule_note` says so since model revision 2, when the hash changed anyway).

## Trust gate counting and the position watch

- The trust gate counted graded ledger ROWS, but the ledger logs every signal again at every 30-minute price check
  and a game has ~25 spread lines: one contract could reach "50 graded signals" in two days. It now counts graded
  GAMES per market type (first sighting of each contract, averaged within a game). `trust_min_graded` stays 50.
- Position watch: user-entered positions only (no exchange account, no keys, no orders — the read-only rule stands;
  automatic trading was asked about and deliberately not built while the model trails the market). Alerts compare
  with the value at the last alert (not the previous check), so slow drifts are caught and nothing repeats. An
  injury alert already carries the re-simulated numbers, so no separate "GridSim's number" alert is sent with it.
  Positions stop being watched at kickoff (the pre-game sim says nothing about a game in play) and are settled once
  the schedule has the final score. Thresholds live in the `watch` config section (excluded from the config hash).
- The sim cache key now uses the CONTENT of the data files instead of their modification time, so the watch can
  re-download the injury report every 45 minutes without forcing every game to re-simulate when nothing changed.
- Kalshi events are fetched once per price check instead of once per game (3 requests instead of ~42).


## "Favorites under-rated" is mostly a measurement artifact (2026-11-10)

The check-up flagged margin error +6.69 in 'away favorite' games (2026 wk 6–10, n=25). Of that, the closing line
missed by +4.52 on the same games; the sim's own part (sim − market) is +2.17 ± 0.65. Grouping games by the
*market's* favorite conditions on a better-informed forecast, so any calibrated forecast that knows less than the
market (less spread out: sd 4.7–6.1 vs 5.7–6.4) shows a "favorite" bias there in every season (sim − market toward
the market favorite −1.3 to −1.9 pts, 2022–2025). The calibration test is the slope of the result, or far less noisy
of the closing line, on the sim's predicted margin: closing line vs sim 0.90 / 0.90 / 0.97 / 0.90 / 0.87
(2022 / 23 / 24 / 25 / 26 wk 3–10), result vs sim 0.58 / 0.87 / 1.12 / 1.12 / 1.10. Those closing-line slopes were
flattened by the per-game tilt noise fixed in the next section; without it they are 0.98–1.08 (calibrated to slightly
compressed). Diagnose now reports the closing line's error and the sim-vs-market part next to every margin and
total group, adds groups picked by the sim's own forecast, and replaces "sd(sim) < 0.75 sd(market)" with the slope test.
Margin rows of the market-picked groups (home/away favorite, spread buckets) stay in the table but are kept out of the
"top 3": their paired sim-vs-market SE is small, so over a full season they would rank first every time although
the gap is expected of a calibrated, less-informed forecast.

Decomposition (offline, 2020–2026): the sim's predicted margin = 0.87 × EPA strength index (Σ shrunk off+def
effects × plays) + a 2.1-pt-sd remainder. The market weights the index part 1.08 and the remainder ~0, so the strength
signal is ~8% under-scaled while ~2 pts of non-strength variation (not w_off, k_outcome, kicking/pace/play-call
offsets, rest/travel or weather: all tested) pads the spread. `matchup_strength` 1.1 was A/B-tested (2022–2025,
300 sims, seed 2024): log loss −0.006 / −0.001 / +0.000 / −0.003, CRPS margin +0.02 / −0.04 / −0.04 / −0.03, all
within 1–1.3 paired SE, favorite bias −0.3 to −0.4 pts, but the closing-line slope falls to 0.83–0.87 (more over-dispersed).
Not adopted: the default stays 1.0 and the tuner keeps owning it. w_off and k_outcome change only play shapes,
not the spread of margins (the additive correction re-targets the mean), so they are not compression levers.

## Matchup tilt measured with 16 draws per reference situation (2026-11-10)

The EPA tilt (`matchup_lambda`) is measured once per game, offense and play type from ONE draw per reference
situation (1,500), and the result is shared by every sim of the game. Its sampling error is therefore a per-game
error that more sims never average out: about 1.8 pts sd on the predicted margin and ~1 pt on the total. Seed-to-seed
sd of a game's predicted margin at 300 sims: 1.95 pts → 0.88 with 16 draws (pure sim noise is 0.76), so 16 draws cut
the per-game tilt error from 1.8 to about 0.45 pts (1.3 points of win chance); they do not remove it. This is the
"remainder" that carried no weight with the market or results and made the sim look less compressed than it is.
`sim.tilt_ref_draws: 16` (seed 7777, 300 sims, weeks 3–18, 2023–2025 + 2026 wk 3–10, n=824): squared distance to the
closing margin −3.6 ± 0.5 pt², closing total −1.4 ± 0.4; CRPS margin −0.077 ± 0.043, CRPS total −0.072 ± 0.032, log loss
−0.001 ± 0.005, total 80% coverage +1.5 pts. Closing line vs sim margin slope moves from 0.88–0.91 to 0.96–1.08.
Runtime +10–25% at 300 sims. It is a numerical-accuracy setting, not tuned.

16 is the minimum. `simulate()` uses `max(16, n_sims // 32)` draws (62 at 2,000 sims, 250 at 8,000), so the
leftover tilt error shrinks together with the simulation noise instead of becoming the floor: measured at 2,000
sims, the real seed-to-seed spread of a win chance was 1.6–1.7× the printed ± with 16 draws and 1.1× with 64
(mean win chance unchanged at 16 / 64 / 256 draws; +12% runtime). Without this the scanner's re-sim with 4× the
sims shrank the printed ± while the real error stayed put. Backtests and tuning (300 sims) keep 16.

## Total interval coverage (check-up 2026-11-10: "80% total intervals cover 72%")

Not a variance problem. Backtests (300 sims, seed 2024, weeks 3-18; 2026 weeks 1-10): 80% total coverage 0.775 / 0.808
/ 0.783 / 0.779 (2023 / 24 / 25 / 26), each within 1 SE of 0.80 (SE 0.026 at 240 games, 0.053 at the check-up's ~50).
Mean sim sd of the total 12.4-13.0 equals the closing market's residual sd (12.7-13.3); team-points coverage is 0.80 in
every season. The misses are lopsided toward actual totals *below* the 10th percentile (2025 12.5% vs 9.2% above,
2026 14% vs 8%) because the sim total runs high (+1.0 / +0.3 / +1.0 / +1.7; ypc +6% / +1% / +4% / +7%). With the sim's
own spread re-centred on the market total, coverage is 0.80-0.82 in every full season. A per-game common EPA shock
(`sim.day_shock_game`, prototyped) brought coverage to 0.86 / 0.83 in 2024 / 2025 but did not improve CRPS total
(-0.01 / +0.09) and added +0.7 pts of total bias; ideal post-hoc widening (normal noise added to the samples) changes
CRPS total by at most ±0.03. Diagnose now flags coverage only beyond 2 binomial SE and says which tail the misses fall in.


## Model revision 2 (2026-11-10): what shipped, and how it was checked

Four changes to what the sim predicts, shipped together as `MODEL_REV = 2` (part of the config hash, so the Scorecard
does not pool them with earlier predictions and older cached sims are not reused):
1. **Goal-line / red-zone team pools** (field zone 0 / 1 / 2 instead of one red-zone cell with an all-field fallback).
2. **Matchup tilt with a quarter of the per-game noise at backtest sim counts, less at higher ones**
   (`sim.tilt_ref_draws: 16` as the minimum, `max(16, n_sims // 32)` draws: more than 16 from 544 sims).
3. **Kickoff rules for seasons before the first listed era** use that era (2022 and earlier were getting the 2026
   touchback spot: +3.9 points of total bias in 2022 backtests, which is a tuning season).
4. **Same seed, same sim**: the player model iterated an unordered `group_by`, so target/carry shares came out in a
   different order each run and the same request with the same seed moved the home win chance by up to 12 points
   (on top of 2.). Shares are now sorted. HOU @ CLE, 2000 sims, seed 42: two processes × two runs give the same value four times
   (0.417 with 16 tilt draws; 0.398 with the 62 draws a 2,000-sim run uses now, weather off).

Combined A/B against the previous code (same games, seed 777, 300 sims, weeks 3–18; 2026 = weeks 3–10):

| | 2022 | 2023 | 2024 | 2025 | 2026 | pooled 2023–26 (paired) |
|---|---|---|---|---|---|---|
| RMSE sim − closing margin | 3.80 → 3.21 | 3.34 → 2.80 | 3.58 → 3.12 | 3.60 → 2.94 | 3.56 → 3.04 | sq. distance −3.57 ± 0.48 |
| RMSE sim − closing total | 4.86 → 2.87 | 3.25 → 3.13 | 3.48 → 2.90 | 3.69 → 3.06 | 4.04 → 3.30 | sq. distance −3.24 ± 0.38 |
| total bias (sim − actual) | +3.88 → +0.96 | +0.97 → +0.65 | +0.22 → −0.47 | +0.94 → +0.36 | +1.18 → −0.12 | |
| log loss | 0.6386 → 0.6386 | 0.6475 → 0.6461 | 0.6344 → 0.6232 | 0.6236 → 0.6204 | 0.6381 → 0.6237 | −0.0064 ± 0.0048 |
| CRPS margin | 6.562 → 6.606 | 7.616 → 7.690 | 7.540 → 7.419 | 7.360 → 7.236 | 6.650 → 6.488 | −0.070 ± 0.044 |
| CRPS total | 7.954 → 7.488 | 7.726 → 7.622 | 7.173 → 7.219 | 7.450 → 7.513 | 7.514 → 7.463 | −0.005 ± 0.036 |
| closing line ~ sim margin slope | 0.91 → 1.00 | 0.94 → 1.03 | 0.92 → 1.06 | 0.92 → 1.00 | 0.82 → 0.97 | |

The distance to the closing line is the low-noise measure and it improves by 7 SE; accuracy against results is
unchanged within noise (two 300-sim runs of one season differ by about 0.01 in log loss on luck). An independent
replication with another seed (31337, 2024 + 2025) reproduced the closing-line distance (margin −2.9 ± 0.65 pt²,
total −3.9 ± 0.49), the total bias and the slopes, and gave log loss +0.003 ± 0.006 where seed 777 gave −0.007 ± 0.006. The goal-line fix alone
(same seed) gave log loss −0.012 ± 0.005; adding the tilt fix to it changed log loss by +0.006 ± 0.005 and the
squared distance to the closing margin by −3.1 ± 0.5. Removing noise that is independent of the result cannot hurt
in expectation, so the +0.006 is read as luck, but it is not evidence of a gain on results either. What it does
change for certain: every win chance used to carry about 5 points of error that no number of sims removed, and
most "edges" against Kalshi prices of that size were this noise.
After the fix the result ~ sim margin slope is above 1 in 2024–2026 (1.38 / 1.19 / 1.28): predicted margins are, if
anything, too timid. That is `matchup_strength` / `k_team_epa` territory and stays with the tuner (1.1 by hand gave
mixed held-out results).

Still open: designed-run yards per carry run +3–6% high in 2023 / 2025 / 2026 (now reported separately as
`ypc_designed`, with `scramble_rate`); thin starter-QB red-zone cells shrink toward the backup-QB pool, not the league
pool; total 80% coverage is fine (0.79–0.83), its misses come from the centre, not the width; red-zone TD% −5% in
2024 and field-goal attempts +3–5% (see the back-off chain note).

## Tuning: a gain must exceed its margin of error; old results are not offered

`recommended` was `validation gain > 0`. At 300 sims the validation objective moves by about 0.01 between two runs of
the same config, more than a typical tuning gain, so a coin-flip could promote a config. The gain is now compared
with its paired per-game standard error on the held-out season (`paired_gain_se`) and must exceed it. A tuning result
whose `summary.json` carries a different `model_rev` (or none) is "stale": the page explains it and `apply_tuned`
refuses it — its settings compensate for the 2022 kickoff bias, the tilt noise and the goal-line bias.

The same reasoning applies to an old-model tuning that was already promoted: its values sit in config.local.yaml and
an update does not touch that file. `stale_tuned_in_use` finds them by value (every `best_params` value of an
old-`model_rev` run equals the value in use) and the Weekly page says so and offers one button that puts exactly
those keys back to the shipped values (`drop_stale_tuned`; other settings stay, backup first).

Promoting writes only the tuned parameters on top of the settings in use now (it used to write the whole config as
it was when the tune started, undoing every setting changed in the many hours since). "Applied" means the tuned
values are the ones in use, not that the whole config hash matches, so a later unrelated settings change does not
bring the offer back. Only the newest run can be offered or promoted: an older run's `config.tuned.yaml` is never
promoted on the strength of a newer, not-recommended run. A tune started before an update and still running is
flagged on the page (`model_rev` in `gui_tune.pid`).

## Position watch: review round (2026-11-10)

An independent review (logic, end-to-end in a browser, Windows/ops; every finding re-verified) found and this fixes:
- sim alerts on noise (see 4. above); now also require the move to exceed `sim_move` + the two sims' combined 95%
  margin of error, and a scan with its own sim count is not handed to the watch. The default sim count spelled out
  is the same cache key as none.
- nflreadpy keeps downloads in memory for 24 h per process: in an app left open, a forced refresh wrote the morning's
  injury report over a newer file and raised a reversed alert. Its cache is switched off (`data.nfl_client`); data
  files are written to `.partial` and swapped in, and left untouched when the content is identical.
- a tied moneyline settles at 50¢ (Kalshi's rule), for positions and for graded signals.
- practice-squad / cut / reserve bookkeeping was pushed as "lineup news" (85% of team-weeks have some): only QB
  changes, injury-report changes and players the sim had in its plan are reported, in words instead of roster codes.
- kickoff time comes from the current schedule (week 18 is all placeholders until flexed), not the time stored with
  the position.
- an app-initiated scan no longer runs the watch (its alert was logged but never pushed, and the reference moved).
- the 45-minute injury-refresh stamp was overwritten by the watch's own state write (three downloads every run); it
  has its own file. An alert is marked reported only after it was logged or pushed.
- "Add a position": the price and contract boxes kept values from the previous contract / game (shared widget keys).
- toast text goes through environment variables (PowerShell expanded `$2` and did not decode `\uXXXX`); ntfy is
  published as JSON so titles keep "¢" and "—".
- Kalshi unreachable: reported on the page and in the log, last numbers kept. The 10-minute task returns before the
  data check when no position is open; the lost-data check streams the ledger instead of loading it (0.8 GB at 140 MB).
- a removed position stays removed after a restore (`removed` ids in positions.json).


## Second review round (2026-11-10): what it found in the whole bundle

Model code, upgrade path, end-to-end in a browser and an independent replication (every finding re-verified):
- **Grading a week of signals took hours.** Every ledger row re-read every saved price snapshot; with a price check
  every 30 minutes that is ~25,000 rows × hundreds of 300 KB files (measured 0.55 s per row at 224 files). The
  snapshots are now read once per grading run into `{(game, ticker): [(time, mid)]}` and only the files of the weeks
  being graded are opened: 160 rows × 224 files 88 s → under 1 s, same closing prices.
- **The price check re-simulated borderline games at 4× the sims on every run** (a CPU-minute and 1.2 GB every
  30 minutes). The bigger sim is cached like any other and reused while the data is unchanged and it is younger than
  `scanner.max_sim_age_hours`. The cache key also treats the default seed spelled out as the default, so the app
  finds the sims the scheduled check made.
- **Position watch.** A number made with another model or other settings (after an update, a promoted tuning or a
  settings change) is not "the latest data": the alert says the settings or model changed, and the new number
  becomes the reference either way (`ref_hash`). A player on a reserve list who shows up on the injury report (the
  return window; about five a week league-wide) is "now on the injury report (was off the active roster at the last
  check)", not "back on the active roster", and roster statuses are stated as statuses ("is on a reserve list"), not
  as moves. A "could not be read" report from a full check survives the 10-minute task for games that task skips and
  is shown only for games still held. "Check now" says so when a scheduled check is running or when the alerts could
  not be saved (alerts.csv open in Excel) instead of "nothing new". Alert text is shown as plain text (two "$" in one
  alert were rendered as a formula). When Kalshi answers but nobody bids for your side, the selling price is blank,
  not the last one seen. The state files are written with the same short retry as the data files. A lineup snapshot
  saved by the first watch version (no roster flags) is compared for the QB only.
- **Check-up.** A residual group is listed under "most likely wrong" only when the sim's own part (after the closing
  line's miss on the same games) is beyond 2 SE. Components are scored on the rows that have them, so old and new
  backtests can be mixed.
- **Scorecard.** Config versions are listed in the order they were first used.
- **Update steps.** Scheduled jobs are not changed by an update; GETTING_STARTED now says to run Schedule GridSim
  again after one.
Not changed: the trust table still counts graded signals of earlier model versions (few so far; they age out of
relevance as new ones are graded).


## Third review round (2026-11-10): check of the second round's fixes

Four lenses (watch, tuning, grading/scan, tilt), each finding re-verified. Confirmed: 300-sim results are
bit-identical to before the tilt scaling (16 draws up to 543 sims), the run-to-run spread at 2,000 sims is 1.15× the
printed ± (was 1.57×), grading old vs new gives byte-identical graded files, the re-sim reuse and the watch fixes do
what the section above says. Fixed from it:
- **Tuning by value vs the Settings page.** Four tuned settings ship as whole numbers (`k_outcome`, `k_team_epa`,
  `k_team_4th`, `k_kicker`); the Settings form showed a tuned 63.67 as 63 and wrote it back as a "change" on every
  save, so the by-value checks stopped recognising a tuning the first time anything was saved there. The form now
  shows such a value as it is and leaves it alone, and `_in_use` accepts the whole-number form already written to
  existing settings files. A tuned key the shipped config no longer has is handled (reset = removed; promote refuses).
- `gridsim tune --train … --apply` promotes on top of the settings as they are when the run ends.
- A finished tune whose process number Windows has handed to another program is no longer shown as running (the log's
  last line and the program name are checked; the pid file is removed once the run is definitely over — a process
  check that gives no answer changes nothing).
- **Watch wording.** Your own lineup change on the Game page (out, force in, starting QB) is reported as that, at
  normal priority, not as injury news. Lineup news in the same check as a settings/model change says that the difference is not only the news. The
  sim alert after such a change says "settings or model changed … the difference may come from that" (any setting
  outside backups / PC resources / the watch gives a new code, also ones the sim does not read).
- **Check-up.** The 2-SE own-part rule now also covers total-error groups (was margin groups only).
- **Price check.** The questionable-QB variants (QB out / QB in) are cached like the bigger sim.
- Scorecard caption and two stale numbers in this file corrected.
Not changed: opening `/positions` directly in a browser tab before the Home page has loaded once after a restart
shows an unstyled page until Home is opened (Streamlit serves `app/pages` on its own; moving the folder would leave
the old one behind on an update-in-place install). A settings change the sim does not read still resets the watch's
reference number.



## Kalshi board per game, price filter, parlays across games, menu (2026-11-12)

Asked for: signals for the game being looked at, a way to focus on contracts under 50¢, parlays across games with an
"auto" list from safer to long shot, and a less scattered app.

- **Board, not signals.** `markets.both_sides` lists BOTH sides of every contract (`edges` keeps only the better
  one, so the cheap side of a contract was invisible unless it was the better edge), each with the market's chance,
  the sim's and the adjusted one (next section). `scanner.game_board` rates each side by the ADJUSTED edge with the
  price check's own rules (`_checks`, factored out of `evaluate` with identical output): *signal* (passes all),
  *unproven* (all but the track-record rule), *catch* (fails a liquidity / margin-of-error / freshness rule; said in
  a few words), *small*, *none* — and *lean* where only the sim alone sees `scanner.min_edge` or more. The
  questionable-QB test is not run there (two more sims); the scheduled check still does it.
- **Where the prices come from.** Game page: Kalshi read live (kept 2 minutes), against the page's own sim. This
  Week, Signals, Home and Auto parlay: the last saved price snapshot (every price check writes one) against the cached
  standard-settings sims, the 4× sim when the check made one (`scanner.week_board`) — no network and no simulation
  on those pages. So they are as fresh as the last check and say when that was.
- **Under 50¢.** One choice (`display.price_filter`: all / under50 / over50, by cost = price + fee) shared by
  every page that lists contracts, written to `config.local.yaml` so it is remembered. `display` is excluded from the
  config hash. With "under 50¢" chosen the pages add the break-even arithmetic and GridSim's own graded record under
  50¢ (`scanner.record_by_price`: won % against needed %, CLV). No advice.
- **Parlays across games** (`gridsim/parlay.py`). Legs from different games are treated as independent (product);
  same-game legs stay with `combos` (counted from the sims). Auto parlay: per game the best one or two sides costing
  under 50¢ and at 50¢+ that are an edge or a lean with no liquidity / margin-of-error / freshness catch (one line
  per market type and side: a game's many spread lines are one idea; "X wins" and "Y does not win" are one too),
  every combination of 2–4 games, grouped by the adjusted chance (≥ 35% / 12–35% / < 12%), ranked by adjusted value
  per $1, a leg at most twice per group. The cost is the product of the legs' costs (buy each at the ask, roll the
  stake); Kalshi's own combination price is not read and can differ — the page says so.
- **Menu.** Groups follow the order of use: This week (This Week, Game, Signals, My positions), Game tools (Parlays,
  Player props, What-if & Live), Track record, Upkeep. Home shows the state of the week and four numbered steps. Page
  files and names are unchanged except "Parlay builder" → "Parlays".
- **Phone access.** `Allow phone access.bat` adds a Private-profile firewall rule for TCP 8501 (self-elevating) and
  offers to set the current network to Private. Public tunnels are advised against (no login).
From the review: the week board's cache key carries the blend weight and the parlay cache the board itself (a
re-simulated game or a changed weight shows at once); leans whose price can really be had sort before thin ones; a
4¢ gap passes the 4¢ rule whatever the prices (whole cents); a half-written newest snapshot falls back to the one
before, and snapshots are written under a temporary name; a leg = an idea (a team, or over / under, of a game), so
"X wins", "Y does not win" and "X wins or loses by 2 or fewer" are one; parlays whose games overlap are marked (the
cost is a yardstick there, not a way to buy); Build-your-own no longer says when a parlay is "worth buying"; the
alert list is described as going by GridSim's own number (the lean).
**Tables.** The 1180 px page cap is gone and every table is a wrapping HTML table (`common.table`): text wraps, numbers
do not, the least important columns drop out below about 1500 / 1150 px, and under 900 px each row becomes a card.
Measured with a script on every page and tab at 1024–2560 px: no sideways scrolling (`st.dataframe` is not used any more;
a test keeps it that way).
Known limits: the board on This Week / Signals does not include the questionable-QB test; the ledger still records
only the best side of a contract (grading is unchanged); `signals/ledger.csv` grows by every signal at every
30-minute check and is read whole by the Signals page and by grading.


## Market blend: measured weight 0 (2026-11-12)

Asked: "if we know of a bias we should really adjust for it" (the pages only warned that GridSim sees long-shot
bargains more often than there are). The adjustment that follows from the evidence is a blend with the market's own
number: adjusted = market + w × (sim − market). w was measured on model revision 2 backtests, 2022–2025, weeks 3–18,
300 sims, seed 31337, pre-game data only, against the closing line (959 games), by regressing the result on the
market's number and on the sim's deviation from it:

| | 2022 | 2023 | 2024 | 2025 | all |
|---|---|---|---|---|---|
| margin: w | −0.26 ± 0.27 | −0.04 ± 0.38 | −0.67 ± 0.33 | +0.20 ± 0.31 | **−0.18 ± 0.16** |
| total: w | +0.01 ± 0.53 | −0.48 ± 0.49 | −0.32 ± 0.46 | +0.20 ± 0.50 | **−0.05 ± 0.23** |
| home win (probability): w | −0.50 ± 0.38 | −0.26 ± 0.46 | −0.94 ± 0.42 | +0.50 ± 0.40 | **−0.28 ± 0.20** |
| Brier: market / half-half / sim | .2065 / .2136 / .2255 | .2175 / .2201 / .2262 | .1933 / .2036 / .2180 | .2151 / .2132 / .2162 | .2081 / .2126 / .2215 |

The sim's disagreement with the closing line carries no measurable information (and backtest sim noise, ~0.8 pts of
margin against a 3.0-pt sd of the disagreement, cannot hide a weight of the size that would matter). So
`market_blend.weight` ships as 0, floored at 0: the adjusted chance is the market's mid, the adjusted edge is minus
the trading cost, and the sim's own number is shown as a "lean" (`markets.both_sides`, `scanner.game_board` rating
"lean"). Auto parlays are built from tradeable leans, grouped by the adjusted chance and ranked by adjusted value
(i.e. cheapest to trade first), with the sim's own numbers alongside.
Limits of the measurement: it is against sportsbook closing lines, not Kalshi prices early in the week (Kalshi on a
Tuesday may be less sharp, but the sim also knows less then); the direct test is the graded Kalshi record (CLV), which
keeps building because the price check and its ledger still use the raw sim edge — deliberately, so that there is
something to measure. The section is excluded from the config hash (no simulation or locked-in prediction changes).
The alert rules (`scanner.evaluate`) are unchanged: they are gated by the Kalshi record itself.
What tuning is and is not: `tune` fits the sim's own parameters to results; it never sees a market price, so it
cannot supply what the market knows.


## Autopilot and app window (2026-11-12)

Asked: "when I fire up the program it does all the things it needs to do … just done", and a window of its own
instead of a browser tab.

- `gridsim/autopilot.py`: `due()` lists what is due (no network): data older than `data.refresh_hours`; finished
  games with a locked-in prediction and no grade, or Kalshi signals of finished games not graded since; a lock-in
  when a coming game of the week has none, and once more after the week's Friday 19:00 ET (the NFL week runs Tuesday
  to Monday); a price check when the last snapshot is older than 45 minutes (the scheduled check runs every 30) and
  games are still to come; finished games that are not in the replay table yet (step "learn", before the lock-in; see *Learning from the grades*); the check-up when the last week with results is complete and has no report. `run()` does
  the steps in that order, each re-checked when its turn comes, a failing step does not stop the others; one run at
  a time (pid file; a run older than 3 h or whose process is gone does not count). The app calls `start_if_due()`
  on every load (it looks at most every 10 minutes per app process) and starts `gridsim autopilot` detached, at low
  priority, without a window; a line at the top of every page shows the current step (a fragment that polls
  `status()`), and the app reruns once when the run ends. Home says what was done. The scheduled tasks stay as they
  are (they cover the hours the app is closed, and phone alerts).
- Review of this section's first version (five lenses, every finding re-verified; no critical or high): a step
  that ran but did not get its job done (no internet, Kalshi down) is a failed step with a plain reason, not "done"
  (`StepFailed`; the same due-check is asked again after the step); the lock-in after the Friday cut downloads the
  injury report first and is not made as "the final one" when that fails; the check-up goes by the last COMPLETE
  regular-season week (so weekend-only use gets it, and the play-offs do not leave it due forever); this season's
  plays are not expected before its first game; a lock-in whose files are appearing right now (a scheduled task) is
  left alone; a run counts as running from the moment the app starts it (pid reserved by the parent); Home does not
  say "up to date" while a run is going on; only pages that just show things are redrawn when a run ends.
- A GridSim that is left running must not need a click: `ensure_ticker()` starts one daemon thread per app process
  (the first page load starts it) that calls `start_if_due()` every 5 minutes, so whatever becomes due — the Friday
  lock-in, a price check, grading after the games — starts by itself, also with the window closed. An open page
  notices within 30 seconds (the status fragment) and refreshes when the run ends.
- Tuning is not part of it: on the evidence so far (two full runs, old and new model: not recommended) it is optional,
  and the Weekly routine page says so.
- `gridsim/appwindow.py` + `Start GridSim.bat`: the server starts headless and a helper opens
  `msedge --app=http://localhost:8501` (Chrome if no Edge; the default browser if neither or on any error) once the
  port answers. The black window still runs the server; closing it stops GridSim. A real single-file program
  (no console, own installer, self-update) is a separate piece of work.

## GridSim as one installed Windows program (2026-11-12)

Nothing in this section has run on Windows yet; the GitHub Actions run (`packaging/ci/smoke.ps1`) is the test bench.
The decisions, and where the build differs from the written plan:

- **Private Python** (`packaging/ci/build.ps1`): python-build-standalone CPython 3.13, pinned by tag and SHA-256.
  `python313._pth` lists `Lib`, `DLLs`, `Lib\site-packages`, `..\program` and has NO `import site` line: with that
  line another Python 3.13's per-user site-packages would be importable. So `.pth` files are not read (the build
  stops if a library ships one) and `exit()` / `quit()` do not exist. Libraries are installed with
  `pip --no-compile` and compiled with `compileall -f --invalidation-mode checked-hash`; without `-f` pip's
  time-based `.pyc` files would stay and be rewritten on the user's PC. `proxy_tools` (needed by pywebview) exists
  only as a source package, so it is the one exception to "wheels only".
- **What ships** is decided by `packaging/export-ignore.gitattributes`, applied through `.git/info/attributes` for
  one `git archive` call. The rules are not in `.gitattributes`: GitHub's "Download ZIP" honours them and would lose
  the `.bat` files of the folder install.
- **Installer** (`packaging/gridsim.iss`): per user, no questions, no AppMutex, no Restart Manager. Before any file
  is replaced it pauses the four scheduled jobs and ends every process under `<root>\python`
  (`stop-gridsim.ps1`). "Still running" is exit code 3 (1 is what PowerShell returns when it cannot run a script at
  all, and must not stop an install); when the install stops there, the jobs are switched back on.
- **Launcher** (`gridsim/desktop.py`): pywebview on WebView2, then an Edge / Chrome app window, then the default
  browser with a "Click OK to stop" box. Differences from the plan: the window is sized to the screen; F5, Ctrl+F,
  Ctrl+P and the right-click menu work (pywebview's debug switch with its developer-tools window off; F12 opens
  the developer tools); WebView2 is only used when its runtime (version 86 or later) and .NET Framework 4.6.2 are
  found, because pywebview would otherwise fall back to Internet Explorer's engine without saying so; a window
  that has not loaded the page within 60 s is replaced by the next kind; a note file (`webview.starting`) makes
  the start after a crash-while-opening use the Edge window once; a second double-click brings the window
  forward, or opens the browser when no window can be found 90 s after the start; the server is in a
  kill-on-close job object that the tune and the autopilot leave (`CREATE_BREAKAWAY_FROM_JOB`).
- **Background jobs** (`gridsim/schedule.py`): task XML through `schtasks /Create /XML`, the same four names as
  `Schedule GridSim.bat`. Differences from the plan: `<Command>` is written in quotes; a refused file is tried again
  without `<UserId>` and then as UTF-8; the Tuesday and Friday jobs are registered with their NEXT turn as the start
  (a start in the past could run them right after every "turn on" and every update); `repoint()` does nothing in a
  source folder, also re-creates a task whose arguments changed, and switches a task back on that was disabled by
  hand (the task cannot tell that from the installer's pause). Calls are logged to `schedule.log` and the registered
  XML is kept under `tasks\` in the state folder; the old GridSim folder goes to `old_install.txt`, which
  *Settings → Your data* offers as the folder to bring data in from.
- **Commands about the program itself** (`gridsim schedule`, `gridsim update`) skip the data-folder start-up check
  and, without a console, write to `program.log` in the state folder: the installer and the uninstaller run them and
  must never create or touch the data folder.
- **Updates** (`gridsim/update.py`): GitHub is asked at most every 12 hours (1 hour after a failure); a 404 means
  "no release yet"; the download follows redirects only to github.com and `*.githubusercontent.com` and must match
  the listed size and SHA-256; an install request older than 15 minutes is dropped and the launcher clears it
  before it starts the installer, so a failed update cannot loop. The checksum proves the file is the one GitHub
  holds, not who published it: the installer is unsigned, so whoever can publish a release in the repository
  decides what "Update now" installs. A second release on one day needs a fourth number (`2026.11.12.1`).
- **State folder** (`%LOCALAPPDATA%\GridSim`, `GRIDSIM_STATE` in tests): `desktop.json`, `desktop.log`,
  `server.log`, `schedule.log`, `program.log`, `tasks\`, `update\`, `webview\`, `browser-profile\`. The
  uninstaller leaves it, and the data folder, in place.

## Learning from the grades (2026-12-17)

**Question from the user:** "Are we doing anything with the grades we are giving ourselves? It seems like we aren't
adjusting at all and we are getting worse as the days go along." The answer was no: the Scorecard and the check-up
were reports, the Kalshi record only gated signals, and the tuner fits past seasons and had found nothing. Replays
(1,000 sims, every week, 2022–2026, 1,295 games) showed no slide within a season (raw Brier by phase 0.236 in weeks
1–6, 0.216, 0.214, 0.211, 0.204 in weeks 16–18; the gap to the closing line does not widen either), but two things
the model leaves on the table:

1. **Its miss on a team persists.** Regressing a game's miss (result − predicted margin) on the difference of the two
   teams' shrunk average misses in earlier weeks of the same season gives 0.44 ± 0.11 (weeks 4+, k = 4). The closing
   line already contains about half of it (market − sim on the same feature: 0.21 ± 0.02). Early in the season the
   feature is noise (weeks 1–5 it hurts); once both teams have six graded games it helps.
2. **Totals are squeezed toward the mean**: closing total on predicted total 1.19 ± 0.03 (1.18 / 1.18 / 1.28 in
   2024–26), result on predicted total 1.25 ± 0.17; sd of predicted totals 2.8 vs 4.3 for the market. Margins are
   not squeezed against the line (closing spread on predicted margin 1.03 ± 0.02).

**What was built** (`gridsim/learn.py`, config section `learn`):

- A replay table per season (`out/learn/replay_<season>_<raw hash>_<sims>.csv`, rebuilt whenever needed): every
  finished regular-season game simulated walk-forward with the uncorrected model (`learn.raw_config`, 400 sims), with
  its result. `raw hash` is the config hash without the `learn` section and without the sections a replay never
  reads (scanner, notify, markets, tune, backtest, players, availability), so changing how the grades are used, or
  an alert setting, keeps the replay and changing the model does not.
- For a game in week w: `d_margin = strength × (F_home − F_away)`, `F = Σ misses in weeks < w / (n + k)`, zero until
  `n ≥ min_games`; `d_total = (total_stretch − 1) × (raw predicted total − mean raw predicted total of the season so
  far)` once 30 games are in. Defaults 0.5, k 4, 6 games, stretch 1.2, both capped at 6 points.
- Applied **after** the simulation by exponential tilting of the simulated games on the two scores (weights
  exp(a·margin + b·total), solved so the mean margin and total move by exactly the two shifts) and systematic
  resampling along the games ordered by margin. Every kept game is a simulated game, so key numbers, box scores,
  player lines and same-game combinations stay consistent; about 90% of the games are kept at typical shifts. The
  alternative (feeding the shift in as an EPA edge) needs a points-to-EPA conversion and cannot hit a total target.
- Hooks: `api.run_game` (not for a game under way; the cache key carries a fingerprint of the replay table),
  `backtest.run_backtest` (replays the earlier weeks first when needed, so check-ups and backtests show the model as
  it is used), `season.py`, `live.predict_week` (a lock-in first learns from every finished week), the autopilot
  (step "Learning from the finished games" between grading and lock-in). The tuner runs on the uncorrected model.
- `MODEL_REV` stays 2: the simulation itself is unchanged. The config hash changes (new section), so the Scorecard
  lists predictions made with learning on their own line.

**Measured with the real machinery** (same seeds with and without, so the comparison is paired game by game; each
game corrected only from earlier weeks; 1,000 sims):

| | games | log loss | Brier | CRPS margin | CRPS total |
|---|---|---|---|---|---|
| all | 1,295 | 0.6319 → 0.6240 (−0.0078 ± 0.0025) | 0.2202 → 0.2169 (−0.0033 ± 0.0011) | −0.056 ± 0.027 | −0.011 ± 0.009 |
| margin moved | 828 | −0.0123 ± 0.0040 | 0.2115 → 0.2064 (market 0.1999) | −0.088 ± 0.042 | |
| weeks 7–10 | 286 | −0.002 ± 0.008 | −0.002 ± 0.003 | | |
| weeks 11–14 | 289 | −0.023 ± 0.006 | −0.010 ± 0.003 | −0.127 ± 0.072 | |
| weeks 15–18 | 255 | −0.011 ± 0.007 | −0.004 ± 0.003 | −0.136 ± 0.073 | |

The total part alone, with the rule as shipped (no level term): mean absolute error −0.02 ± 0.016 on the 1,135
games it touches (2022–26: −0.07, −0.01, 0.00, −0.02, −0.01), not distinguishable from zero. (A first fit that showed
−0.07 ± 0.03 also re-set the level of the totals from other seasons; that part is not built.) It is kept because the
squeeze itself is measured beyond doubt against the closing total and every season points the same way, and it is
described in the app as a fixed correction, not as something learned from the season's results.

By season (log loss): 2022 −0.009, 2023 +0.001, 2024 −0.017, 2025 −0.005, 2026 (weeks 1–14) −0.010. Market Brier
on all games 0.2097, so about a third of the gap closes (a bit under half on the games that are moved). Mean absolute
margin error 9.81 → 9.76 (market 9.48), total 10.53 → 10.51: next to nothing. The shift is the right size: result −
raw prediction on the shift has slope 0.92 ± 0.19, and in the largest bucket (3.5–6 points, n = 103, mean 4.4) the
result moved 4.4 ± 1.2 that way. 80% coverage unchanged (margin 0.82 → 0.83, total 0.80).

**What it does not do.** The sim's disagreement with the closing spread still carries no weight after the correction
(blend weight −0.15 ± 0.12 before, +0.01 ± 0.12 after): `market_blend.weight` stays 0, leans stay leans. `min_games`
6 was picked on four of these five seasons (2022 was added afterwards and agrees), so the table is not a clean
out-of-sample test of that one choice; the strength (0.5 against a leave-one-season-out fit of 0.46–0.49) and k were
not searched. A team that changes quarterback keeps its correction, although part of the miss belonged to the old
one. The Scorecard's first weeks with the new config hash will be few games: judge it over the rest of the season.


## Kalshi against the sportsbooks (2026-12-17)

**Question from the user:** would it help to compare Kalshi's prices with what the sportsbooks say? **Answer:** it does
two things, and only the first is proven. It gives a second, independent price for every Kalshi contract, built from
about ten sportsbooks, so a Kalshi price that is out of line stands out. Whether buying those out-of-line contracts
makes money is not proven: the feature records every gap and grades it, and that record is the only thing that can
answer it. After roughly four weeks it can say whether Kalshi's price tends to move toward the sportsbooks' number;
profit and loss needs a season or more.

**Where the lines come from** (`gridsim/books.py`). One call to The Odds API returns the whole NFL slate: who-wins,
spread and total for an explicit list of ten books (`books.bookmakers`: draftkings, fanduel, betmgm, betrivers,
bovada, betonlineag, lowvig, betus, mybookieag, pinnacle). The explicit list keeps exchanges (Kalshi itself,
Polymarket) out of the consensus, and ten books are charged as one region: 3 credits a look. That charge is from the
documentation only, so the planner uses the cost the API reports (`x-requests-last`). The key goes in the
`x-api-key` header and is stored nowhere but the data folder's `.env`. The old code asked the API on every fresh
simulation of an upcoming game and never used the answer; that call is gone (`api.run_game`,
`markets.sportsbook_odds`).

**Budget arithmetic.** The free plan is 500 credits a month. A look is due when a mark before a kickoff window has
passed since the last good look (kickoffs within 30 minutes share a window); one look satisfies every passed mark.

| Plan level | Marks before each kickoff window | Daily look | Typical week (5 windows) |
|---|---|---|---|
| full | 24 h, 6 h, 2 h, 45 min | yes | about 23 looks, 69 credits |
| lean | 6 h, 45 min | yes | about 14 looks, 42 credits |
| closing | 45 min | no | about 5 looks, 15 credits |
| paused | none | no | 0 |

A heavy December week (seven windows) is about 31 looks, 93 credits. The level is the richest one whose exact need
(marks left before the 1st, from the schedule file, times the observed cost) fits the credits left minus
`books.reserve_credits` (30), so a month with five game weeks steps down by itself instead of running dry. The
45-minute mark is hit by the half-hourly price check 20 to 35 minutes before kickoff: that look is the sportsbooks'
closing number. No game left in the week's slate means no look, so the offseason costs nothing. Only the price check
(`scanner.scan`) ever asks; no page does (a test reads every file under `app/` for it).

**From a book's lines to a number per Kalshi contract.** Each book posts one spread and one total with two prices;
Kalshi lists a ladder of strikes. The conversion:

- Home margin `m` (an integer from −70 to 80): `pmf(m | mu) ∝ K(|m|) · exp(−(m − mu)² / (2 · 13.0²))`. `K` is a table
  of key-number weights (a margin of 3 counts 2.91, of 7 counts 1.83, of 0 counts 0.13 …) fitted on 2015 through week
  15 of 2026, 3,236 games. Each book is anchored at its own point and de-vigged price (`mu_b` solves
  `P(m > S) / (1 − P(m = S)) = p`), and the consensus is the **median of the `mu_b`**. A median of points and prices
  taken separately is wrong by 2.2¢ on average (p90 4.2¢): half a point of line at the same price is that much.
- Totals: the same with `K ≡ 1`, a normal with sd 13.2 over integer totals.
- Who wins: no ladder; the median de-vigged price, with the power method (−300/+245 gives 0.7347 against 0.7213
  proportional; proportional understates heavy favourites: in the 0.86+ bucket it averaged 0.886, power 0.903,
  results 0.917 ± 0.019). Spreads and totals use the proportional method, which is how the table was fitted; the
  methods differ by at most 0.2¢ near even money.
- Kalshi pays 50¢ a side on a tie where sportsbooks refund, so "TEAM wins" = `p · (1 − tie) + tie / 2`; playoff
  games cannot tie.
- Check values (tests and the Windows smoke test): spread 3.0 at a fair 50% gives mu 3.447, win 0.5972, tie 0.0038,
  over 3.5 = 0.4564.

**Validation of the spread ladder** (researcher's runs on `schedules.parquet`; 2019–2025, 1,960 games, half-point
strikes within ±10.5 of the main spread, each season predicted from earlier seasons only):

| Method | Log loss per strike |
|---|---|
| Naive normal, sd 13.3 | 0.61433 |
| Anchored normal | 0.61335 |
| Pooled push chart | 0.61261 |
| Push chart by spread size | 0.61098 |
| Raw margins of similar-spread games, tilted | 0.61063 |
| **Shipped: normal × key-number weights, 2015+** | **0.61037** |

Against the naive normal that is −3.96 ± 0.87 (×10⁻³), better in each of the 8 test seasons; Brier 0.21063 against
0.21228. Fitting on 2015+ beats 2006+ by 0.45 ± 0.19: the 2015 extra-point change moved the key-number rates, and
the spread of margin around the line has been 12.7 since then (the usual 13.3 is out of date). Nothing else earned
its place: per-spread-size weights (+0.11 ± 0.10 worse), sigma by spread or total, locating by the who-wins price
(+0.86 ± 0.46 worse), a Student-t or skewed base.

The direct accuracy check is the model's win chance, derived from the spread alone, against the same book's own
de-vigged who-wins price:

| Strike's distance from the main spread | Shipped: mean error (p90) | Naive: mean error |
|---|---|---|
| 3.5–4.5 points | 0.84¢ (1.7¢) | 3.0¢ |
| 7–7.5 points | 0.86¢ (1.75¢) | 4.7¢ |
| 8–10.5 points | 1.0¢ (2.3¢) | 3.5¢ |
| 11+ points | 2.0¢ (3.9¢) | 2.6¢ |

Working figure: about 1¢ typical and 2¢ at p90 inside ±10.5 points. **Totals:** every method tested lies between
0.63673 and 0.63718, inside the noise. Skew and total key numbers (37, 41, 44, 51) are real but move prices 0.5–0.8¢,
which about 2,000 games cannot prove, so the plain anchored normal ships and the error allowance covers the
difference. Totals have no direct check like the who-wins test; their 2¢ rests on method agreement only.

**Why the table is shipped as constants** (`SPREAD_K`, `SPREAD_SIGMA`, `TOTAL_SD`, `LADDER_REV = 1` in the code).
A refit on the user's PC would silently change every fair number and split the graded record, and one more season
adds under 9% to the 3,236 games. Python constants, not a data file, because `pyproject.toml` packages only
`gridsim` without package data, so the installer build could drop a file. The developer refits once a season with
`books.fit_spread_k(sched)` (a test reproduces the shipped table from the cached schedule) and bumps `LADDER_REV`;
every saved consensus and every recorded gap carries the revision it was made with.

**Which book lines count, and when the number is used** (config section `books`, left out of the config hash, so no
cached simulation or locked-in prediction changes; the hash is still 153bd54058):

| Setting | Value | Reason |
|---|---|---|
| `max_market_age_minutes` | 10 | a suspended line lingers in the feed for about 15 minutes |
| price band | 30–70% | a "main" line priced far from even is not a main line |
| `min_books` | 5 | the researcher said 4, but betonlineag/lowvig and probably betus/mybookieag share lines, so 4 can be 2 opinions |
| `ml_spread_check` | 0.03 | who-wins and spread prices that do not fit together mean stale or broken data, not a Kalshi gap. Measured as how far the spread's win chance lies outside the range between the two de-vig readings of the who-wins price (they are 2–3¢ apart on a heavy favourite, and the table above was made against a reading in between). Against the power reading alone, consistent closing lines since 2019 failed 0.5% of the time at 3.5–6.5 points, 5% at 7–9.5, 12% at 10–10.5 and 44% beyond; against the range 0.1%, 0.3%, 0% and 3% |
| `spread_range_points`, `max_main_spread` | 10.5, 10.5 | beyond that the check above is 2.0¢ mean, 3.9¢ p90 |
| `total_range_points` | 9.5 | strikes further out were not evaluated |
| `pair_max_gap_minutes` | 15 | a stale line against a fresh Kalshi price is the classic false edge; half a point of line is 2.2¢ |
| `model_error` | who-wins 0.01 (or the gap between the two de-vig methods, if larger), spread 0.02, total 0.02 | the p90 above |
| `min_gap` | 0.02 | a gap under about 3¢ against Kalshi's mid means nothing; after the fee (1.75¢ at 50¢) 2¢ plus the allowances is about 4¢ for a ladder contract, the size of `scanner.min_edge` |
| `strong_gap` | 0.04 | 2¢ more |
| `display_max_age_hours` | 24 | an older number is not shown at all |

The price check reads the sportsbooks first and all Kalshi series right after, so the two are seconds apart whatever
the re-simulations take. (Before, the Kalshi client kept each series for the whole check while every game was stamped
with the time it was looked at; the snapshot now carries `quotes_utc`, the oldest read.) The consensus is saved with
the game's Kalshi prices in the snapshot as locations, about 500 bytes a game, so any strike can be recomputed later
and the last snapshot before kickoff holds the sportsbooks' closing number.

In `markets.both_sides` the sportsbooks' number becomes the **base** of the adjusted chance only for a usable pair:
two-sided Kalshi quote, reads at most 15 minutes apart, at least 5 fresh books, the consistency check passed, strike
in range, game not started. Otherwise the base is Kalshi's own mid and every number is exactly what it was (a test
compares with a word-for-word copy of the old code). An older sportsbook number is still shown, with its age, and
never used. For a row on the sportsbooks' base, `scanner.game_board` calls it an edge from
`min_gap + model error + disagreement between the books` (half the difference of the contract's chance at the
quartile books); a liquidity failure or an unknown depth makes it a Catch; it is Unproven until the gap record has
`scanner.trust_min_graded` (50) graded games with positive closing-line value after the fee and non-negative P&L;
the sim's own margin-of-error and age rules apply only when `market_blend.weight` is above 0. A gap of 10¢ or more
gets "unusually large — check the news; one of the two prices is probably old".

Why the base and not just an extra column: with the measured blend weight of 0 the edge column was the cost of
trading on every row, which says nothing. Standing on the outside price gives it a meaning, and the three safeguards
(tight pairing, a threshold that includes the error, its own unproven record) keep it from reading as advice.

**Its own record** (`gridsim/gaps.py`; the signal ledger, `evaluate`, phone alerts and the position watch are
untouched and stay sim-only). `signals/gaps.csv` gets one row per side with a gap of at least `min_gap`, only at a
usable pair, at three levels: `flag` (over its threshold, buyable), `thin` (over it, fails a liquidity rule), `near`
(between `min_gap` and the threshold, kept to see whether bigger gaps do better). `gaps_graded.csv` adds the result,
flat-unit P&L after fees, CLV against Kalshi's closing mid, and CLV against the sportsbooks' own closing number (their
last look within 90 minutes of kickoff). Gaps never reach the phone in this version.

**On the pages** (`app/common.py`, Game, This Week, Signals, Parlays; Settings → Sportsbooks holds the key).

- The board's "market" column is now **Kalshi**, and there is a **sportsbooks** column: the chance, with its age on
  a second line when the lines are older than the Kalshi prices beside them, or "not used" when it is not the base
  for another reason (a note under the table says which). With no key and nothing to show, the column is left out
  and the page says one line instead; the table is then the one it always was.
- A wider table must not start scrolling sideways. With the column, one more column drops out at each narrow-window
  step (pays and the lean can be worked out from what stays; Kalshi's mid nearly), the heading may break in two, and
  the age stands under the number instead of beside it. Checked by drawing the old and the new board from the same
  rows in headless Chrome at a dozen window widths, in a box as wide as the page beside the open menu: both fit from
  a window of about 1,200 px up and turn into cards below 900 px; in between, where the old board already ran 30 to
  170 px over with the menu open, the new one needs 10 to 20 px more. Without a key the two are the same table.
- Only about one price check in ten is also a sportsbook look, so the board of the last price check rarely shows a
  sportsbook-based edge. Signals therefore lists the gaps of the **last comparison** from the gap record, with the
  cost then and the cost at the last price check.
- The record is shown by level. Under 30 graded games in a level the page says only "N games so far: too few to
  say"; from 30 on, how far Kalshi's price moved toward or away from the sportsbooks' number, ± 1.96 standard errors
  across games, and "no clear move" when the movement is inside that margin. 30 games resolves an average to roughly
  ±1.5 to 2¢ (an estimate that assumes a spread of 3 to 4¢ per contract), which is the size that matters here.

**What is unproven, and the limits.**

- **The sportsbooks are not proven better than Kalshi.** Favourites covered 46.6% in 2019–22 and 49.9% in 2023–26,
  which swings every strike by 2 to 4¢ per era. The conversion is tight enough that a gap over about 4¢ is a real
  disagreement between the two; whether betting those gaps wins is not answered by any of the numbers above.
- **No real key was used in development.** Not verified against the live service: the 3-credit cost of a ten-book
  list, whether the free key check returns the credit counters, the exact answer when the credits run out. Each is
  made safe by reading the counters when they are there and tolerating their absence.
- The ladder was fitted and tested on closing lines from one source; live use is mid-week across ten books.
- Flags will be few on liquid who-wins contracts and common on thin ladder strikes, where they rate as Catch.
- CLV is slightly negative by construction for a gap seen at the last comparison (a mid against an ask). Counting
  each contract's first sighting limits this, and the page says so.
- Pinnacle's lines come from its public website "which may incur a delay"; the 10-minute rule will often drop it.
- The PC must be on for the looks before kickoff; a missed 45-minute mark means no closing sportsbook number.
- The key sits in `.env`, which is part of every backup (OneDrive by default); Settings says so.
- The board still needs a simulation per game. Recording gaps does not, but the price check skips a game whose
  simulation fails before it reads that game's prices.
- Not built: the "who was closer, Kalshi or the sportsbooks" table (a Brier comparison per finished game). The two
  differ by 1 to 2¢, so it would read "too close to call" for a long time.

**Review before release (2026-12-17).** Five reviewers re-derived the ladder, the sides and signs, the budget (a
whole 2026 season on a fake clock: 246–381 credits a month, never past the reserve, also with "Scan now" every five
minutes), the key handling and the no-key behaviour (scan, ledger, alerts, boards and parlays identical to the
version before, apart from the renamed headings). What they changed:

- **Parlays keep Kalshi's own price as their yardstick.** As first built, a row standing on the sportsbooks' number
  was a parlay leg from its gap alone and its chance was the sportsbooks' number, so the list showed "+24% value"
  from unproven gaps multiplied together, with legs GridSim rated below cost. `parlay.kalshi_adj` now measures every
  leg against Kalshi's price (plus the blend weight), a sportsbook-based row is a leg only when GridSim's own lean
  is at least `scanner.min_edge`, and the sportsbooks' number is shown on the leg for comparison only.
- A key with a character that cannot be sent (a curly quote pasted from an e-mail) is refused as "not a key"
  instead of being reported as "no internet"; the temporary file of the `.env` writer is always writable, so a
  failed swap on Windows cannot leave a copy of the key behind.
- Wording: the status line says "Sportsbooks last read", the rule for 🟢 is stated the right way round, the
  accuracy figure is given for spreads only (totals use a plain bell curve with an estimated allowance).
- Tests: the `.env` tests replaced the whole process's `time.sleep`, which made Streamlit's test runner spin and
  time out on the Windows build; they now replace only `notify`'s own.

## How often Kalshi and the sportsbooks differ (2026-12-17)

**Question from the user after the first live look found nothing:** "Is there really going to be a time when they
are that far apart?" Measured on the season so far instead of waiting for the record: Kalshi's public price history
(hourly quotes) for all 208 finished 2026 games, 8,458 contracts with a quote before kickoff, 5,657 of them inside
the range the comparison uses, against the sportsbooks' closing line from the schedule file run through the
production functions (`books.anchor_spread`, `anchor_total`, `fair_yes`, `markets.fee`). A second analyst rebuilt
all 67,579 rows from the raw answers with his own code (identical; his result from the final score agrees with
Kalshi's own settlement on 8,458 of 8,458 contracts); a third attacked the inference.

| at kickoff | contracts | median difference | 90th pct | sides ≥ 2¢ after costs / games | at the alert threshold |
|---|---|---|---|---|---|
| who wins | 416 | 0.9¢ | 2.0¢ | 0 / 0 | 0 |
| spread ladder | 3,104 | 1.0¢ | 2.5¢ | 19 / 17 | 1 (JAX by 14.5+, week 5; it lost) |
| total ladder | 2,137 | 0.9¢ | 2.1¢ | 0 / 0 | 0 |

- Buying costs about 2.5¢ (fee plus half the bid-ask), more than the typical difference. 191 of 208 games had no
  2-cent gap anywhere. 2025 who-wins (249 games): no side at 3¢.
- **Who was closer to the results: a dead heat** (Brier 0.21668 Kalshi, 0.21669 sportsbooks).
- **The few gaps are mostly the ladder, not Kalshi.** 17 of the 19 are "the favourite wins by 10.5 or more"; on
  strikes of 13.5 and up the ladder sits 2 to 3.5¢ above Kalshi every week (28.9% against 26.4%; it happened 27.6%
  ± 3.9). Results cannot say which is right (it would take about 20 seasons), and 2.5¢ is what it costs to buy.
  `books.big_win_error` (5¢ for "wins by `big_win_points` 10.5 or more") now keeps that standing difference from
  being rated as an edge.
- Did the gaps pay: unanswerable. 17 bets at 2¢ or more: +4.5¢ each, 95% range −19 to +29. Across 144 ways of
  cutting it nothing is distinguishable from "Kalshi's price is right".
- Kalshi alone during the week: who-wins quotes are 1¢ wide all week; in the last three days not one hour in about
  350,000 contract-hours offered a side 4¢ under Kalshi's own before-and-after price. Three to seven days out there
  were 28 such who-wins hours in 17 games, and ladder quotes are wider than 4¢ about 15% of the time.

**Limits.** One closing line of unknown minute, not ten books read in the same minute as Kalshi, so a window of
minutes around news (one side stale) cannot be seen here; that is what the live record (`signals/gaps.csv`) can
see. One season. Quotes, not the size on offer.

**What it means for the feature.** Near kickoff the two markets are one price: expect about one alert a season, and
read it as "look at this", not as an edge. The comparison earns its place as a check: when GridSim's simulation
disagrees with Kalshi by 5¢, it is disagreeing with the whole betting market, not finding a soft spot.

## Play-calling: learning from the check-up's misses (2026-12-23)

**Request:** "Now if the Sim itself would be as smart and figure out where it's missing, like how many plays and
such like it does now, but doesn't do anything with the info." The check-up's components were replayed on all 1,311
games of 2022–2026 (400 sims, walk-forward, no learning step) and asked three things.

**1. Do the misses persist?** League-wide, yes: pass share +1.4 points, yards per run +0.22, yards per attempt −0.15,
each with the same sign in five of five seasons. By team: pass share (offense and defense, slope of the next miss on
the shrunk earlier ones 0.48 ± 0.09 and 0.47 ± 0.09), sack rate, yards per attempt, third downs, punts. Not number of
plays, turnovers, penalties, time of possession.

**2. Would correcting them per team help the scores, on top of the learning step?** No. Margin: all details together
change the miss by −0.03 ± 0.02 points; totals get worse (+0.03 ± 0.02, or +0.19 ± 0.06 less shrunk). The final score
already carries what those misses cost. Grading teams on how they played (EPA, with or without turnovers and decided
snaps) instead of the final score is no better either (Brier +0.0001 to +0.0016 against the shipped rule).

**3. Where does the pass share come from?** From one place: leading by 17 or more, the sim passed on 58% of the snaps,
real teams on 48%. Those snaps are mostly "garbage time", which was dropped before the pass/run table was built.

**Change (`MODEL_REV = 3`):** `garbage_time.apply_to_playcall: false`, and a defense offset for the pass rate
(`playcall.k_def_pass: 300`), estimated after the offenses it met. Fourth-down decisions stay on the filtered snaps:
with the late ones the sim tried 0.17 too many per team and game (the engine forces the desperate tries already).

Walk-forward log loss of the real pass/run call, 71,203 plays: −8.0 per 1,000 plays with both, better in five of five
seasons (−7.5 from the snaps, −0.4 from the defense). Shrinking the offense offset less (k 100 or 50) adds nothing
worth having.

Full replays, same seeds, against model 2:

| | change | by season 2022–26 |
|---|---|---|
| miss on the total | −0.063 ± 0.027 | −0.02 −0.12 −0.06 +0.01 −0.14 |
| squared distance to the closing total | −0.82 ± 0.17 | better in all five |
| miss on the margin | +0.019 ± 0.026 | mixed |
| log loss | 0.000 ± 0.002 | mixed |

Bias: pass attempts +0.45 → +0.05 a game, designed runs −1.03 → −0.75, rushing yards −0.9 → +0.4, total points
+0.63 → +0.33.

**Left alone:** yards per run stay 0.2 high. No single cause: last season's plays (0.09 in 2023), snaps of decided
games, a small excess from the situations simulated, and a definition difference (credited rushing yards against yards
gained) of about 0.03 each to 0.07. Total rushing yards are right.

## Player props against Kalshi's prices: no (2026-12-23)

Kalshi's public prices at kickoff for 118 games (weeks 7–15 of 2026, those not yet in its archive), contracts with at
least 500 traded in total, bid-ask of 6 cents or less and a middle price of 5–95: 32,117 contracts, 426 players, 11
stats. GridSim (model 3, learning on, 1,500 sims) replayed walk-forward in its best case: real inactives and the real
starting quarterback, dated depth charts. Results recomputed from the play-by-play agree with Kalshi's settlement on
99.98% or more. Errors clustered by game.

- Brier: Kalshi 0.1822, GridSim 0.1974 (+0.0153 ± 0.0014 worse); Kalshi is ahead for every stat. Worst: rush attempts
  (+0.068), rushing yards (+0.023), receptions (+0.015). Nearly level: anytime touchdown (+0.003), passing yards (+0.004).
- Weight of GridSim's disagreement: +0.01 ± 0.04. With GridSim re-scaled freely (so its biases do not count against it)
  its coefficient next to Kalshi's is +0.04 ± 0.04. Passing yards +0.30 ± 0.15 is the largest of 11 looked at: not
  evidence.
- Buying every side rated 5 points above its cost: 15,284 sides, −2.4 ± 0.8 cents each. A blend fitted on the other
  weeks breaks even (0.0 ± 1.4 cents), which is no edge.
- Model 3 against model 2 on the same players: quarterback attempts miss 6.68 → 6.54 (−0.14 ± 0.07), running-back
  rushing yards 26.3 → 25.9 (−0.40 ± 0.12), receivers' yards +0.19 ± 0.08 worse; Brier against the props 0.1981 → 0.1974.
- Known weakness, not fixed: usage is spread too thin (backs expected to carry the ball 5+ times: 10.6 simulated, 12.8
  real). Fixing it would improve the player lines; the free re-scaling above says it would not produce an edge.

## GridSim as a game (2026-12-24)

- The user no longer wants to bet and does want football to be fun: no money anywhere in the game, nothing links it to
  the Signals page.
- **Beat GridSim** scoring: 10 / chance (chance held between 10% and 95%), wrong = 0. Every side is worth the same on
  average, so neither all favorites nor all long shots is the obvious way to play. Points are fixed at the pick; GridSim's
  and the market's picks freeze at kickoff and only count in games somebody picked.
- **No game engine.** The viewer is three.js in a Streamlit component: same installer, same window, works on a phone.
  Player movement is staged, because only the ball's spots are public; the pages say so.
- **Live feed:** ESPN's public JSON (the one behind its own scoreboard). No key, but undocumented: it may change, so
  it is asked at most every 8 seconds, and every failure leaves replays and simulated games working.
- No logos, only team names and colors.

## Long field goals (2026-12-24, `MODEL_REV = 4`)

Found by watching simulated games: made kicks from 70+ yards. The make chance is a fitted quadratic in distance, and with
hardly any kicks beyond 60 it bends back up (league curve: 58% at 60, 45% at 70, 39% at 78, 43% at 100). About 0.2 such
tries a game were simulated; since 2019 there were 4 real ones of 69+ yards in eight seasons, none made.

- **Change:** the fitted curve up to 57 yards, then 0.19 off the log-odds per yard. The slope is a fit on the 319 kicks of
  57+ yards from 2019 to 2026 (0.19 ± 0.05; 0.17 and 0.22 when started at 56 and 58).
- **Replay of 2026, weeks 1-15** (224 games, 400 sims, same seed, learning off): simulated totals −0.35 ± 0.06 a game; squared distance to the closing
  total 12.1 → 11.0 (−1.1 ± 0.4); against the results nothing measurable (miss +0.07 ± 0.06, CRPS margin −0.01 ± 0.04, Brier −0.001 ± 0.002).
  Kept because the old kicks cannot happen, not because it predicts better.

## Room for every player on the field (2026-12-27)

The user's first complaint after watching real games: players line up inside each other. Measured on three real games (468
plays): somebody stood less than 1.3 yards from somebody else in 455 of them, 66% of the time.

- **Staging:** linemen 2 yards apart and the two lines 2.4; every blocker squares up with one man, 1.6 apart; one tackler goes
  down beside the runner, one wraps him up, everybody else stops short of the pile.
- **`settle` (plays.js):** the staged tracks are walked through 20 times a second and overlaps pushed apart, smoothly. Whoever
  has the ball keeps his line. Nobody covers more than 13 yards a second on average between two way points.
- **Now:** less than 1.1 yards apart about 1% of the time, less than 0.75 about 0.02%. `tests/field3d_check.js` guards both and
  the top speed.
- **Figures are instanced:** one draw call per kind of part for all 64 people, about 45 calls in all, so officials and benches cost
  next to nothing. On a slow computer shadows go first, then the resolution, then the crowd's heads.

## The field after the user's first evening with it (2026-12-27)

- **Words after the play:** what happened is read from the sentence before "PENALTY on" and before the try. "Illegal Block Above
  the Waist" had turned 34 of about 1,740 punts this season into blocked ones.
- **Out of bounds** (over 3,000 plays this season): the runner steps out or is shoved out, no tackle.
- **Timeouts and quarter ends** have no spot on the field, so everybody and the ball stay where they were. Between plays the
  ball lies where the last one ended and is tossed to the next spot.
- **Punt coverage** gets there: longer hang time and gunners who run the whole way (26 of 58 returns had ended with nobody near).

## Sharper players (2026-12-27)

The user wants them cleaner, "not video game quality". Bodies are smooth tubes (`Loft`) with stripes and numbers bent round them,
and every position has a build (`BUILD`); linemen therefore get more room (`ROOM`). A man keeps his name and number until he walks to
his next place, through timeouts, and from play to play for the same position. A quarterback who runs carries the ball himself.
Visitors whose color is too pale for white jerseys get their other color for the numbers.

## Live scoreboard and timeouts (2026-12-31)

- **Beat GridSim shows the live scores** (`pickem.live_rows`, matched by teams and kickoff). Finals from the live feed are laid over
  the schedule for the points (`with_finals`); a score the schedule has is never touched, and nothing about it is stored.
- **Timeouts** are counted from the gamebook sentences, the same way for live games and replays (`watch._Timeouts`): it numbers them,
  also the one a lost challenge costs. Against nflverse's own columns: every play of 2024 agrees, and all but 2 of 40,545 in 2026
  (two timeouts can carry the same number: another clock means another timeout; nflverse gives two per team in playoff overtime,
  the rule is three per half).
- **A page never waits for the live feed** (`watch.scoreboard_soon`: asked in the background, the last answer has to do after 1.5 s).
- **Postponed and called-off games** come from the feed as "post" with 0-0: state "off", never a result.
- **Results are told once, and only to somebody who is there:** a redraw the page did by itself does not use them up.
