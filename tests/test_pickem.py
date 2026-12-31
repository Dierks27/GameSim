"""Beat GridSim: picks close at kickoff, points follow the market's chance, nobody's result can be changed afterwards."""
from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

import pytest

from gridsim import pickem as pk
from gridsim import userdata
from gridsim.config import load_config
from gridsim.live import ET

UTC = dt.timezone.utc
NOW = dt.datetime(2026, 12, 24, 15, 0, tzinfo=UTC)
APP = Path(__file__).resolve().parent.parent / "app"


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    monkeypatch.setenv("GRIDSIM_DATA", str(tmp_path / "GridSim Data"))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    return load_config()


def game(away, home, hours=5.0, week=16, score=None, now=NOW, **kw):
    ko = (now + dt.timedelta(hours=hours)).astimezone(ET)
    return {"game_id": f"2026_{week:02d}_{away}_{home}", "season": 2026, "week": week, "home_team": home, "away_team": away,
            "gameday": ko.strftime("%Y-%m-%d"), "gametime": ko.strftime("%H:%M"), "home_score": score and score[1],
            "away_score": score and score[0], "home_moneyline": None, "away_moneyline": None, "spread_line": None, **kw}


def ch(mkt, sim=None):
    return {"mkt": mkt, "sim": sim}


def final(g, away, home):
    return {**g, "away_score": away, "home_score": home}


def test_points_make_every_side_worth_the_same_on_average():
    assert [pk.points_for(p) for p in (0.8, 0.5, 0.2, 0.1, 0.02, 0.99)] == [12, 20, 50, 100, 100, 11]
    for p in (0.12, 0.3, 0.5, 0.7, 0.9):
        assert p * pk.points_for(p) == pytest.approx(10, abs=0.5)


def test_the_markets_chance_comes_from_kalshi_then_the_moneyline_then_the_spread():
    g = game("DET", "KC", home_moneyline=-150, away_moneyline=130, spread_line=3.0)
    quote = lambda m: {"mid": m, "yes_bid": m - .01, "yes_ask": m + .01}  # noqa: E731
    assert pk.market_chance(g, {"moneyline": {"KC": quote(.70), "DET": quote(.32)}}) == pytest.approx(.70 / 1.02)
    assert pk.market_chance(g, {"moneyline": {"DET": quote(.32)}}) == pytest.approx(.68)
    assert pk.market_chance(g, {"moneyline": {"KC": {"mid": .7, "yes_bid": None, "yes_ask": .7}}}) == pytest.approx(.58, abs=.02)
    assert pk.market_chance({**g, "home_moneyline": None}) == pytest.approx(.597, abs=.01)
    assert pk.market_chance({**g, "home_moneyline": None, "spread_line": None}) is None


def test_players_join_with_a_name_of_their_own(cfg):
    a = pk.add_player(cfg, "  Big   Dog ")
    assert a["name"] == "Big Dog" and pk.load(cfg)["players"] == [a]
    for bad in ("", "   ", "big dog", "GRIDSIM", "the market"):
        with pytest.raises(ValueError):
            pk.add_player(cfg, bad)
    b = pk.add_player(cfg, "x" * 60)
    assert len(b["name"]) == pk.MAX_NAME and b["icon"] != a["icon"]
    for i in range(pk.MAX_PLAYERS - 2):
        pk.add_player(cfg, f"p{i}")
    with pytest.raises(ValueError, match="full"):
        pk.add_player(cfg, "one more")


def test_picks_close_at_kickoff_and_keep_the_points_they_were_made_at(cfg):
    me = pk.add_player(cfg, "Me")["id"]
    g = game("HOU", "PHI")
    got = pk.pick(cfg, me, g, "HOU", ch(.75, .8), NOW)
    assert got["points"] == 40 and got["p"] == .25
    pk.pick(cfg, me, g, "HOU", ch(.60), NOW)                                    # the line moved: the same pick keeps its price
    assert pk.load(cfg)["picks"][g["game_id"]][me]["points"] == 40
    pk.pick(cfg, me, g, "PHI", ch(.60), NOW)                                    # a new pick gets today's
    assert pk.load(cfg)["picks"][g["game_id"]][me]["points"] == pk.points_for(.60)
    later = NOW + dt.timedelta(hours=5, minutes=1)
    for team in ("HOU", None):
        with pytest.raises(ValueError, match="kicked off"):
            pk.pick(cfg, me, g, team, ch(.6), later)
    with pytest.raises(ValueError, match="kicked off"):
        pk.pick(cfg, me, game("A", "B", score=(1, 2)), "A", ch(.6), NOW)
    with pytest.raises(ValueError, match="does not play"):
        pk.pick(cfg, me, g, "DAL", ch(.6), NOW)
    with pytest.raises(ValueError, match="no line"):
        pk.pick(cfg, me, game("NE", "NYJ"), "NE", ch(None, .5), NOW)
    with pytest.raises(ValueError, match="not in the game"):
        pk.pick(cfg, "nobody", g, "HOU", ch(.6), NOW)
    assert pk.pick(cfg, me, g, None, ch(.6), NOW) is None and pk.load(cfg)["picks"] == {}


