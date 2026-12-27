"""The Watch page and the 3D field: what the page sends to the field, and that every play of a tape can be shown."""
from __future__ import annotations

import datetime as dt
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from gridsim import pickem as pk
from gridsim import watch
from gridsim.config import load_config

ROOT = Path(__file__).resolve().parent.parent
APP, FIELD = ROOT / "app", ROOT / "app" / "field3d"
UTC = dt.timezone.utc


def play(i, kind="run", off="h", x0=30.0, x1=35.0, **kw):
    return {"id": f"p{i}", "q": 1, "clock": "9:00", "off": off, "kind": kind, "x0": x0, "x1": x1, "xc": None, "side": 0, "down": 1,
            "togo": 10, "good": None, "td": None, "safety": False, "turnover": False, "xp": None, "who": None, "text": "A play.",
            "hs": 0, "as": 0, "wp": .5, **kw}


def tape(**kw):
    return {"mode": "live", "live": True, "final": False, "title": "Texans at Eagles", "sub": "",
            "home": {"abbr": "PHI", "name": "Eagles", "city": "Philadelphia"}, "away": {"abbr": "HOU", "name": "Texans", "city": "Houston"},
            "plays": [play(0), play(1)], **kw}


# ---- the field --------------------------------------------------------------------------------------------------------

def test_the_field_needs_nothing_from_the_internet():
    html = (FIELD / "index.html").read_text(encoding="utf-8")
    refs = re.findall(r'(?:src|href)="([^"]+)"', html)
    assert refs and all((FIELD / r).is_file() for r in refs)
    for f in ("index.html", "field.css", "plays.js", "field.js"):
        assert not re.search(r"https?://|import\(|fetch\(", (FIELD / f).read_text(encoding="utf-8")), f
    assert "MIT" in (FIELD / "three.min.js").read_text(encoding="utf-8")[:200] and (FIELD / "LICENSE-three.txt").is_file()


# one of everything, both ways, with the odd cases: yard lines at the edges, nothing known, returns, tries
def everything():
    out, n = [], 0
    for off, X in (("h", lambda x: x), ("a", lambda x: 100 - x)):
        me, you = off, "a" if off == "h" else "h"
        for kind, kw in (
                ("kickoff", dict(x0=35, x1=70, xc=98, text="Kicked, returned")), ("kickoff", dict(x0=35, x1=65, xc=103, text="Kick, touchback")),
                ("kickoff", dict(x0=35, x1=60, xc=95, text="Kick out of bounds")), ("kickoff", dict(x0=35, x1=47, xc=47, text="onside kick", turnover=False)),
                ("kickoff", dict(x0=35, x1=0, xc=99, td=you, xp="good", as_=7)), ("run", dict(x0=1, x1=0, safety=True)), ("run", dict(x0=99, x1=100, td=me, xp="two")),
                ("run", dict(x0=20, x1=100, td=me, xp="miss")), ("run", dict(x0=50, x1=44)), ("run", dict(x0=50, x1=50)), ("kneel", dict(x0=50, x1=49)),
                ("pass", dict(x0=50, x1=80, xc=70)), ("pass", dict(x0=50, x1=47, xc=46)), ("pass", dict(x0=90, x1=100, xc=105, td=me, xp="two_miss")),
                ("pass", dict(x0=2, x1=100, xc=40, td=me, xp=None)), ("pass", dict(x0=50, x1=58)), ("incomplete", dict(x0=50, x1=50, xc=95)), ("incomplete", dict(x0=50, x1=50)),
                ("spike", dict(x0=50, x1=50)), ("sack", dict(x0=50, x1=41)), ("sack", dict(x0=3, x1=0, safety=True)),
                ("interception", dict(x0=50, x1=60, xc=75, turnover=True)), ("interception", dict(x0=50, x1=0, xc=70, td=you, xp="good", turnover=True)),
                ("interception", dict(x0=50, x1=80, xc=104, turnover=True)), ("fumble", dict(x0=50, x1=45, turnover=True)), ("fumble", dict(x0=50, x1=0, turnover=True, td=you, xp="good")),
                ("fumble", dict(x0=50, x1=62, xc=55, turnover=False)), ("fumble", dict(x0=5, x1=0, turnover=False)),
                ("punt", dict(x0=30, x1=75, xc=80)), ("punt", dict(x0=30, x1=80, xc=104, text="Punt, Touchback")), ("punt", dict(x0=30, x1=70, xc=70, text="fair catch")),
                ("punt", dict(x0=30, x1=20, xc=24, text="Punt is BLOCKED", turnover=True)), ("punt", dict(x0=30, x1=0, xc=80, td=you, xp="good")), ("punt", dict(x0=30, x1=66)),
                ("field_goal", dict(x0=70, x1=70, good=True)), ("field_goal", dict(x0=99, x1=99, good=False)), ("field_goal", dict(x0=50, x1=0, good=False, text="BLOCKED", turnover=True, td=you, xp="good")),
                ("field_goal", dict(x0=45, x1=45, good=False, text="No Good, Short")), ("punt", dict(x0=30, x1=68, xc=80, text="B.Rook MUFFS catch, RECOVERED by PHI-A.Man at HOU 32.", turnover=True)),
                ("kickoff", dict(x0=35, x1=74, xc=97, text="Returned. FUMBLES, RECOVERED by PHI-E.Hicks at HOU 26.", turnover=True)),
                ("fumble", dict(x0=50, x1=69, xc=66, turnover=True, who="Smith fumbles, Jones recovers", text="Smith left for 16. FUMBLES")),
                ("fumble", dict(x0=50, x1=44, xc=44, turnover=True, who="Smith fumbles, Jones recovers", text="Smith FUMBLES (Aborted)")), ("penalty", dict(x0=50, x1=60)), ("timeout", dict(x0=50, x1=50)),
                ("period", dict(x0=None, x1=None, off=None)), ("note", dict(x0=None, x1=None)), ("end", dict(x0=None, x1=None))):
            kw = {k: v for k, v in kw.items() if k != "as_"}
            for k in ("x0", "x1", "xc"):
                if kw.get(k) is not None:
                    kw[k] = X(kw[k])
            for side in (-1, 0, 1):
                out.append(play(n := n + 1, kind, **{"off": off, "side": side, **kw}))
    return out


