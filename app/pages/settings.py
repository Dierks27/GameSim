"""Settings: config.yaml editor (values + their inline comments, line-preserving save with a backup), your data
folder (backups, restore, bring in an old GridSim folder, recover a lost week), data refresh with per-source
freshness, notification test, the key for the sportsbook comparison, and the recommended Windows schedule."""
from __future__ import annotations

import math
import os
import sys
from pathlib import Path

import streamlit as st

import common

common.via_app(common.SETTINGS_PAGE)
import helpers
from gridsim import userdata
from gridsim.config import DEFAULT_CONFIG_PATH, REPO_ROOT, data_dir, load_config

hr = common.hr
ss = st.session_state
s = common.settings()
cfg = common.cfg()
# GRIDSIM_GUI_CONFIG lets tests point the editor at a scratch copy; normally this is the repo's config.yaml.
CFG_PATH = Path(os.environ.get("GRIDSIM_GUI_CONFIG") or DEFAULT_CONFIG_PATH)

common.page_header("Settings", "Model configuration, data, notifications, sportsbooks and the recommended schedule.")
tab_cfg, tab_mine, tab_data, tab_note, tab_books, tab_sched = st.tabs(
    ["Config", "Your data", "Data", "Notifications", "Sportsbooks", "Schedule"])

