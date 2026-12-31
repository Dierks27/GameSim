"""Game tapes for the Watch page: one game as a list of plays the 3D viewer can draw, from three sources.

  tape_pbp       a finished game, from the cached nflverse play-by-play                        (mode "replay")
  live_tape      a game going on now (or just finished), from ESPN's public site API           (mode "live")
  simulate_tape  ONE game of GridSim's own engine, recorded play by play                       (mode "sim")

All three give the same dict: {mode, live, final, title, sub, home, away, plays}. In a play:
  x0 / x1 / xc  yards from the HOME team's goal line (home always attacks toward 100, away toward 0; -9..109 allowed)
  x1            where the ball is dead, penalties walked off = the next line of scrimmage. Exception: a ball that dies
                where nobody ran (touchback, kick out of bounds, missed field goal): x1 stays there and the next play
                simply starts somewhere else, so the viewer never draws a return that did not happen
  xc            pass: caught / picked off / incomplete there; kick: comes down there; kind "fumble": the ball came loose
  turnover      a giveaway (interception, lost fumble, muffed kick), not a failed fourth down
  hs / as / xp  the try after a touchdown is folded into the touchdown play

nflverse and ESPN both carry the league's own gamebook sentence, so one text reader serves both. ESPN's site API is
undocumented: every field is treated as optional, and a play that cannot be read becomes a "note".
Network: only _http_get, only GET, only site.api.espn.com.
"""
from __future__ import annotations

import copy
import datetime as dt
import gzip
import json
import math
import re
import threading
import time
import urllib.request
import zlib
from statistics import NormalDist

import polars as pl

from .config import Config
from .engine import KNEELS, PENS, PENY, SPIKES, TWOA, TWOC, XPM, GameSim
from .live import ET
from .markets import ODDS_NAMES
from .pools import K_COMP, K_INC, K_RUN, K_SACK, K_SCR

TEAMS = {ab: {"abbr": ab, "name": full.rsplit(" ", 1)[1], "city": full.rsplit(" ", 1)[0]} for full, ab in ODDS_NAMES.items()}
# other spellings of a team (gamebook text, ESPN, older seasons) -> ours
ALIAS = {"BLT": "BAL", "ARZ": "ARI", "CLV": "CLE", "HST": "HOU", "LAR": "LA", "STL": "LA", "SL": "LA", "WSH": "WAS",
         "JAC": "JAX", "OAK": "LV", "SD": "LAC"}
PLAY_KEYS = ("id", "q", "clock", "off", "kind", "x0", "x1", "xc", "side", "down", "togo", "good", "td", "safety",
             "turnover", "xp", "who", "text", "hs", "as", "wp", "to")
SCRIMMAGE = ("run", "pass", "incomplete", "sack", "interception", "fumble", "punt", "field_goal", "kneel", "spike", "penalty")
DIR = {"h": 1, "a": -1}
OTHER = {"h": "a", "a": "h"}


def _ab(a: str | None) -> str:
    a = (a or "").upper()
    return ALIAS.get(a, a)


def _team(ab: str) -> dict:
    return dict(TEAMS.get(ab) or {"abbr": ab, "name": ab, "city": ab})


def _clamp(x: float | None) -> float | None:
    return None if x is None else round(min(max(float(x), -9.0), 109.0), 1)


def _round(week: int | None, post: bool, season: int) -> str:
    """'Week 16', or the playoff round (nflverse numbers the playoffs on from the regular season)."""
    if not post or not week:
        return f"Week {week}" if week else ""
    first = 19 if season >= 2021 else 18
    return {0: "Wild card round", 1: "Divisional round", 2: "Conference championship"}.get(week - first, "Super Bowl")


def _tape(mode: str, home: str, away: str, sub: str, plays: list[dict], live: bool = False, final: bool = True) -> dict:
    h, a = _team(home), _team(away)
    return {"mode": mode, "live": live, "final": final, "title": f"{a['name']} at {h['name']}", "sub": sub,
            "home": h, "away": a, "plays": plays}


# --------------------------------------------------------------------------------------
# Reading the gamebook sentence (nflverse `desc` and ESPN `text`)
# --------------------------------------------------------------------------------------
# "T.DeVito", "Ma.Wilson", "A.St. Brown", "K.Van Noy", "J.Croskey-Merritt"
NAME = (r"[A-Z][A-Za-z'’]{0,3}\.\s?(?:(?:St\.|Van|Von|De|La|Le|Del|Dos)\s)?[A-Z][\w'’\-]+"
        r"(?:\s(?:Jr\.|Sr\.|II|III|IV)(?=[\s,.)\]]|$))?")
SPOT = r"(?:([A-Z]{2,3}) (-?\d{1,2})|50)(?!\d)"
_RE_SPOT = re.compile(r"\b(?:to|at) " + SPOT)
_RE_NAME = re.compile(NAME)
_RE_TRY = re.compile(r"TWO-POINT CONVERSION ATTEMPT|DEFENSIVE TWO-POINT|" + NAME + r" extra point")
_RE_ALIAS = re.compile(r"\b(" + "|".join(ALIAS) + r")\b(?=[ -][\dA-Z-])")
_RE_KICK = re.compile(r"kicks (onside )?(-?\d+) yards? from " + SPOT + r" to (?:landing zone to )?(?:(end zone)|" + SPOT + ")")
_RE_PUNT = re.compile(r"punts (-?\d+) yards? to (?:(end zone)|" + SPOT + ")", re.I)
_RE_RECOV = re.compile(r"recovered by ([A-Z]{2,3})(?:-| at|\b)", re.I)
_RE_RUN = re.compile(r"\b(left|right) (?:end|tackle|guard)\b|up the middle|scrambles|FUMBLES|tackled in End Zone|\bfor (?:-?\d+ yards?|no gain)")
# ESPN swaps some scoring plays' sentence for its scoring summary: "Tyler Allgeier 13 Yd pass from Josh Johnson (...)"
_RE_SUM = re.compile(r"^(?P<who>[A-Z][^()\d]*?) (?P<yds>\d+) Yds? (?P<what>[^()]*?)(?: from (?P<qb>[^()]*?))?\s*(?:\((?P<try>[^()]*)\))?\s*$")


def _normal(text: str | None) -> str:
    """The sentence without jersey numbers, clock, formation and reviews; after a reversal only the corrected play."""
    t = re.sub(r"\s+", " ", text or "").strip()
    t = re.sub(r"(?<![\w-])(\d{1,2})-(?=[A-Z])|(?<=[A-Za-z]-)\d{1,2}-(?=[A-Z])", "", t)          # 7-J.Brissett, LAC-99-J.Caldwell
    if "REVERSED" in t:
        after = t.rsplit("REVERSED", 1)[1].lstrip(". ")
        if len(after) > 15:                                                       # else the ruling is all there is
            t = after
    t = re.sub(r"\((?:\d{0,2}:\d\d|[^()]*(?:Shotgun|No Huddle|formation)[^()]*)\)\s*", "", t)
    t = re.sub(r"(?:[A-Z]\w{0,3}\.[\w'’\-. ]+?|[\d, ]+) reported in as eligible\.\s*|Direct snap to [^ ]+?\.\s+", "", t)
    t = re.sub(r"\s*\*\* Injury Update:.*?(?:game|\.)\.?(?=\s|$)|\s*[A-Z]{2,3}-[^ ]+(?: [A-Z][\w.]+)? was injured during the play\.", "", t)
    t = re.sub(r"\s*(?:The Replay Official reviewed|(?:[A-Z][\w.]+ ){1,3}challenged) .*?(?:stands|confirmed|Upheld)\."
               r"(?: The ruling on the field stands\.)?(?: \(Timeout #\d\.\))?"
               r"|\s*The [a-z ]+ was assisted by replay\.|\s*\(Virtual Measurement\)\.?|\s*\(didn't try to advance\)", "", t)
    t = re.sub(r"([.\])])(?=(?:PENALTY|Penalty) on)", r"\1 ", t)
    t = _RE_ALIAS.sub(lambda m: ALIAS[m[1]], t)
    return re.sub(r"\s+", " ", t).strip() or re.sub(r"\s+", " ", text or "").strip()     # (a row that is only a review)


def _split(t: str) -> tuple[str, str, str]:
    """(play, penalties, try) parts of a normalised sentence."""
    m = _RE_TRY.search(t)
    body, tr = (t[:m.start()], t[m.start():]) if m else (t, "")
    m = re.search(r"\bpenalty on\b", body, re.I)
    return (body[:m.start()], body[m.start():], tr) if m else (body, "", tr)


def _readable(t: str) -> str:
    """The line shown to the reader: without tacklers and the snapper/holder (the sacker stays)."""
    t = re.sub(r",? Center-" + NAME + r"|,? Holder-" + NAME, "", t)
    t = re.sub(r"\s*\[[^\]]*\]", "", t)
    if "sacked" not in t:
        t = re.sub(r"\s*\((?:" + NAME + r"|[;, ]|and)+\)", "", t)
    t = t.replace("TWO-POINT CONVERSION ATTEMPT.", "Two-point try:").replace("ATTEMPT SUCCEEDS", "Good").replace("ATTEMPT FAILS", "No good")
    return re.sub(r"\s+([.,])", r"\1", re.sub(r"\s+", " ", t)).strip()


