"""The .env writer (gridsim/notify.py: env_path, read_env, set_env, remove_env) and the Settings → Sportsbooks tab that
uses it. No network (urllib is blocked for every test; the tab's one call goes through a stand-in for
books._http_get), no real sleeps, and never the real data folder or the real data cache."""
import json
import os
import types
import urllib.request
from pathlib import Path

import pytest

from gridsim import books, notify
from gridsim import config as gconfig

ROOT = Path(__file__).resolve().parent.parent
KEY = "0ddsKEY-5ecret-7f3a9c1e2b4d6f80a3f"
OTHER = "an0ther-KEY-11aa22bb33cc44dd55e9z"
NAME = "ODDS_API_KEY"


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    calls = []

    def blocked(*a, **k):
        calls.append(a)
        raise OSError("tests never use the network")

    monkeypatch.setattr(urllib.request, "urlopen", blocked)
    yield
    assert not calls, "a test reached for the network"


@pytest.fixture
def env(tmp_path, monkeypatch):
    """A data folder and a program folder of their own, no key in the environment, and sleeps that only take notes."""
    data, prog = tmp_path / "GridSim Data", tmp_path / "program"
    prog.mkdir()
    monkeypatch.setenv("GRIDSIM_DATA", str(data))
    monkeypatch.setattr(notify, "REPO_ROOT", prog)
    monkeypatch.delenv(NAME, raising=False)
    monkeypatch.delenv("NTFY_TOPIC", raising=False)
    slept = []
    monkeypatch.setattr(notify, "time", types.SimpleNamespace(sleep=slept.append))   # (only notify's own waits)
    return {"data": data, "prog": prog, "tmp": tmp_path, "slept": slept}


def put(p: Path, text: str, **kw) -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(text.encode(kw.get("encoding", "utf-8")))
    return p


def holders(root: Path, secret: str = KEY) -> list[str]:
    """Every file under root that has the secret in it, by its path below root."""
    return sorted(str(p.relative_to(root)).replace(os.sep, "/") for p in root.rglob("*")
                  if p.is_file() and secret.encode() in p.read_bytes())


# ---- which file is read ------------------------------------------------------------------------------------------------

def test_env_path_is_the_one_file_load_env_reads(env):
    data, prog = env["data"], env["prog"]
    assert notify.env_path() is None and notify.read_env() == {} and NAME not in notify.load_env()
    put(prog / ".env.txt", "NTFY_TOPIC=prog-txt\n")
    assert notify.env_path() == prog / ".env.txt" and notify.load_env()["NTFY_TOPIC"] == "prog-txt"
    put(prog / ".env", "NTFY_TOPIC=prog\n")
    assert notify.env_path() == prog / ".env" and notify.load_env()["NTFY_TOPIC"] == "prog"
    put(data / ".env.txt", "NTFY_TOPIC=data-txt\n")                    # the data folder comes before the program folder
    assert notify.env_path() == data / ".env.txt" and notify.load_env()["NTFY_TOPIC"] == "data-txt"
    put(data / ".env", "NTFY_TOPIC=data\n")
    assert notify.env_path() == data / ".env" and notify.load_env()["NTFY_TOPIC"] == "data"
    (data / ".env").unlink()
    (data / ".env.txt").unlink()
    (data / ".env").mkdir()                                            # a folder of that name is not the file
    assert notify.env_path() == prog / ".env"