# ======================================================================================================
with tab_cfg:
    from gridsim.config import LOCAL_CONFIG_PATH, load_local, save_local
    try:
        text = CFG_PATH.read_text(encoding="utf-8")
        entries = helpers.parse_config(text)
        cur = load_config()                      # shipped config.yaml + your config.local.yaml
        local = load_local()
    except Exception as e:
        st.error(f"Could not read the settings: {type(e).__name__}: {e}")
        st.stop()

    def _get(d, path):
        for k in path:
            if not isinstance(d, dict) or k not in d:
                return None, False
            d = d[k]
        return d, True

    st.caption(f"Config hash **{cur.hash}**. Your changes are saved to `{LOCAL_CONFIG_PATH.name}` (only the values "
               "you changed), so updating GridSim never wipes them; `config.yaml` keeps the shipped defaults and the "
               "descriptions. Values marked **(yours)** differ from the default. A new hash means cached sims are "
               "recomputed on the next run.")
    if ss.get("cfg_saved"):
        st.success(ss.pop("cfg_saved"))
    sections = list(dict.fromkeys(e["section"] for e in entries))
    with st.form("cfg_form", border=False):
        new_vals, shown = {}, {}
        for sec in sections:
            sec_entries = [e for e in entries if e["section"] == sec]
            head = sec_entries[0] if sec_entries and sec_entries[0]["path"] == (sec,) else None
            n_edit = sum(e["editable"] for e in sec_entries)
            n_mine = sum(1 for e in sec_entries if e["editable"] and _get(local, e["path"])[1])
            with st.expander(f"**{sec}** · {n_edit} editable" + (f" · {n_mine} yours" if n_mine else ""), expanded=False):
                if head and (head["doc"] or head["comment"]):
                    st.caption(" ".join(x for x in (head["doc"], head["comment"]) if x))
                for e in sec_entries:
                    if e["path"] == (sec,):
                        continue
                    name = ".".join(e["path"][1:])
                    desc = " ".join(x for x in (e["doc"], e["comment"]) if x)
                    if e["kind"] == "section":
                        st.markdown(f"**{name}**" + (f" — <span style='color:var(--muted, #898781)'>{hr.esc(desc)}</span>"
                                                     if desc else ""), unsafe_allow_html=True)
                        continue
                    val, has = _get(cur.raw, e["path"])
                    val = val if has else e["value"]
                    mine = _get(local, e["path"])[1]
                    label = name + ("  (yours)" if mine else "")
                    shown[e["path"]] = val
                    c1, c2 = st.columns([2, 3], vertical_alignment="center")
                    wkey = "cfg__" + "__".join(e["path"])
                    with c1:
                        if e["kind"] == "bool":
                            new_vals[e["path"]] = st.toggle(label, value=bool(val), key=wkey)
                        elif e["kind"] == "int" and not (isinstance(val, float) and not val.is_integer()):
                            shown[e["path"]] = int(val)
                            new_vals[e["path"]] = st.number_input(label, value=int(val), step=1, key=wkey)
                        elif e["kind"] in ("int", "float"):     # a whole-number setting holding a tuned 63.67: as it is
                            v = float(val)
                            step = 10.0 ** (math.floor(math.log10(abs(v))) - 1) if v else 0.01
                            new_vals[e["path"]] = st.number_input(label, value=v, step=step, format="%g", key=wkey)
                        elif e["kind"] == "str":
                            new_vals[e["path"]] = st.text_input(label, value=str(val), key=wkey)
                        else:
                            st.text_input(label, value=e["raw"], disabled=True, key=wkey,
                                          help="Lists / mappings can't be edited here.")
                    with c2:
                        st.caption((desc or "—") + (f" · default: {e['value']!r}" if mine else ""))
        saved = st.form_submit_button("Save changes", type="primary", icon=":material/save:")
    if saved:
        changes = {p: v for p, v in new_vals.items() if v != shown[p]}
        if not changes:
            st.info("Nothing changed.")
        else:
            before = cur.hash
            defaults = {e["path"]: e["value"] for e in entries}
            for path, v in changes.items():
                node = local
                for k in path[:-1]:
                    node = node.setdefault(k, {})
                if v == defaults.get(path):
                    node.pop(path[-1], None)            # back to the default: drop it from your settings
                else:
                    node[path[-1]] = v
            try:
                save_local(local)
                new = load_config()
            except Exception as e:
                st.error(f"Not saved — {type(e).__name__}: {e}")
            else:
                lst = ", ".join(f"{'.'.join(p)} = {v!r}" for p, v in changes.items())
                ss["cfg_saved"] = f"Saved {len(changes)} change(s): {lst}. Config hash {before} → **{new.hash}**."
                if ("display", "phone_access") in changes:
                    ss["cfg_saved"] += " **Close GridSim and start it again** for the phone setting to take effect."
                st.rerun()
    if LOCAL_CONFIG_PATH.exists():
        with st.popover("Reset to defaults", icon=":material/restart_alt:"):
            st.markdown("Removes all your changes (a backup is kept as `config.local.yaml.bak`).")
            if st.button("Yes, reset all settings", type="primary"):
                userdata.auto_backup(cfg, "before-reset")
                userdata.note_settings_reset()
                LOCAL_CONFIG_PATH.with_name(LOCAL_CONFIG_PATH.name + ".bak").write_bytes(LOCAL_CONFIG_PATH.read_bytes())
                LOCAL_CONFIG_PATH.unlink()
                ss["cfg_saved"] = "All settings are back to the defaults."
                st.rerun()

