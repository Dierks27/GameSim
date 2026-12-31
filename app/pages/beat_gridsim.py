"""Beat GridSim: pick winners before kickoff, long shots are worth more. No money: see gridsim/pickem.py for the rules."""
from __future__ import annotations

import datetime as dt
import time

import streamlit as st

import common

common.via_app(common.PICKEM_PAGE)
from gridsim import pickem as pk
from gridsim import watch
from gridsim.live import kickoff_utc

hr = common.hr
e = hr.esc
ss = st.session_state
s = common.settings()
cfg = common.cfg()
nick = common.nick


def kick(g: dict) -> str:
    return common.clock(kickoff_utc(g)) or "time not set"


def pts(n: int) -> str:
    return f"{n} pt{'' if n == 1 else 's'}"


st.html(f"""<style>
.gs .bg-row {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 10px; margin: 4px 0 10px; }}
.gs .bg-p {{ background: var(--surface); border: 1px solid var(--border); border-radius: 14px; padding: 10px 14px; }}
.gs .bg-p.me {{ border-color: var(--home); box-shadow: 0 0 0 1px var(--home); }}
.gs .bg-p .nm {{ font-weight: 650; font-size: 15px; overflow-wrap: anywhere; }}
.gs .bg-p .pt {{ font-size: 30px; font-weight: 750; line-height: 1.15; }}
.gs .bg-p .pt small {{ font-size: 13px; font-weight: 400; color: var(--muted); }}
.gs .bg-p .sub2 {{ color: var(--ink2); font-size: 12.5px; }}
.gs .bg-say {{ background: var(--raised); border: 1px solid var(--border); border-radius: 14px; padding: 10px 14px; font-size: 15px; margin: 2px 0 10px; }}
.gs .bg-g {{ display: flex; justify-content: space-between; gap: 8px; font-size: 13px; color: var(--muted); }}
.gs .bg-rev {{ font-size: 13.5px; color: var(--ink2); margin: 0; }}
.gs .bg-ok {{ color: #0ca30c; font-weight: 650; }} .gs .bg-no {{ color: #d9534f; font-weight: 650; }}
.gs .bg-tr {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap: 10px; }}
.gs .bg-t {{ background: var(--surface); border: 1px solid var(--border); border-radius: 14px; padding: 10px 14px; }}
.gs .bg-t .ic {{ font-size: 28px; }} .gs .bg-t.off {{ opacity: .55; filter: grayscale(1); }}
.gs .bg-sc {{ display: grid; grid-template-columns: auto minmax(0, 1fr) auto auto; gap: 3px 9px; align-items: center; margin: 2px 0 6px; }}
.gs .bg-sc i {{ width: 9px; height: 26px; border-radius: 3px; }}
.gs .bg-sc b {{ font-size: 17px; overflow-wrap: anywhere; }} .gs .bg-sc em {{ font: 750 25px/1.15 inherit; font-style: normal; font-weight: 750; font-size: 25px; font-variant-numeric: tabular-nums; text-align: right; min-width: 1.4em; }}
.gs .bg-sc .lose {{ opacity: .55; }}
.gs .bg-to {{ display: inline-flex; gap: 3px; }} .gs .bg-to u {{ width: 11px; height: 4px; border-radius: 2px; background: var(--muted); opacity: .3; }} .gs .bg-to u.on {{ background: #ffd84d; opacity: 1; }}
.gs .bg-live {{ color: #ff6b6b; font-weight: 700; }}
[class*="st-key-pk_"] button {{ min-height: 62px; border-radius: 12px; }}
[class*="st-key-pk_"] button p {{ font-size: 15px; line-height: 1.25; }}
{"".join(f'[class*="st-key-pk_"][class*="_t{t}"] button {{ border-left: 9px solid {c}; }} [class*="st-key-pk_"][class*="_t{t}_on"] button {{ background: {c}; border-color: {c}; color: #fff; }}' for t, (_, _, c, _) in common.TEAM_LOOK.items())}
</style>""")
common.page_header("Beat GridSim", "Pick the winners before kickoff. Long shots are worth more points. No money, just "
                                   "bragging rights.")

