"""Signals: Kalshi opportunity scanner (gridsim.scanner.scan), the current signals / watchlist, and the
signal ledger's live record. READ-ONLY: gridsim alerts, it never places orders."""
from __future__ import annotations

import datetime as dt

import polars as pl
import streamlit as st

import common

common.via_app(common.SIGNALS_PAGE)
import helpers
from gridsim import scanner
from gridsim.markets import kalshi_url

hr = common.hr
ss = st.session_state
s = common.settings()
cfg = common.cfg()

st.html('<div class="gs"><h1>Signals <span class="readonly">READ-ONLY</span></h1><p class="sub">Open Kalshi NFL '
        "markets vs the latest sims and the sportsbooks' lines, after fees, with liquidity and trust checks. gridsim "
        "<b>never places orders</b> and never uses exchange account keys — it only reads public prices and tells "
        "you.</p></div>")

sig_dir = cfg.resolve_path("signals")
ledger_p, graded_p = sig_dir / "ledger.csv", sig_dir / "graded.csv"

# ---- scan ----------------------------------------------------------------------------------------------
c1, c2 = st.columns([2, 3], vertical_alignment="center")
go = c1.button("Scan now", type="primary", width="stretch", icon=":material/radar:")
c2.caption(f"{'Current week' if s['week'] is None else 'Week ' + str(s['week'])} of {s['season']} · re-sims stale games "
           f"at {s['sims']:,} sims (sidebar) · no notifications are sent from here, and positions you hold are "
           "checked on **My positions**, not here. Can take several minutes.")
if go:
    with st.status("Scanning Kalshi markets …", expanded=True) as status:
        st.write("Pricing every upcoming game of the week against its sim (re-simulating games whose sim is "
                 f"older than {cfg.scanner['max_sim_age_hours']} h).")
        bar = st.progress(0.0, text="starting …")
        log = st.empty()
        try:
            with common.capture_output(log, keep_lines=8):
                # manual=True: a person asked, so the sportsbooks may be read outside the planned times (the price
                # check itself decides, inside the month's free lookups; this page never asks them anything)
                sigs = scanner.scan(cfg, s["season"], s["week"], notify_on=False, sims=s["sims"], verbose=True,
                                    progress=lambda f, t: bar.progress(min(max(f, 0.0), 1.0), text=t), manual=True)
            ss["signals_scan"] = {"ts": dt.datetime.now().strftime("%Y-%m-%d %H:%M"), "signals": sigs}
            strong = sum(x["confidence"] == "strong" for x in sigs)
            mod = sum(x["confidence"] == "moderate" for x in sigs)
            status.update(label=f"Scan done: {len(sigs)} candidates — {strong} strong, {mod} moderate, "
                                f"{len(sigs) - strong - mod} watchlist", state="complete", expanded=False)
        except Exception as e:
            status.update(label="Scan failed", state="error", expanded=True)
            st.error(f"Scan failed — {type(e).__name__}: {e}")


def _matchup_from_id(gid: str) -> str:
    parts = str(gid or "").split("_")
    return f"{parts[2]} @ {parts[3]}" if len(parts) >= 4 else str(gid or "")


def _link(x: dict) -> str | None:
    """The game's own Kalshi page (rebuilt from the contract code, so older rows with series-only links work too)."""
    u = x.get("url") or ""
    if u.count("/") >= 6:                       # already https://kalshi.com/markets/<series>/<slug>/<event>
        return u
    return kalshi_url(None, x.get("ticker")) or (u or None)


def _rows(sigs: list[dict]) -> list[dict]:
    out = []
    for x in sigs:
        out.append({"level": x.get("confidence"), "game": x.get("matchup") or _matchup_from_id(x.get("game_id")),
                    "contract": x.get("label"), "side": x.get("side"),
                    "edge": round(100 * float(x["edge"]), 1) if x.get("edge") not in (None, "") else None,
                    "price": round(100 * float(x["price"])) if x.get("price") not in (None, "") else None,
                    "depth": round(float(x["depth_dollars"])) if x.get("depth_dollars") not in (None, "") else None,
                    "why": x.get("reason"), "open": _link(x)})
    return out


