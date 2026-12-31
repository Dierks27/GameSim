"""Game tapes (gridsim/watch.py): the three sources, without network and without a season file. The ESPN fixture is one
real finished game (TB at CAR, October 2026) cut down to the fields that are read."""
import copy
import gzip
import json
from pathlib import Path

import numpy as np
import polars as pl
import pytest

from gridsim import engine as E
from gridsim import watch as W

FIXTURE = Path(__file__).parent / "data" / "espn_summary.json"


@pytest.fixture()
def summary():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Every test starts with an empty cache, and none can reach the internet by accident."""
    monkeypatch.setattr(W, "_LIVE", {})
    monkeypatch.setattr(W, "_http_get", lambda url, timeout: pytest.fail(f"network: {url}"))


def check_tape(t, final=None):
    """What the viewer relies on, whatever the source."""
    json.dumps(t, allow_nan=False)
    assert set(t) == {"mode", "live", "final", "title", "sub", "home", "away", "plays"}
    hs = as_ = 0
    ids = [p["id"] for p in t["plays"]]
    assert len(set(ids)) == len(ids)
    for p in t["plays"]:
        assert set(p) == set(W.PLAY_KEYS)
        assert p["kind"] in W.SCRIMMAGE + ("kickoff", "timeout", "period", "end", "note") and p["side"] in (-1, 0, 1)
        assert p["off"] in ("h", "a", None) and p["text"]
        for k in ("x0", "x1", "xc"):
            assert p[k] is None or -9 <= p[k] <= 109
        if p["td"]:
            assert p["x1"] >= 100 if p["td"] == "h" else p["x1"] <= 0
        assert p["hs"] >= hs and p["as"] >= as_
        if (p["hs"], p["as"]) != (hs, as_):
            assert p["td"] or p["safety"] or p["good"]             # points never come from nowhere
        hs, as_ = p["hs"], p["as"]
    if final:
        assert (hs, as_) == final


# ---- the gamebook sentence ------------------------------------------------------------------------------------------
def read(text, off="a", x0=60.0, home="KC", **kw):
    p = W._blank(id="1", off=off, x0=x0, **{k: kw.pop(k) for k in ("td", "safety") if k in kw})
    return W._link([W._read(p, text, home, **kw)])[0]


@pytest.mark.parametrize("text, off, x0, want", [
    ("(Shotgun) T.DeVito pass short left to H.Henry to NE 42 for 10 yards (C.Conner).", "a", 68.0,
     dict(kind="pass", x1=58.0, side=-1, who="DeVito to Henry", text="T.DeVito pass short left to H.Henry to NE 42 for 10 yards.")),
    ("(14:18) (Shotgun) 22-T.Allgeier right guard to KC 41 for 2 yards (94-D.Tomlinson; 45-T.Tuipulotu).", "a", 43.0,
     dict(kind="run", x1=41.0, xc=None, side=1, who="Allgeier", text="T.Allgeier right guard to KC 41 for 2 yards.")),
    ("L.Larison left guard to 50 for 2 yards (C.Jones).", "a", 52.0, dict(kind="run", x1=50.0)),
    ("(Shotgun) T.DeVito sacked at NE 30 for -8 yards (C.Jones).", "a", 62.0, dict(kind="sack", x1=70.0, who="Jones sacks DeVito")),
    ("(Shotgun) J.Burrow pass deep right intended for J.Chase INTERCEPTED by A.Hooker [S.Thomas] at NE 9. A.Hooker ran ob at NE 31 for 22 yards (C.Brown).",
     "h", 44.0, dict(kind="interception", xc=91.0, x1=69.0, turnover=True, who="Hooker picks off Burrow")),
    ("(Shotgun) M.Stafford pass deep right intended for D.Adams INTERCEPTED by T.Hufanga at KC -1. Touchback.", "a", 19.0,
     dict(kind="interception", xc=-1.0, x1=-1.0, turnover=True)),
    ("T.DeVito FUMBLES (Aborted) at NE 34, touched at NE 34, RECOVERED by KC-D.Tranquill at NE 35. D.Tranquill to NE 11 for 24 yards (J.Wilson).",
     "a", 62.0, dict(kind="fumble", xc=66.0, x1=89.0, turnover=True, who="DeVito fumbles, Tranquill recovers")),
    ("J.Cook up the middle to 50 for no gain (N.Landman). FUMBLES (N.Landman), recovered by NE-O.Torrence at 50.", "a", 50.0,
     dict(kind="run", x1=50.0, turnover=False)),
    ("K.Slovis pass deep middle to T.McBride to NE 25 for 21 yards. FUMBLES, RECOVERED by NE-S.Mondon at NE 25. S.Mondon to NE 35 for 10 yards. "
     "FUMBLES, RECOVERED by KC-K.Slovis at NE 39.", "h", 54.0, dict(kind="pass", x1=61.0, turnover=False)),    # lost and won back
    ("M.Araiza punts 57 yards to end zone, Center-J.Winchester, Touchback.", "h", 43.0, dict(kind="punt", xc=103.0, x1=103.0, turnover=False)),
    ("R.Eckley punts 43 yards to KC 28, Center-N.Moore. K.Turpin to KC 33 for 5 yards (J.Higgins).", "a", 71.0, dict(kind="punt", xc=28.0, x1=33.0)),
    ("B.Anger punts 39 yards to KC 11, Center-T.Sieg, fair catch by L.Wester.", "a", 50.0, dict(kind="punt", xc=11.0, x1=11.0)),
    ("R.Dixon punts 36 yards to KC 14, Center-E.Deckers. D.Moore MUFFS catch, RECOVERED by NE-K.Kieft at KC 18.", "a", 50.0,
     dict(kind="punt", xc=14.0, x1=18.0, turnover=True)),
    ("A.Borregales kicks 55 yards from NE 35 to KC 10. E.Johnson to KC 31 for 21 yards (B.Schooler).", "a", 65.0,
     dict(kind="kickoff", xc=10.0, x1=31.0, who="Borregales")),
    ("J.Tucker kicks 65 yards from KC 35 to end zone, Touchback to the NE 35.", "h", 35.0, dict(kind="kickoff", xc=105.0, x1=105.0)),
    ("B.Sauls kicks 65 yards from KC 35 to landing zone to end zone, Touchback to the NE 20.", "h", 35.0, dict(kind="kickoff", xc=105.0, x1=105.0)),
    ("A.Borregales kicks 60 yards from NE 35 to KC 5, out of bounds. PENALTY on NE-A.Borregales, Kickoff Out of Bounds, placed at KC 40.",
     "a", 65.0, dict(kind="kickoff", xc=5.0, x1=5.0)),
    ("C.Ryland kicks onside 7 yards from KC 35 to KC 42, impetus ends at KC 44. RECOVERED by KC-D.Taylor-Demerson.", "h", 35.0,
     dict(kind="kickoff", xc=42.0, x1=42.0, turnover=False)),
    ("A.Borregales 45 yard field goal is GOOD, Center-J.Ashby, Holder-M.Wishnowsky.", "a", 27.0,
     dict(kind="field_goal", good=True, xc=-9.0, text="A.Borregales 45 yard field goal is GOOD.")),
    ("D.Zvada 50 yard field goal is No Good, Wide Right, Center-B.Mann, Holder-J.Stout.", "h", 68.0, dict(kind="field_goal", good=False, x1=109.0, side=1)),
    ("D.Stevens 34 yard field goal is BLOCKED (D.Stills), RECOVERED by KC-D.Taylor-Demerson at KC 14. D.Taylor-Demerson pushed ob at KC 34 for 20 yards.",
     "a", 16.0, dict(kind="field_goal", good=False, xc=16.0, x1=34.0)),
    ("J.Daniels kneels to KC 46 for -1 yards.", "h", 47.0, dict(kind="kneel", x1=46.0)),
    ("(No Huddle) M.Stafford spiked the ball to stop the clock.", "a", 22.0, dict(kind="spike", x1=22.0)),
    ("PENALTY on NE-A.Vera-Tucker, False Start, 5 yards, enforced at KC 14 - No Play.", "a", 14.0, dict(kind="penalty", who="Vera-Tucker", xc=None)),
    ("T.DeVito pass short right to E.Raridon for 4 yards, TOUCHDOWN NULLIFIED by Penalty. PENALTY on NE-R.Doubs, Offensive Pass Interference, "
     "10 yards, enforced at KC 4 - No Play.", "a", 4.0, dict(kind="penalty", who="Doubs")),
    ("(Shotgun) D.Henry left guard for 2 yards, TOUCHDOWN.The Replay Official reviewed the runner broke the plane ruling, and the play was "
     "REVERSED.(Shotgun) D.Henry left guard to KC 1 for 1 yard (J.Barham).", "a", 2.0, dict(kind="run", x1=1.0, text="D.Henry left guard to KC 1 for 1 yard.")),
    ("Something ESPN has never written before.", "a", 60.0, dict(kind="note")),
])
def test_sentences(text, off, x0, want):
    p = read(text, off=off, x0=x0)
    assert {k: p[k] for k in want} == want


def test_catch_point():
    """The catch is where the source says; without numbers it is estimated, never past the end of the gain."""
    s = "T.DeVito pass short left to H.Henry to NE 42 for 10 yards."
    assert read(s, x0=68.0, yac=6)["xc"] == 64.0 and read(s, x0=68.0, air=2)["xc"] == 66.0
    assert 58 <= read(s, x0=68.0)["xc"] <= 68
    assert read(s, x0=68.0, yac=-3)["xc"] == 55.0                  # driven back: the one case past the end
    deep = "P.Mahomes pass deep left to X.Worthy to NE 20 for 40 yards."
    assert 58 <= read(deep, off="h", x0=40.0)["xc"] <= 80
    assert read("P.Mahomes pass incomplete deep left to X.Worthy.", off="h", x0=90.0)["xc"] == 109.0
    td = read("P.Mahomes pass short left to X.Worthy for 6 yards, TOUCHDOWN.", off="h", x0=94.0, td="h", yac=0)
    assert td["xc"] == td["x1"] == 103.0                           # no yards after the catch: caught in the end zone


# ---- source 1: nflverse ---------------------------------------------------------------------------------------------
def pbp(rows, **over):
    base = dict(game_id="2026_01_NE_KC", week=1, season_type="REG", home_team="KC", away_team="NE", posteam=None, qtr=1.0, time="15:00", down=None,
                ydstogo=0.0, yardline_100=None, play_type=None, play_type_nfl=None, sack=0.0, interception=0.0, complete_pass=0.0, air_yards=None,
                yards_after_catch=None, touchdown=0.0, td_team=None, safety=0.0, field_goal_result=None, extra_point_result=None,
                two_point_attempt=0.0, timeout_team=None, total_home_score=0.0, total_away_score=0.0, home_wp=0.5, desc="", game_date="2026-09-10",
                home_score=8, away_score=2, **over)
    out = [{**base, "play_id": float(10 * i + 1), "order_sequence": float(i), **r} for i, r in enumerate(rows)]
    return pl.DataFrame(out, infer_schema_length=None)


GAME = [
    dict(play_type_nfl="GAME_START", desc="GAME"),
    dict(posteam="KC", yardline_100=35.0, play_type="kickoff", play_type_nfl="KICK_OFF",
         desc="2-A.Borregales kicks 60 yards from NE 35 to KC 5. 81-E.Johnson to KC 30 for 25 yards (48-B.Schooler)."),
    dict(posteam="KC", down=1.0, ydstogo=10.0, yardline_100=70.0, play_type="pass", play_type_nfl="PASS", complete_pass=1.0, air_yards=5.0,
         yards_after_catch=7.0, home_wp=0.52, desc="(14:56) 15-P.Mahomes pass short right to 87-T.Kelce to KC 42 for 12 yards (1-C.Davis)."),
    dict(play_type="no_play", play_type_nfl="TIMEOUT", timeout_team="NE", home_wp=0.6, desc="Timeout #1 by NE at 14:20."),
    # the return is in the sentence, the flag only in the next line of scrimmage
    dict(posteam="KC", down=1.0, ydstogo=10.0, yardline_100=58.0, play_type="pass", play_type_nfl="INTERCEPTION", interception=1.0, air_yards=10.0,
         home_wp=0.6, desc="(14:20) 15-P.Mahomes pass short left intended for 87-T.Kelce INTERCEPTED by 2-R.Spillane at NE 48. 2-R.Spillane to KC 40 "
                           "for 12 yards. PENALTY on NE-9-J.Jones, Illegal Block Above the Waist, 10 yards, enforced at KC 40."),
    dict(posteam="NE", down=1.0, ydstogo=10.0, yardline_100=50.0, play_type="run", play_type_nfl="RUSH", home_wp=0.4,
         desc="(13:50) 38-R.Stevenson left end to 50 for no gain (32-N.Bolton)."),
    dict(posteam="NE", down=2.0, ydstogo=10.0, yardline_100=50.0, play_type="punt", play_type_nfl="PUNT",
         desc="(13:10) 7-M.Wishnowsky punts 49 yards to KC 1, Center-47-J.Ashby, downed by NE-20-M.Jones."),
    dict(posteam="KC", down=1.0, ydstogo=10.0, yardline_100=99.0, play_type="run", play_type_nfl="RUSH", safety=1.0, total_away_score=2.0,
         desc="(13:00) 9-K.Walker up the middle tackled in End Zone for -1 yards, SAFETY (44-D.Knight)."),
    dict(play_type_nfl="END_QUARTER", qtr=2.0, time="00:00", total_away_score=2.0, desc="END QUARTER 2"),
    dict(posteam="KC", qtr=3.0, down=3.0, ydstogo=3.0, yardline_100=8.0, play_type="run", play_type_nfl="RUSH", touchdown=1.0, td_team="KC",
         total_home_score=6.0, total_away_score=2.0, desc="(9:00) 9-K.Walker right end for 8 yards, TOUCHDOWN."),
    dict(posteam="KC", qtr=3.0, yardline_100=2.0, play_type="no_play", play_type_nfl="PENALTY", total_home_score=6.0, total_away_score=2.0,
         desc="PENALTY on NE-1-A.Hill, Encroachment, 1 yard, enforced at NE 2 - No Play."),
    dict(posteam="KC", qtr=3.0, yardline_100=1.0, play_type="run", play_type_nfl="PAT2", two_point_attempt=1.0, total_home_score=8.0,
         total_away_score=2.0, desc="TWO-POINT CONVERSION ATTEMPT. 9-K.Walker rushes up the middle. ATTEMPT SUCCEEDS."),
    dict(play_type_nfl="END_GAME", qtr=4.0, time="00:00", total_home_score=8.0, total_away_score=2.0, desc="END GAME"),
]


@pytest.fixture()
def pbp_cfg(cfg, tmp_path):
    other = [dict(r, game_id="2026_02_KC_NE", home_team="NE", away_team="KC", week=2, game_date="2026-09-20") for r in GAME[:2]]
    pl.concat([pbp(GAME), pbp(other)]).write_parquet(tmp_path / "pbp_2026.parquet")
    return cfg.copy_with({"data": {"cache_dir": str(tmp_path)}})


def test_pbp_tape(pbp_cfg):
    t = W.tape_pbp(pbp_cfg, 2026, "2026_01_NE_KC")
    check_tape(t, final=(8, 2))
    assert (t["mode"], t["live"], t["final"], t["title"]) == ("replay", False, True, "Patriots at Chiefs")
    assert t["home"] == {"abbr": "KC", "name": "Chiefs", "city": "Kansas City"} and "8" not in t["sub"]      # no spoiler
    ko, cat, to, int_, run, punt, saf, half, td, flag, end = t["plays"]                                       # start and try are not plays
    assert (ko["off"], ko["x0"], ko["xc"], ko["x1"]) == ("a", 65.0, 5.0, 30.0)
    assert (cat["off"], cat["x0"], cat["xc"], cat["x1"], cat["down"], cat["togo"], cat["wp"]) == ("h", 30.0, 35.0, 42.0, 1, 10, 0.6)
    assert to["kind"] == "timeout" and to["who"] == "NE" and to["x0"] is None
    assert (int_["xc"], int_["x1"], int_["turnover"]) == (52.0, 50.0, True)                                   # 50: after the flag
    assert run["off"] == "a" and punt["x1"] == 1.0
    assert saf["safety"] and saf["x1"] < 0 and (saf["hs"], saf["as"]) == (0, 2)
    assert half["kind"] == "period" and half["text"] == "Halftime"
    assert (td["td"], td["xp"], td["hs"], td["as"], td["x1"]) == ("h", "two", 8, 2, 100.0)
    assert flag["kind"] == "note" and flag["x0"] is None and flag["hs"] == 8
    assert end["kind"] == "end" and end["wp"] == 1.0


def test_pbp_games_and_missing(pbp_cfg, cfg, tmp_path):
    g = W.finished_games(pbp_cfg, 2026)
    assert [x["game_id"] for x in g] == ["2026_02_KC_NE", "2026_01_NE_KC"]
    assert g[1] == {"game_id": "2026_01_NE_KC", "week": 1, "home": "KC", "away": "NE", "home_score": 8, "away_score": 2, "gameday": "2026-09-10"}
    assert W.finished_games(pbp_cfg, 2025) == []
    with pytest.raises(ValueError):
        W.tape_pbp(pbp_cfg, 2025, "2025_01_NE_KC")
    with pytest.raises(ValueError):
        W.tape_pbp(pbp_cfg, 2026, "2026_09_NE_KC")


def test_playoff_rounds():
    assert W._round(16, False, 2026) == "Week 16" and W._round(19, True, 2026) == "Wild card round"
    assert W._round(22, True, 2026) == "Super Bowl" and W._round(18, True, 2020) == "Wild card round"


# ---- source 2: ESPN -------------------------------------------------------------------------------------------------
def test_live_whole_game(summary):
    t, on = W._parse_summary(summary)
    check_tape(t, final=(13, 43))
    assert not on and t["final"] and not t["live"] and (t["home"]["abbr"], t["away"]["abbr"]) == ("CAR", "TB")
    kinds = {p["kind"] for p in t["plays"]}
    assert {"run", "pass", "incomplete", "sack", "interception", "fumble", "punt", "kickoff", "field_goal", "penalty", "timeout", "period", "end"} <= kinds
    assert t["plays"][-1]["wp"] == 0.0 and all(p["wp"] is not None for p in t["plays"])
    # the next snap starts where the last one ended
    for a, b in zip(t["plays"], t["plays"][1:]):
        if a["off"] and a["off"] == b["off"] and a["kind"] not in ("kickoff", "field_goal") and not a["td"] and b["kind"] != "kickoff" and a["q"] == b["q"]:
            assert a["x1"] == b["x0"], (a["text"], b["text"])
    # ESPN's summary sentence for a touchdown, its blocked try, and the two points the other way that ESPN lists as a play
    td = next(p for p in t["plays"] if "Darren Waller" in p["text"])
    assert (td["td"], td["xp"], td["who"], td["hs"], td["as"]) == ("h", "miss", "Young to Waller", 6, 19)
    muff = next(p for p in t["plays"] if "MUFFS" in p["text"] and p["kind"] == "punt")
    assert muff["turnover"] and muff["off"] == "a" and muff["x1"] == 18.0
    fum = next(p for p in t["plays"] if p["kind"] == "fumble" and p["td"])
    assert fum["td"] == "a" and fum["off"] == "h" and fum["turnover"]


def in_progress(js, n):
    """The same game while it was going on: the first n plays, the current drive listed twice as ESPN does."""
    js = copy.deepcopy(js)
    out, left = [], n
    for d in js["drives"]["previous"]:
        if left > 0:
            out.append({**d, "plays": d["plays"][:left]})
            left -= len(d["plays"])
    js["drives"] = {"previous": out, "current": copy.deepcopy(out[-1])}
    last = out[-1]["plays"][-1]
    st = js["header"]["competitions"][0]["status"]
    st.update(period=last["period"]["number"], displayClock=last["clock"]["displayValue"], type={"name": "STATUS_IN_PROGRESS", "state": "in"})
    return js


def test_live_grows_play_by_play(summary):
    """At every moment of the game the tape is valid, says it is live, and earlier plays keep their ids."""
    n = sum(len(d["plays"]) for d in summary["drives"]["previous"])
    before = []
    for k in range(1, n, 9):
        t, on = W._parse_summary(in_progress(summary, k))
        assert on and t["live"] and not t["final"]
        ids = [p["id"] for p in t["plays"]]
        assert len(ids) == len(set(ids)) and ids[:len(before)] == before
        assert not t["plays"] or t["plays"][-1]["wp"] not in (0.0, 1.0)
        before = ids
    assert t["sub"].startswith("Week ") and " · Q4 " in t["sub"]
    js = in_progress(summary, 20)
    js["drives"] = {}                                              # kickoff has not happened yet
    assert W._parse_summary(js)[0]["plays"] == []


def test_live_malformed_plays(summary):
    """A play ESPN garbles costs that play, never the game."""
    plays = [p for d in summary["drives"]["previous"] for p in d["plays"]]
    whole = len(W._parse_summary(copy.deepcopy(summary))[0]["plays"])
    plays[5]["start"] = "?"
    plays[6]["clock"] = None
    plays[7]["type"] = None
    plays[8].update(text=None, start=None, end=None)
    plays[9]["period"] = {"number": "x"}
    plays[10].update(homeScore="abc", yardsAfterCatch="?")
    plays[11]["text"] = {"a": 1}
    del plays[12]["sequenceNumber"]
    summary["drives"]["previous"][3]["plays"].insert(0, "garbage")
    summary["winprobability"].insert(0, {})
    t, _ = W._parse_summary(summary)
    check_tape_loose = [p for p in t["plays"] if p["kind"] == "note"]
    assert len(t["plays"]) >= whole - 2 and check_tape_loose
    json.dumps(t, allow_nan=False)
    assert (t["plays"][-1]["hs"], t["plays"][-1]["as"]) == (13, 43) or t["plays"][-1]["kind"] != "end"


def test_score_dips_are_mended():
    rs = [{"homeScore": h, "awayScore": 0} for h in (0, 7, 0, 7, 14, 7, 7)]
    W._mend_scores(rs)
    assert [r["homeScore"] for r in rs] == [0, 7, 7, 7, 14, 7, 7]  # 0 was a glitch, 14 -> 7 a touchdown taken back


def test_spot_prefers_the_reliable_field(summary):
    """yardsToEndzone is mirrored on home punts in ESPN's data; the yard line is not."""
    t, _ = W._parse_summary(summary)
    raw = {p["id"]: p for d in summary["drives"]["previous"] for p in d["plays"]}
    punts = [p for p in t["plays"] if p["kind"] == "punt" and p["off"] == "h"]
    assert punts and all(p["x0"] == raw[p["id"]]["start"]["yardLine"] for p in punts)