def _last(name: str | None) -> str:
    """'T.DeVito' / 'Tommy DeVito' / 'Demetrius Knight Jr.' -> the last name."""
    n = re.sub(r"\s(?:Jr\.?|Sr\.?|II|III|IV|V)$", "", (name or "").strip())
    n = re.sub(r"^(?:[A-Z]\.){2,3}\s", "", n)               # C.J. Stroud
    m = re.match(r"^[A-Z][A-Za-z'’]{0,3}\.\s?(?=[A-Z])", n)
    if m:
        return n[m.end():]
    return n.split(" ", 1)[1] if " " in n else n


def _kind(main: str, pens: str) -> str | None:
    """What kind of play the sentence describes (None: it does not say)."""
    if "No Play" in pens or (pens and not main.strip()):
        return "penalty"
    if re.search(r"\bkicks (?:onside )?-?\d+ yards? from", main):
        return "kickoff"
    if re.search(r"\bpunts? (?:-?\d+ yard|is BLOCKED)", main, re.I):
        return "punt"
    for word, kind in ((r"field goal is", "field_goal"), (r"\bkneels\b", "kneel"), (r"spiked the ball", "spike"),
                       (r"INTERCEPTED", "interception"), (r"pass incomplete", "incomplete"), (r"\bsacked\b", "sack"),
                       (r"\bpass\b", "pass")):
        if re.search(word, main):
            return kind
    return "run" if _RE_RUN.search(main) else None


def _who(kind: str, main: str, pens: str) -> str | None:
    """Short names for the caption."""
    m = re.fullmatch(r"([^().\d]+?(?: Jr\.| Sr\.)?) Safety", main.strip())
    if m:
        return _last(m[1])
    m = _RE_SUM.match(main)
    if m:                                                  # ESPN's scoring summary
        return f"{_last(m['qb'])} to {_last(m['who'])}" if m["qb"] and "pass" in m["what"] else _last(m["who"])
    act = {"pass": " pass", "incomplete": " pass", "interception": " pass", "sack": " sacked",
           "run": r" (?:left (?:end|tackle|guard)|right (?:end|tackle|guard)|up the middle|scrambles)"}.get(kind)
    first = (re.search("(" + NAME + ")" + act, main) if act else None) or _RE_NAME.search(main)    # (a snap can go astray first)
    lead = _last(first[1] if first.re.groups else first[0]) if first else None
    if kind == "penalty":
        m = re.search(r"penalty on ([A-Z]{2,3})(?:-(" + NAME + "))?", pens, re.I)
        return (_last(m[2]) if m[2] else m[1]) if m else lead
    if kind in ("pass", "incomplete"):
        m = re.search(r"pass (?:incomplete )?(?:(?:short|deep) )?(?:(?:left|middle|right) )?to (" + NAME + ")", main)
        return f"{lead} to {_last(m[1])}" if m and lead else lead
    if kind == "sack":
        m = re.search(r"\((?:sack split by )?(" + NAME + ")", main)
        return f"{_last(m[1])} sacks {lead}" if m and lead else lead
    if kind == "interception":
        m = re.search(r"INTERCEPTED by (" + NAME + ")", main)
        return f"{_last(m[1])} picks off {lead}" if m and lead else lead
    if kind == "fumble":
        m = re.findall(r"recovered by [A-Z]{2,3}-(" + NAME + ")", main, re.I)
        return f"{lead} fumbles, {_last(m[-1])} recovers" if m and lead else lead
    return lead


def _air_guess(deep: bool | None, gain: float | None) -> float:
    """Air yards when only the sentence is known. Means of 2025-26 passes by depth word and gain (short: thrown <= 15)."""
    if gain is None:                                       # incomplete / picked off
        return 24.0 if deep else 1.0 if deep is None else 5.0
    if deep:
        return min(gain, max(16.0, round(6 + 0.6 * gain)))
    return min(gain, 7.0, round(gain - 3 if gain < 6 else gain * 0.5))


def _read(p: dict, text: str, home: str, air: float | None = None, yac: float | None = None, end: float | None = None,
          hint: str | None = None, prefer_hint: bool = False) -> dict:
    """Fill kind, geometry, side, names and text of play p from its sentence. p already has off, x0, td, safety, scores.
    air / yac: the source's own numbers; end: where the source says the ball ended up (x). Private keys (removed by
    _link): _stay = x1 must not be replaced by the next line of scrimmage."""
    t = _normal(text)
    main, pens, _ = _split(t)
    said = _kind(main, pens)
    kind = p["kind"] = (hint or said if prefer_hint and said != "penalty" else said or hint) or "note"
    p["text"] = _readable(t) or p.get("text") or ""
    p["who"] = _who(kind, main, pens)
    x0, off = p["x0"], p["off"]
    d = DIR.get(off, 1)
    ab_side = lambda ab: "h" if ab == home else "a"  # noqa: E731

    def at(m, i=1) -> float:                               # a SPOT match -> x
        return 50.0 if m[i] is None else (float(m[i + 1]) if m[i] == home else 100.0 - float(m[i + 1]))

    flat = re.sub(r"impetus ends at " + SPOT, "", main)
    spots = [(m.start(), at(m)) for m in _RE_SPOT.finditer(flat)]
    last = spots[-1][1] if spots else None
    stop = last if last is not None else end               # where the sentence says the play ended, before penalties
    touchback = "ouchback" in main
    m = re.search(r"(?:Wide|Hit) (Left|Right)" if kind == "field_goal" else r"\b(left|middle|right)\b", main)
    p["side"] = {"left": -1, "right": 1}.get(m[1].lower(), 0) if m and kind not in ("kickoff", "punt", "penalty") else 0

    # who had it last, when the ball was loose
    rec = _RE_RECOV.findall(main)
    keeper = ab_side(_ab(rec[-1].upper())) if rec else None
    loose = "FUMBLES" in main or "MUFFS" in main
    if kind in ("run", "pass", "sack") and loose and off and ((keeper and keeper != off) or (touchback and not rec)):
        kind, p["turnover"] = "fumble", True
    elif kind == "interception":
        p["turnover"] = not (loose and keeper == off)
    elif kind in ("punt", "kickoff"):
        p["turnover"] = bool((loose and keeper == off) or (off and p["td"] == off and "BLOCKED" not in main))
    if kind != p["kind"]:
        p["kind"], p["who"] = kind, _who(kind, main, pens)
    if kind == "field_goal":
        p["good"] = "is GOOD" in main or p.pop("_made", False)
    p.pop("_made", None)

    goal = {"h": 100.0, "a": 0.0}.get(p["td"])
    x1 = xc = None
    if x0 is None or off is None:
        x1 = stop
    elif kind in ("run", "kneel", "sack"):
        x1 = stop
    elif kind == "spike":
        x1 = x0
    elif kind == "penalty":
        x1 = end                                           # else the next line of scrimmage
    elif kind in ("pass", "incomplete"):
        w = re.search(r"\b(short|deep)\b", main)
        deep = None if w is None else w[1] == "deep"
        if kind == "incomplete":
            xc, x1 = x0 + d * (air if air is not None else _air_guess(deep, None)), x0
        else:
            after = [x for pos, x in spots if pos > main.find("pass")]
            fin = goal if goal is not None and not loose else (after[0] if after else stop)
            gain = d * (fin - x0) if fin is not None else 0.0
            if yac is not None and air is None:
                air = gain - yac
            if air is None or air < -15 or air > gain + 12:
                air, yac = _air_guess(deep, gain), None
            if goal is not None and air >= gain and not loose:
                air = max(air, gain + 3)                   # no yards after the catch: caught in the end zone
            elif not (yac is not None and yac < 0):
                air = min(air, gain)                       # caught past the end of the gain only if he was driven back
            xc, x1 = x0 + d * air, stop
    elif kind == "interception":
        m = re.search(r"INTERCEPTED by .*? (?:at|in) (?:(end zone)|" + SPOT + ")", main, re.I)
        w = re.search(r"\b(short|deep)\b", main)
        thrown = air if air is not None else _air_guess(bool(w) and w[1] == "deep", None)
        xc = (50 + 53.0 * d if m[1] else at(m, 2)) if m else x0 + d * thrown
        x1 = xc if touchback else stop
        p["_stay"] = touchback
    elif kind == "fumble":
        i = main.find("FUMBLES")
        m = re.compile(r"FUMBLES \(Aborted\) at " + SPOT).search(main)
        before = [x for pos, x in spots if pos < i]
        xc = at(m) if m else before[-1] if before else x0
        x1 = 50 + 51.0 * d if touchback else stop
        p["_stay"] = touchback
    elif kind == "kickoff":
        m = _RE_KICK.search(main)
        if m:
            xc = 50 + 55.0 * d if m[5] else at(m, 6)
            back = [x for pos, x in spots if pos >= m.end()]
            dead = touchback or "out of bounds" in main or "short of landing zone" in main
            x1 = back[-1] if back else xc
            p["_stay"] = dead and not back
        else:
            x1 = end
    elif kind == "punt":
        m = _RE_PUNT.search(main)
        if m:
            xc = 50 + 53.0 * d if m[2] else at(m, 3)
            back = [x for pos, x in spots if pos >= m.end()]
            x1 = back[-1] if back else xc
            p["_stay"] = touchback and not back
        elif "BLOCKED" in main or "Blocked" in main:
            xc, x1 = x0 - 9 * d, stop
        else:
            x1 = stop
    elif kind == "field_goal":
        if "BLOCKED" in main or "Blocked" in main:
            xc, x1 = x0, (stop if stop is not None else x0)
        else:
            xc = x1 = 50 + (51.0 if "Short" in main else 59.0) * d
            p["_stay"] = True
            back = [x for pos, x in spots if pos > main.find("field goal")]
            if back:
                x1, p["_stay"] = back[-1], False           # a short kick fielded and run back
    else:
        x1 = x0
    if p["safety"] and off:                                # the ball died in the end zone of the team that gave it up
        x1 = -2.0 if (p["_safe"] if p.get("_safe") else off) == "h" else 102.0
        p["_stay"] = True
    if goal is not None:
        ez = xc is not None and kind == "pass" and (xc - 50) * (goal - 50) > 0 and abs(xc - 50) > 50
        x1, p["_stay"] = (xc if ez else goal), True
    p["x1"], p["xc"] = x1, xc
    return p


