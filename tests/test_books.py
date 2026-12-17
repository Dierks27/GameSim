"""Sportsbooks' consensus (gridsim/books.py): the ladder model, de-vig, the per-game consensus, the fair chance of a
Kalshi contract, and the fetch with its credit budget and failure handling. No network: urllib is blocked for every
test and the one network function (books._http_get) is replaced by a recorder."""
import datetime as dt
import email.message
import io
import json
import os
import statistics
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from gridsim import books as B
from gridsim import config as gconfig
from gridsim import userdata
from gridsim.config import load_config

UTC = dt.timezone.utc
FIXTURE = Path(__file__).parent / "data" / "odds_api_nfl.json"
FETCHED = dt.datetime(2026, 12, 20, 17, 15, tzinfo=UTC)          # Sunday 12:15 PM Eastern, 45 min before the 1 PM games
KEY = "0ddsKEY-5ecret-7f3a9c1e2b4d6f80a3f"
OK_HEADERS = {"x-requests-remaining": "497", "x-requests-used": "3", "x-requests-last": "3"}


def T(s: str) -> dt.datetime:
    return dt.datetime.fromisoformat(s).replace(tzinfo=UTC)


def G(gid, home, away, day="2026-12-20", t="13:00", gt="REG", week=16, score=None):
    return {"game_id": gid, "season": 2026, "week": week, "game_type": gt, "gameday": day, "gametime": t,
            "home_team": home, "away_team": away, "home_score": score}


KC_DET = G("2026_16_DET_KC", "KC", "DET")
BUF_NE = G("2026_16_NE_BUF", "BUF", "NE")
# One ordinary week: Thursday night, Sunday 1:00, Sunday 4:05 + 4:25 (one window), Sunday night, Monday night.
WEEK = [G("2026_16_LA_SEA", "SEA", "LA", "2026-12-17", "20:15"),     # 2026-12-18 01:15Z
        KC_DET, BUF_NE,                                              # 2026-12-20 18:00Z
        G("2026_16_MIA_NYJ", "NYJ", "MIA", t="16:05"),               # 21:05Z
        G("2026_16_DAL_NYG", "NYG", "DAL", t="16:25"),               # 21:25Z, same window
        G("2026_16_GB_CHI", "CHI", "GB", t="20:20"),                 # 2026-12-21 01:20Z
        G("2026_16_SF_ARI", "ARI", "SF", "2026-12-21", "20:15")]     # 2026-12-22 01:15Z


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
    """A data folder and a data cache of its own (never the real ones), no key, empty module memory."""
    monkeypatch.setenv("GRIDSIM_DATA", str(tmp_path / "gd"))
    monkeypatch.delenv("ODDS_API_KEY", raising=False)
    (tmp_path / "gd").mkdir()
    B._MEMO.clear()
    B._SCHED.clear()
    cfg = load_config(use_local=False).copy_with({"data.cache_dir": str(tmp_path / "cache")})
    assert B.cache_path(cfg).parent == tmp_path / "cache"
    return cfg


def set_key(key=KEY):
    (gconfig.data_dir() / ".env").write_text(f"NTFY_TOPIC=my-topic\nODDS_API_KEY={key}\n", encoding="utf-8")


def put_state(cfg, key=KEY, **kw):
    st = {**B._STATE0, "key_tag": B._tag(key), "month": "2026-12", **kw}
    B.state_path(cfg).parent.mkdir(parents=True, exist_ok=True)
    B.state_path(cfg).write_text(json.dumps(st), encoding="utf-8")


def state(cfg):
    return json.loads(B.state_path(cfg).read_text(encoding="utf-8"))


class Net:
    """Stands in for books._http_get: hands out the given answers in turn (the last one repeats) and records calls."""

    def __init__(self, *answers):
        self.answers, self.calls = list(answers), []

    def __call__(self, url, key, timeout=10):
        self.calls.append({"url": url, "key": key, "timeout": timeout})
        a = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(a, Exception):
            raise a
        return a


def ok(headers=OK_HEADERS, body=None):
    return 200, dict(headers), FIXTURE.read_bytes() if body is None else body


def err(status, code="", message=""):
    return status, {}, json.dumps({"message": message, "error_code": code, "details_url": "https://x"}).encode()


@pytest.fixture
def net(monkeypatch):
    def install(*answers):
        n = Net(*answers)
        monkeypatch.setattr(B, "_http_get", n)
        return n
    return install


def make_event(home, away, books=6, h2h=(1.62, 2.40), sp=(-3.0, 1.91, 1.91), tot=(44.5, 1.91, 1.91),
               commence="2026-12-20T18:00:00Z", updated="2026-12-20T17:14:00Z"):
    """A feed event where every book posts the same lines. sp = (home point, home price, away price)."""
    from gridsim.markets import ODDS_NAMES
    full = {v: k for k, v in ODDS_NAMES.items()}
    h, a = full[home], full[away]
    bks = []
    for key in B.DEFAULTS["bookmakers"][:books]:
        ms = []
        if h2h:
            ms.append({"key": "h2h", "last_update": updated,
                       "outcomes": [{"name": h, "price": h2h[0]}, {"name": a, "price": h2h[1]}]})
        if sp:
            ms.append({"key": "spreads", "last_update": updated,
                       "outcomes": [{"name": h, "price": sp[1], "point": sp[0]}, {"name": a, "price": sp[2], "point": -sp[0]}]})
        if tot:
            ms.append({"key": "totals", "last_update": updated,
                       "outcomes": [{"name": "Over", "price": tot[1], "point": tot[0]},
                                    {"name": "Under", "price": tot[2], "point": tot[0]}]})
        bks.append({"key": key, "last_update": updated, "markets": ms})
    return {"id": "e", "commence_time": commence, "home_team": h, "away_team": a, "bookmakers": bks}


# ---- 1. ladder -------------------------------------------------------------------------------------------------------

def test_ladder_reproduces_the_design_vectors():
    mu = B.anchor_spread(3.0, 0.5)
    assert mu == pytest.approx(3.447, abs=1e-3)
    assert B.spread_win(mu) == pytest.approx(0.5972, abs=5e-5)
    assert B.spread_tie(mu) == pytest.approx(0.0038, abs=5e-5)
    for strike, want in ((3.5, 0.4564), (2.5, 0.5436), (7.5, 0.3076), (-3.5, 0.7241)):
        assert B.spread_over(mu, strike) == pytest.approx(want, abs=5e-5)
    mt = B.anchor_total(44.5, 0.5)
    assert B.total_over(mt, 47.5) == pytest.approx(0.4101, abs=5e-5)
    assert B.total_over(mt, 41.5) == pytest.approx(0.5899, abs=5e-5)
    assert B.total_over(B.anchor_total(47.0, 0.5), 50) == pytest.approx(0.3954, abs=5e-5)   # a whole-number line
    assert B.SPREAD_SIGMA == 13.0 and B.TOTAL_SD == 13.2 and B.LADDER_REV == 1
    assert B.SPREAD_K[3] == 2.9117 and B.SPREAD_K[7] == 1.8341 and B.SPREAD_K[0] == 0.1308 and len(B.SPREAD_K) == 61


def test_ladder_mirror_monotone_sums_and_playoff():
    mu = B.anchor_spread(3.0, 0.5)
    assert B.spread_win(B.anchor_spread(-3.0, 0.5)) == pytest.approx(0.4028, abs=5e-5)       # the mirror image
    assert B.spread_win(B.anchor_spread(-3.0, 0.5)) == pytest.approx(1 - B.spread_win(mu), abs=1e-5)
    # the anchor holds what it was asked for, at a whole-number line (pushes refunded) and at a half point
    for line, p in ((3.0, 0.5), (-7.0, 0.46), (2.5, 0.535), (0.0, 0.62)):
        m = B.anchor_spread(line, p)
        pm = B.spread_pmf(m)
        at = pm[int(line) + 70] if line == int(line) else 0.0
        assert B.spread_over(m, line) / (1 - at) == pytest.approx(p, abs=1e-9)
    pm = B.spread_pmf(mu)
    assert len(pm) == 151 and sum(pm) == pytest.approx(1.0, abs=1e-12) and min(pm) >= 0
    assert pm[3 + 70] > pm[2 + 70] and pm[3 + 70] > pm[4 + 70]                               # the key number 3 stands out
    assert sum(B.total_pmf(44.5)) == pytest.approx(1.0, abs=1e-12) and len(B.total_pmf(44.5)) == 131
    strikes = [x / 2 for x in range(-41, 42)]
    overs = [B.spread_over(mu, x) for x in strikes]
    assert all(a >= b for a, b in zip(overs, overs[1:])) and overs[0] > 0.95 and overs[-1] < 0.12
    touts = [B.total_over(44.5, x / 2) for x in range(40, 140)]
    assert all(a >= b for a, b in zip(touts, touts[1:]))
    assert B.spread_over(mu + 1, 3.5) > B.spread_over(mu, 3.5)                               # and rising in the location
    # every margin is over, under or exactly on a strike
    for x in (-3.5, 0.0, 3.0, 7.5):
        on = pm[int(x) + 70] if x == int(x) else 0.0
        assert B.spread_over(mu, x) + B.spread_under(mu, x) + on == pytest.approx(1.0, abs=1e-12)
    # playoffs: no tie, and the rest still sums to 1
    pp = B.spread_pmf(mu, playoff=True)
    assert pp[70] == 0.0 and sum(pp) == pytest.approx(1.0, abs=1e-12) and B.spread_tie(mu, playoff=True) == 0.0
    assert B.spread_win(mu, playoff=True) == pytest.approx(B.spread_over(mu, 0, playoff=True), abs=1e-12)