ALERT = dict(fmt={"edge": "%+.1f", "price": "%.0f¢", "depth": "$%.0f"}, link={"open": "Kalshi ↗"}, sign=("edge",),
             nowrap=("level", "game"),
             hide={"depth": 2, "side": 3},
             labels={"edge": "lean"},
             help={"edge": "GridSim's own chance minus the cost, in points — the same number as the lean column in the "
                           "table above. The price check goes by GridSim alone.",
                   "depth": "Dollars offered at that price.", "why": "The price check's own notes."})

scan_res = ss.get("signals_scan")
source = None
if scan_res:
    current, source = scan_res["signals"], f"scan at {scan_res['ts']} (this session)"
elif ledger_p.exists():
    try:
        led = pl.read_csv(ledger_p, infer_schema_length=None)
        last = led["ts_utc"].max()
        current = list(led.filter(pl.col("ts_utc") == last).iter_rows(named=True))
        source = f"last scan in the ledger, {str(last)[:16].replace('T', ' ')} UTC"
    except Exception as e:
        current = []
        st.warning(f"Could not read the ledger ({e}).")
else:
    current = []

# ---- find edges: every game of the week, filtered your way ----------------------------------------------
st.markdown("#### Edges and leans this week")
wb = common.week_board(s["season"], s["week"])
all_rows = [r for g_ in wb["games"].values() for r in (g_.get("rows") or [])]
if not all_rows:
    st.info(common.board_empty_text(wb, "**Scan now** above"))
else:
    try:
        when = dt.datetime.fromisoformat(wb["ts_utc"]).astimezone().strftime("%a %b %d, %I:%M %p").replace(" 0", " ")
    except (TypeError, ValueError):
        when = "the last price check"
    st.caption(f"Kalshi's prices as of {when}, against the sims the scheduled price check uses. Every side of every "
               "contract is listed, not only the best one, so cheap long-shot sides are here too.")
    bk_line = common.books_caption(all_rows, wb.get("books_utc"))
    if bk_line != common.books_off_text():       # (when it is off, the section further down says so, once)
        st.caption(bk_line)
    f1, f2, f3, f4 = st.columns([4, 2, 2, 2], vertical_alignment="bottom")
    with f1:
        band = common.price_filter()
    matchups = ["All games"] + sorted({r["matchup"] for r in all_rows})
    gkey = common.keep("sig_game", "All games")
    if ss[gkey] not in matchups:
        ss[gkey] = "All games"
    game_f = f2.selectbox("Game", matchups, key=gkey)
    kinds = {"all": "All types", **common.MARKET_LABEL}
    kind = f3.selectbox("Type", list(kinds), format_func=kinds.get, key=common.keep("sig_kind", "all"))
    rate = {"lean": "Edges and GridSim's leans (🟢 🟡 🟠 ⚪)", "edge": "Edges after adjusting only (🟢 🟡 🟠)",
            "signal": "Passes every rule (🟢)", "all": "Everything"}
    rkey = common.keep("sig_rate", "lean")
    if ss[rkey] not in rate:
        ss[rkey] = "lean"
    rating_f = f4.selectbox("Show", list(rate), format_func=rate.get, key=rkey)
    want = {"lean": common.EDGE_RATINGS + ("lean",), "edge": common.EDGE_RATINGS, "signal": ("signal",),
            "all": tuple(common.RATING_LABEL)}[rating_f]
    shown = [r for r in all_rows if common.in_band(r, band) and (game_f == "All games" or r["matchup"] == game_f)
             and (kind == "all" or r["market"] == kind) and r["rating"] in want]
    # cleanest first; leans whose price you can really get before the ones with a catch
    shown.sort(key=lambda r: (scanner.RATING_RANK[r["rating"]], bool(r.get("hard")), -r["edge"] if r["rating"] != "lean" else 0,
                              -r["lean"]))
    st.caption(f"{len(shown)} of {len(all_rows)} sides match.")
    if shown:
        common.board(shown, game=True)
        common.books_note(shown)
    common.blend_note()
    if band == "under50":
        common.longshot_note(s["season"])
    missing = [f"{g_['matchup']} ({g_['note']})" for g_ in wb["games"].values() if g_.get("rows") is None]
    if missing:
        st.caption("Not listed: " + "; ".join(missing) + ".")