# ======================================================================================================
with tab_mine:
    def _open(path: Path) -> None:
        path.mkdir(parents=True, exist_ok=True)
        os.startfile(str(path))  # type: ignore[attr-defined]  # Windows only (button hidden elsewhere)

    stt = userdata.status(cfg)
    if ss.get("ud_msg"):
        kind, msg = ss.pop("ud_msg")
        (st.success if kind == "ok" else st.error)(msg)
    common.callout("Everything GridSim can't download again — locked-in predictions, the Kalshi record and price "
                   "history, your lineup changes, tuning and check-ups, your settings — lives in <b>your data "
                   "folder</b>, outside the GridSim program folder. Updating, re-installing or deleting the program "
                   "folder never touches it, and it is backed up automatically after <b>Lock in</b>, <b>Grade</b>, "
                   "the weekly run and once a day.", tone="good")
    newest = stt["backups"][0] if stt["backups"] else None
    st.html(common.kv_html([
        ("Data folder", hr.esc(str(stt["data_dir"])), ", ".join(f"{v} {k}" for k, v in stt["counts"].items())),
        ("Backups", hr.esc(str(stt["backup_dir"])),
         (f"{len(stt['backups'])} backups, newest {common.mtime_text(newest)}" if newest else "none yet")
         + (" · OneDrive keeps a copy off this PC" if "onedrive" in str(stt["backup_dir"]).lower() else "")),
    ]))
    b1, b2, b3 = st.columns(3)
    if b1.button("Back up now", type="primary", icon=":material/backup:", width="stretch"):
        try:
            pth = userdata.backup(cfg, "manual")
            ss["ud_msg"] = ("ok", f"Backed up to {pth}")
        except Exception as e:
            ss["ud_msg"] = ("err", f"Backup failed — {type(e).__name__}: {e}")
        ss["_status"] = None
        st.rerun()
    if sys.platform == "win32":
        if b2.button("Open data folder", icon=":material/folder_open:", width="stretch"):
            _open(stt["data_dir"])
        if b3.button("Open backups folder", icon=":material/folder_open:", width="stretch"):
            _open(stt["backup_dir"])

    st.markdown("##### Bring in data from an old GridSim folder")
    st.caption("For an older GridSim folder (or a copy of one) that still has your predictions and records. In "
               "Explorer, hold **Shift**, right-click the folder → **Copy as path**, and paste it here. GridSim "
               "<b>adds</b> what's missing — nothing you have now is overwritten or lost — and backs up first.",
               unsafe_allow_html=True)
    # The installed program: when it took over background jobs that ran from an older GridSim folder, it wrote that
    # folder down (gridsim.schedule.repoint -> old_install.txt in the program's state folder). Offer it here.
    found_old = None
    try:
        from gridsim import installed as _installed, schedule as _schedule
        if _installed.is_installed():
            found_old = _schedule.old_install()
            if found_old and not Path(found_old).is_dir():
                found_old = None
    except Exception:
        found_old = None
    if found_old and "ud_old" not in ss:
        ss["ud_old"] = found_old
    old_dir = st.text_input("Old GridSim folder", key="ud_old", placeholder=r"C:\Users\you\Desktop\GameSim-claude-friendly-turing-wk7xhb")
    if found_old and old_dir.strip() == found_old:
        st.caption("Filled in for you: this is the folder GridSim ran from before it was installed.")
    if st.button("Bring it in", icon=":material/move_to_inbox:", disabled=not old_dir.strip()):
        try:
            rep = userdata.import_folder(old_dir, cfg)
            ss["ud_msg"] = ("err" if rep.get("failed") else "ok",
                            ("Partly done — " if rep.get("failed") else "Done — ")
                            + userdata.format_report(rep).replace("\n", "  \n"))
        except ValueError as e:
            ss["ud_msg"] = ("err", f"Nothing was changed — {e}")
        except Exception as e:
            ss["ud_msg"] = ("err", f"Stopped with an error ({type(e).__name__}: {e}). Anything already brought in "
                                   "stays; pressing Bring it in again is safe.")
        ss["_status"] = None
        st.rerun()

    st.markdown("##### Restore a backup")
    if stt["backups"]:
        def _blabel(p) -> str:
            p = Path(p)
            info = userdata.backup_info(p)
            c = info.get("counts") or {}
            where = "" if info.get("host") in (None, userdata.host()) else f" · from {info['host']}"
            return (f"{common.mtime_text(p)} · {info.get('reason', '?')} · {c.get('predictions', '?')} predictions, "
                    f"{c.get('signal records', '?')} signal records{where} · {p.stat().st_size / 1e6:.1f} MB")
        lost = set(stt.get("lost_backups") or [])
        opts = sorted(stt["backups"], key=lambda p: (p != stt["restore_candidate"], p not in lost))
        pick = st.selectbox("Backup", opts, format_func=_blabel, key="ud_pick")
        st.caption("Restoring brings back everything in that backup that's missing now. Nothing current is deleted "
                   "or overwritten (your current version is backed up first).")
        if st.button("Restore this backup", icon=":material/settings_backup_restore:"):
            try:
                rep = userdata.restore(pick, cfg)
                ss["ud_msg"] = ("err" if rep.get("failed") else "ok",
                                "Restored — " + userdata.format_report(rep).replace("\n", "  \n"))
            except Exception as e:
                ss["ud_msg"] = ("err", f"Restore failed — {e}. Pressing Restore again is safe.")
            ss["_status"] = None
            st.rerun()
    else:
        st.caption("No backups yet — the first one is made after your next Lock in, Grade or **Back up now**.")

    with st.expander("Where backups go"):
        cur_dir = (cfg.raw.get("backup") or {}).get("dir") or ""
        nd = st.text_input("Backup folder (empty = automatic)", value=cur_dir, key="ud_bdir",
                           help="Automatic = your OneDrive folder\\GridSim Backups when OneDrive is set up (a copy off "
                                "this PC), else your user folder\\GridSim Backups. A USB drive works too, e.g. "
                                "E:\\GridSim Backups.")
        if st.button("Save backup folder") and nd.strip() != cur_dir:
            from gridsim.config import load_local, save_local
            target = userdata.normalize_dir(nd) if nd.strip() else None
            if nd.strip() and target is None:
                st.error("Please type a full folder path, such as E:\\GridSim Backups (with the drive letter).")
            else:
                try:
                    if target is not None:
                        target.mkdir(parents=True, exist_ok=True)
                        probe = target / ".gridsim-write-test"
                        probe.write_text("ok")
                        probe.unlink()
                    loc = load_local()
                    loc.setdefault("backup", {})
                    if target is None:
                        loc["backup"].pop("dir", None)
                    else:
                        loc["backup"]["dir"] = str(target)
                    save_local(loc)
                    userdata.remember_backup_dir(userdata.backup_dir(load_config()))
                    ss["ud_msg"] = ("ok", f"Backups now go to {userdata.backup_dir(load_config())}")
                    st.rerun()
                except OSError as e:
                    st.error(f"GridSim can't write to that folder ({e}). Pick another one.")

    with st.expander("Recover a lost week (after a data loss)"):
        st.caption("Only for weeks whose data is gone and not in any backup. **Kalshi closing prices** come back from "
                   "Kalshi's public price history (marked *backfilled*). **Predictions** are re-simulated using only "
                   "data from before that week and marked *reconstructed*: they show up separately on the "
                   "Scorecard but never count toward your record or the Signals trust — only predictions locked in "
                   "before kickoff do.")
        rc1, rc2 = st.columns(2)
        try:
            _cur_week = int(s["week"] or common.slate(s["season"], None)[1])
        except Exception:
            _cur_week = 3
        r_season = rc1.number_input("Season", 2021, 2100, int(s["season"]), key="ud_rs")
        r_week = rc2.number_input("Week", 2, 22, max(2, _cur_week - 1), key="ud_rw",
                                  help="Predictions can be re-created from week 2 on (week 1 has no earlier week).")
        x1, x2 = st.columns(2)
        if x1.button("Fill in missing Kalshi closing prices", width="stretch"):
            with st.spinner("Reading Kalshi's price history …"):
                try:
                    from gridsim.scanner import backfill_closing_prices
                    rep = backfill_closing_prices(cfg, int(r_season), int(r_week), verbose=False)
                    ss["ud_msg"] = ("ok", f"Filled {rep['filled']} of {rep['needed']} missing closing prices"
                                    + (f" ({rep['no_history']} had no history on Kalshi)." if rep["no_history"] else "."))
                except Exception as e:
                    ss["ud_msg"] = ("err", f"{type(e).__name__}: {e}")
            st.rerun()
        if x2.button("Re-create that week's predictions", width="stretch"):
            with st.status(f"Re-simulating week {int(r_week)} with data from before it …", expanded=True) as stbox:
                log = st.empty()
                try:
                    from gridsim.live import reconstruct_week
                    with common.capture_output(log, keep_lines=6):
                        paths = reconstruct_week(cfg, int(r_season), int(r_week), sims=int(s["sims"]),
                                                 seed=int(s["seed"]), use_players=bool(s.get("players", True)))
                    stbox.update(label=f"{len(paths)} reconstructed predictions", state="complete", expanded=False)
                except Exception as e:
                    stbox.update(label="Failed", state="error")
                    st.error(f"{type(e).__name__}: {e}")