try:
    season, week, games = common.slate(s["season"], s["week"])
except Exception as ex:
    st.error(f"Could not load the schedule ({ex}). Open **Weekly routine** and press **Refresh data**, then come back.")
    st.stop()
try:
    doc = pk.load(cfg)
except pk.Unreadable as ex:
    st.error(f"The file with your picks cannot be read, so nothing is shown and nothing is changed: {ex}. "
             "*Settings → Your data* can bring it back from a backup.")
    st.stop()


# ---- the players --------------------------------------------------------------------------------------------------

def join(first: bool) -> None:
    with st.form("bg_join" if first else "bg_add", clear_on_submit=True, border=first):
        name = st.text_input("What should we call you?" if first else "Name", max_chars=pk.MAX_NAME, key="bg_name1" if first else "bg_name2")
        icon = st.radio("Pick your badge", pk.ICONS, horizontal=True, key="bg_icon1" if first else "bg_icon2")
        if st.form_submit_button("Let's play" if first else "Join the game", type="primary"):
            try:
                ss["bg_new"] = pk.add_player(cfg, name, icon)["id"]      # (chosen at the top of the next run)
            except ValueError as err:
                st.error(str(err))
            else:
                st.rerun()


RULES = f"""
- **Pick the winner** of any game before it kicks off. Change your mind as often as you like until then.
- **The bigger the long shot, the bigger the points.** An 80% favorite is worth {pk.points_for(.8)}, a coin flip
  {pk.points_for(.5)}, a 30% underdog {pk.points_for(.3)} and a 10% miracle {pk.points_for(.1)}. A wrong pick costs nothing.
- **Over a season no side is the easy one.** Favorites pay small and often, underdogs big and rarely, and it evens out. To
  pull ahead you have to be right about something.
- **One double a week.** Press 💥 on the pick you like best and it counts twice.
- **You play against** 🤖 **GridSim**, which picks whoever wins more of its simulations, and 🏦 **The Market**, which picks the
  betting favorite. Each doubles one game a week too. They only play the games that you, or somebody at the table, picked.
- **GridSim's pick stays hidden until you have made yours.** No peeking.
- **Points are fixed when you pick.** A tie counts for nobody. Results come in by themselves once GridSim has the final score.
"""

if not doc["players"]:
    a, b = st.columns([3, 4])
    with a:
        join(True)
    with b:
        st.markdown("##### How it works")
        st.markdown(RULES)
    st.stop()

# ---- the live scoreboard ------------------------------------------------------------------------------------------


@st.cache_data(ttl=60, show_spinner=False)
def _season_games(season: int) -> list[dict]:
    import polars as pl

    from gridsim.data import load_schedules
    return load_schedules(common.cfg()).filter(pl.col("season") == season).to_dicts()


def unscored(now: dt.datetime) -> list[dict]:
    """The games of the whole season (another week may be on screen) that the live feed can tell something about: on now,
    about to start, or over but not in the schedule yet."""
    return [g for g in _season_games(season) if g.get("home_score") is None and (ko := kickoff_utc(g))
            and ko - dt.timedelta(minutes=90) < now < ko + dt.timedelta(days=3)]


def feed(now: dt.datetime) -> dict:
    """{game_id: live row}; {} when nothing is on or the feed does not answer (the page then works without it). Never
    waits long: a connection that hangs must not hold up every tap."""
    ask = unscored(now)
    if not ask:
        return {}
    try:
        return pk.live_rows(ask + sched, watch.scoreboard_soon())
    except watch.LiveUnavailable:
        return {}