def board(state="in", clock="4:12", name="STATUS_IN_PROGRESS"):
    team = lambda i, side, ab, sc: {"id": i, "homeAway": side, "score": sc, "team": {"id": i, "abbreviation": ab}}  # noqa: E731
    return {"events": [
        {"id": "401", "date": "2026-12-24T18:00Z", "competitions": [{
            "competitors": [team("28", "home", "WSH", "10"), team("14", "away", "LAR", "7")],
            "status": {"period": 3, "displayClock": clock, "type": {"name": name, "state": state, "shortDetail": "Final"}},
            "situation": {"possession": "14", "downDistanceText": "2nd & 7 at WSH 35"}}]},
        {"id": "402", "competitions": [{"competitors": []}]}]}


def test_scoreboard(monkeypatch):
    monkeypatch.setattr(W, "_http_get", lambda url, timeout: json.dumps(board()).encode())
    assert W.scoreboard(now=0) == [{"espn_id": "401", "home": "WAS", "away": "LA", "state": "in", "detail": "Q3 4:12", "home_score": 10,
                                    "away_score": 7, "kickoff_utc": "2026-12-24T18:00Z", "down_distance": "2nd & 7 at WAS 35", "possession": "LA",
                                    "timeouts": [None, None]}]
    js = board()
    js["events"][0]["competitions"][0]["situation"].update(homeTimeouts=2, awayTimeouts=0)
    monkeypatch.setattr(W, "_http_get", lambda url, timeout: json.dumps(js).encode())
    assert W.scoreboard(now=100)[0]["timeouts"] == [2, 0]
    assert W._detail({"period": 2, "displayClock": "0:00", "type": {"name": "STATUS_HALFTIME", "state": "in"}}) == "Halftime"
    assert W._detail({"period": 1, "displayClock": "0:00", "type": {"name": "STATUS_END_PERIOD", "state": "in"}}) == "End Q1"
    assert W._detail({"period": 5, "displayClock": "6:20", "type": {"state": "in"}}) == "OT 6:20"