def test_one_double_a_week_and_it_is_spent_at_its_kickoff(cfg):
    me = pk.add_player(cfg, "Me")["id"]
    early, late = game("HOU", "PHI", 2), game("GB", "CHI", 30)
    gs = [early, late]
    with pytest.raises(ValueError, match="Pick a winner first"):
        pk.set_double(cfg, me, early, gs, NOW)
    for g in gs:
        pk.pick(cfg, me, g, g["home_team"], ch(.5), NOW)
    pk.set_double(cfg, me, early, gs, NOW)
    pk.set_double(cfg, me, late, gs, NOW)
    assert pk.load(cfg)["doubles"] == {"2026-16": {me: late["game_id"]}}
    pk.set_double(cfg, me, early, gs, NOW)
    after = NOW + dt.timedelta(hours=3)
    for g in gs:
        with pytest.raises(ValueError, match="already"):
            pk.set_double(cfg, me, g, gs, after)
    assert pk.load(cfg)["doubles"]["2026-16"][me] == early["game_id"]
    # taking a pick back takes its double with it
    pk.pick(cfg, me, early, None, ch(.5), NOW)
    assert pk.load(cfg)["doubles"]["2026-16"] == {}


def test_the_bots_picks_follow_the_news_until_kickoff_and_then_freeze(cfg):
    pk.add_player(cfg, "Me")
    g = game("HOU", "PHI")
    pk.note_week(cfg, [g], {g["game_id"]: ch(.6, .7)}, NOW)
    pk.note_week(cfg, [g], {g["game_id"]: ch(.45, None)}, NOW)                   # sims being redone: the last one stays
    b = pk.load(cfg)["bots"][g["game_id"]]
    assert (b["p_mkt"], b["p_sim"]) == (.45, .7)
    pk.note_week(cfg, [g], {g["game_id"]: ch(.9, .1)}, NOW + dt.timedelta(hours=6))
    assert pk.load(cfg)["bots"][g["game_id"]] == b
    s, m = pk.bot_pick(pk.GRIDSIM, b), pk.bot_pick(pk.MARKET, b)
    assert (s["team"], s["points"], s["own"]) == ("PHI", pk.points_for(.45), .7) and (m["team"], m["points"]) == ("HOU", 18)
    assert pk.bot_pick(pk.GRIDSIM, {**b, "p_sim": None}) is None and pk.bot_pick(pk.MARKET, None) is None


def _week(cfg, sims=(.4, .4, .4, .4, .4)):
    """Two players, five games they both could pick; home teams at 75% on the market."""
    a, b = pk.add_player(cfg, "Ann")["id"], pk.add_player(cfg, "Bob")["id"]
    gs = [game(x, y, 5 + i) for i, (x, y) in enumerate((("HOU", "PHI"), ("GB", "CHI"), ("BUF", "DEN"), ("LA", "SEA"), ("CIN", "IND")))]
    for g, s in zip(gs, sims):
        pk.pick(cfg, a, g, g["away_team"], ch(.75, s), NOW)                      # Ann: every underdog, 40 each
    pk.pick(cfg, b, gs[0], "PHI", ch(.75, sims[0]), NOW)                         # Bob: one favorite, 13
    pk.set_double(cfg, a, gs[1], gs, NOW)
    pk.note_week(cfg, gs, {}, NOW)
    return a, b, gs