# ======================================================================================================
with tab_data:
    season = s["season"]

    @st.cache_data(ttl=900, show_spinner="Checking nflverse release times …")
    def _fresh(season_: int) -> dict:
        from gridsim.availability import source_freshness
        return source_freshness(common.cfg(), season_)

    c1, c2 = st.columns([2, 3], vertical_alignment="center")
    go = c1.button("Refresh data now", type="primary", width="stretch", icon=":material/refresh:")
    c2.caption(f"Downloads the {season} play-by-play and schedules (nflverse), then rosters, depth charts and injury "
               "reports. Takes a minute or two.")
    if go:
        with st.status("Refreshing data …", expanded=True) as status:
            log = st.empty()
            try:
                from gridsim.availability import refresh_availability
                from gridsim.data import refresh_all
                with common.capture_output(log, keep_lines=8):
                    refresh_all(cfg, [season])
                    refresh_availability(cfg, season)
                for f in (common.slate, common.schedule_index, common.team_roster, _fresh):
                    f.clear()
                status.update(label="Data refreshed", state="complete", expanded=False)
            except Exception as e:
                status.update(label="Refresh failed", state="error")
                st.error(f"{type(e).__name__}: {e}")

    st.markdown("##### Sources")
    try:
        fr = _fresh(season)
        common.table([{"source": k, "downloaded": (v.get("downloaded") or "–").replace("T", " "),
                       "nflverse updated": (v.get("nflverse_updated") or "–").replace("T", " ").replace("Z", " UTC")}
                      for k, v in fr.items()])
    except Exception as e:
        st.warning(f"Freshness check failed ({e}).")
    st.markdown("##### Local cache files")
    cdir = cfg.resolve_path(cfg.data["cache_dir"])
    files = sorted(cdir.glob("*")) if cdir.exists() else []
    common.table([{"file": p.name, "modified": common.mtime_text(p), "size (MB)": round(p.stat().st_size / 1e6, 1)}
                  for p in files if p.is_file()], fmt={"size (MB)": "%.1f"}, height=420)
    st.caption(f"Current-season files older than {cfg.data['refresh_hours']} h are re-downloaded automatically on the next "
               "run; completed seasons never go stale.")

