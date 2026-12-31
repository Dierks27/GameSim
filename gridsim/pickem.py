"""Beat GridSim: a pick'em game. No money, nothing to buy: points and bragging rights.

You (and anyone else at the table) pick the winner of a game before it kicks off. GridSim picks too, and so does "The
Market" (whoever the betting line favors). A right pick is worth 10 divided by the chance the market gave that team:
about 13 for an 80% favorite, 20 for a coin flip, 50 for a 20% long shot. A wrong pick costs nothing. On average every
side of every game is therefore worth the same 10 points, so there is no "safe" way to pile them up: it takes being
right about something. One pick a week can be the double, worth twice its points.

The points of a pick are fixed when it is made. Picks close at kickoff, and what GridSim and The Market picked is
frozen then as well. Results come from the schedule; nothing about the score is stored, it is counted again each time.

Everything is one small file, game/pickem.json in the data folder:
{"players": [{"id", "name", "icon"}],
 "picks":   {game_id: {player_id: {"team", "p", "points", "at"}}},
 "doubles": {"2026-16": {player_id: game_id}},
 "bots":    {game_id: {"season", "week", "home", "away", "p_mkt", "p_sim", "ko", "at"}},     (ko: kickoff)
 "bot_doubles": {"2026-16": {"gridsim": game_id, "market": game_id}},
 "seen":    {player_id: [game_id, ...]},          (results already shown to that player)
 "removed": [player_id, ...]}                     (players taken out on purpose: a restored backup leaves them out)
"""
from __future__ import annotations

import datetime as dt
import json
import os
import time
import uuid
from pathlib import Path

from .config import Config

GRIDSIM, MARKET = "gridsim", "market"
BOTS = {GRIDSIM: {"id": GRIDSIM, "name": "GridSim", "icon": "🤖", "bot": True},
        MARKET: {"id": MARKET, "name": "The Market", "icon": "🏦", "bot": True}}
ICONS = ("🏈", "🦅", "🐻", "🦁", "🐬", "🐎", "🔥", "⚡", "👑", "🍕", "🐟", "🎩")
MAX_PLAYERS, MAX_NAME = 8, 18
P_MIN, P_MAX = 0.10, 0.95                       # a pick is never worth more than 100 points or less than 11
UPSET, GIANT = 0.35, 0.20


# ---- the file -----------------------------------------------------------------------------------------------------

def path(cfg: Config) -> Path:
    return cfg.resolve_path("game") / "pickem.json"


def empty() -> dict:
    return {"players": [], "picks": {}, "doubles": {}, "bots": {}, "bot_doubles": {}, "seen": {}, "removed": []}


class Unreadable(RuntimeError):
    """The file exists but cannot be read: never write over it."""


def load(cfg: Config) -> dict:
    p = path(cfg)
    if not p.exists():
        return empty()
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise Unreadable(f"{p} could not be read ({type(e).__name__})") from e
    if not isinstance(doc, dict):
        raise Unreadable(f"{p} does not hold a game")
    return {**empty(), **doc}


def _write(p: Path, doc: dict) -> None:
    tmp = p.with_name(f"{p.name}.{os.getpid()}.partial")
    tmp.write_text(json.dumps(doc, indent=1, ensure_ascii=False), encoding="utf-8")
    for wait in (0, 0.2, 0.5, 1, 2):            # Windows: a sync tool may have the file open for a moment
        time.sleep(wait)
        try:
            os.replace(tmp, p)
            return
        except PermissionError:
            if wait == 2:
                tmp.unlink(missing_ok=True)
                raise


def _change(cfg: Config, fn):
    """Read, change and write under a lock (two windows may be open). fn may return False for "nothing changed"."""
    from .userdata import file_lock
    p = path(cfg)
    p.parent.mkdir(parents=True, exist_ok=True)
    with file_lock(p):
        doc = load(cfg)
        out = fn(doc)
        if out is not False:
            _write(p, doc)
    return out


# ---- chances and points ---------------------------------------------------------------------------------------------

def points_for(p: float) -> int:
    return int(round(10.0 / min(max(float(p), P_MIN), P_MAX)))