# ---- 2. de-vig -------------------------------------------------------------------------------------------------------

def test_devig():
    from gridsim.markets import american_to_prob
    even = american_to_prob(-110)
    assert B.devig_power(even, even)[0] == pytest.approx(0.5) and B.devig_prop(even, even)[0] == pytest.approx(0.5)
    fav, dog = american_to_prob(-300), american_to_prob(245)
    assert B.devig_power(fav, dog)[0] == pytest.approx(0.7347, abs=5e-5)
    assert B.devig_prop(fav, dog)[0] == pytest.approx(0.7213, abs=5e-5)
    assert sum(B.devig_power(fav, dog)) == pytest.approx(1.0) and sum(B.devig_prop(fav, dog)) == pytest.approx(1.0)
    assert B._implied(2.5) == pytest.approx(0.4) and B._implied(1.0) is None and B._implied("x") is None
    assert B._implied(None) is None and B._implied(-110) is None                             # american odds are not prices


# ---- 3. consensus ----------------------------------------------------------------------------------------------------

def fixture_events():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def test_fixture_has_the_cases_the_design_asks_for():
    evs = fixture_events()
    kc = evs[0]
    assert len({m["outcomes"][1]["point"] for b in kc["bookmakers"] for m in b["markets"] if m["key"] == "spreads"
                and len(m["outcomes"]) == 2}) >= 4                                           # books at different points
    assert any(b["key"] == "lowvig" and b["markets"][0]["last_update"] < "2026-12-20T17:00" for b in kc["bookmakers"])
    assert any("last_update" not in m for b in kc["bookmakers"] for m in b["markets"])       # a market with no time
    assert any(B._parse(e["commence_time"]) < FETCHED for e in evs)                          # a game in progress
    assert evs[1]["home_team"] == "New England Patriots" and evs[3]["home_team"] == "Buffalo Bills"
    assert B._parse(evs[3]["commence_time"]) - B._parse(evs[1]["commence_time"]) == dt.timedelta(days=7)


def test_consensus_anchors_each_book_and_takes_the_median(env):
    ev = B.match_event(fixture_events(), KC_DET)
    bk = B.consensus(ev, FETCHED, KC_DET, env)
    assert bk["ok"] and bk["why"] == "" and bk["rev"] == B.LADDER_REV and bk["fetched_utc"] == "2026-12-20T17:15:00+00:00"
    assert (bk["home"], bk["away"], bk["playoff"]) == ("KC", "DET", False)
    # by hand: the seven books with a usable spread, each de-vigged and anchored at its own point and prices
    used = {"draftkings": (3.0, 1.95, 1.87), "fanduel": (3.0, 1.91, 1.91), "betmgm": (3.5, 2.00, 1.83),
            "betrivers": (2.5, 1.80, 2.02), "bovada": (3.0, 1.93, 1.89), "betonlineag": (3.0, 1.94, 1.90),
            "betus": (3.0, 1.91, 1.91)}
    mus = [B.anchor_spread(s, (1 / hp) / (1 / hp + 1 / ap)) for s, hp, ap in used.values()]
    assert bk["spread"]["n"] == 7 and bk["spread"]["ok"]
    assert bk["spread"]["mu"] == pytest.approx(statistics.median(mus), abs=6e-4)
    assert bk["spread"]["mu_q25"] <= bk["spread"]["mu"] <= bk["spread"]["mu_q75"]
    assert bk["spread"]["mu_q25"] == pytest.approx(sorted(mus)[1] * 0.5 + sorted(mus)[2] * 0.5, abs=6e-4)
    assert bk["spread"]["line"] == 3.0                                                       # points HOME is favoured by
    # not the same as the median point with the median price (books at 2.5 and 3.5 carry different prices)
    assert len({round(m, 2) for m in mus}) >= 5
    # left out: the stale book (25 minutes old, far from the rest), the exchange, a market with one side missing,
    # an alternate-looking line priced far from even, a total whose two sides sit at different points
    assert bk["ml"]["n"] == 9 and bk["total"]["n"] == 7
    assert bk["total"]["line"] == 44.5 and 44.3 < bk["total"]["mu"] < 44.8
    assert bk["age_max_min"] == 2.0 and bk["age_unknown"] is False                           # betus: bookmaker-level time
    assert 0.59 < bk["ml"]["p_home_prop"] < bk["ml"]["p_home"] < 0.61                        # power lifts the favourite
    assert bk["ml"]["q25"] <= bk["ml"]["p_home"] <= bk["ml"]["q75"]
    assert bk["tie"] == pytest.approx(B.spread_tie(bk["spread"]["mu"]), abs=1e-4) and 0.003 < bk["tie"] < 0.005
    # the check: how far the spread's win chance lies outside the range between the two de-vig readings
    win, lo, hi = B.spread_win(bk["spread"]["mu"]), bk["ml"]["p_home_prop"], bk["ml"]["p_home"]
    assert bk["check_ml_spread"] == pytest.approx(max(lo - win, win - hi, 0.0), abs=1e-4)
    assert bk["check_ml_spread"] < 0.03
    assert len(json.dumps(bk, separators=(",", ":"))) < 600                                  # small enough for a snapshot
    # with the stale book let in, the numbers move: that is what the age rule is for
    loose = B.consensus(ev, FETCHED, KC_DET, env.copy_with({"books.max_market_age_minutes": 60}))
    assert loose["spread"]["n"] == 8 and loose["ml"]["n"] == 10 and loose["age_max_min"] == 25.0
    assert loose["spread"]["mu_q75"] > bk["spread"]["mu_q75"]
    # the exchange in the answer is never counted, unless someone lists it on purpose
    assert any(b["key"] == "kalshi" for b in ev["bookmakers"])
    with_exchange = env.copy_with({"books.bookmakers": B.DEFAULTS["bookmakers"] + ["kalshi"]})
    assert B.consensus(ev, FETCHED, KC_DET, with_exchange)["ml"]["n"] == 10


def test_consensus_orientation_follows_the_schedule_not_the_feed(env):
    evs = fixture_events()
    ev = B.match_event(evs, BUF_NE)
    assert ev["home_team"] == "New England Patriots"            # the feed has it the other way round
    bk = B.consensus(ev, FETCHED, BUF_NE, env)
    assert bk["ok"] and bk["home"] == "BUF" and bk["spread"]["line"] == 6.5 and bk["spread"]["mu"] > 6.5
    assert bk["ml"]["p_home"] > 0.7 and bk["ml"]["n"] == 5
    flipped = B.consensus(ev, FETCHED, G("x", "NE", "BUF"), env)                             # NE at home: the mirror
    assert flipped["spread"]["line"] == -6.5 and flipped["ml"]["p_home"] == pytest.approx(1 - bk["ml"]["p_home"], abs=2e-4)
    assert flipped["spread"]["mu"] == pytest.approx(-bk["spread"]["mu"], abs=2e-3)
    # the rematch a week later is a different event: each schedule game gets its own
    nxt = G("2026_17_NE_BUF", "BUF", "NE", day="2026-12-27", week=17)
    assert B.match_event(evs, nxt)["commence_time"] == "2026-12-27T18:00:00Z"
    assert B.match_event(evs, BUF_NE)["commence_time"] == "2026-12-20T18:00:00Z"
    assert B.consensus(B.match_event(evs, nxt), FETCHED, nxt, env)["spread"]["line"] == 9.0
    assert B.match_event(evs, G("y", "BUF", "NE", day="2027-01-03")) is None                 # more than 36 hours off
    assert B.match_event(evs, G("z", "GB", "CHI")) is None


