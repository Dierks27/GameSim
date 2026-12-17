"""Kalshi against the sportsbooks: the record of the gaps and its grading. READ-ONLY: it records, it never trades.

A "gap" is a side of a Kalshi contract that costs less (price + fee) than the sportsbooks' fair chance for it
(gridsim/books.py), seen at a moment when both were read together (markets.both_sides base "books"). Whether such
gaps are worth anything is NOT known in advance, so every one is written down and graded on its own, apart from the
simulation's signals (signals/ledger.csv, graded.csv), which this module never touches:

  signals/gaps.csv          one row per side with a gap of at least books.min_gap, per comparison (GAP_FIELDS). level:
                            "flag"  at or over the threshold (min_gap + model error + books' disagreement), buyable
                            "thin"  over the threshold, but it fails a liquidity rule (depth, bid/ask gap, volume)
                            "near"  between min_gap and the threshold (kept to see whether bigger gaps do better)
  signals/gaps_graded.csv   the same rows once the game is over, plus won, pnl (flat 1 unit, after fees), closing
                            (Kalshi's last mid before kickoff), clv (closing - price), closing_books (the sportsbooks'
                            fair chance from their last look within 90 minutes of kickoff) and clv_books
                            (closing_books - cost)
  signals/gaps_last.json    the most recent comparison, for the Signals page (rebuilt from gaps.csv when missing)

The price check (scanner.scan) calls attach / compare / record; grade_gaps runs wherever the signals are graded.
Nothing here uses the network or the sportsbook key.
"""
from __future__ import annotations

import csv
import datetime as dt
import json
import math
import re
from pathlib import Path

GAP_FIELDS = ["ts_utc", "season", "week", "game_id", "kickoff_utc", "hours_to_kickoff", "market", "ticker", "label",
              "side", "price", "fee", "p_kalshi", "p_books", "gap", "err", "disp", "threshold", "n_books",
              "books_age_min", "pair_gap_s", "depth_dollars", "spread", "volume", "level", "why", "ladder_rev"]
GRADED_FIELDS = GAP_FIELDS + ["won", "pnl", "closing", "clv", "closing_books", "clv_books"]
LEVELS = ("flag", "thin", "near")
CLOSING_BOOKS_MINUTES = 90          # the sportsbooks' closing number: their last look this close before kickoff
_NUMERIC = ("hours_to_kickoff", "price", "fee", "p_kalshi", "p_books", "gap", "err", "disp", "threshold",
            "books_age_min", "pair_gap_s", "depth_dollars", "spread", "volume")
UTC = dt.timezone.utc


def _dir(cfg) -> Path:
    d = cfg.resolve_path("signals")
    d.mkdir(parents=True, exist_ok=True)
    return d


def gaps_path(cfg) -> Path:
    return _dir(cfg) / "gaps.csv"


def graded_path(cfg) -> Path:
    return _dir(cfg) / "gaps_graded.csv"


def last_path(cfg) -> Path:
    return _dir(cfg) / "gaps_last.json"


def _utc(x) -> dt.datetime | None:
    from .markets import _utc as parse
    return parse(x)


# --------------------------------------------------------------------------------------------------------------------
# At the price check
# --------------------------------------------------------------------------------------------------------------------
def attach(cfg, mk: dict, game: dict, now: dt.datetime | None = None) -> dict | None:
    """Put the game's saved sportsbook consensus next to its Kalshi prices: mk["books"] = books.for_game(...), with
    the kickoff time added so a started game is never compared. No network (the consensus comes from the cache file
    the price check keeps). Returns it, or None when there is none (no key, switched off, or older than a day): then
    mk is left without "books" and everything downstream behaves as if sportsbooks did not exist."""
    from . import books
    from .live import kickoff_utc
    bk = books.for_game(cfg, game, now)
    if not bk:
        mk.pop("books", None)
        return None
    ko = kickoff_utc(game) if game.get("gameday") else None
    if ko is not None:
        bk["kickoff_utc"] = ko.isoformat()
    mk["books"] = bk
    return bk