def market_chance(game: dict, quotes: dict | None = None) -> float | None:
    """The market's chance that the HOME team wins: Kalshi's price from the last price check if there is one, else
    the betting line in the schedule."""
    h, a = game["home_team"], game["away_team"]
    ml = (quotes or {}).get("moneyline") or {}
    mids = [(ml.get(t) or {}).get("mid") if (ml.get(t) or {}).get("yes_bid") and (ml.get(t) or {}).get("yes_ask") else None
            for t in (h, a)]
    if mids[0] and mids[1]:
        return float(mids[0]) / (float(mids[0]) + float(mids[1]))
    if mids[0] or mids[1]:
        return float(mids[0]) if mids[0] else 1.0 - float(mids[1])
    if game.get("home_moneyline") is not None and game.get("away_moneyline") is not None:
        from .metrics import ml_to_prob
        p = ml_to_prob(game["home_moneyline"], game["away_moneyline"])
        if p is not None:
            return float(p)
    if game.get("spread_line") is not None:
        from . import books
        return float(books.spread_win(books.anchor_spread(float(game["spread_line"]), 0.5)))
    return None


def sim_chance(cfg: Config, game: dict) -> float | None:
    """GridSim's chance that the home team wins (a tie counts half): its current simulation, else its last lock-in."""
    from .api import RunRequest, cached_summary
    from .live import pred_dir
    s = cached_summary(RunRequest(home=game["home_team"], away=game["away_team"], season=int(game["season"]),
                                  week=int(game["week"]), market_lines=True), cfg)
    if s is None:
        d = pred_dir(cfg, int(game["season"]), int(game["week"]))
        for f in sorted(d.glob(f"{game['game_id']}__*.json"), reverse=True) if d.exists() else []:
            try:
                s = json.loads(f.read_text(encoding="utf-8"))
                break
            except (OSError, ValueError):
                continue
    return _p_home(s)


def _p_home(s: dict | None) -> float | None:
    try:
        w = s["win"]
        return float(w["home"]["p"]) + 0.5 * float((w.get("tie") or {}).get("p") or 0.0)
    except (KeyError, TypeError, ValueError):
        return None


def chances(cfg: Config, season: int, week: int, games: list[dict]) -> dict:
    """{game_id: {"mkt": p_home | None, "sim": p_home | None}} for the games of a week. No network, no simulation."""
    from .scanner import _read_snapshot
    snap = (_read_snapshot(cfg, season, week).get("games") or {})
    return {g["game_id"]: {"mkt": market_chance(g, snap.get(g["game_id"])), "sim": sim_chance(cfg, g)} for g in games}


def started(game: dict, now: dt.datetime | None = None) -> bool:
    from .live import kickoff_utc
    if game.get("home_score") is not None:
        return True
    ko = kickoff_utc(game)
    return ko is not None and ko <= (now or dt.datetime.now(dt.timezone.utc))


OVER_BY = dt.timedelta(hours=4, minutes=30)                       # even an overtime game with a delay is done by then


# ---- games that are on (gridsim.watch.scoreboard) -------------------------------------------------------------------

def live_rows(games: list[dict], board: list[dict] | None) -> dict:
    """{game_id: the live scoreboard's row of that very game}. Two teams can meet twice in a season, so the kickoff has
    to fit as well."""
    from .live import kickoff_utc
    out, by = {}, {}
    for g in games:
        by.setdefault((g["home_team"], g["away_team"]), []).append(g)
    for r in board or []:
        try:
            ko = dt.datetime.fromisoformat(str(r["kickoff_utc"]).replace("Z", "+00:00"))
        except (KeyError, ValueError):
            continue
        for g in by.get((r.get("home"), r.get("away")), []):
            k = kickoff_utc(g)
            if k and abs(k - ko) < dt.timedelta(days=3):
                out[g["game_id"]] = r
    return out


def with_finals(games: list[dict], rows: dict, now_too: bool = False) -> list[dict]:
    """The games with the final scores the live scoreboard already knows (the schedule gets them hours later). A score
    the schedule has is never touched. now_too: also the scores of games still going on, as if they ended now."""
    out = []
    for g in games:
        r = rows.get(g["game_id"])
        if r and g.get("home_score") is None and (r["state"] == "post" or (now_too and r["state"] == "in")):
            g = {**g, "home_score": int(r["home_score"]), "away_score": int(r["away_score"])}
        out.append(g)
    return out