def test_consensus_live_game_too_few_books_and_no_event(env):
    evs = fixture_events()
    live = G("2026_16_SF_SEA", "SEA", "SF", t="09:30")
    bk = B.consensus(B.match_event(evs, live), FETCHED, live, env)
    assert bk["ok"] is False and "started" in bk["why"] and "spread" not in bk
    # the feed's start time can lag the schedule: a game past its scheduled kickoff is never priced
    late = B.consensus(make_event("KC", "DET", commence="2026-12-20T18:00:00Z"), T("2026-12-20T18:00:30"), KC_DET, env)
    assert late["ok"] is False and "started" in late["why"]
    few = G("2026_16_DAL_NYG", "NYG", "DAL", t="16:25")
    bk = B.consensus(B.match_event(evs, few), FETCHED, few, env)
    assert bk["ok"] is False and "only 4 sportsbooks" in bk["why"] and "5" in bk["why"]
    assert all(bk[m]["n"] == 4 and bk[m]["ok"] is False for m in ("ml", "spread", "total"))
    assert B.consensus(B.match_event(evs, few), FETCHED, few, env.copy_with({"books.min_books": 4}))["ok"] is True
    none = B.consensus(None, FETCHED, G("z", "GB", "CHI"), env)
    assert none["ok"] is False and none["why"] and none["rev"] == B.LADDER_REV
    for r in (bk, none):
        assert B.fair_yes({"market": "moneyline", "team": r["home"]}, r, cfg=env)["p"] is None


def test_consensus_consistency_check_and_unknown_age(env):
    evs = fixture_events()
    odd = G("2026_16_MIA_NYJ", "NYJ", "MIA", t="16:05")
    bk = B.consensus(B.match_event(evs, odd), FETCHED, odd, env)
    assert bk["check_ml_spread"] > 0.2                           # who-wins says 75%, the spread says a toss-up
    assert bk["ml"]["ok"] is False and bk["spread"]["ok"] is False and "do not fit together" in bk["ml"]["why"]
    assert bk["total"]["ok"] is True and bk["ok"] is True        # the total is untouched by that
    assert B.fair_yes({"market": "moneyline", "team": "NYJ"}, bk, cfg=env) == \
        {"p": None, "ok": False, "why": bk["ml"]["why"], "err": None, "disp": None, "n": 5, "market": "moneyline"}
    assert B.fair_yes({"market": "spread", "team": "NYJ", "line": 1.5}, bk, cfg=env)["p"] is None
    assert B.fair_yes({"market": "total", "line": 41.5}, bk, cfg=env)["ok"] is True
    assert B.consensus(B.match_event(evs, odd), FETCHED, odd, env.copy_with({"books.ml_spread_check": 0.5}))["ml"]["ok"]
    # A heavy favourite whose lines DO fit together (this week's real closing lines: 10.5 points, +470 / -640, and
    # 13.5 points, -870 / +595). The two de-vig readings of such a price are 2 to 3 cents apart and the spread's win
    # chance lies beside them: measured against the power reading alone it would be "broken data" every time.
    for sp, h2h, lo_hi in (((10.5, 1.91, 1.91), (5.70, 1.156), (0.14, 0.18)), ((-13.5, 1.91, 1.91), (1.115, 6.95), (0.85, 0.90))):
        fav = B.consensus(make_event("KC", "DET", h2h=h2h, sp=sp), FETCHED, KC_DET, env)
        win = B.spread_win(fav["spread"]["mu"])
        assert abs(win - fav["ml"]["p_home"]) > 0.03 and abs(fav["ml"]["p_home"] - fav["ml"]["p_home_prop"]) > 0.015
        assert fav["check_ml_spread"] < 0.02 and fav["ml"]["ok"] and fav["spread"]["ok"]
        assert lo_hi[0] < fav["ml"]["p_home"] < lo_hi[1]
        # ... and the who-wins number then carries that uncertainty as its error allowance
        assert B.fair_yes({"market": "moneyline", "team": "KC"}, fav, cfg=env)["err"] == \
            pytest.approx(abs(fav["ml"]["p_home"] - fav["ml"]["p_home_prop"]), abs=1e-9)
    # still caught: a favourite's who-wins price that is 5 cents beyond both readings of what the spread allows
    off = B.consensus(make_event("KC", "DET", h2h=(1.08, 9.5), sp=(-10.5, 1.91, 1.91)), FETCHED, KC_DET, env)
    assert off["check_ml_spread"] > 0.03 and not off["ml"]["ok"] and not off["spread"]["ok"]
    # no time at either level: the book stays in, but the game's numbers are shown only, never used
    ev = make_event("KC", "DET")
    for b in ev["bookmakers"][:1]:
        del b["last_update"]
        for m in b["markets"]:
            del m["last_update"]
    bk = B.consensus(ev, FETCHED, KC_DET, env)
    assert bk["age_unknown"] is True and bk["ok"] is False and "how old" in bk["why"] and bk["spread"]["n"] == 6
    f = B.fair_yes({"market": "spread", "team": "KC", "line": 3.5}, bk, cfg=env)
    assert f["p"] == pytest.approx(0.4564, abs=2e-4) and f["ok"] is False and "how old" in f["why"]


# ---- 4. fair_yes -----------------------------------------------------------------------------------------------------

def row(market, team=None, line=None, other=None):
    """A contract row as markets.sim_probs builds it (the quote fields do not matter here)."""
    r = {"market": market, "ticker": "T", "yes_bid": 0.4, "yes_ask": 0.42, "no_ask": 0.6, "mid": 0.41, "p_yes": 0.5}
    if market == "moneyline":
        r.update(label=f"{team} wins", team=team, other=other)
    elif market == "spread":
        r.update(label=f"{team} wins by {line}+", team=team, other=other, line=line)
    else:
        r.update(label=f"over {line}", line=line)
    return r


def test_fair_yes_matches_the_rows_markets_builds():
    """The row fields fair_yes reads are the ones sim_probs / game_markets really produce."""
    from gridsim.markets import sim_probs
    hist = {"margin": {"values": [-7, 3, 10], "counts": [1, 1, 1]}, "total": {"values": [40, 45, 51], "counts": [1, 1, 1]}}
    summ = {"matchup": {"home": "KC", "away": "DET"}, "n_sims": 3, "hist": hist,
            "win": {"home": {"p": 0.6}, "away": {"p": 0.4}}}
    mk = {"moneyline": {"KC": {"ticker": "a"}, "DET": {"ticker": "b"}},
          "spread": [{"ticker": "c", "team": "KC", "line": 3.5}, {"ticker": "d", "team": "DET", "line": 3.5}],
          "total": [{"ticker": "e", "line": 47.5, "strike": 47.5}]}
    rows = sim_probs(summ, mk)
    bk = B.consensus(make_event("KC", "DET"), FETCHED, KC_DET, None)
    got = {r["ticker"]: B.fair_yes(r, bk) for r in rows}
    assert [got[t]["market"] for t in "abcde"] == ["moneyline", "moneyline", "spread", "spread", "total"]
    assert all(got[t]["ok"] for t in "abcde")
    assert got["c"]["p"] == pytest.approx(0.4564, abs=2e-4) and got["d"]["p"] == pytest.approx(0.2759, abs=2e-4)
    assert got["e"]["p"] == pytest.approx(0.4101, abs=2e-4)
    # the raw game_markets rows (no "market" key) read the same
    assert B.fair_yes(mk["spread"][1], bk)["p"] == got["d"]["p"] and B.fair_yes(mk["total"][0], bk)["p"] == got["e"]["p"]


