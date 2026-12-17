"""Kalshi against the sportsbooks, wired in: the sportsbooks' number on the board (markets.both_sides,
scanner.game_board), the price check that saves it and records the gaps (scanner.scan, gridsim/gaps.py), the grading
of those gaps and their own trust gate. No network: urllib is blocked, Kalshi and The Odds API are stand-ins."""
import ast
import csv
import datetime as dt
import json
import re
import urllib.request
import zipfile
from pathlib import Path

import polars as pl
import pytest

from gridsim import books as B
from gridsim import config as gconfig
from gridsim import gaps, markets, scanner, userdata
from gridsim.config import load_config
from gridsim.markets import both_sides, contract_rows, sim_probs

UTC = dt.timezone.utc
ROOT = Path(__file__).resolve().parents[1]
FETCHED = dt.datetime(2026, 12, 20, 17, 15, tzinfo=UTC)          # the sportsbooks, 45 minutes before a 1 PM ET kickoff
QUOTED = FETCHED + dt.timedelta(seconds=20)                      # Kalshi, read right after
NOW = FETCHED + dt.timedelta(minutes=1)
KEY = "0ddsKEY-5ecret-7f3a9c1e2b4d6f80a3f"
KC_DET = {"game_id": "2026_16_DET_KC", "season": 2026, "week": 16, "game_type": "REG", "gameday": "2026-12-20",
          "gametime": "13:00", "home_team": "KC", "away_team": "DET", "home_score": None}
BOOK_KEYS = {"p_books", "base", "gap", "books_err", "books_disp", "books_n", "books_age_min", "books_pair_min", "books_why"}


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
def cfg(tmp_path, monkeypatch):
    """A data folder and a data cache of its own (never the real ones), no key, empty module memory."""
    monkeypatch.setenv("GRIDSIM_DATA", str(tmp_path / "gd"))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("ODDS_API_KEY", raising=False)
    (tmp_path / "gd").mkdir()
    B._MEMO.clear()
    B._SCHED.clear()
    c = load_config(use_local=False).copy_with({"data.cache_dir": str(tmp_path / "cache")})
    assert B.cache_path(c).parent == tmp_path / "cache" and c.raw["market_blend"]["weight"] == 0.0
    return c


def _w(cfg, w):
    cfg.raw["market_blend"]["weight"] = w
    return cfg


def iso(d):
    return d.astimezone(UTC).isoformat(timespec="seconds")


def make_event(home, away, books=6, h2h=(1.62, 2.40), sp=(-3.0, 1.91, 1.91), tot=(44.5, 1.91, 1.91),
               commence="2026-12-20T18:00:00Z", updated="2026-12-20T17:14:00Z"):
    """A feed event where every book posts the same lines. sp = (home point, home price, away price)."""
    full = {v: k for k, v in markets.ODDS_NAMES.items()}
    h, a = full[home], full[away]
    bks = []
    for key in B.DEFAULTS["bookmakers"][:books]:
        ms = [{"key": "h2h", "last_update": updated, "outcomes": [{"name": h, "price": h2h[0]}, {"name": a, "price": h2h[1]}]},
              {"key": "spreads", "last_update": updated,
               "outcomes": [{"name": h, "price": sp[1], "point": sp[0]}, {"name": a, "price": sp[2], "point": -sp[0]}]},
              {"key": "totals", "last_update": updated,
               "outcomes": [{"name": "Over", "price": tot[1], "point": tot[0]}, {"name": "Under", "price": tot[2], "point": tot[0]}]}]
        bks.append({"key": key, "last_update": updated, "markets": ms})
    return {"id": "e", "commence_time": commence, "home_team": h, "away_team": a, "bookmakers": bks}


def consensus(cfg, **kw):
    """KC favoured by 3 at even money, total 44.5, six books: spread location 3.447, KC wins about 60%."""
    bk = B.consensus(make_event("KC", "DET", **kw), FETCHED, KC_DET, cfg)
    assert bk["ok"] and bk["spread"]["line"] == 3.0 and bk["ml"]["n"] == 6
    return bk


def summ(p_home=0.55, home="KC", away="DET", n=2000, created=NOW):
    wins = round(100 * p_home)
    return {"matchup": {"home": home, "away": away}, "n_sims": n, "created_utc": created.isoformat(),
            "win": {"home": {"p": p_home}, "away": {"p": 1 - p_home}, "tie": {"p": 0.0}},
            "hist": {"margin": {"values": [-7, 3], "counts": [100 - wins, wins]},
                     "total": {"values": [38, 50], "counts": [60, 40]}}}


def q(ticker, yes_ask, vol=5000, size=3000, **kw):
    return {"ticker": ticker, "yes_bid": yes_ask - 0.02, "yes_ask": yes_ask, "mid": yes_ask - 0.01, "no_bid": 1 - yes_ask,
            "no_ask": 1 - yes_ask + 0.02, "spread": 0.02, "volume": vol, "yes_ask_size": size, "yes_bid_size": size,
            "url": f"https://kalshi.com/x/{ticker}", **kw}


def mk(bk=None, quoted=QUOTED, kc=0.52, kc3=0.39):
    """KC wins at 52¢ (the sportsbooks say about 60%), KC by over 3.5 at 39¢ (they say 45.6%), a far strike, a total."""
    out = {"moneyline": {"KC": q("G-KC", kc), "DET": q("G-DET", 0.50)},
           "spread": [{**q("S-KC3", kc3), "team": "KC", "line": 3.5}, {**q("S-KC14", 0.20), "team": "KC", "line": 14.5}],
           "total": [{**q("T-44", 0.48), "line": 44.5, "strike": 44.5}],
           "fetched_utc": iso(quoted + dt.timedelta(seconds=5)), "quotes_utc": iso(quoted)}
    if bk is not None:
        out["books"] = bk
    return out


def pick(rows, ticker, side="YES"):
    return next(r for r in rows if r["ticker"] == ticker and r["side"] == side)


# ---- the old code, word for word: what "unchanged" is measured against -------------------------------------------------

def old_sim_probs(summary, mk_):
    from gridsim.api import cover_from_hist
    from gridsim.report import moe
    H = summary["matchup"]["home"]
    n = summary["n_sims"]
    out = []
    p_home = summary["win"]["home"]["p"]
    p_away = summary["win"]["away"]["p"]
    A = summary["matchup"]["away"]
    for team, q_ in mk_.get("moneyline", {}).items():
        p = p_home if team == H else p_away
        out.append({"market": "moneyline", "label": f"{team} wins", "p_yes": p, **q_, "team": team,
                    "other": A if team == H else H})
    for q_ in mk_.get("spread", []):
        line = -q_["line"] if q_["team"] == H else q_["line"]
        c = cover_from_hist(summary["hist"]["margin"], line, "spread")
        p = c["hit"] if q_["team"] == H else c["miss"]
        out.append({"market": "spread", "label": f"{q_['team']} wins by {q_['line']}+", "p_yes": p, **q_,
                    "other": A if q_["team"] == H else H})
    for q_ in mk_.get("total", []):
        c = cover_from_hist(summary["hist"]["total"], q_["line"], "total")
        out.append({"market": "total", "label": f"over {q_['line']}", "p_yes": c["hit"], **q_})
    for r in out:
        r["moe"] = moe(r["p_yes"], n)
    return out


def old_both_sides(rows, cfg):
    w = markets.blend_weight(cfg)
    out = []
    for r in rows:
        mid = r.get("mid")
        if r.get("yes_bid") is None or r.get("yes_ask") is None:
            mid = None
        for side, price, p in (("YES", r.get("yes_ask"), r["p_yes"]), ("NO", r.get("no_ask"), 1 - r["p_yes"])):
            if price is None or price <= 0 or price >= 1:
                continue
            f = markets.fee(price, cfg)
            cost = price + f
            if cost >= 1:
                continue
            pm = price if mid is None else (mid if side == "YES" else 1 - mid)
            pm = min(max(pm, 0.0), price)
            adj = pm + w * (p - pm)
            e = adj - cost
            out.append({**r, "side": side, "what": markets.side_text(r, side), "price": price, "fee": f, "cost": cost,
                        "p_side": p, "p_market": pm, "p_adj": adj, "lean": p - cost, "edge": e,
                        "ev_per_dollar": e / cost, "pays": 1.0 / cost})
    return out


# ---- 5. both_sides ---------------------------------------------------------------------------------------------------