def test_the_score_counts_doubles_misses_ties_and_skipped_games(cfg):
    a, b, gs = _week(cfg)
    done = [final(gs[0], 10, 20), final(gs[1], 21, 20), final(gs[2], 17, 17), final(gs[3], 30, 3), gs[4]]
    t = pk.score(pk.load(cfg), done, 2026)
    P = {p["id"]: p for p in t["players"]}
    assert (P[a]["points"], P[a]["right"], P[a]["wrong"], P[a]["ties"], P[a]["pending"]) == (120, 2, 1, 1, 1)
    assert P[a]["streak"] == 2 and P[a]["upsets"] == 2 and P[a]["best"]["got"] == 80
    assert (P[b]["points"], P[b]["right"], P[b]["missed"]) == (13, 1, 3)
    # GridSim (40% home) also took every underdog, and doubles one of them; The Market took every favorite
    assert P[pk.GRIDSIM]["right"] == 2 and P[pk.MARKET]["right"] == 1
    assert sum(r["double"] for r in P[pk.GRIDSIM]["results"]) == sum(r["double"] for r in P[pk.MARKET]["results"]) == 1
    assert t["players"][0]["points"] == max(p["points"] for p in t["players"])
    assert t["in_play"] == 5 and t["final"] == 4 and not t["weeks"][16]["done"] and t["weeks"][16]["winners"] == []
    assert pk.score(pk.load(cfg), done, 2025)["in_play"] == 0


def test_a_finished_week_has_a_winner_and_trophies(cfg):
    a, b, gs = _week(cfg, sims=(.8,) * 5)                                         # GridSim on every favorite
    done = [final(g, 24, 10) for g in gs]                                         # every underdog wins
    t = pk.score(pk.load(cfg), done, 2026)
    P = {p["id"]: p for p in t["players"]}
    assert t["weeks"][16]["winners"] == [a] and P[a]["weeks_won"] == 1 and P[a]["points"] == 240 and t["players"][0]["id"] == a
    assert set(P[a]["trophies"]) == {"first", "upset", "hot", "double", "robot", "bank", "both", "perfect", "century"}
    assert P[b]["trophies"] == [] and "trophies" in P[pk.GRIDSIM] and P[pk.GRIDSIM]["points"] == 0
    # nobody scores: nobody wins the week
    t = pk.score(pk.load(cfg), [final(g, 3, 3) for g in gs], 2026)
    assert t["weeks"][16]["done"] and t["weeks"][16]["winners"] == []


def test_a_bots_double_stays_where_it_was_once_that_game_has_kicked_off(cfg):
    """(Picking another game later must not take points off GridSim that it has already won.)"""
    me = pk.add_player(cfg, "Me")["id"]
    thu, sun = game("HOU", "PHI", 2), game("GB", "CHI", 60)
    probs = {thu["game_id"]: ch(.6, .65), sun["game_id"]: ch(.45, .8)}
    pk.pick(cfg, me, thu, "HOU", probs[thu["game_id"]], NOW)
    pk.note_week(cfg, [thu, sun], probs, NOW)
    sim = lambda: next(p for p in pk.score(pk.load(cfg), [final(thu, 3, 30), sun], 2026)["players"] if p["id"] == pk.GRIDSIM)  # noqa: E731
    before = sim()["points"]
    assert before == 2 * pk.points_for(.6)
    t = pk.score(pk.load(cfg), [final(thu, 3, 30), sun], 2026)
    assert not t["weeks"][16]["done"] and t["weeks"][16]["winners"] == []       # Sunday's game is still to be played
    after = NOW + dt.timedelta(hours=8)
    pk.pick(cfg, me, sun, "GB", probs[sun["game_id"]], after)
    pk.note_week(cfg, [thu, sun], probs, after)
    assert sim()["points"] == before and pk.load(cfg)["bot_doubles"]["2026-16"][pk.GRIDSIM] == thu["game_id"]


def test_a_lock_in_made_while_nobody_was_looking_is_gridsims_pick(cfg):
    from gridsim.live import pred_dir
    me = pk.add_player(cfg, "Me")["id"]
    g = game("HOU", "PHI", 5)
    pk.pick(cfg, me, g, "HOU", ch(.4), NOW)
    d = pred_dir(cfg, 2026, 16)
    d.mkdir(parents=True)
    for stamp, hours, p in (("1", 2, .7), ("2", 4, .8), ("3", 6, .1)):          # the last one came after the kickoff
        (d / f"{g['game_id']}__{stamp}__x.json").write_text(json.dumps(
            {"created_utc": (NOW + dt.timedelta(hours=hours)).isoformat(), "win": {"home": {"p": p}, "away": {"p": 1 - p}}}), encoding="utf-8")
    pk.note_week(cfg, [g], {}, NOW + dt.timedelta(hours=7))
    assert pk.load(cfg)["bots"][g["game_id"]]["p_sim"] == .8