def stage(g: dict, row: dict | None, now: dt.datetime | None = None) -> str:
    """"pre" (picks are open), "in" (it has kicked off), "late" (it must be over, but nobody has told us the score),
    "off" (postponed or called off) or "post" (it is over)."""
    if g.get("home_score") is not None or (row and row["state"] == "post"):
        return "post"
    if row and row["state"] in ("in", "off"):
        return row["state"]
    if not started(g, now):
        return "pre"
    return "late" if started(g, (now or dt.datetime.now(dt.timezone.utc)) - OVER_BY) else "in"


# ---- playing --------------------------------------------------------------------------------------------------------

def _free_name(doc: dict, name: str, but: str | None = None) -> str:
    name = " ".join(str(name or "").split())[:MAX_NAME].strip()
    if not name:
        raise ValueError("Type a name first.")
    if name.casefold() in {p["name"].casefold() for p in [*doc["players"], *BOTS.values()] if p["id"] != but}:
        raise ValueError(f"There is already a player called {name}.")
    return name


def rename_player(cfg: Config, player: str, name: str) -> None:
    def fn(doc):
        p = next((p for p in doc["players"] if p["id"] == player), None)
        if p is None:
            raise ValueError("That player is not in the game.")
        p["name"] = _free_name(doc, name, but=player)
    _change(cfg, fn)


def remove_player(cfg: Config, player: str) -> None:
    """Take a player and all their picks out of the game, for good."""
    def fn(doc):
        doc["players"] = [p for p in doc["players"] if p["id"] != player]
        doc["picks"] = {g: left for g, x in doc["picks"].items() if (left := {k: v for k, v in x.items() if k != player})}
        for d in doc["doubles"].values():
            d.pop(player, None)
        doc["seen"].pop(player, None)
        doc["removed"] = sorted({*doc["removed"], player})
    _change(cfg, fn)


def add_player(cfg: Config, name: str, icon: str | None = None) -> dict:
    def fn(doc):
        nm = _free_name(doc, name)
        if len(doc["players"]) >= MAX_PLAYERS:
            raise ValueError(f"The table is full ({MAX_PLAYERS} players).")
        used = {p.get("icon") for p in doc["players"]}
        pl = {"id": uuid.uuid4().hex[:8], "name": nm,
              "icon": icon or next((i for i in ICONS if i not in used), ICONS[0])}
        doc["players"].append(pl)
        return pl
    return _change(cfg, fn)


def _record(doc: dict, game: dict, ch: dict, now: dt.datetime) -> bool:
    """Note what GridSim and The Market think of a game that has not started. True when something changed."""
    r = lambda x: None if x is None else round(float(x), 3)  # noqa: E731
    old = doc["bots"].get(game["game_id"]) or {}
    # a chance that cannot be told right now (sims being redone after new data) keeps the last one
    new = {"p_mkt": r(ch.get("mkt")) if ch.get("mkt") is not None else old.get("p_mkt"),
           "p_sim": r(ch.get("sim")) if ch.get("sim") is not None else old.get("p_sim")}
    new["ko"] = _kickoff(game)
    if old and all(old.get(k) == v for k, v in new.items()):
        return False
    doc["bots"][game["game_id"]] = {"season": int(game["season"]), "week": int(game["week"]), "home": game["home_team"],
                                    "away": game["away_team"], **new, "at": now.isoformat(timespec="seconds")}
    return True


def _kickoff(game: dict) -> str | None:
    from .live import kickoff_utc
    ko = kickoff_utc(game)
    return ko.isoformat(timespec="minutes") if ko else None


def _locked_in(cfg: Config, game: dict) -> float | None:
    """GridSim's chance for the home team in its last lock-in made before the kickoff."""
    from .live import kickoff_utc, pred_dir
    ko, best = kickoff_utc(game), (None, None)
    d = pred_dir(cfg, int(game["season"]), int(game["week"]))
    for f in d.glob(f"{game['game_id']}__*.json") if d.exists() and ko else []:
        try:
            s = json.loads(f.read_text(encoding="utf-8"))
            at = dt.datetime.fromisoformat(str(s["created_utc"]).replace("Z", "+00:00"))
            p = _p_home(s)
        except (OSError, ValueError, KeyError, TypeError):
            continue
        at = at if at.tzinfo else at.replace(tzinfo=dt.timezone.utc)
        if p is not None and at < ko and (best[0] is None or at > best[0]):
            best = (at, p)
    return best[1]


