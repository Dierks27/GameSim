"""Market comparison: Kalshi (public, no key), READ-ONLY.

This module only issues GET requests to public market-data endpoints. It never places orders, never handles
exchange account keys and never touches a portfolio.

Discovery (no hard-coded tickers): list Sports series, keep the NFL game-level ones whose titles match the
configured patterns (moneyline "Pro Football Game", spread "Pro Football Spread", total "Total Points"),
list their open events, and match events to our games by team names + date. Prices are dollars on 0-1,
read directly as probability. Mid = (bid + ask)/2; spread, volume and open interest are shown so thin markets
are obvious. Fees: Kalshi's quadratic fee  fee = ceil_cent(rate * C * P * (1 - P)) * multiplier, with the
taker rate 0.07 / maker 0.0175 in config (verify against Kalshi's current fee schedule).
"""
from __future__ import annotations

import datetime as dt
import json
import math
import re
import time
import urllib.parse
import urllib.request

KALSHI_NAMES = {
    "Arizona": "ARI", "Atlanta": "ATL", "Baltimore": "BAL", "Buffalo": "BUF", "Carolina": "CAR", "Chicago": "CHI",
    "Cincinnati": "CIN", "Cleveland": "CLE", "Dallas": "DAL", "Denver": "DEN", "Detroit": "DET", "Green Bay": "GB",
    "Houston": "HOU", "Indianapolis": "IND", "Jacksonville": "JAX", "Kansas City": "KC", "Las Vegas": "LV",
    "Los Angeles C": "LAC", "Los Angeles R": "LA", "Miami": "MIA", "Minnesota": "MIN", "New England": "NE",
    "New Orleans": "NO", "New York G": "NYG", "New York J": "NYJ", "Philadelphia": "PHI", "Pittsburgh": "PIT",
    "San Francisco": "SF", "Seattle": "SEA", "Tampa Bay": "TB", "Tennessee": "TEN", "Washington": "WAS",
}
NAME_RE = "|".join(sorted((re.escape(k) for k in KALSHI_NAMES), key=len, reverse=True))


class Kalshi:
    def __init__(self, cfg):
        k = cfg.markets["kalshi"]
        self.base = k["base_url"].rstrip("/")
        self.timeout = float(k.get("timeout", 15))
        self.cfg = k
        self._series = None
        self._events: dict = {}
        self._events_utc: dict = {}                   # (series, status) -> when its prices were read

    def get(self, path: str, **params) -> dict:
        q = urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
        url = f"{self.base}{path}" + (f"?{q}" if q else "")
        req = urllib.request.Request(url, headers={"User-Agent": "gridsim (read-only)", "Accept": "application/json"},
                                     method="GET")
        for attempt in range(3):
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    return json.loads(r.read())
            except urllib.error.HTTPError as e:
                if e.code == 429 and attempt < 2:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                raise
        return {}

    def nfl_series(self) -> dict[str, str]:
        """{kind: series_ticker} for moneyline / spread / total, discovered from titles."""
        if self._series is not None:
            return self._series
        pats = self.cfg["series_title_patterns"]
        found: dict[str, str] = {}
        data = self.get("/series", category="Sports")
        for s in data.get("series", []):
            t, title = s.get("ticker", ""), s.get("title", "")
            if not t.startswith("KXNFL"):
                continue
            for kind, pat in pats.items():
                if kind not in found and re.fullmatch(pat, title.strip(), flags=re.I):
                    found[kind] = t
        for kind, fallback in self.cfg.get("series_fallback", {}).items():
            found.setdefault(kind, fallback)
        self._series = found
        return found

    def events(self, series: str, status: str = "open") -> list[dict]:
        if (series, status) in self._events:          # one price check asks for the same series for every game
            return self._events[(series, status)]
        out, cursor, read = [], None, None
        for _ in range(10):
            d = self.get("/events", series_ticker=series, status=status, limit=200, with_nested_markets="true", cursor=cursor)
            read = read or dt.datetime.now(dt.timezone.utc)   # the prices are as old as the first page of the answer
            out += d.get("events", [])
            cursor = d.get("cursor")
            if not cursor or not d.get("events"):
                break
        self._events[(series, status)] = out
        self._events_utc[(series, status)] = read
        return out

    def read_utc(self, series: str, status: str = "open") -> dt.datetime | None:
        """When this client read a series' prices (None: not read yet). One client keeps a series for its whole life
        (one price check), so the time a game is looked at says nothing about how old its prices are."""
        return self._events_utc.get((series, status))

    def prefetch(self) -> dt.datetime | None:
        """Read every NFL game series now, so all games of a price check carry prices of the same moment. Returns the
        oldest read time."""
        times = []
        for ser in self.nfl_series().values():
            self.events(ser)
            times.append(self.read_utc(ser))
        return min((t for t in times if t), default=None)

    def candlesticks(self, series: str, ticker: str, start_ts: int, end_ts: int, period_minutes: int = 60) -> list[dict]:
        """Historical prices of one market (public, works for settled markets too)."""
        d = self.get(f"/series/{series}/markets/{ticker}/candlesticks", start_ts=int(start_ts), end_ts=int(end_ts),
                     period_interval=int(period_minutes))
        return d.get("candlesticks") or []

    def orderbook(self, ticker: str) -> dict:
        return self.get(f"/markets/{ticker}/orderbook")