def test_a_postponed_game_is_not_a_tie(monkeypatch):
    def state(name, completed, state="post"):
        js = board(state=state)
        typ = js["events"][0]["competitions"][0]["status"]["type"]
        typ.update(name=name, completed=completed)
        return W._parse_board(js)[0][0]["state"]
    assert [state("STATUS_FINAL", True), state("STATUS_POSTPONED", False), state("STATUS_CANCELED", False)] == ["post", "off", "off"]
    assert state("STATUS_END_OF_GAME", False) == "in" and state("STATUS_IN_PROGRESS", False, "in") == "in"


def test_a_page_never_waits_for_a_feed_that_hangs(monkeypatch):
    import threading
    import time
    gate, calls = threading.Event(), []
    monkeypatch.setattr(W, "_SOON", {"job": None, "last": None})

    def slow():
        calls.append(1)
        gate.wait(20)
        return [{"espn_id": "1"}]
    monkeypatch.setattr(W, "scoreboard", slow)
    t = time.monotonic()
    for _ in range(4):
        with pytest.raises(W.LiveUnavailable):
            W.scoreboard_soon(patience=.3)
    assert time.monotonic() - t < 2 and len(calls) == 1             # only the first one waits, and nobody asks twice
    gate.set()
    W._SOON["job"]["thread"].join(5)
    assert W.scoreboard_soon() == [{"espn_id": "1"}]
    gate.clear()                                                    # it hangs again: the last answer has to do
    assert W.scoreboard_soon(patience=.2) == [{"espn_id": "1"}]
    gate.set()
    W._SOON["job"]["thread"].join(5)