def test_fair_yes_spread_total_and_who_wins(env):
    bk = B.consensus(make_event("KC", "DET"), FETCHED, KC_DET, env)      # every book: KC -3 at even prices, total 44.5
    assert bk["spread"]["mu"] == pytest.approx(3.447, abs=1e-3)
    home = B.fair_yes(row("spread", "KC", 3.5, "DET"), bk, cfg=env)
    assert home["p"] == pytest.approx(0.4564, abs=2e-4) and home["ok"] and home["why"] == ""
    assert home["err"] == 0.02 and home["disp"] == 0.0 and home["n"] == 6 and home["market"] == "spread"
    assert B.fair_yes(row("spread", "KC", 7.5, "DET"), bk, cfg=env)["p"] == pytest.approx(0.3076, abs=2e-4)
    assert B.fair_yes(row("spread", "KC", 2.5, "DET"), bk, cfg=env)["p"] == pytest.approx(0.5436, abs=2e-4)
    # "DET wins by over 3.5" is the home margin under -3.5: everything that is not "KC by more than -3.5"
    away = B.fair_yes(row("spread", "DET", 3.5, "KC"), bk, cfg=env)
    assert away["p"] == pytest.approx(1 - 0.7241, abs=2e-4) and away["ok"]
    # a whole-number strike: "KC wins by over 3" needs 4 or more, and exactly 3 pays neither side's YES
    k3, d3 = B.fair_yes(row("spread", "KC", 3.0), bk, cfg=env)["p"], B.fair_yes(row("spread", "DET", 3.0), bk, cfg=env)["p"]
    assert k3 == pytest.approx(home["p"], abs=1e-9) and d3 < away["p"] + 1e-9
    assert k3 + B.fair_yes(row("spread", "DET", -3.0), bk, cfg=env)["p"] < 1.0               # the 3-point game is neither
    tot = B.fair_yes(row("total", line=47.5), bk, cfg=env)
    assert tot["p"] == pytest.approx(0.4101, abs=2e-4) and tot["ok"] and tot["err"] == 0.02 and tot["n"] == 6
    assert B.fair_yes(row("total", line=41.5), bk, cfg=env)["p"] == pytest.approx(0.5899, abs=2e-4)
    # who wins: Kalshi pays 50 cents a side on a tie, sportsbooks refund
    kc, det = B.fair_yes(row("moneyline", "KC", other="DET"), bk, cfg=env), B.fair_yes(row("moneyline", "DET"), bk, cfg=env)
    ph, tie = bk["ml"]["p_home"], bk["tie"]
    assert tie == pytest.approx(0.0038, abs=1e-4)
    assert kc["p"] == pytest.approx(ph * (1 - tie) + tie / 2, abs=1e-9) and kc["ok"]
    assert kc["p"] + det["p"] == pytest.approx(1.0, abs=1e-9)    # NO on one team is YES on the other: NO = 1 - YES
    assert kc["err"] == pytest.approx(max(0.01, abs(bk["ml"]["p_home"] - bk["ml"]["p_home_prop"])))
    # a heavy favourite: the two de-vig methods disagree by more than a cent, and that becomes the allowance
    big = B.consensus(make_event("KC", "DET", h2h=(1.25, 4.2), sp=(-9.0, 1.91, 1.91)), FETCHED, KC_DET, env)
    f = B.fair_yes(row("moneyline", "KC"), big, cfg=env)
    assert f["ok"] and f["err"] == pytest.approx(big["ml"]["p_home"] - big["ml"]["p_home_prop"]) and f["err"] > 0.012
    # the books disagreeing widens "disp", for the strike in question
    spread_out = B.match_event(fixture_events(), KC_DET)
    bk2 = B.consensus(spread_out, FETCHED, KC_DET, env)
    f = B.fair_yes(row("spread", "KC", 3.5), bk2, cfg=env)
    want = abs(B.spread_over(bk2["spread"]["mu_q75"], 3.5) - B.spread_over(bk2["spread"]["mu_q25"], 3.5)) / 2
    assert f["disp"] == pytest.approx(want) and 0 < f["disp"] < 0.02
    # "wins by 10.5 or more": the ladder and Kalshi have a standing difference there, so the allowance is much larger
    assert B.fair_yes(row("spread", "KC", 9.5), bk, cfg=env)["err"] == 0.02
    far = B.fair_yes(row("spread", "KC", 10.5), bk, cfg=env)
    assert far["ok"] and far["err"] == 0.05
    assert B.fair_yes(row("spread", "DET", 7.5, "KC"), bk, cfg=env)["err"] == 0.02           # (the underdog by 7.5: as before)
    assert B.fair_yes(row("spread", "KC", 13.5), bk, cfg=env.copy_with({"books.big_win_error": 0.0}))["err"] == 0.02
    assert B.fair_yes(row("moneyline", "GB"), bk, cfg=env)["p"] is None                      # not this game's team
    assert B.fair_yes(row("spread", "KC", 3.5), None)["p"] is None and B.fair_yes(row("spread", "KC", 3.5), {})["p"] is None
    assert B.fair_yes(row("spread", "KC", 3.5), {**bk, "rev": 0}, cfg=env)["p"] is None      # another table's numbers


def test_fair_yes_playoff_and_range(env):
    po_game = G("2026_20_DET_KC", "KC", "DET", gt="DIV")
    bk = B.consensus(make_event("KC", "DET"), FETCHED, po_game, env)
    assert bk["playoff"] is True and bk["tie"] == 0.0
    kc = B.fair_yes(row("moneyline", "KC"), bk, cfg=env)
    assert kc["p"] == pytest.approx(bk["ml"]["p_home"], abs=1e-9)                            # no tie to split
    reg = B.consensus(make_event("KC", "DET"), FETCHED, KC_DET, env)
    assert B.fair_yes(row("moneyline", "KC"), reg, playoff=True, cfg=env)["p"] == pytest.approx(reg["ml"]["p_home"])
    assert B.fair_yes(row("spread", "KC", 0.5), reg, playoff=True, cfg=env)["p"] > B.fair_yes(row("spread", "KC", 0.5), reg, cfg=env)["p"]
    # the range the ladder was checked on: 10.5 points either side of the main spread, 9.5 of the main total
    inside = B.fair_yes(row("spread", "KC", 13.5), reg, cfg=env)                             # 10.5 from KC -3
    outside = B.fair_yes(row("spread", "KC", 14.5), reg, cfg=env)
    assert inside["ok"] and not outside["ok"] and outside["p"] == pytest.approx(B.spread_over(reg["spread"]["mu"], 14.5))
    assert "10.5" in outside["why"]
    assert B.fair_yes(row("spread", "DET", 7.5), reg, cfg=env)["ok"]                         # home margin -7.5: 10.5 away
    assert not B.fair_yes(row("spread", "DET", 8.5), reg, cfg=env)["ok"]
    assert B.fair_yes(row("total", line=54.0), reg, cfg=env)["ok"] and B.fair_yes(row("total", line=35.0), reg, cfg=env)["ok"]
    far = B.fair_yes(row("total", line=54.5), reg, cfg=env)
    assert not far["ok"] and far["p"] is not None and "9.5" in far["why"]
    assert B.fair_yes(row("total", line=54.5), reg, cfg=env.copy_with({"books.total_range_points": 12}))["ok"]
    # a main spread of 11 or more: "wins by" contracts are shown, not used; who-wins and the total still are
    blowout = B.consensus(make_event("KC", "DET", h2h=(1.14, 6.0), sp=(-13.5, 1.91, 1.91)), FETCHED, KC_DET, env)
    assert blowout["check_ml_spread"] < 0.03
    f = B.fair_yes(row("spread", "KC", 13.5), blowout, cfg=env)
    assert not f["ok"] and f["p"] is not None and "13.5" in f["why"]
    assert B.fair_yes(row("moneyline", "KC"), blowout, cfg=env)["ok"] and B.fair_yes(row("total", line=44.5), blowout, cfg=env)["ok"]


def test_self_check_passes_without_key_network_or_files(env, tmp_path):
    r = B.self_check()
    assert r["ok"] is True and r["failed"] == [] and r["checks"]["sample books"] == [6, 6, 6]
    assert r["checks"]["spread 3 over 3.5"] == 0.4564
    assert not (tmp_path / "cache").exists() and list((tmp_path / "gd").iterdir()) == []


# ---- 7. budget -------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("last, now, due", [
    # Sunday 1:00 PM games kick off at 18:00Z: marks at Sat 18:00, Sun 12:00, 16:00 and 17:15
    ("2026-12-20T10:00", "2026-12-20T11:59", False),
    ("2026-12-20T10:00", "2026-12-20T12:00", True),              # the 6-hour mark, to the minute
    ("2026-12-20T10:00", "2026-12-20T12:29", True),
    ("2026-12-20T12:30", "2026-12-20T15:00", False),             # that fetch covered it
    ("2026-12-20T12:30", "2026-12-20T15:06", True),              # 6 hours before the 4:05 window (21:05Z)
    ("2026-12-20T15:30", "2026-12-20T15:59", False),
    ("2026-12-20T15:30", "2026-12-20T16:20", True),              # 2 hours before 1:00
    ("2026-12-20T16:20", "2026-12-20T17:14", False),
    ("2026-12-20T16:20", "2026-12-20T17:30", True),              # the 45-minute mark: the closing number
    ("2026-12-20T17:30", "2026-12-20T17:59", False),
    ("2026-12-20T17:30", "2026-12-20T18:00", False),             # kicked off: the 1:00 window is over
    ("2026-12-20T17:30", "2026-12-20T19:06", True),              # 2 hours before 4:05; 4:25 is the same window
    ("2026-12-20T19:10", "2026-12-20T19:19", False),
    ("2026-12-20T19:10", "2026-12-20T19:21", True),              # 6 hours before Sunday night (01:20Z)
    ("2026-12-20T19:21", "2026-12-20T20:19", False),
    ("2026-12-20T19:21", "2026-12-20T20:21", True),              # 45 minutes before 4:05 (not a second set for 4:25)
    ("2026-12-20T20:21", "2026-12-20T20:45", False),
    ("2026-12-15T12:00", "2026-12-16T11:59", False),             # midweek: nothing within a day of a kickoff ...
    ("2026-12-15T12:00", "2026-12-16T12:00", True),              # ... so the once-a-day look
    ("2026-12-16T12:00", "2026-12-17T01:16", True),              # a day before Thursday night
    ("2026-12-21T19:16", "2026-12-21T23:14", False),
    ("2026-12-21T19:16", "2026-12-22T00:31", True),              # Monday night's closing look
    ("2026-12-22T00:31", "2026-12-22T01:16", False),             # the week's last game has started: nothing left
])
def test_marks_before_each_kickoff_window(env, last, now, due):
    set_key()
    put_state(env, last_ok_utc=B._iso(T(last)), remaining=400)
    got = B.fetch_due(env, T(now), WEEK)
    assert bool(got) is due, got


