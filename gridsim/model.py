"""Assemble every sub-model for one (season, through_week) data window.

`build_model` is the only place data windows are decided:
  scrimmage outcomes + play calling : target season (through_week) + seasons_back prior seasons,
                                      recency-weighted, garbage time removed
  clock, punts                      : same window, garbage time kept
  FG / XP / 2PT                     : fg_seasons_back prior seasons (more data, decaying weights)
  kickoffs                          : only seasons in the target season's kickoff-rules era
"""
from __future__ import annotations

import time
from pathlib import Path
from dataclasses import dataclass, field

import polars as pl

from . import data as D
from .clock import ClockModel, build_clock
from .config import Config
from .kicking import KickingModel, build_kicking
from .playcall import PlayCallModel, build_playcall
from .pools import OutcomePools, build_outcome_pools, scrimmage_rows


@dataclass
class PresnapModel:
    p_off: dict[str, float]
    p_def: dict[str, float]
    league_off: float
    league_def: float
    off_rows: list[tuple]   # (yards, auto_first)
    def_rows: list[tuple]


@dataclass
class SimModel:
    cfg: Config
    season: int
    through_week: int | None
    pools: OutcomePools
    playcall: PlayCallModel
    kicking: KickingModel
    clock: ClockModel
    presnap: PresnapModel
    teams: list[str]
    meta: dict = field(default_factory=dict)
    default_qb: dict = field(default_factory=dict)
    qb_names: dict = field(default_factory=dict)
    weather_eff: object = None
    score_effects: dict = field(default_factory=dict)


def kickoff_era(season: int, cfg: Config) -> str:
    """Rules era of a season's kickoffs. Seasons before the first listed one use that first era (the old rules:
    backtests and tuning on 2022 and earlier must not get the newest touchback spot); seasons after the last listed
    one use `default_era`."""
    kr = cfg.kickoff_rules
    eras = {int(k): v for k, v in kr["eras"].items()}
    if season in eras:
        return eras[season]
    if eras and season < min(eras):
        return eras[min(eras)]
    return kr["default_era"]


def kickoff_era_seasons(season: int, cfg: Config, available: list[int]) -> list[int]:
    era = kickoff_era(season, cfg)
    return [s for s in available if kickoff_era(s, cfg) == era and s <= season]


def seasons_needed(season: int, cfg: Config) -> list[int]:
    back = max(int(cfg.data["seasons_back"]), int(cfg.kicking["fg_seasons_back"]), 2)
    return list(range(season - back, season + 1))


def load_prepared(season: int, cfg: Config, verbose: bool = False) -> pl.DataFrame:
    seasons = [s for s in seasons_needed(season, cfg) if s <= D.current_season()]
    raw = D.load_pbp(seasons, cfg, verbose=verbose)
    return D.prepare_plays(raw)


def _with_weights(df: pl.DataFrame, weights: dict[int, float]) -> pl.DataFrame:
    w = pl.lit(0.0)
    expr = None
    for s, wt in weights.items():
        expr = (pl.when(pl.col("season") == s).then(wt) if expr is None else expr.when(pl.col("season") == s).then(wt))
    w = expr.otherwise(0.0) if expr is not None else w
    return df.with_columns(w=w.cast(pl.Float64)).filter(pl.col("w") > 0)


def load_regime_changes(cfg: Config) -> list[dict]:
    """regime_changes.yaml: list of {team, date (YYYY-MM-DD), note}. Coaching / play-caller changes."""
    import yaml

    from .config import REPO_ROOT
    name = cfg.regime.get("file", "regime_changes.yaml")
    out, seen = [], set()
    # the file shipped with the code plus yours in the data folder (same team + date counted once)
    for p in dict.fromkeys([REPO_ROOT / name if not Path(name).is_absolute() else Path(name), cfg.resolve_path(name)]):
        if not p.exists():
            continue
        with open(p, encoding="utf-8-sig") as fh:
            data = yaml.safe_load(fh) or []
        for d in data:
            if isinstance(d, dict) and d.get("team") and d.get("date"):
                k = (str(d["team"]).upper(), str(d["date"]))
                if k not in seen:
                    seen.add(k)
                    out.append(d)
    return out