def test_without_sportsbooks_every_number_is_what_it_was(cfg):
    odd = mk()
    odd["moneyline"]["DET"].update(yes_bid=None, mid=0.99)                 # nobody bidding
    odd["total"].append({**q("T-99", 0.99), "line": 60.5, "strike": 60.5})  # costs a dollar with the fee: not listed
    odd["spread"].append({**q("S-DET7", 0.11), "team": "DET", "line": 7.5})
    for m in (mk(), odd):
        assert sim_probs(summ(), m) == old_sim_probs(summ(), m)
        assert [list(r) for r in sim_probs(summ(), m)] == [list(r) for r in old_sim_probs(summ(), m)]   # same columns, same order
        for w in (0.0, 0.37, 1.0):
            new, old = both_sides(sim_probs(summ(), m), _w(cfg, w)), old_both_sides(old_sim_probs(summ(), m), _w(cfg, w))
            assert len(new) == len(old) > 0
            for a, b in zip(new, old):
                assert {k: a[k] for k in b} == b                          # exactly equal, not approximately
                assert set(a) - set(b) == BOOK_KEYS and a["base"] == "kalshi" and a["p_books"] is None
                assert a["gap"] is None and a["books_why"] == ""
    # ... and a game the sportsbooks had nothing on is the same again
    none = B.consensus(None, FETCHED, KC_DET, cfg)
    for a, b in zip(both_sides(sim_probs(summ(), mk()), _w(cfg, 0.0), books=none, quotes_utc=QUOTED, now=NOW),
                    old_both_sides(old_sim_probs(summ(), mk()), cfg)):
        assert {k: a[k] for k in b} == b and a["base"] == "kalshi" and a["p_books"] is None
        assert "no lines" in a["books_why"]


def test_contract_rows_is_sim_probs_without_the_sim(cfg):
    rows, sim = contract_rows(mk(), "KC", "DET"), sim_probs(summ(), mk())
    assert [{k: v for k, v in s.items() if k not in ("p_yes", "moe")} for s in sim] == rows
    assert [r["label"] for r in rows] == ["KC wins", "DET wins", "KC wins by 3.5+", "KC wins by 14.5+", "over 44.5"]
    assert rows[0]["other"] == "DET" and rows[1]["other"] == "KC" and "other" not in rows[-1]
    # no simulation: the sides are still listed, with Kalshi's own price as the estimate and no lean
    s = pick(both_sides(rows, cfg), "G-KC")
    assert s["p_side"] is None and s["lean"] is None and s["p_adj"] == s["p_market"] == pytest.approx(0.51)


def test_a_usable_pair_puts_the_sportsbooks_number_under_the_edge(cfg):
    bk = consensus(cfg)
    rows = sim_probs(summ(), mk())
    s = both_sides(rows, cfg, books=bk, quotes_utc=QUOTED, now=NOW)
    kc, fair = pick(s, "G-KC"), B.fair_yes({"market": "moneyline", "team": "KC"}, bk, cfg=cfg)
    assert kc["base"] == "books" and kc["books_why"] == "" and kc["p_books"] == fair["p"] == pytest.approx(0.60, abs=0.01)
    assert kc["p_adj"] == kc["p_books"]                                   # weight 0: the outside price is the estimate
    assert kc["gap"] == kc["edge"] == kc["p_books"] - kc["cost"] and kc["cost"] == pytest.approx(0.54)
    assert kc["p_market"] == pytest.approx(0.51) and kc["p_side"] == 0.55 and kc["lean"] == pytest.approx(0.01)
    assert kc["books_err"] == fair["err"] and kc["books_disp"] == 0.0 and kc["books_n"] == 6
    assert kc["books_age_min"] == pytest.approx(1.0) and kc["books_pair_min"] == pytest.approx(1 / 3)
    no = pick(s, "G-KC", "NO")                                            # the other side of the same contract
    assert no["base"] == "books" and no["p_books"] == pytest.approx(1 - kc["p_books"]) and no["gap"] < 0
    k3 = pick(s, "S-KC3")
    assert k3["p_books"] == pytest.approx(0.4564, abs=2e-4) and k3["books_err"] == 0.02 and k3["base"] == "books"
    assert pick(s, "T-44")["p_books"] == pytest.approx(0.5, abs=1e-4)
    # a strike the ladder was not checked on: the number is shown, the base stays Kalshi's own price
    far = pick(s, "S-KC14")
    assert far["base"] == "kalshi" and far["p_books"] is not None and far["p_adj"] == far["p_market"]
    assert "more than 10.5 points" in far["books_why"]
    # with a weight, the sim moves the estimate away from the SPORTSBOOKS' number (not from Kalshi's)
    half = pick(both_sides(rows, _w(cfg, 0.5), books=bk, quotes_utc=QUOTED, now=NOW), "G-KC")
    assert half["p_adj"] == pytest.approx(kc["p_books"] + 0.5 * (0.55 - kc["p_books"])) and half["gap"] == kc["gap"]
    # no simulation at all (the gap record): the same number
    bare = pick(both_sides(contract_rows(mk(), "KC", "DET"), _w(cfg, 0.5), books=bk, quotes_utc=QUOTED, now=NOW), "G-KC")
    assert bare["p_adj"] == bare["p_books"] == kc["p_books"] and bare["p_side"] is None


def test_an_old_sportsbook_number_is_shown_but_never_the_base(cfg):
    bk = consensus(cfg)
    rows = sim_probs(summ(), mk())
    fresh = both_sides(rows, cfg, books=bk, quotes_utc=FETCHED + dt.timedelta(minutes=15), now=NOW)
    assert pick(fresh, "G-KC")["base"] == "books"                         # 15 minutes apart: still together
    later = FETCHED + dt.timedelta(minutes=30)
    s = both_sides(rows, cfg, books=bk, quotes_utc=later, now=later)
    old = {(r["ticker"], r["side"]): r for r in old_both_sides(old_sim_probs(summ(), mk()), cfg)}
    for r in s:
        assert r["base"] == "kalshi" and {k: r[k] for k in old[(r["ticker"], r["side"])]} == old[(r["ticker"], r["side"])]
    kc = pick(s, "G-KC")
    assert kc["p_books"] == pytest.approx(0.60, abs=0.01) and kc["gap"] == pytest.approx(kc["p_books"] - 0.54)
    assert kc["books_why"] == "the sportsbook lines are 30 minutes older than these Kalshi prices"
    assert kc["books_age_min"] == pytest.approx(30.0) and kc["p_adj"] == kc["p_market"]
    hours = pick(both_sides(rows, cfg, books=bk, quotes_utc=FETCHED + dt.timedelta(hours=3), now=NOW), "G-KC")
    assert "3 hours older" in hours["books_why"]
    # nobody bidding at Kalshi: no pair
    lone = mk()
    lone["moneyline"]["KC"].update(yes_bid=None)
    x = pick(both_sides(sim_probs(summ(), lone), cfg, books=bk, quotes_utc=QUOTED, now=NOW), "G-KC")
    assert x["base"] == "kalshi" and x["p_books"] is not None and "no buyer's price" in x["books_why"]
    # the game has started (the kickoff comes with the saved consensus)
    started = {**bk, "kickoff_utc": "2026-12-20T18:00:00+00:00"}
    assert pick(both_sides(rows, cfg, books=started, quotes_utc=QUOTED, now=NOW), "G-KC")["base"] == "books"
    late = dt.datetime(2026, 12, 20, 18, 0, 1, tzinfo=UTC)
    x = pick(both_sides(rows, cfg, books=started, quotes_utc=QUOTED, now=late), "G-KC")
    assert x["base"] == "kalshi" and x["books_why"] == "the game has started"
    # too few books, or who-wins and spread prices that do not fit together: no number at all
    few = B.consensus(make_event("KC", "DET", books=4), FETCHED, KC_DET, cfg)
    x = pick(both_sides(rows, cfg, books=few, quotes_utc=QUOTED, now=NOW), "G-KC")
    assert x["base"] == "kalshi" and x["p_books"] is None and x["gap"] is None and "only 4 sportsbooks" in x["books_why"]
    broken = B.consensus(make_event("KC", "DET", h2h=(1.30, 3.60)), FETCHED, KC_DET, cfg)
    x = pick(both_sides(rows, cfg, books=broken, quotes_utc=QUOTED, now=NOW), "S-KC3")
    assert x["base"] == "kalshi" and x["p_books"] is None and "do not fit together" in x["books_why"]
    assert pick(both_sides(rows, cfg, books=broken, quotes_utc=QUOTED, now=NOW), "T-44")["base"] == "books"   # totals stand alone


# ---- 6. game_board ---------------------------------------------------------------------------------------------------

TRUSTED = {m: {"n": 60, "avg_clv": 0.01, "trusted": True} for m in ("moneyline", "spread", "total")}