def _f(x) -> float | None:
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def parse_event_teams(ev: dict) -> tuple[str | None, str | None]:
    title = (ev.get("title") or "").split(":")[0]
    m = re.match(rf"^\s*({NAME_RE})\s+(?:vs\.?|at|@)\s+({NAME_RE})\s*$", title)
    if not m:
        return None, None
    return KALSHI_NAMES[m.group(1)], KALSHI_NAMES[m.group(2)]


def event_date(ev: dict) -> str | None:
    m = re.search(r"-(\d{2})([A-Z]{3})(\d{2})", ev.get("event_ticker", ""))
    if not m:
        return None
    try:
        return dt.datetime.strptime(f"20{m.group(1)}{m.group(2)}{m.group(3)}", "%Y%b%d").date().isoformat()
    except ValueError:
        return None


def quote(m: dict) -> dict:
    yb, ya = _f(m.get("yes_bid_dollars")), _f(m.get("yes_ask_dollars"))
    nb, na = _f(m.get("no_bid_dollars")), _f(m.get("no_ask_dollars"))
    mid = (yb + ya) / 2 if (yb is not None and ya is not None and ya > 0) else _f(m.get("last_price_dollars"))
    return {"ticker": m.get("ticker"), "yes_bid": yb, "yes_ask": ya, "no_bid": nb, "no_ask": na, "mid": mid,
            "spread": (ya - yb) if (ya is not None and yb is not None) else None,
            "volume": _f(m.get("volume_fp")), "volume_24h": _f(m.get("volume_24h_fp")),
            "open_interest": _f(m.get("open_interest_fp")), "yes_ask_size": _f(m.get("yes_ask_size_fp")),
            "yes_bid_size": _f(m.get("yes_bid_size_fp")),
            "strike": _f(m.get("floor_strike")), "sub_title": m.get("yes_sub_title"), "title": m.get("title"),
            "url": kalshi_url(m.get("event_ticker"), m.get("ticker"))}


SERIES_SLUGS = {"KXNFLGAME": "nfl-game", "KXNFLSPREAD": "pro-football-spread", "KXNFLTOTAL": "pro-football-total-points"}


def kalshi_url(event_ticker: str | None, market_ticker: str | None = None) -> str | None:
    """kalshi.com page for ONE event (one game's moneyline, spread or total), e.g.
    https://kalshi.com/markets/kxnflspread/pro-football-spread/kxnflspread-26nov08cleno.

    The event ticker must be in the address: the bare series page (kalshi.com/markets/kxnflspread) opens an arbitrary
    game. The middle segment is a cosmetic label Kalshi ignores and rewrites. When only a market ticker is known
    (older ledger rows), the event is the market ticker minus its last "-strike" part."""
    ev = (event_ticker or "").strip()
    if not ev and market_ticker and market_ticker.count("-") >= 2:
        ev = market_ticker.strip().rsplit("-", 1)[0]
    if "-" not in ev:
        return None
    series = ev.split("-")[0].upper()
    slug = SERIES_SLUGS.get(series, series.lower())
    return f"https://kalshi.com/markets/{series.lower()}/{slug}/{ev.lower()}"