def test_asks_the_network_rarely(monkeypatch):
    calls, answer = [], {"js": board()}

    def get(url, timeout):
        calls.append(url)
        if answer["js"] is None:
            raise OSError("no internet")
        return json.dumps(answer["js"]).encode()
    monkeypatch.setattr(W, "_http_get", get)
    for t in (0, 1, 7.9):
        W.scoreboard(now=t)[0]["home_score"] = 99                  # (a caller's edits do not reach the cache)
    assert len(calls) == 1 and W.scoreboard(now=7)[0]["home_score"] == 10
    answer["js"] = board(state="post")
    assert W.scoreboard(now=8.1)[0]["state"] == "post" and len(calls) == 2
    W.scoreboard(now=60)
    assert len(calls) == 2                                         # nothing on: once a minute
    answer["js"] = None
    assert W.scoreboard(now=70)[0]["state"] == "post" and len(calls) == 3       # the last good answer
    W.scoreboard(now=75)
    assert len(calls) == 3                                         # and no hammering while it is down
    answer["js"] = {"unexpected": 1}
    assert W.scoreboard(now=80)[0]["state"] == "post" and len(calls) == 4


def test_unavailable(monkeypatch):
    def down(url, timeout):
        raise OSError("getaddrinfo failed")
    monkeypatch.setattr(W, "_http_get", down)
    with pytest.raises(W.LiveUnavailable, match="internet connection"):
        W.live_tape("401873018", now=0)
    monkeypatch.setattr(W, "_http_get", lambda url, timeout: pytest.fail("asked again too soon"))
    with pytest.raises(W.LiveUnavailable):
        W.live_tape("401873018", now=1)
    with pytest.raises(W.LiveUnavailable):
        W.live_tape("../secrets", now=0)                           # never part of an address