def test_a_sportsbook_based_edge_has_to_clear_the_gap_plus_both_allowances(cfg):
    bk = consensus(cfg)
    fair = B.fair_yes({"market": "spread", "team": "KC", "line": 3.5}, bk, cfg=cfg)["p"]
    b = scanner.game_board(cfg, summ(), mk(bk), trust={}, now=NOW, gap_trust={})
    k3 = pick(b, "S-KC3")                                                 # 39¢ + 2¢ fee for 45.6%: 4.6 against 2 + 2 + 0
    assert k3["threshold"] == pytest.approx(0.04) and k3["edge"] == pytest.approx(fair - 0.41) and k3["edge"] > 0.04
    assert k3["rating"] == "unproven" and k3["confidence"] == "watchlist" and not k3["hard"]
    assert k3["catches"] == ["no record yet on sportsbook gaps in spread contracts"]
    one_more = pick(scanner.game_board(cfg, summ(), mk(bk, kc3=0.40), trust={}, now=NOW, gap_trust={}), "S-KC3")
    assert 0.02 < one_more["edge"] < 0.04 and one_more["rating"] == "small" and one_more["catches"] == []
    # the books disagreeing raises the bar by half the difference of their quartiles
    wide = json.loads(json.dumps(bk))
    wide["spread"].update(mu_q25=bk["spread"]["mu"] - 0.5, mu_q75=bk["spread"]["mu"] + 0.5)
    w3 = pick(scanner.game_board(cfg, summ(), mk(wide), trust={}, now=NOW, gap_trust={}), "S-KC3")
    disp = B.fair_yes({"market": "spread", "team": "KC", "line": 3.5}, wide, cfg=cfg)["disp"]
    assert disp > 0.01 and w3["books_disp"] == disp and w3["threshold"] == pytest.approx(0.02 + 0.02 + disp)
    assert w3["edge"] == pytest.approx(k3["edge"]) and w3["rating"] == "small"
    # who-wins: the allowance is the difference between the two ways of taking the bookmaker's margin out (1¢ at least)
    kc = pick(b, "G-KC")
    assert kc["threshold"] == pytest.approx(0.02 + max(0.01, abs(bk["ml"]["p_home"] - bk["ml"]["p_home_prop"])))
    assert kc["rating"] == "unproven" and kc["edge"] == pytest.approx(kc["gap"])
    # books.min_gap is the setting behind it
    cfg.raw["books"]["min_gap"] = 0.03
    assert pick(scanner.game_board(cfg, summ(), mk(bk), trust={}, now=NOW, gap_trust={}), "S-KC3")["rating"] == "small"


def test_never_proven_without_a_record_of_sportsbook_gaps(cfg):
    bk = consensus(cfg)
    # the SIM's record being trusted says nothing about sportsbook gaps
    b = scanner.game_board(cfg, summ(), mk(bk), trust=TRUSTED, now=NOW, gap_trust={})
    assert pick(b, "S-KC3")["rating"] == "unproven" and pick(b, "G-KC")["rating"] == "unproven"
    assert not any(r["rating"] == "signal" for r in b)
    assert not any(r["rating"] == "signal" for r in scanner.game_board(cfg, summ(), mk(bk), trust=TRUSTED, now=NOW))  # (no file)
    only_spread = {"spread": {"n": 55, "avg_clv": 0.02, "trusted": True}, "moneyline": {"n": 80, "avg_clv": -0.01, "trusted": False}}
    b = scanner.game_board(cfg, summ(), mk(bk), trust={}, now=NOW, gap_trust=only_spread)
    k3, kc = pick(b, "S-KC3"), pick(b, "G-KC")
    assert k3["rating"] == "signal" and k3["confidence"] == "moderate" and k3["catches"] == []
    assert kc["rating"] == "unproven" and kc["catches"] == ["no record yet on sportsbook gaps in who-wins contracts"]
    assert b[0] is k3                                                     # cleanest first
    # strong: 2¢ over the threshold (books.strong_gap - books.min_gap)
    strong = pick(scanner.game_board(cfg, summ(), mk(bk, kc3=0.37), trust={}, now=NOW, gap_trust=only_spread), "S-KC3")
    assert strong["edge"] > strong["threshold"] + 0.02 and strong["confidence"] == "strong"
    # 10¢ or more: probably a stale price somewhere
    big = pick(scanner.game_board(cfg, summ(), mk(bk, kc3=0.33), trust={}, now=NOW, gap_trust=only_spread), "S-KC3")
    assert big["edge"] >= 0.10 and big["rating"] == "signal"
    assert big["catches"] == ["unusually large — check the news; one of the two prices is probably old"]


def test_a_gap_that_cannot_really_be_bought_is_a_catch(cfg):
    bk = consensus(cfg)
    thin = mk(bk)
    thin["spread"][0]["volume"] = 10
    r = pick(scanner.game_board(cfg, summ(), thin, trust={}, now=NOW, gap_trust=TRUSTED), "S-KC3")
    assert r["rating"] == "catch" and r["hard"] and r["catches"] == ["hardly traded (10)"]
    wide = mk(bk)
    wide["spread"][0].update(yes_bid=0.33, spread=0.06, mid=0.36)
    assert "buy/sell prices 6¢ apart" in pick(scanner.game_board(cfg, summ(), wide, trust={}, now=NOW, gap_trust=TRUSTED),
                                              "S-KC3")["catches"]
    small = mk(bk)
    small["spread"][0]["yes_ask_size"] = 100
    assert pick(scanner.game_board(cfg, summ(), small, trust={}, now=NOW, gap_trust=TRUSTED), "S-KC3")["catches"] == [
        "only $39 offered at this price"]
    # Kalshi not saying how much is offered counts against a sportsbook-based edge ...
    unknown = mk(bk)
    unknown["spread"][0]["yes_ask_size"] = None
    r = pick(scanner.game_board(cfg, summ(), unknown, trust={}, now=NOW, gap_trust=TRUSTED), "S-KC3")
    assert r["rating"] == "catch" and r["catches"] == ["Kalshi does not show how much is offered at this price"]
    # ... but, as before, not against the sim's own edge
    raw = _w(cfg, 1.0)
    no_books = mk()
    no_books["moneyline"]["KC"]["yes_ask_size"] = None
    r = pick(scanner.game_board(raw, summ(0.65), no_books, trust=TRUSTED, now=NOW), "G-KC")
    assert r["rating"] == "signal" and r["base"] == "kalshi"


def test_the_sims_own_checks_apply_only_when_the_sim_has_a_say(cfg):
    bk = consensus(cfg)
    stale = summ(n=40, created=NOW - dt.timedelta(hours=30))              # 40 sims, a day old: useless as a simulation
    r = pick(scanner.game_board(cfg, stale, mk(bk), trust={}, now=NOW, gap_trust=TRUSTED), "G-KC")
    assert r["rating"] == "signal" and r["catches"] == []                 # weight 0: the sim is not in this number
    r = pick(scanner.game_board(_w(cfg, 0.5), stale, mk(bk, kc=0.45), trust={}, now=NOW, gap_trust=TRUSTED), "G-KC")
    assert r["base"] == "books" and r["rating"] == "catch" and r["edge"] > r["threshold"]
    assert "inside the margin of error" in r["catches"] and "sim is 30 h old" in r["catches"]


def test_rows_not_based_on_the_sportsbooks_are_rated_exactly_as_before(cfg):
    bk = consensus(cfg)
    for w in (0.0, 1.0):
        base = scanner.game_board(_w(cfg, w), summ(0.65), mk(), trust={}, now=NOW)
        late = FETCHED + dt.timedelta(minutes=40)
        with_old = scanner.game_board(_w(cfg, w), summ(0.65), mk(bk, quoted=late), trust={}, now=late)
        assert [(r["ticker"], r["side"], r["rating"], r["edge"], r["catches"], r["confidence"]) for r in with_old] == \
               [(r["ticker"], r["side"], r["rating"], r["edge"], r["catches"], r["confidence"]) for r in base]
        assert all(r["base"] == "kalshi" and "threshold" not in r for r in with_old)
        assert pick(with_old, "G-KC")["p_books"] is not None and pick(base, "G-KC")["p_books"] is None
    # a sim lean on a sportsbook-based row that is no edge stays a lean
    b = scanner.game_board(_w(cfg, 0.0), summ(0.65), mk(bk, kc=0.58), trust={}, now=NOW, gap_trust={})
    kc = pick(b, "G-KC")
    assert kc["base"] == "books" and kc["edge"] < kc["threshold"] and kc["rating"] == "lean" and kc["lean"] > 0.04


# ---- Kalshi: when the prices were read ---------------------------------------------------------------------------------

def kmarket(ticker, sub, ask, bid=None, vol=5000, size=3000, strike=None):
    bid = ask - 0.02 if bid is None else bid
    return {"ticker": ticker, "event_ticker": ticker.rsplit("-", 1)[0], "yes_sub_title": sub, "title": sub,
            "yes_bid_dollars": f"{bid:.2f}", "yes_ask_dollars": f"{ask:.2f}", "no_bid_dollars": f"{1 - ask:.2f}",
            "no_ask_dollars": f"{1 - bid:.2f}", "volume_fp": str(vol), "yes_ask_size_fp": None if size is None else str(size),
            "yes_bid_size_fp": None if size is None else str(size), "floor_strike": strike}