with st.expander("The alert list: what the last price check flagged", expanded=False):
    st.caption("The price check's own list (the best side of each contract only). It goes by **GridSim's own number "
               "alone** — the **lean** of the table above, not the adjusted edge — so where a note says “edge” or "
               "“EV” it means that lean. A contract that passes every rule here is what reaches your phone; in the "
               "table above the same contract can still be a ⚪ Lean, because 🟢 there needs an edge after adjusting. "
               "The price check also tests the lean with a questionable QB out and in, and re-simulates borderline "
               "games with more sims.")
    if source:
        st.caption(f"From the {source}.")
    if not current:
        st.info("No scan results yet — press **Scan now**.")
    else:
        live = [x for x in current if x.get("confidence") in ("strong", "moderate")]
        watch = [x for x in current if x.get("confidence") not in ("strong", "moderate")]
        if live:
            common.table(_rows(live), **ALERT)
        else:
            st.caption("Nothing passes every rule right now (lean, margin of error, depth, spread, volume, freshness, record).")
        st.markdown(f"##### Watchlist ({len(watch)})")
        st.caption(f"GridSim's lean is at least {100 * float(cfg.scanner['min_edge']):.0f} points but at least one rule "
                   "fails (shown under “why”) — including market types "
                   f"without a positive record yet (≥ {cfg.scanner['trust_min_graded']} graded games with positive CLV).")
        if watch:
            common.table(_rows(watch), height=460, **ALERT)

# ---- Kalshi against the sportsbooks: the last comparison's gaps and how such gaps have done ---------------
# (read from what the price check saved: signals/gaps.csv, gaps_graded.csv, the lookup notes; nothing is asked here)
FEW_GAMES = 30          # under this many graded games an average says nothing yet
GAP_LEVEL = {"flag": "Over the threshold, could be bought (🟡 🟢)", "thin": "Over the threshold, thin market (🟠)",
             "near": "Under the threshold (▫️)"}
GAP_SHORT = {"flag": "🟡 🟢 over the threshold", "thin": "🟠 over it, thin market", "near": "▫️ under the threshold"}
GAP_HELP = {
    "rating": "🟡 Unproven: the gap reached its threshold and enough was offered at that price. 🟢 Signal: the same, "
              "once the record below has earned trust. 🟠 Catch: reached it, but in a thin market. ▫️ Small: under "
              "the threshold.",
    "you buy": "What has to happen for the contract to pay $1.",
    "cost then": "Kalshi's price plus its fee at the comparison.",
    "cost now": "The same at the last price check. A dash: no price saved for it any more.",
    "Kalshi": "Kalshi's own chance then: the middle of its buy and sell price.",
    "sportsbooks": "The sportsbooks' fair chance then: their lines with their margin taken out.",
    "gap": "The sportsbooks' chance minus the cost, in points.",
    "catch": "Why to be careful with this row.",
    "open": "Opens this game's page on Kalshi in the browser. GridSim itself only reads prices.",
}
GAP_REC_HELP = {
    "games": "Finished games with at least one such gap. The many lines of one game are nearly one bet, so the "
             "averages here count each game once.",
    "contracts": "Contracts and sides, each counted once: the first time its gap was seen.",
    "won %": "How many of them won.", "needed %": "How many had to win to break even (the average cost).",
    "moved": "How far Kalshi's price moved toward the sportsbooks' number between the gap and kickoff, in cents per "
             "contract: Kalshi's last middle price before kickoff minus the price paid. Negative: it moved away.",
    "±": "The margin of error of that average (about two standard errors across games).",
    "after fee": "The same with Kalshi's fee taken off.",
    "vs books' close": "The sportsbooks' own last number before kickoff minus the cost, in cents: was the gap still "
                       "there by their closing line?",
    "P&L (units)": "Profit or loss if 1 unit had been put on every one of them, after fees.",
    "reading": "What the movement says so far.",
}


def _cents(x) -> float | None:
    return None if x is None else 100 * float(x)