def test_live_tape_end_to_end(monkeypatch, summary):
    seen = []
    monkeypatch.setattr(W, "_http_get", lambda url, timeout: seen.append(url) or json.dumps(summary).encode())
    check_tape(W.live_tape(401873018, now=0), final=(13, 43))
    assert seen == ["https://site.api.espn.com/apis/site/v2/sports/football/nfl/summary?event=401873018"]


def test_http_get(monkeypatch):
    monkeypatch.undo()

    class Answer:
        headers = {"Content-Encoding": "gzip"}

        def read(self):
            return gzip.compress(b'{"a": 1}')

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    got = []
    monkeypatch.setattr(W.urllib.request, "urlopen", lambda req, timeout: got.append((req, timeout)) or Answer())
    assert W._http_get("https://site.api.espn.com/x", 3) == b'{"a": 1}'
    assert got[0][0].get_method() == "GET" and got[0][0].get_header("User-agent") == "GridSim" and got[0][1] == 3


# ---- source 3: the engine -------------------------------------------------------------------------------------------
@pytest.mark.parametrize("home, away, playoff", [("PHI", "HOU", False), ("KC", "BUF", True)])
def test_recording_does_not_change_the_game(cfg, model_2025, home, away, playoff):
    """Same seed, same game: score, box score and player lines equal the plain engine's."""
    from gridsim.players import build_player_model
    pm = build_player_model(cfg, model_2025, 2025, None, home, away, None)
    for seed in range(8):
        pm.games = []
        plain = E.simulate(model_2025, home, away, 1, seed, players=pm, playoff=playoff)
        lines = copy.deepcopy(pm.games[-1])
        plays, g = W.record_game(model_2025, home, away, seed, players=pm, playoff=playoff)
        assert np.array_equal(np.array(g.stats), plain.stats[0]) and pm.cur == lines
        end = plays[-1]
        assert end["kind"] == "end" and (end["hs"], end["as"]) == (plain.col("pts", 0)[0], plain.col("pts", 1)[0])
        assert end["wp"] == (1.0 if end["hs"] > end["as"] else 0.0 if end["hs"] < end["as"] else 0.5)
        check_tape(W._tape("sim", home, away, "", plays), final=tuple(g.score))
        for a, b in zip(plays, plays[1:]):
            if a["off"] and a["off"] == b["off"] and a["kind"] not in ("kickoff", "field_goal") and not a["td"] and b["kind"] != "kickoff" and a["q"] == b["q"]:
                assert a["x1"] == b["x0"], (a["text"], b["text"])
        n = {k: sum(p["kind"] == k for p in plays) for k in ("punt", "field_goal", "kneel", "spike")}
        box = np.array(g.stats).sum(axis=0)
        assert (n["punt"], n["field_goal"], n["kneel"], n["spike"]) == tuple(box[E.S[k]] for k in ("punts", "fga", "kneels", "spikes"))