def test_load_env_reads_as_before_and_the_environment_wins(env, monkeypatch):
    put(env["data"] / ".env", "\ufeff# my notes\n\n NTFY_TOPIC = \"my topic\" \nDISCORD_WEBHOOK='https://x/y=z'\n"
                              "not a setting\n#ODDS_API_KEY=commented-out\nlower=kept\n")
    assert notify.read_env() == {"NTFY_TOPIC": "my topic", "DISCORD_WEBHOOK": "https://x/y=z", "lower": "kept"}
    got = notify.load_env()
    assert got["NTFY_TOPIC"] == "my topic" and got["lower"] == "kept" and NAME not in got
    monkeypatch.setenv("NTFY_TOPIC", "from-windows")
    monkeypatch.setenv(NAME, OTHER)
    got = notify.load_env()
    assert got["NTFY_TOPIC"] == "from-windows" and got[NAME] == OTHER          # set in Windows itself: wins
    assert notify.read_env()["NTFY_TOPIC"] == "my topic" and NAME not in notify.read_env()     # the file alone
    notify.set_env(NAME, KEY)
    assert notify.read_env()[NAME] == KEY and notify.load_env()[NAME] == OTHER and books.api_key() == OTHER
    monkeypatch.delenv(NAME)
    assert books.api_key() == KEY


# ---- set_env ----------------------------------------------------------------------------------------------------------------

def test_set_env_creates_the_data_folder_file_when_there_is_none(env):
    assert not env["data"].exists()
    assert notify.set_env(NAME, KEY) == env["data"] / ".env"
    assert (env["data"] / ".env").read_bytes() == f"{NAME}={KEY}\n".encode()
    assert notify.load_env()[NAME] == KEY and books.api_key() == KEY
    assert sorted(p.name for p in env["data"].iterdir()) == [".env"]    # no helper file is left beside it


def test_set_env_keeps_every_other_line_and_changes_a_value_in_its_place(env):
    text = ("# GridSim secrets\n"
            "NTFY_TOPIC=my-topic\n"
            "\n"
            "  # the old key: ODDS_API_KEY=not-this-one\n"
            f"{NAME} = \"old-value\"\n"
            "DISCORD_WEBHOOK=https://discord.com/api/webhooks/1/abc\n"
            f"{NAME}=an-even-older-one\n"
            "something without an equals sign")                          # (and no line break at the end)
    p = put(env["data"] / ".env", text)
    assert notify.set_env(NAME, KEY) == p
    assert p.read_text(encoding="utf-8") == ("# GridSim secrets\n"
                                             "NTFY_TOPIC=my-topic\n"
                                             "\n"
                                             "  # the old key: ODDS_API_KEY=not-this-one\n"
                                             f"{NAME}={KEY}\n"
                                             "DISCORD_WEBHOOK=https://discord.com/api/webhooks/1/abc\n"
                                             "something without an equals sign\n")
    got = notify.load_env()
    assert (got[NAME], got["NTFY_TOPIC"]) == (KEY, "my-topic") and got["DISCORD_WEBHOOK"].endswith("/abc")
    notify.set_env(NAME, OTHER)                                          # again: still one line, the new value
    assert p.read_text(encoding="utf-8").count(NAME + "=") == 2          # (the comment and the setting)
    assert notify.read_env()[NAME] == OTHER and holders(env["tmp"]) == []
    notify.set_env("NEW_ONE", "v=1#x")                                   # a new name goes to the end; = and # are fine
    assert p.read_text(encoding="utf-8").endswith("something without an equals sign\nNEW_ONE=v=1#x\n")
    assert notify.read_env()["NEW_ONE"] == "v=1#x"


def test_set_env_edits_a_dot_env_txt_in_place_so_its_other_lines_stay_in_use(env):
    p = put(env["data"] / ".env.txt", "NTFY_TOPIC=my-topic\r\n# phone alerts\r\n")       # Notepad: .txt and CRLF
    assert notify.set_env(NAME, KEY) == p
    assert not (env["data"] / ".env").exists()             # a new .env beside it would hide NTFY_TOPIC from load_env
    assert p.read_bytes() == f"NTFY_TOPIC=my-topic\r\n# phone alerts\r\n{NAME}={KEY}\r\n".encode()
    assert notify.load_env()["NTFY_TOPIC"] == "my-topic" and notify.load_env()[NAME] == KEY