def _set_bot_doubles(doc: dict, games: list[dict], now: dt.datetime) -> bool:
    """GridSim doubles the pick it expects most from, The Market its biggest favorite, among the games in play. Like
    yours, a double stays where it is once that game has kicked off."""
    if not games:
        return False
    by = {g["game_id"]: g for g in games}
    d = doc["bot_doubles"].setdefault(_wk(games[0]["season"], games[0]["week"]), {})
    before = dict(d)
    for bot in BOTS:
        if d.get(bot) in by and started(by[d[bot]], now) and doc["picks"].get(d[bot]):
            continue
        val = {}
        for gid, g in by.items():
            b = bot_pick(bot, doc["bots"].get(gid)) if doc["picks"].get(gid) and not started(g, now) else None
            if b:
                val[gid] = b["own"] * (b["points"] if bot == GRIDSIM else 1)
        if val:
            d[bot] = max(val, key=lambda k: (val[k], k))
        else:
            d.pop(bot, None)
    return d != before


def note_week(cfg: Config, games: list[dict], ch: dict, now: dt.datetime | None = None) -> None:
    """Keep GridSim's and The Market's picks up to date until each kickoff; after it they are never touched. games:
    all games of the week. (A game GridSim had locked in before kickoff while nobody had the page open still counts.)"""
    now = now or dt.datetime.now(dt.timezone.utc)

    def fn(doc):
        done = [_record(doc, g, ch.get(g["game_id"]) or {}, now) for g in games if not started(g, now)]
        for g in games:
            b = doc["bots"].get(g["game_id"])
            if b and b.get("p_sim") is None and started(g, now) and doc["picks"].get(g["game_id"]):
                p = _locked_in(cfg, g)
                if p is not None:
                    b["p_sim"] = round(p, 3)
                    done.append(True)
        done.append(_set_bot_doubles(doc, games, now))
        return any(done)
    if load(cfg)["players"]:
        _change(cfg, fn)


def refresh(cfg: Config) -> None:
    """note_week for the current week from what is on this PC: the background work calls it after a lock-in and a price
    check, so GridSim plays even when nobody opens the page before kickoff."""
    if not path(cfg).exists():
        return
    from .api import week_slate
    season, week, games = week_slate(cfg)
    note_week(cfg, games, chances(cfg, season, week, games))


def pick(cfg: Config, player: str, game: dict, team: str | None, ch: dict, now: dt.datetime | None = None) -> dict | None:
    """Pick a team (None takes the pick back). Refused after kickoff. The points are fixed now; picking the same team
    again changes nothing."""
    now = now or dt.datetime.now(dt.timezone.utc)
    gid, h, a = game["game_id"], game["home_team"], game["away_team"]
    if team not in (h, a, None):
        raise ValueError(f"{team} does not play in this game.")

    def fn(doc):
        if player not in {p["id"] for p in doc["players"]}:
            raise ValueError("That player is not in the game.")
        if started(game, now):
            raise ValueError("Too late: this game has already kicked off.")
        mine = doc["picks"].setdefault(gid, {})
        if team is None:
            mine.pop(player, None)
            if not mine:
                doc["picks"].pop(gid)
            for d in doc["doubles"].values():
                if d.get(player) == gid:
                    d.pop(player)
            return None
        if (mine.get(player) or {}).get("team") == team:
            return False
        if ch.get("mkt") is None:
            raise ValueError("There is no line for this game yet, so its points cannot be set. Try again later.")
        _record(doc, game, ch, now)
        p = float(ch["mkt"]) if team == h else 1.0 - float(ch["mkt"])
        mine[player] = {"team": team, "p": round(p, 3), "points": points_for(p), "at": now.isoformat(timespec="seconds")}
        return mine[player]
    return _change(cfg, fn) or None


def _wk(season, week) -> str:
    return f"{int(season)}-{int(week):02d}"


def set_double(cfg: Config, player: str, game: dict, games: list[dict], now: dt.datetime | None = None) -> None:
    """Make this pick the player's double of the week (again = take it off). Once the doubled game has kicked off
    the double is spent."""
    now = now or dt.datetime.now(dt.timezone.utc)
    by = {g["game_id"]: g for g in games}

    def fn(doc):
        gid = game["game_id"]
        d = doc["doubles"].setdefault(_wk(game["season"], game["week"]), {})
        cur = d.get(player)
        if started(game, now):
            raise ValueError("Too late: this game has already kicked off.")
        if player not in (doc["picks"].get(gid) or {}):
            raise ValueError("Pick a winner first, then double it.")
        if cur and cur != gid and cur in by and started(by[cur], now):
            raise ValueError("Your double of this week is already in play.")
        if cur == gid:
            d.pop(player)
        else:
            d[player] = gid
    _change(cfg, fn)


