"""Sportsbooks' consensus: a second, independent price for every Kalshi contract. READ-ONLY.

The Odds API (free plan, 500 credits a month) returns the main who-wins, point-spread and total lines of about ten
sportsbooks for the whole NFL slate in one request (3 credits). This module

  1. fetches that slate at fixed times before each kickoff, inside a monthly credit budget (`refresh`), and keeps the
     trimmed answer in <data cache>/books_nfl.json with its bookkeeping in books_state.json;
  2. turns one game's lines into a consensus (`consensus`, `for_game`): every book is de-vigged and anchored at its
     OWN point and prices, and the median location across books is kept;
  3. carries that location to any Kalshi strike with a fixed ladder model (`fair_yes`): a bell curve times key-number
     weights for the margin, a plain bell curve for the total. The tables are constants in this file, nothing is
     fitted on the user's PC (`fit_spread_k` is the developer's once-a-season refit).

Network: only `_http_get`, only GET, only to api.the-odds-api.com, and only from `refresh` (the price check) and
`check_key` (the Settings "Save key" button). Opening a page never spends a credit. The key is read from the data
folder's .env / the environment, sent in the x-api-key header (never in the address) and never written anywhere:
the state file holds only a short fingerprint of it. Nothing here places a bet or says what to bet.
"""
from __future__ import annotations

import copy
import datetime as dt
import functools
import hashlib
import json
import math
import os
import statistics
import time
import urllib.parse
from pathlib import Path

UTC = dt.timezone.utc
URL_ODDS = "https://api.the-odds-api.com/v4/sports/americanfootball_nfl/odds"
URL_SPORTS = "https://api.the-odds-api.com/v4/sports"          # free: used to check a key
API_MARKETS = ("h2h", "spreads", "totals")
WINDOW_MINUTES = 30                                            # kickoffs this close together share one set of marks
BASELINE_HOURS = 24                                            # full / lean: at least one look a day
PRICE_BAND = (0.30, 0.70)                                      # a main spread / total line is priced near even

# The shipped settings (config.yaml "books"), so a missing or partial section still works.
DEFAULTS = {
    "enabled": True, "key_env": "ODDS_API_KEY",
    "bookmakers": ["draftkings", "fanduel", "betmgm", "betrivers", "bovada", "betonlineag", "lowvig", "betus",
                   "mybookieag", "pinnacle"],
    "monthly_credits": 500, "reserve_credits": 30,
    "marks_hours": {"full": [24, 6, 2, 0.75], "lean": [6, 0.75], "closing": [0.75]},
    "manual_min_gap_minutes": 15, "min_books": 5, "max_market_age_minutes": 10, "pair_max_gap_minutes": 15,
    "display_max_age_hours": 24, "ml_spread_check": 0.03, "spread_range_points": 10.5, "max_main_spread": 10.5,
    "total_range_points": 9.5, "min_gap": 0.02, "strong_gap": 0.04,
    "model_error": {"moneyline": 0.01, "spread": 0.02, "total": 0.02},
    "big_win_points": 10.5, "big_win_error": 0.05, "timeout": 10,
}

# --------------------------------------------------------------------------------------------------------------------
# Ladder model (design 1.3). Fitted on 2015 through week 15 of 2026 (3,236 games); refit once a season with
# fit_spread_k() and raise LADDER_REV, which is stored with every consensus so old numbers stay tied to their table.
# --------------------------------------------------------------------------------------------------------------------
LADDER_REV = 1
SPREAD_SIGMA = 13.0
TOTAL_SD = 13.2
MARGIN_LO, MARGIN_HI = -70, 80                                 # home margin grid (whole points)
TOTAL_LO, TOTAL_HI = 0, 130                                    # total points grid
SPREAD_K = {                                                   # weight of a final margin of |m| points (1.0 beyond 60)
    0: 0.1308, 1: 0.8471, 2: 0.8884, 3: 2.9117, 4: 0.9179, 5: 0.886, 6: 1.4316, 7: 1.8341, 8: 0.9575, 9: 0.3662,
    10: 1.1309, 11: 0.5149, 12: 0.4848, 13: 0.5632, 14: 1.494, 15: 0.5015, 16: 0.7641, 17: 1.3323, 18: 0.8873,
    19: 0.4683, 20: 0.9358, 21: 1.1179, 22: 0.6319, 23: 0.8683, 24: 1.3203, 25: 0.8884, 26: 0.8386, 27: 0.7381,
    28: 1.6025, 29: 0.609, 30: 0.6526, 31: 1.6923, 32: 0.8067, 33: 0.5436, 34: 1.242, 35: 1.8148, 36: 0.2217,
    37: 1.389, 38: 1.7944, 39: 0.4684, 40: 1.4897, 41: 0.6348, 42: 0.737, 43: 0.8528, 44: 0.689, 45: 0.7789,
    46: 0.8732, 47: 0.6117, 48: 0.6636, 49: 1.1618, 50: 1.2519, 51: 0.7996, 52: 0.8361, 53: 0.8676, 54: 0.8942,
    55: 0.9165, 56: 0.9347, 57: 0.9494, 58: 0.9611, 59: 0.9704, 60: 0.9776,
}
_MK = [(m, SPREAD_K.get(abs(m), 1.0)) for m in range(MARGIN_LO, MARGIN_HI + 1)]
_TS = list(range(TOTAL_LO, TOTAL_HI + 1))


def _spread_w(mu: float, playoff: bool = False) -> list[float]:
    c = -0.5 / (SPREAD_SIGMA * SPREAD_SIGMA)
    w = [k * math.exp(c * (m - mu) * (m - mu)) for m, k in _MK]
    if playoff:
        w[-MARGIN_LO] = 0.0                                    # a playoff game cannot end level
    return w


def _total_w(mu: float) -> list[float]:
    c = -0.5 / (TOTAL_SD * TOTAL_SD)
    return [math.exp(c * (t - mu) * (t - mu)) for t in _TS]


@functools.lru_cache(maxsize=1024)
def _spread_pmf(mu: float, playoff: bool) -> tuple:
    w = _spread_w(mu, playoff)
    s = sum(w)
    return tuple(x / s for x in w)


@functools.lru_cache(maxsize=1024)
def _total_pmf(mu: float) -> tuple:
    w = _total_w(mu)
    s = sum(w)
    return tuple(x / s for x in w)


def spread_pmf(mu: float, playoff: bool = False) -> list[float]:
    """Chance of every home margin from MARGIN_LO to MARGIN_HI (index 0 = -70) for a game located at `mu`."""
    return list(_spread_pmf(float(mu), bool(playoff)))


def total_pmf(mu: float) -> list[float]:
    """Chance of every total from 0 to TOTAL_HI points for a game located at `mu`."""
    return list(_total_pmf(float(mu)))


def _first_above(x: float, lo: int) -> int:
    """Index of the first whole value strictly greater than x on a grid starting at `lo`."""
    return int(math.floor(x + 1e-9)) + 1 - lo


def _gt(p, x: float, lo: int) -> float:
    return sum(p[max(_first_above(x, lo), 0):])


def _eq(p, x: float, lo: int) -> float:
    i = int(round(x)) - lo
    return p[i] if abs(x - round(x)) < 1e-9 and 0 <= i < len(p) else 0.0


def _lt(p, x: float, lo: int) -> float:
    return sum(p[:max(int(math.ceil(x - 1e-9)) - lo, 0)])


def _cover(w, line: float, lo: int) -> float:
    """P(value > line) / (1 - P(value == line)): the chance a bet at `line` wins, given that it is not refunded."""
    return _gt(w, line, lo) / max(sum(w) - _eq(w, line, lo), 1e-300)


