"""Learning from the grades: the correction comes only from games BEFORE the week, is cautious, never runs away,
and re-weights simulated games instead of inventing new ones."""
from __future__ import annotations

import numpy as np
import pytest

from gridsim import learn
from gridsim.config import load_config
from gridsim.engine import S, simulate


@pytest.fixture()
def lcfg(tmp_path, monkeypatch):
    monkeypatch.setenv("GRIDSIM_DATA", str(tmp_path / "GridSim Data"))
    monkeypatch.setenv("HOME", str(tmp_path))
    c = load_config(use_local=False)
    monkeypatch.setattr(type(c), "resolve_path", lambda self, p: tmp_path / p, raising=True)
    return c


def row(week, home, away, margin, pred, total=44.0, pred_total=46.0):
    return {"game_id": f"2026_{week:02d}_{away}_{home}", "season": 2026, "week": week, "home": home, "away": away,
            "margin": float(margin), "total": float(total), "pred_margin": float(pred), "pred_total": float(pred_total)}


def season(n_weeks=8, det_miss=6.0):
    """DET beats the predicted margin by det_miss every week (home or away); CHI is exactly as predicted."""
    rows = []
    for w in range(1, n_weeks + 1):
        rows.append(row(w, "DET", f"X{w}", 3 + det_miss, 3) if w % 2 else row(w, f"X{w}", "DET", -det_miss - 1, -1))
        rows.append(row(w, "CHI", f"Y{w}", 2, 2))
    return rows


def test_a_teams_misses_count_only_from_earlier_weeks_and_only_after_enough_games():
    s = learn.settings(load_config(use_local=False))
    rows = season(8)
    f5 = learn.team_form(rows, 5, s)                         # 4 games known: not enough yet
    assert f5["DET"]["games"] == 4 and f5["DET"]["avg_miss"] == pytest.approx(6.0) and f5["DET"]["form"] == 0.0
    f8 = learn.team_form(rows, 8, s)                         # week 8 itself is not used
    assert f8["DET"]["games"] == 7
    assert f8["DET"]["form"] == pytest.approx(6.0 * 7 / (7 + s["k"]))     # shrunk toward 0
    assert f8["CHI"]["form"] == 0.0
    # from the away side the miss has the other sign
    assert learn.team_form([row(1, "A", "B", 10, 0)], 2, {**s, "min_games": 1})["B"]["avg_miss"] == -10.0


def test_the_correction_for_a_game_moves_toward_the_team_that_keeps_beating_the_number(lcfg):
    cfg = lcfg
    rows = season(8)
    c = learn.correction(cfg, 2026, 9, "DET", "CHI", rows=rows)
    s = learn.settings(cfg)
    assert c["d_margin"] == pytest.approx(s["strength"] * 6.0 * 8 / (8 + s["k"]))
    assert learn.correction(cfg, 2026, 9, "CHI", "DET", rows=rows)["d_margin"] == pytest.approx(-c["d_margin"])
    assert c["center"] is None and c["stretch"] == 1.0     # too few games for a season average total
    big = learn.correction(cfg, 2026, 9, "DET", "CHI", rows=season(8, det_miss=60.0))
    assert big["d_margin"] == s["max_shift"]                # capped
    assert learn.correction(cfg, 2026, 3, "DET", "CHI", rows=rows) is None          # nothing to say in week 3
    assert learn.correction(cfg, 2026, None, "DET", "CHI", rows=rows) is None
    assert learn.correction(cfg.copy_with({"learn.enabled": False}), 2026, 9, "DET", "CHI", rows=rows) is None
    assert learn.correction(cfg, 2026, 9, "DET", "CHI") is None                     # no replay table yet


def test_the_replay_table_survives_a_half_written_line_and_keeps_one_row_per_game(lcfg):
    cfg = lcfg
    rows = season(3)
    learn._save_table(cfg, 2026, rows)
    p = learn.table_path(cfg, 2026)
    with open(p, "a", encoding="utf-8") as fh:
        fh.write(",".join(str(rows[0][k]) for k in learn.FIELDS) + "\n")          # the same game again
        fh.write("2026_04_A_B,2026,4,B,A,3")                                       # cut off
    back = learn.load_table(cfg, 2026)
    assert [r["game_id"] for r in back] == [r["game_id"] for r in sorted(rows, key=lambda r: (r["week"], r["game_id"]))]
    assert back[0]["pred_margin"] == pytest.approx(sorted(rows, key=lambda r: (r["week"], r["game_id"]))[0]["pred_margin"])