# ======================================================================================================
with tab_note:
    from gridsim import notify
    env = notify.load_env()
    nc = cfg.notify
    ntfy_on, discord_on = bool(env.get(nc["ntfy_topic_env"])), bool(env.get(nc["discord_webhook_env"]))
    toast_on = bool(nc.get("windows_toast")) and sys.platform == "win32"
    st.html(common.kv_html([
        ("ntfy push", "configured" if ntfy_on else "<span class='muted'>not set</span>", f"{nc['ntfy_topic_env']} in .env"),
        ("Discord", "configured" if discord_on else "<span class='muted'>not set</span>", f"{nc['discord_webhook_env']} in .env"),
        ("Windows toast", "on" if toast_on else "<span class='muted'>off</span>",
         "this PC" if sys.platform == "win32" else "only on Windows"),
    ]))
    if st.button("Send test notification", icon=":material/notifications:"):
        log = st.empty()
        try:
            with common.capture_output(log):
                sent = notify.send(cfg, "GridSim test", "test notification")
        except Exception as e:
            sent = None
            st.error(f"{type(e).__name__}: {e}")
        if sent:
            st.success("Reached: " + ", ".join(sent))
        elif sent is not None:
            st.warning("No channel reached — none is configured (or all failed, see above). Create a `.env` file in "
                       f"your data folder ({data_dir()}) with `{nc['ntfy_topic_env']}=your-private-topic` (free ntfy app on your phone) "
                       f"and/or `{nc['discord_webhook_env']}=https://discord.com/api/webhooks/…`.")
    st.caption(f"`.env` lives in your data folder: `{data_dir() / '.env'}` (one left in the GridSim program folder by an "
               "older version is moved there automatically). Values are never shown here.")