def _bisect(f, target: float, lo: float, hi: float, iters: int = 48) -> float:
    for _ in range(iters):                                     # f rises with its argument
        mid = 0.5 * (lo + hi)
        if f(mid) < target:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def anchor_spread(line: float, p: float, playoff: bool = False) -> float:
    """Location `mu` at which the home team, favoured by `line` points (negative = underdog), covers with fair
    chance `p`: P(m > line) / (1 - P(m = line)) = p."""
    return _bisect(lambda mu: _cover(_spread_w(mu, playoff), line, MARGIN_LO), p, line - 45.0, line + 45.0)


def anchor_total(line: float, p: float) -> float:
    """Location `mu` at which 'over `line`' has fair chance `p`."""
    return _bisect(lambda mu: _cover(_total_w(mu), line, TOTAL_LO), p, line - 45.0, line + 45.0)


def spread_over(mu: float, x: float, playoff: bool = False) -> float:
    """P(home margin > x). 'HOME wins by over X' is spread_over(mu, X)."""
    return _gt(_spread_pmf(float(mu), bool(playoff)), x, MARGIN_LO)


def spread_under(mu: float, x: float, playoff: bool = False) -> float:
    """P(home margin < x). 'AWAY wins by over X' is spread_under(mu, -X)."""
    return _lt(_spread_pmf(float(mu), bool(playoff)), x, MARGIN_LO)


def spread_tie(mu: float, playoff: bool = False) -> float:
    return 0.0 if playoff else _spread_pmf(float(mu), False)[-MARGIN_LO]


def spread_win(mu: float, playoff: bool = False) -> float:
    """The home team's chance to win with a tie taken out, as a two-way sportsbook price reads: P(m>0) / (1-P(0))."""
    return _cover(_spread_pmf(float(mu), bool(playoff)), 0.0, MARGIN_LO)


def total_over(mu: float, x: float) -> float:
    """P(total points > x)."""
    return _gt(_total_pmf(float(mu)), x, TOTAL_LO)


# --------------------------------------------------------------------------------------------------------------------
# De-vig: a sportsbook's two prices add to more than 100%; these take its margin out.
# --------------------------------------------------------------------------------------------------------------------
def devig_prop(qa: float, qb: float) -> tuple[float, float]:
    """Proportional: each side keeps its share. Used for spreads and totals (how the ladder table was fitted)."""
    s = qa + qb
    return (qa / s, qb / s) if s > 0 else (0.5, 0.5)


def devig_power(qa: float, qb: float) -> tuple[float, float]:
    """Power method: the k with qa^k + qb^k = 1. Used for who-wins, where the proportional method understates heavy
    favourites (-300/+245 gives 0.7347 here, 0.7213 proportional)."""
    if not (0 < qa < 1 and 0 < qb < 1):
        return devig_prop(qa, qb)
    k = _bisect(lambda k: -(qa ** k + qb ** k), -1.0, 0.05, 20.0, iters=60)
    a, b = qa ** k, qb ** k
    return a / (a + b), b / (a + b)


def _implied(price) -> float | None:
    """Implied chance of a decimal price (2.50 -> 0.40); None for anything that is not a real price."""
    try:
        price = float(price)
    except (TypeError, ValueError):
        return None
    return 1.0 / price if price > 1.0 and math.isfinite(price) else None


# --------------------------------------------------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------------------------------------------------
def _bc(cfg) -> dict:
    raw = {}
    if cfg is not None:
        raw = (getattr(cfg, "raw", cfg) or {}).get("books") or {}
    out = {**DEFAULTS, **raw}
    for k in ("marks_hours", "model_error"):
        out[k] = {**DEFAULTS[k], **(raw.get(k) or {})}
    return out


def _utcnow() -> dt.datetime:
    return dt.datetime.now(UTC)


def _iso(d: dt.datetime) -> str:
    return d.astimezone(UTC).isoformat(timespec="seconds")


def _parse(s) -> dt.datetime | None:
    if not s or not isinstance(s, str):
        return None
    try:
        d = dt.datetime.fromisoformat(s.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=UTC)


def _quantile(xs: list[float], q: float) -> float:
    xs = sorted(xs)
    pos = q * (len(xs) - 1)
    i = int(math.floor(pos))
    return xs[i] + (xs[min(i + 1, len(xs) - 1)] - xs[i]) * (pos - i)


def _kickoff(game: dict) -> dt.datetime | None:
    from .live import kickoff_utc
    return kickoff_utc(game) if game and game.get("gameday") else None


def _is_playoff(game: dict | None) -> bool:
    return bool(game) and str(game.get("game_type") or "REG").upper() not in ("REG", "PRE")


def _dir(cfg) -> Path:
    return cfg.resolve_path(cfg.data["cache_dir"])


def cache_path(cfg) -> Path:
    return _dir(cfg) / "books_nfl.json"


def state_path(cfg) -> Path:
    return _dir(cfg) / "books_state.json"


def _read_json(p: Path) -> dict:
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_json(p: Path, obj: dict) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f"{p.name}.{os.getpid()}.partial")
    tmp.write_text(json.dumps(obj, separators=(",", ":")), encoding="utf-8")
    last = None
    for wait in (0, 0.2, 0.5):                                 # Windows: a reader may hold the old file for a moment
        if wait:
            time.sleep(wait)
        try:
            os.replace(tmp, p)
            return
        except PermissionError as e:
            last = e
    try:
        tmp.unlink()
    except OSError:
        pass
    raise last


# --------------------------------------------------------------------------------------------------------------------
# Consensus per game (design 1.2)
# --------------------------------------------------------------------------------------------------------------------
def match_event(events: list[dict], game: dict) -> dict | None:
    """The feed's event for a schedule game: same two teams (whichever the feed calls home) and a start within
    36 hours of the schedule's kickoff (the same pair can also be listed for a later week)."""
    from .markets import ODDS_NAMES
    pair = {game.get("home_team"), game.get("away_team")}
    ko = _kickoff(game)
    best, best_d = None, None
    for ev in events or []:
        if {ODDS_NAMES.get(ev.get("home_team")), ODDS_NAMES.get(ev.get("away_team"))} != pair:
            continue
        ct = _parse(ev.get("commence_time"))
        d = abs((ct - ko).total_seconds()) if ct and ko else 0.0
        if d <= 36 * 3600 and (best is None or d < best_d):
            best, best_d = ev, d
    return best


def _sub(n: int, need: int) -> dict:
    if n >= need:
        return {"n": n, "ok": True, "why": ""}
    why = "no sportsbook had a fresh line" if n == 0 else \
        f"only {n} sportsbook{'s' if n != 1 else ''} had a fresh line (at least {need} are needed)"
    return {"n": n, "ok": False, "why": why}