def test_set_env_moves_on_from_a_program_folder_file_by_copying_it_first(env):
    old = put(env["prog"] / ".env", "\ufeffNTFY_TOPIC=old-topic\n# kept\n")
    before = old.read_bytes()
    assert notify.env_path() == old
    assert notify.set_env(NAME, KEY) == env["data"] / ".env"
    assert old.read_bytes() == before                                   # the program folder's file is left alone
    assert (env["data"] / ".env").read_bytes() == f"NTFY_TOPIC=old-topic\n# kept\n{NAME}={KEY}\n".encode()
    assert notify.env_path() == env["data"] / ".env"
    assert notify.load_env()["NTFY_TOPIC"] == "old-topic" and notify.load_env()[NAME] == KEY   # nothing went missing
    assert holders(env["tmp"]) == ["GridSim Data/.env"]


@pytest.mark.parametrize("bad", ["", "two words", " lead", "trail ", "tab\there", "line\nbreak", "cr\rhere",
                                 "x\r\nINJECTED=1", "nbsp\u00a0here", "zero\u200bwidth", "bell\x07", '"quoted"',
                                 "'quoted", 'ends"', None, 12345])
def test_set_env_refuses_what_one_line_cannot_hold_and_never_repeats_it(env, capsys, bad):
    p = put(env["data"] / ".env", "NTFY_TOPIC=my-topic\n")
    with pytest.raises(ValueError) as e:
        notify.set_env(NAME, bad)
    if isinstance(bad, str) and bad.strip():
        assert bad not in str(e.value) and bad.strip() not in str(e.value)
    assert p.read_text() == "NTFY_TOPIC=my-topic\n" and sorted(x.name for x in env["data"].iterdir()) == [".env"]
    out = capsys.readouterr()
    assert out.out == "" and out.err == ""


@pytest.mark.parametrize("name", ["", "two words", "A=B", "1ST", "#X", "A\nB", None])
def test_set_env_refuses_a_name_that_is_not_one(env, name):
    with pytest.raises(ValueError):
        notify.set_env(name, KEY)
    with pytest.raises(ValueError):
        notify.remove_env(name)
    assert not env["data"].exists()


def test_set_env_does_not_touch_a_file_it_cannot_read_as_text(env):
    p = put(env["data"] / ".env", "NTFY_TOPIC=my-topic\n", encoding="utf-16")         # Notepad's "Unicode"
    before = p.read_bytes()
    with pytest.raises(ValueError) as e:
        notify.set_env(NAME, KEY)
    assert KEY not in str(e.value) and "UTF-8" in str(e.value)
    assert p.read_bytes() == before and sorted(x.name for x in env["data"].iterdir()) == [".env"]


# ---- the swap ---------------------------------------------------------------------------------------------------------------

def test_set_env_waits_when_windows_holds_the_file_and_leaves_the_old_one_whole_if_it_never_lets_go(env, monkeypatch):
    p = put(env["data"] / ".env", "NTFY_TOPIC=my-topic\n")
    real, tries = os.replace, []

    def busy_twice(src, dst):
        tries.append((Path(src).name, Path(dst).name))
        assert KEY.encode() in Path(src).read_bytes() and b"NTFY_TOPIC=my-topic" in Path(src).read_bytes()
        assert Path(dst).read_bytes() == b"NTFY_TOPIC=my-topic\n"         # the real file is whole until the swap
        if len(tries) < 3:
            raise PermissionError(13, "in use")
        real(src, dst)

    monkeypatch.setattr(notify.os, "replace", busy_twice)
    assert notify.set_env(NAME, KEY) == p
    assert len(tries) == 3 and env["slept"] == [0.2, 0.5]                 # (the sleeps are the fixture's notes)
    assert {t[1] for t in tries} == {".env"} and all(t[0].startswith(".env.") and t[0].endswith(".partial") for t in tries)
    assert notify.read_env() == {"NTFY_TOPIC": "my-topic", NAME: KEY}
    assert sorted(x.name for x in env["data"].iterdir()) == [".env"]

    def always_busy(src, dst):
        raise PermissionError(13, "in use")

    env["slept"].clear()
    monkeypatch.setattr(notify.os, "replace", always_busy)
    before = p.read_bytes()
    with pytest.raises(PermissionError) as e:
        notify.set_env(NAME, OTHER)
    assert OTHER not in str(e.value) and env["slept"] == [0.2, 0.5, 1, 2]
    assert p.read_bytes() == before and sorted(x.name for x in env["data"].iterdir()) == [".env"]
    assert holders(env["tmp"], OTHER) == []                               # the half-way copy is gone again
    with pytest.raises(PermissionError):
        notify.remove_env(NAME)
    assert p.read_bytes() == before and sorted(x.name for x in env["data"].iterdir()) == [".env"]