def test_recording_without_players(model_2025):
    plays, _ = W.record_game(model_2025, "MIN", "GB", 3)
    assert {"run", "pass", "kickoff"} <= {p["kind"] for p in plays}
    assert W.record_game(model_2025, "MIN", "GB", 3)[0] == plays and W.record_game(model_2025, "MIN", "GB", 4)[0] != plays


def test_simulate_tape(cfg, model_2025, monkeypatch):
    monkeypatch.setattr(W, "sim_setup", lambda *a, **k: (model_2025, {"playoff": False}, {"week": 16, "spread_line": 3.0}))
    monkeypatch.setattr("gridsim.api.cached_summary", lambda *a, **k: None)
    t = W.simulate_tape(cfg, 2025, 16, "phi", "hou", seed=7)
    check_tape(t)
    assert t["mode"] == "sim" and t["final"] and not t["live"] and t["sub"] == "Week 16 · simulated game 7"
    assert t == W.simulate_tape(cfg, 2025, 16, "PHI", "HOU", seed=7)
    assert W.simulate_tape(cfg, 2025, 16, "PHI", "HOU")["sub"].startswith("Week 16 · simulated game ")


def test_win_chance_is_sane():
    f = W._sim_wp
    assert f(0, 3600, 0.7, None, 50) == pytest.approx(0.7, abs=0.02)
    assert f(7, 1800, 0.5, None, 50) < f(7, 300, 0.5, None, 50) < f(7, 5, 0.5, None, 50)
    assert f(-3, 600, 0.5, 0, 10) > f(-3, 600, 0.5, 1, 10)
    assert f(0, 0, 0.9, None, 50) == 0.5