def compare(cfg, mk: dict, game: dict, now: dt.datetime | None = None) -> tuple[int, list[dict]]:
    """One game's Kalshi prices (a game_markets dict with mk["books"] attached) against the sportsbooks' number.
    Returns (sides that could be compared, gap rows). A side can be compared only at a usable pair (markets.both_sides
    base "books"); its row is kept when the gap, sportsbooks' chance - (price + fee), is at least books.min_gap.
    No simulation is involved (markets.contract_rows), so the record does not depend on one.

    Rows carry GAP_FIELDS plus, for showing them, "what" (what you buy, in words), "matchup", "cost" and "url"."""
    from . import scanner
    from .books import _bc
    from .live import kickoff_utc
    from .markets import both_sides, contract_rows
    bk = mk.get("books")
    if not isinstance(bk, dict) or not bk.get("ok"):
        return 0, []
    now = now or dt.datetime.now(UTC)
    ko = kickoff_utc(game) if game.get("gameday") else None
    if game.get("home_score") is not None or (ko is not None and ko <= now):
        return 0, []
    min_gap = float(_bc(cfg)["min_gap"])
    sides = both_sides(contract_rows(mk, game["home_team"], game["away_team"]), cfg, books=bk,
                       quotes_utc=mk.get("quotes_utc") or mk.get("fetched_utc"), now=now)
    r4 = lambda x: None if x is None else round(float(x), 4)
    n, out = 0, []
    for r in sides:
        if r["base"] != "books":
            continue
        n += 1
        if r["gap"] < min_gap - 1e-9:
            continue
        thr = scanner.books_threshold(cfg, r)
        fails = scanner.liquidity_fails(cfg, r, unknown_depth=True)
        level = "near" if r["gap"] < thr - 1e-9 else ("thin" if fails else "flag")
        why = [scanner._catch_text(cfg, code, val, r["market"]) for code, _, val in fails]
        if r["gap"] >= scanner.BIG_EDGE:
            why.insert(0, scanner.BIG_GAP_TEXT)
        depth = scanner._depth(r)
        out.append({
            "ts_utc": now.isoformat(), "season": game.get("season"), "week": game.get("week"),
            "game_id": game.get("game_id"), "kickoff_utc": ko.isoformat() if ko else None,
            "hours_to_kickoff": round((ko - now).total_seconds() / 3600, 2) if ko else None,
            "market": r["market"], "ticker": r.get("ticker"), "label": r["label"], "side": r["side"],
            "price": r["price"], "fee": r["fee"], "p_kalshi": r4(r["p_market"]), "p_books": r4(r["p_books"]),
            "gap": r4(r["gap"]), "err": r4(r["books_err"]), "disp": r4(r["books_disp"]), "threshold": r4(thr),
            "n_books": r["books_n"], "books_age_min": None if r["books_age_min"] is None else round(r["books_age_min"], 1),
            "pair_gap_s": None if r["books_pair_min"] is None else round(60 * r["books_pair_min"]),
            "depth_dollars": None if depth is None else round(depth, 2), "spread": r4(r.get("spread")),
            "volume": r.get("volume"), "level": level, "why": "; ".join(why), "ladder_rev": bk.get("rev"),
            # for the pages (not columns of the file)
            "what": r["what"], "matchup": f"{game['away_team']} @ {game['home_team']}", "cost": r["cost"],
            "url": r.get("url")})
    out.sort(key=lambda x: (LEVELS.index(x["level"]), -x["gap"]))
    return n, out


def gap_rows(cfg, mk: dict, game: dict, now: dt.datetime | None = None) -> list[dict]:
    """The gap rows of one game (see compare): [] unless the sportsbooks and Kalshi were read together."""
    return compare(cfg, mk, game, now)[1]


def record(cfg, rows: list[dict], now: dt.datetime | None = None, games: int | None = None,
           season: int | None = None, week: int | None = None) -> int:
    """Append one comparison's gap rows to signals/gaps.csv and remember it as the last comparison.
    games: how many games could be compared; with 0 (the sportsbooks were not read together with Kalshi this time)
    nothing is written, so "the last comparison" stays the last real one. Returns the rows written."""
    if games is None:
        games = len({r.get("game_id") for r in rows})
    if not games and not rows:
        return 0
    now = now or dt.datetime.now(UTC)
    if rows:
        from .userdata import file_lock, healed
        p = gaps_path(cfg)
        with file_lock(p), healed(p), open(p, "a", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=GAP_FIELDS, extrasaction="ignore")
            if fh.tell() == 0:
                w.writeheader()
            w.writerows(rows)
    lp = last_path(cfg)
    tmp = lp.with_name(lp.name + ".partial")
    try:                                     # a convenience for the page: the record above is what counts
        tmp.write_text(json.dumps({"ts_utc": now.isoformat(), "season": season, "week": week, "games": int(games),
                                   "rows": rows}), encoding="utf-8")
        tmp.replace(lp)
    except OSError:
        pass
    return len(rows)