def _link(plays: list[dict]) -> list[dict]:
    """The next line of scrimmage of the same half is the truth for where a play ended (returns, penalties, reviews).
    Never across a score, and not where nobody ran the ball (touchbacks: _stay). Then tidy up for the viewer."""
    nxt = None                                             # the next play with a line of scrimmage in this half
    for p in reversed(plays):
        half = 1 if p["q"] <= 2 else 2 if p["q"] <= 4 else p["q"]
        scored = p["td"] or p["safety"] or p["good"]
        if (nxt is not None and nxt[0] == half and p["x0"] is not None and p["kind"] in SCRIMMAGE + ("kickoff",)
                and not scored and not p.get("_stay") and (nxt[1]["kind"] != "kickoff" or p["kind"] == "penalty")):
            p["x1"] = nxt[1]["x0"]
        if p["x0"] is not None and p["kind"] in SCRIMMAGE + ("kickoff",):
            nxt = (half, p)
        if p["x1"] is None and p["x0"] is not None:
            p["x1"] = p["x0"]
    out = []
    for p in plays:
        for k in ("x0", "x1", "xc"):
            p[k] = _clamp(p[k])
        out.append({k: p[k] for k in PLAY_KEYS})
    return out


def _blank(**kw) -> dict:
    p = {"id": "", "q": 1, "clock": "", "off": None, "kind": "note", "x0": None, "x1": None, "xc": None, "side": 0,
         "down": None, "togo": None, "good": None, "td": None, "safety": False, "turnover": False, "xp": None, "who": None,
         "text": "", "hs": 0, "as": 0, "wp": None, "to": None}
    p.update(kw)
    return p


_RE_TO = re.compile(r"Timeout #(\d) by ([A-Z]{2,3})\b(?: at (\d*:\d\d))?")
_RE_CHAL = re.compile(r"([A-Z][\w. ]*?) challenged [^()]*?\(Timeout #(\d)[^)]*\)")


class _Timeouts:
    """Timeouts left, [home, away], read from the plain sentences in the order they happened. The gamebook numbers them
    ("Timeout #2 by KC at 01:12", and "(Timeout #1.)" after a challenge that was lost), so one that is missing does no
    harm. Now and then it gives two of them the same number: another clock means another timeout."""

    def __init__(self, home: str, away: str, playoff: bool = False):
        self.sides, self.playoff, self.part, self.left, self.told = (home, away), playoff, 0, [3, 3], set()

    def _full(self, q: int) -> int:
        return 3 if q <= 4 or self.playoff else 2

    def after(self, q: int, text: str, taken_by: str | None = None) -> list[int]:
        """What is left once this has happened. taken_by: a team that called one without a number (simulated games)."""
        part = 1 if q <= 2 else 2 if q <= 4 else 3 + (q - 5) // 2       # a half; in the playoffs two overtimes make one
        if part != self.part:
            self.part, self.left, self.told = part, [self._full(q)] * 2, set()
        for team, n, clock in ([(_ab(m[2]), m[1], m[3]) for m in _RE_TO.finditer(text)]
                               + [(self._called(m[1]), m[2], None) for m in _RE_CHAL.finditer(text)]):
            if team in self.sides:
                i, one = self.sides.index(team), (team, q, clock)
                less = 1 if clock and one not in self.told else 0
                self.told.add(one)
                self.left[i] = max(0, min(self.left[i] - less, self._full(q) - int(n)))
        if taken_by in self.sides:
            self.left[self.sides.index(taken_by)] = max(0, self.left[self.sides.index(taken_by)] - 1)
        return list(self.left)

    def _called(self, words: str) -> str | None:
        """The team of "New Orleans" or "New York Giants" (the last words before "challenged")."""
        hit = [t for t in self.sides if words.endswith((f"{_team(t)['city']} {_team(t)['name']}", _team(t)["city"]))]
        return hit[0] if len(hit) == 1 else next((t for t in hit if words.endswith(_team(t)["name"])), None)


def _period_text(q: int) -> str:
    return {1: "End of the 1st quarter", 2: "Halftime", 3: "End of the 3rd quarter",
            4: "End of regulation"}.get(q, "End of the overtime period")


def _xp(points: int, text: str) -> str | None:
    """The try, from the points the touchdown play was worth in all; the words only tell which kind of miss."""
    if points == 8:
        return "two"
    if points == 7:
        return "good"
    if re.search(r"two[ -]point", re.sub(r"defensive two[ -]point", "", text, flags=re.I), re.I):
        return "two_miss"
    return "miss" if re.search(r"extra point|PAT|kick (?:failed|blocked|missed|no good)", text, re.I) else None


def _finish_wp(plays: list[dict], final: bool) -> None:
    """The last word is the result; gaps keep the value before them."""
    last = None
    for p in plays:
        last = p["wp"] = p["wp"] if p["wp"] is not None else last
    if final and plays:
        e = plays[-1]
        e["wp"] = 1.0 if e["hs"] > e["as"] else 0.0 if e["hs"] < e["as"] else 0.5


# --------------------------------------------------------------------------------------
# Source 1: a finished game from the cached nflverse play-by-play
# --------------------------------------------------------------------------------------
PBP_COLS = ["game_id", "play_id", "order_sequence", "week", "season_type", "home_team", "away_team", "posteam", "qtr", "time",
            "down", "ydstogo", "yardline_100", "play_type", "play_type_nfl", "sack", "interception", "complete_pass", "air_yards",
            "yards_after_catch", "touchdown", "td_team", "safety", "field_goal_result", "extra_point_result",
            "two_point_attempt", "timeout_team", "total_home_score", "total_away_score", "home_wp", "desc", "game_date",
            "home_score", "away_score"]


def _pbp_path(cfg: Config, season: int):
    return cfg.resolve_path(cfg.data["cache_dir"]) / f"pbp_{int(season)}.parquet"


def finished_games(cfg: Config, season: int) -> list[dict]:
    """[{game_id, week, home, away, home_score, away_score, gameday}] of the games that have plays, newest first."""
    path = _pbp_path(cfg, season)
    if not path.exists():
        return []
    g = (pl.scan_parquet(path).select(["game_id", "week", "home_team", "away_team", "home_score", "away_score", "game_date"])
         .filter(pl.col("home_score").is_not_null() & pl.col("away_score").is_not_null())
         .unique(subset="game_id").sort(["game_date", "week", "game_id"], descending=True).collect())
    return [{"game_id": r[0], "week": int(r[1]), "home": r[2], "away": r[3], "home_score": int(r[4]), "away_score": int(r[5]),
             "gameday": str(r[6])[:10]} for r in g.iter_rows()]


def tape_pbp(cfg: Config, season: int, game_id: str) -> dict:
    """A finished game from the cached play-by-play. ValueError when the game (or the season's file) is not there."""
    path = _pbp_path(cfg, season)
    if not path.exists():
        raise ValueError(f"There is no play-by-play for {season} on this computer yet.")
    scan = pl.scan_parquet(path)
    have = set(scan.collect_schema().names())
    df = scan.filter(pl.col("game_id") == game_id).select([c for c in PBP_COLS if c in have]).collect()
    if df.height == 0:
        raise ValueError(f"No plays found for {game_id}.")
    return _tape_from_frame(df, int(season))