def test_changing_how_the_grades_are_used_keeps_the_replay_but_a_new_grade_means_fresh_sims(lcfg):
    cfg = lcfg
    softer = cfg.copy_with({"learn.strength": 0.25})
    assert learn.raw_hash(softer) == learn.raw_hash(cfg) and softer.hash != cfg.hash
    assert learn.table_path(softer, 2026) == learn.table_path(cfg, 2026)
    assert learn.raw_hash(cfg.copy_with({"sim.k_outcome": 61})) != learn.raw_hash(cfg)   # another model: another replay
    for other in ({"scanner.min_edge": 0.09}, {"notify.enabled": False}, {"tune.trials": 7}, {"display.price_filter": "x"}):
        assert learn.table_path(cfg.copy_with(other), 2026) == learn.table_path(cfg, 2026), other   # nothing the replay reads
    assert not learn.enabled(learn.raw_config(cfg)) and learn.raw_hash(learn.raw_config(cfg)) == learn.raw_hash(cfg)
    assert learn.stamp(cfg, 2026) == "none"
    learn._save_table(cfg, 2026, season(3))
    a = learn.stamp(cfg, 2026)
    learn._save_table(cfg, 2026, season(4))
    assert a not in ("none", "off") and learn.stamp(cfg, 2026) != a
    assert learn.stamp(learn.raw_config(cfg), 2026) == "off"


def test_the_tilt_hits_its_targets_with_real_simulated_scores_only():
    rng = np.random.default_rng(3)
    hp = np.round(rng.normal(24, 10, 2000)).clip(0)
    ap = np.round(rng.normal(21, 10, 2000)).clip(0)
    idx = learn.tilt_indices(hp, ap, 2.5, -1.5, seed=7)
    m, t = hp - ap, hp + ap
    assert m[idx].mean() - m.mean() == pytest.approx(2.5, abs=0.1)
    assert t[idx].mean() - t.mean() == pytest.approx(-1.5, abs=0.4)
    assert abs(m[idx].std() - m.std()) < 0.5                 # the spread of outcomes stays what the sim said
    assert len(set(idx.tolist())) > 1500                      # most games kept; none invented
    assert np.array_equal(idx, learn.tilt_indices(hp, ap, 2.5, -1.5, seed=7))      # same seed, same games
    assert learn.tilt_indices(hp, ap, 0.0, 0.0, seed=7) is None
    assert learn.tilt_indices(hp[:10], ap[:10], 2.0, 0.0, seed=7) is None           # too few games to re-weight
    assert learn.tilt_indices(np.full(500, 20.0), np.full(500, 17.0), 2.0, 0.0, seed=1) is None   # nothing to tilt
    assert learn.tilt_indices(hp, ap, 80.0, 0.0, seed=7) is None                     # impossible: left alone


def test_a_simulation_is_corrected_after_it_ran_and_says_what_it_did(model_2025):
    raw = simulate(model_2025, "MIN", "GB", 400, seed=5)
    m0 = float((raw.col("pts", 0) - raw.col("pts", 1)).mean())
    t0 = float((raw.col("pts", 0) + raw.col("pts", 1)).mean())
    corr = {"d_margin": 2.0, "stretch": 1.2, "center": t0 - 5.0, "max_shift": 6.0,
            "home": {"team": "MIN", "games": 8, "avg_miss": 6.0, "form": 4.0},
            "away": {"team": "GB", "games": 8, "avg_miss": 0.0, "form": 0.0}}
    post, info = learn.make_post(corr, 5)
    r = simulate(model_2025, "MIN", "GB", 400, seed=5, post=post)
    assert info["applied"] and info["raw_margin"] == pytest.approx(m0) and info["raw_total"] == pytest.approx(t0)
    assert float((r.col("pts", 0) - r.col("pts", 1)).mean()) == pytest.approx(m0 + 2.0, abs=0.15)
    assert float((r.col("pts", 0) + r.col("pts", 1)).mean()) == pytest.approx(t0 + 1.0, abs=0.6)     # 0.2 x 5 above the centre
    # every kept game is one of the simulated games, whole: box scores still add up
    for t in (0, 1):
        assert np.array_equal(r.col("pts", t), sum(r.col(q, t) for q in ("q1", "q2", "q3", "q4", "ot")))
    rows = {tuple(x) for x in raw.stats.reshape(raw.n, -1).tolist()}
    assert all(tuple(x) in rows for x in r.stats.reshape(r.n, -1).tolist())
    text = learn.describe(info)
    assert "toward MIN" in text and "MIN has done 6.0 pts a game better" in text and "total moved +1.0" in text
    assert text.startswith("learned from this season's grades: margin moved")
    only_total = learn.describe({**info, "d_margin": 0.0})
    assert only_total.startswith("total moved +1.0") and "grades" not in only_total     # no result was used for it
    assert learn.total_center([], 5, {"total_center_min_games": 0}) is None
    assert learn.make_post(None, 5) == (None, {}) and learn.describe({}) is None
    assert S["pts"] == 0