def test_names():
    for full, last in (("C.J. Stroud", "Stroud"), ("A.St. Brown", "St. Brown"), ("Ma.Wilson", "Wilson"), ("Demetrius Knight Jr.", "Knight"),
                       ("J.Croskey-Merritt", "Croskey-Merritt"), ("Kenneth Walker III", "Walker"), (None, "")):
        assert W._last(full) == last


# ---- what the field shows besides the plays ------------------------------------------------------------------------------

def test_jersey_numbers_come_from_the_rosters(tmp_path, monkeypatch):
    from gridsim.config import load_config
    cfg = load_config()
    cfg.raw["data"]["cache_dir"] = str(tmp_path)
    assert W.numbers(cfg, 2026, "PHI", "HOU") == {}                             # no file: the field makes numbers up
    row = lambda name, no, pos, week=3, status="ACT", team="PHI": {"team": team, "week": week, "position": pos, "depth_chart_position": pos,  # noqa: E731
                                                                     "jersey_number": no, "full_name": name, "status": status}
    pl.DataFrame([row("Al Smith", 90, "DT"), row("Bo Smith", 11, "WR"), row("Cy Jones Jr.", 7, "QB"), row("Cy Jones Jr.", 12, "QB", week=1),
                  row("Di Old", 44, "LB", status="RES"), row("Ed Tackle", 71, "T"), row("Fy None", None, "K")]).write_parquet(tmp_path / "rosters_weekly_2026.parquet")
    n = W.numbers(cfg, 2026, "PHI", "HOU")
    assert set(n) == {"h"} and n["h"]["names"] == {"Smith": 11, "Jones": 7, "Old": 44, "Tackle": 71}
    assert n["h"]["pos"] == {"QB": [7], "WR": [11], "DL": [90], "OL": [71]}
    assert W.numbers(cfg, 2026, "PHI", "HOU", week=1)["h"]["names"] == {"Jones": 12}
    pl.DataFrame({"x": [1]}).write_parquet(tmp_path / "rosters_weekly_2025.parquet")
    assert W.numbers(cfg, 2025, "PHI", "HOU") == {}