def apply_regime_changes(df: pl.DataFrame, cfg: Config) -> pl.DataFrame:
    """Downweight a team's plays from before its latest regime change, for play-call tendencies only."""
    changes = load_regime_changes(cfg)
    if not changes or "game_date" not in df.columns:
        return df
    w_old = float(cfg.regime.get("pre_change_weight", 0.3))
    latest: dict[str, str] = {}
    for c in changes:
        latest[c["team"].upper()] = max(latest.get(c["team"].upper(), ""), str(c["date"]))
    expr = pl.col("w")
    for team, date in latest.items():
        expr = pl.when((pl.col("posteam") == team) & (pl.col("game_date") < date)).then(pl.col("w") * w_old).otherwise(expr)
    return df.with_columns(w=expr)


def build_score_effects(tend: pl.DataFrame, cfg: Config) -> dict:
    """Game-state EPA residual by (phase H1/Q3/Q4+, score bucket, call), net of offense, defense and league
    season means, shrunk with n/(n + k). Captures e.g. leading teams' Q4 runs into stacked boxes."""
    from . import buckets as B
    k = float(cfg.sim.get("k_score_effect", 2000))
    P = tend.filter(pl.col("call").is_not_null() & pl.col("down").is_not_null() & pl.col("epa").is_not_null()
                    & pl.col("score_differential").is_not_null())
    if P.height == 0:
        return {}
    P = B.add_bucket_columns(P).with_columns(
        phase=pl.when(pl.col("qtr") <= 2).then(0).when(pl.col("qtr") == 3).then(1).otherwise(2),
        e=pl.col("epa").clip(-4, 4))
    keys = ["season", "call"]
    off = P.group_by(keys + ["posteam"]).agg(((pl.col("e") * pl.col("w")).sum() / pl.col("w").sum()).alias("mo"))
    de = P.group_by(keys + ["defteam"]).agg(((pl.col("e") * pl.col("w")).sum() / pl.col("w").sum()).alias("md"))
    lg = P.group_by(keys).agg(((pl.col("e") * pl.col("w")).sum() / pl.col("w").sum()).alias("ml"))
    Q = (P.join(off, on=keys + ["posteam"]).join(de, on=keys + ["defteam"]).join(lg, on=keys)
         .with_columns(r=pl.col("e") - (pl.col("mo") + pl.col("md") - pl.col("ml"))))
    agg = Q.group_by(["phase", "score_b", "call"]).agg((pl.col("r") * pl.col("w")).sum().alias("s"), pl.col("w").sum().alias("n"))
    return {(int(r["phase"]), int(r["score_b"]), r["call"]): round(r["s"] / (r["n"] + k), 6) for r in agg.iter_rows(named=True)}


def build_presnap(sc_plays: pl.DataFrame, cfg: Config) -> PresnapModel:
    k = float(cfg.sim.get("k_presnap", 400))
    base = sc_plays.filter(pl.col("down").is_not_null() & (pl.col("two_point_attempt").fill_null(0) == 0)
                           & (pl.col("call").is_not_null() | pl.col("presnap")))
    base = base.with_columns(
        po=(pl.col("presnap") & (pl.col("penalty_team") == pl.col("posteam"))).cast(pl.Float64),
        pd=(pl.col("presnap") & (pl.col("penalty_team") == pl.col("defteam"))).cast(pl.Float64))
    tot = base["w"].sum()
    lo = float((base["po"] * base["w"]).sum() / tot)
    ld = float((base["pd"] * base["w"]).sum() / tot)
    off = base.group_by("posteam").agg((pl.col("po") * pl.col("w")).sum().alias("s"), pl.col("w").sum().alias("n"))
    de = base.group_by("defteam").agg((pl.col("pd") * pl.col("w")).sum().alias("s"), pl.col("w").sum().alias("n"))
    p_off = {r["posteam"]: round((r["s"] + k * lo) / (r["n"] + k), 10) for r in off.iter_rows(named=True)}
    p_def = {r["defteam"]: round((r["s"] + k * ld) / (r["n"] + k), 10) for r in de.iter_rows(named=True)}
    pre = base.filter(pl.col("presnap"))
    rows_off = [(int(round(r[0])), bool(r[1])) for r in pre.filter(pl.col("po") == 1).select(["yards", "auto_first"]).iter_rows()]
    rows_def = [(int(round(r[0])), bool(r[1])) for r in pre.filter(pl.col("pd") == 1).select(["yards", "auto_first"]).iter_rows()]
    return PresnapModel(p_off, p_def, lo, ld, rows_off or [(-5, False)], rows_def or [(5, False)])