def _tape_from_frame(df: pl.DataFrame, season: int) -> dict:
    # (play_id is not always the order things happened in: a timeout is numbered after the snap it came before)
    rows = list(df.sort("order_sequence" if "order_sequence" in df.columns else "play_id").iter_rows(named=True))
    home, away = rows[0]["home_team"], rows[0]["away_team"]
    plays: list[dict] = []
    td_at = None                                           # index of the last touchdown whose try has not come yet
    left = _Timeouts(home, away, rows[0].get("season_type") == "POST")
    for i, r in enumerate(rows):
        g = r.get
        if g("play_type_nfl") == "GAME_START" or not g("desc"):
            continue
        to = left.after(int(g("qtr") or 1), g("desc"))
        hs, as_ = int(g("total_home_score") or 0), int(g("total_away_score") or 0)
        p = _blank(id=str(int(r["play_id"])), q=int(g("qtr") or 1), clock=re.sub(r"^0(?=\d:)", "", g("time") or ""), hs=hs, **{"as": as_})
        try:
            if g("play_type") == "extra_point" or g("two_point_attempt") == 1:
                if td_at is not None and "No Play" not in g("desc"):
                    td = plays[td_at]
                    before = (plays[td_at - 1]["hs"], plays[td_at - 1]["as"]) if td_at else (0, 0)
                    td["xp"] = _xp((hs - before[0]) if td["td"] == "h" else (as_ - before[1]), g("desc"))
                    td["text"] = f"{td['text']} {_readable(_normal(g('desc')))}".strip()
                    for q in plays[td_at:]:                # (a timeout or a flag can sit between the two)
                        q["hs"], q["as"] = hs, as_
                continue
            nfl, kind = g("play_type_nfl"), g("play_type")
            if nfl in ("END_QUARTER", "END_GAME"):
                p.update(kind="end" if nfl == "END_GAME" else "period", text="Final" if nfl == "END_GAME" else _period_text(p["q"]))
            elif nfl == "TIMEOUT":
                ab = _ab(g("timeout_team")) or None
                p.update(kind="timeout", who=ab, text=f"Timeout, {_team(ab)['name']}" if ab else _readable(_normal(g("desc"))))
            elif kind is None or g("posteam") is None:
                p.update(text=_readable(_normal(g("desc"))))
            elif kind == "no_play" and g("down") is None and td_at is not None and "kicks" not in g("desc"):
                p.update(text=_readable(_normal(g("desc"))))        # a flag on the try: nothing to draw
            else:
                pos = "h" if g("posteam") == home else "a"
                yl = g("yardline_100")
                p["x0"] = None if yl is None else (100.0 - yl if pos == "h" else float(yl))
                p["off"] = OTHER[pos] if kind == "kickoff" else pos          # nflverse: posteam receives the kickoff
                p["down"] = int(g("down")) if g("down") else None
                p["togo"] = int(g("ydstogo")) if g("down") and g("ydstogo") is not None else None
                if g("touchdown") == 1 and g("td_team"):
                    p["td"] = "h" if g("td_team") == home else "a"
                if g("safety") == 1:
                    p["safety"] = True
                    p["_safe"] = "a" if hs > (plays[-1]["hs"] if plays else 0) else "h"
                hint = {"run": "run", "qb_kneel": "kneel", "qb_spike": "spike", "no_play": "penalty"}.get(kind, kind)
                if kind == "pass":
                    hint = ("sack" if g("sack") == 1 else "interception" if g("interception") == 1 else
                            "pass" if g("complete_pass") == 1 else None)     # None: the sentence decides
                p["_made"] = g("field_goal_result") == "made"
                yac = g("yards_after_catch")
                _read(p, g("desc"), home, air=g("air_yards"), yac=yac, hint=hint, prefer_hint=True)
                td_at = len(plays) if p["td"] else td_at if kind == "no_play" else None
        except Exception:                                  # one odd row must not cost the whole game
            p = _blank(id=p["id"], q=p["q"], clock=p["clock"], hs=hs, text=str(g("desc")), **{"as": as_})
        # the chance going into the next play is the chance after this one
        p["to"] = to
        p["wp"] = next((round(float(n["home_wp"]), 4) for n in rows[i + 1:i + 6] if n.get("home_wp") is not None), None)
        plays.append(p)
    _finish_wp(plays, True)
    sub = _round(int(rows[0]["week"]), rows[0].get("season_type") == "POST", season)
    return _tape("replay", home, away, f"{sub}, {season} season", _link(plays))


# --------------------------------------------------------------------------------------
# What the field shows besides the plays
# --------------------------------------------------------------------------------------
NUMBER_GROUP = {"QB": "QB", "RB": "RB", "FB": "RB", "WR": "WR", "TE": "TE", "OL": "OL", "T": "OL", "G": "OL", "C": "OL", "OT": "OL", "OG": "OL",
                "DL": "DL", "DE": "DL", "DT": "DL", "NT": "DL", "LB": "LB", "ILB": "LB", "OLB": "LB", "MLB": "LB", "DB": "DB", "CB": "DB",
                "S": "DB", "SS": "DB", "FS": "DB", "K": "K", "P": "P"}


def numbers(cfg: Config, season: int, home: str, away: str, week: int | None = None) -> dict:
    """Real jersey numbers from the downloaded rosters: {"h" | "a": {"names": {last name: number}, "pos": {"QB": [...], ...}}}.
    {} when there is no roster file (the field then makes up numbers that fit the position). Never downloads."""
    path = cfg.resolve_path(cfg.data["cache_dir"]) / f"rosters_weekly_{season}.parquet"
    if not path.exists():
        return {}
    want = ["team", "week", "position", "depth_chart_position", "jersey_number", "full_name", "status"]
    try:
        df = (pl.scan_parquet(path).filter(pl.col("team").is_in([home, away]) & pl.col("jersey_number").is_not_null()).select(want).collect())
    except Exception:                                      # (another layout: numbers are decoration, never a reason to fail)
        return {}
    out = {}
    for side, team in (("h", home), ("a", away)):
        t = df.filter(pl.col("team") == team)
        now = t.filter(pl.col("week") <= week) if week else t
        t = now if now.height else t
        if not t.height:
            continue
        t = t.filter(pl.col("week") == t["week"].max())
        # two players of one name: the active one, then the one who has the ball more often
        rank = {"QB": 0, "RB": 1, "WR": 2, "TE": 3, "K": 4, "P": 5}
        rows = sorted(t.iter_rows(named=True), key=lambda r: (r["status"] != "ACT", rank.get(r["position"], 9), int(r["jersey_number"])))
        names, pos = {}, {}
        for r in rows:
            n = int(r["jersey_number"])
            names.setdefault(_last(r["full_name"]), n)
            g = NUMBER_GROUP.get(r["depth_chart_position"] or "") or NUMBER_GROUP.get(r["position"] or "")
            if g and r["status"] == "ACT" and n not in pos.setdefault(g, []):
                pos[g].append(n)
        out[side] = {"names": names, "pos": pos}
    return out


def sky(kickoff: dt.datetime | None) -> str:
    """Day, Sunset or Night for the field, from the kickoff on the US East Coast."""
    if kickoff is None:
        return "Night"
    h = kickoff.astimezone(ET)
    h = h.hour + h.minute / 60
    return "Day" if 6 <= h < 15.5 else "Sunset" if 15.5 <= h < 18.5 else "Night"


# --------------------------------------------------------------------------------------
# Source 2: live, from ESPN's public site API
# --------------------------------------------------------------------------------------
ESPN = "https://site.api.espn.com/apis/site/v2/sports/football/nfl"
FAST_S, SLOW_S = 8.0, 60.0            # ask the network at most this often per address: game on / otherwise
TIMEOUT_S = 8.0


class LiveUnavailable(RuntimeError):
    """The live feed did not answer and there is no earlier answer to show. The message is for the reader."""


_LIVE: dict[str, dict] = {}           # url -> {"at": last try, "ttl", "data": last good answer, "why": last error}
_LIVE_LOCK = threading.Lock()
_URL_LOCKS: dict[str, threading.Lock] = {}