def consensus(event: dict | None, fetched_utc, game: dict, cfg=None) -> dict:
    """One game's sportsbook lines as locations of the ladder model, about 400 bytes, saved as mk["books"]:

      {"fetched_utc", "rev", "ok", "why", "home", "away", "playoff",
       "ml":     {"n", "ok", "why", "p_home", "p_home_prop", "q25", "q75"},     # home win chance, ties taken out
       "spread": {"n", "ok", "why", "mu", "mu_q25", "mu_q75", "line"},          # line = points HOME is favoured by
       "total":  {"n", "ok", "why", "mu", "mu_q25", "mu_q75", "line"},
       "tie", "check_ml_spread", "age_max_min", "age_unknown"}

    A book's market counts only when both sides are there with mirrored points, it was updated at most
    books.max_market_age_minutes before the fetch (a suspended line lingers in the feed) and, for spread and total,
    its de-vigged price is between 30% and 70%. Each book is anchored at its own point and prices and the MEDIAN
    location is kept; the quartiles say how far the books disagree. A market with fewer than books.min_books is
    not usable ("ok" false, numbers kept for the record). `fair_yes` turns the locations into contract chances."""
    from .markets import ODDS_NAMES
    bc = _bc(cfg)
    fetched = fetched_utc if isinstance(fetched_utc, dt.datetime) else _parse(fetched_utc)
    home, away = game.get("home_team"), game.get("away_team")
    playoff = _is_playoff(game)
    out = {"fetched_utc": _iso(fetched) if fetched else None, "rev": LADDER_REV, "ok": False, "why": "",
           "home": home, "away": away, "playoff": playoff}
    if not event or fetched is None:
        return {**out, "why": "the sportsbooks had no lines for this game"}
    ko, ct = _kickoff(game), _parse(event.get("commence_time"))
    if (ct and ct <= fetched) or (ko and ko <= fetched):       # after the start the feed carries in-game odds
        return {**out, "why": "the game had already started when the sportsbook lines were taken"}
    need, max_age = int(bc["min_books"]), float(bc["max_market_age_minutes"])
    allowed = set(bc["bookmakers"] or [])
    ml, ml_prop, sp, sp_line, tot, tot_line, ages = [], [], [], [], [], [], []
    age_unknown, seen = False, set()
    for b in event.get("bookmakers") or []:
        if allowed and b.get("key") not in allowed:            # (keeps exchanges such as Kalshi itself out)
            continue
        for m in b.get("markets") or []:
            kind = m.get("key")
            if kind not in API_MARKETS or (b.get("key"), kind) in seen:
                continue
            lu = _parse(m.get("last_update")) or _parse(b.get("last_update"))
            age = None if lu is None else max((fetched - lu).total_seconds() / 60.0, 0.0)
            if age is not None and age > max_age:
                continue
            oc = [o for o in m.get("outcomes") or [] if isinstance(o, dict)]
            pa, mirrored = 0.0, True
            try:
                if kind == "totals":
                    o = {str(x.get("name")).lower(): x for x in oc}
                    qa, qb = _implied(o["over"].get("price")), _implied(o["under"].get("price"))
                    pa, pb = float(o["over"]["point"]), float(o["under"]["point"])
                    mirrored = abs(pa - pb) < 1e-6
                else:
                    o = {ODDS_NAMES.get(x.get("name")): x for x in oc}
                    qa, qb = _implied(o[home].get("price")), _implied(o[away].get("price"))
                    if kind == "spreads":
                        pa, pb = float(o[home]["point"]), float(o[away]["point"])
                        mirrored = abs(pa + pb) < 1e-6
            except (KeyError, TypeError, ValueError):
                continue                                       # one side missing, or no point
            if qa is None or qb is None:
                continue
            if kind == "h2h":
                ml.append(devig_power(qa, qb)[0])
                ml_prop.append(devig_prop(qa, qb)[0])
            else:
                p = devig_prop(qa, qb)[0]
                if not mirrored or not (PRICE_BAND[0] <= p <= PRICE_BAND[1]):
                    continue
                if kind == "spreads":                          # the home team's point is -3 when it is favoured by 3
                    sp.append(anchor_spread(-pa, p, playoff))
                    sp_line.append(-pa)
                else:
                    tot.append(anchor_total(pa, p))
                    tot_line.append(pa)
            seen.add((b.get("key"), kind))
            if age is None:
                age_unknown = True
            else:
                ages.append(age)
    r4 = lambda x: round(float(x), 4)
    out["ml"] = _sub(len(ml), need)
    if ml:
        out["ml"].update(p_home=r4(statistics.median(ml)), p_home_prop=r4(statistics.median(ml_prop)),
                         q25=r4(_quantile(ml, 0.25)), q75=r4(_quantile(ml, 0.75)))
    for name, mus, lines in (("spread", sp, sp_line), ("total", tot, tot_line)):
        out[name] = _sub(len(mus), need)
        if mus:
            out[name].update(mu=round(statistics.median(mus), 3), mu_q25=round(_quantile(mus, 0.25), 3),
                             mu_q75=round(_quantile(mus, 0.75), 3), line=float(statistics.median(lines)))
    # the tie Kalshi pays 50 cents a side on: from the spread location, else from the who-wins price
    tie = None
    if not playoff:
        if sp:
            tie = spread_tie(out["spread"]["mu"])
        elif ml:
            tie = spread_tie(anchor_spread(0.0, min(max(out["ml"]["p_home"], 0.02), 0.98)))
    out["tie"] = 0.0 if playoff else (None if tie is None else r4(tie))
    out["check_ml_spread"] = None
    if out["ml"]["ok"] and out["spread"]["ok"]:
        # How far the win chance the spread implies lies outside what the who-wins prices say. "What they say" is
        # the range between the two de-vig readings (they part by 2 to 3 cents on a heavy favourite, and the
        # ladder's check was made against a reading in between): against the power reading alone, 12% of the
        # consistent closing lines of 10-point favourites since 2019 failed, and 44% beyond; against the range,
        # none and 3%.
        win, lo, hi = spread_win(out["spread"]["mu"], playoff), *sorted((out["ml"]["p_home"], out["ml"]["p_home_prop"]))
        chk = max(lo - win, win - hi, 0.0)
        out["check_ml_spread"] = r4(chk)
        if chk > float(bc["ml_spread_check"]):                 # stale or broken book data, not a Kalshi gap
            why = "the sportsbooks' who-wins and point-spread prices do not fit together, so they are probably out of date"
            for name in ("ml", "spread"):
                out[name].update(ok=False, why=why)
    out["age_max_min"] = round(max(ages), 1) if ages else None
    out["age_unknown"] = age_unknown
    usable = [n for n in ("ml", "spread", "total") if out[n]["ok"]]
    out["ok"] = bool(usable) and not age_unknown
    if age_unknown and usable:
        out["why"] = "the sportsbooks did not say how old their lines are"
    elif not usable:
        out["why"] = next(out[n]["why"] for n in ("spread", "ml", "total") if out[n]["why"])
    return out


def _row_market(row: dict) -> str | None:
    m = row.get("market")
    if m in ("moneyline", "spread", "total"):
        return m
    if row.get("line") is not None:                            # raw game_markets rows carry no "market"
        return "spread" if row.get("team") else "total"
    return "moneyline" if row.get("team") else None