def test_players_can_be_renamed_and_removed(cfg, tmp_path):
    a, b, gs = _week(cfg)
    pk.rename_player(cfg, a, "Annie")
    pk.rename_player(cfg, a, "ANNIE")                                            # (your own name in other letters is fine)
    for bad in ("bob", "GridSim", " "):
        with pytest.raises(ValueError):
            pk.rename_player(cfg, a, bad)
    old = pk.load(cfg)
    pk.remove_player(cfg, a)
    doc = pk.load(cfg)
    assert [p["name"] for p in doc["players"]] == ["Bob"] and a not in json.dumps({k: v for k, v in doc.items() if k != "removed"})
    assert pk.merge(doc, old)[0]["players"] == doc["players"]                    # an old backup does not bring them back


def test_the_same_name_in_a_backup_is_the_same_player(cfg):
    a, b, gs = _week(cfg)
    old = pk.load(cfg)
    pk.path(cfg).unlink()
    me = pk.add_player(cfg, "ann")["id"]
    pk.pick(cfg, me, gs[0], "PHI", ch(.75), NOW)
    doc, n = pk.merge(pk.load(cfg), old)
    assert [p["name"] for p in doc["players"]] == ["ann", "Bob"] and n == 6
    assert doc["picks"][gs[0]["game_id"]][me]["team"] == "PHI" and doc["picks"][gs[1]["game_id"]][me]["team"] == "GB"
    assert doc["doubles"]["2026-16"] == {me: gs[1]["game_id"]}


def test_a_damaged_or_lost_file_is_noticed_and_comes_back_from_a_backup(cfg):
    a, b, gs = _week(cfg)
    doc = pk.load(cfg)
    for g in doc["bots"].values():
        g["ko"] = "2026-01-01T18:00+00:00"
    pk._write(pk.path(cfg), doc)
    z = userdata.backup(cfg)
    assert z and userdata.has_data() and not userdata.status(cfg)["warn_empty"]
    pk.path(cfg).write_text("{ half", encoding="utf-8")
    st = userdata.status(cfg)
    assert st["warn_empty"] and "Beat GridSim" in str(st["missing"])
    rep = userdata.restore(z, cfg)
    assert not rep["failed"] and pk.load(cfg)["picks"] == doc["picks"] and "damaged" in str(rep["notes"])
    pk.path(cfg).unlink()
    assert userdata.status(cfg)["warn_empty"]


def test_results_are_news_once(cfg):
    a, _, gs = _week(cfg)
    done = [final(gs[0], 24, 10), *gs[1:]]
    doc = pk.load(cfg)
    me = next(p for p in pk.score(doc, done, 2026)["players"] if p["id"] == a)
    assert [r["game_id"] for r in pk.news(doc, me)] == [gs[0]["game_id"]]
    pk.mark_seen(cfg, a, [gs[0]["game_id"]])
    assert pk.news(pk.load(cfg), me) == []


def test_gridsim_always_has_something_to_say(cfg):
    a, _, gs = _week(cfg)
    doc = pk.load(cfg)
    for k in range(6):
        for win in (True, False):
            done = [final(g, 24, 10) if win else final(g, 10, 24) for g in gs[:k]] + gs[k:]
            t = pk.score(doc, done, 2026)
            line = pk.banter(t, next(p for p in t["players"] if p["id"] == a))
            assert 10 < len(line) < 140 and "--" not in line and line == pk.banter(t, next(p for p in t["players"] if p["id"] == a))


def test_gridsim_only_claims_to_disagree_when_it_does(cfg):
    me = pk.add_player(cfg, "Me")["id"]
    g = game("HOU", "PHI")
    pk.pick(cfg, me, g, "PHI", ch(.7, .6), NOW)
    line = lambda: pk.banter(t := pk.score(pk.load(cfg), [g], 2026), next(p for p in t["players"] if p["id"] == me))  # noqa: E731
    assert "agree" not in line()
    pk.pick(cfg, me, g, "HOU", ch(.7, .6), NOW)
    assert "agree" in line()