# --------------------------------------------------------------------------------------------------------------------
# Reading the record back
# --------------------------------------------------------------------------------------------------------------------
def contract_of(r: dict) -> dict:
    """A record row -> the contract it is about, as books.fair_yes and markets.side_text read it: "market", "label",
    "team" + "line" ("TEAM wins by over LINE"), or "line" ("over LINE"), and "other" (the opponent, from the game id
    <season>_<week>_<away>_<home>)."""
    label, market = str(r.get("label") or ""), r.get("market")
    out = {"market": market, "label": label}
    m = re.match(r"^(\w+) wins by ([\d.]+)\+", label)
    if market == "spread" and m:
        out.update(team=m.group(1), line=float(m.group(2)))
    elif market == "total":
        m = re.match(r"^over ([\d.]+)", label)
        if m:
            out["line"] = float(m.group(1))
    elif market == "moneyline":
        out["team"] = label.split()[0] if label.split() else None
    parts = str(r.get("game_id") or "").split("_")
    if out.get("team") and len(parts) >= 4 and out["team"] in parts[-2:]:
        out["other"] = parts[-1] if out["team"] == parts[-2] else parts[-2]
    return out


def _num(x):
    try:
        v = float(x)
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def _shown(r: dict) -> dict:
    """A row read back from gaps.csv (all text) as compare() made it: numbers as numbers, plus what / matchup / cost /
    url."""
    from .markets import kalshi_url, side_text
    out = dict(r)
    for k in _NUMERIC:
        out[k] = _num(r.get(k))
    for k in ("season", "week", "n_books", "ladder_rev"):
        v = _num(r.get(k))
        out[k] = None if v is None else int(v)
    c = contract_of(r)
    try:
        out["what"] = side_text(c, str(r.get("side")))
    except (KeyError, TypeError, ValueError):
        out["what"] = f"{r.get('label')} ({r.get('side')})"
    parts = str(r.get("game_id") or "").split("_")
    out["matchup"] = f"{parts[-2]} @ {parts[-1]}" if len(parts) >= 4 else str(r.get("game_id") or "")
    out["cost"] = (out["price"] or 0.0) + (out["fee"] or 0.0)
    out["url"] = kalshi_url(None, r.get("ticker"))
    return out


def _last_recorded(p: Path) -> str:
    """The time stamp of the record's last row, from the end of the file (it only ever grows)."""
    try:
        with open(p, "rb") as fh:
            fh.seek(0, 2)
            fh.seek(max(fh.tell() - 4096, 0))
            lines = [x for x in fh.read().decode("utf-8", errors="replace").splitlines() if x.strip()]
    except OSError:
        return ""
    ts = lines[-1].split(",", 1)[0] if lines else ""
    return ts if ts[:2] == "20" else ""      # (a file with only its header line has no last row)


def _ordered(rows: list[dict]) -> list[dict]:
    """One comparison's rows across all its games: flags first, then thin, then near; in each the biggest gap first.
    (The price check hands them over game by game.)"""
    return sorted(rows, key=lambda x: (LEVELS.index(x["level"]) if x.get("level") in LEVELS else 9, -(_num(x.get("gap")) or 0.0)))


