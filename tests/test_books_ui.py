"""Kalshi against the sportsbooks, on the pages: the board's sportsbooks column and its wording (app/common.py), the
Game, This Week, Signals and Parlays pages with and without sportsbook data, and what the two guides say about it.
No network (urllib is blocked), no simulation, no real data folder: a made-up week, Kalshi and sportsbook lines."""
import ast
import copy
import csv
import datetime as dt
import json
import re
import sys
import urllib.request
from pathlib import Path

import numpy as np
import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "app"
sys.path.insert(0, str(APP))

from gridsim import books as B  # noqa: E402
from gridsim import gaps, markets, scanner  # noqa: E402
from gridsim.config import load_config  # noqa: E402

UTC = dt.timezone.utc
KEY = "0ddsKEY-5ecret-7f3a9c1e2b4d6f80a3f"
MY_FILES = [APP / "common.py", *(APP / "pages" / n for n in ("game.py", "this_week.py", "signals.py", "parlay.py"))]


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    calls = []

    def blocked(*a, **k):
        calls.append(a)
        raise OSError("tests never use the network")

    monkeypatch.setattr(urllib.request, "urlopen", blocked)
    yield
    assert not calls, "a test reached for the network"


@pytest.fixture
def env(tmp_path, monkeypatch):
    """A data folder, a data cache and a state folder of their own, no key, nothing remembered from another test.
    The pages load their own settings, so the scratch data cache is set where they read it: config.local.yaml."""
    import streamlit as st
    gd = tmp_path / "gd"
    gd.mkdir()
    monkeypatch.setenv("GRIDSIM_DATA", str(gd))
    monkeypatch.setenv("GRIDSIM_STATE", str(tmp_path / "state"))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("ODDS_API_KEY", raising=False)
    monkeypatch.syspath_prepend(str(APP))
    (gd / "config.local.yaml").write_text(yaml.safe_dump({"data": {"cache_dir": str(tmp_path / "cache")}}), encoding="utf-8")
    (tmp_path / "cache").mkdir()
    B._MEMO.clear()
    B._SCHED.clear()
    st.cache_data.clear()
    downloads = []                                # (the football data is fetched by a library of its own, not by urllib)
    from gridsim import data
    monkeypatch.setattr(data, "nfl_client", lambda: downloads.append(1) or pytest.fail("a page downloaded football data"))
    cfg = load_config()
    assert B.cache_path(cfg).parent == tmp_path / "cache" and cfg.resolve_path("signals") == gd / "signals"
    yield {"tmp": tmp_path, "gd": gd, "cfg": cfg}
    st.cache_data.clear()
    assert not downloads, "a test downloaded football data"


def with_key(monkeypatch):
    monkeypatch.setenv("ODDS_API_KEY", KEY)


def iso(d):
    return d.astimezone(UTC).isoformat(timespec="seconds")


# ---- a made-up week ----------------------------------------------------------------------------------------------------

def _game(home, away, hours=30.0):
    from gridsim.live import ET
    ko = (dt.datetime.now(UTC) + dt.timedelta(hours=hours)).astimezone(ET)
    return {"game_id": f"2026_16_{away}_{home}", "season": 2026, "week": 16, "game_type": "REG", "home_team": home,
            "away_team": away, "gameday": ko.strftime("%Y-%m-%d"), "gametime": ko.strftime("%H:%M"), "home_score": None,
            "away_score": None, "spread_line": 3.0, "total_line": 44.5, "home_moneyline": -150, "away_moneyline": 130,
            "location": "Home", "roof": "outdoors"}


def odds_event(game, fetched, books=6):
    """The feed's entry for one game: every book has the home team by 3 at even money, total 44.5 (the home team
    then wins about 60% of the time)."""
    from gridsim.live import kickoff_utc
    full = {v: k for k, v in markets.ODDS_NAMES.items()}
    h, a = full[game["home_team"]], full[game["away_team"]]
    upd = iso(fetched - dt.timedelta(minutes=1))
    bks = []
    for key in B.DEFAULTS["bookmakers"][:books]:
        ms = [{"key": "h2h", "last_update": upd, "outcomes": [{"name": h, "price": 1.62}, {"name": a, "price": 2.40}]},
              {"key": "spreads", "last_update": upd,
               "outcomes": [{"name": h, "price": 1.91, "point": -3.0}, {"name": a, "price": 1.91, "point": 3.0}]},
              {"key": "totals", "last_update": upd,
               "outcomes": [{"name": "Over", "price": 1.91, "point": 44.5}, {"name": "Under", "price": 1.91, "point": 44.5}]}]
        bks.append({"key": key, "last_update": upd, "markets": ms})
    return {"id": game["game_id"], "commence_time": iso(kickoff_utc(game)), "home_team": h, "away_team": a, "bookmakers": bks}