def _http_get(url: str, timeout: float) -> bytes:
    """The only place that touches the network (tests replace it). GET, no key, no cookies."""
    req = urllib.request.Request(url, headers={"User-Agent": "GridSim", "Accept": "application/json", "Accept-Encoding": "gzip"},
                                 method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        body = r.read()
        return gzip.decompress(body) if (r.headers.get("Content-Encoding") or "").lower() == "gzip" else body


def _ask(url: str, parse, now: float | None = None):
    """parse(json) -> (answer, game_on), cached: several pages may ask every second, the network is asked every 8 s."""
    real, now = now is None, time.monotonic() if now is None else float(now)
    with _LIVE_LOCK:
        lock = _URL_LOCKS.setdefault(url, threading.Lock())
    with lock:                                             # (two browser tabs: the second waits for the first's answer)
        c = _LIVE.get(url)
        now = max(now, time.monotonic()) if real else now  # (it may have waited for the first one's answer)
        if c is None or not 0 <= now - c["at"] < c["ttl"]:
            c = c or {"data": None, "why": ""}
            try:
                data, on = parse(json.loads(_http_get(url, TIMEOUT_S)))
                c = {"at": now, "ttl": FAST_S if on else SLOW_S, "data": data, "why": ""}
            except Exception as e:                         # keep the last good answer; try again soon
                took = time.monotonic() - now if real else 0.0       # (one that hangs is left alone for a while longer)
                c = {**c, "at": now + took, "ttl": max(FAST_S, 3 * took), "why": type(e).__name__}
            with _LIVE_LOCK:
                if len(_LIVE) > 40:
                    _LIVE.pop(min(_LIVE, key=lambda k: _LIVE[k]["at"]))
                _LIVE[url] = c
    if c["data"] is None:
        raise LiveUnavailable("ESPN's live feed is not answering right now. Check the internet connection, "
                              "or try again in a minute.")
    return copy.deepcopy(c["data"])


def _detail(status: dict) -> str:
    """'Q3 4:12', 'Halftime', 'End Q1', 'OT 6:20', 'Final'; before the game ESPN's own words (kickoff time)."""
    typ = status.get("type") or {}
    q, clock, name = int(status.get("period") or 0), status.get("displayClock") or "", typ.get("name") or ""
    if typ.get("state") != "in":
        return typ.get("shortDetail") or typ.get("detail") or typ.get("description") or ""
    label = f"Q{q}" if q <= 4 else "OT" if q == 5 else f"OT{q - 4}"
    if name == "STATUS_HALFTIME":
        return "Halftime"
    if name == "STATUS_END_PERIOD" or (clock in ("0:00", "0:0") and q):
        return f"End {label}"
    if name not in ("STATUS_IN_PROGRESS", "") and not clock:
        return typ.get("shortDetail") or typ.get("description") or ""       # delayed, suspended
    return f"{label} {clock}".strip()


def _score(v) -> int:
    try:
        return int(float(v.get("value") if isinstance(v, dict) else v))
    except (TypeError, ValueError):
        return 0


def _sides(comp: dict) -> dict:
    """{"h": competitor, "a": competitor}"""
    return {"h" if c.get("homeAway") == "home" else "a": c for c in comp.get("competitors") or []}


_SOON: dict = {"job": None, "last": None}


def scoreboard_soon(patience: float = 1.5) -> list[dict]:
    """scoreboard() for a page that must not wait: it is asked in the background, and after `patience` seconds the last
    answer has to do (LiveUnavailable when there is none yet). One question at a time, and only its first seconds are
    waited for, so a connection that hangs does not slow down every click."""
    def ask(job):
        try:
            job["data"] = _SOON["last"] = scoreboard()
        except BaseException as e:  # noqa: BLE001        (told to whoever waits below)
            job["error"] = e
    with _LIVE_LOCK:
        job = _SOON["job"]
        if job is None or not job["thread"].is_alive():
            job = _SOON["job"] = {"at": time.monotonic()}
            job["thread"] = threading.Thread(target=ask, args=(job,), daemon=True)
            job["thread"].start()
    job["thread"].join(max(0.0, patience - (time.monotonic() - job["at"])))
    if "error" in job:
        raise job["error"]
    data = job.get("data", _SOON["last"])
    if data is None:
        raise LiveUnavailable("ESPN's live feed has not answered yet.")
    return copy.deepcopy(data)


def _state(typ: dict) -> str:
    """"pre", "in", "post", or "off": postponed or called off (the feed says "post" and 0-0 for those)."""
    state = typ.get("state") or "pre"
    if state == "post" and typ.get("completed") is False:
        return "off" if re.search("POSTPONED|CANCEL|SUSPENDED|ABANDONED", typ.get("name") or "") else "in"
    return state


def _left(v) -> int | None:
    return int(v) if isinstance(v, (int, float)) and 0 <= v <= 3 else None


def _parse_board(js: dict) -> tuple[list[dict], bool]:
    out = []
    for ev in js["events"]:
        try:
            comp = ev["competitions"][0]
            s = _sides(comp)
            ids = {str(c["team"].get("id")): _ab(c["team"].get("abbreviation")) for c in s.values()}
            st = comp.get("status") or ev.get("status") or {}
            sit = comp.get("situation") or {}
            dd = sit.get("downDistanceText")
            out.append({"espn_id": str(ev["id"]), "home": _ab(s["h"]["team"]["abbreviation"]), "away": _ab(s["a"]["team"]["abbreviation"]),
                        "state": _state(st.get("type") or {}), "detail": _detail(st),
                        "home_score": _score(s["h"].get("score")), "away_score": _score(s["a"].get("score")),
                        "kickoff_utc": ev.get("date") or comp.get("date"),
                        "down_distance": _RE_ALIAS.sub(lambda m: ALIAS[m[1]], dd) if dd else None,
                        "possession": ids.get(str(sit.get("possession"))),
                        "timeouts": [_left(sit.get(k)) for k in ("homeTimeouts", "awayTimeouts")]})
        except (KeyError, IndexError, TypeError):
            continue                                       # an event without two teams (to be decided)
    return out, any(g["state"] == "in" for g in out)


def scoreboard(now: float | None = None) -> list[dict]:
    """This week's games: [{espn_id, home, away, state: pre|in|post|off, detail, home_score, away_score, kickoff_utc,
    down_distance, possession, timeouts: [home, away] left or None}]. now: a clock reading in seconds instead of time.monotonic() (tests)."""
    return _ask(f"{ESPN}/scoreboard", _parse_board, now)


def live_tape(espn_id, now: float | None = None) -> dict:
    """The tape of one ESPN game so far. LiveUnavailable when there is no answer and no earlier one."""
    if not re.fullmatch(r"\d{1,20}", str(espn_id)):
        raise LiveUnavailable("That game is not on ESPN's list.")
    return _ask(f"{ESPN}/summary?event={espn_id}", _parse_summary, now)


# ESPN's play type -> our kind, for a play whose sentence does not say
ESPN_KIND = {"5": "run", "68": "run", "24": "pass", "67": "pass", "3": "incomplete", "7": "sack", "26": "interception",
             "36": "interception", "53": "kickoff", "32": "kickoff", "12": "kickoff", "52": "punt", "17": "punt", "37": "punt",
             "34": "punt", "30": "punt", "59": "field_goal", "60": "field_goal", "18": "field_goal", "38": "field_goal",
             "8": "penalty", "29": "run", "9": "run", "39": "run", "80": "sack", "20": "run"}


def _parse_summary(js: dict) -> tuple[dict, bool]:
    head = js["header"]
    comp = head["competitions"][0]
    s = _sides(comp)
    ids = {str(s[k]["team"].get("id") or s[k].get("id")): k for k in ("h", "a")}
    ab = {k: _ab(s[k]["team"].get("abbreviation")) for k in ("h", "a")}
    status = comp.get("status") or {}
    state = (status.get("type") or {}).get("state") or "pre"
    dr = js.get("drives") or {}
    cur = dr.get("current")
    raw: dict[str, dict] = {}                              # the drive going on is in both lists: one play per id, newest wins
    for d in list(dr.get("previous") or []) + ([cur] if isinstance(cur, dict) else list(cur or [])):
        for i, p in enumerate((d or {}).get("plays") or []):
            if isinstance(p, dict):
                k = str(p.get("id") or f"{(d or {}).get('id')}-{i}")
                if k not in raw or str(p.get("modified") or "") >= str(raw[k].get("modified") or ""):
                    raw[k] = p

    def seq(kv):
        try:
            return float(kv[1].get("sequenceNumber"))
        except (TypeError, ValueError):
            return math.inf
    wps = {}
    for w in js.get("winprobability") or []:
        try:
            wps[str(w["playId"])] = round(float(w["homeWinPercentage"]), 4)
        except (KeyError, TypeError, ValueError):
            pass
    plays: list[dict] = []
    order = sorted(raw.items(), key=seq)
    _mend_scores([r for _, r in order])
    left = _Timeouts(ab["h"], ab["a"], (head.get("season") or {}).get("type") == 3)
    for pid, r in order:
        prev = plays[-1] if plays else None
        try:
            to = left.after(int((r.get("period") or {}).get("number") or (prev["q"] if prev else 1)), str(r.get("text") or ""))
        except (TypeError, ValueError):
            to = list(left.left)
        try:
            p = _espn_play(pid, r, ids, ab, plays)
        except Exception:                                  # one malformed play is a line of text, nothing more
            text = r.get("text")
            p = _blank(id=pid, q=prev["q"] if prev else 1, clock=prev["clock"] if prev else "", hs=prev["hs"] if prev else 0,
                       text=text if isinstance(text, str) else "", **{"as": prev["as"] if prev else 0})
        if p is not None:
            p["wp"], p["to"] = wps.get(pid), to
            plays.append(p)
        elif plays and pid in wps:
            plays[-1]["wp"] = wps[pid]
    if state == "post" and plays and plays[-1]["kind"] == "end":            # (a correction after the game wins)
        plays[-1]["hs"], plays[-1]["as"] = _score(s["h"].get("score")), _score(s["a"].get("score"))
    _finish_wp(plays, state == "post")
    season = head.get("season") or {}
    sub = f"Week {head['week']}" if head.get("week") and season.get("type") != 3 else "Playoffs" if season.get("type") == 3 else ""
    sub = " · ".join(x for x in (sub, _detail(status)) if x)
    return _tape("live", ab["h"], ab["a"], sub, _link(plays), live=state == "in", final=state == "post"), state == "in"


def _mend_scores(rs: list[dict]) -> None:
    """ESPN sometimes drops the score for a play or two (0-0 on a timeout, the try missing on a flag before it). A dip
    that comes back up later is filled; one that stays is a real correction."""
    for k in ("homeScore", "awayScore"):
        peak, later = 0, [0] * (len(rs) + 1)
        for i in range(len(rs) - 1, -1, -1):
            later[i] = max(later[i + 1], _score(rs[i].get(k)))
        for i, r in enumerate(rs):
            v = _score(r.get(k)) if r.get(k) is not None else peak
            if v < peak <= later[i + 1]:
                v = peak
            r[k] = peak = v


def _espn_play(pid: str, r: dict, ids: dict, ab: dict, plays: list[dict]) -> dict | None:
    """One ESPN play -> ours; None: nothing to show (TV timeouts, a try that was folded into its touchdown)."""
    typ = r.get("type") or {}
    tid, tname, text = str(typ.get("id") or ""), typ.get("text") or "", r.get("text") or ""
    prev = plays[-1] if plays else None
    was = (prev["hs"], prev["as"]) if prev else (0, 0)
    hs = _score(r["homeScore"]) if r.get("homeScore") is not None else was[0]
    as_ = _score(r["awayScore"]) if r.get("awayScore") is not None else was[1]
    p = _blank(id=pid, q=int((r.get("period") or {}).get("number") or (prev["q"] if prev else 1)),
               clock=(r.get("clock") or {}).get("displayValue") or "", hs=hs, **{"as": as_})
    if tid == "74" or (tid == "75" and "wo-minute" not in text.lower()):
        return None                                        # TV timeout: 15 a game, nothing happens
    if tid in ("2", "65", "66", "79") or re.match(r"END (QUARTER|GAME|OF)", text):
        over = tid == "66" or "END GAME" in text
        p.update(kind="end" if over else "period", text="Final" if over else _period_text(p["q"]))
        return p
    if tid == "75" or tid == "21" or re.match(r"Timeout #\d", text):
        m = re.search(r"\bby ([A-Z]{2,3})\b", text)
        who = _ab(m[1]) if m and tid != "75" else None
        p.update(kind="timeout", who=who, text="Two-minute warning" if tid == "75" else f"Timeout, {_team(who)['name']}" if who else text)
        return p
    # a try that comes as a play of its own (the defense's two points always do)
    if "TOUCHDOWN" not in text and (tid in ("15", "16", "57", "61", "62")
                                    or re.match(r"(?:TWO-POINT|" + NAME + " extra point)", _normal(text))):
        i = next((i for i in range(len(plays) - 1, max(-1, len(plays) - 6), -1) if plays[i]["td"]), None)
        if i is not None and "No Play" not in text:
            t = plays[i]
            base = (plays[i - 1]["hs"], plays[i - 1]["as"]) if i else (0, 0)
            t["xp"] = _xp((hs - base[0]) if t["td"] == "h" else (as_ - base[1]), text) or t["xp"]
            t["text"] = f"{t['text']} {_readable(_normal(text))}".strip()
            for q in plays[i:]:
                q["hs"], q["as"] = hs, as_
            return None
    start, end = r.get("start") or {}, r.get("end") or {}
    p["off"] = ids.get(str((start.get("team") or {}).get("id")))

    def x_of(s: dict) -> float | None:
        # yardLine counts from the home goal line, like x. yardsToEndzone is mirrored on some home punts, so it is the spare
        side = ids.get(str((s.get("team") or {}).get("id")))
        m = re.fullmatch(r"([A-Z]{2,3}) (\d+)|50", s.get("possessionText") or "")
        if m:
            return 50.0 if m[1] is None else float(m[2]) if _ab(m[1]) == ab["h"] else 100.0 - float(m[2])
        if s.get("yardLine") is not None and 0 <= float(s["yardLine"]) <= 100:
            return float(s["yardLine"])
        if s.get("yardsToEndzone") is not None and side:
            return 100.0 - float(s["yardsToEndzone"]) if side == "h" else float(s["yardsToEndzone"])
        return None
    p["x0"], stop = x_of(start), x_of(end)
    if start.get("down") and int(start["down"]) > 0:
        p["down"], p["togo"] = int(start["down"]), int(start.get("distance") or 0) or None
    body = _split(_normal(text))[0]
    paa = (r.get("pointAfterAttempt") or {}).get("text") or ""
    if ((r.get("scoringType") or {}).get("name") == "touchdown" or "Touchdown" in tname or "TOUCHDOWN" in body) \
            and "NULLIFIED" not in body:
        dh, da = hs - was[0], as_ - was[1]
        # who scored: the scoreboard; if it lags behind, the goal line the ball crossed
        p["td"] = "h" if dh >= 6 else "a" if da >= 6 else {100.0: "h", 0.0: "a"}.get(stop) or p["off"]
        m = _RE_SUM.match(text)
        p["xp"] = _xp(dh if p["td"] == "h" else da, f"{paa} {_split(_normal(text))[2]} {(m['try'] or '') if m else ''}")
    if tid == "20" or "SAFETY" in _normal(text) or (r.get("scoringType") or {}).get("name") == "safety":
        p["safety"], p["_safe"] = True, "a" if hs > was[0] else "h"
    if tid == "59":
        p["_made"] = True
    yac = r.get("yardsAfterCatch")
    _read(p, text, ab["h"], yac=None if yac is None else float(yac), end=stop, hint=ESPN_KIND.get(tid))
    before = next((q for q in reversed(plays) if q["kind"] not in ("timeout", "note")), None)
    if p["kind"] == "penalty" and before is not None and before["td"] and "kicks" not in text:
        p.update(kind="note", off=None, x0=None, x1=None, xc=None, down=None, togo=None)       # a flag on the try: nothing to draw
    if p["kind"] == "field_goal" and tid in ("60", "18", "38"):
        p["good"] = False
    p["text"] = p["text"] or tname
    return p


# --------------------------------------------------------------------------------------
# Source 3: one simulated game, recorded
# --------------------------------------------------------------------------------------
SIGMA = 13.5                          # points: spread of an NFL final margin around the pregame expectation


def _sim_wp(lead: float, left: float, pre: float, off: int | None, yl: float) -> float:
    """Home win chance, an approximation (not what the engine would answer): the rest of the game as a random walk
    around the pregame expectation (Stern 1994) plus a rough value of having the ball yl yards from the end zone."""
    share = max(left, 0.0) / 3600.0
    ball = 0.0 if off is None else (5.5 - 0.065 * yl) * (1 if off == 0 else -1) * min(1.0, left / 60.0)
    mu = SIGMA * NormalDist().inv_cdf(min(max(pre, 0.02), 0.98))
    p = NormalDist().cdf((lead + ball + mu * share) / (SIGMA * math.sqrt(share) + 0.6))
    return round(min(max(p, 0.001), 0.999), 4)


class _Names:
    """Stands in for the PlayerModel and remembers whom it picked (record() forgets it). Same calls, same random numbers."""

    def __init__(self, inner):
        self.inner, self.pid = inner, None

    def attribute(self, game, rid, off, kind):
        mult = self.inner.attribute(game, rid, off, kind)
        self.pid = (self.inner.pick or (None, None))[1]
        return mult

    def __getattr__(self, k):
        return getattr(self.inner, k)


class TapeSim(GameSim):
    """GameSim that writes down every play. It only looks: each hook calls the engine's own method and never draws a
    random number, so the game is the one the plain engine plays with the same seed (tests/test_watch.py)."""

    def __init__(self, *a, pregame: float = 0.55, **kw):
        super().__init__(*a, **kw)
        self.pregame = pregame
        if self.players is not None:
            self.players = _Names(self.players)
        self.tape: list[dict] = []
        self._late: list[dict] = []                        # things that happen while a play is still being applied
        self._c: dict | None = None                        # the play being applied

    # ---- helpers
    def x(self, team: int, yl: float) -> float:
        """Yards from the end zone `team` attacks -> yards from the home goal line."""
        return 100.0 - yl if team == 0 else float(yl)

    def _hash(self, salt: str = "") -> int:
        """A number fixed by the seed and the play (what the engine does not know: left or right, how far the kick flew)."""
        return zlib.crc32(f"{self.seed}:{len(self.tape)}:{salt}".encode())

    def _name(self, t: int, pid: str | None) -> str:
        n = (self.players.name(t, pid) if self.players is not None and pid else None) or self.m.qb_names.get(pid)
        return _last(n) if n and n != pid else TEAMS[self.teams[t]]["name"] if self.teams[t] in TEAMS else self.teams[t]

    def _spot(self, x: float) -> str:
        if not 0 < x < 100:
            return f"the {self.teams[x > 50]} end zone"
        return "midfield" if round(x) == 50 else f"the {self.teams[0] if x < 50 else self.teams[1]} {int(round(min(x, 100 - x)))}"

    def _the(self, t: int) -> str:
        return f"the {_team(self.teams[t])['name']}"

    def _begin(self) -> dict:
        self._c = {"off": self.pos, "yl": self.yl, "down": self.down, "togo": self.togo, "clock": self.clock, "picks": [],
                   "td": None, "xp": None, "safety": False}
        return self._c

    def _add(self, kind: str, text: str, clock: float | None = None, late: bool = False, **kw) -> None:
        c = self.clock if clock is None else clock
        s = int(math.ceil(max(c, 0)))
        p = _blank(q=self.qtr, clock=f"{s // 60}:{s % 60:02d}", kind=kind, text=text, **kw)
        if late:
            self._late.append(p)
            return
        for q in [p] + self._late:
            q["id"] = f"s{len(self.tape) + 1}"
            q["hs"], q["as"], q["wp"] = self.score[0], self.score[1], self._wp()
            self.tape.append(q)
        self._late = []

    def _wp(self) -> float:
        lead = self.score[0] - self.score[1]
        if self.over:
            return 1.0 if lead > 0 else 0.0 if lead < 0 else 0.5
        if self.pending_kick is not None:                  # the other team gets it around its own 30
            return _sim_wp(lead, self.gsec(), self.pregame, 1 - self.pending_kick[0], 70)
        return _sim_wp(lead, self.gsec(), self.pregame, self.pos, self.yl)

    def _done(self, kind: str, text: str, x1: float, xc: float | None = None, side: int = 0, who: str | None = None,
              good: bool | None = None, turnover: bool = False, x0: float | None = None, scrimmage: bool = True) -> None:
        """Write down the play started by _begin."""
        c, self._c = self._c, None
        if c["td"] is not None:
            x1 = xc if kind == "pass" and xc is not None and not 0 < xc < 100 else self.x(c["td"], 0)
            k = _last(self.kk.team_kicker_name.get(self.teams[c["td"]])) or _team(self.teams[c["td"]])["name"]
            text += ", touchdown!" + {"good": f" {k}'s extra point is good.", "miss": f" {k}'s extra point is no good.",
                                      "two": " The two-point try is good.", "two_miss": " The two-point try fails."}.get(c["xp"], "")
        elif c["safety"]:
            x1, text = self.x(c["off"], 102), text + ", safety"
        self._add(kind, text if text[-1] in ".!" else text + ".", clock=c["clock"], off="ha"[c["off"]],
                  x0=_clamp(self.x(c["off"], c["yl"]) if x0 is None else x0), x1=_clamp(x1), xc=_clamp(xc), side=side,
                  down=int(min(c["down"], 4)) if scrimmage else None, togo=int(c["togo"]) if scrimmage else None, good=good,
                  td=None if c["td"] is None else "ha"[c["td"]], safety=c["safety"], turnover=turnover, xp=c["xp"], who=who)

    # ---- hooks: look, let the engine work, look again
    def pick(self, seq):
        r = super().pick(seq)
        if self._c is not None:
            self._c["picks"].append(r)
        return r

    def sample_row(self, call, tb):
        self._rid = super().sample_row(call, tb)
        return self._rid

    def run_clock(self, secs, live):
        if live and self._c is not None and "live" not in self._c:
            self._c["live"] = self.clock
        used = self.mw_used
        super().run_clock(secs, live)
        if self.mw_used and not used:
            self._add("timeout", "Two-minute warning.", clock=min(self.clock, 120.0), late=live)

    def maybe_defense_timeout(self):
        self._timeout(super().maybe_defense_timeout)

    def maybe_offense_timeout(self, diff):
        self._timeout(lambda: super(TapeSim, self).maybe_offense_timeout(diff))

    def _timeout(self, engine) -> None:
        before = list(self.to)
        engine()
        for t in (0, 1):
            if self.to[t] < before[t]:
                self._add("timeout", f"Timeout, {_team(self.teams[t])['name']}.", late=True, who=self.teams[t])

    def touchdown(self, team, offensive):
        if self._c is not None:
            self._c["td"] = team
        super().touchdown(team, offensive)

    def extra_point(self, team):
        st = self.stats[team]
        tried, two, one = st[TWOA], st[TWOC], st[XPM]
        super().extra_point(team)
        if self._c is not None:
            self._c["xp"] = (("two" if st[TWOC] > two else "two_miss") if st[TWOA] > tried else
                             "good" if st[XPM] > one else "miss")

    def safety(self, conceding):
        if self._c is not None:
            self._c["safety"] = True
        super().safety(conceding)

    def end_period(self):
        q = self.qtr
        super().end_period()
        if not self.over:
            now, self.qtr = self.qtr, q                    # (the entry belongs to the quarter that ended)
            self._add("period", _period_text(q) + ".", clock=0.0)
            self.qtr = now

    def play_game(self):
        self.tape, self._late, self._c = [], [], None
        out = super().play_game()
        self._add("end", "Final.")
        return out

    # ---- plays
    def snap(self):
        st0 = [list(s) for s in self.stats]
        c = self._begin()
        super().snap()
        if self._c is not c:                               # run_play / punt / field_goal wrote it down
            return
        off = c["off"]
        delta = lambda i, t=off: self.stats[t][i] - st0[t][i]  # noqa: E731
        c["clock"] = c.get("live", self.clock)
        if delta(KNEELS):
            qb = self._name(off, self.qb[off])
            self._done("kneel", f"{qb} takes a knee", self.x(off, min(c["yl"] + 1, 99)), who=qb)
        elif delta(SPIKES):
            qb = self._name(off, self.qb[off])
            self._done("spike", f"{qb} spikes the ball to stop the clock", self.x(off, c["yl"]), who=qb)
        elif delta(PENS) or delta(PENS, 1 - off):
            t = off if delta(PENS) else 1 - off
            yds = int(delta(PENY, t))
            self._done("penalty", f"Flag before the snap on {self._the(t)}, {yds} yard{'s' * (yds != 1)}",
                       self.x(off, self.yl), who=self.teams[t])
        else:                                              # the clock ran out before the snap
            self._c = None
            if self._late:
                late, self._late = self._late, []
                for p in late:
                    self._add(p.pop("kind"), p.pop("text"), who=p["who"])

    def run_play(self, call, diff, gsec, hsec, tb):
        c, R = self._begin(), self.rows
        off, yl = c["off"], c["yl"]
        super().run_play(call, diff, gsec, hsec, tb)
        rid = self._rid
        kind, xo = R["kind"][rid], lambda y: self.x(off, y)  # noqa: E731
        if R["np_pen"][rid]:
            t = off if R["pen_on_off"][rid] else 1 - off
            self._done("penalty", f"Flag on {self._the(t)}, the down is played again", xo(self.yl), who=self.teams[t])
            return
        side = (0 if kind == K_SACK else self._hash("side") % 3 - 1)
        qb = self._name(off, self.qb[off])
        pid = self.players.pid if self.players is not None else None
        man = self._name(off, pid) if pid else None
        # yards of the play itself. The engine's gain can differ from the row's (player split, touchdown extension), so
        # read it off the ball; penalties tacked on are part of the row's yards but not of the catch or run
        own = R["pass_yds"][rid] if kind == K_COMP else R["rush_yds"][rid]
        lost, picked = R["turnover"][rid], R["int"][rid]
        p_end = yl - R["to_gain"][rid]                     # turnovers: where the other team takes over
        gain = yl if c["td"] == off else 0 if lost else yl - self.yl if self.pos == off else yl - (100 - self.yl)
        if c["safety"]:
            gain = R["yards"][rid]
        tacked = 0 if c["td"] == off or lost else R["yards"][rid] - own if R["penalty"][rid] and kind != K_INC else 0
        yds = int(gain - tacked)
        for_yds = lambda y: "no gain" if y == 0 else f"{y} yard{'s' * (y != 1)}" if y > 0 else f"a loss of {-y}"  # noqa: E731
        flag = f" Flag on {self._the(off if R['pen_on_off'][rid] else 1 - off)}." if R["penalty"][rid] else ""
        air = float(R["air"][rid])
        if picked:
            xc = xo(max(yl - air, -8.0))
            tback = p_end <= 0 and c["td"] is None
            x1 = xo(min(yl - air, -3.0)) if tback else xo(p_end) if lost else xo(self.yl)
            xc = x1 if tback else xc
            tail = (" and returned" if c["td"] is not None else " in the end zone, touchback" if tback
                    else f" {'at' if 0 < xc < 100 else 'in'} {self._spot(xc)}")
            self._done("interception", f"{qb}'s pass{f' for {man}' if man else ''} is intercepted by {self._the(1 - off)}{tail}",
                       x1, xc, side, who=qb, turnover=bool(lost))
            return
        if lost:
            fell = max(own, -(99 - yl)) if kind in (K_COMP, K_RUN, K_SCR) else R["yards"][rid] if kind == K_SACK else 0
            xc, tback = xo(max(yl - fell, 0)), p_end <= 0 and c["td"] is None
            loser = man if man and kind in (K_COMP, K_RUN) else qb
            self._done("fumble", f"{loser} fumbles, {self._the(1 - off)} recover" + (" in the end zone, touchback" if tback else ""),
                       xo(-1) if tback else xo(p_end), xc, side, who=loser, turnover=True)
            return
        x1 = xo(yl - gain)
        if kind == K_INC:
            self._done("incomplete", f"{qb} incomplete{f' to {man}' if man else ''}.{flag}", x1, xo(max(yl - air, -8.0)), side,
                       who=f"{qb} to {man}" if man else qb)
        elif kind == K_COMP:
            deep = air - R["censor"][rid] if R["td"][rid] else -1
            if c["td"] == off and (deep >= 0 or air >= yds):
                air = yl + min(max(deep, 3.0), 8.0)        # caught in the end zone, as in the play this one was drawn from
            elif R["pass_yds"][rid] - air >= 0:
                air = min(air, float(yds))                 # never past the end of the gain, unless he was driven back
            self._done("pass", f"{qb} to {man or self._the(off)}, {for_yds(yds)}{'.' + flag if flag else ''}", x1, xo(yl - air), side,
                       who=f"{qb} to {man}" if man else qb)
        elif kind == K_SACK:
            self._done("sack", f"{qb} is sacked, {for_yds(yds)}{'.' + flag if flag else ''}", x1, who=qb)
        else:
            man = qb if kind == K_SCR else man or qb
            way = "scrambles" if kind == K_SCR else ("left", "up the middle", "right")[side + 1]
            self._done("run", f"{man} {way} for {for_yds(yds)}{'.' + flag if flag else ''}", x1, side=side, who=man)

    def kickoff(self, kicking, safety_kick):
        c = self._begin()
        c.update(off=kicking, yl=80 if safety_kick else 65)
        gsec, deficit = self.gsec(), self.score[1 - kicking] - self.score[kicking]
        onside = bool(self.kk.onside_rows and self.qtr == 4 and deficit > 0 and self.ot is None and not safety_kick
                      and (gsec <= 150 or (deficit >= 9 and gsec <= 330)))                 # the engine's own rule
        super().kickoff(kicking, safety_kick)
        rec_yl, retained, ret_td, _, el = c["picks"][0]
        rec = 1 - kicking
        end = self.x(kicking, self.yl) if retained else self.x(rec, self.yl)
        k = _last(self.kk.team_kicker_name.get(self.teams[kicking])) or _team(self.teams[kicking])["name"]
        if c["td"] is not None:
            xc = self.x(rec, 94) if ret_td else self.x(rec, 85)
            self._done("kickoff", f"{k} kicks off and {self._the(c['td'])} take it all the way", xc, xc, who=k,
                       turnover=c["td"] == kicking, scrimmage=False)
        elif onside:
            self._done("kickoff", f"{k} tries an onside kick, {self._the(kicking if retained else rec)} have it", end, end,
                       who=k, scrimmage=False)
        elif rec_yl == 100 - self.kk.tb_yl and not retained and (el <= 0 or self._hash("tb") % 2):
            xc = self.x(rec, 105)
            self._done("kickoff", f"{k} kicks off, touchback", xc, xc, who=k, scrimmage=False)
        else:                                              # the engine knows where the return ended, not where it began
            xc = self.x(rec, max(92 + self._hash("ko") % 9, self.yl if not retained else 0))
            who = f"{self._the(kicking)} get the ball back" if retained else f"returned to {self._spot(end)}"
            self._done("kickoff", f"{k} kicks off, {who}", end, xc, who=k, turnover=bool(retained), scrimmage=False)

    def punt(self):
        c = self._begin()
        super().punt()
        r, off, yl = c["picks"][0], c["off"], c["yl"]
        land = yl - r.net - self.punt_off[off]             # in the punting team's yards, like the engine's p_end
        mine = _team(self.teams[off])["name"]
        if c["td"] is not None:
            land = max(yl - 45, 6) if c["td"] != off else max(yl - 40, 2)
            self._done("punt", f"The {mine} punt and {self._the(c['td'])} take it to the end zone", 0, self.x(off, land),
                       who=self.teams[off], turnover=c["td"] == off)
        elif r.retained:
            self._done("punt", f"The {mine} punt and keep the ball", self.x(off, self.yl), self.x(off, self.yl),
                       who=self.teams[off], turnover=True)
        elif r.touchback or land <= 0:
            self._done("punt", f"The {mine} punt into the end zone, touchback", self.x(off, -3), self.x(off, -3), who=self.teams[off])
        else:
            end = min(max(round(land), 1), 99)             # (set_poss rounds the same spot)
            end = 100 - self.yl if not self.over else end
            h = self._hash("punt")
            run = 0 if h % 5 < 2 else min(1 + h // 7 % 12, max(end - 3, 0))      # two in five are not returned
            at = self._spot(self.x(off, end))
            tail = f", returned {run} yard{'s' * (run != 1)} to {at}" if run else f" to {at}, no return"
            self._done("punt", f"The {mine} punt {int(max(yl - end + run, 0))} yards{tail}", self.x(off, end), self.x(off, end - run),
                       who=self.teams[off])

    def field_goal(self):
        c = self._begin()
        off, before = c["off"], list(self.score)
        super().field_goal()
        k = _last(self.kk.team_kicker_name.get(self.teams[off])) or _team(self.teams[off])["name"]
        good, dist = self.score[off] > before[off], int(c["yl"] + 17)
        if c["td"] is not None:
            self._done("field_goal", f"{k}'s {dist}-yard field goal is blocked and run back", 0, self.x(off, c["yl"]), who=k, good=False)
            return
        side = 0 if good else (-1, 1)[self._hash("fg") % 2]
        self._done("field_goal", f"{k}'s {dist}-yard field goal is {'good' if good else 'no good'}", self.x(off, -9), self.x(off, -9), side,
                   who=k, good=good)


def sim_setup(cfg: Config, season: int, week: int | None, home: str, away: str, game: dict | None = None) -> tuple:
    """(model, GameSim keyword arguments, schedule row): the same setup as api.run_game (availability, players, on/off
    effects, weather, rest and travel). Not included: api's learning step, which re-weights thousands of finished sims
    and has no meaning for a single one."""
    from . import api
    from . import data as D
    from .availability import build_availability
    from .model import _with_weights
    from .players import build_player_model, onoff_effects
    from .travel import edge as travel_edge
    game = game or api.schedule_game(cfg, season, home, away, week)
    model = api.get_model(cfg, season, None)
    avail = build_availability(cfg, season, home, away, model, week=(game or {}).get("week") or week,
                               game_date=(game or {}).get("gameday"))
    onoff = None
    if float(cfg.players.get("onoff_strength", 0.0)) > 0:
        wts = D.season_weights(season, cfg)
        win = _with_weights(D.window_filter(api._MODEL_CACHE[("plays", season)], season, None, list(wts)), wts)
        onoff = {}
        for ti, ta in enumerate(avail.teams):
            cands = [pid for pid, ps in ta.players.items() if ps.p_play < 1 and ps.pos in ("RB", "WR", "TE")]
            for pid, eff in onoff_effects(win, ta.team, cands, float(cfg.players.get("k_onoff", 1500))).items():
                onoff[pid] = (ti, eff * float(cfg.players["onoff_strength"]))
    players = build_player_model(cfg, model, season, None, home, away, avail)
    wx_adj = None
    if game and bool(cfg.weather.get("enabled", True)):
        from .weather import adjustments, forecast, from_recorded, is_indoor
        wx = ({"source": "indoor", "roof": game.get("roof")} if is_indoor(game) else from_recorded(game)
              if game.get("home_score") is not None else forecast(game, cache_dir=cfg.resolve_path(cfg.data["cache_dir"])))
        wx_adj = adjustments(model.weather_eff, wx, float(cfg.weather.get("strength", 1.0))) if wx else None
    playoff = bool(game and game.get("game_type") not in (None, "REG"))
    return model, {"neutral": bool(game and game.get("location") == "Neutral"), "playoff": playoff, "players": players,
                   "availability": avail, "weather": wx_adj, "edge": travel_edge(game, cfg)["epa"], "onoff": onoff}, game


def _pregame(cfg: Config, season: int, week: int | None, home: str, away: str, game: dict | None) -> float:
    """Home win chance before kickoff for the win-chance line: this week's sim if there is one, else the betting spread."""
    from . import api
    try:
        s = api.cached_summary(api.RunRequest(home, away, season=season, week=week), cfg)
        if s:
            return float(s["win"]["home"]["p"])
    except Exception:
        pass
    line = (game or {}).get("spread_line")                 # nflverse: points the home team is favored by
    return NormalDist().cdf(float(line) / SIGMA) if line is not None else 0.55


def record_game(model, home: str, away: str, seed: int, pregame: float = 0.55, **kw) -> tuple[list[dict], TapeSim]:
    """Play one game and write it down: (plays, the finished TapeSim with .score and .stats)."""
    g = TapeSim(model, home, away, seed=seed, pregame=pregame, **kw)
    g.play_game()
    left = _Timeouts(home, away, bool(g.playoff))
    for p in g.tape:
        p["to"] = left.after(p["q"], "", p["who"] if p["kind"] == "timeout" else None)
    return g.tape, g


def simulate_tape(cfg: Config, season: int, week: int | None, home: str, away: str, seed: int | None = None,
                  game: dict | None = None) -> dict:
    """One simulated game as a tape. seed None: a new game every time (the number is in `sub`, to play it again)."""
    home, away = home.upper(), away.upper()
    if seed is None:
        seed = time.time_ns() // 1000 % 1_000_000
    model, kw, game = sim_setup(cfg, season, week, home, away, game)
    plays, _ = record_game(model, home, away, int(seed), _pregame(cfg, season, week, home, away, game), **kw)
    wk = (game or {}).get("week") or week
    label = _round(int(wk), kw["playoff"], season) if wk else f"{season} season"
    return _tape("sim", home, away, f"{label} · simulated game {seed}", plays)
