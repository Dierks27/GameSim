"""Who passes and who runs: the sim must run the ball when it is far ahead, and throw more on defenses that are
thrown on more."""
from __future__ import annotations

import pytest

from gridsim import data as D
from gridsim.config import load_config
from gridsim.model import _with_weights
from gridsim.playcall import build_playcall


@pytest.fixture(scope="module")
def snaps(plays_2025):
    cfg = load_config(use_local=False)
    wts = D.season_weights(2025, cfg)
    window = _with_weights(D.window_filter(plays_2025, 2025, 12, list(wts)), wts)
    return cfg, window, window.filter(~D.garbage_time_mask(cfg))


def _late_first_down(pc, diff: int) -> float:
    teams = sorted(pc.team_pass_offset)
    return sum(pc.p_pass(t, 1, 10, 60, diff, 0) for t in teams) / len(teams)


def test_a_team_far_ahead_runs_the_ball(snaps):
    cfg, window, tendency = snaps
    assert cfg.data["garbage_time"]["apply_to_playcall"] is False          # what ships
    now, before = build_playcall(window, cfg), build_playcall(tendency, cfg)
    assert _late_first_down(now, 24) < _late_first_down(before, 24) - 0.03   # the decided games are what teaches it
    assert _late_first_down(now, 24) < _late_first_down(now, 0) < _late_first_down(now, -24)
    assert abs(_late_first_down(now, 0) - _late_first_down(before, 0)) < 0.01      # a close game: as it was


def test_a_defense_that_is_thrown_on_more_is_thrown_on_more(snaps):
    cfg, window, _ = snaps
    pc = build_playcall(window, cfg)
    off = pc.def_pass_offset
    assert len(off) == 32 and all(abs(v) < 0.4 for v in off.values())
    most, least = max(off, key=off.get), min(off, key=off.get)
    args = ("KC", 1, 10, 60, 0, 0)
    assert pc.p_pass(*args, opp=most) > pc.p_pass(*args) > pc.p_pass(*args, opp=least)
    assert pc.p_pass(*args, opp="nobody") == pc.p_pass(*args)
    assert build_playcall(window, cfg.copy_with({"playcall.k_def_pass": 0})).def_pass_offset == {}
    # shrunk harder, smaller
    soft = build_playcall(window, cfg.copy_with({"playcall.k_def_pass": 3000})).def_pass_offset
    assert abs(soft[most]) < abs(off[most])


def test_fourth_down_decisions_are_learned_without_the_decided_games(snaps):
    cfg, window, tendency = snaps
    ship, plain = build_playcall(window, cfg, fourth=tendency), build_playcall(tendency, cfg)
    assert ship.go_table == plain.go_table and ship.fg_by_yl == plain.fg_by_yl
    assert ship.team_go_offset == plain.team_go_offset and ship.pass_table != plain.pass_table
    assert build_playcall(window, cfg).go_table != plain.go_table


def test_the_shipped_model_uses_both(model_2025):
    assert model_2025.playcall.def_pass_offset
    assert isinstance(model_2025.playcall.pass_table, dict)