def q(ticker, yes_ask, vol=5000, size=3000, **kw):
    return {"ticker": ticker, "yes_bid": round(yes_ask - 0.02, 2), "yes_ask": yes_ask, "mid": round(yes_ask - 0.01, 2),
            "no_bid": round(1 - yes_ask, 2), "no_ask": round(1 - yes_ask + 0.02, 2), "spread": 0.02, "volume": vol,
            "yes_ask_size": size, "yes_bid_size": size, "url": f"https://kalshi.com/markets/kxnflgame/nfl-game/{ticker.lower()}",
            **kw}


def kalshi(game, quoted):
    """Kalshi's contracts for one game: the home team at 52¢ (the sportsbooks: about 60%), home by over 3.5 at 39¢
    (45.6%) but hardly traded, a strike far from the line, and one total."""
    H, A = game["home_team"], game["away_team"]
    return {"moneyline": {H: q(f"G-{H}", 0.52), A: q(f"G-{A}", 0.44)},
            "spread": [{**q(f"S-{H}3", 0.39, vol=10), "team": H, "line": 3.5}, {**q(f"S-{H}14", 0.20), "team": H, "line": 14.5}],
            "total": [{**q(f"T-{H}44", 0.48), "line": 44.5, "strike": 44.5}],
            "fetched_utc": iso(quoted + dt.timedelta(seconds=5)), "quotes_utc": iso(quoted)}


def summary(home, away):
    """A simulation result with everything the Game page draws (no play-by-play data needed)."""
    from gridsim.engine import NS, S, SimResults
    from gridsim.report import summarize
    rng = np.random.default_rng(3)
    n = 400
    st = np.zeros((n, 2, NS))
    st[:, 0, S["pts"]] = rng.integers(10, 35, n)
    st[:, 1, S["pts"]] = rng.integers(7, 31, n)
    res = SimResults(home, away, st, {"neutral": False, "playoff": False, "seed": 11})
    s = summarize(res, -3.0, 44.5, {"window_seasons": [2025]}, "abc123",
                  {"market": {"spread_home": -3.0, "total": 44.5, "home_ml": -150, "away_ml": 130}})
    s = json.loads(json.dumps(s, default=float))
    s["created_utc"] = dt.datetime.now(UTC).isoformat()
    return s


@pytest.fixture
def week(env, monkeypatch):
    """Two upcoming games with sims. week["save"](books=True, books_age_min=0) writes what a price check leaves
    behind: the Kalshi snapshot (with the sportsbooks' consensus when there is any), the sportsbook lines file and the
    record of the gaps."""
    from gridsim import api
    import common
    games = [_game("KC", "DET"), _game("BUF", "NE", hours=33)]
    sims = {(g["home_team"], g["away_team"]): summary(g["home_team"], g["away_team"]) for g in games}
    monkeypatch.setattr(api, "week_slate", lambda cfg_, s=None, w=None: (2026, 16, games))
    monkeypatch.setattr(scanner, "week_slate", lambda cfg_, s=None, w=None: (2026, 16, games))
    monkeypatch.setattr(api, "cached_summary", lambda req, cfg_: copy.deepcopy(sims.get((req.home, req.away))))
    monkeypatch.setattr(scanner, "cached_summary", lambda req, cfg_: copy.deepcopy(sims.get((req.home, req.away))))
    monkeypatch.setattr(api, "run_game", lambda *a, **k: pytest.fail("a page simulated a game"))
    live = {}
    monkeypatch.setattr(common, "_kalshi_contracts", lambda gid, home, away, day: copy.deepcopy(live[(home, away)]))
    # the pages never start the background jobs in a test
    from gridsim import autopilot
    monkeypatch.setattr(autopilot, "start_if_due", lambda *a, **k: "nothing")
    monkeypatch.setattr(autopilot, "ensure_ticker", lambda *a, **k: False)

    def save(books=True, books_age_min=0.0, record=True):
        cfg = load_config()
        now = dt.datetime.now(UTC)
        fetched = now - dt.timedelta(minutes=books_age_min, seconds=20)
        if books:
            B._write_json(B.cache_path(cfg), {"fetched_utc": iso(fetched), "events": [odds_event(g, fetched) for g in games]})
        snap, rows, compared = {}, [], 0
        for g in games:
            mk = kalshi(g, now)
            live[(g["home_team"], g["away_team"])] = copy.deepcopy(mk)
            gaps.attach(cfg, mk, g, now)
            n, grows = gaps.compare(cfg, mk, g, now)
            compared += bool(n)
            rows += grows
            snap[g["game_id"]] = mk
        sd = cfg.resolve_path("signals") / "snapshots"
        sd.mkdir(parents=True, exist_ok=True)
        (sd / f"2026_wk16_{now.strftime('%Y%m%dT%H%M%SZ')}.json").write_text(
            json.dumps({"ts_utc": now.isoformat(), "season": 2026, "week": 16, "games": snap}), encoding="utf-8")
        if record:
            gaps.record(cfg, rows, now, games=compared, season=2026, week=16)
        return {"cfg": cfg, "snap": snap, "gap_rows": rows, "now": now, "fetched": fetched}

    return {"games": games, "save": save, **env}