def kalshi_events():
    """KC - DET as Kalshi lists it: KC wins 52¢ (the sportsbooks: 60%), KC by over 3.5 at 40¢ (45.6%: close, not over
    the threshold), over 44.5 at 42¢ and hardly traded (50%), a strike far from the line; BUF - NE who-wins only."""
    return {
        "KXNFLGAME": [
            {"event_ticker": "KXNFLGAME-DETKC", "title": "Detroit at Kansas City",
             "markets": [kmarket("KXNFLGAME-DETKC-KC", "Kansas City", 0.52), kmarket("KXNFLGAME-DETKC-DET", "Detroit", 0.50)]},
            {"event_ticker": "KXNFLGAME-NEBUF", "title": "New England at Buffalo",
             "markets": [kmarket("KXNFLGAME-NEBUF-BUF", "Buffalo", 0.70), kmarket("KXNFLGAME-NEBUF-NE", "New England", 0.32)]}],
        "KXNFLSPREAD": [
            {"event_ticker": "KXNFLSPREAD-DETKC", "title": "Detroit at Kansas City",
             "markets": [kmarket("KXNFLSPREAD-DETKC-KC3", "Kansas City wins by over 3.5 points", 0.40),
                         kmarket("KXNFLSPREAD-DETKC-KC14", "Kansas City wins by over 14.5 points", 0.10)]}],
        "KXNFLTOTAL": [
            {"event_ticker": "KXNFLTOTAL-DETKC", "title": "Detroit at Kansas City",
             "markets": [kmarket("KXNFLTOTAL-DETKC-44", "Over 44.5 points scored", 0.42, vol=10, strike=44.5)]}],
    }


class FakeKalshi(markets.Kalshi):
    """The real client with canned answers in place of the network."""
    asked: list = []

    def get(self, path, **params):
        FakeKalshi.asked.append((path, params.get("series_ticker")))
        if path == "/series":
            return {"series": []}                                         # the configured fallback tickers are used
        if path == "/events":
            return {"events": kalshi_events()[params["series_ticker"]]}
        raise AssertionError(path)


def test_the_client_remembers_when_each_series_was_read(cfg):
    FakeKalshi.asked = []
    k = FakeKalshi(cfg)
    assert k.read_utc("KXNFLGAME") is None
    t0 = dt.datetime.now(UTC)
    oldest = k.prefetch()
    assert [a for a in FakeKalshi.asked if a[0] == "/events"] == [("/events", s) for s in ("KXNFLGAME", "KXNFLSPREAD", "KXNFLTOTAL")]
    assert t0 <= oldest <= k.read_utc("KXNFLTOTAL") <= dt.datetime.now(UTC)
    k._events_utc[("KXNFLSPREAD", "open")] = t0 - dt.timedelta(minutes=50)    # as if the spreads were read long before
    k.events("KXNFLSPREAD")                                                    # kept, not asked again, not re-dated
    assert len(FakeKalshi.asked) == 4 and k.read_utc("KXNFLSPREAD") == t0 - dt.timedelta(minutes=50)
    m = markets.game_markets(k, {"home_team": "KC", "away_team": "DET", "gameday": None})
    assert len(FakeKalshi.asked) == 4                                          # the whole price check: one read per series
    assert m["quotes_utc"] == iso(t0 - dt.timedelta(minutes=50))               # the OLDEST series dates the game's prices
    assert dt.datetime.fromisoformat(m["fetched_utc"]) >= t0.replace(microsecond=0)
    assert set(m["moneyline"]) == {"KC", "DET"} and [r["line"] for r in m["spread"]] == [3.5, 14.5] and m["total"][0]["line"] == 44.5

    class Bare:                                                               # a stand-in without the record: as before
        def nfl_series(self):
            return {"moneyline": "KXNFLGAME"}

        def events(self, ser):
            return kalshi_events()[ser]

    m = markets.game_markets(Bare(), {"home_team": "KC", "away_team": "DET", "gameday": None})
    assert m["quotes_utc"] == m["fetched_utc"]


# ---- 9. the price check ------------------------------------------------------------------------------------------------

def _game(home, away, hours=30.0):
    from gridsim.live import ET
    ko = (dt.datetime.now(UTC) + dt.timedelta(hours=hours)).astimezone(ET)
    return {"game_id": f"2026_16_{away}_{home}", "season": 2026, "week": 16, "game_type": "REG", "home_team": home,
            "away_team": away, "gameday": ko.strftime("%Y-%m-%d"), "gametime": ko.strftime("%H:%M"), "home_score": None,
            "away_score": None}


def read_csv(p):
    with open(p, encoding="utf-8", newline="") as fh:
        r = csv.DictReader(fh)
        return list(r.fieldnames), list(r)


class Clock:
    """The price check's clock (scanner.dt), which a test can move on: snapshots are named to the second."""
    timezone, timedelta, date = dt.timezone, dt.timedelta, dt.date
    skew = dt.timedelta(0)

    class datetime(dt.datetime):
        @classmethod
        def now(cls, tz=None):
            return dt.datetime.now(tz) + Clock.skew


@pytest.fixture
def week(cfg, monkeypatch):
    """A week of two upcoming games with cached sims, Kalshi as kalshi_events(), The Odds API as a recorder."""
    from gridsim.live import kickoff_utc
    Clock.skew = dt.timedelta(0)
    monkeypatch.setattr(scanner, "dt", Clock)
    games = [_game("KC", "DET"), _game("BUF", "NE", hours=33)]
    monkeypatch.setattr(scanner, "week_slate", lambda cfg_, s, w: (2026, 16, games))
    monkeypatch.setattr(scanner, "cached_summary", lambda req, cfg_: summ(0.62, req.home, req.away, n=20000,
                                                                          created=dt.datetime.now(UTC)))
    monkeypatch.setattr(scanner, "run_game", lambda *a, **k: pytest.fail("the price check simulated a game"))
    monkeypatch.setattr(scanner, "Kalshi", FakeKalshi)
    FakeKalshi.asked = []
    net = []

    def http(url, key, timeout=10):
        net.append({"url": url, "key": key})
        now = dt.datetime.now(UTC)
        ev = make_event("KC", "DET", commence=iso(kickoff_utc(games[0])), updated=iso(now - dt.timedelta(minutes=1)))
        return 200, {"x-requests-remaining": "497", "x-requests-used": "3", "x-requests-last": "3"}, json.dumps([ev]).encode()

    monkeypatch.setattr(B, "_http_get", http)
    return {"games": games, "net": net, "sig": cfg.resolve_path("signals")}


def snapshots(week):
    return [json.loads(p.read_text()) for p in sorted((week["sig"] / "snapshots").glob("*.json"))]


def sig_key(sigs):
    return [(s["ticker"], s["side"], s["price"], s["edge"], s["confidence"], s["reason"]) for s in sigs]