def test_windows_group_kickoffs_within_half_an_hour():
    now = T("2026-12-15T12:00")
    w = B._windows(WEEK, now)
    assert [B._iso(x)[:16] for x in w] == ["2026-12-18T01:15", "2026-12-20T18:00", "2026-12-20T21:05",
                                           "2026-12-21T01:20", "2026-12-22T01:15"]
    assert len(B._windows(WEEK, T("2026-12-20T18:00"))) == 3                                 # started games drop out
    played = [dict(g, home_score=24) if g["game_id"] == "2026_16_SF_ARI" else g for g in WEEK]
    assert len(B._windows(played, now)) == 4


def test_one_fetch_covers_every_passed_mark(env, net):
    set_key()
    put_state(env, last_ok_utc="2026-12-18T02:00:00+00:00", remaining=400)
    n = net(ok())
    now = T("2026-12-20T17:20")                                  # 24 h, 6 h, 2 h and 45 min before 1:00 all passed
    r = B.refresh(env, now, WEEK)
    assert r["fetched"] is True and r["events"] == 6 and r["cost"] == 3 and r["remaining"] == 497 and r["error"] == ""
    assert "kickoff" in r["reason"]
    assert B.fetch_due(env, now, WEEK) is None and B.refresh(env, now, WEEK)["fetched"] is False
    assert B.refresh(env, T("2026-12-20T17:50"), WEEK)["fetched"] is False and len(n.calls) == 1
    st = state(env)
    assert st["last_ok_utc"] == "2026-12-20T17:20:00+00:00" and st["remaining"] == 497 and st["used"] == 3
    assert st["last_cost"] == 3 and st["fails"] == 0 and st["error"] == "" and st["key_tag"] == B._tag(KEY)
    # the request: the whole slate, the ten books, three markets, decimal prices, and no key in the address
    url = n.calls[0]["url"]
    assert url.startswith("https://api.the-odds-api.com/v4/sports/americanfootball_nfl/odds?")
    assert "bookmakers=draftkings,fanduel,betmgm,betrivers,bovada,betonlineag,lowvig,betus,mybookieag,pinnacle" in url
    assert "markets=h2h,spreads,totals" in url and "oddsFormat=decimal" in url and "dateFormat=iso" in url
    assert KEY not in url and "apiKey" not in url and n.calls[0]["key"] == KEY and n.calls[0]["timeout"] == 10
    # the cache: trimmed, with the time of the fetch
    cache = json.loads(B.cache_path(env).read_text(encoding="utf-8"))
    assert cache["fetched_utc"] == "2026-12-20T17:20:00+00:00" and len(cache["events"]) == 6
    assert set(cache["events"][0]) == {"id", "commence_time", "home_team", "away_team", "bookmakers"}
    assert "kalshi" not in {b["key"] for b in cache["events"][0]["bookmakers"]}              # never asked for
    assert set(cache["events"][0]["bookmakers"][0]) == {"key", "last_update", "markets"}
    assert not list(B.cache_path(env).parent.glob("*.partial")) and not list(B.cache_path(env).parent.glob("*.lock"))


def test_month_budget_is_counted_from_the_kickoffs(env):
    bc = B._bc(env)
    now = T("2026-12-15T12:00")                                  # Tuesday noon, just fetched
    assert B._fetches_left(bc, "full", now, now, WEEK) == 22     # 5 windows x 4 marks + 2 quiet days
    assert B._fetches_left(bc, "lean", now, now, WEEK) == 14     # 5 x 2 + 4 quiet days
    assert B._fetches_left(bc, "closing", now, now, WEEK) == 5
    assert B._fetches_left(bc, "full", now, None, WEEK) == 23    # never fetched: one more, now
    # only what is left this month counts: on the 31st a January game's early marks are next month's business
    jan = [G("2026_18_A", "KC", "DET", "2027-01-03", "13:00", week=18)]
    assert B._fetches_left(bc, "full", T("2026-12-31T12:00"), T("2026-12-31T12:00"), jan) == 0
    assert B._fetches_left(bc, "full", T("2026-12-20T17:20"), T("2026-12-20T17:20"), []) == 0


@pytest.mark.parametrize("remaining, cost, level", [
    (96, None, "full"),          # 22 fetches x 3 credits = 66, plus the 30 kept in reserve
    (95, None, "lean"),
    (72, None, "lean"),          # 14 x 3 = 42
    (71, None, "closing"),
    (33, None, "closing"),       # at least one more closing look fits
    (32, None, "paused"),
    (0, None, "paused"),
    (162, 6, "full"),            # the API charged 6 a look: 22 x 6 = 132
    (161, 6, "lean"),
    (113, 6, "closing"),         # 14 x 6 = 84 does not fit in 83
])
def test_plan_level_from_credits_left_and_observed_cost(env, remaining, cost, level):
    set_key()
    now = T("2026-12-15T12:00")
    put_state(env, last_ok_utc=B._iso(now), remaining=remaining, last_cost=cost)
    assert B.plan_level(env, now, WEEK) == level
    assert B.status(env, now, WEEK)["level"] == level


def test_levels_fetch_less_and_paused_fetches_nothing(env):
    set_key()
    now = T("2026-12-20T16:20")                                  # the 2-hour mark of the 1:00 games has just passed
    put_state(env, last_ok_utc="2026-12-20T15:30:00+00:00", remaining=400)
    assert B.fetch_due(env, now, WEEK)
    put_state(env, last_ok_utc="2026-12-20T15:30:00+00:00", remaining=50)
    assert B.plan_level(env, now, WEEK) == "lean" and B.fetch_due(env, now, WEEK) is None    # lean has no 2-hour mark
    assert B.fetch_due(env, T("2026-12-20T17:20"), WEEK)                                     # but it has the closing one
    put_state(env, last_ok_utc="2026-12-19T00:00:00+00:00", remaining=40)
    assert B.plan_level(env, now, WEEK) == "closing" and B.fetch_due(env, now, WEEK) is None  # no daily look either
    assert B.fetch_due(env, T("2026-12-20T17:20"), WEEK)
    put_state(env, last_ok_utc="2026-12-19T00:00:00+00:00", remaining=31)
    assert B.plan_level(env, now, WEEK) == "paused" and B.fetch_due(env, T("2026-12-20T17:20"), WEEK) is None
    assert B.fetch_due(env, T("2026-12-20T17:20"), WEEK, manual=True) is None
    # a new month: the old count is forgotten, one fetch goes out and its headers set the truth
    jan = [G("2026_18_A", "KC", "DET", "2027-01-03", "13:00", week=18)]
    assert B.fetch_due(env, T("2027-01-01T13:00"), jan) == "daily"
    # without the API's counters GridSim keeps its own count against books.monthly_credits
    put_state(env, last_ok_utc="2026-12-19T00:00:00+00:00", remaining=None, spent_est=455)
    assert B.status(env, now, WEEK)["remaining"] == 45 and B.status(env, now, WEEK)["remaining_known"] is False
    assert B.plan_level(env, now, WEEK) == "closing"
    assert B.plan_level(env.copy_with({"books.monthly_credits": 2000}), now, WEEK) == "full"


def test_observed_cost_adapts_the_plan(env, net):
    set_key()
    put_state(env, last_ok_utc="2026-12-15T10:00:00+00:00", remaining=170)
    now = T("2026-12-16T10:00")                                  # the once-a-day look
    assert B.plan_level(env, now, WEEK) == "full"
    n = net(ok({"x-requests-remaining": "150", "x-requests-used": "350", "x-requests-last": "6"}))
    r = B.refresh(env, now, WEEK)
    assert r["fetched"] and r["cost"] == 6 and state(env)["last_cost"] == 6 and len(n.calls) == 1
    assert B.plan_level(env, now, WEEK) == "lean"                # 21 x 6 no longer fits in 150 - 30
    s = B.status(env, now, WEEK)
    assert s["last_cost"] == 6 and s["remaining"] == 150 and s["monthly"] == 500 and "costs 6" in s["message"]
    # no counters in the answer: the documented price is assumed and counted
    put_state(env, last_ok_utc="2026-12-15T10:00:00+00:00")
    n = net(ok({}))
    assert B.refresh(env, now, WEEK)["cost"] == 3
    assert state(env)["spent_est"] == 3 and state(env)["remaining"] is None and B.status(env, now, WEEK)["remaining"] == 497
    # an empty answer costs nothing, and is a good fetch all the same
    put_state(env, last_ok_utc="2026-12-15T10:00:00+00:00", spent_est=30)
    net(ok({}, b"[]"))
    r = B.refresh(env, now, WEEK)
    assert r["fetched"] and r["events"] == 0 and r["cost"] == 0 and state(env)["spent_est"] == 30
    assert state(env)["last_ok_utc"] == B._iso(now) and B.for_game(env, KC_DET, now)["ok"] is False