def page(name, monkeypatch=None):
    """One page as a script of its own. (A page that links to another one needs the whole app's menu for that link:
    pass monkeypatch and the link is left out.)"""
    import streamlit as st
    import streamlit.delta_generator as dg
    from streamlit.testing.v1 import AppTest
    dg._use_warning_has_been_displayed = True      # (skip Streamlit's once-per-process "am I in a prompt?" stack walk)
    if monkeypatch is not None:
        monkeypatch.setattr(st, "page_link", lambda *a, **k: None)
    at = AppTest.from_file(str(APP / "pages" / name), default_timeout=90)
    at.session_state["_via_app"] = True                                # (as when opened through the app)
    return at


def said(at) -> str:
    """Everything a page says: boxes, captions, running text and the tables."""
    parts = [el.value for kind in ("success", "info", "warning", "error", "caption", "markdown") for el in getattr(at, kind)]
    return "\n".join(parts + [el.proto.body for el in at.html])


def tables(at) -> list[dict]:
    """The page's tables that fit: [{"head": [...], "classes": {heading: css classes}, "rows": [[cell, ...]]}]."""
    import html
    out = []
    for el in at.html:
        for tb in re.findall(r'<div class="tbl".*?</table>', el.proto.body, flags=re.S):
            ths = re.findall(r'<th class="([^"]*)"[^>]*>(.*?)</th>', tb, flags=re.S)
            head = [html.unescape(h).replace("\u00ad", "") for _, h in ths]
            rows = [[html.unescape(re.sub("<.*?>", "", td)) for td in re.findall(r"<td[^>]*>(.*?)</td>", tr, flags=re.S)]
                    for tr in re.findall(r"<tr>(.*?)</tr>", tb, flags=re.S)[1:]]
            out.append({"head": head, "classes": {h: c for h, (c, _) in zip(head, ths)}, "rows": rows})
    return out


def table_with(at, *headings):
    return next(t for t in tables(at) if all(h in t["head"] for h in headings))


def col(t, heading):
    i = t["head"].index(heading)
    return [r[i] for r in t["rows"]]


def no_latex(at):
    """Two dollar signs in one piece of running text make Streamlit set what is between them as a formula."""
    for kind in ("caption", "markdown", "info"):
        for el in getattr(at, kind):
            if "sportsbook" in el.value.lower():
                assert el.value.count("$") < 2, el.value


# ---- the board: its sportsbooks column -------------------------------------------------------------------------------

def board_rows(cfg, game, books_age_min=0.0, with_books=True):
    now = dt.datetime.now(UTC)
    fetched = now - dt.timedelta(minutes=books_age_min, seconds=20)
    mk = kalshi(game, now)
    if with_books:
        mk["books"] = B.consensus(odds_event(game, fetched), fetched, game, cfg)
        assert mk["books"]["ok"]
    return scanner.game_board(cfg, summary(game["home_team"], game["away_team"]), mk, trust={}, now=now, gap_trust={})


def test_the_board_names_kalshi_and_shows_the_sportsbooks_chance(env, monkeypatch):
    import common
    with_key(monkeypatch)
    rows = board_rows(env["cfg"], _game("KC", "DET"))
    t = common.board_table(rows)
    assert list(t[0]) == ["rating", "you buy", "costs", "pays", "Kalshi", "sportsbooks", "GridSim", "edge", "lean", "catch", "open"]
    by = {r["you buy"]: r for r in t}
    kc = next(r for r in rows if r["ticker"] == "G-KC" and r["side"] == "YES")
    assert kc["base"] == "books" and by["KC wins"]["Kalshi"] == "51%" and by["KC wins"]["sportsbooks"] == "60%"
    assert by["KC wins"]["open"].startswith("https://kalshi.com/") and by["KC wins"]["edge"] == pytest.approx(100 * kc["gap"])
    assert by["KC wins by 14.5+"]["sportsbooks"].endswith("\nnot used")          # outside the range the method was checked on
    assert "market" not in t[0] and "game" in common.board_table(rows, game=True)[0]
    # every heading explains itself, the edge in the design's words
    assert set(t[0]) <= set(common.BOARD_HELP)
    assert common.BOARD_HELP["edge"] == ("The best outside estimate minus the cost. The estimate is the sportsbooks' fair chance "
                                         "when it was taken together with Kalshi's price; otherwise Kalshi's own middle price.")
    got = []
    monkeypatch.setattr(common.st, "html", got.append)
    common.board(rows)
    html = got[0]
    assert '<th class="n b" title="The chance the sportsbooks give it' in html and "sports\u00adbooks</th>" in html
    assert '<a href="https://kalshi.com/' in html and ">Kalshi ↗</a>" in html and "th.b { white-space: normal; }" in common._APP_CSS