def fair_yes(row: dict, bk: dict | None, playoff: bool | None = None, cfg=None) -> dict:
    """The sportsbooks' fair chance that a Kalshi contract pays YES (NO is always 1 - p).

    `row` is a contract row as markets.sim_probs() / game_markets() build it: "market" moneyline | spread | total;
    moneyline "team" = the team that must win; spread "team" + "line" = "TEAM wins by over LINE"; total "line" =
    "over LINE". `bk` is that game's consensus(); `playoff` defaults to what it recorded.

    Returns {"p", "ok", "why", "err", "disp", "n", "market"}:
      p     the fair chance, or None when the sportsbooks give no number for this contract
      ok    True when the number may be used as the outside price (enough fresh books, the who-wins and spread
            prices fit together, the strike is in the range the ladder was checked on)
      why   plain words when ok is False
      err   the model's own error allowance (books.model_error; who-wins: at least the gap between the two de-vig
            methods)
      disp  how far the books disagree: half the difference of this contract's chance at the quartile books
      n     sportsbooks behind the number

    Tie rule: Kalshi pays 50 cents a side on a tie while sportsbooks refund, so "TEAM wins" is
    p_win x (1 - tie) + tie / 2. Playoff games cannot tie."""
    bc = _bc(cfg)
    kind = _row_market(row)
    out = {"p": None, "ok": False, "why": "", "err": None, "disp": None, "n": 0, "market": kind}
    if not bk or kind is None:
        return {**out, "why": "no sportsbook lines for this game"}
    if bk.get("rev") != LADDER_REV:
        return {**out, "why": "saved with an older version of the sportsbook model"}
    sub = bk.get({"moneyline": "ml"}.get(kind, kind))
    if not sub:
        return {**out, "why": bk.get("why") or "no sportsbook lines for this game"}
    out["n"] = int(sub.get("n") or 0)
    if not sub.get("ok"):
        return {**out, "why": sub.get("why") or bk.get("why") or "no usable sportsbook line"}
    po = bool(bk.get("playoff")) if playoff is None else bool(playoff)
    home, away, team = bk.get("home"), bk.get("away"), row.get("team")
    why = ""
    try:
        if kind == "total":
            x, line = float(row["line"]), float(sub["line"])
            f = lambda mu: total_over(mu, x)
            if abs(x - line) > float(bc["total_range_points"]) + 1e-9:
                why = f"more than {float(bc['total_range_points']):g} points from the sportsbooks' total of {line:g}"
        elif team not in (home, away) or home == away:
            return {**out, "why": "this contract's team is not in the game the sportsbooks priced"}
        elif kind == "spread":
            x, line = float(row["line"]), float(sub["line"])
            xh = x if team == home else -x                     # the strike on the home-margin scale
            f = (lambda mu: spread_over(mu, x, po)) if team == home else (lambda mu: spread_under(mu, -x, po))
            if abs(line) > float(bc["max_main_spread"]) + 1e-9:
                why = (f"the sportsbooks' point spread is {abs(line):g}, bigger than "
                       f"{float(bc['max_main_spread']):g}, where this comparison has not been checked")
            elif abs(xh - line) > float(bc["spread_range_points"]) + 1e-9:
                why = f"more than {float(bc['spread_range_points']):g} points from the sportsbooks' point spread"
        else:
            tie = 0.0 if po else float(bk.get("tie") or 0.0)
            side = (lambda ph: ph if team == home else 1.0 - ph)
            g = lambda ph: side(ph) * (1.0 - tie) + 0.5 * tie
            out["p"] = g(float(sub["p_home"]))
            out["err"] = max(float(bc["model_error"]["moneyline"]), abs(float(sub["p_home"]) - float(sub["p_home_prop"])))
            out["disp"] = abs(g(float(sub["q75"])) - g(float(sub["q25"]))) / 2.0
        if kind != "moneyline":
            out["p"] = f(float(sub["mu"]))
            out["err"] = float(bc["model_error"][kind])
            # "TEAM wins by 10.5 or more": on the 2026 season the ladder sat about 2.5 cents above Kalshi on these
            # every week, and nearly every gap it showed was that standing difference (DECISIONS.md, "How often
            # Kalshi and the sportsbooks differ"). Until it is known which of the two is right, such a contract
            # needs a much bigger gap.
            if kind == "spread" and float(row["line"]) >= float(bc["big_win_points"]) - 1e-9:
                out["err"] = max(out["err"], float(bc["big_win_error"]))
            out["disp"] = abs(f(float(sub["mu_q75"])) - f(float(sub["mu_q25"]))) / 2.0
    except (KeyError, TypeError, ValueError):
        return {**out, "p": None, "err": None, "disp": None, "why": "the sportsbook numbers for this game are incomplete"}
    if not why and bk.get("age_unknown"):
        why = "the sportsbooks did not say how old their lines are"
    return {**out, "ok": not why, "why": why}


_MEMO: dict = {}


def _cache(cfg) -> dict:
    """books_nfl.json, re-read only when the file changed."""
    p = cache_path(cfg)
    try:
        st = p.stat()
    except OSError:
        return {}
    key = (str(p), st.st_mtime_ns, st.st_size)
    if _MEMO.get("key") != key:
        _MEMO.clear()
        _MEMO.update(key=key, data=_read_json(p), games={})
    return _MEMO["data"]


def for_game(cfg, game: dict, now: dt.datetime | None = None) -> dict | None:
    """The saved sportsbook consensus for one schedule game, from the cache file: NO network, safe on any page.
    None when the comparison is switched off, nothing was ever fetched, or the lines are older than
    books.display_max_age_hours; otherwise consensus() (its "ok"/"why" say whether and why not it is usable)."""
    bc = _bc(cfg)
    if not bc["enabled"]:
        return None
    data = _cache(cfg)
    fetched = _parse(data.get("fetched_utc"))
    if fetched is None:
        return None
    if ((now or _utcnow()) - fetched).total_seconds() > float(bc["display_max_age_hours"]) * 3600:
        return None
    key = json.dumps([game.get("game_id"), game.get("home_team"), game.get("away_team"), game.get("gameday"),
                      game.get("gametime"), game.get("game_type"), bc], sort_keys=True, default=str)
    memo = _MEMO.setdefault("games", {})
    if key not in memo:
        events = [e for e in data.get("events") or [] if isinstance(e, dict)]
        memo[key] = consensus(match_event(events, game), fetched, game, cfg)
    return copy.deepcopy(memo[key])


# --------------------------------------------------------------------------------------------------------------------
# Fetch, inside a monthly credit budget (design 1.1)
# --------------------------------------------------------------------------------------------------------------------
_STATE0 = {"last_ok_utc": "", "last_try_utc": "", "fails": 0, "remaining": None, "used": None, "last_cost": None,
           "month": "", "spent_est": 0, "key_tag": "", "error": "", "error_kind": "", "retry_utc": "", "fail_utc": []}

MSG_NO_KEY = "Sportsbook comparison is off. Add a free key under Settings → Sportsbooks."
MSG_OFF = "Sportsbook comparison is switched off. It is turned on under Settings → Config → books → enabled."
MSG_KEY = "The Odds API did not accept the key. Enter it again under Settings → Sportsbooks."
MSG_QUOTA = "This month's free sportsbook lookups are used up. They start again on the 1st."
MSG_RATE = "The Odds API asked GridSim to slow down. It will look again in about an hour."
MSG_NET = ("GridSim could not reach The Odds API (no internet, or no usable answer). "
           "The sportsbook lines saved before are kept.")
MSG_DISK = "GridSim could not save the sportsbook lines (disk full, or the folder cannot be written)."