def picture(rows: dict, now: dt.datetime) -> dict:
    """What the page was drawn with: how far every game is, and the score of the ones that are over."""
    out = {}
    for g in sched + unscored(now):
        r = rows.get(g["game_id"])
        x = pk.stage(g, r, now)
        out[g["game_id"]] = (x, r["home_score"], r["away_score"]) if x == "post" and r else (x,)
    return out


now = dt.datetime.now(dt.timezone.utc)
sched = games                                      # as the schedule has them; `games` also has the finals of the live feed
rows = feed(now)
drawn = picture(rows, now)
games = pk.with_finals(sched, rows)
at_stage = {k: [g for g in games if drawn[g["game_id"]][0] == k] for k in ("pre", "in", "late", "off", "post")}
on_now = at_stage["in"]

ids = [p["id"] for p in doc["players"]]
label = {p["id"]: f"{p.get('icon', '')} {p['name']}" for p in doc["players"]}
want = ss.pop("bg_new", None) or (ss.get("p_bg_me") if ss.get("p_bg_me") in ids else st.query_params.get("player"))
if want in ids:
    ss["p_bg_me"] = want
elif len(ids) == 1:
    ss["p_bg_me"] = ids[0]
else:                                              # (a phone or a new window: ask, so nobody picks for somebody else)
    ss.pop("p_bg_me", None)
c1, c2 = st.columns([5, 1], vertical_alignment="bottom")
with c1:
    if len(ids) > 1:
        st.radio("Who is picking?", ids, format_func=label.get, horizontal=True, key="p_bg_me", index=None)
with c2:
    with st.popover("Players", icon=":material/person_add:", width="stretch"):
        st.markdown("**Add a player**")
        join(False)
        st.markdown("**Change a player**")
        who = st.selectbox("Player", ids, format_func=label.get, key="bg_edit")
        new_name = st.text_input("New name", max_chars=pk.MAX_NAME, key="bg_rename")
        if st.button("Rename", key="bg_do_rename"):
            try:
                pk.rename_player(cfg, who, new_name)
            except ValueError as err:
                st.error(str(err))
            else:
                st.rerun()
        sure = st.checkbox("Remove this player with all their picks. This cannot be undone.", key=f"bg_sure_{who}")
        if st.button("Remove", key="bg_do_remove", disabled=not sure):
            pk.remove_player(cfg, who)
            st.rerun()
me_id = ss.get("p_bg_me")
if me_id not in ids:
    st.info("Tap your name to see your picks.")
    st.stop()
if len(ids) > 1 and st.query_params.get("player") != me_id:
    st.query_params["player"] = me_id              # so that a reload keeps the same player

# ---- the numbers --------------------------------------------------------------------------------------------------


@st.cache_data(ttl=120, show_spinner=False)
def _chances(season: int, week: int, stamp: str) -> dict:
    return pk.chances(common.cfg(), season, week, common.slate(season, week)[2])


try:
    ch = _chances(season, week, cfg.hash)
except Exception:                                  # (no line and no simulation: the page still shows the score)
    ch = {}
open_games = at_stage["pre"]
try:
    pk.note_week(cfg, games, ch, now)
    doc = pk.load(cfg)
except OSError as ex:
    st.warning(f"GridSim could not save to the data folder just now ({type(ex).__name__}); your picks may not be kept.")


tab = pk.score(doc, pk.with_finals(_season_games(season), rows), season)
me = next(p for p in tab["players"] if p["id"] == me_id)
mine = {gid: d.get(me_id) for gid, d in doc["picks"].items() if d.get(me_id)}
wkey = f"{season}-{week:02d}"
double = (doc["doubles"].get(wkey) or {}).get(me_id)

# Results since the last visit. When the page redrew itself (a game ended) nobody may be looking: what it said stays, with
# the new ones added, and counts as told only once somebody taps something.
by_itself = ss.pop("bg_auto", False)
told = ss.setdefault("bg_told", {}).setdefault(me_id, [])
fresh = pk.news(doc, me)
fresh_ids = {r["game_id"] for r in fresh}
if by_itself:
    fresh = [r for r in me["results"] if r["won"] is not None and (r["game_id"] in fresh_ids or r["game_id"] in told)]
    fresh_ids = {r["game_id"] for r in fresh}