def test_an_unreadable_file_is_never_written_over(cfg):
    pk.add_player(cfg, "Me")
    pk.path(cfg).write_text("{ half a file", encoding="utf-8")
    for fn in (lambda: pk.load(cfg), lambda: pk.add_player(cfg, "You")):
        with pytest.raises(pk.Unreadable):
            fn()
    assert pk.path(cfg).read_text(encoding="utf-8") == "{ half a file"


def test_the_game_is_in_backups_and_comes_back_without_changing_your_picks(cfg, tmp_path):
    assert pk.path(cfg).is_relative_to(userdata.data_dir()) and "game" in userdata.DATA_ITEMS
    a, b, gs = _week(cfg)
    old = tmp_path / "old" / "game"
    old.mkdir(parents=True)
    other = pk.load(cfg)
    other["players"].append({"id": "zz", "name": "Zoe", "icon": "🦁"})
    other["picks"][gs[0]["game_id"]] = {a: {"team": "PHI", "p": .75, "points": 13, "at": "x"}, "zz": {"team": "HOU", "p": .25, "points": 40, "at": "x"}}
    (old / "pickem.json").write_text(json.dumps(other), encoding="utf-8")
    rep = userdata.import_folder(tmp_path / "old", cfg, verbose=False)
    assert not rep["failed"] and rep["records added"] == 2
    doc = pk.load(cfg)
    assert [p["name"] for p in doc["players"]] == ["Ann", "Bob", "Zoe"]
    assert doc["picks"][gs[0]["game_id"]][a]["team"] == "HOU" and doc["picks"][gs[0]["game_id"]]["zz"]["team"] == "HOU"


# ---- the page ----------------------------------------------------------------------------------------------------------

@pytest.fixture
def page(cfg, monkeypatch):
    import streamlit as st
    import streamlit.delta_generator as dg
    from streamlit.testing.v1 import AppTest

    from gridsim import api
    monkeypatch.syspath_prepend(str(APP))
    st.cache_data.clear()
    dg._use_warning_has_been_displayed = True
    now = dt.datetime.now(UTC)
    gs = [game("HOU", "PHI", 6, now=now), game("GB", "CHI", 30, now=now), game("BUF", "DEN", 31, now=now),
          game("SF", "KC", -4, now=now)]
    probs = {g["game_id"]: ch(.75, .4) for g in gs[:2]} | {gs[2]["game_id"]: ch(None, None), gs[3]["game_id"]: ch(.5, .5)}
    monkeypatch.setattr(api, "week_slate", lambda c, s=None, w=None: (2026, 16, gs))
    monkeypatch.setattr(pk, "chances", lambda *a: probs)
    from gridsim import watch
    monkeypatch.setattr(watch, "_http_get", lambda *a, **k: pytest.fail("a test used the network"))
    monkeypatch.setattr(watch, "scoreboard", lambda *a, **k: [])
    from gridsim import data
    import polars as pl
    monkeypatch.setattr(data, "load_schedules", lambda *a, **k: pl.DataFrame(gs, infer_schema_length=None))
    at = AppTest.from_file(str(APP / "pages" / "beat_gridsim.py"), default_timeout=60)
    at.session_state["_via_app"] = True
    at.session_state["set_season"] = 2026
    at.gs = gs
    yield at
    st.cache_data.clear()
    sys.modules.pop("common", None)


def _press(at, start):
    b = next(b for b in at.button if b.label.startswith(start))
    b.click().run()
    assert not at.exception, [x.value for x in at.exception]


def _said(at):
    return "\n".join([el.value for k in ("markdown", "caption", "info", "error", "success") for el in getattr(at, k)]
                     + [h.proto.body for h in at.html])


def test_the_page_from_joining_to_a_doubled_pick(page, cfg):
    at = page.run()
    assert not at.exception, [x.value for x in at.exception]
    at.text_input(key="bg_name1").set_value("Jeff")
    _press(at, "Let's play")
    said = _said(at)
    assert "GridSim has picked. Make yours to see it." in said and "Texans 60%" not in said         # no peeking
    assert "No line for" in said and "Kicked off, no score yet" in said
    _press(at, "**Texans**")
    doc = pk.load(cfg)
    me = doc["players"][0]["id"]
    assert doc["picks"] == {at.gs[0]["game_id"]: {me: doc["picks"][at.gs[0]["game_id"]][me]}}
    assert doc["picks"][at.gs[0]["game_id"]][me]["points"] == 40
    assert "Texans 60%" in _said(at) and "Eagles 75%" in _said(at)                                   # now it shows
    _press(at, "💥 Double it")
    assert any(b.label == "✔ **Texans**  \n80 pts" for b in at.button) and pk.load(cfg)["doubles"]["2026-16"][me] == at.gs[0]["game_id"]
    _press(at, "✔ **Texans**")
    assert pk.load(cfg)["picks"] == {}