def _http_get(url: str, key: str, timeout: float = 10) -> tuple[int, dict, bytes]:
    """The ONE place this module touches the network (tests replace it). A plain GET with the key in the x-api-key
    header. Returns (status, headers with lower-case names, body) for any HTTP answer, error codes included;
    raises only when there is no answer at all (no internet, timeout)."""
    import urllib.error
    import urllib.request
    req = urllib.request.Request(url, method="GET", headers={
        "x-api-key": key, "User-Agent": "gridsim (read-only)", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return int(r.status), {k.lower(): v for k, v in r.headers.items()}, r.read()
    except urllib.error.HTTPError as e:
        try:
            body = e.read()
        except Exception:
            body = b""
        return int(e.code), {k.lower(): v for k, v in (e.headers.items() if e.headers else [])}, body


def api_key(cfg=None) -> str | None:
    """The Odds API key from the data folder's .env (or the environment, which wins), or None."""
    from .notify import load_env
    v = (load_env().get(_bc(cfg)["key_env"]) or "").strip()
    return v or None


def _tag(key: str | None) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:8] if key else ""


def _scrub(text, key: str | None, n: int = 160) -> str:
    """One line of someone else's text, cut short, with the key taken out should it ever be echoed back."""
    t = " ".join(str(text or "").split())
    if key:
        t = t.replace(key, "(key)")
    return t if len(t) <= n else t[:n] + " …"


def _state(cfg, key: str | None, now: dt.datetime) -> dict:
    """The bookkeeping as it applies to THIS key and THIS month: another key starts clean (errors and credit counts
    belong to the old one), and a new month starts with a full allowance until the API's own counters say otherwise."""
    st = {**_STATE0, **_read_json(state_path(cfg))}
    st["fail_utc"] = [t for t in st.get("fail_utc") or [] if isinstance(t, str)]
    if key and st["key_tag"] != _tag(key):
        st.update(key_tag=_tag(key), error="", error_kind="", retry_utc="", fail_utc=[], fails=0,
                  remaining=None, used=None, spent_est=0, month="")
    if st["month"] != now.strftime("%Y-%m"):
        st.update(month=now.strftime("%Y-%m"), remaining=None, used=None, spent_est=0)
        if st["error_kind"] == "quota":
            st.update(error="", error_kind="", retry_utc="")
    return st


def _int(x) -> int | None:
    try:
        return int(float(x))
    except (TypeError, ValueError):
        return None


def _cost(bc: dict, st: dict) -> int:
    """Credits one slate fetch costs: what the API charged last time, else its documented rule (one per market per
    group of ten bookmakers)."""
    c = _int(st.get("last_cost"))
    return c if c and c > 0 else len(API_MARKETS) * max(1, math.ceil(len(bc["bookmakers"] or []) / 10))


def _credits_left(bc: dict, st: dict) -> int:
    r = _int(st.get("remaining"))
    return r if r is not None else max(int(bc["monthly_credits"]) - int(st.get("spent_est") or 0), 0)


def _month_end(now: dt.datetime) -> dt.datetime:
    y, m = (now.year + 1, 1) if now.month == 12 else (now.year, now.month + 1)
    return dt.datetime(y, m, 1, tzinfo=UTC)


def _windows(games: list[dict] | None, now: dt.datetime) -> list[dt.datetime]:
    """Kickoffs still to come, earliest first, with kickoffs within 30 minutes of a window's first one merged into it."""
    kos = sorted(k for k in (_kickoff(g) for g in games or [] if g.get("home_score") is None) if k and k > now)
    out: list[dt.datetime] = []
    for k in kos:
        if not out or (k - out[-1]).total_seconds() > WINDOW_MINUTES * 60:
            out.append(k)
    return out


def _fetches_left(bc: dict, level: str, now: dt.datetime, last: dt.datetime | None, games: list[dict]) -> int:
    """How many fetches `level` still makes before the 1st of next month, counted from the kickoffs themselves:
    every mark of every kickoff window, plus the once-a-day look (full / lean) in the gaps between them."""
    end, day = _month_end(now), dt.timedelta(hours=BASELINE_HOURS)
    wins = _windows(games, now)
    marks = [k - dt.timedelta(hours=float(h)) for k in wins for h in bc["marks_hours"].get(level) or []]
    times = sorted({max(t, now) for t in marks if t < end and not (last and last >= t)})   # passed marks: one fetch now
    n = len(times)
    if level != "closing" and wins:
        stop = min(end, wins[-1])                              # no daily look once the last game has kicked off
        prev = max(last, now - day) if last else now - day     # never fetched: the daily look is due now
        for t in [x for x in times if x < stop] + [stop]:
            gap = (t - prev).total_seconds()
            if gap > 0:
                n += math.ceil(gap / day.total_seconds()) - 1  # daily looks strictly between two fetches
            prev = max(prev, t)
    return n


def _level(bc: dict, st: dict, now: dt.datetime, games: list[dict]) -> str:
    spare = _credits_left(bc, st) - int(bc["reserve_credits"])
    cost, last = _cost(bc, st), _parse(st.get("last_ok_utc"))
    for level in ("full", "lean"):
        if _fetches_left(bc, level, now, last, games) * cost <= spare:
            return level
    return "closing" if spare >= cost else "paused"            # closing: as many last looks as the credits allow


def plan_level(cfg, now: dt.datetime | None = None, games: list[dict] | None = None, state: dict | None = None) -> str:
    """full | lean | closing | paused: the richest schedule of looks whose credits for the rest of this month fit in
    what is left after books.reserve_credits. `games` are the games still to be played (default: from the saved
    schedule file); the cost per look is what the API charged last time."""
    now = now or _utcnow()
    st = state if state is not None else _state(cfg, api_key(cfg), now)
    return _level(_bc(cfg), st, now, _season_games(cfg, now) if games is None else games)


_SCHED: dict = {}


def _season_games(cfg, now: dt.datetime) -> list[dict]:
    """Unplayed games of the current season straight from the saved schedule file (never downloads)."""
    p = _dir(cfg) / "schedules.parquet"
    try:
        st = p.stat()
    except OSError:
        return []
    from .data import current_season
    season = current_season(now.date())
    key = (str(p), st.st_mtime_ns, st.st_size, season)
    if _SCHED.get("key") != key:
        try:
            import polars as pl
            df = pl.read_parquet(p, columns=["game_id", "season", "week", "game_type", "gameday", "gametime",
                                             "home_team", "away_team", "home_score"])
            rows = list(df.filter((pl.col("season") == season) & pl.col("home_score").is_null()).iter_rows(named=True))
        except Exception:
            rows = []
        _SCHED.clear()
        _SCHED.update(key=key, rows=rows)
    return _SCHED["rows"]


def _week_games(cfg, now: dt.datetime) -> list[dict]:
    """This week's slate as api.week_slate picks it (the first week with an unplayed game), without a download."""
    rows = _season_games(cfg, now)
    if not rows:
        return []
    wk = min(int(r["week"]) for r in rows)
    return [r for r in rows if int(r["week"]) == wk]


def _blocked(st: dict, now: dt.datetime) -> str | None:
    """Why no request may be made right now, whatever is due."""
    if st.get("error_kind") == "key":
        return "key"                                           # until another key is saved
    retry = _parse(st.get("retry_utc"))
    if retry and retry > now:
        return st.get("error_kind") or "wait"
    recent = [t for t in (_parse(x) for x in st.get("fail_utc") or []) if t and 0 <= (now - t).total_seconds() < 3600]
    return "failures" if len(recent) >= 3 else None            # no internet etc.: at most 3 tries an hour


def _due(bc: dict, st: dict, now: dt.datetime, games: list[dict], level: str, manual: bool = False) -> str | None:
    if level == "paused" or _blocked(st, now):
        return None
    wins = _windows(games, now)
    if not wins:
        return None                                            # nothing coming up (offseason): spend nothing
    last = _parse(st.get("last_ok_utc"))
    if manual and level == "full" and (last is None or
                                       (now - last).total_seconds() >= float(bc["manual_min_gap_minutes"]) * 60):
        return "manual"
    for k in wins:
        for h in bc["marks_hours"].get(level) or []:
            t = k - dt.timedelta(hours=float(h))
            if t <= now and (last is None or last < t):
                return f"{float(h):g} h before the {_iso(k)} kickoff"
    if level != "closing" and (last is None or (now - last).total_seconds() >= BASELINE_HOURS * 3600):
        return "daily"
    return None


def fetch_due(cfg, now: dt.datetime | None = None, games: list[dict] | None = None, manual: bool = False,
              month_games: list[dict] | None = None) -> str | None:
    """The reason a fetch is due now, or None. NO network.

    `games` is this week's slate (default: from the saved schedule). A fetch is due when a mark (books.marks_hours
    of the current plan level, hours before a kickoff window) has passed since the last good fetch and that kickoff
    is still ahead; one fetch covers every passed mark. Levels full and lean also look once a day. `manual` (the
    "Scan now" button) adds a fetch at level full, at most every books.manual_min_gap_minutes. Never due without a
    key, without a game coming up, after the key was refused (until another key is saved) or while waiting after
    an error. `month_games` (default: the saved schedule) are the games the month's budget is counted from."""
    bc = _bc(cfg)
    if not bc["enabled"]:
        return None
    key = api_key(cfg)
    if not key:
        return None
    now = now or _utcnow()
    games = _week_games(cfg, now) if games is None else games
    if month_games is None:
        month_games = _season_games(cfg, now) or games
    st = _state(cfg, key, now)
    return _due(bc, st, now, games, _level(bc, st, now, month_games), manual)


def _trim(ev: dict, allowed: set | None = None) -> dict:
    """What consensus() reads of one event, nothing else (titles and links are dropped, and so is any book that was
    not asked for)."""
    books = []
    for b in ev.get("bookmakers") or []:
        if not isinstance(b, dict) or (allowed and b.get("key") not in allowed):
            continue
        mks = [{"key": m.get("key"), "last_update": m.get("last_update"),
                "outcomes": [{k: o[k] for k in ("name", "price", "point") if k in o}
                             for o in m.get("outcomes") or [] if isinstance(o, dict)]}
               for m in b.get("markets") or [] if isinstance(m, dict) and m.get("key") in API_MARKETS]
        books.append({"key": b.get("key"), "last_update": b.get("last_update"), "markets": mks})
    return {"id": ev.get("id"), "commence_time": ev.get("commence_time"), "home_team": ev.get("home_team"),
            "away_team": ev.get("away_team"), "bookmakers": books}


def _api_error(body: bytes) -> tuple[str, str]:
    """(error_code, message) of the API's JSON error body; empty strings when it is something else."""
    try:
        d = json.loads(body)
        return (str(d.get("error_code") or ""), str(d.get("message") or "")) if isinstance(d, dict) else ("", "")
    except (ValueError, TypeError):
        return "", ""


def _is_quota(code: str, message: str) -> bool:
    c = code.upper()
    if c:
        return "USAGE" in c or "QUOTA" in c or "CREDIT" in c
    m = message.lower()
    return "quota" in m or "usage credit" in m or "usage limit" in m


def _quota_headers(st: dict, headers: dict) -> int | None:
    """Store the API's own counters when it sent them; returns what the last call cost, if it said."""
    rem, used = _int(headers.get("x-requests-remaining")), _int(headers.get("x-requests-used"))
    if rem is not None:
        st["remaining"] = rem
    if used is not None:
        st["used"] = used
    return _int(headers.get("x-requests-last"))


def _fail(st: dict, now: dt.datetime, kind: str, message: str, retry: dt.datetime | None = None) -> None:
    recent = [t for t in st.get("fail_utc") or [] if (p := _parse(t)) and 0 <= (now - p).total_seconds() < 3600]
    st.update(fails=int(st.get("fails") or 0) + 1, error=message, error_kind=kind,
              retry_utc=_iso(retry) if retry else "", fail_utc=(recent + [_iso(now)])[-5:])


def refresh(cfg, now: dt.datetime | None = None, games: list[dict] | None = None, manual: bool = False) -> dict:
    """Fetch the slate's sportsbook lines if a fetch is due (see fetch_due) and save them. Called by the price check
    only, never by a page. Never raises. Returns {"fetched": bool, "reason": str | None, "error": str, ...}; when
    fetched also "events", "cost" and "remaining"."""
    try:
        return _refresh(cfg, now, games, manual)
    except Exception as e:                                     # a full disk, a broken state file: the scan goes on
        return {"fetched": False, "reason": None, "error": f"sportsbook lines not updated ({type(e).__name__})"}


def _refresh(cfg, now, games, manual) -> dict:
    out = {"fetched": False, "reason": None, "error": ""}
    bc = _bc(cfg)
    key = api_key(cfg) if bc["enabled"] else None
    if not key:
        return out
    clock = now is None
    now = now or _utcnow()
    games = _week_games(cfg, now) if games is None else games
    month_games = _season_games(cfg, now) or games
    if not fetch_due(cfg, now, games, manual, month_games):
        return out
    from . import userdata
    with userdata.file_lock(state_path(cfg), timeout=float(bc["timeout"]) + 20):
        # the scheduled price check and the app's own can run together: whoever comes second finds it done
        st = _state(cfg, key, now)
        reason = _due(bc, st, now, games, _level(bc, st, now, month_games), manual)
        if not reason:
            return out
        out["reason"] = reason
        url = URL_ODDS + "?" + urllib.parse.urlencode(
            {"bookmakers": ",".join(bc["bookmakers"]), "markets": ",".join(API_MARKETS), "oddsFormat": "decimal",
             "dateFormat": "iso"}, safe=",")
        st["last_try_utc"] = _iso(now)
        _write_json(state_path(cfg), st)                       # no request that cannot be written down afterwards:
        status, headers, body, data = None, {}, b"", None      # a full disk must not spend a look at every price check
        try:
            status, headers, body = _http_get(url, key, timeout=float(bc["timeout"]))
            if status == 200:
                data = json.loads(body)
                if not isinstance(data, list):
                    data = None
        except Exception:                                      # no internet, timeout, an answer that is not JSON
            data = None
        if clock:
            now = _utcnow()                                    # the lines are as of the answer, not of the wait before
        if status == 200 and data is not None:
            events = [_trim(e, set(bc["bookmakers"] or [])) for e in data if isinstance(e, dict)]
            charged = _quota_headers(st, headers)
            cost = charged if charged is not None else (_cost(bc, st) if events else 0)   # an empty answer is free
            if cost > 0:
                st["last_cost"] = cost
            st["spent_est"] = int(st.get("spent_est") or 0) + cost
            try:
                _write_json(cache_path(cfg), {"fetched_utc": _iso(now), "events": events})
            except OSError:
                _fail(st, now, "disk", MSG_DISK)
                out["error"] = MSG_DISK
            else:
                st.update(last_ok_utc=_iso(now), fails=0, error="", error_kind="", retry_utc="", fail_utc=[])
                out.update(fetched=True, events=len(events), cost=cost, remaining=_credits_left(bc, st))
        else:
            code, msg = _api_error(body) if status not in (None, 200) else ("", "")
            _quota_headers(st, headers)
            if status is None or status == 200 or status >= 500 or status < 400:
                _fail(st, now, "network", MSG_NET)
            elif _is_quota(code, msg):
                # (The API documents this as a 401 with OUT_OF_USAGE_CREDITS.) Its month may turn a little after
                # ours, so in the first two days look again soon instead of writing the whole month off.
                if now.day <= 2:
                    st["remaining"] = None
                    _fail(st, now, "quota", MSG_QUOTA, now + dt.timedelta(hours=6))
                else:
                    st["remaining"] = 0
                    _fail(st, now, "quota", MSG_QUOTA, _month_end(now))
            elif status in (401, 403):
                _fail(st, now, "key", MSG_KEY)
            elif status == 429:
                _fail(st, now, "rate", MSG_RATE, now + dt.timedelta(hours=1))
            else:
                said = _scrub(msg, key)
                _fail(st, now, "http", f"The Odds API answered with an error ({status}{': ' + said if said else ''}). "
                                       "GridSim will look again in about 6 hours.", now + dt.timedelta(hours=6))
            out["error"] = st["error"]
        _write_json(state_path(cfg), st)
    return out


def check_key(key: str, cfg=None, timeout: float | None = None) -> dict:
    """Ask The Odds API whether it accepts `key`, with its free list-of-sports call (no credit spent). For the
    Settings "Save key" button only. Never raises. Returns {"ok", "status", "message", "remaining", "used"}:
    ok True = accepted, False = refused, None = could not be checked (no internet...). With `cfg`, an accepted key's
    credit counters are saved so the pages can show them at once."""
    out = {"ok": None, "status": None, "message": "", "remaining": None, "used": None}
    key = (key or "").strip()
    if not key or any(ch.isspace() for ch in key):
        return {**out, "ok": False, "message": "That is not a key: it is empty or has a space in it."}
    if not (key.isascii() and key.isprintable()):      # (it could not even be sent: not "no internet")
        return {**out, "ok": False, "message": "That is not a key: it has a character in it that a key cannot have "
                "(for example a curly quotation mark or an invisible character). Copy it again, without anything "
                "around it."}
    try:
        status, headers, body = _http_get(URL_SPORTS, key, timeout=float(timeout or _bc(cfg)["timeout"]))
    except Exception:
        return {**out, "message": "GridSim could not reach The Odds API to check the key (no internet, or it did not "
                                  "answer). Nothing was changed."}
    out["status"] = status
    out["remaining"], out["used"] = _int(headers.get("x-requests-remaining")), _int(headers.get("x-requests-used"))
    code, msg = _api_error(body) if status != 200 else ("", "")
    if status == 200:
        out.update(ok=True, message="The Odds API accepted the key.")
    elif _is_quota(code, msg):
        out.update(ok=True, remaining=0, message="The Odds API knows this key, but its lookups for this month are used up.")
    elif status in (401, 403):
        out.update(ok=False, message="The Odds API did not accept this key. Copy it again from the e-mail The Odds API "
                                     "sent you.")
    else:
        said = _scrub(msg, key)
        return {**out, "message": f"The Odds API answered with an error ({status}{': ' + said if said else ''}), so "
                                  "the key could not be checked."}
    if cfg is not None and out["ok"]:
        try:
            from . import userdata
            now = _utcnow()
            with userdata.file_lock(state_path(cfg), timeout=5):
                st = _state(cfg, key, now)
                _quota_headers(st, headers)
                if status != 200:
                    st["remaining"] = 0
                elif st.get("error_kind") in ("key", "http", "rate"):
                    st.update(error="", error_kind="", retry_utc="", fail_utc=[], fails=0)
                _write_json(state_path(cfg), st)
        except Exception:
            pass
    return out


def _local(d: dt.datetime, now: dt.datetime) -> str:
    """'Sun 12:01 PM' on this PC's clock (the weekday only when it is not today)."""
    loc, today = d.astimezone(), now.astimezone().date()
    t = loc.strftime("%I:%M %p").lstrip("0")
    return t if loc.date() == today else f"{loc.strftime('%a')} {t}"


def _next_fetch(bc: dict, st: dict, now: dt.datetime, games: list[dict], level: str):
    """About when the next fetch is planned (None: not planned)."""
    if level == "paused" or st.get("error_kind") == "key":
        return None
    wins = _windows(games, now)
    if not wins:
        return None
    if _due(bc, st, now, games, level):
        return now
    last = _parse(st.get("last_ok_utc"))
    cands = [k - dt.timedelta(hours=float(h)) for k in wins for h in bc["marks_hours"].get(level) or []]
    cands = [t for t in cands if t > now]
    if level != "closing" and last:
        cands.append(last + dt.timedelta(hours=BASELINE_HOURS))
    retry = _parse(st.get("retry_utc"))
    cands = [max(t, retry) if retry and retry > now else t for t in cands if t > now]
    return min(cands) if cands else None


def status(cfg, now: dt.datetime | None = None, games: list[dict] | None = None) -> dict:
    """Everything a page shows about the sportsbook comparison. NO network, and nothing secret: of the key only its
    last 3 characters.

      {"enabled", "has_key", "key_tail", "key_from_environment", "fetched_utc", "age_minutes", "events", "books",
       "remaining", "remaining_known", "monthly", "used", "last_cost", "level", "next_utc", "last_try_utc",
       "error", "error_kind", "message"}

    "message" is one ready plain-English line; "level" is full | lean | closing | paused | off."""
    bc = _bc(cfg)
    now = now or _utcnow()
    key = api_key(cfg)
    out = {"enabled": bool(bc["enabled"]), "has_key": bool(key),
           "key_tail": key[-3:] if key and len(key) >= 12 else "",
           "key_from_environment": bool(os.environ.get(bc["key_env"], "").strip()),
           "fetched_utc": None, "age_minutes": None, "events": 0, "books": 0, "remaining": None,
           "remaining_known": False, "monthly": int(bc["monthly_credits"]), "used": None, "last_cost": None,
           "level": "off", "next_utc": None, "last_try_utc": None, "error": "", "error_kind": "", "message": ""}
    if not out["enabled"]:
        return {**out, "message": MSG_OFF}
    if not key:
        return {**out, "message": MSG_NO_KEY}
    try:
        st = _state(cfg, key, now)
        data = _cache(cfg)
        fetched = _parse(data.get("fetched_utc"))
        events = [e for e in data.get("events") or [] if isinstance(e, dict)]
        names = {b.get("key") for e in events for b in e.get("bookmakers") or [] if b.get("markets")}
        games = _week_games(cfg, now) if games is None else games
        month_games = _season_games(cfg, now) or games
        level = _level(bc, st, now, month_games)
        nxt = _next_fetch(bc, st, now, games, level)
        known = _int(st.get("remaining")) is not None
        used = _int(st.get("used"))
        out.update(fetched_utc=_iso(fetched) if fetched else None,
                   age_minutes=round((now - fetched).total_seconds() / 60.0, 1) if fetched else None,
                   events=len(events), books=len(names), remaining=_credits_left(bc, st), remaining_known=known,
                   monthly=(_int(st["remaining"]) + used) if known and used is not None else int(bc["monthly_credits"]),
                   used=used, last_cost=_cost(bc, st), level=level, next_utc=_iso(nxt) if nxt else None,
                   last_try_utc=st.get("last_try_utc") or None, error=st.get("error") or "",
                   error_kind=st.get("error_kind") or "")
    except Exception as e:
        return {**out, "error": f"sportsbook status not readable ({type(e).__name__})", "error_kind": "state",
                "message": "GridSim could not read its notes about the sportsbook lookups."}
    credits = (f"{out['remaining']} of {out['monthly']} free lookup credits left this month"
               + ("" if known else " (GridSim's own count)") + f"; one look costs {out['last_cost']}")
    if out["error_kind"] in ("key", "quota"):
        msg = out["error"]
    else:
        parts = [f"Sportsbooks last read {_local(fetched, now)}" if fetched else "No sportsbook lines yet",
                 f"{out['books']} sportsbook{'s' if out['books'] != 1 else ''}" if fetched else "", credits]
        if level == "paused":
            parts.append("paused until the 1st to stay inside the free credits")
        elif nxt is None:
            parts.append("no game coming up, so no look is planned")
        else:
            parts.append("next look with the next price check" if nxt <= now else f"next look about {_local(nxt, now)}")
            if level != "full":
                parts.append({"lean": "fewer looks per game, to stay inside the free credits",
                              "closing": "only the last look before each kickoff, to stay inside the free credits"}[level])
        msg = " · ".join(p for p in parts if p)
        if out["error"]:
            msg += ". " + out["error"]
    return {**out, "message": msg}


# --------------------------------------------------------------------------------------------------------------------
# Self-check (the Windows smoke test runs it: no network, no key, no .env)
# --------------------------------------------------------------------------------------------------------------------
def _sample_event(fetched: dt.datetime) -> tuple[dict, dict]:
    """A small made-up slate entry (six books, decimal prices) and its schedule game, kicking off the next day."""
    ko = (fetched + dt.timedelta(days=1)).replace(hour=18, minute=0, second=0, microsecond=0)
    lu = _iso(fetched - dt.timedelta(minutes=1)).replace("+00:00", "Z")
    h, a = "Kansas City Chiefs", "Detroit Lions"
    mk = lambda key, oc: {"key": key, "last_update": lu, "outcomes": oc}
    books = []
    for i, (pt, hp, ap) in enumerate([(-3.0, 1.95, 1.87), (-3.0, 1.91, 1.91), (-3.0, 1.93, 1.89), (-2.5, 1.83, 2.0),
                                      (-3.5, 2.02, 1.82), (-3.0, 1.9, 1.92)]):
        books.append({"key": DEFAULTS["bookmakers"][i], "last_update": lu, "markets": [
            mk("h2h", [{"name": a, "price": 2.45}, {"name": h, "price": 1.58}]),
            mk("spreads", [{"name": a, "price": ap, "point": -pt}, {"name": h, "price": hp, "point": pt}]),
            mk("totals", [{"name": "Over", "price": 1.91, "point": 44.5}, {"name": "Under", "price": 1.91, "point": 44.5}])]})
    et = ko.astimezone(dt.timezone(dt.timedelta(hours=-5)))     # close enough to Eastern for a 36-hour match window
    game = {"game_id": "selfcheck", "home_team": "KC", "away_team": "DET", "game_type": "REG",
            "gameday": et.strftime("%Y-%m-%d"), "gametime": et.strftime("%H:%M")}
    return {"id": "selfcheck", "commence_time": _iso(ko), "home_team": h, "away_team": a, "bookmakers": books}, game


def self_check() -> dict:
    """The ladder's test vectors and a small built-in sample through the whole chain. No network, no key, no file.
    Returns {"ok": bool, "failed": [names], "checks": {name: value}}."""
    checks: dict = {}
    failed: list[str] = []

    def near(name, got, want, tol=6e-4):
        checks[name] = round(float(got), 4)
        if not abs(got - want) <= tol:
            failed.append(f"{name}: {got:.4f}, expected {want:.4f}")

    try:
        mu = anchor_spread(3.0, 0.5)
        near("spread 3 mu", mu, 3.447, 2e-3)
        near("spread 3 win", spread_win(mu), 0.5972)
        near("spread 3 tie", spread_tie(mu), 0.0038)
        for x, want in ((3.5, 0.4564), (2.5, 0.5436), (7.5, 0.3076), (-3.5, 0.7241)):
            near(f"spread 3 over {x:g}", spread_over(mu, x), want)
        near("spread -3 win", spread_win(anchor_spread(-3.0, 0.5)), 0.4028)
        near("spread pmf sum", sum(spread_pmf(mu)), 1.0, 1e-9)
        mt = anchor_total(44.5, 0.5)
        near("total 44.5 over 47.5", total_over(mt, 47.5), 0.4101)
        near("total 44.5 over 41.5", total_over(mt, 41.5), 0.5899)
        near("total 47 over 50", total_over(anchor_total(47.0, 0.5), 50.0), 0.3954)
        near("devig even", devig_power(1 / 1.909, 1 / 1.909)[0], 0.5)
        near("devig -300/+245", devig_power(0.75, 100 / 345)[0], 0.7347)
        fetched = dt.datetime(2026, 12, 19, 17, 0, tzinfo=UTC)
        ev, game = _sample_event(fetched)
        bk = consensus(ev, fetched, game, None)
        checks["sample ok"] = bool(bk["ok"])
        checks["sample books"] = [bk[k]["n"] for k in ("ml", "spread", "total")]
        if not bk["ok"] or checks["sample books"] != [6, 6, 6]:
            failed.append(f"sample consensus: {bk.get('why')!r} {checks['sample books']}")
        fy = fair_yes({"market": "spread", "team": "KC", "line": 3.5}, bk)
        fn = fair_yes({"market": "spread", "team": "DET", "line": 3.5}, bk)
        fw = fair_yes({"market": "moneyline", "team": "KC"}, bk)
        ft = fair_yes({"market": "total", "line": 47.5}, bk)
        for name, f in (("sample KC by 3.5+", fy), ("sample DET by 3.5+", fn), ("sample KC wins", fw), ("sample over 47.5", ft)):
            checks[name] = None if f["p"] is None else round(f["p"], 4)
            if not f["ok"] or not 0.0 < f["p"] < 1.0:
                failed.append(f"{name}: {f}")
        if not failed and not (fn["p"] < fy["p"] < fw["p"] and 0.35 < ft["p"] < 0.47 and 0.58 < fw["p"] < 0.66):
            failed.append("sample numbers out of order")
    except Exception as e:
        failed.append(f"{type(e).__name__}: {e}")
    return {"ok": not failed, "failed": failed, "checks": checks}


# --------------------------------------------------------------------------------------------------------------------
# Developer only: the once-a-season refit of SPREAD_K (never run on the user's PC)
# --------------------------------------------------------------------------------------------------------------------
def fit_spread_k(sched, sigma: float = SPREAD_SIGMA, since: int = 2015, lam: float = 10.0, iters: int = 6) -> dict:
    """Refit the key-number weights from finished games: {|margin|: weight} for 0..MARGIN_HI.

    `sched` is the schedule table (polars, nflverse columns). Games from `since` on with a result and closing lines
    are put in favourite orientation and anchored at their closing spread and its two prices (even when the prices
    are missing). Starting from 1, repeat `iters` times: weight[a] *= (games that ended |margin| = a + lam) /
    (games the model expected there + lam), +a and -a pooled. After a refit: paste the table into SPREAD_K and
    raise LADDER_REV."""
    import numpy as np
    import polars as pl
    df = sched.filter(pl.col("result").is_not_null() & pl.col("spread_line").is_not_null()
                      & pl.col("total_line").is_not_null() & (pl.col("season") >= since))
    S, M = df["spread_line"].cast(pl.Float64).to_numpy(), df["result"].cast(pl.Float64).to_numpy()
    f = np.where(S < 0, -1.0, 1.0)                             # favourite orientation (pick'em: home)
    line, v = np.abs(S), M * f

    def a2p(col):
        a = df[col].cast(pl.Float64).to_numpy()
        with np.errstate(invalid="ignore", divide="ignore"):
            return np.where(a < 0, -a / (-a + 100.0), 100.0 / (a + 100.0))

    ph, pa = a2p("home_spread_odds"), a2p("away_spread_odds")
    pc = ph / (ph + pa)
    pc = np.where(f > 0, pc, 1 - pc)
    pc = np.where(np.isfinite(pc), pc, 0.5)
    x = np.arange(MARGIN_LO, MARGIN_HI + 1).astype(float)
    zero = -MARGIN_LO
    xr = x[None, :] - line[:, None]
    above, at = xr > 1e-9, np.abs(xr) <= 1e-9
    base = np.exp(-0.5 * (xr / sigma) ** 2)
    base /= base.sum(1, keepdims=True)

    def anchored(P):                                           # tilt each game's row until its cover chance is pc
        lo, hi = np.full(len(P), -0.5), np.full(len(P), 0.5)
        for _ in range(30):
            th = 0.5 * (lo + hi)
            W = P * np.exp(np.clip(th[:, None] * xr, -700, 700))
            cov = (W * above).sum(1) / np.maximum(W.sum(1) - (W * at).sum(1), 1e-300)
            up = cov < pc
            lo, hi = np.where(up, th, lo), np.where(up, hi, th)
        W = P * np.exp(np.clip((0.5 * (lo + hi))[:, None] * xr, -700, 700))
        return W / W.sum(1, keepdims=True)

    O = np.zeros(len(x))
    np.add.at(O, (v - x[0]).astype(int), 1.0)
    K = np.ones(len(x))
    span = min(zero, len(x) - 1 - zero)
    for _ in range(iters):
        E = anchored(base * K[None, :]).sum(0)
        rO, rE = O.copy(), E.copy()
        for j in range(1, span + 1):
            rO[zero + j] = rO[zero - j] = O[zero + j] + O[zero - j]
            rE[zero + j] = rE[zero - j] = E[zero + j] + E[zero - j]
        K = K * (rO + lam) / (rE + lam)
    return {j: round(float(K[zero + j]), 4) for j in range(0, MARGIN_HI + 1)}