def test_the_price_check_saves_the_consensus_and_records_gaps_only_at_a_usable_pair(cfg, week, monkeypatch, tmp_path,
                                                                                     capsys):
    sent = []
    monkeypatch.setattr("gridsim.notify.send", lambda cfg_, title, message, **kw: sent.append((title, message)))
    monkeypatch.setattr(scanner, "trust_table", lambda cfg_: TRUSTED)     # so the sim's signals do reach the phone
    sig = week["sig"]
    # 1. no key: nothing is asked, nothing about sportsbooks is saved, and this is the reference for "unchanged"
    before = scanner.scan(cfg, notify_on=True, verbose=False)
    assert before and not week["net"] and not gaps.gaps_path(cfg).exists() and not gaps.last_path(cfg).exists()
    snap = snapshots(week)[-1]
    assert "books" not in snap["games"]["2026_16_DET_KC"] and snap["games"]["2026_16_DET_KC"]["quotes_utc"]
    sent_before, state_before = list(sent), json.loads((sig / "alert_state.json").read_text())
    assert sent_before and gaps.last_comparison(cfg) == {"ts_utc": None, "season": None, "week": None, "games": None, "rows": []}
    (sig / "alert_state.json").unlink()
    (sig / "ledger.csv").unlink()
    sent.clear()

    # 2. a key: one look at the sportsbooks, then Kalshi; the consensus is saved with the prices
    (gconfig.data_dir() / ".env").write_text(f"ODDS_API_KEY={KEY}\n", encoding="utf-8")
    FakeKalshi.asked = []
    Clock.skew = dt.timedelta(seconds=2)
    t0 = dt.datetime.now(UTC)
    capsys.readouterr()
    after = scanner.scan(cfg, notify_on=True, verbose=True)
    said = capsys.readouterr().out
    assert "sportsbook lines updated (1 games)" in said and KEY not in said
    assert "[gap flag] DET @ KC" in said and "costs 54c, sportsbooks 60%, Kalshi 51%" in said and "[gap near" not in said
    assert len(week["net"]) == 1 and week["net"][0]["key"] == KEY and KEY not in week["net"][0]["url"]
    assert [a[0] for a in FakeKalshi.asked] == ["/series", "/events", "/events", "/events"]   # each series read once
    snap = snapshots(week)[-1]
    kc, buf = snap["games"]["2026_16_DET_KC"], snap["games"]["2026_16_NE_BUF"]
    bk = kc["books"]
    assert bk["ok"] and bk["rev"] == B.LADDER_REV and bk["spread"]["line"] == 3.0 and bk["ml"]["n"] == 6
    from gridsim.live import kickoff_utc
    assert bk["kickoff_utc"] == kickoff_utc(week["games"][0]).isoformat()
    apart = abs((dt.datetime.fromisoformat(kc["quotes_utc"]) - dt.datetime.fromisoformat(bk["fetched_utc"])).total_seconds())
    assert apart < 60 and dt.datetime.fromisoformat(bk["fetched_utc"]) >= t0.replace(microsecond=0)
    assert buf["books"]["ok"] is False and "no lines" in buf["books"]["why"]  # the feed had nothing on BUF - NE
    assert set(kc) == {"moneyline", "spread", "total", "fetched_utc", "quotes_utc", "books"}

    # the gap record: KC wins both ways round (flag), the thinly traded total (thin), the close spread (near)
    fields, rows = read_csv(gaps.gaps_path(cfg))
    assert fields == gaps.GAP_FIELDS
    got = {(r["ticker"], r["side"]): r for r in rows}
    assert {k: v["level"] for k, v in got.items()} == {
        ("KXNFLGAME-DETKC-KC", "YES"): "flag", ("KXNFLGAME-DETKC-DET", "NO"): "flag",
        ("KXNFLTOTAL-DETKC-44", "YES"): "thin", ("KXNFLSPREAD-DETKC-KC3", "YES"): "near"}
    flag = got[("KXNFLGAME-DETKC-KC", "YES")]
    assert flag["ts_utc"] == snap["ts_utc"] and flag["game_id"] == "2026_16_DET_KC" and flag["season"] == "2026"
    assert flag["label"] == "KC wins" and flag["market"] == "moneyline" and float(flag["price"]) == 0.52
    assert float(flag["fee"]) == 0.02 and float(flag["p_kalshi"]) == pytest.approx(0.51)
    assert float(flag["gap"]) == pytest.approx(float(flag["p_books"]) - 0.54, abs=1e-4) and float(flag["gap"]) > 0.05
    assert float(flag["threshold"]) == pytest.approx(0.02 + float(flag["err"]) + float(flag["disp"]), abs=1e-4)
    assert flag["n_books"] == "6" and float(flag["pair_gap_s"]) < 60 and flag["why"] == "" and flag["ladder_rev"] == "1"
    assert 29.5 < float(flag["hours_to_kickoff"]) <= 30.0 and float(flag["depth_dollars"]) == pytest.approx(1560.0)
    thin, near = got[("KXNFLTOTAL-DETKC-44", "YES")], got[("KXNFLSPREAD-DETKC-KC3", "YES")]
    assert thin["why"] == "hardly traded (10)" and float(thin["gap"]) == pytest.approx(0.06, abs=1e-3)
    assert 0.02 <= float(near["gap"]) < float(near["threshold"]) == 0.04
    assert not any("KC14" in t or "NEBUF" in t for t, _ in got)              # out of range / no sportsbook lines
    last = gaps.last_comparison(cfg)
    assert last["ts_utc"] == snap["ts_utc"] and last["games"] == 1 and (last["season"], last["week"]) == (2026, 16)
    assert [r["level"] for r in last["rows"]] == ["flag", "flag", "thin", "near"]
    top = last["rows"][0]
    assert top["what"] in ("KC wins", "DET does not win") and top["matchup"] == "DET @ KC" and top["cost"] == pytest.approx(0.54)
    assert {r["what"] for r in last["rows"]} == {"KC wins", "DET does not win", "over 44.5", "KC wins by 3.5+"}

    # the sim's signals, the ledger and the phone alerts are what they were without sportsbooks
    assert sig_key(after) == sig_key(before) and sent == sent_before
    assert json.loads((sig / "alert_state.json").read_text()).keys() == state_before.keys()
    lf, lrows = read_csv(sig / "ledger.csv")
    assert lf == scanner.LEDGER_FIELDS and len(lrows) == len(after) and not any("books" in f or "gap" in f for f in lf)

    # 3. half an hour later nothing new is due at the sportsbooks: their (now old) number is still saved with the
    #    prices, but it is no pair, so nothing is added to the record and "the last comparison" stays the real one
    cache = json.loads(B.cache_path(cfg).read_text())
    old = dt.datetime.now(UTC) - dt.timedelta(minutes=40)
    cache["fetched_utc"] = iso(old)
    for b in cache["events"][0]["bookmakers"]:
        b["last_update"] = iso(old - dt.timedelta(minutes=1))
        for m in b["markets"]:
            m["last_update"] = iso(old - dt.timedelta(minutes=1))
    B.cache_path(cfg).write_text(json.dumps(cache))
    B._MEMO.clear()
    Clock.skew = dt.timedelta(seconds=4)
    scanner.scan(cfg, notify_on=False, verbose=False)
    assert len(week["net"]) == 1                                           # no second request
    snap3 = snapshots(week)[-1]
    assert snap3["ts_utc"] > snap["ts_utc"] and snap3["games"]["2026_16_DET_KC"]["books"]["ok"]
    assert snap3["games"]["2026_16_DET_KC"]["books"]["fetched_utc"] == iso(old)
    assert len(read_csv(gaps.gaps_path(cfg))[1]) == 4 and gaps.last_comparison(cfg)["ts_utc"] == snap["ts_utc"]
    # ... and the week's board from that snapshot shows the number without standing on it
    wb = scanner.week_board(cfg, 2026, 16)
    row = pick(wb["games"]["2026_16_DET_KC"]["rows"], "KXNFLGAME-DETKC-KC")
    assert row["base"] == "kalshi" and row["p_books"] == pytest.approx(0.60, abs=0.01) and 39 < row["books_age_min"] < 42
    assert "older than these Kalshi prices" in row["books_why"]
    wb2 = scanner.week_board(cfg, 2026, 16, snapshot=sorted((sig / "snapshots").glob("*.json"))[-2])
    row = pick(wb2["games"]["2026_16_DET_KC"]["rows"], "KXNFLGAME-DETKC-KC")   # the snapshot of the comparison itself
    assert row["base"] == "books" and row["rating"] == "unproven" and row["threshold"] == pytest.approx(0.03, abs=0.005)
    assert pick(wb2["games"]["2026_16_NE_BUF"]["rows"], "KXNFLGAME-NEBUF-BUF")["base"] == "kalshi"

    # the key is in the .env file and nowhere else
    for f in tmp_path.rglob("*"):
        if f.is_file() and f.name != ".env":
            assert KEY.encode() not in f.read_bytes(), f


def test_scan_now_is_passed_on_as_a_manual_look_and_a_broken_comparison_never_stops_the_check(cfg, week, monkeypatch):
    seen = []
    monkeypatch.setattr(B, "refresh", lambda cfg_, now=None, games=None, manual=False: seen.append((games, manual))
                        or {"fetched": False, "reason": None, "error": ""})
    scanner.scan(cfg, verbose=False)
    scanner.scan(cfg, verbose=False, manual=True)
    assert [m for _, m in seen] == [False, True] and seen[0][0] == week["games"]
    monkeypatch.setattr(gaps, "attach", lambda *a, **k: 1 / 0)
    sigs = scanner.scan(cfg, verbose=False)
    assert sigs and "books" not in snapshots(week)[-1]["games"]["2026_16_DET_KC"]
    # nothing left to play: neither Kalshi nor anything else is asked
    FakeKalshi.asked = []
    monkeypatch.setattr(scanner, "week_slate", lambda cfg_, s, w: (2026, 16, [_game("KC", "DET", hours=-2)]))
    assert scanner.scan(cfg, verbose=False) == [] and FakeKalshi.asked == [] and not week["net"]