def test_a_disk_error_while_writing_leaves_the_old_file_and_no_copy(env, monkeypatch):
    p = put(env["data"] / ".env", "NTFY_TOPIC=my-topic\n")
    real = Path.write_bytes

    def full(self, data):
        real(self, data[:5])                                              # half a file, then the disk is full
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(Path, "write_bytes", full)
    with pytest.raises(OSError) as e:
        notify.set_env(NAME, KEY)
    monkeypatch.setattr(Path, "write_bytes", real)
    assert KEY not in str(e.value)
    assert p.read_bytes() == b"NTFY_TOPIC=my-topic\n" and sorted(x.name for x in env["data"].iterdir()) == [".env"]


# ---- remove_env -------------------------------------------------------------------------------------------------------------

def test_remove_env_takes_out_only_that_name(env):
    assert notify.remove_env(NAME) is False and not env["data"].exists()          # no file: nothing is made
    p = put(env["data"] / ".env.txt", f"# notes\r\n{NAME}={KEY}\r\nNTFY_TOPIC=my-topic\r\n{NAME}={OTHER}\r\n")
    assert notify.remove_env("NOT_THERE") is False
    assert p.read_bytes().count(b"\r\n") == 4                                     # and nothing was rewritten
    assert notify.remove_env(NAME) is True
    assert p.read_bytes() == b"# notes\r\nNTFY_TOPIC=my-topic\r\n"
    assert books.api_key() is None and notify.load_env()["NTFY_TOPIC"] == "my-topic"
    assert notify.remove_env(NAME) is False
    assert holders(env["tmp"]) == [] and holders(env["tmp"], OTHER) == []
    notify.set_env(NAME, KEY)
    notify.remove_env("NTFY_TOPIC")
    assert notify.remove_env(NAME) is True and p.read_bytes() == b"# notes\r\n"   # an emptied file stays a file
    assert notify.remove_env(NAME) is False


def test_remove_env_with_the_file_still_in_the_program_folder(env):
    old = put(env["prog"] / ".env", f"NTFY_TOPIC=old-topic\n{NAME}={KEY}\n")
    assert notify.remove_env("NOT_THERE") is False and not env["data"].exists()
    assert notify.remove_env(NAME) is True
    assert (env["data"] / ".env").read_text() == "NTFY_TOPIC=old-topic\n"         # the file GridSim reads from now on
    assert old.read_text() == f"NTFY_TOPIC=old-topic\n{NAME}={KEY}\n"             # never edited
    assert books.api_key() is None and notify.load_env()["NTFY_TOPIC"] == "old-topic"


# ---- the key is in the env file and nowhere else --------------------------------------------------------------------------