def game_markets(k: Kalshi, game: dict) -> dict:
    """All open Kalshi game-level markets for one schedule game (moneyline, spread, total).

    "fetched_utc" is when this game was looked up; "quotes_utc" is when the prices themselves were read from Kalshi
    (the oldest of the series: the client reads each series once and keeps it), which is what a price from
    somewhere else has to be compared with."""
    home, away, day = game["home_team"], game["away_team"], game.get("gameday")
    out = {"moneyline": {}, "spread": [], "total": [], "fetched_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")}
    series = k.nfl_series()
    read = []
    for kind, ser in series.items():
        evs = k.events(ser)
        read.append(k.read_utc(ser) if hasattr(k, "read_utc") else None)
        for ev in evs:
            a, h = parse_event_teams(ev)
            if {a, h} != {home, away}:
                continue
            ed = event_date(ev)
            if day and ed and abs((dt.date.fromisoformat(ed) - dt.date.fromisoformat(day)).days) > 1:
                continue
            for m in ev.get("markets", []):
                q = quote(m)
                team = KALSHI_NAMES.get((m.get("yes_sub_title") or "").split(" wins")[0].strip())
                if kind == "moneyline" and team:
                    out["moneyline"][team] = q
                elif kind == "spread":
                    tm = re.match(rf"^({NAME_RE}) wins by over ([\d.]+)", m.get("yes_sub_title") or m.get("title") or "")
                    if tm:
                        out["spread"].append({**q, "team": KALSHI_NAMES[tm.group(1)], "line": float(tm.group(2))})
                elif kind == "total" and q["strike"] is not None:
                    out["total"].append({**q, "line": q["strike"]})
    out["spread"].sort(key=lambda r: (r["team"], r["line"]))
    out["total"].sort(key=lambda r: r["line"])
    out["quotes_utc"] = min(read).isoformat(timespec="seconds") if read and all(read) else out["fetched_utc"]
    return out


def fee(price: float, cfg, contracts: int = 1, maker: bool = False) -> float:
    k = cfg.markets["kalshi"]
    rate = float(k["maker_fee_rate"] if maker else k["taker_fee_rate"]) * float(k.get("fee_multiplier", 1.0))
    raw = rate * contracts * price * (1 - price)
    return math.ceil(raw * 100 - 1e-9) / 100.0


def contract_rows(mk: dict, home: str, away: str) -> list[dict]:
    """Every Kalshi contract of one game (a game_markets dict) as a row: the quote plus "market" (moneyline | spread |
    total), "label" (the YES statement), and for who-wins and spread contracts "team" (the YES team) and "other".
    No simulation is needed for this half; sim_probs adds the sim's chance."""
    out = []
    for team, q in (mk.get("moneyline") or {}).items():
        out.append({"market": "moneyline", "label": f"{team} wins", **q, "team": team,
                    "other": away if team == home else home})
    for q in mk.get("spread") or []:
        out.append({"market": "spread", "label": f"{q['team']} wins by {q['line']}+", **q,
                    "other": away if q["team"] == home else home})
    for q in mk.get("total") or []:
        out.append({"market": "total", "label": f"over {q['line']}", **q})
    return out


def sim_probs(summary: dict, mk: dict) -> list[dict]:
    """Every Kalshi contract for the game (contract_rows) with the sim probability of YES and its margin of error."""
    from .api import cover_from_hist
    from .report import moe
    H, A = summary["matchup"]["home"], summary["matchup"]["away"]
    n = summary["n_sims"]
    p_home = summary["win"]["home"]["p"]
    p_away = summary["win"]["away"]["p"]
    out = []
    for r in contract_rows(mk, H, A):
        if r["market"] == "moneyline":
            p = p_home if r["team"] == H else p_away
        elif r["market"] == "spread":
            # "TEAM wins by over X": home perspective spread line for cover_from_hist is -X for home, +X... for away
            line = -r["line"] if r["team"] == H else r["line"]
            c = cover_from_hist(summary["hist"]["margin"], line, "spread")
            p = c["hit"] if r["team"] == H else c["miss"]
        else:
            p = cover_from_hist(summary["hist"]["total"], r["line"], "total")["hit"]
        out.append({"market": r["market"], "label": r["label"], "p_yes": p, **r, "moe": moe(p, n)})
    return out


def edges(rows: list[dict], cfg) -> list[dict]:
    """Edge = sim prob - (price you'd pay + fee). Buying YES pays the yes ask; buying NO pays the no ask."""
    out = []
    for r in rows:
        best = None
        for side, price, p in (("YES", r.get("yes_ask"), r["p_yes"]), ("NO", r.get("no_ask"), 1 - r["p_yes"])):
            if price is None or price <= 0 or price >= 1:
                continue
            f = fee(price, cfg)
            e = p - (price + f)
            cand = {"side": side, "price": price, "fee": f, "edge": e, "ev_per_dollar": e / (price + f), "p_side": p}
            if best is None or cand["edge"] > best["edge"]:
                best = cand
        out.append({**r, **(best or {"side": None, "edge": None})})
    return out


