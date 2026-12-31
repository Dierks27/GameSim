"""Watch: a real game live, a finished one again, or one GridSim makes up, on the 3D field (app/field3d)."""
from __future__ import annotations

import datetime as dt
import random

import streamlit as st

import common

common.via_app(common.WATCH_PAGE)
from gridsim import pickem as pk
from gridsim import watch

ss = st.session_state
s = common.settings()
cfg = common.cfg()
nick = common.nick
common.page_header("Watch", "Real games live as they happen, any finished game again, or one that GridSim makes up. "
                            "All on our own field.")

LIVE, REPLAY, SIM = "Live games", "Replay a game", "Simulate a game"


def board() -> list[dict] | None:
    try:
        return watch.scoreboard()
    except watch.LiveUnavailable as ex:
        ss["w_down"] = str(ex)
        return None


def _near(a, b) -> bool:
    """The same game? (Two teams can meet twice in one stadium: a playoff rematch, next season.)"""
    try:
        d = [dt.datetime.fromisoformat(str(x).replace("Z", "+00:00")) for x in (a, b)]
        return abs(d[0] - d[1]) < dt.timedelta(days=3)
    except (TypeError, ValueError):
        return False


@st.cache_data(ttl=3600, show_spinner=False)
def _numbers(season: int, home: str, away: str, week: int | None, stamp: str) -> dict:
    return watch.numbers(common.cfg(), season, home, away, week)


def dressed(tape: dict, season: int, week: int | None, kickoff: dt.datetime | None) -> dict:
    """The tape with what else the field shows: the players' real numbers and the sky at kickoff."""
    return {**tape, "numbers": _numbers(season, tape["home"]["abbr"], tape["away"]["abbr"], week, cfg.hash), "sky": watch.sky(kickoff)}


def _when(x) -> dt.datetime | None:
    try:
        return dt.datetime.fromisoformat(str(x).replace("Z", "+00:00"))
    except ValueError:
        return None


def my_pick(home: str, away: str, kickoff) -> str:
    """'Jeff has the Texans for 40.' for this very game, if somebody at the table picked it."""
    try:
        doc = pk.load(cfg)
    except pk.Unreadable:
        return ""
    out = []
    for gid, picks in doc["picks"].items():
        b = doc["bots"].get(gid) or {}
        if (b.get("home"), b.get("away")) != (home, away) or not _near(b.get("ko"), kickoff):
            continue
        wk = f"{b['season']}-{b['week']:02d}"
        for p in doc["players"]:
            x = picks.get(p["id"])
            if x:
                dbl = (doc["doubles"].get(wk) or {}).get(p["id"]) == gid
                out.append(f"{p.get('icon', '')} {p['name']} has the **{nick(x['team'])}** for **{x['points'] * (2 if dbl else 1)}**{' 💥' if dbl else ''}")
    return " · ".join(out)


ss.setdefault("p_w_mode", LIVE)
mode = st.segmented_control("What do you want to watch?", [LIVE, REPLAY, SIM], key="p_w_mode", required=True,
                            label_visibility="collapsed") or LIVE

# ---- live ---------------------------------------------------------------------------------------------------------
if mode == LIVE:
    games = board()
    if games is None:
        @st.fragment(run_every=15)
        def down() -> None:
            if board() is not None:
                st.rerun()
            st.warning(f"{ss.get('w_down', 'The live feed did not answer.')} This page keeps trying by itself. Replays and simulated games "
                       "still work.")

        down()
        st.stop()
    order = {"in": 0, "post": 1, "pre": 2}
    games = sorted(games, key=lambda g: (order.get(g["state"], 3), str(g.get("kickoff_utc"))))
    if not games:
        st.info("No games on the schedule this week. Try **Replay a game** or **Simulate a game**.")
        st.stop()

    def label(g: dict) -> str:
        m = f"{nick(g['away'])} at {nick(g['home'])}"
        if g["state"] == "in":
            return f"🔴 {m} · on now"
        if g["state"] == "off":
            return f"{m} · {g.get('detail') or 'postponed'}"
        return f"{m} · {'finished' if g['state'] == 'post' else common.clock(g.get('kickoff_utc')) or 'not started'}"

    by = {g["espn_id"]: g for g in games}
    if ss.get("p_w_live") not in by:
        ss["p_w_live"] = games[0]["espn_id"]
    pick = st.selectbox("Game", list(by), format_func=lambda i: label(by[i]), key="p_w_live")
    g = by[pick]
    # How often to look again. The list of games and the game itself are two answers that can disagree for a minute at
    # kickoff and at the end: the pace follows the game's own answer, and each change redraws the page once.
    pace = ss.setdefault("w_pace", {})
    known = pace.get(pick) or {"in": "on", "pre": "before"}.get(g["state"], "over")
    drawn = {i: x["state"] for i, x in by.items()}

    @st.fragment(run_every={"on": 8, "before": 30, "down": 15, "over": None}[known])
    def live_field() -> None:
        def now_is(what: str) -> None:
            if what != known:
                pace[pick] = what
                st.rerun()

        try:
            tape = watch.live_tape(pick)
        except watch.LiveUnavailable as ex:
            now_is("down")
            st.warning(f"{ex} This page keeps trying by itself.")
            return
        tape = {**tape, "empty": f"{nick(g['away'])} at {nick(g['home'])}: {g.get('detail') or 'postponed'}." if g["state"] == "off" else f"{nick(g['away'])} at {nick(g['home'])} kicks off {common.clock(g.get('kickoff_utc')) or 'soon'}. "
                                 "Leave this open: the plays show up here by themselves."}
        ko = _when(g.get("kickoff_utc"))
        common.field(dressed(tape, ko.year - (ko.month < 6) if ko else s["season"], None, ko), f"live-{pick}")
        now_is("on" if tape.get("live") else "over" if tape.get("final") else "before")
        if known != "over":
            new = board()                       # another game started or ended: the list above should say so
            if new and {x["espn_id"]: x["state"] for x in new} != drawn:
                st.rerun()

    live_field()
    mine = my_pick(g["home"], g["away"], g.get("kickoff_utc"))
    if mine:
        st.markdown(mine)
    elif g["state"] == "pre":
        st.page_link(common.PICKEM_PAGE, label="Pick a winner before kickoff", icon=":material/trophy:")
    st.caption("The plays come from a free public feed and run a few seconds to a minute behind the TV. Where the ball was snapped, caught and "
               "stopped is real; how the 22 players move around it is acted out by GridSim.")