def test_set_env_writes_the_key_into_the_env_file_and_nowhere_else(env, monkeypatch, capsys):
    monkeypatch.setenv("HOME", str(env["tmp"] / "home"))
    monkeypatch.setenv("GRIDSIM_STATE", str(env["tmp"] / "state"))
    monkeypatch.chdir(env["tmp"])
    put(env["data"] / "config.local.yaml", "watch:\n  price_jump: 0.08\n")
    put(env["data"] / "signals" / "ledger.csv", "ts_utc\n")
    put(env["data"] / "logs" / "scheduled.log", "nothing yet\n")
    stamp = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in env["tmp"].rglob("*") if p.is_file()}
    environ = dict(os.environ)
    where = notify.set_env(NAME, KEY)
    assert where == env["data"] / ".env" and KEY not in str(where) and KEY not in repr(where)
    assert holders(env["tmp"]) == ["GridSim Data/.env"]
    assert {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in stamp} == stamp        # no other file was touched
    assert {p for p in env["tmp"].rglob("*") if p.is_file()} == set(stamp) | {where}  # and one new file only
    assert dict(os.environ) == environ and KEY not in os.environ.values()             # the environment is not changed
    notify.set_env(NAME, OTHER)
    assert notify.remove_env(NAME) is True
    assert holders(env["tmp"]) == [] and holders(env["tmp"], OTHER) == []
    out = capsys.readouterr()
    assert out.out == "" and out.err == ""                                            # nothing is printed, ever
    if os.name == "posix":
        notify.set_env(NAME, KEY)
        assert where.stat().st_mode & 0o077 == 0               # a new file is the user's own to read
        os.chmod(where, 0o640)
        notify.set_env(NAME, OTHER)
        assert where.stat().st_mode & 0o777 == 0o640           # an existing one keeps what it had


# ---- Settings → Sportsbooks -----------------------------------------------------------------------------------------------

class Net:
    """Stands in for books._http_get: gives the answers in turn (the last one repeats) and notes every call."""

    def __init__(self):
        self.answers, self.calls = [], []

    def __call__(self, url, key, timeout=10):
        self.calls.append((url, key))
        a = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(a, Exception):
            raise a
        return a


def api_error(status, code, message):
    return status, {}, json.dumps({"message": message, "error_code": code}).encode()


@pytest.fixture
def page(tmp_path, monkeypatch):
    """The Settings page with a data folder, a state folder and a sportsbook cache folder of its own."""
    import streamlit.delta_generator as dg
    from streamlit.testing.v1 import AppTest

    import gridsim.availability
    # Outside "streamlit run", the first thing a page draws makes Streamlit look at the whole call stack once per
    # process to see whether it is in a Python prompt. On Windows that took over a minute here: say it is done.
    monkeypatch.setattr(dg, "_use_warning_has_been_displayed", True, raising=False)
    data = tmp_path / "GridSim Data"
    monkeypatch.setenv("GRIDSIM_DATA", str(data))
    monkeypatch.setenv("GRIDSIM_STATE", str(tmp_path / "state"))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv(NAME, raising=False)
    monkeypatch.setattr(notify, "REPO_ROOT", tmp_path / "program")
    monkeypatch.setattr(notify, "time", types.SimpleNamespace(sleep=lambda s: None))   # (never the process-wide
    # time.sleep: Streamlit's test runner waits with it, and spins for a minute on Windows when it returns at once)
    monkeypatch.setattr(books, "_dir", lambda cfg: tmp_path / "cache")       # never the real data cache
    monkeypatch.setattr(gridsim.availability, "source_freshness", lambda cfg, season: {})   # (the Data tab's lookup)
    books._MEMO.clear()
    net = Net()
    monkeypatch.setattr(books, "_http_get", net)
    monkeypatch.syspath_prepend(str(ROOT / "app"))
    at = AppTest.from_file(str(ROOT / "app" / "pages" / "settings.py"), default_timeout=60)
    at.session_state["_via_app"] = True                                      # (as when opened through the app)
    at.net, at.data, at.tmp = net, data, tmp_path
    return at


def press(at, label):
    next(b for b in at.button if b.label == label).click().run()
    assert not at.exception


def labels(at) -> list[str]:
    return [b.label for b in at.button]


def boxes(at, kind) -> str:
    return "\n".join(el.value for el in getattr(at, kind))


def shown(at) -> str:
    """Everything the page says: boxes, captions, text and tiles."""
    return "\n".join([boxes(at, k) for k in ("success", "info", "warning", "error", "caption", "markdown")]
                     + [el.proto.body for el in at.html])


def forgotten(at) -> bool:
    """The session keeps no typed key: not in the box, and not waiting for "Save anyway"."""
    return "bk_wait" not in at.session_state and "bk_msg" not in at.session_state and not at.text_input(key="bk_key").value