def last_comparison(cfg) -> dict:
    """The most recent time the sportsbooks and Kalshi were read together, for the Signals page:
    {"ts_utc", "season", "week", "games", "rows"}. rows are that comparison's gap rows (see compare), flags first then
    the biggest gap; [] when it found none. games: how many games could be compared (None when not known).
    {"ts_utc": None, "rows": []} when there has been no comparison yet. No network."""
    out = {"ts_utc": None, "season": None, "week": None, "games": None, "rows": []}
    p = gaps_path(cfg)
    try:
        d = json.loads(last_path(cfg).read_text(encoding="utf-8"))
        if (isinstance(d, dict) and d.get("ts_utc") and isinstance(d.get("rows"), list)
                and str(d["ts_utc"]) >= _last_recorded(p)):
            return {**out, **{k: d.get(k) for k in out}, "rows": _ordered([r for r in d["rows"] if isinstance(r, dict)])}
    except (OSError, ValueError):
        pass
    # the small file is gone or behind (a restored backup, a new PC): the record itself knows its last rows
    if not p.exists():
        return out
    last, rows = "", []
    try:
        with open(p, encoding="utf-8-sig", newline="") as fh:
            for r in csv.DictReader(fh):
                ts = r.get("ts_utc") or ""
                if ts > last:
                    last, rows = ts, []
                if ts == last and ts:
                    rows.append(r)
    except (OSError, csv.Error):
        return out
    if not rows:
        return out
    rows = _ordered([_shown(r) for r in rows])
    return {**out, "ts_utc": last, "season": rows[0]["season"], "week": rows[0]["week"], "rows": rows}


# --------------------------------------------------------------------------------------------------------------------
# Grading
# --------------------------------------------------------------------------------------------------------------------
def _closing_books(cfg, r: dict, index: dict) -> float | None:
    """The sportsbooks' fair chance for this row's side from their last look before kickoff, if that look was within
    CLOSING_BOOKS_MINUTES of it (index: scanner._closing_index's books_out)."""
    from .books import fair_yes
    ko = _utc(r.get("kickoff_utc"))
    if ko is None:
        return None
    best = None
    for ts, bk in index.get(r.get("game_id"), ()):
        fetched, saved = _utc(bk.get("fetched_utc")), _utc(ts)
        if fetched is None or fetched >= ko or (saved is not None and saved > ko):
            continue
        if (ko - fetched).total_seconds() <= CLOSING_BOOKS_MINUTES * 60:
            best = bk
    if best is None:
        return None
    fy = fair_yes(contract_of(r), best, cfg=cfg)
    if fy["p"] is None or not fy["ok"]:
        return None
    return fy["p"] if r.get("side") == "YES" else 1.0 - fy["p"]


def grade_gaps(cfg) -> int:
    """Score the recorded gaps of finished games into signals/gaps_graded.csv: result and flat 1-unit P&L after fees
    (a tie pays 50 cents a side on a who-wins contract, as in grade_signals), CLV against Kalshi's closing mid, and
    the same against the sportsbooks' own closing number. Rows already graded are skipped. Returns the rows added."""
    import polars as pl

    from . import scanner
    from .data import load_schedules
    led = gaps_path(cfg)
    if not led.exists():
        return 0
    try:
        df = pl.read_csv(led, infer_schema_length=None)
    except pl.exceptions.NoDataError:
        return 0
    sched = load_schedules(cfg)
    res = {r["game_id"]: r for r in sched.filter(pl.col("home_score").is_not_null()).iter_rows(named=True)}
    gp = graded_path(cfg)
    done = set()
    if gp.exists():
        try:
            done = {(r["ts_utc"], r["ticker"], r["side"])
                    for r in pl.read_csv(gp, infer_schema_length=None).iter_rows(named=True)}
        except pl.exceptions.NoDataError:
            pass
    todo = [r for r in df.iter_rows(named=True)
            if r["game_id"] in res and (r["ts_utc"], r["ticker"], r["side"]) not in done]
    rows, index, books_index = [], None, {}
    for r in todo:
        g = res[r["game_id"]]
        margin, total = g["home_score"] - g["away_score"], g["home_score"] + g["away_score"]
        yes = scanner._resolve(r, g, margin, total)
        if yes is None:
            continue
        cost = float(r["price"]) + float(r["fee"])
        if r["market"] == "moneyline" and margin == 0:
            pnl = 0.5 / cost - 1.0           # a tie: Kalshi pays 50 cents per contract to each side
            win = pnl > 0
        else:
            win = yes if r["side"] == "YES" else (not yes)
            pnl = (1.0 / cost - 1.0) if win else -1.0
        if index is None:                    # one pass over the snapshots, on the first row that needs it
            try:
                weeks = {(int(x["season"]), int(x["week"])) for x in todo}
            except (KeyError, TypeError, ValueError):
                weeks = None
            index = scanner._closing_index(cfg, weeks, books_index)
        close = scanner._closing_price(cfg, r["game_id"], r["ticker"], r["side"], r.get("kickoff_utc"), index)
        cb = _closing_books(cfg, r, books_index)
        rows.append({**r, "won": win, "pnl": pnl, "closing": close,
                     "clv": (close - float(r["price"])) if close is not None else None,
                     "closing_books": None if cb is None else round(cb, 4),
                     "clv_books": None if cb is None else round(cb - cost, 4)})
    if rows:
        from .userdata import file_lock, healed
        with file_lock(gp), healed(gp), open(gp, "a", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=GRADED_FIELDS, extrasaction="ignore")
            if fh.tell() == 0:
                w.writeheader()
            w.writerows(rows)
    return len(rows)