def test_the_sky_follows_the_kickoff():
    import datetime as dt
    at = lambda h, m=0: dt.datetime(2026, 12, 27, h, m, tzinfo=dt.timezone.utc)  # noqa: E731
    assert [W.sky(at(18)), W.sky(at(21, 25)), W.sky(at(1, 15)), W.sky(at(14, 30)), W.sky(None)] == ["Day", "Sunset", "Night", "Day", "Night"]


def test_timeouts_are_counted_from_the_gamebook():
    t = W._Timeouts("KC", "NYG")
    assert t.after(1, "P.Mahomes pass short left.") == [3, 3]
    assert t.after(2, "Timeout #1 by KC at 00:55.") == [2, 3] and t.after(2, "Timeout #1 by KC at 00:55.") == [2, 3]     # (told twice, taken once)
    assert t.after(2, "D.Jones pass. New York Giants challenged the pass completion ruling, and the play was Upheld. The ruling on the "
                      "field stands. (Timeout #1.)") == [2, 2]
    assert t.after(2, "Kansas City challenged the fumble ruling, and the play was REVERSED. A.Gray to KC 40.") == [2, 2]      # a challenge that was won is free
    assert t.after(2, "Timeout #2 by NYG at 00:30.") == [2, 1] and t.after(2, "Timeout #2 by NYG at 00:21.") == [2, 0]         # (one number for two of them)
    assert t.after(2, "Timeout #3 by NYG at 00:12.") == [2, 0]                                                                 # one was missed: the number counts
    assert t.after(3, "Kickoff.") == [3, 3] and t.after(4, "Timeout #4 by NYG at 00:03.") == [3, 0]
    assert t.after(5, "Kickoff.") == [2, 2] and t.after(5, "Timeout #2 by KC at 01:00.") == [0, 2]
    p = W._Timeouts("KC", "BUF", playoff=True)
    assert p.after(5, "") == [3, 3] and p.after(5, "Timeout #1 by BUF at 1:00.") == [3, 2] and p.after(6, "") == [3, 2] and p.after(7, "") == [3, 3]
    ny = W._Timeouts("NYJ", "NYG")
    assert ny.after(1, "New York Jets challenged the spot, and the play was Upheld. (Timeout #1 at 03:24.)") == [2, 3]


def test_every_play_of_a_tape_says_how_many_timeouts_are_left(summary, model_2025):
    live, _ = W._parse_summary(summary)
    sim, _ = W.record_game(model_2025, "KC", "BUF", 11)
    for plays, home in ((live["plays"], live["home"]["abbr"]), (sim, "KC")):
        assert all(len(p["to"]) == 2 and all(0 <= n <= 3 for n in p["to"]) for p in plays)
        for a, b in zip(plays, plays[1:]):
            half = lambda q: 1 if q <= 2 else 2 if q <= 4 else 3  # noqa: E731
            if half(a["q"]) == half(b["q"]):
                assert b["to"][0] <= a["to"][0] and b["to"][1] <= a["to"][1]
            elif b["q"] == 3:
                assert b["to"] == [3, 3]
            if b["kind"] == "timeout" and b["who"] and half(a["q"]) == half(b["q"]):
                i = 0 if b["who"] == home else 1
                assert b["to"][i] == max(0, a["to"][i] - 1) or b["to"][i] < a["to"][i]
    assert any(p["kind"] == "timeout" and p["who"] for p in live["plays"])