def type_key(at, value):
    box = at.text_input(key="bk_key")
    assert box.proto.type == 1                                               # a password box: dots, not the key
    box.set_value(value)
    press(at, "Save key")


def test_the_sportsbooks_tab_without_a_key_explains_itself_and_asks_nobody(page):
    at = page
    at.run()
    assert not at.exception
    said = shown(at)
    assert "Sportsbook comparison is off: no key is saved yet." in boxes(at, "info")
    assert "[https://the-odds-api.com](https://the-odds-api.com)" in said and "free" in said
    assert "never looks when a page is opened" in said and "more often on game days" in said
    assert f"Windows environment variable named `{NAME}` wins over the one saved here" in said
    assert str(at.data / ".env") in said and "part of every backup" in said
    assert "not set" in said and "Key saved" not in said
    assert "Save key" in labels(at) and "Remove key" not in labels(at) and "Save anyway" not in labels(at)
    press(at, "Save key")                                                    # an empty box
    assert "paste the key into the box first" in boxes(at, "error")
    assert at.net.calls == [] and not (at.data / ".env").exists()            # opening the page asks nobody


def test_save_key_checks_first_and_then_writes_the_env_file(page):
    at = page
    (at.data).mkdir()
    (at.data / ".env").write_text("# mine\nNTFY_TOPIC=my-topic\n", encoding="utf-8")
    at.run()
    # 1. a key The Odds API does not know: said plainly, nothing written
    at.net.answers = [api_error(401, "INVALID_KEY", "API key is not valid")]
    type_key(at, f"  {OTHER} ")
    err = boxes(at, "error")
    assert "The key was not saved." in err and "did not accept this key" in err
    assert at.net.calls == [(books.URL_SPORTS, OTHER)]                       # the free call, once, spaces cut off
    assert (at.data / ".env").read_text() == "# mine\nNTFY_TOPIC=my-topic\n" and "Remove key" not in labels(at)
    # 2. something that is not a key at all: nobody is asked
    type_key(at, "two words")
    assert "The key was not saved." in boxes(at, "error") and len(at.net.calls) == 1
    # 3. a good key: checked with the free call, then saved; other lines stay
    at.net.answers = [(200, {"x-requests-remaining": "480", "x-requests-used": "20"}, b"[]")]
    type_key(at, KEY)
    ok = boxes(at, "success")
    assert "Key saved. The Odds API accepted the key. 480 lookup credits are left this month." in ok
    assert str(at.data / ".env") in ok
    assert at.net.calls[1:] == [(books.URL_SPORTS, KEY)]
    assert (at.data / ".env").read_text() == f"# mine\nNTFY_TOPIC=my-topic\n{NAME}={KEY}\n"
    said = shown(at)
    assert "Key saved (ends …a3f)" in said and f"{NAME} in .env" in said
    assert "480 of 500 free lookup credits left this month" in boxes(at, "info")          # books.status's own line
    assert "Remove key" in labels(at) and "Save anyway" not in labels(at)
    # the key itself is on no part of the page, in no widget and in no other file
    assert KEY not in said and OTHER not in said and at.text_input(key="bk_key").value in ("", None)
    assert forgotten(at)
    assert holders(at.tmp) == ["GridSim Data/.env"] and holders(at.tmp, OTHER) == []
    assert json.loads((at.tmp / "cache" / "books_state.json").read_text())["key_tag"] == books._tag(KEY)
    # 4. looking at the page again asks nobody
    at.run()
    assert len(at.net.calls) == 2 and "Key saved." not in boxes(at, "success")
    # 5. Remove key: only that line goes
    press(at, "Remove key")
    assert "Key removed" in boxes(at, "success") and "Sportsbook comparison is off now" in boxes(at, "success")
    assert (at.data / ".env").read_text() == "# mine\nNTFY_TOPIC=my-topic\n"
    assert "Remove key" not in labels(at) and "no key is saved yet" in boxes(at, "info")
    assert holders(at.tmp) == [] and len(at.net.calls) == 2


