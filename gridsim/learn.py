"""Learning from the grades: GridSim corrects itself with its own misses on finished games.

What is measured (see DECISIONS.md, "Learning from the grades"): on replayed seasons the model's miss on a team
persists. A team that has beaten GridSim's predicted margin by 4 points a game over 8 games keeps beating it by a
bit more than 1. Left alone, that miss stays in the predictions for the rest of the season. Two corrections are
applied to a simulation AFTER it has run:

  margin   + strength x (home team's shrunk average miss - away team's), once a team has min_games graded games
  total    moved away from the season's average predicted total by total_stretch (predicted totals are squeezed
           toward the average: high-scoring games come out too low, low-scoring ones too high)

The "grades" are a REPLAY: every finished game of the season simulated again with only what was known before its
week (the same walk-forward replay the check-up uses), without any correction, and compared with the result. The
replay table lives in out/learn (it can always be rebuilt) and grows by itself each week (see autopilot).

The correction does not change how a game is played out. It re-weights the simulated games (exponential tilt on
the two scores, then resampling), so that the average margin and total land on the corrected values while every
simulated game stays a real simulated game: key numbers, player lines and parlays stay consistent with each other.
"""
from __future__ import annotations

import csv
import hashlib
from pathlib import Path

import numpy as np

from .config import Config, config_hash

DEFAULTS = {"enabled": True, "min_games": 6, "k": 4.0, "strength": 0.5, "max_shift": 6.0, "total_stretch": 1.2,
            "total_center_min_games": 30, "replay_sims": 400, "replay_seed": 2024}
FIELDS = ["game_id", "season", "week", "home", "away", "margin", "total", "pred_margin", "pred_total"]


def settings(cfg: Config) -> dict:
    return {**DEFAULTS, **(cfg.raw.get("learn") or {})}


def enabled(cfg: Config) -> bool:
    return bool(settings(cfg)["enabled"])


def raw_config(cfg: Config) -> Config:
    """The same config with the correction switched off: what the replay (and the tuner) simulate with."""
    return cfg.copy_with({"learn.enabled": False})


# Sections a replay never reads (it simulates finished games from the plays alone: no Kalshi, no alerts, no player
# lines, no injury report). Changing them must not throw the season's replay away.
NOT_IN_REPLAY = {"learn", "scanner", "notify", "markets", "tune", "backtest", "players", "availability"}


def raw_hash(cfg: Config) -> str:
    """Identifies the uncorrected model as the replay sees it: changing how strongly the grades are used, or a
    setting the replay never reads, keeps the replay; changing the model does not."""
    return config_hash({k: v for k, v in cfg.raw.items() if k not in NOT_IN_REPLAY})


# ---- the replay table ------------------------------------------------------------------------------------------------

def table_path(cfg: Config, season: int) -> Path:
    s = settings(cfg)
    return cfg.resolve_path("out/learn") / f"replay_{season}_{raw_hash(cfg)}_{int(s['replay_sims'])}.csv"


def load_table(cfg: Config, season: int) -> list[dict]:
    p = table_path(cfg, season)
    if not p.exists():
        return []
    rows = []
    try:
        with open(p, encoding="utf-8", newline="") as fh:
            for r in csv.DictReader(fh):
                try:
                    rows.append({"game_id": r["game_id"], "season": int(r["season"]), "week": int(r["week"]),
                                 "home": r["home"], "away": r["away"], "margin": float(r["margin"]),
                                 "total": float(r["total"]), "pred_margin": float(r["pred_margin"]),
                                 "pred_total": float(r["pred_total"])})
                except (KeyError, TypeError, ValueError):
                    continue                             # a half-written last line: that game is replayed again
    except OSError:
        return []
    seen, out = set(), []
    for r in rows:
        if r["game_id"] not in seen:
            seen.add(r["game_id"])
            out.append(r)
    return out