def test_no_key_no_games_or_switched_off_means_no_request(env, net):
    n = net(ok())
    now = T("2026-12-20T17:20")
    assert B.api_key(env) is None and B.fetch_due(env, now, WEEK) is None                    # no key
    assert B.refresh(env, now, WEEK) == {"fetched": False, "reason": None, "error": ""}
    assert B.refresh(env, now, WEEK, manual=True)["fetched"] is False
    assert not B.state_path(env).exists() and not B.cache_path(env).exists()
    set_key()
    assert B.api_key(env) == KEY
    assert B.fetch_due(env, now, []) is None                                                 # no games
    assert B.fetch_due(env, now, [dict(g, home_score=20) for g in WEEK]) is None             # all played
    assert B.fetch_due(env, T("2026-12-22T02:00"), WEEK) is None                             # all kicked off
    assert B.refresh(env, T("2026-12-22T02:00"), WEEK, manual=True)["fetched"] is False
    assert B.refresh(env, now) == {"fetched": False, "reason": None, "error": ""}            # no schedule file: no slate
    off = env.copy_with({"books.enabled": False})
    assert B.fetch_due(off, now, WEEK) is None and B.refresh(off, now, WEEK)["fetched"] is False
    assert B.for_game(off, KC_DET, now) is None and B.status(off, now, WEEK)["level"] == "off"
    assert n.calls == []
    assert B.fetch_due(env, now, WEEK)                                                       # and with all three: due


def test_slate_comes_from_the_saved_schedule_file(env, net):
    """Without a list of games the price check reads the schedule file in the data cache: no download."""
    import polars as pl
    done = [G("2026_15_A_B", "KC", "DEN", "2026-12-13", "13:00", week=15, score=27)]
    nxt = [G("2026_17_NE_BUF", "BUF", "NE", "2026-12-27", "13:00", week=17)]
    B.cache_path(env).parent.mkdir(parents=True)
    pl.DataFrame(done + WEEK + nxt, schema_overrides={"home_score": pl.Int32}).write_parquet(
        B.cache_path(env).parent / "schedules.parquet")
    now = T("2026-12-20T17:20")
    assert [g["game_id"] for g in B._week_games(env, now)] == [g["game_id"] for g in WEEK]
    assert len(B._season_games(env, now)) == 8
    set_key()
    n = net(ok())
    assert B.refresh(env, now)["fetched"] is True and len(n.calls) == 1
    assert B.status(env, now)["level"] == "full" and B.plan_level(env, now) == "full"


def test_manual_scan_fetches_at_most_every_15_minutes_and_only_at_full(env, net):
    set_key()
    n = net(ok())
    put_state(env, last_ok_utc="2026-12-19T12:00:00+00:00", remaining=400)
    assert B.fetch_due(env, T("2026-12-19T12:10"), WEEK) is None
    assert B.fetch_due(env, T("2026-12-19T12:10"), WEEK, manual=True) is None                # 10 minutes: too soon
    assert B.fetch_due(env, T("2026-12-19T12:16"), WEEK, manual=True) == "manual"
    assert B.refresh(env, T("2026-12-19T12:16"), WEEK, manual=True)["reason"] == "manual"
    assert B.refresh(env, T("2026-12-19T12:20"), WEEK, manual=True)["fetched"] is False and len(n.calls) == 1
    put_state(env, last_ok_utc="2026-12-19T12:00:00+00:00", remaining=75)                    # lean: the button adds nothing
    assert B.fetch_due(env, T("2026-12-19T12:30"), WEEK, manual=True) is None


def test_two_price_checks_at_once_make_one_request(env, net, monkeypatch):
    set_key()
    put_state(env, last_ok_utc="2026-12-19T00:00:00+00:00", remaining=400)
    now = T("2026-12-20T17:20")
    locked = []

    def answer(url, key, timeout=10):                            # the request is made while holding the lock
        locked.append(Path(str(B.state_path(env)) + ".lock").exists())
        calls.append(url)
        return ok()

    calls, others = [], []
    monkeypatch.setattr(B, "_http_get", answer)
    real = userdata.file_lock

    class Lock(real):
        """The first one to ask for the lock finds another process got in just before it."""

        def __enter__(self):
            if not others:
                others.append(None)
                others[0] = B.refresh(env, now, WEEK)
            return super().__enter__()

    monkeypatch.setattr(userdata, "file_lock", Lock)
    mine = B.refresh(env, now, WEEK)                             # both saw "due" before either had the lock
    assert others[0]["fetched"] is True and mine["fetched"] is False and mine["error"] == ""
    assert len(calls) == 1 and locked == [True]


# ---- 8. failures -----------------------------------------------------------------------------------------------------

def good_fetch(env, net, when="2026-12-19T18:30"):
    put_state(env, remaining=400)
    net(ok())
    assert B.refresh(env, T(when), WEEK)["fetched"] is True
    return B.cache_path(env).read_bytes()


def test_refused_key_stops_until_another_key_is_saved(env, net):
    set_key()
    before = good_fetch(env, net)
    n = net(err(401, "INVALID_KEY", "API key is not valid. Get an API key at https://the-odds-api.com"))
    now = T("2026-12-20T17:20")
    r = B.refresh(env, now, WEEK)
    assert r["fetched"] is False and r["error"] == B.MSG_KEY and len(n.calls) == 1
    assert B.cache_path(env).read_bytes() == before                                          # the old lines are kept
    st = state(env)
    assert st["error_kind"] == "key" and st["fails"] == 1 and st["last_ok_utc"] == "2026-12-19T18:30:00+00:00"
    for later in ("2026-12-20T17:50", "2026-12-21T19:20", "2026-12-21T23:20"):
        assert B.fetch_due(env, T(later), WEEK) is None and B.refresh(env, T(later), WEEK, manual=True)["fetched"] is False
    assert len(n.calls) == 1
    s = B.status(env, now, WEEK)
    assert s["error_kind"] == "key" and s["message"] == B.MSG_KEY and s["next_utc"] is None
    set_key("another-KEY-0123456789abcdef")                      # a different key: a clean start
    n2 = net(ok())
    assert B.fetch_due(env, now, WEEK)
    assert B.refresh(env, now, WEEK)["fetched"] is True and n2.calls[0]["key"] == "another-KEY-0123456789abcdef"
    assert state(env)["error"] == "" and state(env)["key_tag"] == B._tag("another-KEY-0123456789abcdef")


def test_used_up_credits_wait_for_the_first_of_the_month(env, net):
    set_key()
    before = good_fetch(env, net)
    # the API documents a used-up allowance as a 401 with its own error code: not a bad key
    n = net(err(401, "OUT_OF_USAGE_CREDITS", "The usage credit limit of the subscription has been reached for the month."))
    r = B.refresh(env, T("2026-12-20T17:20"), WEEK)
    assert r["error"] == B.MSG_QUOTA and B.cache_path(env).read_bytes() == before
    st = state(env)
    assert st["error_kind"] == "quota" and st["remaining"] == 0 and st["retry_utc"] == "2027-01-01T00:00:00+00:00"
    assert B.fetch_due(env, T("2026-12-21T19:20"), WEEK) is None and len(n.calls) == 1
    assert B.status(env, T("2026-12-21T19:20"), WEEK)["level"] == "paused"
    assert B.status(env, T("2026-12-21T19:20"), WEEK)["message"] == B.MSG_QUOTA
    jan = [G("2026_18_A", "KC", "DET", "2027-01-03", "13:00", week=18)]
    assert B.fetch_due(env, T("2027-01-01T13:00"), jan)                                      # a new month: look again
    # the same code on a 429 means the same; and if the API's month has not turned yet on the 1st, it is asked
    # again a few hours later instead of the whole new month being written off
    net(err(429, "OUT_OF_USAGE_CREDITS", "Usage quota has been reached"))
    assert B.refresh(env, T("2027-01-01T13:00"), jan)["error"] == B.MSG_QUOTA
    assert B.fetch_due(env, T("2027-01-01T15:00"), jan) is None and B.fetch_due(env, T("2027-01-01T19:01"), jan)