def test_without_internet_the_key_is_not_saved_unless_you_say_save_anyway(page):
    at = page
    at.run()
    at.net.answers = [TimeoutError("timed out")]
    type_key(at, KEY)
    warn = boxes(at, "warning")
    assert "The key was NOT saved, because it could not be checked." in warn and "could not reach The Odds API" in warn
    assert not (at.data / ".env").exists() and holders(at.tmp) == []
    assert "Save anyway" in labels(at) and "Don't save" in labels(at) and KEY not in shown(at)
    press(at, "Don't save")
    assert "Save anyway" not in labels(at) and not boxes(at, "warning") and not (at.data / ".env").exists()
    assert forgotten(at)       # forgotten
    # the same again, and this time: save it unchecked
    at.net.answers = [(503, {}, b"<html>busy</html>")]                       # an answer that settles nothing
    type_key(at, KEY)
    assert "The key was NOT saved" in boxes(at, "warning") and "could not be checked" in boxes(at, "warning")
    asked = len(at.net.calls)
    press(at, "Save anyway")
    assert len(at.net.calls) == asked == 2                                   # "Save anyway" asks nobody
    assert "Key saved without checking it." in boxes(at, "success")
    assert (at.data / ".env").read_text() == f"{NAME}={KEY}\n" and "Key saved (ends …a3f)" in shown(at)
    assert "Save anyway" not in labels(at) and "Remove key" in labels(at) and KEY not in shown(at)
    assert forgotten(at)
    assert holders(at.tmp) == ["GridSim Data/.env"]


def test_a_used_up_month_a_key_set_in_windows_and_a_file_that_cannot_be_written(page, monkeypatch):
    at = page
    at.run()
    # the month's lookups are used up: the key is known, so it is saved, and the page says what is the matter
    at.net.answers = [api_error(401, "OUT_OF_USAGE_CREDITS", "Usage quota has been reached")]
    type_key(at, KEY)
    assert "Key saved. The Odds API knows this key, but its lookups for this month are used up. They start again " \
           "on the 1st." in boxes(at, "success")
    assert (at.data / ".env").read_text() == f"{NAME}={KEY}\n"
    assert "0 of 500 free lookup credits left this month" in boxes(at, "warning")       # books.status's own line
    assert "paused until the 1st" in boxes(at, "warning") and "Key saved (ends …a3f)" in shown(at)
    # a key set in Windows itself wins over the saved one, and the page says which one is in use
    monkeypatch.setenv(NAME, OTHER)
    at.run()
    said = shown(at)
    assert "Key saved (ends …e9z)" in said and "set as a Windows environment variable, which wins over the one saved here" in said
    press(at, "Remove key")
    assert f"A key is still set as a Windows environment variable ({NAME})" in boxes(at, "success")
    assert not notify.read_env() and "Key saved (ends …e9z)" in shown(at) and "Remove key" not in labels(at)
    monkeypatch.delenv(NAME)
    # the file cannot be written: said plainly, and the key is in no message
    def busy(src, dst):
        raise PermissionError(13, "in use")
    monkeypatch.setattr(notify.os, "replace", busy)
    at.net.answers = [(200, {}, b"[]")]
    type_key(at, KEY)
    err = boxes(at, "error")
    assert "The key was not saved: GridSim could not write" in err and "PermissionError" in err and KEY not in shown(at)
    assert holders(at.tmp) == [] and "Key saved" not in shown(at)


def test_depth_charts_of_older_seasons_are_left_out(monkeypatch):
    """Before 2025 they have no dates and other column names: simulating such a game must not fail on them."""
    import polars as pl

    from gridsim import availability as A
    monkeypatch.setattr(A, "_fetch_source", lambda *a: pl.DataFrame({"season": [2024], "club_code": ["KC"], "week": [1]}))
    assert A._load_source("depth_charts", 2024, None).height == 0 and A._load_source("injuries", 2024, None).height == 1