elif fresh:
    pk.mark_seen(cfg, me_id, list(fresh_ids))
ss["bg_told"][me_id] = list(fresh_ids)
if fresh:
    won = [r for r in fresh if r["won"] is True]
    got = sum(r["got"] for r in won)
    big = max(won, key=lambda r: r["got"], default=None)
    head = f"**{len(won)} of {len(fresh)} right since your last visit: +{pts(got)}.**"
    if big and (big["p"] <= pk.UPSET or big["double"]):
        head += f" {'💥 Your double on the ' if big['double'] else '😱 You called the '}{nick(big['team'])}: +{big['got']}!"
        if big["game_id"] not in told:
            st.balloons()
    (st.success if won else st.info)(head + ("" if won else " Shake it off."))

st.html(f'<div class="gs"><div class="bg-say">🤖 <b>GridSim:</b> {e(pk.banter(tab, me))}</div></div>')


def streak(n: int) -> str:
    return f" · 🔥 {n} in a row" if n >= 3 else f" · 🧊 {-n} misses in a row" if n <= -3 else ""


cards = "".join(
    f'<div class="bg-p{" me" if p["id"] == me_id else ""}"><div class="nm">{"🥇" if i == 0 and tab["final"] else ""} {e(p.get("icon", ""))} '
    f'{e(p["name"])}</div><div class="pt">{p["points"]} <small>points</small></div><div class="sub2">{p["right"]} right, '
    f'{p["wrong"]} wrong{e(streak(p["streak"]))}</div></div>' for i, p in enumerate(tab["players"]))
st.html(f'<div class="gs"><div class="bg-row">{cards}</div></div>')

t_pick, t_table, t_trophy, t_rules = st.tabs([f"Week {week} picks", "Season so far", "Trophies", "How it works"])

# ---- picking ------------------------------------------------------------------------------------------------------


def do(fn, *a) -> None:
    try:
        fn(*a)
    except (ValueError, OSError) as err:
        ss["bg_err"] = str(err) if isinstance(err, ValueError) else f"Could not save that ({type(err).__name__}). Try again."


def score_html(g: dict, r: dict | None) -> str:
    """The two teams with their score, who has the ball, and the timeouts left while the game is on."""
    H, A = g["home_team"], g["away_team"]
    live = bool(r and r["state"] == "in")
    hs, as_ = (r["home_score"], r["away_score"]) if live else (g.get("home_score"), g.get("away_score"))
    if hs is None:
        return f'<div class="gc-teams">{e(nick(A))} @ {e(nick(H))}</div>'
    left, out = (r.get("timeouts") or [None, None]) if live else [None, None], ""
    for t, n, other, to in ((A, as_, hs, left[1]), (H, hs, as_, left[0])):
        lose = ' class="lose"' if n < other and not live else ""
        lights = "" if to is None else (f'<span class="bg-to" title="{to} timeouts left">' + "".join(f'<u{" class=on" if i < to else ""}></u>' for i in range(3)) + "</span>")
        ball = " 🏈" if live and r.get("possession") == t else ""
        out += (f'<i style="background:{common.TEAM_LOOK.get(t, (t, "", "#3A5A8C", ""))[2]}"></i><b{lose}>{e(nick(t))}{ball}</b>'
                f"<span>{lights}</span><em{lose}>{n}</em>")
    return f'<div class="bg-sc">{out}</div>'