# --------------------------------------------------------------------------------------------------------------------
# The record
# --------------------------------------------------------------------------------------------------------------------
def trust_table(cfg) -> dict:
    """Have sportsbook gaps earned trust? Per market type {"n", "contracts", "avg_clv", "pnl", "trusted"}: the same
    gate as scanner.trust_table (scanner.trust_min_graded graded GAMES, each contract's first sighting, a game counted
    once), on the "flag" rows of gaps_graded.csv, with CLV counted AFTER the fee. Until a market type is trusted the
    board never rates a sportsbook-based edge as proven."""
    import polars as pl

    from . import scanner
    try:
        return scanner.trust_from(cfg, graded_path(cfg), after_fee=True, only=pl.col("level") == "flag")
    except (pl.exceptions.PolarsError, OSError, KeyError):
        return {}                            # an unreadable record is no record


def gap_record(cfg, season: int | None = None) -> list[dict]:
    """How the graded gaps did, by level (flag / thin / near) and market type (and "all" types together). Each
    contract and side counts once per level: its first sighting at that level. Rows:

      {"level", "market", "contracts", "games", "won %", "needed %" (average cost: the share that has to win to break
       even), "avg CLV" and "avg CLV ±" (Kalshi's closing mid minus the price paid; positive = Kalshi's price moved
       toward the sportsbooks' number), "CLV after fee" and "CLV after fee ±", "vs sportsbooks' close" (their own
       closing number minus the cost), "P&L (units)"}

    The CLV figures are averages of per-GAME averages (the lines of one game are nearly one bet) and ± is their
    standard error across games (None with fewer than two games). [] when nothing is graded yet."""
    import polars as pl

    from . import scanner
    gp = graded_path(cfg)
    if not gp.exists():
        return []
    try:
        df = pl.read_csv(gp, infer_schema_length=None)
    except pl.exceptions.PolarsError:
        return []
    if season:
        df = df.filter(pl.col("season") == season)
    if not df.height:
        return []
    f64 = lambda c: pl.col(c).cast(pl.Float64, strict=False)
    df = df.with_columns(f64("price"), f64("fee"), f64("pnl"), f64("clv"), f64("clv_books"),
                         pl.col("won").cast(pl.Utf8).str.to_lowercase().is_in(["true", "1"]).alias("_won"))
    df = df.with_columns((pl.col("clv") - pl.col("fee")).alias("_net"))

    def by_game(x: pl.DataFrame, col: str) -> tuple[float | None, float | None]:
        g = x.filter(pl.col(col).is_not_null()).group_by("game_id").agg(pl.col(col).mean())[col]
        if not g.len():
            return None, None
        return float(g.mean()), (float(g.std()) / math.sqrt(g.len()) if g.len() > 1 else None)

    out = []
    markets = [m for m in ("moneyline", "spread", "total") if m in set(df["market"].to_list())]
    for level in LEVELS:
        lv = df.filter(pl.col("level") == level)
        for mt in markets + ["all"]:
            x = scanner.first_sightings(lv if mt == "all" else lv.filter(pl.col("market") == mt))
            if not x.height:
                continue
            clv, clv_se = by_game(x, "clv")
            net, net_se = by_game(x, "_net")
            cb = x["clv_books"].drop_nulls()
            out.append({"level": level, "market": mt, "contracts": x.height, "games": x["game_id"].n_unique(),
                        "won %": 100 * float(x["_won"].mean()), "needed %": 100 * float((x["price"] + x["fee"]).mean()),
                        "avg CLV": clv, "avg CLV ±": clv_se, "CLV after fee": net, "CLV after fee ±": net_se,
                        "vs sportsbooks' close": float(cb.mean()) if cb.len() else None,
                        "P&L (units)": float(x["pnl"].sum())})
    return out