# ---- replays ------------------------------------------------------------------------------------------------------
elif mode == REPLAY:
    @st.cache_data(ttl=600, show_spinner=False)
    def _finished(season: int, stamp: str) -> list[dict]:
        return watch.finished_games(common.cfg(), season)

    @st.cache_data(ttl=3600, show_spinner="Loading the game…", max_entries=4)
    def _replay(season: int, gid: str, stamp: str) -> dict:
        return watch.tape_pbp(common.cfg(), season, gid)

    @st.cache_data(ttl=3600, show_spinner=False)
    def _kick(season: int, gid: str) -> dt.datetime | None:
        import polars as pl

        from gridsim.data import load_schedules
        from gridsim.live import kickoff_utc
        try:
            return kickoff_utc(load_schedules(common.cfg()).filter(pl.col("game_id") == gid).to_dicts()[0])
        except Exception:                              # (only the color of the sky)
            return None

    seasons = list(range(s["season"], s["season"] - 3, -1))
    c1, c2, c3 = st.columns([1, 1, 3])
    season = c1.selectbox("Season", seasons, key="p_w_season")
    try:
        done = _finished(season, cfg.hash)
    except Exception as ex:
        st.warning(f"The plays of {season} are not on this PC ({type(ex).__name__}).")
        st.stop()
    if not done:
        have = cfg.resolve_path(cfg.data["cache_dir"]) / f"pbp_{season}.parquet"
        st.info(f"No finished games in {season} yet." if have.exists() else
                f"The plays of {season} are not on this PC. Pick another season.")
        st.stop()
    weeks = sorted({g["week"] for g in done}, reverse=True)
    week = c2.selectbox("Week", weeks, key=f"p_w_week_{season}")
    these = {g["game_id"]: g for g in done if g["week"] == week}
    gid = c3.selectbox("Game", list(these), format_func=lambda i: f"{nick(these[i]['away'])} at {nick(these[i]['home'])}", key=f"p_w_game_{season}_{week}")
    common.field(dressed(_replay(season, gid, cfg.hash), season, week, _kick(season, gid)), f"replay-{gid}")
    st.caption("No spoilers: the final score is not shown, and the bar under the field only fills in as you watch. "
               "Where the ball went is real; how the players move around it is acted out by GridSim.")

# ---- simulated ----------------------------------------------------------------------------------------------------
else:
    try:
        season, week, games = common.slate(s["season"], s["week"])
    except Exception as ex:
        st.error(f"Could not load the schedule ({ex}). Open **Weekly routine** and press **Refresh data**, then come back.")
        st.stop()
    by = {g["game_id"]: g for g in games}
    if not by:
        st.info("No games this week.")
        st.stop()
    c1, c2 = st.columns([4, 1], vertical_alignment="bottom")
    gid = c1.selectbox(f"Week {week}", list(by), format_func=lambda i: f"{nick(by[i]['away_team'])} at {nick(by[i]['home_team'])}", key=f"p_w_sim_{season}_{week}")
    g = by[gid]
    if c2.button("Play it", type="primary", width="stretch", icon=":material/sports_football:"):
        ss["w_sim"] = {"gid": gid, "seed": random.randrange(1, 2**31)}
    cur = ss.get("w_sim")
    if not cur or cur["gid"] != gid:
        st.info(f"Press **Play it** and GridSim plays {nick(g['away_team'])} at {nick(g['home_team'])} once, start to finish. "
                "Every time you press it, it is a different game.")
        st.stop()
    if ss.get("w_tape", {}).get("key") != (gid, cur["seed"]):
        with st.spinner("Playing the game… the first one takes a little while."):
            try:
                ss["w_tape"] = {"key": (gid, cur["seed"]), "tape": watch.simulate_tape(cfg, season, week, g["home_team"], g["away_team"], seed=cur["seed"], game=g)}
            except Exception as ex:
                st.error(f"That game could not be simulated ({type(ex).__name__}: {ex}).")
                st.stop()
    from gridsim.live import kickoff_utc
    common.field(dressed(ss["w_tape"]["tape"], season, week, kickoff_utc(g)), f"sim-{gid}-{cur['seed']}")
    st.caption("One made-up game out of the thousands GridSim plays for its numbers, so don't read it as a prediction.")