def pick_line(g: dict, r: dict | None) -> str:
    """How your pick is doing, or how it ended."""
    x = next((x for x in me["results"] if x["game_id"] == g["game_id"]), None)
    if x is None:
        return '<span class="muted">You did not pick this one.</span>'
    boom = " 💥" if x["double"] else ""
    if x["won"] is None:
        what = f'<b>{e(nick(x["team"]))}</b> for {pts(x["points"])}{boom}'
        if not r or r["state"] != "in":
            return f"Your pick: {what}"
        d = (r["home_score"] - r["away_score"]) * (1 if x["team"] == g["home_team"] else -1)
        return (f'<span class="bg-ok">▲ Ahead:</span> {what}' if d > 0 else f'<span class="bg-no">▼ Behind:</span> {what}' if d < 0
                else f"Tied: {what}")
    if x["won"] == "tie":
        return "A tie: no points for anybody."
    return (f'<span class="bg-ok">✔ {e(nick(x["team"]))}: +{x["got"]}{boom}</span>' if x["won"]
            else f'<span class="bg-no">✘ {e(nick(x["team"]))}</span>')


def started_card(g: dict, r: dict | None) -> None:
    """A game that has kicked off: the score, how your pick is doing, what the others have, and the way to the field."""
    gid = g["game_id"]
    x = pk.stage(g, r)
    if x == "off":
        left, right = e(r.get("detail") or "Postponed"), ""
    elif x == "post":
        left, right = e(r["detail"]) if r and r.get("detail") else "Final", e(kick(g))
    elif r and r["state"] == "in":
        left, right = f'<span class="bg-live">● {e(r["detail"] or "On now")}</span>', e(r.get("down_distance") or "")
    else:
        left, right = "Not started yet" if r and r["state"] == "pre" else "Kicked off, no score yet", e(kick(g))
    st.html(f'<div class="gs"><div class="bg-g"><span>{left}</span><span>{right}</span></div>{score_html(g, r)}'
            f'<p class="bg-rev">{pick_line(g, r)}</p><p class="bg-rev">{others(gid)}</p></div>')
    if r and r["state"] in ("in", "post") and st.button("Watch on the field" if r["state"] == "in" else "Watch it again", key=f"w_{gid}",
                                                        icon=":material/stadium:", width="stretch"):
        ss["p_w_mode"], ss["p_w_live"] = "Live games", r["espn_id"]
        st.switch_page(common.WATCH_PAGE)


def grid(which: list[dict], draw) -> None:
    for i in range(0, len(which), 2):
        for col, g in zip(st.columns(2), which[i:i + 2]):
            with col, st.container(border=True):
                draw(g)


def others(gid: str) -> str:
    """What everybody else picked (shown once you have picked, or the game has started)."""
    out = []
    for b in (pk.GRIDSIM, pk.MARKET):
        x = pk.bot_pick(b, doc["bots"].get(gid))
        out.append(f'{pk.BOTS[b]["icon"]} {e(nick(x["team"]))} {100 * x["own"]:.0f}%' if x else f'{pk.BOTS[b]["icon"]} no pick yet')
    for p in doc["players"]:
        x = (doc["picks"].get(gid) or {}).get(p["id"])
        if p["id"] != me_id and x:
            out.append(f'{e(p.get("icon", ""))} {e(nick(x["team"]))}')
    return " · ".join(out)