def test_an_old_sportsbook_number_is_shown_with_its_age_and_never_as_the_base(env, monkeypatch):
    import common
    with_key(monkeypatch)
    rows = board_rows(env["cfg"], _game("KC", "DET"), books_age_min=180)
    kc = next(r for r in rows if r["ticker"] == "G-KC" and r["side"] == "YES")
    assert kc["base"] == "kalshi" and kc["p_books"] is not None
    assert common.books_cell(kc) == "60% · 3 h old"
    t = {r["you buy"]: r for r in common.board_table(rows)}
    assert t["KC wins"]["sportsbooks"] == "60%\n3 h old" and t["KC wins"]["edge"] < 0     # the edge is Kalshi's own, as before
    cap = common.books_caption(rows, dt.datetime.now(UTC) - dt.timedelta(minutes=180))
    assert cap.startswith("Sportsbooks: 6 books from ") and cap.endswith(
        "older than these Kalshi prices: shown for comparison, not used for the edge.")
    assert common.books_cell({"p_books": None}) is None and common.books_cell({"p_books": 0.456, "base": "books"}) == "46%"
    assert common.books_cell({"p_books": 0.4, "base": "kalshi", "books_pair_min": 40.0,
                              "books_why": "the sportsbook lines are 40 minutes older than these Kalshi prices"}) == "40% · 40 min old"
    assert common.age_text(20) == "20 min" and common.age_text(200) == "3 h" and common.age_text(3 * 1440) == "3 days"


def test_the_caption_says_how_many_books_when_and_whether_they_were_taken_together(env, monkeypatch):
    import common
    with_key(monkeypatch)
    now = dt.datetime.now(UTC)
    rows = board_rows(env["cfg"], _game("KC", "DET"))
    cap = common.books_caption(rows, now)
    assert cap == f"Sportsbooks: 6 books at {common.clock(now)}, taken with these Kalshi prices."
    assert re.fullmatch(r"1?\d:\d\d [AP]M", common.clock(now))
    assert re.fullmatch(r"[A-Z][a-z]{2} 1?\d:\d\d [AP]M", common.clock(now - dt.timedelta(days=3)))
    assert re.fullmatch(r"[A-Z][a-z]{2} \d\d?, 1?\d:\d\d [AP]M", common.clock(now - dt.timedelta(days=30)))
    assert common.clock("not a time") == ""
    # the rows the sportsbooks' number is not used for, and why, once per reason
    why = common.books_reasons(rows)
    assert why == "more than 10.5 points from the sportsbooks' point spread"
    two = rows + [{"books_n": 6, "p_books": 0.3, "base": "kalshi", "books_why": "more than 9.5 points from the sportsbooks' total of 44.5"},
                  {"books_n": 6, "p_books": 0.3, "base": "kalshi", "books_why": "more than 9.5 points from the sportsbooks' total of 51"},
                  {"books_n": 6, "p_books": 0.3, "base": "kalshi", "books_why": "more than 9.5 points from the sportsbooks' total of 38.5"}]
    assert common.books_reasons(two) == ("more than 9.5 points from the sportsbooks' total (3 rows); "
                                         "more than 10.5 points from the sportsbooks' point spread (2 rows)")
    # too few books: no number at all, said with the reason
    few = [{"books_n": 3, "p_books": None, "base": "kalshi",
            "books_why": "only 3 sportsbooks had a fresh line (at least 5 are needed)"}]
    assert common.books_caption(few, now) == (f"Sportsbooks at {common.clock(now)}: no usable number here "
                                              "(only 3 sportsbooks had a fresh line (at least 5 are needed)).")
    # a key, but nothing saved with these prices
    assert common.books_caption(board_rows(env["cfg"], _game("KC", "DET"), with_books=False)).startswith("Sportsbooks: no lines saved")