def _gap_table(rows: list[dict], now_cost: dict, trust: dict) -> list[dict]:
    """The last comparison's gap rows (gaps.last_comparison) as table rows, rated in the board's own words."""
    out = []
    for r in rows:
        level, mt, thr = r.get("level"), r.get("market"), r.get("threshold")
        notes = [r["why"]] if r.get("why") else []
        if level == "flag":
            rating = "signal" if (trust.get(mt) or {}).get("trusted") else "unproven"
            if rating == "unproven":
                notes.append(f"no record yet on sportsbook gaps in {scanner.MARKET_WORD.get(mt, mt)} contracts")
        elif level == "thin":
            rating = "catch"
        else:
            rating = "small"
            notes.append("under the threshold" if thr is None
                         else f"under its threshold of {100 * float(thr):.1f} points")
        pct = lambda p: None if p is None else f"{100 * float(p):.0f}%"
        out.append({"rating": common.RATING_LABEL[rating], "game": r.get("matchup"),
                    "you buy": r.get("what") or r.get("label"), "cost then": _cents(r.get("cost")),
                    "cost now": _cents(now_cost.get((r.get("ticker"), r.get("side")))),
                    "Kalshi": pct(r.get("p_kalshi")), "sportsbooks": pct(r.get("p_books")), "gap": _cents(r.get("gap")),
                    "catch": "; ".join(notes), "open": r.get("url") or kalshi_url(None, r.get("ticker"))})
    return out


def _moved(row: dict) -> str:
    """What a record row's price movement says, in a few words."""
    clv, se = row.get("avg CLV"), row.get("avg CLV ±")
    if row["games"] < FEW_GAMES:
        return "too few to say"
    if clv is None:
        return "no closing prices saved"
    if se is None or abs(clv) <= 1.96 * se:
        return "no clear move"
    return "toward the sportsbooks" if clv > 0 else "away from the sportsbooks"


st.markdown("#### Kalshi against the sportsbooks")
st.caption("A second, outside price for every Kalshi contract, from about ten sportsbooks. Where Kalshi costs less "
           "than the sportsbooks' number there is a **gap**. A gap is a fact about two prices at one moment; whether "
           "such gaps pay is not known in advance, so GridSim writes every one down and grades it after the game.")
