"""Notifications: ntfy.sh push (free, no account; topic name in .env), optional Discord webhook and Windows toast.
Secrets live in a local .env (KEY=VALUE lines) or the environment, never in the repo."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from .config import REPO_ROOT, data_dir

ENV_NAMES = (".env", ".env.txt")                   # Notepad / Explorer often add ".txt"


def env_path() -> Path | None:
    """The ONE file load_env reads (the first found), or None: your data folder first, then the code folder (older
    installs); in each, .env before .env.txt."""
    for root in (data_dir(), REPO_ROOT):
        for name in ENV_NAMES:
            if (root / name).is_file():
                return root / name
    return None


def _env_key(line: str) -> str | None:
    """The name a line of the file sets, or None for a blank line, a comment or anything else."""
    s = line.strip()
    return s.partition("=")[0].strip() if s and not s.startswith("#") and "=" in s else None


def read_env() -> dict:
    """What the .env file itself says (no environment variables mixed in)."""
    env = {}
    p = env_path()
    if p is not None:
        for line in p.read_text(encoding="utf-8-sig").splitlines():
            k = _env_key(line)
            if k is not None:
                env[k] = line.partition("=")[2].strip().strip('"').strip("'")
    return env


def load_env() -> dict:
    """The file's values, with environment variables on top: a name set in Windows itself wins over the file."""
    env = read_env()
    return {**env, **{k: v for k, v in os.environ.items() if k in env or k.isupper()}}


def _env_edit(name: str, value: str | None) -> Path | None:
    """Set (value) or remove (None) one NAME=value line, in the file load_env reads when that file is in the data
    folder (a .env.txt stays a .env.txt: a new .env beside it would hide its other lines, e.g. the ntfy topic).
    Otherwise the data folder's .env is created, starting as a copy of the code folder's file if there is one, so
    nothing that file sets is lost when the new one takes over. Every other line and comment is kept as it is. The
    new text goes to a file beside the target first and is then swapped in, so a crash never leaves half a file.
    Returns the file written, or None when there was nothing to change. Nothing here prints or returns the value."""
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name or ""):
        raise ValueError("That is not a usable setting name (letters, digits and _ only).")
    src = env_path()
    target = src if src is not None and src.parent == data_dir() else data_dir() / ".env"
    text = ""
    if src is not None:
        try:
            text = src.read_bytes().decode("utf-8-sig")
        except UnicodeDecodeError:
            raise ValueError(f"{src} is not saved as plain text (UTF-8), so GridSim cannot change it. Open it in "
                             "Notepad and choose Save as → Encoding: UTF-8.") from None
    eol = "\r\n" if "\r\n" in text else "\n"
    lines, done = [], False
    for line in text.splitlines():
        if _env_key(line) != name:
            lines.append(line)
        elif value is not None and not done:       # in its old place; a second line of the same name is dropped
            lines.append(f"{name}={value}")
        done = done or _env_key(line) == name
    if value is None and not done:
        return None                                # not in the file: nothing to remove, nothing to create
    if value is not None and not done:
        lines.append(f"{name}={value}")
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f"{target.name}.{os.getpid()}.partial")
    try:
        tmp.write_bytes((eol.join(lines) + eol if lines else "").encode("utf-8"))
        try:                                       # the file holds secrets: on a shared (non-Windows) PC, yours only
            # (always writable: a read-only temp file could not be removed again on Windows if the swap fails)
            os.chmod(tmp, ((target.stat().st_mode & 0o777) | 0o200) if target.exists() else 0o600)
        except OSError:
            pass
        for wait in (0, 0.2, 0.5, 1, 2):           # Windows: Notepad / a sync tool may hold the file for a moment
            if wait:
                time.sleep(wait)
            try:
                os.replace(tmp, target)
                break
            except PermissionError:
                if wait == 2:
                    raise
    finally:
        try:
            tmp.unlink()                           # only still there when the swap failed: leave no copy behind
        except OSError:
            pass
    return target


def set_env(name: str, value: str) -> Path:
    """Write NAME=value into the .env file (see _env_edit) and return that file. ValueError for a value that the
    file cannot hold as one line and read back unchanged: empty, with a space / tab / line break or other control
    character, or with a quote at either end. The messages never repeat the value."""
    if not isinstance(value, str) or not value:
        raise ValueError("There is nothing to save: the value is empty.")
    if any(ch.isspace() or not ch.isprintable() for ch in value):
        raise ValueError("The value has a space, a line break or an invisible character in it. Copy it again, "
                         "without anything around it.")
    if value[0] in "\"'" or value[-1] in "\"'":
        raise ValueError("The value starts or ends with a quotation mark. Copy it again, without the quotes.")
    return _env_edit(name, value)


def remove_env(name: str) -> bool:
    """Take NAME out of the .env file. True if a line was removed, False if the file did not set it."""
    return _env_edit(name, None) is not None


def send(cfg, title: str, message: str, url: str | None = None, priority: str = "default") -> list[str]:
    nc = cfg.notify
    env = load_env()
    sent = []
    topic = env.get(nc["ntfy_topic_env"])
    if topic:
        # published as JSON (UTF-8): a header can only carry ASCII, which turned "down 7¢" into "down 7"
        body = {"topic": topic, "title": title, "message": message, "tags": ["football"],
                "priority": {"min": 1, "low": 2, "default": 3, "high": 4, "urgent": 5}.get(priority, 3)}
        if url:
            body["click"] = url
        try:
            req = urllib.request.Request("https://ntfy.sh/", data=json.dumps(body).encode("utf-8"),
                                         headers={"Content-Type": "application/json"}, method="POST")
            urllib.request.urlopen(req, timeout=10).read()
            sent.append("ntfy")
        except Exception as e:  # pragma: no cover - network
            print(f"  ntfy failed: {e}")
    hook = env.get(nc["discord_webhook_env"])
    if hook:
        try:
            body = json.dumps({"content": f"**{title}**\n{message}" + (f"\n{url}" if url else "")}).encode()
            req = urllib.request.Request(hook, data=body, headers={"Content-Type": "application/json"}, method="POST")
            urllib.request.urlopen(req, timeout=10).read()
            sent.append("discord")
        except Exception as e:  # pragma: no cover - network
            print(f"  discord failed: {e}")
    if nc.get("windows_toast") and sys.platform == "win32":
        r = _toast(title, message)
        if r is not None and r.returncode == 0:
            sent.append("toast")
    return sent


TOAST_PS = ("[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null;"
            "$t = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent(1);"
            "$t.GetElementsByTagName('text')[0].AppendChild($t.CreateTextNode($env:GRIDSIM_TOAST_TITLE)) > $null;"
            "$t.GetElementsByTagName('text')[1].AppendChild($t.CreateTextNode($env:GRIDSIM_TOAST_TEXT)) > $null;"
            "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('GridSim').Show("
            "[Windows.UI.Notifications.ToastNotification]::new($t))")


def toast_text(message: str, limit: int = 240) -> str:
    """A toast shows a few lines: cut at a word, and say so."""
    if len(message) <= limit:
        return message
    return message[:limit].rsplit(" ", 1)[0] + " … (open GridSim for the rest)"


def _toast(title: str, message: str):
    """Windows toast. The text travels in environment variables, never inside the PowerShell script: written into
    the script, "¢" and "→" came out as \\uXXXX codes and "$2.25" lost its digits (PowerShell read $2 as a variable)."""
    try:
        return subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", TOAST_PS], timeout=15,
                              capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                              env={**os.environ, "GRIDSIM_TOAST_TITLE": title, "GRIDSIM_TOAST_TEXT": toast_text(message)})
    except Exception:
        return None