def test_without_a_key_there_is_one_line_and_the_table_is_the_one_it_always_was(env, monkeypatch):
    import common
    rows = board_rows(env["cfg"], _game("KC", "DET"), with_books=False)
    assert common.books_off_text() == B.MSG_NO_KEY == "Sportsbook comparison is off. Add a free key under Settings → Sportsbooks."
    assert common.books_caption(rows) == B.MSG_NO_KEY
    t = common.board_table(rows)
    assert list(t[0]) == ["rating", "you buy", "costs", "pays", "Kalshi", "GridSim", "edge", "lean", "catch", "open"]
    assert common.board_hide(False, False) == {"pays": 3} and common.board_hide(True, False) == {"pays": 2, "Kalshi": 3}
    # with the column, one more column goes at each step, so the table is never wider than before
    for game in (False, True):
        cols = len(t[0]) + game
        old, new = common.board_hide(game, False), common.board_hide(game, True)
        for level in (2, 3):
            assert cols + 1 - sum(v <= level for v in new.values()) <= cols - sum(v <= level for v in old.values())
    # saved sportsbook numbers are still shown after the key is taken away
    assert "sportsbooks" in common.board_table(board_rows(env["cfg"], _game("KC", "DET")))[0]
    # switched off in the settings: its own sentence
    (env["gd"] / "config.local.yaml").write_text(yaml.safe_dump({"data": {"cache_dir": str(env["tmp"] / "cache")},
                                                                 "books": {"enabled": False}}), encoding="utf-8")
    with_key(monkeypatch)
    assert common.books_off_text() == B.MSG_OFF
    # the note that explains the numbers mentions the sportsbooks only when they are compared
    got = []
    monkeypatch.setattr(common, "callout", lambda body, tone="warn": got.append(body))
    common.blend_note()
    (env["gd"] / "config.local.yaml").write_text(yaml.safe_dump({"data": {"cache_dir": str(env["tmp"] / "cache")}}), encoding="utf-8")
    common.blend_note()
    assert "sportsbooks" not in got[0] and common.BOOKS_BASE_NOTE in got[1] and got[1].startswith(got[0])


def test_the_week_board_is_read_again_when_a_books_setting_or_the_gap_record_changes(week, monkeypatch):
    import common
    week["save"]()
    stamps = []
    monkeypatch.setattr(common, "_week_board", lambda season, wk, stamp, cfg_hash: stamps.append((stamp, cfg_hash)) or {"games": {}})
    common.week_board(None, None)
    common.week_board(None, None)
    assert stamps[0] == stamps[1]
    local = week["gd"] / "config.local.yaml"
    local.write_text(yaml.safe_dump({"data": {"cache_dir": str(week["tmp"] / "cache")}, "books": {"min_gap": 0.03}}), encoding="utf-8")
    common.week_board(None, None)
    assert stamps[2][0] != stamps[1][0] and stamps[2][1] == stamps[1][1]          # (books is not part of the config hash)
    gaps.graded_path(load_config()).write_text("ts_utc\n", encoding="utf-8")
    common.week_board(None, None)
    assert stamps[3][0] != stamps[2][0]


def test_the_week_board_knows_when_its_sportsbook_lines_were_taken(week, monkeypatch):
    import common
    with_key(monkeypatch)
    saved = week["save"](books_age_min=120)
    wb = common.week_board(None, None)
    assert abs((dt.datetime.fromisoformat(wb["books_utc"]) - saved["fetched"]).total_seconds()) < 5
    rows = [r for g in wb["games"].values() for r in g["rows"]]
    assert rows and all(r["base"] == "kalshi" for r in rows)
    assert "older than those Kalshi prices" in common.books_caption(rows, wb["books_utc"], prices="those Kalshi prices")


# ---- the pages ---------------------------------------------------------------------------------------------------------

def graded(cfg, level, games, clv, market="moneyline"):
    """`games` finished games with two graded gaps each at one level, Kalshi's price having moved `clv` since."""
    rows = []
    for i in range(games):
        for j in range(2):
            price = 0.40 + 0.01 * j
            won = (i + j) % 2 == 0
            c = clv + (0.004 if i % 2 else -0.004)
            rows.append({"ts_utc": f"2026-11-{1 + i % 28:02d}T17:{j:02d}:00+00:00", "season": 2026, "week": 9 + i // 16,
                         "game_id": f"2026_{9 + i // 16:02d}_{level[0].upper()}A{i}_{level[0].upper()}H{i}",
                         "kickoff_utc": f"2026-11-{1 + i % 28:02d}T18:00:00+00:00", "hours_to_kickoff": 0.75, "market": market,
                         "ticker": f"T-{level}-{i}-{j}", "label": "X wins", "side": "YES", "price": price, "fee": 0.017,
                         "p_kalshi": price - 0.01, "p_books": price + 0.06, "gap": 0.043, "err": 0.01, "disp": 0.004,
                         "threshold": 0.034, "n_books": 9, "books_age_min": 0.4, "pair_gap_s": 12, "depth_dollars": 300,
                         "spread": 0.02, "volume": 4000, "level": level, "why": "", "ladder_rev": 1, "won": won,
                         "pnl": (1 / (price + 0.017) - 1) if won else -1.0, "closing": price + c, "clv": c,
                         "closing_books": price + 0.05, "clv_books": 0.033})
    p = gaps.graded_path(cfg)
    new = not p.exists()
    with open(p, "a", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=gaps.GRADED_FIELDS)
        if new:
            w.writeheader()
        w.writerows(rows)


