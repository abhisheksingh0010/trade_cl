"""Messages to the user: in the app, on the Mac and by Telegram."""
import json
import shutil
import subprocess
import urllib.error
import urllib.parse
import urllib.request

from . import data, store


def telegram(method, token=None, **values):
    token = token or store.secrets().get("telegram", "")
    if not token:
        raise data.DataProblem("The Telegram bot is not set up.")
    try:
        with urllib.request.urlopen(f"https://api.telegram.org/bot{urllib.parse.quote(token, safe=':')}/{method}",
                                    urllib.parse.urlencode(values).encode(), timeout=20) as answer:
            return json.loads(answer.read())["result"]
    except urllib.error.HTTPError as error:
        raise data.DataProblem("Telegram does not know this bot token." if error.code in (401, 404)
                               else f"Telegram answered {error.code}.") from None
    except (OSError, ValueError, KeyError):
        raise data.DataProblem("Telegram cannot be reached.") from None  # the token is never shown


def find_chat():
    """The chat of the person who last wrote to the bot."""
    for update in reversed(telegram("getUpdates")):
        chat = (update.get("message") or {}).get("chat") or {}
        if chat.get("type") == "private":
            return str(chat["id"])
    raise data.DataProblem("No message found. Open your bot in Telegram, send it any word, then try again.")


def send(kind, title, body, symbol="", key=None):
    """Tell the user once. The same key is never sent twice. Returns False if it was known already."""
    when = data.now().isoformat(timespec="seconds")
    with store.base() as b:
        done = b.execute("insert or ignore into alerts (time, key, kind, symbol, title, body) values (?,?,?,?,?,?)",
                         (when, key or f"{when}{title}", kind, symbol, title, body))
        if not done.rowcount:
            return False
        number = done.lastrowid
    deliver(number, title, body)
    return True


def deliver(number, title, body):
    wanted, sent = store.settings(), []
    if wanted["telegram_chat"] and store.secrets().get("telegram"):
        try:
            telegram("sendMessage", chat_id=wanted["telegram_chat"], text=f"{title}\n\n{body}"[:4000],
                     disable_web_page_preview="true")
            sent.append("telegram")
        except data.DataProblem as problem:
            sent.append(f"failed: {problem}")
    if wanted["mac_alerts"] and shutil.which("osascript"):
        script = "on run argv\ndisplay notification (item 2 of argv) with title (item 1 of argv) sound name \"Ping\"\nend run"
        try:
            subprocess.run(["osascript", "-e", script, title, body[:200]], timeout=10, capture_output=True)
            sent.append("mac")
        except (OSError, subprocess.SubprocessError):
            pass
    with store.base() as b:
        b.execute("update alerts set sent=? where id=?", (", ".join(sent), number))


def resend():
    """Try again the Telegram messages that failed, as after a break of the internet."""
    with store.base() as b:
        rows = b.execute("select id, title, body from alerts where sent like 'failed%' and time > ? order by id limit 10",
                         ((data.now() - data.timedelta(hours=12)).isoformat(),)).fetchall()
    for number, title, body in rows:
        deliver(number, f"(late) {title}", body)


def latest(most=100):
    with store.base() as b:
        rows = b.execute("select id, time, kind, symbol, title, body, seen, sent from alerts order by id desc limit ?", (most,))
        return [dict(zip(("id", "time", "kind", "symbol", "title", "body", "seen", "sent"), r)) for r in rows]


def mark_seen():
    with store.base() as b:
        b.execute("update alerts set seen=1 where seen=0")