def test_the_record_keeps_its_last_comparison_even_without_the_small_file(cfg):
    game = {**KC_DET}
    m = mk(consensus(cfg))
    n, rows = gaps.compare(cfg, m, game, NOW)
    assert n == 8 and [r["level"] for r in rows] == ["flag", "flag", "flag"] and gaps.gap_rows(cfg, m, game, NOW) == rows
    assert [r["what"] for r in rows][2] == "KC wins by 3.5+" and rows[0]["gap"] >= rows[1]["gap"] >= rows[2]["gap"]
    assert gaps.record(cfg, rows, NOW, games=1, season=2026, week=16) == 3
    # a later comparison that found nothing is still "the last comparison"
    later = NOW + dt.timedelta(hours=4)
    assert gaps.record(cfg, [], later, games=3, season=2026, week=16) == 0
    last = gaps.last_comparison(cfg)
    assert last["ts_utc"] == later.isoformat() and last["rows"] == [] and last["games"] == 3
    assert gaps.record(cfg, [], later + dt.timedelta(hours=1), games=0) == 0      # no pair at all: not a comparison
    assert gaps.last_comparison(cfg)["ts_utc"] == later.isoformat()
    # the small file is not part of a backup; without it the record's own last rows are shown
    gaps.last_path(cfg).unlink()
    last = gaps.last_comparison(cfg)
    assert last["ts_utc"] == NOW.isoformat() and last["games"] is None and (last["season"], last["week"]) == (2026, 16)
    assert [(r["what"], r["level"], r["matchup"]) for r in last["rows"]] == [(r["what"], r["level"], "DET @ KC") for r in rows]
    for a, b in zip(last["rows"], rows):
        assert a["cost"] == pytest.approx(b["cost"]) and a["gap"] == b["gap"] and a["n_books"] == 6 and a["p_books"] == b["p_books"]
        assert a["price"] == b["price"] and a["books_age_min"] == b["books_age_min"] == 1.0
    # ... and so are rows that reached the record after the small file was written (brought in from another folder)
    gaps.record(cfg, [], later, games=3, season=2026, week=16)
    assert gaps.last_comparison(cfg)["rows"] == []
    newer = NOW + dt.timedelta(days=1)
    with open(gaps.gaps_path(cfg), "a", newline="") as fh:
        csv.DictWriter(fh, fieldnames=gaps.GAP_FIELDS, extrasaction="ignore").writerow({**rows[0], "ts_utc": newer.isoformat()})
    last = gaps.last_comparison(cfg)
    assert last["ts_utc"] == newer.isoformat() and [r["what"] for r in last["rows"]] == [rows[0]["what"]]
    # The price check hands the rows over game by game; the last comparison lists them across games, flags first and
    # in each level the biggest gap first, whether it is read from the small file or from the record itself.
    third = NOW + dt.timedelta(days=2)
    mixed = [{**rows[2], "level": "thin", "game_id": "2026_16_NE_BUF"}, {**rows[1], "level": "near", "gap": 0.021},
             {**rows[2], "level": "flag", "gap": 0.05, "ticker": "X-1"}, {**rows[0], "level": "flag", "gap": 0.09, "ticker": "X-2"}]
    mixed = [{**r, "ts_utc": third.isoformat()} for r in mixed]
    assert gaps.record(cfg, mixed, third, games=2, season=2026, week=16) == 4
    want = [("flag", 0.09), ("flag", 0.05), ("thin", rows[2]["gap"]), ("near", 0.021)]
    assert [(r["level"], r["gap"]) for r in gaps.last_comparison(cfg)["rows"]] == want
    gaps.last_path(cfg).unlink()
    assert [(r["level"], r["gap"]) for r in gaps.last_comparison(cfg)["rows"]] == want
    # nothing is compared once the game has started, or without a usable consensus
    assert gaps.compare(cfg, m, game, dt.datetime(2026, 12, 20, 18, 0, tzinfo=UTC)) == (0, [])
    assert gaps.compare(cfg, mk(), game, NOW) == (0, [])
    assert gaps.compare(cfg, mk(B.consensus(None, FETCHED, KC_DET, cfg)), game, NOW) == (0, [])
    assert gaps.compare(cfg, mk(consensus(cfg), quoted=FETCHED + dt.timedelta(minutes=16)), game, NOW)[0] == 0


def test_attach_reads_the_saved_lines_without_any_request(cfg, monkeypatch):
    monkeypatch.setattr(B, "_http_get", lambda *a, **k: pytest.fail("attach used the network"))
    m = mk()
    assert gaps.attach(cfg, m, KC_DET, NOW) is None and "books" not in m
    B.cache_path(cfg).parent.mkdir(parents=True, exist_ok=True)
    B.cache_path(cfg).write_text(json.dumps({"fetched_utc": iso(FETCHED), "events": [make_event("KC", "DET")]}))
    bk = gaps.attach(cfg, m, KC_DET, NOW)
    assert m["books"] is bk and bk["ok"] and bk["kickoff_utc"] == "2026-12-20T18:00:00+00:00"
    assert {k: v for k, v in bk.items() if k != "kickoff_utc"} == B.for_game(cfg, KC_DET, NOW)
    cfg.raw["books"]["enabled"] = False                                   # switched off: as if there were none
    assert gaps.attach(cfg, m, KC_DET, NOW) is None and "books" not in m


# ---- 10. grading -------------------------------------------------------------------------------------------------------

def gap_row(ts, gid, market, ticker, label, side="YES", price=0.40, fee=0.02, level="flag", ko="2026-11-08T18:00:00+00:00",
            **kw):
    r = {f: "" for f in gaps.GAP_FIELDS}
    r.update(ts_utc=ts, season=2026, week=10, game_id=gid, kickoff_utc=ko, market=market, ticker=ticker, label=label,
             side=side, price=price, fee=fee, level=level, p_kalshi=price - 0.01, p_books=price + 0.08, gap=0.06,
             err=0.02, disp=0.0, threshold=0.04, n_books=6, ladder_rev=1, **kw)
    return r


def finals(monkeypatch, rows):
    """rows: (game_id, home, away, home score, away score)."""
    df = pl.DataFrame([{"game_id": g, "season": 2026, "week": 10, "home_team": h, "away_team": a, "home_score": hs,
                        "away_score": as_} for g, h, a, hs, as_ in rows],
                      schema_overrides={"home_score": pl.Int64, "away_score": pl.Int64})
    monkeypatch.setattr("gridsim.data.load_schedules", lambda cfg_: df)


def snapshot(cfg, name, ts, games):
    d = cfg.resolve_path("signals") / "snapshots"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"2026_wk10_{name}.json").write_text(json.dumps({"ts_utc": ts, "season": 2026, "week": 10, "games": games}))