# ======================================================================================================
with tab_books:
    from urllib.parse import urlsplit

    from gridsim import books, notify
    bconf = {**books.DEFAULTS, **(cfg.raw.get("books") or {})}
    key_name = bconf["key_env"]
    # The service's address is written down in one place (gridsim/books.py); its website is that name without "api.".
    odds_site = "https://" + (urlsplit(books.URL_SPORTS).hostname or "").removeprefix("api.")

    def _save_key(value: str, said: str) -> None:
        """Write the key into the data folder's .env and say so. The key itself is never shown, printed or logged."""
        try:
            where = notify.set_env(key_name, value)
        except ValueError as e:                    # (the text names the problem, never the value)
            ss["bk_msg"] = ("err", f"The key was not saved. {e}")
        except OSError as e:
            ss["bk_msg"] = ("err", f"The key was not saved: GridSim could not write `{data_dir() / '.env'}` "
                                   f"({type(e).__name__}). If that file is open in Notepad, close it and try again.")
        else:
            ss["bk_msg"] = ("ok", f"{said} It is kept in `{where}`."
                            + (f" A key is also set as a Windows environment variable ({key_name}); GridSim uses "
                               "that one, not the one saved here." if os.environ.get(key_name, "").strip() else ""))

    if ss.get("bk_msg"):
        kind, msg = ss.pop("bk_msg")
        (st.success if kind == "ok" else st.error)(msg)
    st.markdown(
        f"**What this is.** GridSim can put a second price next to every Kalshi contract: the fair chance worked out "
        f"from the lines of up to {len(bconf['bookmakers'])} sportsbooks, so a Kalshi price that is out of line with "
        "them stands out. GridSim records each such gap and grades it after the game; whether those gaps are worth "
        "anything is not known until that record has grown (Signals page).")
    st.markdown(
        "**What it needs.** The sportsbook lines come from The Odds API, a separate service, and it asks for a key. "
        f"The key is free: sign up with your e-mail address at [{odds_site}]({odds_site}) and choose the free plan "
        f"({bconf['monthly_credits']} lookup credits a month, which is what GridSim plans for). The key arrives by "
        "e-mail. It only lets GridSim read sportsbook lines; it is not an account at a sportsbook.")

    bst = books.status(cfg)
    in_file = bool(notify.read_env().get(key_name))
    env_file = notify.env_path()
    kept_in = env_file if env_file is not None and env_file.parent == data_dir() else data_dir() / ".env"
    if bst["has_key"]:
        key_html = "Key saved" + (f" (ends …{hr.esc(bst['key_tail'])})" if bst["key_tail"] else "")
        key_note = ("set as a Windows environment variable" + (", which wins over the one saved here" if in_file else "")
                    if bst["key_from_environment"] else f"{hr.esc(key_name)} in {hr.esc(kept_in.name)}")
    else:
        key_html, key_note = "<span class='muted'>not set</span>", ""
    st.html(common.kv_html([("Key", key_html, key_note),
                            ("Kept in", hr.esc(str(kept_in)), "a text file in your data folder, part of every backup")]))
    if not bst["has_key"] and bst["enabled"]:
        st.info("Sportsbook comparison is off: no key is saved yet.")
    elif bst["error_kind"] == "key":
        st.error(bst["message"])
    elif bst["error_kind"] or bst["level"] == "paused":
        st.warning(bst["message"])
    else:
        st.info(bst["message"])

    def _take_key() -> None:
        """Runs when Save key is pressed, before the page is drawn again: empty the box, so that the key does not
        stay in it (or in this session's memory) whatever happens next."""
        ss["bk_typed"], ss["bk_key"] = ss.get("bk_key") or "", ""

    with st.form("bk_form", clear_on_submit=True, border=False):
        st.text_input("Key from The Odds API", type="password", key="bk_key",
                      placeholder="paste the key from the e-mail here",
                      help="The key is a row of letters and digits, without spaces. GridSim never shows it again "
                           "after saving: only its last three characters.")
        save = st.form_submit_button("Save key", type="primary", icon=":material/key:", on_click=_take_key)
    typed = (ss.pop("bk_typed", None) or "").strip()
    if save:
        ss.pop("bk_wait", None)
        if not typed:
            ss["bk_msg"] = ("err", "Nothing was saved: paste the key into the box first.")
        else:
            with st.spinner("Asking The Odds API whether it knows this key …"):
                chk = books.check_key(typed, cfg)          # the free call: costs no lookup credit
            if chk["ok"]:
                left = chk.get("remaining")
                _save_key(typed, "Key saved. " + chk["message"]
                          + (" They start again on the 1st." if chk["status"] != 200 else
                             "" if left is None else
                             " No lookup credits are left this month; they start again on the 1st." if left <= 0 else
                             f" {left} lookup credits are left this month."))
            elif chk["ok"] is False:
                ss["bk_msg"] = ("err", "The key was not saved. " + chk["message"])
            else:                                          # no answer: keep it in this session only, and ask
                ss["bk_wait"] = (typed, chk["message"])
        st.rerun()
    if ss.get("bk_wait"):
        st.warning("**The key was NOT saved, because it could not be checked.** " + ss["bk_wait"][1] + " Check the "
                   "internet connection, then paste the key and press **Save key** again. Or press **Save anyway** "
                   "to save it unchecked: GridSim then finds out at its next look at the sportsbooks whether the key "
                   "works, and this page says so.")
        w1, w2, _ = st.columns([1.2, 1.2, 4])
        if w1.button("Save anyway", icon=":material/save:", key="bk_anyway"):
            _save_key(ss.pop("bk_wait")[0], "Key saved without checking it.")
            st.rerun()
        if w2.button("Don't save", key="bk_drop"):
            ss.pop("bk_wait", None)
            st.rerun()
    if in_file:
        if st.button("Remove key", icon=":material/delete:", key="bk_remove"):
            ss.pop("bk_wait", None)
            try:
                notify.remove_env(key_name)
            except (ValueError, OSError) as e:
                ss["bk_msg"] = ("err", "The key was not removed"
                                + (f". {e}" if isinstance(e, ValueError) else
                                   f": GridSim could not write `{kept_in}` ({type(e).__name__}). If that file is open "
                                   "in Notepad, close it and try again."))
            else:
                ss["bk_msg"] = ("ok", f"Key removed from `{kept_in}`. "
                                + (f"A key is still set as a Windows environment variable ({key_name}), and GridSim "
                                   "keeps using that one." if os.environ.get(key_name, "").strip() else
                                   "Sportsbook comparison is off now. The record of gaps made so far is kept."))
            st.rerun()
    st.caption(
        "GridSim looks at the sportsbooks a few times a day in a game week (about 23 looks in a normal week) and more "
        "often on game days: about a day, 6 hours, 2 hours and 45 minutes before each kickoff time. It never looks "
        "when a page is opened, only as part of a price check, so the PC has to be on and the background jobs running "
        "(Schedule tab) or GridSim open. It looks less often by itself when the month's free credits would not last.")
    st.caption(
        f"A key set as a Windows environment variable named `{key_name}` wins over the one saved here. The saved key "
        f"is one line in `{kept_in}`, a plain text file in your data folder. That file is part of every backup, so "
        "your backups hold the key too"
        + (" (they go to OneDrive)" if "onedrive" in str(userdata.backup_dir(cfg)).lower() else "")
        + ". GridSim sends the key to The Odds API only, and never shows it or writes it anywhere else.")