def test_signals_page_with_sportsbooks(week, monkeypatch):
    with_key(monkeypatch)
    saved = week["save"]()
    assert {r["level"] for r in saved["gap_rows"]} == {"flag", "thin"}
    graded(saved["cfg"], "flag", 4, 0.02)                 # too few to say
    graded(saved["cfg"], "thin", 34, 0.02)                # moved toward the sportsbooks
    graded(saved["cfg"], "near", 31, -0.001)              # no clear move
    at = page("signals.py")
    at.session_state["set_season"] = 2026      # the season the made-up data is in, whatever today is
    at = at.run()
    assert not at.exception
    text = said(at)
    assert "#### Kalshi against the sportsbooks" in text and B.MSG_NO_KEY not in text
    assert any(c.value.startswith("Sportsbooks: 6 books at ") and c.value.endswith("taken with these Kalshi prices.") for c in at.caption)
    assert any(c.value.startswith("Sportsbooks last read ") and "free lookup credits left this month" in c.value for c in at.caption)
    # the board: Kalshi's chance, the sportsbooks' chance, an edge that stands on it and is not proven
    b = table_with(at, "rating", "GridSim")
    assert b["head"] == ["rating", "game", "you buy", "costs", "pays", "Kalshi", "sportsbooks", "GridSim", "edge", "lean", "catch", "open"]
    assert b["classes"]["pays"].endswith("w2") and b["classes"]["lean"].endswith("w2") and b["classes"]["Kalshi"].endswith("w3")
    kc = next(r for r in b["rows"] if r[1] == "DET @ KC" and r[2] == "KC wins")
    assert kc[0] == "🟡 Unproven" and kc[5] == "51%" and kc[6] == "60%" and kc[8].startswith("+")
    assert "no record yet on sportsbook gaps in who-wins contracts" in kc[10]
    # the last comparison's gaps
    g = table_with(at, "cost then", "gap")
    assert g["head"] == ["rating", "game", "you buy", "cost then", "cost now", "Kalshi", "sportsbooks", "gap", "catch", "open"]
    assert len(g["rows"]) == len(saved["gap_rows"]) and set(col(g, "rating")) == {"🟡 Unproven", "🟠 Catch"}
    top = g["rows"][0]
    assert top[2] == "KC wins" and top[3] == top[4] == "54¢" and top[5] == "51%" and top[6] == "60%" and top[7].startswith("+")
    thin = next(r for r in g["rows"] if r[2] == "KC wins by 3.5+")
    assert thin[0] == "🟠 Catch" and "hardly traded" in thin[8]
    assert any(c.value.startswith("Both were read together at ") and "(2 games compared)" in c.value for c in at.caption)
    # the record, and what it says
    lines = next(m.value for m in at.markdown if "so far: too few to say." in m.value)
    assert "could be bought (🟡 🟢): 4 games so far: too few to say." in lines
    assert re.search(r"thin market \(🟠\): in 34 games Kalshi's price moved 2\.0¢ toward the sportsbooks' number by kickoff \(±0\.\d\)\.\n", lines)
    assert re.search(r"Under the threshold \(▫️\): in 31 games Kalshi's price moved 0\.1¢ away from the sportsbooks' number by kickoff "
                     r"\(±0\.\d\)\. That is inside its margin of error: no clear move either way\.", lines)
    rec = table_with(at, "gaps", "reading")
    assert rec["head"] == ["gaps", "type", "games", "contracts", "won %", "needed %", "moved", "±", "after fee",
                           "vs books' close", "P&L (units)", "reading"]
    allrows = {r[0]: r for r in rec["rows"] if r[1] == "All types"}
    assert allrows["🟡 🟢 over the threshold"][11] == "too few to say" and allrows["🟡 🟢 over the threshold"][2] == "4"
    assert allrows["🟠 over it, thin market"][11] == "toward the sportsbooks" and allrows["🟠 over it, thin market"][6] == "+2.0¢"
    assert allrows["▫️ under the threshold"][11] == "no clear move"
    assert "graded games so far: who wins 4" in text
    no_latex(at)