@pytest.mark.skipif(not shutil.which("node"), reason="node is not on this PC")
def test_every_kind_of_play_can_be_shown(tmp_path):
    f = tmp_path / "tape.json"
    f.write_text(json.dumps(tape(plays=everything())), encoding="utf-8")
    r = subprocess.run(["node", str(ROOT / "tests" / "field3d_check.js"), str(f)], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr[-1500:]
    out = json.loads(r.stdout)
    assert out["scenes"] > 200 and out["bad"] == []
    assert out["inside"] < .2 and out["crowded"] < 3 and out["fastest"] < 45, out         # nobody stands in anybody, nobody teleports


@pytest.mark.skipif(not shutil.which("node"), reason="node is not on this PC")
def test_who_ends_up_with_a_loose_ball():
    js = """const P = require(process.argv[1]), ab = {h: "DAL", a: "PHI"}, base = {q: 1, off: "h", x0: 30, x1: 21, xc: 24, side: 0, hs: 0, as: 0};
    const f = p => { const s = P.scenes([{id: "x", ...base, ...p}], ab)[0], sc = P.build(s.play, null); return [s.play.rec, sc.carrier.team, sc.events.some(e => e.e === "td"), sc.actors.h.concat(sc.actors.a).map(a => a.name).filter(Boolean).join(",")]; };
    console.log(JSON.stringify([
      f({kind: "punt", x1: 0, td: "a", who: "Anger", text: "B.Anger punt is BLOCKED by T.Robinson, RECOVERED by PHI-K.Moore at DAL 3. K.Moore for 3 yards, TOUCHDOWN."}),
      f({kind: "punt", x1: 72, xc: 75, turnover: true, who: "Anger", text: "T.Johnson MUFFS catch, RECOVERED by DAL-L.Styles at PHI 28."}),
      f({kind: "punt", x1: 65, xc: 75, who: "Anger", text: "S.Moore MUFFS catch, and recovers at PHI 35."}),
      f({kind: "kickoff", x0: 35, x1: 45, xc: 45, who: "Aubrey", text: "kicks onside 10 yards"}),
      f({kind: "fumble", x1: 40, xc: 38, turnover: true, who: "Smith fumbles, Jones recovers", text: "D.Smith left end for 8 yards. FUMBLES, RECOVERED by PHI-J.Jones at DAL 40."})]));"""
    r = subprocess.run(["node", "-e", js, str(FIELD / "plays.js")], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr[-1500:]
    out = json.loads(r.stdout)
    assert [x[:3] for x in out] == [["a", "a", True], ["h", "h", False], ["a", "a", False], ["a", "a", False], ["a", "a", False]]
    assert out[4][3].split(",") == ["Smith", "Jones"]                    # (names, not the sentence that tells what will happen)


@pytest.mark.skipif(not shutil.which("node"), reason="node is not on this PC")
def test_what_the_user_saw_go_wrong_in_real_games():
    """An 'Illegal Block' penalty is no blocked punt; out of bounds is no tackle; a timeout moves nobody; the ball does not
    jump; a punt returner is tackled by somebody."""
    js = """const P = require(process.argv[1]), ab = {h: "MIN", a: "WAS"}, b = {q: 4, off: "h", xc: null, side: 0, hs: 0, as: 0, down: 1, togo: 10};
    const S = P.scenes([
      {id: "1", ...b, kind: "punt", x0: 21, xc: 84, x1: 87, text: "B.Thorson punts 63 yards to WAS 16. N.DeGennaro to WAS 23 for 7 yards. PENALTY on WAS-J.Bradley, Illegal Block Above the Waist, 10 yards, enforced at WAS 23."},
      {id: "2", ...b, kind: "pass", x0: 29, xc: 44, x1: 44, side: 1, text: "K.Cousins pass short right to C.White pushed ob at MIN 44 for 15 yards."},
      {id: "3", ...b, kind: "run", x0: 44, x1: 49, side: -1, text: "J.Mason left end ran ob at MIN 49 for 5 yards."},
      {id: "4", ...b, off: null, kind: "timeout", x0: null, x1: null, text: "Two-minute warning"},
      {id: "5", ...b, kind: "run", x0: 49, x1: 52, text: "J.Mason up the middle to WAS 48 for 3 yards."}], ab);
    let prev = null, last = null; const out = [];
    for (const s of S) { const sc = P.build(s.play, prev), ev = sc.events.map(e => e.e), a = P.ballAt(sc, 0), T = sc.events.find(e => e.e === "tackle" || e.e === "out");
      let near = null; if (T && sc.carrier) { const w = T.e === "out" ? T.t : T.t + .2, q = sc.carrier.at(w); near = Math.min(...sc.actors[sc.carrier.team === "h" ? "a" : "h"].map(m => Math.hypot(m.at(w).x - q.x, m.at(w).z - q.z))); }
      const e = P.ballAt(sc, sc.over); out.push({ev, near, z: Math.abs(e.z) > P.W, jump: last && !sc.cut ? Math.hypot(a.x - last.x, a.z - last.z) : 0, cut: sc.cut}); prev = P.leftAt(sc, sc.dur); last = P.ballAt(sc, sc.dur); }
    console.log(JSON.stringify(out));"""
    r = subprocess.run(["node", "-e", js, str(FIELD / "plays.js")], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr[-1500:]
    punt, pushed, ran, stop, after = json.loads(r.stdout)
    assert "loose" not in punt["ev"] and "tackle" in punt["ev"] and punt["near"] < 2.2
    assert "out" in pushed["ev"] and "tackle" not in pushed["ev"] and pushed["z"] and pushed["near"] < 2.4
    assert "out" in ran["ev"] and "tackle" not in ran["ev"] and ran["z"]
    assert not stop["cut"] and not after["cut"] and max(x["jump"] for x in (pushed, ran, stop, after)) < .5


@pytest.mark.skipif(not shutil.which("node"), reason="node is not on this PC")
def test_nobody_changes_into_somebody_else_during_a_timeout():
    """After a play by the visitors a timeout keeps the same men; a quarterback who runs has the ball himself."""
    js = """const P = require(process.argv[1]), ab = {h: "PHI", a: "HOU"}, nums = {a: {names: {Stroud: 7, Marks: 27}, pos: {QB: [7]}}}, b = {q: 1, off: "a", xc: null, side: 1, hs: 0, as: 0, down: 1, togo: 10, td: null};
    const S = P.scenes([
      {id: "1", ...b, kind: "run", x0: 60, x1: 55, who: "Marks", text: "W.Marks right end to PHI 45 for 5 yards."},
      {id: "2", ...b, off: null, kind: "timeout", x0: null, x1: null, text: "Timeout, Texans"},
      {id: "3", ...b, kind: "run", x0: 55, x1: 48, who: "Stroud", text: "C.Stroud scrambles right end to PHI 48 for 7 yards."},
      {id: "4", ...b, kind: "run", x0: 48, x1: 47, who: "Stroud", text: "C.Stroud up the middle to PHI 47 for 1 yard."}], ab, nums);
    let prev = null; const out = [];
    for (const s of S) { const sc = P.build(s.play, prev); sc.actors.a.forEach((a, i) => { a.no = a.no == null ? i : a.no; });
      out.push({off: sc.off, roles: sc.actors.a.map(a => a.role).join(), nos: sc.actors.a.map(a => a.no).join(), carrier: sc.carrier && [sc.carrier.role, sc.carrier.name]}); prev = P.leftAt(sc, sc.dur); }
    console.log(JSON.stringify(out));"""
    r = subprocess.run(["node", "-e", js, str(FIELD / "plays.js")], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr[-1500:]
    run, stop, scramble, sneak = json.loads(r.stdout)
    assert run["off"] == stop["off"] == "a" and (run["roles"], run["nos"]) == (stop["roles"], stop["nos"]) and run["carrier"] == ["RB", "Marks"]
    assert scramble["carrier"] == sneak["carrier"] == ["QB", "Stroud"]


# ---- the page ---------------------------------------------------------------------------------------------------------

@pytest.fixture
def page(tmp_path, monkeypatch):
    import streamlit as st
    import streamlit.delta_generator as dg
    from streamlit.testing.v1 import AppTest

    from gridsim import api
    monkeypatch.setenv("GRIDSIM_DATA", str(tmp_path / "GridSim Data"))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.syspath_prepend(str(APP))
    sys.modules.pop("common", None)
    st.cache_data.clear()
    dg._use_warning_has_been_displayed = True
    monkeypatch.setattr(st, "page_link", lambda *a, **k: None)
    g = {"game_id": "2026_16_HOU_PHI", "season": 2026, "week": 16, "home_team": "PHI", "away_team": "HOU", "gameday": "2030-12-24",
         "gametime": "20:15", "home_score": None, "away_score": None}
    monkeypatch.setattr(api, "week_slate", lambda c, s=None, w=None: (2026, 16, [g]))
    monkeypatch.setattr(watch, "_http_get", lambda *a, **k: pytest.fail("a test used the network"))
    import common
    sent = []
    monkeypatch.setattr(common, "_field_component", lambda: lambda **kw: sent.append(kw))
    at = AppTest.from_file(str(APP / "pages" / "watch.py"), default_timeout=60)
    at.session_state["_via_app"] = True
    at.session_state["set_season"] = 2026
    at.sent, at.game = sent, g
    yield at
    st.cache_data.clear()
    sys.modules.pop("common", None)


def _live(monkeypatch, state="in", **kw):
    games = [{"espn_id": "9", "home": "CHI", "away": "GB", "state": "pre", "detail": "", "home_score": 0, "away_score": 0, "kickoff_utc": "2030-12-25T18:00:00+00:00"},
             {"espn_id": "7", "home": "PHI", "away": "HOU", "state": state, "detail": "Q3 4:12", "home_score": 7, "away_score": 3, "kickoff_utc": "2030-12-25T01:15:00+00:00"}]
    monkeypatch.setattr(watch, "scoreboard", lambda *a, **k: games)
    monkeypatch.setattr(watch, "live_tape", lambda i: tape(**kw))


def test_a_live_game_goes_to_the_field_with_your_pick_beside_it(page, monkeypatch):
    _live(monkeypatch)
    cfg = load_config()
    me = pk.add_player(cfg, "Jeff")["id"]
    now = dt.datetime.now(UTC)
    pk.pick(cfg, me, page.game, "HOU", {"mkt": .75, "sim": .7}, now)
    pk.set_double(cfg, me, page.game, [page.game], now)
    at = page.run()
    assert not at.exception, [x.value for x in at.exception]
    assert at.selectbox[0].value == "7" and "🔴 Texans at Eagles · on now" in at.selectbox[0].options
    t = at.sent[-1]["tape"]
    assert t["key"] == "live-7" and t["live"] and len(t["plays"]) == 2 and t["sky"] == "Night" and t["numbers"] == {}
    assert t["home"]["color"] != t["away"]["color"] and t["home"]["name"] == "Eagles"
    assert "Jeff has the **Texans** for **80** 💥" in at.markdown[-1].value


def test_when_the_feed_is_down_the_page_says_so(page, monkeypatch):
    def down(*a, **k):
        raise watch.LiveUnavailable("The live feed did not answer.")
    monkeypatch.setattr(watch, "scoreboard", down)
    at = page.run()
    assert not at.exception and "The live feed did not answer. This page keeps trying by itself. Replays and simulated games still work." in at.warning[0].value and not at.sent


@pytest.mark.parametrize("board,on", [("pre", True), ("in", False)])
def test_the_two_feeds_may_disagree_without_the_page_going_round_in_circles(page, monkeypatch, board, on):
    _live(monkeypatch, state=board, live=on, final=not on)
    page.session_state["p_w_live"] = "7"
    at = page.run()
    assert not at.exception and len(at.sent) <= 2 and at.session_state["w_pace"]["7"] == ("on" if on else "over")
    assert any("public feed" in c.value for c in at.caption)                     # (the page is drawn to its end)


def test_a_pick_from_another_meeting_is_not_shown(page, monkeypatch):
    _live(monkeypatch)
    cfg = load_config()
    me = pk.add_player(cfg, "Jeff")["id"]
    old = {**page.game, "game_id": "2026_03_HOU_PHI", "week": 3, "gameday": "2030-09-20"}
    pk.pick(cfg, me, old, "PHI", {"mkt": .75, "sim": .7}, dt.datetime.now(UTC))
    at = page.run()
    assert not at.exception and not any("Jeff" in m.value for m in at.markdown)


def test_a_simulated_game_is_a_new_one_every_time(page, monkeypatch):
    _live(monkeypatch)
    seeds = []
    monkeypatch.setattr(watch, "simulate_tape", lambda c, s, w, h, a, seed=None, game=None: seeds.append((h, a, seed)) or tape(mode="sim", live=False))
    page.session_state["p_w_mode"] = "Simulate a game"
    at = page.run()
    assert not at.exception and not at.sent and "Press **Play it**" in at.info[0].value
    for n in (1, 2):
        next(b for b in at.button if b.label == "Play it").click().run()
        assert not at.exception, [x.value for x in at.exception]
        assert len(seeds) == n and seeds[-1][:2] == ("PHI", "HOU")
    at.run()                                                                     # just looking again does not play it again
    assert len(seeds) == 2 and seeds[0] != seeds[1] and len({s["tape"]["key"] for s in at.sent}) == 2


def test_a_replay_does_not_give_the_score_away(page, monkeypatch):
    _live(monkeypatch)
    monkeypatch.setattr(watch, "finished_games", lambda c, s: [
        {"game_id": "2026_15_NE_KC", "week": 15, "home": "KC", "away": "NE", "home_score": 20, "away_score": 23, "gameday": "2026-12-21"}])
    monkeypatch.setattr(watch, "tape_pbp", lambda c, s, g: tape(mode="replay", live=False, final=True))
    page.session_state["p_w_mode"] = "Replay a game"
    at = page.run()
    assert not at.exception, [x.value for x in at.exception]
    assert at.selectbox[-1].options == ["Patriots at Chiefs"] and at.sent[-1]["tape"]["key"] == "replay-2026_15_NE_KC"
    assert not any("23" in c.value for c in at.caption)


def test_every_team_has_a_look_and_two_teams_never_look_the_same():
    sys.path.insert(0, str(APP))
    import common
    from gridsim.markets import ODDS_NAMES
    assert set(common.TEAM_LOOK) == set(ODDS_NAMES.values())
    for full, t in ODDS_NAMES.items():
        assert full.endswith(common.TEAM_LOOK[t][0]) and full.startswith(common.TEAM_LOOK[t][1])
    rgb = lambda c: [int(c[i:i + 2], 16) for i in (1, 3, 5)]  # noqa: E731
    close = []
    for h in common.TEAM_LOOK:
        for a in common.TEAM_LOOK:
            if h != a:
                x = common.team_look(h, a)
                d = sum((p - q) ** 2 for p, q in zip(rgb(x["home"]["color"]), rgb(x["away"]["color"]))) ** .5
                if d < 45:
                    close.append((h, a, round(d)))
    assert not close