# ======================================================================================================
with tab_sched:
    try:
        sec = helpers.readme_section((REPO_ROOT / "README.md").read_text(encoding="utf-8"), "## Scheduling")
    except OSError:
        sec = None
    import time

    from gridsim import installed, schedule
    # Asking Windows takes four hidden schtasks calls, and this page reruns at every click in any of its tabs:
    # keep the answer for a few seconds (a press of one of the two buttons below asks again at once).
    if "_sched" not in ss or time.monotonic() - ss["_sched"][0] > 20:
        ss["_sched"] = (time.monotonic(), schedule.status())
    sched = ss["_sched"][1]
    if not sched["supported"]:
        st.info(sched["message"])
    else:
        st.markdown("**Background jobs** do GridSim's regular work by themselves, also while GridSim is closed. "
                    "Windows starts them for you, and no windows pop up.")
        sched_state = st.container()            # filled below, once a button press has been dealt with
        b_on, b_off, _ = st.columns([1.7, 1.2, 4])
        turn_on = b_on.button("Turn background jobs on", type="primary", icon=":material/play_circle:", key="sched_on")
        turn_off = b_off.button("Turn them off", icon=":material/stop_circle:", key="sched_off")
        sched_done, sched_problem = False, None
        if turn_on or turn_off:
            try:
                with st.spinner("Asking Windows…"):
                    sched_done = bool(schedule.install() if turn_on else schedule.remove())
            except schedule.ScheduleError as e:
                sched_problem = str(e)
            except Exception as e:
                sched_problem = f"The background jobs could not be changed ({type(e).__name__}: {e})."
            ss["_sched"] = (time.monotonic(), schedule.status())
            sched = ss["_sched"][1]
        with sched_state:
            lead = "Done. " if sched_done else ""
            if sched_problem:
                st.error(sched_problem)
                st.caption("If this keeps happening, take a screenshot of this page. A possible cause: the jobs were "
                           "once set up from a window started with \"Run as administrator\"; Windows then lets only "
                           "an administrator change them. In that case open the Windows app **Task Scheduler**, "
                           "delete the four entries whose names start with \"GridSim\", and press the button again.")
            if sched["state"] == "on":
                st.success(lead + "Background jobs are **on**. Windows runs the four jobs below by itself.")
            elif sched["state"] == "off":
                st.info(lead + "Background jobs are **off**. GridSim still does what is due each time you start it; "
                        "with the jobs on, that also happens while GridSim is closed.")
            elif sched["state"] == "partial":
                st.warning(lead + sched["message"] + " Press **Turn background jobs on** to set all four up for "
                           "this GridSim.")
            else:
                st.warning(sched["message"])
        now = {t["name"]: t["detail"] for t in sched["tasks"]}
        common.table([{"job": name, "when": job["when"], "what it does": job["what"], "now": now.get(name, "–")}
                      for name, job in schedule.JOBS.items()], nowrap=("job", "now"))
        st.caption("The jobs run while you are signed in to Windows (a locked screen is fine). If the PC was off or "
                   "asleep at the time, the Tuesday and Friday jobs run as soon as it is back on. What each job did "
                   f"is written to `{data_dir() / 'logs' / 'scheduled.log'}`. Phone alerts are sent only if you set "
                   "them up (Notifications tab)."
                   + ("" if installed.is_installed() or not (REPO_ROOT / "Schedule GridSim.bat").exists() else
                      " Double-clicking **Schedule GridSim** in the GridSim folder does the same as the two buttons."))
    with st.expander("Details for console users (README)"):
        st.markdown(sec or helpers.DEFAULT_SCHEDULE)
    st.markdown("##### Last activity")
    rows = []
    for name, what in (("predictions", "frozen predictions / scorecard"), ("signals", "scanner ledger / snapshots"),
                       ("diagnose", "diagnose reports"), ("out/cache", "cached sims"), ("backtests", "backtests"),
                       ("tuning", "tuning runs")):
        nf = helpers.newest_file(cfg.resolve_path(name))
        rows.append({"folder": name, "contains": what, "newest file": nf[0].name if nf else "–",
                     "modified": nf[1].strftime("%Y-%m-%d %H:%M") if nf else "never"})
    common.table(rows)
    st.caption("If the background jobs run, these timestamps move: predictions on Tuesday/Friday, signals every 30 "
               "minutes in game weeks.")