def test_signals_page_without_a_key_says_so_once_and_changes_nothing_else(week):
    week["save"](books=False)
    at = page("signals.py")
    at.session_state["set_season"] = 2026      # the season the made-up data is in, whatever today is
    at = at.run()
    assert not at.exception
    text = said(at)
    assert text.count(B.MSG_NO_KEY) == 1 and B.MSG_NO_KEY in [i.value for i in at.info]
    b = table_with(at, "rating", "GridSim")
    assert b["head"] == ["rating", "game", "you buy", "costs", "pays", "Kalshi", "GridSim", "edge", "lean", "catch", "open"]
    assert b["classes"]["pays"].endswith("w2") and b["classes"]["Kalshi"].endswith("w3") and "w" not in b["classes"]["lean"]
    assert not any("cost then" in t["head"] or "reading" in t["head"] for t in tables(at))
    assert "Sportsbooks last read" not in text and "No comparison yet" not in text and "With the sportsbooks" not in text


def test_signals_page_with_a_key_and_nothing_read_yet(week, monkeypatch):
    with_key(monkeypatch)
    week["save"](books=False)
    at = page("signals.py")
    at.session_state["set_season"] = 2026      # the season the made-up data is in, whatever today is
    at = at.run()
    assert not at.exception
    text = said(at)
    assert B.MSG_NO_KEY not in text and "No sportsbook lines yet" in text and "No comparison yet." in text
    assert any(c.value.startswith("Sportsbooks: no lines saved with these prices.") for c in at.caption)
    b = table_with(at, "rating", "GridSim")
    assert "sportsbooks" in b["head"] and set(col(b, "sportsbooks")) == {"—"}
    assert KEY not in text


def test_scan_now_is_a_manual_look(week, monkeypatch):
    with_key(monkeypatch)
    week["save"]()
    asked = []
    monkeypatch.setattr(scanner, "scan", lambda cfg, season=None, wk=None, **kw: asked.append(kw) or [])
    at = page("signals.py")
    at.session_state["set_season"] = 2026      # the season the made-up data is in, whatever today is
    at = at.run()
    next(b for b in at.button if b.label == "Scan now").click().run()
    assert not at.exception and len(asked) == 1 and asked[0]["manual"] is True and asked[0]["notify_on"] is False


def test_this_week_page_names_all_three_chances_on_the_card(week, monkeypatch):
    with_key(monkeypatch)
    week["save"]()
    at = page("this_week.py").run()
    assert not at.exception
    line = next(c.value for c in at.caption if c.value.startswith("Kalshi: ") and "KC wins" in c.value)
    assert re.search(r"top: KC wins at 54¢ \(Kalshi 51%, sportsbooks 60%, GridSim \d+%\) 🟡", line), line
    assert any(c.value.startswith("Sportsbooks: 6 books at ") and c.value.endswith("taken with those Kalshi prices.") for c in at.caption)
    no_latex(at)


def test_this_week_page_without_a_key(week):
    week["save"](books=False)
    at = page("this_week.py").run()
    assert not at.exception
    assert [c.value for c in at.caption].count(B.MSG_NO_KEY) == 1
    line = next(c.value for c in at.caption if c.value.startswith("Kalshi: "))
    assert "sportsbooks" not in line and re.search(r"\(Kalshi \d+%, GridSim \d+%\)", line)


def test_game_page_puts_the_saved_sportsbook_lines_next_to_the_live_kalshi_prices(week, monkeypatch):
    with_key(monkeypatch)
    week["save"]()
    at = page("game.py", monkeypatch).run()
    assert not at.exception
    assert any(c.value.startswith("Sportsbooks: 6 books at ") and c.value.endswith("taken with these Kalshi prices.") for c in at.caption)
    b = table_with(at, "rating", "GridSim")
    assert b["head"] == ["rating", "you buy", "costs", "pays", "Kalshi", "sportsbooks", "GridSim", "edge", "lean", "catch", "open"]
    kc = next(r for r in b["rows"] if r[1] == "KC wins")
    assert kc[0] == "🟡 Unproven" and kc[5] == "60%"
    far = next(r for r in b["rows"] if r[1] == "KC wins by 14.5+")
    assert far[5].endswith("not used")
    assert any(c.value == "Sportsbooks' number missing or not used where: more than 10.5 points from the sportsbooks' point spread."
               for c in at.caption)
    text = said(at)
    assert re.search(r"Top of the list</div><div class=\"v\">KC wins</div><div class=\"n\">costs 54¢ · Kalshi 51% · sportsbooks 60% · GridSim", text)
    how = next(m.value for m in at.markdown if m.value.startswith("- **You buy**"))
    assert "- **Sportsbooks** — " in how and "- **When the sportsbooks' lines were read within 15 minutes of Kalshi's prices**" in how
    assert "only from 2 points plus an allowance" in how and how.count("$") < 2         # (a pair would be set as a formula)
    no_latex(at)