def _save_table(cfg: Config, season: int, rows: list[dict]) -> None:
    import os
    import time
    p = table_path(cfg, season)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f"{p.name}.{os.getpid()}.partial")
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS)
        w.writeheader()
        for r in sorted(rows, key=lambda r: (r["week"], r["game_id"])):
            w.writerow({k: r[k] for k in FIELDS})
    # On Windows the swap fails while another GridSim process (or the virus scanner) has the table open for a
    # moment: try again before giving the replay up.
    for wait in (0, 0.2, 0.5, 1.0, 2.0):
        time.sleep(wait)
        try:
            os.replace(tmp, p)
            return
        except PermissionError as e:
            last = e
    tmp.unlink(missing_ok=True)
    raise last


def missing_games(cfg: Config, season: int, upto_week: int | None = None, sched=None) -> list[str]:
    """Finished regular-season games that are in the downloaded plays but not yet in the replay table. Cheap.
    sched: the season's schedule when the caller has it already."""
    import polars as pl

    from . import data as D
    sched = D.load_schedules(cfg) if sched is None else sched
    sched = sched.filter((pl.col("season") == season) & pl.col("home_score").is_not_null())
    if "game_type" in sched.columns:
        sched = sched.filter(pl.col("game_type") == "REG")
    if upto_week is not None:
        sched = sched.filter(pl.col("week") <= upto_week)
    have = {r["game_id"] for r in load_table(cfg, season)} | _skipped(cfg, season)
    todo = [g for g in sched["game_id"].to_list() if g not in have]
    if not todo:
        return []
    played = _games_in_plays(cfg, season)
    return [g for g in todo if played is None or g in played]


def _skip_path(cfg: Config, season: int) -> Path:
    p = table_path(cfg, season)
    return p.with_name(p.stem + ".skipped.json")