# ---- the score ------------------------------------------------------------------------------------------------------

def bot_pick(bot: str, b: dict | None) -> dict | None:
    """What GridSim or The Market picked in a game (from its frozen chances), with the points at the market's price."""
    if not b or b.get("p_mkt") is None:
        return None
    p = b.get("p_sim") if bot == GRIDSIM else b["p_mkt"]
    if p is None:
        return None
    home = float(p) >= 0.5
    pm = float(b["p_mkt"]) if home else 1.0 - float(b["p_mkt"])
    return {"team": b["home"] if home else b["away"], "p": pm, "points": points_for(pm),
            "own": float(p) if home else 1.0 - float(p)}


def _winner(g: dict | None) -> str | None:
    """The team that won, "TIE", or None while there is no result."""
    if not g or g.get("home_score") is None or g.get("away_score") is None:
        return None
    d = int(g["home_score"]) - int(g["away_score"])
    return "TIE" if d == 0 else g["home_team"] if d > 0 else g["away_team"]


def score(doc: dict, sched: list[dict], season: int) -> dict:
    """The season so far. sched: the season's games in order of kickoff. Only games at least one player picked count
    ("in play"); GridSim and The Market have a pick in each of them.
    {"players": [stats, best first], "weeks": {week: {"done", "points": {id: n}, "winners": [id], "games": n}},
     "in_play": n, "final": n}
    stats: {id, name, icon, bot, points, right, wrong, ties, pending, missed, streak, best_streak, weeks_won, upsets,
            best (the right pick worth most), results: [{game_id, week, team, opp, p, points, got, double, won}]}"""
    games = [g for g in sorted(sched, key=lambda g: (str(g.get("gameday") or ""), str(g.get("gametime") or ""), g["game_id"]))
             if int(g["season"]) == int(season) and doc["picks"].get(g["game_id"])]
    people = [dict(p) for p in doc["players"]] + [dict(b) for b in BOTS.values()]
    weeks: dict = {}
    open_weeks = {int(g["week"]) for g in sched if int(g["season"]) == int(season) and _winner(g) is None}
    for g in games:
        w = weeks.setdefault(int(g["week"]), {"games": 0, "final": 0, "points": {p["id"]: 0 for p in people}, "winners": []})
        w["games"] += 1
        w["final"] += _winner(g) is not None
    for p in people:
        p.update(points=0, right=0, wrong=0, ties=0, pending=0, missed=0, streak=0, best_streak=0, weeks_won=0, upsets=0,
                 best=None, results=[])
        for g in games:
            gid, wk = g["game_id"], int(g["week"])
            if p.get("bot"):
                pk, dbl = bot_pick(p["id"], doc["bots"].get(gid)), (doc["bot_doubles"].get(_wk(season, wk)) or {}).get(p["id"]) == gid
            else:
                pk = doc["picks"][gid].get(p["id"])
                dbl = (doc["doubles"].get(_wk(season, wk)) or {}).get(p["id"]) == gid
            win = _winner(g)
            if pk is None:
                p["missed"] += win is not None
                continue
            worth = int(pk["points"]) * (2 if dbl else 1)
            r = {"game_id": gid, "week": wk, "team": pk["team"], "home": g["home_team"], "away": g["away_team"],
                 "opp": g["away_team"] if pk["team"] == g["home_team"] else g["home_team"], "p": float(pk["p"]),
                 "points": worth, "double": dbl, "won": None, "got": 0, "home_score": g.get("home_score"),
                 "away_score": g.get("away_score")}
            p["results"].append(r)
            if win is None:
                p["pending"] += 1
            elif win == "TIE":
                p["ties"] += 1
                r["won"] = "tie"
            elif win == pk["team"]:
                r["won"], r["got"] = True, worth
                p["right"] += 1
                p["points"] += worth
                weeks[wk]["points"][p["id"]] += worth
                p["streak"] = max(p["streak"], 0) + 1
                p["best_streak"] = max(p["best_streak"], p["streak"])
                p["upsets"] += r["p"] <= UPSET
                if p["best"] is None or worth > p["best"]["got"]:
                    p["best"] = r
            else:
                r["won"] = False
                p["wrong"] += 1
                p["streak"] = min(p["streak"], 0) - 1
    for wk, w in weeks.items():
        w["done"] = wk not in open_weeks                     # (every game of the week, also those nobody picked)
        top = max(w["points"].values(), default=0)
        if w["done"] and top > 0:
            w["winners"] = [i for i, n in w["points"].items() if n == top]
    for p in people:
        p["weeks_won"] = sum(p["id"] in w["winners"] for w in weeks.values())
        p["trophies"] = [] if p.get("bot") else trophies(p, weeks)
    people.sort(key=lambda p: (-p["points"], -p["right"], bool(p.get("bot")), p["name"].casefold()))
    return {"players": people, "weeks": weeks, "in_play": len(games), "final": sum(w["final"] for w in weeks.values())}


