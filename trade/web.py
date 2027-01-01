"""The pages and what they ask for. Only this computer can open them."""
import json
import re
import threading
from functools import wraps
from pathlib import Path

import numpy as np
from flask import Flask, Response, request, send_from_directory

from . import ai, alerts, book, data, engine, etfs, funds, outlook, rules, store

PORT = 8420
app = Flask(__name__, static_folder=None)
app.config["MAX_CONTENT_LENGTH"] = 200_000
STATIC = Path(__file__).parent / "static"


@app.before_request
def only_here():
    """Another website in the same browser must not be able to use this app."""
    if request.host.split(":")[0] not in ("127.0.0.1", "localhost"):
        return answer({"error": "Open this app at http://localhost:8420."}, 403)
    if request.method == "POST" and request.headers.get("X-Trade") != "1":
        return answer({"error": "This request did not come from the app."}, 403)


@app.after_request
def safe(response):
    response.headers.update({
        "Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'",
        "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "Cache-Control": "no-store"})
    return response


def answer(value, code=200):
    return Response(json.dumps(clean(value), default=store.plain), code, mimetype="application/json")


def clean(value):
    """JSON has no "not a number"."""
    if isinstance(value, dict):
        return {k: clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [clean(v) for v in value]
    if isinstance(value, (float, np.floating)) and value != value:
        return None
    return value


def api(path, method="GET"):
    def wrap(work):
        @wraps(work)
        def inner(**kw):
            body = request.get_json(silent=True) if method == "POST" else None
            try:
                found = work(body if isinstance(body, dict) else {}, **kw) if method == "POST" else work(**kw)
                return answer(found if found is not None else {"ok": True})
            except (data.DataProblem, ai.AiProblem) as problem:
                return answer({"error": str(problem)}, 400)
            except (ValueError, TypeError, KeyError):
                app.logger.exception("request failed")
                return answer({"error": "Something in this entry is not right. Check it and try again."}, 400)
        app.add_url_rule(f"/api/{path}", f"{method}{path}", inner, methods=[method])
        return inner
    return wrap


@app.get("/")
def home():
    return send_from_directory(STATIC, "index.html")


@app.get("/static/<path:name>")
def static_file(name):
    return send_from_directory(STATIC, name)


def number(value, words, low=0.0, high=1e10):
    try:
        found = float(str(value).replace(",", "").strip())
    except ValueError:
        raise data.DataProblem(f"{words} must be a number.") from None
    if not low < found <= high:
        raise data.DataProblem(f"{words} must be more than {low:g}" + (f" and at most {high:g}." if high < 1e10 else "."))
    return found


@api("state")
def state():
    kept, known = store.settings(), store.secrets()
    practice, mine = book.practice(), book.mine()
    report = store.get("report") or {}
    return {"job": engine.JOB, "report_time": report.get("time"), "report_day": report.get("day"), "trust": engine.trust(),
            "unseen": sum(not a["seen"] for a in alerts.latest()), "quotes": store.get("quotes") or {}, "market_open": engine.market_open(),
            "practice": {**practice, "record": book.record(practice), "closed": practice["closed"][-60:][::-1]},
            "mine": {**mine, "record": book.record(mine), "closed": mine["closed"][::-1]}, "names": {
                s: engine.name_of(s) for s in {*practice["held"], *mine["held"], *kept["list"]}} if data.price_file("^NSEI").exists() else {},
            "settings": {**{k: kept[k] for k in ("capital", "risk_percent", "mac_alerts", "watch", "list")},
                         "telegram": bool(known.get("telegram") and kept["telegram_chat"]), "telegram_token": bool(known.get("telegram")),
                         "ai": [{"kind": k, "name": v[0], "needs_key": v[1], "about": v[3], "has_key": bool(known.get(f"ai_{k}")),
                                 "on": bool((kept["ai"].get(k) or {}).get("on")), "model": (kept["ai"].get(k) or {}).get("model", ""),
                                 "url": (kept["ai"].get(k) or {}).get("url", ""), "default_url": v[2] if k == "other" else ""}
                                for k, v in ai.CHOICES.items()]},
            "rules": [{"name": k, "value": engine.current()[k], "start": rules.START[k], "words": v[2]} for k, v in rules.SETTINGS.items()]}


@api("report")
def report():
    return {"report": store.get("report"), "proof": store.get("proof"), "rounds": (store.get("rounds") or [])[::-1],
            "studies": store.get("studies") or {}}


@api("alerts")
def alert_list():
    return {"alerts": alerts.latest()}


@api("alerts/seen", "POST")
def seen(_):
    alerts.mark_seen()


@api("run", "POST")
def run(body):
    work = {"analyse": ("Analysis", engine.analyse), "fresh": ("Fresh analysis", engine.fresh)}[body["what"]]
    if not engine.start(*work):
        raise data.DataProblem("Another analysis is running. Wait until it is finished.")


# ---- one share ---------------------------------------------------------------------------------------------------

def listed():
    """All shares of NSE with their names, for the search box."""
    path = data.HOME / "listed.json"
    if path.exists() and data.time.time() - path.stat().st_mtime < 7 * 86400:
        return json.loads(path.read_text())
    try:
        rows = data.rows_of(data.fetch(f"{data.NSE}/content/equities/EQUITY_L.csv").decode("utf-8-sig"))
        found = {r["SYMBOL"]: r["NAME OF COMPANY"] for r in rows if r.get("SERIES") in ("EQ", "BE")}
    except (data.DataProblem, KeyError):
        return json.loads(path.read_text()) if path.exists() else {s: v["name"] for s, v in data.universe().items()}
    data.write(path, json.dumps(found).encode())
    return found


def everything():
    """Shares and ETFs for the search box."""
    found = dict(listed())
    if (data.HOME / "etfs.json").exists():
        found.update({s: f"{v['name']} (ETF)" for s, v in etfs.listed().items()})
    return found


def known_symbol(value):
    symbol = str(value).upper().strip()
    if not re.fullmatch(r"[A-Z0-9&-]{1,20}", symbol) or symbol not in everything():
        raise data.DataProblem("This share is not known at NSE. Choose one from the list.")
    return symbol


def have(symbol):
    """Make sure the prices of a share are here, also when it is not one of the Nifty 200. Returns its measures."""
    if engine.is_etf(symbol):
        if symbol not in etfs.chosen() and not data.price_file(symbol).exists():
            data.update_prices(symbol)
        m = engine.etf_measures([symbol])
        if symbol not in m.panel.place:
            raise data.DataProblem(f"No prices for {symbol}.")
        return m
    main, extra = engine.shares()
    if symbol not in main and symbol not in extra:
        data.update_prices(symbol)
        with store.LOCK:
            store.put("extra", {**(store.get("extra") or {}), symbol: {"name": listed()[symbol], "sector": "Other"}})
    _, wide = engine.measures()
    if symbol not in wide.panel.place:
        data.update_prices(symbol)
        _, wide = engine.measures(fresh=True)
    if symbol not in wide.panel.place:
        raise data.DataProblem(f"No prices for {symbol}.")
    return wide


@api("search")
def search():
    words = request.args.get("q", "").lower().strip()
    if not words:
        return {"found": []}
    rows = [(s, n) for s, n in everything().items() if words in s.lower() or words in n.lower()]
    rows.sort(key=lambda r: (not r[0].lower().startswith(words), not r[1].lower().startswith(words), len(r[0])))
    found = [{"symbol": s, "name": n} for s, n in rows[:8]]
    parts = words.split()
    for r in (store.get("fund_report") or {"rows": []})["rows"] if len(words) > 2 else []:
        if len(found) < 14 and all(p in r["name"].lower() for p in parts):
            found.append({"fund": r["code"], "symbol": "Fund", "name": r["name"]})
    return {"found": found}


@api("share/<symbol>")
def share(symbol):
    symbol = known_symbol(symbol)
    m = have(symbol)
    i = m.panel.place[symbol]
    if np.isnan(m.ma50[-1, i]):
        raise data.DataProblem(f"{symbol} is too new. The analysis needs at least 50 days of prices.")
    settings, f = engine.current(), engine.facts(m, symbol)
    stop, target = rules.plan(f["price"], float(m.atr[-1, i]), settings)
    cut = slice(-744, None)
    line = [[data.day_text(d), *(None if v != v else round(float(v), 2) for v in row)] for d, *row in zip(
        m.panel.days[cut], m.close[cut, i], m.ma50[cut, i], m.ma200[cut, i])]
    ranges = {str(h): engine.outlook_of(m, h).of(f["price"], f["usual_move"], f["pressure"], f["above"]) for h in (5, 20, 60)}
    months = np.array(m.panel.days, dtype="datetime64[D]").astype("datetime64[M]").astype(int)
    ends = np.flatnonzero(np.append(months[1:] != months[:-1], False))
    own = m.close[ends, i]
    year = []
    for month in range(12):
        gains = [own[k] / own[k - 1] - 1 for k in range(1, len(ends)) if months[ends[k]] % 12 == month and own[k - 1] == own[k - 1]]
        year.append({"month": month, "years": len(gains), "average": round(100 * float(np.mean(gains)), 1) if gains else None,
                     "up": sum(g > 0 for g in gains)})
    marks = outlook.rushes(m)[-120:, i]
    etf = engine.is_etf(symbol)
    extra = {"follows": f["sector"], "exam": (store.get("etf_report") or {}).get("exam"), "premium": etfs.premiums(m).get(symbol), "turnover": f["turnover"],
             "others": sorted(s for s, v in etfs.listed().items() if v["sector"].upper() == f["sector"].upper() and s != symbol)[:12]} if etf else None
    limit, up_to = engine.limits(), f["price"] * (1 + rules.RISK["gap_percent"] / 100)
    part, capital = engine.risk_now(engine.measures()[0], settings), float(store.settings()["capital"])
    n, loss, cost = engine.sized(capital, up_to, stop, part, limit["most_in_one"])
    size = {"n": n, "loss": loss, "cost": cost, "up_to": round(up_to, 2), "part": round(100 * loss / capital, 2)}
    return {"size": size, "mood": engine.mood(engine.measures()[0], settings), "etf": extra, "facts": f, "line": [r for r in line if r[1]], "ranges": ranges, "months": year, "stop": round(stop, 2), "target": round(target, 2),
            "buy": bool(rules.signals(m, settings)[0][-1, i]), "checks": engine.checks(m, symbol, settings),
            "rushes": [[data.day_text(d), int(k)] for d, k in zip(m.panel.days[-120:], marks) if k],
            "study": (store.get("studies") or {}).get(symbol)}


def study_many(symbols):
    tables = {symbol: have(symbol) for symbol in symbols}
    try:
        filed = data.filings()
    except data.DataProblem:
        filed = {}
    dates = data.result_dates()
    for count, symbol in enumerate(symbols):
        engine.tell(f"Studying {symbol}, {count + 1} of {len(symbols)}", 5 + 95 * count / len(symbols))
        f = engine.study(tables[symbol], symbol, engine.current(), filed, dates)
        kept = {k: f[k] for k in ("news", "results", "results_in", "results_due", "views", "ai", "ai_problems", "score", "verdict", "price", "day",
                                  "pressure_name", "name")} | {"time": data.now().isoformat(timespec="minutes"), "ranges": f["ranges"]}
        with store.LOCK:
            known = store.get("studies") or {}
            known.pop(symbol, None)
            store.put("studies", dict([*known.items(), (symbol, kept)][-40:]))


@api("study", "POST")
def study(body):
    symbols = [known_symbol(s) for s in list(body["symbols"])[:15]]
    if not symbols:
        raise data.DataProblem("Choose at least one share.")
    if not engine.start("Detailed study", study_many, symbols):
        raise data.DataProblem("Another analysis is running. Wait until it is finished.")


@api("list", "POST")
def my_list(body):
    symbol = known_symbol(body["symbol"])
    with store.LOCK:
        now = [s for s in store.settings()["list"] if s != symbol]
        if body.get("on"):
            have(symbol)
            now.append(symbol)
        store.change_settings(list=now[-40:])


# ---- ETFs and mutual funds ---------------------------------------------------------------------------------------

@api("etfs")
def etf_report():
    return {"report": store.get("etf_report")}


@api("funds")
def fund_report():
    return {"report": store.get("fund_report"), "mine": store.get("my_funds") or {}, "list": store.settings()["fund_list"],
            "studies": store.get("fund_studies") or {}}


def known_fund(value):
    """The row of a fund in the report."""
    found = next((r for r in (store.get("fund_report") or {"rows": []})["rows"] if str(r["code"]) == str(value)), None)
    if not found:
        raise data.DataProblem("This fund is not known.")
    return found


@api("funds/<code>")
def fund(code):
    row = known_fund(code)
    return {"fund": row, **funds.one(engine.fund_table(), row["code"]), "study": (store.get("fund_studies") or {}).get(code),
            "mine": (store.get("my_funds") or {}).get(code), "listed": row["code"] in store.settings()["fund_list"]}


def study_funds(codes):
    for count, code in enumerate(codes):
        engine.tell(f"Studying fund {count + 1} of {len(codes)}", 5 + 95 * count / len(codes))
        found = engine.study_fund(code)
        with store.LOCK:
            known = store.get("fund_studies") or {}
            known.pop(str(code), None)
            store.put("fund_studies", dict([*known.items(), (str(code), found)][-40:]))


@api("funds/study", "POST")
def fund_study(body):
    codes = [known_fund(c)["code"] for c in list(body["codes"])[:10]]
    if not codes:
        raise data.DataProblem("Choose at least one fund.")
    if not engine.start("Detailed study", study_funds, codes):
        raise data.DataProblem("Another analysis is running. Wait until it is finished.")


@api("funds/list", "POST")
def fund_list(body):
    code = known_fund(body["code"])["code"]
    with store.LOCK:
        now = [c for c in store.settings()["fund_list"] if c != code]
        store.change_settings(fund_list=(now + [code] if body.get("on") else now)[-40:])


@api("funds/mine", "POST")
def my_fund(body):
    row = known_fund(body["code"])
    with store.LOCK:
        mine = store.get("my_funds") or {}
        if body.get("remove"):
            mine.pop(str(row["code"]), None)
        else:
            mine[str(row["code"])] = {"units": number(body["units"], "The number of units"), "paid": number(body["paid"], "The money you paid"),
                                      "verdict": row["verdict"]}
        store.put("my_funds", mine)


# ---- the user's own trades ---------------------------------------------------------------------------------------

@api("mine/buy", "POST")
def bought(body):
    symbol = known_symbol(body["symbol"])
    price, n, stop = number(body["price"], "The price"), number(body["n"], "The number of shares"), number(body["stop"], "The stop-loss")
    target = number(body["target"], "The target") if str(body.get("target") or "").strip() else 0
    if n != int(n):
        raise data.DataProblem("The number of shares must be a whole number.")
    if stop >= price:
        raise data.DataProblem("The stop-loss must be below the price you paid.")
    if target and target <= price:
        raise data.DataProblem("The target must be above the price you paid.")
    m = have(symbol)
    close = float(m.close[-1, m.panel.place[symbol]])
    if not 0.5 < price / close < 2:
        raise data.DataProblem(f"The price looks wrong. The last price was {engine.money(close)}.")
    with store.LOCK:
        mine = book.mine()
        if symbol in mine["held"]:
            raise data.DataProblem(f"{symbol} is already in your trades. Record its sale first.")
        last = data.day_text(m.panel.days[-1])
        mine["held"][symbol] = {"symbol": symbol, "n": int(n), "entry": price, "stop": stop, "target": target, "top": price,
                                "risk": n * (price - stop), "day": data.now().date().isoformat(), "at": data.now().strftime("%H:%M"),
                                "count": 0, "leave": "", "seen": last, "mark": [last, close]}
        store.put("mine", mine)


@api("mine/sell", "POST")
def sold(body):
    symbol, price = str(body["symbol"]), number(body["price"], "The price")
    with store.LOCK:
        mine = book.mine()
        h = mine["held"].pop(symbol, None)
        if not h:
            raise data.DataProblem("This trade is not in your list.")
        gain = h["n"] * (price - h["entry"])
        mine["closed"].append({"symbol": symbol, "bought": h["day"], "sold": data.now().date().isoformat(), "entry": h["entry"],
                               "exit": price, "n": h["n"], "gain": round(gain, 2), "r": gain / h["risk"] if h["risk"] else 0, "why": "you sold"})
        store.put("mine", mine)


@api("mine/stop", "POST")
def new_stop(body):
    stop = number(body["stop"], "The stop-loss")
    with store.LOCK:
        mine = book.mine()
        mine["held"][str(body["symbol"])]["stop"] = stop
        store.put("mine", mine)


@api("practice/reset", "POST")
def reset(_):
    if engine.busy():
        raise data.DataProblem("An analysis is running. Wait until it is finished.")
    capital = float(store.settings()["capital"])
    store.put("practice", {"cash": capital, "capital": capital, "held": {}, "orders": [], "closed": [], "curve": [], "day": None})


# ---- settings ----------------------------------------------------------------------------------------------------

@api("settings", "POST")
def settings(body):
    new = {}
    if "capital" in body:
        new["capital"] = number(body["capital"], "The money", 999)
    if "risk_percent" in body:
        new["risk_percent"] = number(body["risk_percent"], "The risk for one trade", 0, 1)
    for name in ("mac_alerts", "watch"):
        if name in body:
            new[name] = bool(body[name])
    store.change_settings(**new)
    if "capital" in new:
        practice = book.practice()
        if not practice["held"] and not practice["closed"] and not practice["orders"]:
            reset({})


@api("settings/ai", "POST")
def ai_settings(body):
    kind = body["kind"]
    if kind not in ai.CHOICES:
        raise data.DataProblem("This AI is not known.")
    if str(body.get("key") or "").strip():
        store.keep_secret(f"ai_{kind}", str(body["key"]).strip())
    if body.get("forget"):
        store.keep_secret(f"ai_{kind}", "")
    with store.LOCK:
        known = store.settings()["ai"]
        known[kind] = {"on": bool(body.get("on")), "model": str(body.get("model") or "").strip()[:100],
                       "url": str(body.get("url") or "").strip()[:200] if kind == "other" else ""}
        store.change_settings(ai=known)


@api("ai/test", "POST")
def ai_test(body):
    if body["kind"] not in ai.CHOICES:
        raise data.DataProblem("This AI is not known.")
    found = ai.read_json(ai.ask(body["kind"], 'Answer with this JSON: {"ready": true}', timeout=90))
    return {"ok": found.get("ready") is True}


@api("ai/models", "POST")
def ai_models(body):
    if body["kind"] in ("claude", "chatgpt") or body["kind"] not in ai.CHOICES:
        return {"models": []}
    return {"models": ai.models(body["kind"])[:200]}


@api("telegram", "POST")
def telegram(body):
    step = body.get("step")
    if step == "off":
        store.keep_secret("telegram", "")
        store.change_settings(telegram_chat="")
    elif step == "token":
        token = str(body.get("token") or "").strip()
        if not re.fullmatch(r"\d+:[\w-]{30,}", token):
            raise data.DataProblem("This is not a bot token. It looks like 123456:ABC and comes from BotFather.")
        name = alerts.telegram("getMe", token=token)["username"]
        store.keep_secret("telegram", token)
        return {"bot": name}
    elif step == "connect":
        store.change_settings(telegram_chat=alerts.find_chat())
        alerts.telegram("sendMessage", chat_id=store.settings()["telegram_chat"], text="Trade helper is connected. Alerts will come here.")


@api("alerts/test", "POST")
def test_alert(_):
    alerts.send("test", "Test alert", "If you can read this, alerts work.")


@api("rules/back", "POST")
def back(body):
    engine.go_back(int(body["number"]))
    engine.start("Analysis", engine.analyse, False)


def serve():
    from waitress import serve as run_server
    threading.Thread(target=engine.clock, daemon=True).start()
    run_server(app, host="127.0.0.1", port=PORT, threads=6)
