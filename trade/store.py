"""What the app remembers: settings, practice money, trades and alerts. One small database in the data folder."""
import json
import os
import sqlite3
import threading
from contextlib import contextmanager

from . import data

LOCK = threading.RLock()
DEFAULTS = {"capital": 100000, "risk_percent": 0.5, "telegram_chat": "", "mac_alerts": True, "watch": True,
            "ai_every": False, "ai": {"claude": {"on": False, "model": ""}}, "rules": None, "list": [],
            "fund_weights": None, "fund_list": []}


@contextmanager
def base():
    data.HOME.mkdir(parents=True, exist_ok=True)
    with LOCK:
        link = sqlite3.connect(data.HOME / "trade.db", timeout=20)
        try:
            link.execute("create table if not exists things (name text primary key, value text not null)")
            link.execute("create table if not exists alerts (id integer primary key, time text, key text unique, "
                         "kind text, symbol text, title text, body text, seen int default 0, sent text default '')")
            with link:
                yield link
        finally:
            link.close()


def get(name, default=None):
    with base() as b:
        row = b.execute("select value from things where name=?", (name,)).fetchone()
    return json.loads(row[0]) if row else default


def put(name, value):
    text = json.dumps(value, allow_nan=False, default=plain)
    with base() as b:
        b.execute("insert into things values (?,?) on conflict(name) do update set value=excluded.value", (name, text))


def plain(value):
    """Numbers of numpy as ordinary numbers."""
    if hasattr(value, "tolist"):
        return value.tolist()
    raise TypeError(type(value).__name__)


def settings():
    return {**DEFAULTS, **(get("settings") or {})}


def change_settings(**new):
    with LOCK:
        put("settings", {**settings(), **new})


# Keys are kept apart from everything else, in a file that only the user of this computer can read.

def secrets():
    try:
        return json.loads((data.HOME / "secrets.json").read_text())
    except (OSError, ValueError):
        return {}


def keep_secret(name, value):
    with LOCK:
        known = secrets()
        known.pop(name, None)
        if value:
            known[name] = value
        data.HOME.mkdir(parents=True, exist_ok=True)
        path = data.HOME / "secrets.json"
        spare = path.with_suffix(".part")
        with os.fdopen(os.open(spare, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as file:
            json.dump(known, file)
        spare.replace(path)