def test_rate_limit_waits_an_hour_and_other_errors_six(env, net):
    set_key()
    before = good_fetch(env, net)
    n = net(err(429, "EXCEEDED_FREQ_LIMIT", "Requests are being sent too frequently"))
    now = T("2026-12-20T12:05")
    assert B.refresh(env, now, WEEK)["error"] == B.MSG_RATE and state(env)["error_kind"] == "rate"
    assert B.fetch_due(env, T("2026-12-20T13:04"), WEEK) is None and B.fetch_due(env, T("2026-12-20T13:06"), WEEK)
    assert state(env)["remaining"] == 497                        # a rate limit says nothing about the month's credits
    # another 4xx: wait six hours, and keep what the API said for Settings (cut short, on one line)
    net(err(422, "INVALID_BOOKMAKERS", "Invalid bookmakers:\n notabook. " + "x" * 400))
    r = B.refresh(env, T("2026-12-20T13:06"), WEEK)
    assert "422" in r["error"] and "Invalid bookmakers: notabook" in r["error"] and "\n" not in r["error"]
    assert len(r["error"]) < 300 and state(env)["error_kind"] == "http"
    assert B.fetch_due(env, T("2026-12-20T19:05"), WEEK) is None and B.fetch_due(env, T("2026-12-20T19:07"), WEEK)
    assert "422" in B.status(env, T("2026-12-20T14:00"), WEEK)["message"]
    assert B.cache_path(env).read_bytes() == before and len(n.calls) == 1
    net(ok())                                                    # the next good fetch clears the error
    assert B.refresh(env, T("2026-12-20T19:07"), WEEK)["fetched"] and state(env)["error"] == "" and state(env)["fails"] == 0


@pytest.mark.parametrize("answer", [
    TimeoutError("timed out"),
    urllib.error.URLError("no route to host"),
    OSError("network is unreachable"),
    (200, OK_HEADERS, b"<html>Service unavailable</html>"),      # not JSON
    (200, OK_HEADERS, b'{"message": "not a list"}'),
    (503, {}, b"upstream error"),
    RuntimeError("anything at all"),
])
def test_no_answer_keeps_the_old_lines_and_tries_three_times_an_hour(env, net, answer):
    set_key()
    before = good_fetch(env, net)
    n = net(answer)
    for i, when in enumerate(("2026-12-20T12:01", "2026-12-20T12:20", "2026-12-20T12:40")):
        r = B.refresh(env, T(when), WEEK)                        # never raises
        assert r["fetched"] is False and r["error"] == B.MSG_NET and len(n.calls) == i + 1
        assert B.cache_path(env).read_bytes() == before
    assert state(env)["fails"] == 3 and state(env)["error_kind"] == "network"
    assert B.fetch_due(env, T("2026-12-20T12:50"), WEEK) is None                             # three tries this hour
    assert B.refresh(env, T("2026-12-20T12:55"), WEEK)["fetched"] is False and len(n.calls) == 3
    assert B.fetch_due(env, T("2026-12-20T13:02"), WEEK)                                     # the first one is an hour old
    # the lines saved before are still served, with their age
    bk = B.for_game(env, KC_DET, T("2026-12-20T12:55"))
    assert bk["ok"] and bk["fetched_utc"] == "2026-12-19T18:30:00+00:00"
    s = B.status(env, T("2026-12-20T12:55"), WEEK)
    assert s["error_kind"] == "network" and B.MSG_NET in s["message"] and "Sportsbooks last read" in s["message"]


def test_refresh_never_raises_and_a_full_disk_spends_nothing(env, net, monkeypatch):
    set_key()
    n = net(ok())
    now = T("2026-12-20T17:20")

    def full_disk(*a, **k):
        raise OSError("disk full")

    with monkeypatch.context() as m:
        m.setattr(B, "_write_json", full_disk)
        r = B.refresh(env, now, WEEK)
    assert r["fetched"] is False and "OSError" in r["error"] and KEY not in r["error"]
    assert n.calls == []                                         # what cannot be written down is not asked for
    # the notes can be written but the lines cannot: counted as a look, tried again at most three times an hour
    real = B._write_json

    def no_cache(p, obj):
        if p.name == "books_nfl.json":
            raise OSError("disk full")
        real(p, obj)

    with monkeypatch.context() as m:
        m.setattr(B, "_write_json", no_cache)
        r = B.refresh(env, now, WEEK)
    assert r["fetched"] is False and r["error"] == B.MSG_DISK and len(n.calls) == 1
    st = state(env)
    assert st["error_kind"] == "disk" and st["remaining"] == 497 and st["last_ok_utc"] == "" and st["fails"] == 1
    B.state_path(env).write_text("{not json", encoding="utf-8")                              # a damaged state file
    assert B.status(env, now, WEEK)["has_key"] is True
    assert B.refresh(env, now, WEEK)["fetched"] is True and len(n.calls) == 2 and state(env)["error"] == ""


def test_the_key_is_in_no_file_and_no_message(env, net, tmp_path):
    set_key()
    said = []
    now = [T("2026-12-19T12:00")]

    def go(answer, manual=False, minutes=61):
        net(answer)
        now[0] += dt.timedelta(minutes=minutes)
        said.append(B.refresh(env, now[0], WEEK, manual=manual))
        said.append(B.status(env, now[0], WEEK))
        said.append(B.fetch_due(env, now[0], WEEK))

    go(ok())
    go(err(422, "SOME_ERROR", f"bad request for apiKey={KEY} (key {KEY})"), minutes=24 * 60)  # the key echoed back
    go(TimeoutError(f"timeout talking to https://api.the-odds-api.com/?apiKey={KEY}"), minutes=7 * 60)
    go((200, OK_HEADERS, f"not json {KEY}".encode()))
    go(err(429, "EXCEEDED_FREQ_LIMIT", KEY))
    go(ok(), manual=True, minutes=90)
    go(err(401, "INVALID_KEY", f"API key {KEY} is not valid"), minutes=8 * 60)
    net(ok())
    said.append(B.check_key(KEY, env))
    net(err(401, "INVALID_KEY", f"API key {KEY} is not valid"))
    said.append(B.check_key(KEY, env))
    net(err(500, "", f"oops {KEY}"))
    said.append(B.check_key(KEY, env))
    net(TimeoutError(KEY))
    said.append(B.check_key(KEY, env))
    said.append(B.for_game(env, KC_DET, now[0]))
    assert any(isinstance(s, dict) and s.get("fetched") for s in said) and any("422" in json.dumps(s) for s in said)
    assert KEY not in json.dumps(said, default=str)
    files = [p for p in tmp_path.rglob("*") if p.is_file()]
    assert {p.name for p in files} >= {".env", "books_nfl.json", "books_state.json"}
    for p in files:
        if p.name != ".env":                                     # the one place the user's key lives
            assert KEY.encode() not in p.read_bytes(), p
    st = B.status(env, now[0], WEEK)
    assert st["key_tail"] == KEY[-3:] and st["has_key"] is True and st["key_from_environment"] is False
    assert state(env)["key_tag"] == B._tag(KEY) and len(B._tag(KEY)) == 8 and B._tag(KEY) not in KEY


def test_http_get_sends_the_key_in_a_header_only(monkeypatch):
    seen = []

    class Answer:
        status = 200
        headers = email.message.Message()

        def read(self):
            return b"[]"

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    Answer.headers["X-Requests-Remaining"] = "499"

    def fake(req, timeout=None):
        seen.append((req, timeout))
        return Answer()

    monkeypatch.setattr(urllib.request, "urlopen", fake)
    status, headers, body = B._http_get(B.URL_ODDS + "?markets=h2h", KEY, timeout=7)
    assert (status, headers, body) == (200, {"x-requests-remaining": "499"}, b"[]")
    req, timeout = seen[0]
    assert timeout == 7 and req.get_method() == "GET" and KEY not in req.full_url
    assert req.full_url.startswith("https://api.the-odds-api.com/v4/")
    assert {k.lower(): v for k, v in req.header_items()}["x-api-key"] == KEY and req.data is None

    def refused(req, timeout=None):                              # an HTTP error is an answer, not a crash
        raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", email.message.Message(),
                                     io.BytesIO(b'{"message":"API key is not valid","error_code":"INVALID_KEY"}'))

    monkeypatch.setattr(urllib.request, "urlopen", refused)
    status, headers, body = B._http_get(B.URL_SPORTS, KEY)
    assert status == 401 and headers == {} and B._api_error(body) == ("INVALID_KEY", "API key is not valid")