def _skipped(cfg: Config, season: int) -> set:
    """Games a replay was asked for and did not produce (a team the model does not know): not asked for again."""
    import json
    try:
        return set(json.loads(_skip_path(cfg, season).read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return set()


def _games_in_plays(cfg: Config, season: int) -> set | None:
    """Game ids with downloaded plays (a result can be in the schedule a day before its plays are published; the
    replay needs the plays to know who started at quarterback). None when that cannot be told."""
    import polars as pl

    from . import data as D
    p = D._cache_dir(cfg) / f"pbp_{season}.parquet"
    if not p.exists():
        return set()
    try:
        return set(pl.scan_parquet(p).select(pl.col("game_id").unique()).collect()["game_id"].to_list())
    except Exception:
        return None


def update(cfg: Config, season: int, upto_week: int | None = None, verbose: bool = False, pool=None) -> int:
    """Replay every finished game that is not in the table yet (no correction, nothing from the game's own week or
    later). Returns the number of games added."""
    from .backtest import run_backtest
    todo = set(missing_games(cfg, season, upto_week))
    if not todo:
        return 0
    s = settings(cfg)
    weeks = sorted({int(g.split("_")[1]) for g in todo})
    g, _ = run_backtest(raw_config(cfg), season, weeks, sims=int(s["replay_sims"]), seed=int(s["replay_seed"]),
                        games_filter=lambda gm: gm["game_id"] in todo, verbose=verbose, pool=pool)
    rows = load_table(cfg, season)
    have = {r["game_id"] for r in rows}
    new = 0
    for r in g.iter_rows(named=True):
        if r["game_id"] in have:
            continue
        rows.append({"game_id": r["game_id"], "season": int(r["season"]), "week": int(r["week"]), "home": r["home"],
                     "away": r["away"], "margin": float(r["margin"]), "total": float(r["total"]),
                     "pred_margin": float(r["pred_margin"]), "pred_total": float(r["pred_total"])})
        new += 1
    if new:
        _save_table(cfg, season, rows)
    lost = todo - {r["game_id"] for r in rows}
    if lost:
        import json
        p = _skip_path(cfg, season)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(sorted(_skipped(cfg, season) | lost)), encoding="utf-8")
    return new


# ---- what the grades say ----------------------------------------------------------------------------------------------

def team_form(rows: list[dict], before_week: int, s: dict) -> dict:
    """{team: {"games", "avg_miss", "form"}} from the games before a week. avg_miss = average (result - predicted
    margin) from the team's side, in points; form = the shrunk version that is used (0 until min_games)."""
    acc: dict[str, list[float]] = {}
    for r in rows:
        if r["week"] >= before_week:
            continue
        miss = r["margin"] - r["pred_margin"]               # home side
        acc.setdefault(r["home"], []).append(miss)
        acc.setdefault(r["away"], []).append(-miss)
    out = {}
    for team, xs in acc.items():
        n = len(xs)
        out[team] = {"games": n, "avg_miss": sum(xs) / n,
                     "form": sum(xs) / (n + float(s["k"])) if n >= int(s["min_games"]) else 0.0}
    return out


def total_center(rows: list[dict], before_week: int, s: dict) -> float | None:
    """The season's average predicted total so far (the point totals are stretched away from); None until there are
    enough games."""
    xs = [r["pred_total"] for r in rows if r["week"] < before_week]
    return sum(xs) / len(xs) if xs and len(xs) >= int(s["total_center_min_games"]) else None


def correction(cfg: Config, season: int, week: int | None, home: str, away: str, rows: list[dict] | None = None) -> dict | None:
    """The correction for one game, or None when there is nothing to apply (switched off, no week, no replay yet).
    {"d_margin", "stretch", "center", "home": {...}, "away": {...}}; d_margin is in points toward the home team."""
    if not enabled(cfg) or week is None:
        return None
    s = settings(cfg)
    rows = load_table(cfg, season) if rows is None else rows
    if not rows:
        return None
    form = team_form(rows, int(week), s)
    zero = {"games": 0, "avg_miss": 0.0, "form": 0.0}
    fh, fa = form.get(home, zero), form.get(away, zero)
    cap = float(s["max_shift"])
    d = float(np.clip(float(s["strength"]) * (fh["form"] - fa["form"]), -cap, cap))
    center = total_center(rows, int(week), s)
    stretch = float(s["total_stretch"]) if center is not None else 1.0
    if abs(d) < 1e-9 and abs(stretch - 1.0) < 1e-9:
        return None
    return {"d_margin": d, "stretch": stretch, "center": center, "max_shift": cap,
            "home": {"team": home, **fh}, "away": {"team": away, **fa}}


def stamp(cfg: Config, season: int) -> str:
    """Changes whenever the corrections can change: part of the key of cached sims."""
    if not enabled(cfg):
        return "off"
    p = table_path(cfg, season)
    try:
        return hashlib.sha1(p.read_bytes()).hexdigest()[:8]
    except OSError:
        return "none"


# ---- applying it to a simulation ---------------------------------------------------------------------------------------

def tilt_indices(hp: np.ndarray, ap: np.ndarray, d_margin: float, d_total: float, seed: int) -> np.ndarray | None:
    """Which simulated games to keep (with repeats) so that the average margin moves by d_margin and the average
    total by d_total: weights exp(a x margin + b x total), then systematic resampling. None = leave as it is."""
    n = len(hp)
    if n < 20 or (abs(d_margin) < 1e-9 and abs(d_total) < 1e-9):
        return None
    m, t = (hp - ap).astype(np.float64), (hp + ap).astype(np.float64)
    x = np.column_stack([m - m.mean(), t - t.mean()])
    want = np.array([d_margin, d_total], dtype=np.float64)
    if x[:, 0].std() < 1e-9 or x[:, 1].std() < 1e-9:
        return None
    theta = np.zeros(2)
    w = np.full(n, 1.0 / n)
    for _ in range(60):
        z = x @ theta
        z -= z.max()
        w = np.exp(z)
        w /= w.sum()
        mu = w @ x
        gap = want - mu
        if np.abs(gap).max() < 1e-7:
            break
        cov = (x * w[:, None]).T @ x - np.outer(mu, mu)
        try:
            step = np.linalg.solve(cov + 1e-9 * np.eye(2), gap)
        except np.linalg.LinAlgError:
            return None
        big = np.abs(step).max()
        theta += step * min(1.0, 0.5 / big) if big > 0 else 0.0      # damped: a step never runs away
    if not np.all(np.isfinite(w)) or np.abs(want - w @ x).max() > 0.05:
        return None                                      # a shift the simulated games cannot carry: leave it
    # Systematic resampling along the games ordered by margin (then total): the kept games then follow the
    # re-weighted margin distribution almost exactly, instead of adding resampling noise to the win chance.
    order = np.lexsort((t, m))
    rng = np.random.default_rng((int(seed) * 2654435761 + 97) % (2 ** 32))
    u = (rng.random() + np.arange(n)) / n
    pos = np.searchsorted(np.cumsum(w[order]), u, side="right")
    return order[np.clip(pos, 0, n - 1)]


def make_post(corr: dict | None, seed: int):
    """(post, info): post(stats) -> indices or None, for engine.simulate; info is filled in when it has run."""
    info: dict = {}
    if not corr:
        return None, info

    def post(stats: np.ndarray):
        from .engine import S
        hp, ap = stats[:, 0, S["pts"]], stats[:, 1, S["pts"]]
        raw_m, raw_t = float((hp - ap).mean()), float((hp + ap).mean())
        cap = float(corr.get("max_shift", 6.0))
        d_t = 0.0
        if corr.get("center") is not None:
            d_t = float(np.clip((float(corr["stretch"]) - 1.0) * (raw_t - float(corr["center"])), -cap, cap))
        idx = tilt_indices(hp, ap, float(corr["d_margin"]), d_t, seed)
        info.update({"raw_margin": raw_m, "raw_total": raw_t, "d_margin": float(corr["d_margin"]) if idx is not None else 0.0,
                     "d_total": d_t if idx is not None else 0.0, "applied": idx is not None,
                     "home": corr["home"], "away": corr["away"], "center": corr.get("center"),
                     "stretch": corr.get("stretch")})
        return idx
    return post, info


def describe(info: dict) -> str | None:
    """One plain sentence for the game page; None when nothing was applied."""
    if not info or not info.get("applied"):
        return None
    parts = []
    for side in ("home", "away"):
        f = info[side]
        if f.get("form"):
            how = "better" if f["avg_miss"] > 0 else "worse"
            parts.append(f"{f['team']} has done {abs(f['avg_miss']):.1f} pts a game {how} than GridSim predicted "
                         f"({f['games']} games)")
    out = []
    if abs(info["d_margin"]) >= 0.05:
        toward = info["home"]["team"] if info["d_margin"] > 0 else info["away"]["team"]
        out.append(f"learned from this season's grades: margin moved {abs(info['d_margin']):.1f} pts toward {toward}"
                   + (f" ({'; '.join(parts)})" if parts else ""))
    if abs(info["d_total"]) >= 0.25:
        # (not from this season's results: a fixed correction for totals that sit too close to the average)
        out.append(f"total moved {info['d_total']:+.1f} pts (GridSim's totals sit too close to the average, so each "
                   f"is moved further from this season's average predicted total, {info['center']:.1f})")
    return "; ".join(out) if out else None


def report(cfg: Config, season: int, week: int) -> dict:
    """For the Scorecard page: what the grades say about every team right now."""
    s = settings(cfg)
    rows = load_table(cfg, season)
    form = team_form(rows, week, s)
    teams = [{"team": t, **f, "points": float(s["strength"]) * f["form"]} for t, f in form.items()]
    teams.sort(key=lambda r: -r["points"])
    return {"enabled": enabled(cfg), "games": len([r for r in rows if r["week"] < week]), "teams": teams,
            "center": total_center(rows, week, s), "settings": s}