def test_a_family_can_join_and_a_new_window_asks_who_you_are(page, cfg):
    at = page.run()
    at.text_input(key="bg_name1").set_value("Ann")
    _press(at, "Let's play")
    for n in ("Bob", "Cat"):
        at.text_input(key="bg_name2").set_value(n)
        _press(at, "Join the game")
        assert next(p["id"] for p in pk.load(cfg)["players"] if p["name"] == n) == at.session_state["p_bg_me"]
    at.session_state["p_bg_me"] = None
    at.query_params.clear()
    at.run()
    assert not at.exception and "Tap your name" in _said(at) and not any("Texans" in b.label for b in at.button)


def row(g, state="in", home=0, away=0, **kw):
    from gridsim.live import kickoff_utc
    return {"espn_id": g["game_id"][-7:], "home": g["home_team"], "away": g["away_team"], "state": state, "detail": "Q3 4:12" if state == "in" else "Final",
            "home_score": home, "away_score": away, "kickoff_utc": kickoff_utc(g).isoformat(), "down_distance": "2nd & 7 at KC 35", "possession": g["home_team"],
            "timeouts": [2, 3], **kw}


def test_only_this_very_game_gets_the_live_score():
    now = dt.datetime.now(UTC)
    a, b = game("SF", "KC", -2, now=now), game("HOU", "PHI", 24 * 9, now=now)
    old = row({**b, **{k: game("HOU", "PHI", -2, now=now)[k] for k in ("gameday", "gametime")}})      # the same two teams, nine days earlier
    rows = pk.live_rows([a, b], [row(a, home=10, away=7), old, {"home": "KC"}, {**row(a), "kickoff_utc": None}])
    assert list(rows) == [a["game_id"]] and rows[a["game_id"]]["home_score"] == 10
    assert pk.live_rows([a], None) == {}
    assert [pk.stage(a, rows[a["game_id"]], now), pk.stage(a, None, now), pk.stage(b, None, now), pk.stage(a, row(a, "post"), now)] == ["in", "in", "pre", "post"]
    old = game("SF", "KC", -5, now=now)
    assert [pk.stage(old, None, now), pk.stage(old, row(old), now), pk.stage(a, row(a, "off"), now), pk.stage(b, row(b, "off"), now)] == ["late", "in", "off", "off"]
    assert pk.with_finals([a], {a["game_id"]: row(a, "off")}, now_too=True)[0]["home_score"] is None
    assert pk.with_finals([a], rows)[0]["home_score"] is None and pk.with_finals([a], rows, now_too=True)[0]["home_score"] == 10
    done = pk.with_finals([a, {**a, "home_score": 3, "away_score": 0}], {a["game_id"]: row(a, "post", 20, 17)})
    assert [g["home_score"] for g in done] == [20, 3]                            # what the schedule says is never touched


def test_the_live_scoreboard_on_the_picks_page(page, cfg, monkeypatch):
    from gridsim import watch
    me = pk.add_player(cfg, "Jeff")["id"]
    g = page.gs[3]                                                               # SF at KC, kicked off four hours ago
    pk.pick(cfg, me, g, "SF", ch(.75, .4), dt.datetime.now(UTC) - dt.timedelta(hours=5))
    board = [row(g, home=10, away=17)]
    asked = []
    monkeypatch.setattr(watch, "scoreboard", lambda *a, **k: asked.append(1) or board)
    at = page.run()
    assert not at.exception, [x.value for x in at.exception]
    said = _said(at)
    assert "On now: 1 game" in said and "Q3 4:12" in said and "2nd &amp; 7 at KC 35" in said and "Ahead:" in said and "2 timeouts left" in said
    assert "If they all ended right now: 🏈 Jeff +40" in said and len(asked) <= 3        # (and it does not go round in circles)
    assert any(b.label == "Watch on the field" for b in at.button)
    board[0] = row(g, home=20, away=17)
    assert "Behind:" in _said(at.run())
    # it is over: the points count at once, the news is told once, and the card moves to the finished ones
    board[0] = row(g, "post", home=20, away=23)
    said = _said(at.run())
    assert not at.exception and "On now" not in said and "Finished" in said and "+40" in said
    assert "1 of 1 right since your last visit: +40 pts." in said
    assert "since your last visit" not in _said(at.run())
    # the feed goes away: the page still works
    def down(*a, **k):
        raise watch.LiveUnavailable("no answer")
    monkeypatch.setattr(watch, "scoreboard", down)
    at.run()
    assert not at.exception and "Kicked off, no score yet" in _said(at)