def test_gaps_are_graded_with_both_closing_numbers(cfg, monkeypatch):
    ko = "2026-11-08T18:00:00+00:00"
    game = {**KC_DET, "game_id": "2026_10_DET_KC", "week": 10, "gameday": "2026-11-08"}
    close_fetch = dt.datetime(2026, 11, 8, 17, 20, tzinfo=UTC)            # 40 minutes before kickoff
    bk_close = B.consensus(make_event("KC", "DET", sp=(-4.5, 1.91, 1.91), h2h=(1.50, 2.70), commence="2026-11-08T18:00:00Z",
                                      updated="2026-11-08T17:19:00Z"), close_fetch, game, cfg)
    bk_early = B.consensus(make_event("KC", "DET", commence="2026-11-08T18:00:00Z", updated="2026-11-08T14:59:00Z"),
                           dt.datetime(2026, 11, 8, 15, 0, tzinfo=UTC), game, cfg)
    assert bk_close["ok"] and bk_early["ok"] and bk_close["spread"]["line"] == 4.5
    kq = lambda t, bid, ask: {"ticker": t, "yes_bid": bid, "yes_ask": ask}
    snapshot(cfg, "20261108T150500Z", "2026-11-08T15:05:00+00:00", {
        "2026_10_DET_KC": {"moneyline": {"KC": kq("G-KC", 0.50, 0.52)}, "spread": [kq("S-KC3", 0.38, 0.40)], "books": bk_early},
        "2026_10_NE_BUF": {"moneyline": {"BUF": kq("G-BUF", 0.60, 0.62)}, "books": {**bk_early, "home": "BUF", "away": "NE"}}})
    snapshot(cfg, "20261108T172500Z", "2026-11-08T17:25:00+00:00", {
        "2026_10_DET_KC": {"moneyline": {"KC": kq("G-KC", 0.56, 0.58)}, "spread": [kq("S-KC3", 0.45, 0.47)], "books": bk_close},
        "2026_10_NE_BUF": {"moneyline": {"BUF": kq("G-BUF", 0.64, 0.66)}, "books": {**bk_early, "home": "BUF", "away": "NE"}}})
    snapshot(cfg, "20261108T183000Z", "2026-11-08T18:30:00+00:00", {      # after kickoff: live prices, never "closing"
        "2026_10_DET_KC": {"moneyline": {"KC": kq("G-KC", 0.90, 0.92)}, "spread": [kq("S-KC3", 0.80, 0.82)],
                           "books": {**bk_close, "fetched_utc": "2026-11-08T18:29:00+00:00"}}})
    t1, t2 = "2026-11-08T15:05:00+00:00", "2026-11-08T16:05:00+00:00"
    rows = [gap_row(t1, "2026_10_DET_KC", "moneyline", "G-KC", "KC wins", price=0.52),
            gap_row(t1, "2026_10_DET_KC", "moneyline", "G-KC", "KC wins", side="NO", price=0.50),
            gap_row(t1, "2026_10_DET_KC", "spread", "S-KC3", "KC wins by 3.5+", price=0.40),
            gap_row(t1, "2026_10_DET_KC", "spread", "S-KC3", "KC wins by 3.5+", side="NO", price=0.62, level="near"),
            gap_row(t2, "2026_10_DET_KC", "spread", "S-KC3", "KC wins by 3.5+", price=0.42),          # seen again later
            gap_row(t1, "2026_10_NE_BUF", "moneyline", "G-BUF", "BUF wins", price=0.62, level="thin", why="hardly traded (10)"),
            gap_row(t1, "2026_10_SF_ARI", "total", "T-ARI", "over 44.5"),                              # not played yet
            gap_row(t1, "2026_10_MIA_NYJ", "moneyline", "G-NYJ", "NYJ wins", price=0.40)]              # ends level
    assert gaps.grade_gaps(cfg) == 0                                       # no record yet: nothing to do
    gaps.record(cfg, rows, dt.datetime(2026, 11, 8, 15, 5, tzinfo=UTC), games=4)
    finals(monkeypatch, [("2026_10_DET_KC", "KC", "DET", 27, 20), ("2026_10_NE_BUF", "BUF", "NE", 17, 20),
                         ("2026_10_MIA_NYJ", "NYJ", "MIA", 20, 20)])
    assert gaps.grade_gaps(cfg) == 7
    fields, graded = read_csv(gaps.graded_path(cfg))
    assert fields == gaps.GRADED_FIELDS == gaps.GAP_FIELDS + ["won", "pnl", "closing", "clv", "closing_books", "clv_books"]
    g = {(r["ts_utc"], r["ticker"], r["side"]): r for r in graded}
    kc = g[(t1, "G-KC", "YES")]                                           # KC won 27-20
    assert kc["won"] == "True" and float(kc["pnl"]) == pytest.approx(1 / 0.54 - 1)
    assert float(kc["closing"]) == pytest.approx(0.57) and float(kc["clv"]) == pytest.approx(0.05)   # last mid BEFORE kickoff
    fair = B.fair_yes({"market": "moneyline", "team": "KC"}, bk_close, cfg=cfg)["p"]
    assert float(kc["closing_books"]) == pytest.approx(fair, abs=1e-4) and fair > 0.63               # the 17:20 look
    assert float(kc["clv_books"]) == pytest.approx(fair - 0.54, abs=1e-4)
    no = g[(t1, "G-KC", "NO")]
    assert no["won"] == "False" and float(no["pnl"]) == -1.0 and float(no["closing"]) == pytest.approx(0.43)
    assert float(no["closing_books"]) == pytest.approx(1 - fair, abs=1e-4)
    k3 = g[(t1, "S-KC3", "YES")]                                          # won by 7: over 3.5
    assert k3["won"] == "True" and float(k3["clv"]) == pytest.approx(0.06)
    assert float(k3["closing_books"]) == pytest.approx(B.spread_over(bk_close["spread"]["mu"], 3.5), abs=1e-4)
    assert g[(t1, "S-KC3", "NO")]["won"] == "False" and g[(t2, "S-KC3", "YES")]["won"] == "True"
    buf = g[(t1, "G-BUF", "YES")]                                         # lost; the sportsbooks' last look was 3 h out
    assert buf["won"] == "False" and float(buf["clv"]) == pytest.approx(0.03) and buf["closing_books"] == "" == buf["clv_books"]
    tie = g[(t1, "G-NYJ", "YES")]                                         # 20-20: 50¢ a side, bought for 42¢
    assert float(tie["pnl"]) == pytest.approx(0.5 / 0.42 - 1) and tie["won"] == "True" and tie["closing"] == ""
    assert gaps.grade_gaps(cfg) == 0                                       # nothing is graded twice
    finals(monkeypatch, [("2026_10_DET_KC", "KC", "DET", 27, 20), ("2026_10_SF_ARI", "ARI", "SF", 30, 20)])
    assert gaps.grade_gaps(cfg) == 1 and len(read_csv(gaps.graded_path(cfg))[1]) == 8

    # the record: each contract and side once per level (its first sighting), by level and market type
    rec = {(r["level"], r["market"]): r for r in gaps.gap_record(cfg, 2026)}
    assert set(rec) == {("flag", "moneyline"), ("flag", "spread"), ("flag", "total"), ("flag", "all"),
                        ("thin", "moneyline"), ("thin", "all"), ("near", "spread"), ("near", "all")}
    sp = rec[("flag", "spread")]
    assert sp["contracts"] == 1 and sp["games"] == 1 and sp["won %"] == 100.0 and sp["needed %"] == pytest.approx(42.0)
    assert sp["avg CLV"] == pytest.approx(0.06) and sp["CLV after fee"] == pytest.approx(0.04) and sp["avg CLV ±"] is None
    assert sp["P&L (units)"] == pytest.approx(1 / 0.42 - 1)               # the 40¢ first sighting, not the 42¢ one
    ml = rec[("flag", "moneyline")]                                       # KC yes, KC no, NYJ (no closing price)
    assert ml["contracts"] == 3 and ml["games"] == 2 and ml["won %"] == pytest.approx(200 / 3)
    assert ml["avg CLV"] == pytest.approx((0.05 - 0.07) / 2)              # one game with a closing price: its average
    assert ml["vs sportsbooks' close"] == pytest.approx(((fair - 0.54) + (1 - fair - 0.52)) / 2, abs=1e-4)
    allf = rec[("flag", "all")]
    assert allf["contracts"] == 5 and allf["games"] == 3 and allf["avg CLV ±"] is None   # ARI has no closing price either
    assert rec[("thin", "all")]["contracts"] == 1 and rec[("near", "spread")]["won %"] == 0.0
    assert gaps.gap_record(cfg, 2025) == []
    # the trust gate reads flags only, counts games, and is nowhere near open
    tr = gaps.trust_table(cfg)
    assert tr["spread"] == {"n": 1, "contracts": 1, "avg_clv": pytest.approx(0.04), "pnl": pytest.approx(1 / 0.42 - 1),
                            "trusted": False}
    assert tr["moneyline"]["n"] == 1 and tr["moneyline"]["contracts"] == 2
    assert tr["total"]["n"] == 0 and tr["total"]["trusted"] is False       # graded, but no closing price to judge it by


def test_the_gap_record_earns_trust_the_way_the_signals_do_but_after_the_fee(cfg, monkeypatch):
    assert gaps.trust_table(cfg) == {} and gaps.gap_record(cfg) == []
    t = "2026-11-08T15:05:00+00:00"

    def season(n):
        rows, games, fin = [], {}, []
        for i in range(n):
            gid = f"2026_10_A{i}_H{i}"
            rows += [gap_row(t, gid, "total", f"T-{i}", "over 44.5"),                          # closes 5¢ higher
                     gap_row(t, gid, "spread", f"S-{i}", f"H{i} wins by 3.5+"),                # closes 1¢ higher: under the fee
                     gap_row(t, gid, "moneyline", f"G-{i}", f"H{i} wins", level="thin"),       # never counted
                     gap_row(t, gid, "moneyline", f"N-{i}", f"A{i} wins", level="near")]
            games[gid] = {"total": [{"ticker": f"T-{i}", "yes_bid": 0.44, "yes_ask": 0.46}],
                          "spread": [{"ticker": f"S-{i}", "yes_bid": 0.40, "yes_ask": 0.42}],
                          "moneyline": {"x": {"ticker": f"G-{i}", "yes_bid": 0.60, "yes_ask": 0.62}}}
            fin.append((gid, f"H{i}", f"A{i}", 30, 20))
        return rows, games, fin

    rows, games, fin = season(50)
    snapshot(cfg, "20261108T170000Z", "2026-11-08T17:00:00+00:00", games)
    gaps.record(cfg, rows[:49 * 4], dt.datetime(2026, 11, 8, 15, 5, tzinfo=UTC))
    finals(monkeypatch, fin)
    assert gaps.grade_gaps(cfg) == 49 * 4
    tr = gaps.trust_table(cfg)
    assert tr["total"]["n"] == 49 and tr["total"]["avg_clv"] == pytest.approx(0.03) and tr["total"]["trusted"] is False
    gaps.record(cfg, rows[49 * 4:], dt.datetime(2026, 11, 8, 15, 5, tzinfo=UTC))
    assert gaps.grade_gaps(cfg) == 4
    tr = gaps.trust_table(cfg)
    assert tr["total"] == {"n": 50, "contracts": 50, "avg_clv": pytest.approx(0.03), "pnl": pytest.approx(50 * (1 / 0.42 - 1)),
                           "trusted": True}
    assert tr["spread"]["n"] == 50 and tr["spread"]["avg_clv"] == pytest.approx(-0.01) and tr["spread"]["trusted"] is False
    assert tr["spread"]["pnl"] > 0 and "moneyline" not in tr              # won every time, and still not proven
    assert scanner.trust_table(cfg) == {}                                  # the sim's own record is another file
    rec = {(r["level"], r["market"]): r for r in gaps.gap_record(cfg)}
    assert rec[("flag", "total")]["games"] == 50 and rec[("flag", "total")]["CLV after fee ±"] == pytest.approx(0.0, abs=1e-12)
    assert rec[("thin", "moneyline")]["contracts"] == 50 and rec[("near", "moneyline")]["won %"] == 0.0
    # ... and that record is what turns a sportsbook-based edge from unproven into proven on the board
    bk = consensus(cfg)
    m = mk(bk)
    m["total"][0].update(q("T-44", 0.42), line=44.5, strike=44.5)
    b = scanner.game_board(cfg, summ(), m, trust={}, now=NOW)
    assert pick(b, "T-44")["rating"] == "signal" and pick(b, "S-KC3")["rating"] == "unproven"