def side_text(row: dict, side: str) -> str:
    """What you are buying, in plain words: the YES statement, or what has to happen for NO to pay."""
    if side == "YES":
        return row["label"]
    if row["market"] == "total":
        line = float(row["line"])
        return f"under {line:g}" if line != int(line) else f"{line:g} or fewer"
    if row["market"] == "spread" and row.get("other"):
        # NO on "TEAM wins by over X" pays when the other team wins, ties, or loses by X or less
        return f"{row['other']} wins or loses by {math.floor(float(row['line']))} or fewer"
    return f"{row.get('team') or row['label'].removesuffix(' wins')} does not win"


def blend_weight(cfg) -> float:
    """market_blend.weight, kept between 0 (the market's price is the estimate) and 1 (GridSim alone)."""
    try:
        return min(1.0, max(0.0, float((cfg.raw.get("market_blend") or {}).get("weight", 0.0))))
    except (TypeError, ValueError):
        return 0.0


def _utc(x) -> dt.datetime | None:
    if isinstance(x, dt.datetime):
        return x if x.tzinfo else x.replace(tzinfo=dt.timezone.utc)
    try:
        d = dt.datetime.fromisoformat(str(x).strip().replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return d if d.tzinfo else d.replace(tzinfo=dt.timezone.utc)


def _ago(minutes: float) -> str:
    return f"{minutes:.0f} minutes" if minutes < 90 else f"{minutes / 60:.0f} hours"


def books_pair(cfg, books: dict | None, quotes_utc=None, now=None) -> dict:
    """Were the sportsbooks' lines and Kalshi's prices taken together? {"ok", "why", "apart_min", "age_min"}.

    ok needs the two reads at most books.pair_max_gap_minutes apart and a game that has not started (a sportsbook
    line from this morning against a Kalshi price from just now is the classic false edge). apart_min: minutes
    between the two reads; age_min: how old the sportsbooks' lines are now."""
    from .books import _bc
    out = {"ok": False, "why": "", "apart_min": None, "age_min": None}
    if not books:
        return out
    now = _utc(now) or dt.datetime.now(dt.timezone.utc)
    fetched, quoted, ko = _utc(books.get("fetched_utc")), _utc(quotes_utc), _utc(books.get("kickoff_utc"))
    if fetched is None:
        return {**out, "why": "it is not known when the sportsbook lines were taken"}
    out["age_min"] = max((now - fetched).total_seconds() / 60.0, 0.0)
    if quoted is None:
        return {**out, "why": "it is not known when Kalshi's prices were taken"}
    out["apart_min"] = abs((quoted - fetched).total_seconds()) / 60.0
    if ko is not None and (now >= ko or quoted >= ko):
        return {**out, "why": "the game has started"}
    if out["apart_min"] > float(_bc(cfg)["pair_max_gap_minutes"]) + 1e-9:
        older = "older" if fetched < quoted else "newer"
        return {**out, "why": f"the sportsbook lines are {_ago(out['apart_min'])} {older} than these Kalshi prices"}
    return {**out, "ok": True}


def both_sides(rows: list[dict], cfg, books: dict | None = None, quotes_utc=None, now=None) -> list[dict]:
    """Every side you could buy of every contract (sim_probs rows): buying YES pays the yes ask, buying NO the no
    ask. `edges` keeps only the better side of a contract; this keeps both, so the cheap side (the long shot) is
    always listed. Per side:

      cost      price + fee;  pays = what $1 returns if it wins
      p_side    the sim's chance (GridSim alone); None for contract_rows rows, which carry no simulation
      p_market  the market's own chance for this side: the middle of its bid and ask (the ask when there is no bid)
      p_books   the sportsbooks' fair chance for this side (books.fair_yes), or None
      base      "books" when the sportsbooks' number is the outside estimate, else "kalshi" (Kalshi's own p_market)
      p_adj     the adjusted chance: p_base + market_blend.weight x (p_side - p_base)
      lean      p_side - cost: what the edge would be if GridSim alone were right
      edge      p_adj - cost: the edge after adjusting for how much GridSim's disagreements have been worth
      gap       p_books - cost (also when the number is too old to be the base: then it is for comparison only)
      books_err, books_disp   the allowance for the sportsbook model's own error / for the books' disagreement
      books_n, books_age_min, books_pair_min   books behind the number, its age now, minutes between the two reads
      books_why  why the sportsbooks' number is not the base ("" when it is, or when there is no sportsbook data)

    `books` is the game's sportsbook consensus (mk["books"]) and `quotes_utc` when Kalshi's prices were read
    (mk["quotes_utc"]). The sportsbooks' number is the base ONLY for a usable pair: a two-sided Kalshi quote, the two
    reads at most books.pair_max_gap_minutes apart, enough fresh books whose who-wins and spread prices fit together,
    a strike in the range the ladder model was checked on, and a game that has not started. Without `books` every
    number is exactly what it was before sportsbooks were compared."""
    w = blend_weight(cfg)
    pair = fair_yes = None
    if books:
        from .books import fair_yes
        pair = books_pair(cfg, books, quotes_utc, now)
    out = []
    for r in rows:
        mid = r.get("mid")
        two_sided = r.get("yes_bid") is not None and r.get("yes_ask") is not None
        if not two_sided:
            mid = None                       # (a last-trade price is not a current market opinion)
        fy = fair_yes(r, books, cfg=cfg) if books else None
        p_yes = r.get("p_yes")
        for side, price in (("YES", r.get("yes_ask")), ("NO", r.get("no_ask"))):
            p = None if p_yes is None else (p_yes if side == "YES" else 1 - p_yes)
            if price is None or price <= 0 or price >= 1:
                continue
            f = fee(price, cfg)
            cost = price + f
            if cost >= 1:
                continue
            pm = price if mid is None else (mid if side == "YES" else 1 - mid)
            pm = min(max(pm, 0.0), price)    # never above what you would pay: the ask is the top of the market's range
            bk = {"p_books": None, "base": "kalshi", "gap": None, "books_err": None, "books_disp": None, "books_n": None,
                  "books_age_min": None, "books_pair_min": None, "books_why": ""}
            base = pm
            if fy is not None:
                bk.update(books_n=fy["n"], books_age_min=pair["age_min"], books_pair_min=pair["apart_min"])
                if fy["p"] is None:
                    bk["books_why"] = fy["why"]
                else:
                    pb = fy["p"] if side == "YES" else 1 - fy["p"]
                    bk.update(p_books=pb, gap=pb - cost, books_err=fy["err"], books_disp=fy["disp"])
                    bk["books_why"] = (fy["why"] if not fy["ok"] else pair["why"] if not pair["ok"] else
                                       "" if two_sided else "Kalshi shows no buyer's price for this contract")
                    if not bk["books_why"]:
                        bk["base"], base = "books", pb
            adj = base if p is None else base + w * (p - base)
            e = adj - cost
            out.append({**r, "side": side, "what": side_text(r, side), "price": price, "fee": f, "cost": cost,
                        "p_side": p, "p_market": pm, "p_adj": adj, "lean": None if p is None else p - cost, "edge": e,
                        "ev_per_dollar": e / cost, "pays": 1.0 / cost, **bk})
    return out


# --------------------------------------------------------------------------------------
# Sportsbook names and odds arithmetic. The sportsbooks themselves are read by gridsim/books.py (budgeted, from the
# price check only): nothing in this module asks The Odds API for anything.
# --------------------------------------------------------------------------------------
ODDS_NAMES = {
    "Arizona Cardinals": "ARI", "Atlanta Falcons": "ATL", "Baltimore Ravens": "BAL", "Buffalo Bills": "BUF",
    "Carolina Panthers": "CAR", "Chicago Bears": "CHI", "Cincinnati Bengals": "CIN", "Cleveland Browns": "CLE",
    "Dallas Cowboys": "DAL", "Denver Broncos": "DEN", "Detroit Lions": "DET", "Green Bay Packers": "GB",
    "Houston Texans": "HOU", "Indianapolis Colts": "IND", "Jacksonville Jaguars": "JAX", "Kansas City Chiefs": "KC",
    "Las Vegas Raiders": "LV", "Los Angeles Chargers": "LAC", "Los Angeles Rams": "LA", "Miami Dolphins": "MIA",
    "Minnesota Vikings": "MIN", "New England Patriots": "NE", "New Orleans Saints": "NO", "New York Giants": "NYG",
    "New York Jets": "NYJ", "Philadelphia Eagles": "PHI", "Pittsburgh Steelers": "PIT", "San Francisco 49ers": "SF",
    "Seattle Seahawks": "SEA", "Tampa Bay Buccaneers": "TB", "Tennessee Titans": "TEN", "Washington Commanders": "WAS",
}


def devig_two_way(p_a: float, p_b: float) -> tuple[float, float]:
    """Proportional de-vig of two implied probabilities."""
    s = p_a + p_b
    return (p_a / s, p_b / s) if s > 0 else (0.5, 0.5)


def american_to_prob(odds: float) -> float:
    return 100.0 / (odds + 100.0) if odds > 0 else -odds / (-odds + 100.0)