TROPHIES = [
    ("first", "🎯", "On the board", "Get your first pick right"),
    ("upset", "😱", "Called it", f"Get an underdog at {100 * UPSET:.0f}% or less right"),
    ("giant", "🗿", "Giant slayer", f"Get a long shot at {100 * GIANT:.0f}% or less right"),
    ("hot", "🔥", "On fire", "5 right in a row"),
    ("nuclear", "☢️", "Unconscious", "10 right in a row"),
    ("double", "💥", "Double trouble", "Get your double right"),
    ("robot", "🤖", "Robot slayer", "Beat GridSim over a finished week (5 or more games)"),
    ("bank", "🏦", "Broke the bank", "Beat The Market over a finished week (5 or more games)"),
    ("both", "👑", "Top of the table", "Finish a week (5 or more games) ahead of everyone"),
    ("perfect", "💎", "Flawless", "A finished week with 5 or more picks and every one right"),
    ("card", "📋", "Full card", "Pick 12 or more games in one week"),
    ("century", "💯", "Century", "100 points in one week"),
]


def trophies(p: dict, weeks: dict) -> list[str]:
    got = set()
    res = p["results"]
    if p["right"]:
        got.add("first")
    if any(r["won"] is True and r["p"] <= UPSET for r in res):
        got.add("upset")
    if any(r["won"] is True and r["p"] <= GIANT for r in res):
        got.add("giant")
    if p["best_streak"] >= 5:
        got.add("hot")
    if p["best_streak"] >= 10:
        got.add("nuclear")
    if any(r["won"] is True and r["double"] for r in res):
        got.add("double")
    for wk, w in weeks.items():
        mine = [r for r in res if r["week"] == wk]
        n = w["points"][p["id"]]
        if len(mine) >= 12:
            got.add("card")
        if n >= 100:
            got.add("century")
        if not w["done"] or len(mine) < 5:
            continue
        if n > w["points"][GRIDSIM]:
            got.add("robot")
        if n > w["points"][MARKET]:
            got.add("bank")
        if w["winners"] == [p["id"]]:
            got.add("both")
        if all(r["won"] is True for r in mine):
            got.add("perfect")
    return [k for k, *_ in TROPHIES if k in got]


def news(doc: dict, stats: dict) -> list[dict]:
    """A player's results they have not been shown yet."""
    seen = set(doc["seen"].get(stats["id"], []))
    return [r for r in stats["results"] if r["won"] is not None and r["game_id"] not in seen]


def mark_seen(cfg: Config, player: str, game_ids: list[str]) -> None:
    def fn(doc):
        have = doc["seen"].setdefault(player, [])
        new = [g for g in game_ids if g not in have]
        have += new
        return bool(new)
    _change(cfg, fn)


# ---- trash talk -----------------------------------------------------------------------------------------------------