def test_the_sims_trust_table_is_the_same_as_before_the_shared_helper(cfg):
    gp = cfg.resolve_path("signals") / "graded.csv"
    gp.parent.mkdir(parents=True, exist_ok=True)
    fields = scanner.LEDGER_FIELDS + ["won", "pnl", "closing", "clv"]
    base = {f: "" for f in fields}
    rows = [dict(base, ts_utc=f"2026-11-01T10:{i % 2 * 30:02d}:00+00:00", season=2026, game_id=f"g{i // 2}", market="total",
                 ticker=f"T{i // 2}", side="YES", price=0.30, fee=0.02, won=True, pnl=1 / 0.32 - 1,
                 clv=0.01 if i % 2 == 0 else 0.5) for i in range(100)]
    with open(gp, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    t = scanner.trust_table(cfg)["total"]                                  # CLV before the fee, first sightings only
    assert t == {"n": 50, "contracts": 50, "avg_clv": pytest.approx(0.01), "pnl": pytest.approx(50 * (1 / 0.32 - 1)), "trusted": True}
    assert scanner.trust_from(cfg, gp, after_fee=True)["total"]["trusted"] is False


# ---- records: backups, restores, imports -------------------------------------------------------------------------------

def test_the_gap_records_are_kept_like_the_other_records(cfg, tmp_path):
    assert userdata.CSV_KEYS["signals/gaps.csv"] is None
    assert userdata.CSV_KEYS["signals/gaps_graded.csv"] == ("ts_utc", "ticker", "side")
    assert userdata.ROW_FILES["signals/gaps.csv"] == userdata.ROW_FILES["signals/gaps_graded.csv"] == "ts_utc"
    rows = [gap_row("2026-11-08T15:05:00+00:00", "g1", "total", "T-1", "over 44.5"),
            gap_row("2026-11-08T15:05:00+00:00", "g1", "total", "T-1", "over 44.5", side="NO")]
    gaps.record(cfg, rows, NOW, games=1)
    z = userdata.backup(cfg)
    with zipfile.ZipFile(z) as zz:
        names = set(zz.namelist())
        info = json.loads(zz.read("gridsim_backup.json"))
    assert "signals/gaps.csv" in names and "signals/gaps_last.json" not in names
    assert info["inventory"]["rows"]["signals/gaps.csv"] == {"by_ts": {"2026-11-08T15:05:00+00:00": 2}}
    # rows lost from the record are noticed, in plain words
    gaps.gaps_path(cfg).write_text(",".join(gaps.GAP_FIELDS) + "\n")
    assert userdata.missing_from(info, userdata._current(gconfig.data_dir()), {}) == ["2 sportsbook comparison records"]
    # bringing in another folder's record adds its rows once
    other = tmp_path / "other.csv"
    with open(other, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=gaps.GAP_FIELDS)
        w.writeheader()
        w.writerows(rows + [gap_row("2026-11-09T15:05:00+00:00", "g2", "total", "T-2", "over 40.5")])
    rep = {"added": 0, "already there": 0, "records added": 0, "notes": []}
    userdata._merge_csv(other, gaps.gaps_path(cfg), userdata.CSV_KEYS["signals/gaps.csv"], rep)
    userdata._merge_csv(other, gaps.gaps_path(cfg), userdata.CSV_KEYS["signals/gaps.csv"], rep)
    assert len(read_csv(gaps.gaps_path(cfg))[1]) == 3


# ---- 13. static ---------------------------------------------------------------------------------------------------------

def py_files(*dirs):
    return [p for d in dirs for p in sorted((ROOT / d).rglob("*.py")) if "__pycache__" not in p.parts]


def test_the_old_per_simulation_sportsbook_call_is_gone():
    for p in py_files("gridsim", "app"):
        text = p.read_text(encoding="utf-8")
        assert "sportsbook_odds" not in text, p
        if p.name != "books.py":
            assert "the-odds-api" not in text and "apiKey" not in text, p
    assert not hasattr(markets, "sportsbook_odds")
    assert markets.american_to_prob(-110) == pytest.approx(0.5238, abs=1e-4) and markets.ODDS_NAMES["Kansas City Chiefs"] == "KC"
    api = (ROOT / "gridsim" / "api.py").read_text(encoding="utf-8")
    assert "books" not in api.replace("sportsbook", "")                    # a simulation never looks at the sportsbooks


SPEND = {"refresh", "_refresh", "check_key", "_http_get"}                  # what reaches The Odds API


def odds_api_calls(path):
    """Calls in one file that reach The Odds API through gridsim.books, whatever the module was imported as."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    mods, funcs = set(), {}
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            mods |= {a.asname or a.name for a in n.names if a.name == "gridsim.books"}
        elif isinstance(n, ast.ImportFrom):
            if (n.module or "") in ("gridsim", "") or (n.level and not n.module):
                mods |= {a.asname or a.name for a in n.names if a.name == "books"}
            if (n.module or "").split(".")[-1] == "books":
                funcs.update({a.asname or a.name: a.name for a in n.names if a.name in SPEND})
    out = []
    for n in ast.walk(tree):
        if not isinstance(n, ast.Call):
            continue
        f = n.func
        if isinstance(f, ast.Name) and f.id in funcs:
            out.append(funcs[f.id])
        elif isinstance(f, ast.Attribute) and f.attr in SPEND:
            v = f.value
            if (isinstance(v, ast.Name) and v.id in mods) or (isinstance(v, ast.Attribute) and v.attr == "books"):
                out.append(f.attr)
    return out


def test_no_page_ever_asks_the_sportsbooks(tmp_path):
    """Opening a page must never spend a lookup. Only the price check calls books.refresh(); only the Settings
    "Save key" button calls books.check_key() (the free call), once."""
    settings = ROOT / "app" / "pages" / "settings.py"
    for p in py_files("app"):
        calls = odds_api_calls(p)
        text = p.read_text(encoding="utf-8")
        if p == settings:
            assert calls in ([], ["check_key"]), (p, calls)
            assert len(re.findall(r"\bcheck_key\(", text)) <= 1
        else:
            assert calls == [], (p, calls)
            assert "check_key" not in text and "fetch_due" not in text and "_http_get" not in text, p
    # the detector does see such calls
    probe = tmp_path / "probe.py"
    probe.write_text("from gridsim import books as bk\nimport gridsim.books\nfrom gridsim.books import check_key as ck\n"
                     "bk.refresh(1)\ngridsim.books.refresh(1)\nck('x')\nother.refresh()\n", encoding="utf-8")
    assert odds_api_calls(probe) == ["refresh", "refresh", "check_key"]
    # inside the program: refresh() from the price check only
    for p in py_files("gridsim"):
        if p.name not in ("books.py", "scanner.py"):
            assert odds_api_calls(p) == [], p
    scan_src = (ROOT / "gridsim" / "scanner.py").read_text(encoding="utf-8")
    assert odds_api_calls(ROOT / "gridsim" / "scanner.py") == ["refresh"] and scan_src.count("_books.refresh(") == 1


def test_gaps_are_graded_wherever_the_signals_are():
    for name in ("autopilot.py", "live.py", "cli_ext.py"):
        text = (ROOT / "gridsim" / name).read_text(encoding="utf-8")
        assert text.count("grade_signals(cfg)") == text.count("grade_gaps(cfg)") >= 1, name
    used = [p.name for p in py_files("gridsim") if re.search(r"(?<!def )\bgrade_signals\(", p.read_text(encoding="utf-8"))]
    assert sorted(used) == ["autopilot.py", "cli_ext.py", "live.py"]      # a new place that grades must grade both


def test_parlays_stay_measured_against_kalshis_own_price_and_take_only_legs_gridsim_leans_to():
    """A row that stands on the sportsbooks' number is 'unproven' from the gap alone. In a parlay that would be
    unproven gaps multiplied together: the list keeps Kalshi's own price as its yardstick and its old rule for a leg."""
    from gridsim import parlay

    def row(game, what, team, cost, kalshi, books_p, sim, rating, base="books"):
        return {"what": what, "market": "moneyline", "team": team, "side": "YES", "cost": cost, "p_market": kalshi,
                "p_books": books_p, "p_side": sim, "base": base, "p_adj": books_p if base == "books" else kalshi,
                "edge": (books_p if base == "books" else kalshi) - cost, "lean": sim - cost, "rating": rating,
                "hard": False, "moe": 0.02, "matchup": game, "kickoff_utc": None, "ticker": f"T-{game}-{team}"}
    board = {"games": {
        "g1": {"rows": [row("A @ B", "B wins", "B", 0.54, 0.52, 0.60, 0.64, "unproven")]},      # GridSim leans to it too
        "g2": {"rows": [row("C @ D", "D wins", "D", 0.54, 0.52, 0.60, 0.35, "unproven")]},      # GridSim does not
        "g3": {"rows": [row("E @ F", "F wins", "F", 0.40, 0.385, None, 0.47, "lean", base="kalshi")]}}}
    cands = parlay.candidates(board, weight=0.0, min_lean=0.04)
    assert sorted(cands) == ["g1", "g3"]                                       # the leg GridSim rates below cost is out
    res = parlay.auto_parlays(board, weight=0.0, min_lean=0.04)
    found = [p for tier in res["tiers"].values() for p in tier]
    assert len(found) == 1
    p = found[0]
    assert p["p"] == pytest.approx(0.52 * 0.385)                               # Kalshi's own numbers, not 0.60
    assert p["p"] < p["cost"]                                                  # and so never a "value" from gaps
    assert parlay.kalshi_adj({"base": "books", "p_market": 0.5, "p_side": 0.7}, weight=0.5) == pytest.approx(0.6)
    assert parlay.kalshi_adj({"base": "kalshi", "p_adj": 0.44, "p_side": 0.7}) == 0.44