with t_pick:
    if ss.get("bg_err"):
        st.error(ss.pop("bg_err"))
    n_open, n_done = len(open_games), sum(g["game_id"] in mine for g in games)
    left = [g for g in open_games if g["game_id"] not in mine]
    first = min((kickoff_utc(g) for g in open_games if kickoff_utc(g)), default=None)
    if open_games:
        st.progress(n_done / max(len(games), 1), text=f"{n_done} of {len(games)} picked"
                    + (f" · {len(left)} still open to you" if left else " · all set")
                    + (f" · next kickoff {common.clock(first)}" if first else "")
                    + (" · 💥 double used" if double else " · 💥 double still to use"))
    else:
        st.caption("Every game of this week has kicked off. The next week opens here once this one is finished; earlier weeks are "
                   "under *Settings → Week* on the left.")
    by_time = lambda g: (str(g.get("gameday")), str(g.get("gametime")), g["game_id"])  # noqa: E731
    soon = any(ko and now < ko < now + dt.timedelta(hours=12) for ko in map(kickoff_utc, open_games))
    every = 15 if on_now else 60 if soon or unscored(now) else 300 if at_stage["pre"] else None   # (left open overnight, it wakes up too)

    @st.fragment(run_every=every)
    def live_board() -> None:
        """The games that are on. Only this part refreshes; a game that starts, ends or gets another final score redraws
        the page once (and never twice within seconds, whatever the feed says)."""
        t = dt.datetime.now(dt.timezone.utc)
        fresh_rows = feed(t)
        if picture(fresh_rows, t) != drawn and time.monotonic() - ss.get("bg_redrawn", -9.0) > 4:
            ss["bg_redrawn"], ss["bg_auto"] = time.monotonic(), True
            st.rerun()
        if not on_now:
            return
        st.markdown(f"##### 🔴 On now: {len(on_now)} game{'' if len(on_now) == 1 else 's'}")
        if any((fresh_rows.get(g["game_id"]) or {}).get("state") == "in" and g["game_id"] in doc["picks"] for g in on_now):
            if_now = {p["id"]: p["points"] for p in pk.score(doc, pk.with_finals(_season_games(season), fresh_rows, now_too=True), season)["players"]}
            gain = " · ".join(f"{p.get('icon', '')} {p['name']} +{if_now[p['id']] - p['points']}" for p in tab["players"])
            st.caption(f"If they all ended right now: {gain}")
        grid(sorted(on_now, key=by_time), lambda g: started_card(g, fresh_rows.get(g["game_id"])))

    live_board()

    def open_card(g: dict) -> None:
        gid, H, A = g["game_id"], g["home_team"], g["away_team"]
        cur, c = mine.get(gid), ch.get(gid) or {}
        place = "neutral site" if g.get("location") == "Neutral" else f"at {common.TEAM_LOOK.get(H, (H, H))[1]}"
        st.html(f'<div class="gs"><div class="bg-g"><span>{e(kick(g))}</span><span>{e(place)}</span></div></div>')
        if c.get("mkt") is None:
            st.html(f'<div class="gs"><div class="gc-teams">{e(nick(A))} @ {e(nick(H))}</div><p class="bg-rev">No line for '
                    "this game yet, so it has no points. It opens as soon as there is one.</p></div>")
            if cur:
                st.caption(f"Your pick: **{nick(cur['team'])}** for {pts(cur['points'])}")
            return
        for bc, team, p in zip(st.columns(2), (A, H), (1 - c["mkt"], c["mkt"])):
            on = bool(cur) and cur["team"] == team
            worth = (cur["points"] if on else pk.points_for(p)) * (2 if on and double == gid else 1)
            bc.button(f"{'✔ ' if on else ''}**{nick(team)}**  \n{pts(worth)}", key=f"pk_{gid}_t{team}{'_on' if on else ''}",
                      width="stretch", on_click=do, args=(pk.pick, cfg, me_id, g, None if on else team, c),
                      help="Tap again to take your pick back" if on else f"{100 * p:.0f}% according to the market")
        if cur:
            r1, r2 = st.columns([3, 2], vertical_alignment="center")
            r1.html(f'<div class="gs"><p class="bg-rev">{others(gid)}</p></div>')
            r2.button("💥 Doubled" if double == gid else "💥 Double it", key=f"dbl_{gid}", width="stretch",
                      type="primary" if double == gid else "tertiary", on_click=do,
                      args=(pk.set_double, cfg, me_id, g, games), help="One pick a week counts twice")
        else:
            ready = pk.bot_pick(pk.GRIDSIM, doc["bots"].get(gid))
            st.html(f'<div class="gs"><p class="bg-rev muted">🤖 {"GridSim has picked. Make yours to see it." if ready else "GridSim is still thinking about this one."}</p></div>')

    card = lambda g: started_card(g, rows.get(g["game_id"]))  # noqa: E731
    if open_games and len(open_games) < len(games):
        st.markdown("##### Still to come")
    grid(sorted(open_games, key=by_time), open_card)
    if at_stage["late"]:
        st.markdown("##### Waiting for the final score")
        st.caption("Live scores are not available right now. The results come in with the next data update.")
        grid(sorted(at_stage["late"], key=by_time), card)
    if at_stage["off"]:
        st.markdown("##### Postponed or called off")
        grid(sorted(at_stage["off"], key=by_time), card)
    if at_stage["post"]:
        st.markdown("##### Finished")
        grid(sorted(at_stage["post"], key=by_time, reverse=True), card)