def banter(table: dict, me: dict) -> str:
    """One line from GridSim about where things stand. The same standings always get the same line."""
    sim = next(p for p in table["players"] if p["id"] == GRIDSIM)
    n, gap = me["right"] + me["wrong"], me["points"] - sim["points"]
    if not me["results"]:
        lines = ["I've played every game this week a few thousand times. You've got a gut feeling. Let's go.",
                 "My picks are in. I'm not nervous. I can't be, I'm a spreadsheet with ambition."]
    elif n == 0:
        lines = ["Bold picks. I'd say good luck, but I've seen the simulations.",
                 "Locked in, are we? No takebacks after kickoff. For either of us."]
        his = {r["game_id"]: r["team"] for r in sim["results"]}
        if any(his.get(r["game_id"], r["team"]) != r["team"] for r in me["results"]):
            lines = ["Interesting. We don't agree on everything here. One of us is going to be insufferable."]
    elif me["streak"] >= 5:
        lines = [f"{me['streak']} in a row? Fine. I'm checking your laptop for a time machine.",
                 f"{me['streak']} straight. I'm recalculating. It's not helping."]
    elif me["streak"] <= -4:
        lines = [f"{-me['streak']} misses in a row. Have you considered picking the other team?",
                 "You're due! That's not how math works, but you're due."]
    elif gap >= 50:
        lines = [f"You're up {gap}. I'd like to request a recount.",
                 f"{gap} points behind a human. My developer can never know."]
    elif gap > 0:
        lines = [f"You're {gap} up. Enjoy it. I don't sleep.", f"Up by {gap}. Cute. I've simulated my comeback already."]
    elif gap == 0:
        lines = ["All square. The next one hurts somebody.", "Tied. I was hoping this would be more embarrassing for you."]
    elif gap > -50:
        lines = [f"I'm up {-gap}. One good long shot and you've got me. Not that I'm worried.",
                 f"{-gap} points. That's nothing. That's one upset. Please don't pick an upset."]
    else:
        lines = [f"I'm up {-gap}. Want me to turn the difficulty down?",
                 f"{-gap} points clear. I'm starting to feel bad. I'm not, but I'm starting to."]
    return lines[(me["right"] * 7 + me["wrong"] * 3 + len(me["results"])) % len(lines)]


# ---- bringing two copies together -----------------------------------------------------------------------------------

def merge(mine: dict, other: dict) -> tuple[dict, int]:
    """Bring another copy of the game into this one (a restored backup, an old folder): what is missing here is
    added, nothing here is changed. A player of the same name is the same player; one removed here stays removed.
    Returns (document, number of picks and players added)."""
    out, added = {**empty(), **mine}, 0
    other = {**empty(), **other}
    out["removed"] = sorted({*out["removed"], *other["removed"]} - {p["id"] for p in out["players"]})
    ids, names, out["players"] = {p["id"] for p in out["players"]}, {p["name"].casefold(): p["id"] for p in out["players"]}, list(out["players"])
    who = {}                                                 # their id -> the id here
    for p in other["players"]:
        if p["id"] in out["removed"]:
            continue
        if p["id"] in ids or p["name"].casefold() in names:
            who[p["id"]] = p["id"] if p["id"] in ids else names[p["name"].casefold()]
            continue
        out["players"].append(p)
        who[p["id"]] = p["id"]
        added += 1
    for gid, picks in other["picks"].items():
        for pid, pk in picks.items():
            if pid in who and who[pid] not in out["picks"].get(gid, {}):
                out["picks"].setdefault(gid, {})[who[pid]] = pk
                added += 1
    for wk, d in other["doubles"].items():
        for pid, gid in d.items():
            if pid in who and other["picks"].get(gid, {}).get(pid) == out["picks"].get(gid, {}).get(who[pid]):
                out["doubles"].setdefault(wk, {}).setdefault(who[pid], gid)
    for gid, b in other["bots"].items():
        out["bots"].setdefault(gid, b)
    for wk, d in other["bot_doubles"].items():
        out["bot_doubles"][wk] = {**d, **out["bot_doubles"].get(wk, {})}
    for pid, seen in other["seen"].items():
        if pid in who:
            out["seen"][who[pid]] = sorted(set(out["seen"].get(who[pid], [])) | set(seen))
    return out, added


def inventory(doc: dict, now: dt.datetime | None = None) -> list[str]:
    """What must never go missing from the file: its players, and their picks of games that have kicked off (earlier
    ones can be taken back on purpose). Used by the backups' "your data looks lost" check."""
    now = now or dt.datetime.now(dt.timezone.utc)
    out = [f"player {i}" for i in {*(p["id"] for p in doc.get("players", [])), *doc.get("removed", [])}]
    for gid, picks in (doc.get("picks") or {}).items():
        ko = ((doc.get("bots") or {}).get(gid) or {}).get("ko")
        if ko and dt.datetime.fromisoformat(ko) <= now:
            out += [f"{pid} {gid}" for pid in picks]
    return sorted(out)