try:
    from gridsim import books as sportsbooks, gaps
    bset = common.books_settings()
    off = common.books_off_text()
    if off:
        st.info(off)
    else:
        st.caption(sportsbooks.status(cfg).get("message") or "")
    last = gaps.last_comparison(cfg)
    gap_trust = gaps.trust_table(cfg)
    min_gap = 100 * float(bset["min_gap"])
    if last.get("ts_utc"):
        n_games = last.get("games")
        st.markdown("##### The last comparison")
        head = (f"Both were read together at {common.clock(last['ts_utc'])}"
                + (f" ({n_games} game{'s' if n_games != 1 else ''} compared)" if n_games else "") + ". ")
        if last["rows"]:
            now_cost = {(r.get("ticker"), r.get("side")): r["cost"] for r in all_rows}
            st.caption(head + f"{len(last['rows'])} side{'s' if len(last['rows']) != 1 else ''} cost at least "
                       f"{min_gap:.0f} points less than the sportsbooks' number. A gap reaches its **threshold** at "
                       f"{min_gap:.0f} points plus an allowance for the method's own error and for how far the "
                       "sportsbooks disagree with each other. **Cost now** is from the last price check.")
            common.table(_gap_table(last["rows"], now_cost, gap_trust), help=GAP_HELP, link={"open": "Kalshi ↗"},
                         fmt={"cost then": "%.0f¢", "cost now": "%.0f¢", "gap": "%+.1f"}, sign=("gap",),
                         labels={"sportsbooks": common.BOOKS_HEAD}, split=("sportsbooks", "cost then", "cost now"),
                         right=("Kalshi", "sportsbooks"), nowrap=("rating", "game"), hide={"cost now": 2, "Kalshi": 3},
                         height=460 if len(last["rows"]) > 12 else None)
        else:
            st.caption(head + f"No side cost at least {min_gap:.0f} points less than the sportsbooks' number.")
    elif not off:
        st.caption("No comparison yet. GridSim compares the two when a price check reads the sportsbooks' lines and "
                   "Kalshi's prices together, which it does at set times before each kickoff.")
    rec = gaps.gap_record(cfg, s["season"])
    if rec:
        st.markdown("##### How such gaps have done")
        lines = []
        for lv in gaps.LEVELS:
            r = next((x for x in rec if x["level"] == lv and x["market"] == "all"), None)
            if r is None:
                continue
            g, clv, se = r["games"], r.get("avg CLV"), r.get("avg CLV ±")
            if g < FEW_GAMES:
                lines.append(f"- {GAP_LEVEL[lv]}: {g} game{'s' if g != 1 else ''} so far: too few to say.")
            elif clv is None:
                lines.append(f"- {GAP_LEVEL[lv]}: {g} games, but no closing prices were saved for them.")
            else:
                moe = None if se is None else 196 * se
                lines.append(f"- {GAP_LEVEL[lv]}: in {g} games Kalshi's price moved {abs(100 * clv):.1f}¢ "
                             f"{'toward' if clv >= 0 else 'away from'} the sportsbooks' number by kickoff"
                             + (f" (±{moe:.1f})" if moe is not None else "") + "."
                             + (" That is inside its margin of error: no clear move either way."
                                if moe is not None and abs(100 * clv) <= moe else ""))
        if lines:
            st.markdown("\n".join(lines))
        common.table([{"gaps": GAP_SHORT.get(r["level"], r["level"]),
                       "type": "All types" if r["market"] == "all" else common.MARKET_LABEL.get(r["market"], r["market"]),
                       "games": r["games"], "contracts": r["contracts"], "won %": r["won %"], "needed %": r["needed %"],
                       "moved": _cents(r.get("avg CLV")),
                       "±": None if r.get("avg CLV ±") is None else 196 * r["avg CLV ±"],
                       "after fee": _cents(r.get("CLV after fee")),
                       "vs books' close": _cents(r.get("vs sportsbooks' close")),
                       "P&L (units)": r["P&L (units)"], "reading": _moved(r)} for r in rec],
                     fmt={"won %": "%.0f", "needed %": "%.0f", "moved": "%+.1f¢", "±": "%.1f", "after fee": "%+.1f¢",
                          "vs books' close": "%+.1f¢", "P&L (units)": "%+.2f"},
                     sign=("moved", "after fee", "vs books' close", "P&L (units)"), help=GAP_REC_HELP,
                     split=("won %", "needed %", "after fee", "vs books' close", "P&L (units)"),
                     hide={"needed %": 2, "±": 2, "vs books' close": 2, "contracts": 3, "P&L (units)": 3})
        proven = ", ".join(f"{common.MARKET_LABEL[k].lower()} {gap_trust[k]['n']}" for k in common.MARKET_LABEL
                           if k in gap_trust)
        st.caption("**Moved** compares the price paid (Kalshi's buy price) with the middle of Kalshi's buy and sell "
                   "price at kickoff, so with no movement at all it comes out a little below zero. Each contract "
                   "counts once, the first time its gap was seen; a game counts once. An edge that stands on the "
                   f"sportsbooks' number is rated 🟢 only after {cfg.scanner['trust_min_graded']} graded games of "
                   "that type in which, for the gaps over their threshold, Kalshi's price moved toward the sportsbooks' number by more than the fee on average and buying them did not lose money"
                   + (f" (graded games so far: {proven})." if proven else "."))
    elif last.get("ts_utc"):
        st.caption("No graded gaps yet. A gap is graded after its game: did it win, and did Kalshi's price move "
                   "toward the sportsbooks' number by kickoff? Under "
                   f"{FEW_GAMES} graded games the answer will read: too few to say.")
except Exception as e:
    st.caption(f"(the sportsbook comparison could not be shown: {type(e).__name__}: {e})")

# ---- record --------------------------------------------------------------------------------------------
REC_HELP = {"avg CLV": "Closing-line value: how far Kalshi's price moved toward GridSim's side by kickoff, in dollars "
                       "per contract. Positive = the market came GridSim's way.",
            "P&L (units)": "Profit or loss if 1 unit had been put on every one of them, after fees.",
            "P&L (units, per game)": "Profit or loss with 1 unit per game (a game's contracts averaged), after fees.",
            "won %": "How many of them won.", "needed %": "How many had to win to break even (the average cost).",
            "graded": "Contracts with a result."}