# ---- the season ---------------------------------------------------------------------------------------------------
with t_table:
    if not tab["in_play"]:
        st.info(f"No picks in {season} yet. Make one and the season starts.")
    else:
        common.table([{"": f"{p.get('icon', '')} {p['name']}", "points": p["points"], "right": p["right"], "wrong": p["wrong"],
                       "right %": 100 * p["right"] / (p["right"] + p["wrong"]) if p["right"] + p["wrong"] else None,
                       "weeks won": p["weeks_won"], "best streak": p["best_streak"], "underdogs hit": p["upsets"],
                       "best pick": f"{nick(p['best']['team'])} +{p['best']['got']}" if p["best"] else None}
                      for p in tab["players"]], fmt={"right %": "%.0f"}, hide={"best streak": 3, "underdogs hit": 3, "best pick": 2},
                     help={"weeks won": "Most points in a week once all its games are finished (shared when level).",
                           "underdogs hit": f"Right picks on a team the market gave {100 * pk.UPSET:.0f}% or less."})
        st.caption(f"{tab['final']} of {tab['in_play']} games in play are finished. A game is in play when somebody at the table picked it.")
        names = {p["id"]: p["name"] for p in tab["players"]}
        week_rows = [{"week": wk, "games": f"{w['final']}/{w['games']}",
                 "winner": " & ".join(names[i] for i in w["winners"]) if w["winners"] else ("nobody" if w["done"] else "not over yet"),
                 **{i: w["points"][i] for i in names}} for wk, w in sorted(tab["weeks"].items(), reverse=True)]
        st.markdown("##### Week by week")
        short = {p["id"]: f"{p.get('icon', '')} {p['name']}" if len(names) < 5 else f"{p.get('icon', '')} {p['name'].split()[0][:7]}" for p in tab["players"]}
        common.table(week_rows, labels=short, help=names, split=tuple(names))
        if me["results"]:
            st.markdown(f"##### {me['name']}'s picks")
            common.table([{"week": r["week"], "pick": f"{nick(r['team'])} over {nick(r['opp'])}{' 💥' if r['double'] else ''}",
                           "chance": 100 * r["p"], "worth": r["points"],
                           "result": "✔" if r["won"] is True else "tie" if r["won"] == "tie" else "✘" if r["won"] is False else "to play",
                           "points": r["got"] if r["won"] is not None else None} for r in reversed(me["results"])],
                         fmt={"chance": "%.0f%%"}, height=420,
                         help={"chance": "What the market gave the team when the pick was made."})

with t_trophy:
    have = set(me["trophies"])
    st.caption(f"{me['name']}: {len(have)} of {len(pk.TROPHIES)}. They count for the {season} season.")
    st.html('<div class="gs"><div class="bg-tr">' + "".join(
        f'<div class="bg-t{"" if k in have else " off"}"><div class="ic">{ic}</div><b>{e(t)}</b><div class="sub2 muted">{e(d)}</div></div>'
        for k, ic, t, d in pk.TROPHIES) + "</div></div>")

with t_rules:
    st.markdown(RULES)