def test_a_result_stays_until_somebody_has_seen_it(page, cfg, monkeypatch):
    from gridsim import watch
    me = pk.add_player(cfg, "Jeff")["id"]
    other = game("LA", "SEA", -3, now=dt.datetime.now(UTC))
    page.gs.append(other)
    early = dt.datetime.now(UTC) - dt.timedelta(hours=8)
    pk.pick(cfg, me, page.gs[3], "KC", ch(.5, .4), early)
    pk.pick(cfg, me, other, "SEA", ch(.5, .4), early)
    board = [row(page.gs[3]), row(other)]
    monkeypatch.setattr(watch, "scoreboard", lambda *a, **k: board)
    page.run()
    seen = lambda: pk.load(cfg)["seen"].get(me, [])  # noqa: E731
    board[0] = row(page.gs[3], "post", home=20, away=3)
    page.session_state["bg_auto"] = True                       # the page redraws itself, nobody is there
    assert "1 of 1 right since your last visit: +20 pts." in _said(page.run()) and not seen()
    board[1] = row(other, "post", home=20, away=3)
    page.session_state["bg_auto"] = True
    assert "2 of 2 right since your last visit: +40 pts." in _said(page.run()) and not seen()
    assert "2 of 2 right" in _said(page.run()) and len(seen()) == 2        # somebody tapped something
    assert "since your last visit" not in _said(page.run())


def test_another_week_on_screen_keeps_the_points_of_today(page, cfg, monkeypatch):
    import polars as pl

    from gridsim import api, data, watch
    me = pk.add_player(cfg, "Jeff")["id"]
    g = page.gs[3]
    pk.pick(cfg, me, g, "KC", ch(.5, .4), dt.datetime.now(UTC) - dt.timedelta(hours=8))
    monkeypatch.setattr(watch, "scoreboard", lambda *a, **k: [row(g, "post", home=20, away=3)])
    ahead = [game("NE", "MIA", 24 * 6, week=17, now=dt.datetime.now(UTC))]
    everything = page.gs + ahead
    monkeypatch.setattr(data, "load_schedules", lambda *a, **k: pl.DataFrame(everything, infer_schema_length=None))
    monkeypatch.setattr(api, "week_slate", lambda c, s=None, w=None: (2026, 17, ahead))
    assert '<div class="pt">20 <small>' in _said(page.run())


def test_postponed_and_long_over_games_have_their_own_place(page, cfg, monkeypatch):
    from gridsim import watch
    me = pk.add_player(cfg, "Jeff")["id"]
    g = page.gs[3]
    pk.pick(cfg, me, g, "KC", ch(.5, .4), dt.datetime.now(UTC) - dt.timedelta(hours=8))
    late = game("LA", "SEA", -12, now=dt.datetime.now(UTC))
    page.gs.append(late)
    monkeypatch.setattr(watch, "scoreboard", lambda *a, **k: [row(g, "off", detail="Postponed")])
    said = _said(page.run())
    assert not page.exception and "On now" not in said and "Postponed or called off" in said and "Waiting for the final score" in said
    assert "A tie: no points" not in said and "since your last visit" not in said and not pk.load(cfg)["seen"].get(me)


def test_the_page_shows_results_and_refuses_a_broken_file(page, cfg):
    me = pk.add_player(cfg, "Jeff")["id"]
    g = page.gs[0]
    pk.pick(cfg, me, g, "HOU", ch(.75, .4))
    g.update(away_score=24, home_score=17)
    at = page.run()
    assert not at.exception, [x.value for x in at.exception]
    assert "1 of 1 right since your last visit: +40 pts." in _said(at) and "You called the Texans" in _said(at)
    at.run()
    assert "since your last visit" not in _said(at)
    pk.path(cfg).write_text("oops", encoding="utf-8")
    at.run()
    assert not at.exception and "cannot be read" in _said(at)