st.markdown("#### Ledger record")
try:
    text = scanner.signals_report(cfg, s["season"])
    trust = scanner.trust_table(cfg)
except Exception as e:
    text, trust = "", {}
    st.error(f"Could not read the signal ledger — {type(e).__name__}: {e}")
rows, trust_line = helpers.parse_signals_report(text)
if rows:
    common.table([{"market": r["market"], "level": r["confidence"], "graded": r["n"], "won %": r["hit_pct"],
                   "avg CLV": r["avg_clv"], "P&L (units)": r["pnl"]} for r in rows],
                 fmt={"won %": "%.0f", "avg CLV": "%+.3f", "P&L (units)": "%+.2f"}, sign=("avg CLV", "P&L (units)"), help=REC_HELP)
else:
    st.caption(text or "no graded signals yet")
try:
    by_day = scanner.signals_by_day(cfg, s["season"])
except Exception as e:
    by_day = []
    st.caption(f"(by-day record unavailable: {e})")
if by_day:
    st.markdown("##### By the day the signal appeared")
    common.table(by_day, fmt={"hit %": "%.0f", "avg CLV": "%+.3f", "P&L (units)": "%+.2f"},
                 labels={"hit %": "won %"}, sign=("avg CLV", "P&L (units)"), help=REC_HELP)
    st.caption("Is it better to act on Tuesday or wait for Friday? Each signal counts once per day it was seen. Avg "
               "CLV = how far Kalshi's price moved toward GridSim's side by kickoff (positive = the market came your "
               "way). Watchlist items are included, so this builds up even before any market type is trusted.")
try:
    by_price = scanner.record_by_price(cfg, s["season"])
except Exception as e:
    by_price = []
    st.caption(f"(by-price record unavailable: {e})")
if by_price:
    st.markdown("##### By the price paid: long shots against favourites")
    common.table(by_price, fmt={"won %": "%.0f", "needed %": "%.0f", "avg CLV": "%+.3f", "P&L (units)": "%+.2f"},
                 sign=("avg CLV", "P&L (units)"), help=REC_HELP)
    st.caption("Did the cheap contracts GridSim leaned to hold up? **Won %** against **needed %** (the average cost: "
               "what had to win to break even). Each contract counts once; all confidence levels and model versions "
               "are counted together, so read it as a rough guide until there are many games.")
if trust:
    st.markdown("##### Trust by market type")
    common.table([{"market": k, "graded games": v["n"], "contracts": v.get("contracts"), "avg CLV": v["avg_clv"],
                   "P&L (units, per game)": v["pnl"],
                   "status": "trusted" if v["trusted"] else "watchlist"} for k, v in trust.items()],
                 fmt={"avg CLV": "%+.3f", "P&L (units, per game)": "%+.2f"}, sign=("avg CLV", "P&L (units, per game)"),
                 help=REC_HELP)
st.caption(f"A market type may alert only after {cfg.scanner['trust_min_graded']} graded games with positive average "
           "closing-line value and non-negative P&L. A game counts once per market type — its many spread or total "
           "lines are nearly the same bet, and a contract seen at every 30-minute price check is still one signal "
           "(so this table's P&L averages a game's contracts and is smaller than the Ledger record's total). "
           "Signals are graded automatically after the games (or with **Grade** on the Weekly routine page).")

if graded_p.exists():
    try:
        g_rows = list(pl.read_csv(graded_p, infer_schema_length=None).iter_rows(named=True))
        pnl_fig, clv_fig = common.signal_history_figures(g_rows)
        c1, c2 = st.columns(2)
        with c1:
            st.markdown("##### Cumulative P&L (flat 1 unit)")
            st.plotly_chart(pnl_fig, theme=None, config=hr.PLOTLY_CONFIG)
        with c2:
            st.markdown("##### Average closing-line value")
            st.plotly_chart(clv_fig, theme=None, config=hr.PLOTLY_CONFIG)
    except Exception as e:
        st.warning(f"Could not chart graded signals ({e}).")
else:
    st.caption("P&L and CLV charts appear once `signals/graded.csv` exists (after the first graded week).")