def test_check_key(env, net):
    n = net(ok({"x-requests-remaining": "480", "x-requests-used": "20"}, b"[]"))
    r = B.check_key(f"  {KEY}\n", env)
    assert r == {"ok": True, "status": 200, "message": "The Odds API accepted the key.", "remaining": 480, "used": 20}
    assert n.calls == [{"url": "https://api.the-odds-api.com/v4/sports", "key": KEY, "timeout": 10.0}]   # the free call
    assert state(env)["remaining"] == 480 and state(env)["key_tag"] == B._tag(KEY)           # shown at once
    net(ok({}, b"[]"))
    assert B.check_key(KEY)["ok"] is True and B.check_key(KEY)["remaining"] is None          # no counters: fine
    net(err(401, "INVALID_KEY", "API key is not valid"))
    r = B.check_key(KEY, env)
    assert r["ok"] is False and r["status"] == 401 and "did not accept" in r["message"]
    n = net(TimeoutError("timed out"))
    r = B.check_key(KEY, env)
    assert r["ok"] is None and "could not reach" in r["message"] and len(n.calls) == 1
    net(err(500, "", "boom"))
    assert B.check_key(KEY, env)["ok"] is None
    n = net(ok())
    for bad in ("", "   ", None, "two words"):
        assert B.check_key(bad, env)["ok"] is False
    assert n.calls == []                                         # nothing is sent for something that is not a key
    # a key that was refused during a fetch and now passes the check is tried again
    set_key()
    put_state(env, error="x", error_kind="key", fails=2)
    assert B.fetch_due(env, T("2026-12-20T17:20"), WEEK) is None
    net(ok({}, b"[]"))
    assert B.check_key(KEY, env)["ok"] is True and B.fetch_due(env, T("2026-12-20T17:20"), WEEK)


# ---- status and the cache reader ------------------------------------------------------------------------------------

def test_status_says_it_in_plain_words(env, net, monkeypatch):
    now = T("2026-12-20T17:20")
    s = B.status(env, now, WEEK)
    assert s["has_key"] is False and s["level"] == "off" and s["key_tail"] == ""
    assert s["message"] == "Sportsbook comparison is off. Add a free key under Settings → Sportsbooks."
    set_key()
    s = B.status(env, now, WEEK)                                 # a key, nothing fetched yet
    assert s["has_key"] and s["fetched_utc"] is None and s["level"] == "full" and s["next_utc"] == B._iso(now)
    assert s["message"].startswith("No sportsbook lines yet") and "next look with the next price check" in s["message"]
    assert "500 of 500 free lookup credits left this month (GridSim's own count)" in s["message"]
    n = net(ok())
    B.refresh(env, now, WEEK)
    later = T("2026-12-20T17:40")
    s = B.status(env, later, WEEK)
    assert s["fetched_utc"] == B._iso(now) and s["age_minutes"] == 20.0 and s["events"] == 6 and s["books"] == 10
    assert s["remaining"] == 497 and s["remaining_known"] and s["monthly"] == 500 and s["used"] == 3 and s["error"] == ""
    assert s["next_utc"] == "2026-12-20T19:05:00+00:00"          # two hours before the 4:05 window
    for part in ("Sportsbooks last read ", "10 sportsbooks", "497 of 500 free lookup credits left this month", "one look costs 3",
                 "next look about "):
        assert part in s["message"], s["message"]
    assert len(n.calls) == 1                                     # status itself never asks anything
    # the key set as a Windows environment variable wins over the file: Settings can say so
    monkeypatch.setenv("ODDS_API_KEY", "from-the-environment-0123456789")
    s = B.status(env, later, WEEK)
    assert s["key_from_environment"] is True and s["key_tail"] == "789"
    monkeypatch.delenv("ODDS_API_KEY")
    set_key("short")                                             # too short to show any of it
    assert B.status(env, later, WEEK)["key_tail"] == ""
    # nothing coming up
    set_key()
    s = B.status(env, T("2026-12-22T02:00"), WEEK)
    assert s["next_utc"] is None and "no game coming up" in s["message"]
    put_state(env, last_ok_utc=B._iso(now), remaining=31)
    assert "paused until the 1st" in B.status(env, later, WEEK)["message"]
    put_state(env, last_ok_utc=B._iso(now), remaining=40)
    assert "only the last look before each kickoff" in B.status(env, later, WEEK)["message"]


def test_for_game_reads_the_cache_without_any_request(env, net):
    assert B.for_game(env, KC_DET, T("2026-12-20T17:20")) is None                            # nothing saved yet
    set_key()
    n = net(ok())
    now = T("2026-12-20T17:15")
    B.refresh(env, now, WEEK)
    bk = B.for_game(env, KC_DET, T("2026-12-20T17:20"))
    assert bk == B.consensus(B.match_event(fixture_events(), KC_DET), now, KC_DET, env)
    assert bk["spread"]["n"] == 7 and bk["fetched_utc"] == "2026-12-20T17:15:00+00:00"
    bk["spread"]["mu"] = 99                                      # the caller's copy is its own
    assert B.for_game(env, KC_DET, T("2026-12-20T17:20"))["spread"]["mu"] != 99
    assert B.for_game(env, BUF_NE, T("2026-12-20T17:20"))["home"] == "BUF"
    live = B.for_game(env, G("2026_16_SF_SEA", "SEA", "SF", t="09:30"), T("2026-12-20T17:20"))
    assert live["ok"] is False and "started" in live["why"]
    assert B.for_game(env, G("z", "GB", "CHI"), T("2026-12-20T17:20"))["ok"] is False        # not in the feed
    # shown for a day, then not at all
    assert B.for_game(env, KC_DET, T("2026-12-21T17:14")) is not None
    assert B.for_game(env, KC_DET, T("2026-12-21T17:16")) is None
    # a setting that changes the consensus is honoured at once (no stale memory)
    assert B.for_game(env.copy_with({"books.min_books": 8}), KC_DET, T("2026-12-20T17:20"))["spread"]["ok"] is False
    assert len(n.calls) == 1
    B.cache_path(env).write_text("{broken", encoding="utf-8")
    assert B.for_game(env, KC_DET, T("2026-12-20T17:20")) is None


# ---- 11. config ------------------------------------------------------------------------------------------------------

def test_books_settings_never_change_the_config_hash(env):
    cfg = load_config(use_local=False)
    assert "books" in gconfig.HASH_EXCLUDE
    assert cfg.raw["books"] == B.DEFAULTS                        # config.yaml and the built-in fallback say the same
    assert gconfig.config_hash({k: v for k, v in cfg.raw.items() if k != "books"}) == cfg.hash
    changes = {"enabled": False, "key_env": "OTHER", "bookmakers": ["pinnacle"], "monthly_credits": 20000,
               "reserve_credits": 0, "marks_hours": {"full": [1]}, "manual_min_gap_minutes": 1, "min_books": 3,
               "max_market_age_minutes": 30, "pair_max_gap_minutes": 5, "display_max_age_hours": 2,
               "ml_spread_check": 0.05, "spread_range_points": 6.5, "max_main_spread": 7.5, "total_range_points": 5.5,
               "min_gap": 0.03, "strong_gap": 0.06, "model_error": {"moneyline": 0.02}, "big_win_points": 14.5,
               "big_win_error": 0.03, "timeout": 3}
    assert set(changes) == set(cfg.raw["books"])
    for k, v in changes.items():
        assert cfg.copy_with({f"books.{k}": v}).hash == cfg.hash, k
    assert cfg.copy_with({"scanner.min_edge": 0.05}).hash != cfg.hash                        # (a hashed section does)
    # a partial section (an older config.local.yaml) falls back to the shipped values
    part = B._bc(cfg.copy_with({"books": {"min_books": 4, "marks_hours": {"lean": [3]}}}))
    assert part["min_books"] == 4 and part["marks_hours"] == {"full": [24, 6, 2, 0.75], "lean": [3], "closing": [0.75]}
    assert part["timeout"] == 10 and B._bc(None) == B.DEFAULTS


def test_config_comments_describe_every_books_setting():
    """The Settings page shows the comment beside or right above each key."""
    text = gconfig.DEFAULT_CONFIG_PATH.read_text(encoding="utf-8").split("\nbooks:\n", 1)[1].split("\n\n", 1)[0]
    pending = False
    for line in text.splitlines():
        if line.strip().startswith("#"):
            pending = True
            continue
        assert "#" in line or pending, f"no description: {line}"
        pending = False


# ---- 14. developer only ----------------------------------------------------------------------------------------------

@pytest.mark.slow
@pytest.mark.skipif(not os.environ.get("GRIDSIM_FIT_TEST"), reason="developer check: set GRIDSIM_FIT_TEST=1 to refit")
def test_refit_reproduces_the_shipped_table():
    import polars as pl
    sched = gconfig.REPO_ROOT / "data" / "cache" / "schedules.parquet"
    if not sched.exists():
        pytest.skip("no schedule file")
    K = B.fit_spread_k(pl.read_parquet(sched))
    assert max(abs(K[m] - B.SPREAD_K[m]) for m in range(22)) < 0.05
    assert K[3] > 2.5 and K[7] > 1.5 and K[0] < 0.25             # the key numbers, whatever a new season adds