def build_model(cfg: Config, season: int, through_week: int | None = None, plays: pl.DataFrame | None = None,
                verbose: bool = False) -> SimModel:
    t0 = time.time()
    if plays is None:
        plays = load_prepared(season, cfg, verbose=verbose)
    available = sorted(plays["season"].unique().to_list())

    weights = D.season_weights(season, cfg)
    win_seasons = list(weights.keys())
    window = D.window_filter(plays, season, through_week, win_seasons)
    window = _with_weights(window, weights)
    decay = float(cfg.data.get("week_decay", 1.0))
    if decay < 1.0:
        cut = through_week if through_week is not None else int(window.filter(pl.col("season") == season)["week"].max() or 0)
        window = window.with_columns(w=pl.when(pl.col("season") == season)
                                     .then(pl.col("w") * decay ** (cut - pl.col("week")).clip(0, None))
                                     .otherwise(pl.col("w")))
    tendency = window.filter(~D.garbage_time_mask(cfg))

    teams = sorted(set(window["posteam"].drop_nulls().unique().to_list()))
    sc = scrimmage_rows(tendency)
    pools = build_outcome_pools(sc, teams, float(cfg.home_field["tilt"]), float(cfg.qb["backup_max_dropbacks"]))
    pc_src = tendency if cfg.data["garbage_time"].get("apply_to_playcall", True) else window
    pc_src = apply_regime_changes(pc_src, cfg)
    playcall = build_playcall(pc_src, cfg, fourth=apply_regime_changes(tendency, cfg))
    presnap = build_presnap(tendency, cfg)
    score_effects = build_score_effects(tendency, cfg)
    clock = build_clock(window, cfg)

    fg_back = int(cfg.kicking["fg_seasons_back"])
    fg_weights = {season - i: 0.8 ** i for i in range(fg_back + 1)}
    fg_win = _with_weights(D.window_filter(plays, season, through_week, list(fg_weights)), fg_weights)

    era = kickoff_era_seasons(season, cfg, available)
    ko_win = D.window_filter(plays, season, through_week, era).with_columns(w=pl.lit(1.0))
    n_ko = ko_win.filter(pl.col("play_type") == "kickoff").height
    min_ko = int(cfg.kickoff_rules["min_era_kickoffs"])
    if n_ko < min_ko:  # thin era (early season): borrow the previous era
        prev = [s for s in available if s < min(era or [season])]
        if prev:
            era = era + [max(prev)]
            ko_win = D.window_filter(plays, season, through_week, era).with_columns(w=pl.lit(1.0))
    kicking = build_kicking(window, fg_win, ko_win, cfg, window, fg_win, era=kickoff_era(season, cfg))

    # default starter per team: QB with the most dropbacks in the team's latest game in the window
    last = (window.filter(pl.col("qb_id").is_not_null() & (pl.col("call") == "pass"))
            .sort(["season", "week"]).group_by("posteam").agg(pl.col("game_id").last().alias("g")))
    st = (window.filter(pl.col("qb_id").is_not_null() & (pl.col("call") == "pass")).join(last, on="posteam")
          .filter(pl.col("game_id") == pl.col("g")).group_by(["posteam", "qb_id"]).agg(pl.len().alias("n"))
          .sort(["n", "qb_id"], descending=[True, False]).group_by("posteam", maintain_order=True).agg(pl.col("qb_id").first()))
    default_qb = {r["posteam"]: r["qb_id"] for r in st.iter_rows(named=True)}
    names = window.filter(pl.col("passer_player_id").is_not_null()).group_by("passer_player_id").agg(pl.col("passer_player_name").last())
    qb_names = {r["passer_player_id"]: r["passer_player_name"] for r in names.iter_rows(named=True)}

    from .weather import WeatherEffects, fit_effects
    try:
        weather_eff = fit_effects(fg_win)
    except Exception:
        weather_eff = WeatherEffects()

    meta = {
        "season": season, "through_week": through_week, "season_weights": weights,
        "window_seasons": win_seasons, "kickoff_seasons": sorted(era), "fg_seasons": sorted(fg_weights),
        "n_scrimmage_rows": pools.n_rows, "build_seconds": round(time.time() - t0, 2),
        "last_week_in_data": int(window.filter(pl.col("season") == season)["week"].max() or 0)
        if window.filter(pl.col("season") == season).height else None,
    }
    m = SimModel(cfg, season, through_week, pools, playcall, kicking, clock, presnap, teams, meta)
    m.default_qb = default_qb
    m.qb_names = qb_names
    m.weather_eff = weather_eff
    m.score_effects = score_effects
    return m