def test_game_page_with_old_lines_and_without_a_key(week, monkeypatch):
    with_key(monkeypatch)
    week["save"](books_age_min=200)
    at = page("game.py", monkeypatch).run()
    assert not at.exception
    assert any(c.value.startswith("Sportsbooks: 6 books from ") and
               c.value.endswith("older than these Kalshi prices: shown for comparison, not used for the edge.") for c in at.caption)
    b = table_with(at, "rating", "GridSim")
    kc = next(r for r in b["rows"] if r[1] == "KC wins")
    assert kc[5] == "60%\n3 h old" and kc[0] != "🟡 Unproven" and kc[7].startswith("-")      # no edge from an old number
    # no key: the saved lines are gone from the page's own read, and the page says the one line
    monkeypatch.delenv("ODDS_API_KEY")
    B.cache_path(load_config()).unlink()
    import streamlit as st
    st.cache_data.clear()
    B._MEMO.clear()
    at = page("game.py", monkeypatch).run()
    assert not at.exception
    assert [c.value for c in at.caption].count(B.MSG_NO_KEY) == 1
    assert "sportsbooks" not in table_with(at, "rating", "GridSim")["head"]


def test_parlay_page_says_what_the_adjusted_chance_stands_on(week, monkeypatch):
    with_key(monkeypatch)
    week["save"]()
    at = page("parlay.py").run()
    assert not at.exception
    text = said(at)
    assert "Parlays are always measured against Kalshi's own price" in text and "for comparison only" in text
    assert any(c.value.startswith("Sportsbooks: 6 books at ") for c in at.caption)
    # the made-up week has every home team 8 points under the sportsbooks' number: no parlay may show a value from that
    assert "Value per" not in text or "+" not in "".join(t for t in text.split("Value per")[1:2])[:40]
    no_latex(at)


# ---- rules for these files ---------------------------------------------------------------------------------------------

def test_the_pages_only_read_what_the_price_check_saved():
    """No page asks the sportsbooks (or spends a lookup): they read files. And the one line is the library's."""
    for p in MY_FILES:
        text = p.read_text(encoding="utf-8")
        tree = ast.parse(text)
        for n in ast.walk(tree):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute):
                assert n.func.attr not in ("refresh", "_refresh", "check_key", "_http_get", "fetch_due"), (p.name, n.lineno)
        assert "urllib" not in text and "the-odds-api" not in text and "Sportsbook comparison is off" not in text, p.name
        assert "st.dataframe(" not in text and "st.data_editor(" not in text, p.name
    sig = (APP / "pages" / "signals.py").read_text(encoding="utf-8")
    assert sig.count("scanner.scan(") == 1 and "manual=True" in sig


# ---- the guides --------------------------------------------------------------------------------------------------------

def test_the_guides_say_what_the_program_does():
    bc = B.DEFAULTS
    gs = (ROOT / "GETTING_STARTED.md").read_text(encoding="utf-8")
    assert "\n## Kalshi against the sportsbooks\n" in gs
    sec = gs.split("\n## Kalshi against the sportsbooks\n")[1].split("\n## ")[0]
    flat = " ".join(sec.split())
    for must in ("Settings → Sportsbooks", "the-odds-api.com", "too few to say", "never places", "Save key",
                 f"{int(bc['pair_max_gap_minutes'])} minutes", f"{100 * bc['min_gap']:.0f} points",
                 f"at least {bc['min_books']} sportsbooks", f"{bc['monthly_credits']} "):
        assert must in flat, must
    assert B.MSG_NO_KEY in flat
    assert re.search(r"\n1\. .*\n(.*\n)*?2\. .*\n(.*\n)*?3\. ", sec)                 # the key, in numbered steps
    assert "**market**'s own (the middle of Kalshi's buy and sell" not in gs          # the old column name is gone
    dec = (ROOT / "DECISIONS.md").read_text(encoding="utf-8")
    assert "\n## Kalshi against the sportsbooks (2026-12-17)\n" in dec
    d = " ".join(dec.split("\n## Kalshi against the sportsbooks (2026-12-17)\n")[1].split("\n## ")[0].split())
    for must in ("0.61037", "0.61433", "1,960 games", "3,236 games", "0.84", "2.0", "23 looks", "69 credits",
                 "min_gap", "LADDER_REV", "not proven"):
        assert must in d, must
    for name in ("min_books", "pair_max_gap_minutes", "max_market_age_minutes", "ml_spread_check", "spread_range_points",
                 "total_range_points", "max_main_spread", "strong_gap"):
        assert name in d, name
    assert "sportsbooks" in (ROOT / "README.md").read_text(encoding="utf-8")
