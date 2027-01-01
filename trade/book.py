"""The practice money, and the trades that the user really made. Practice follows the same steps as the test on old prices."""
from . import backtest, data, rules, store


def practice():
    return store.get("practice") or {"cash": float(store.settings()["capital"]), "capital": float(store.settings()["capital"]),
                                     "held": {}, "orders": [], "closed": [], "curve": [], "day": None}


def fit_split(row, panel):
    """After a split or bonus the old prices change. Bring a trade's figures in line with them."""
    i = panel.place.get(row["symbol"])
    if i is None or not row.get("mark"):
        return
    day, close = row["mark"]
    t = panel.days.searchsorted(data_day(day))
    if t >= len(panel.days) or data.day_text(panel.days[t]) != day or not close:
        return
    ratio = panel.close[t, i] / close
    if ratio == ratio and abs(ratio - 1) > 0.02:
        for name in ("entry", "stop", "target", "top", "price"):
            if row.get(name):
                row[name] = float(row[name] * ratio)
        row["n"] = round(row["n"] / ratio)
        row["mark"] = [day, float(panel.close[t, i])]


def data_day(text):
    return (data.date.fromisoformat(text) - data.date(1970, 1, 1)).days


def worth(book, m, t):
    """Value of a book after a day."""
    return book["cash"] + sum(h["n"] * float(m.close[t, m.panel.place[s]]) for s, h in book["held"].items()
                              if s in m.panel.place)


def advance(m, settings, limits):
    """Bring the practice money up to the last finished day. Returns what happened, for the alerts."""
    book, events, days = practice(), [], m.panel.days
    last = len(days) - 1
    start = last if book["day"] is None else int(days.searchsorted(data_day(book["day"]), side="right"))
    for row in [*book["held"].values(), *book["orders"]]:
        fit_split(row, m.panel)
    for t in range(start, last + 1):
        day = data.day_text(days[t])

        def sell(symbol, price, why):
            h = book["held"].pop(symbol)
            price *= 1 - backtest.SLIP
            value = h["n"] * price
            value -= backtest.charges(value, "sell")
            book["cash"] += value
            book["closed"].append({"symbol": symbol, "bought": h["day"], "sold": day, "entry": h["entry"], "exit": price,
                                   "n": h["n"], "gain": value - h["cost"], "r": (value - h["cost"]) / h["risk"], "why": why})
            events.append(("sell", book["closed"][-1]))

        for symbol in [s for s, h in book["held"].items() if h.get("leave") and s in m.panel.place]:
            if m.traded[t, m.panel.place[symbol]]:
                sell(symbol, float(m.open[t, m.panel.place[symbol]]), book["held"][symbol]["leave"])
        for order in book["orders"]:
            i = m.panel.place.get(order["symbol"])
            if (i is None or order["symbol"] in book["held"] or not m.traded[t, i]
                    or len(book["held"]) >= limits["most_trades"]):
                continue
            price = float(m.open[t, i])
            if price > order["price"] * (1 + limits["gap_percent"] / 100):
                events.append(("skip", order))
                continue
            price *= 1 + backtest.SLIP
            n = rules.shares_to_buy(book["curve"][-1][1] if book["curve"] else book["cash"], book["cash"] * 0.998, price,
                                    order["stop"], order["risk_percent"], limits["most_in_one"])
            if not n:
                continue
            cost = n * price + backtest.charges(n * price, "buy")
            book["cash"] -= cost
            book["held"][order["symbol"]] = {
                "symbol": order["symbol"], "n": n, "entry": price, "stop": order["stop"], "target": order["target"],
                "day": day, "cost": cost, "risk": n * (price - order["stop"]), "top": order["price"], "leave": "",
                "count": 0, "mark": [day, float(m.close[t, i])]}
            events.append(("buy", book["held"][order["symbol"]]))
        book["orders"] = []
        for symbol, h in list(book["held"].items()):
            i = m.panel.place.get(symbol)
            if i is None or not m.traded[t, i]:
                continue
            low, high, opened, fresh = float(m.low[t, i]), float(m.high[t, i]), float(m.open[t, i]), h["day"] == day
            if low <= h["stop"]:
                sell(symbol, h["stop"] if fresh else min(opened, h["stop"]), "stop-loss")
            elif h["target"] and high >= h["target"]:
                sell(symbol, h["target"] if fresh else max(opened, h["target"]), "target")
            else:
                h["leave"] = evening(h, m, t, i, settings)
        book["curve"].append([day, round(worth(book, m, t), 2), float(m.panel.index[t])])
        book["day"] = day
    book["curve"] = book["curve"][-1500:]
    store.put("practice", book)
    return events


def evening(h, m, t, i, settings):
    """Move the stop-loss up after a day. Returns the reason to sell tomorrow, if there is one."""
    h["count"] = h.get("count", 0) + 1
    h["top"] = max(h["top"], float(m.close[t, i]))
    h["stop"] = float(rules.next_stop(h["stop"], h["top"], float(m.atr[t, i]), settings))
    risk = h.get("risk") or h["n"] * h["entry"] * 0.08
    if h["count"] > settings["max_days"] and (float(m.close[t, i]) - h["entry"]) * h["n"] < risk:
        return "time limit"
    if rules.weekly(m.panel.days[t]) and m.rs[t, i] < settings["rs_keep"]:
        return "lost its strength"
    return ""


def mine():
    return store.get("mine") or {"held": {}, "closed": []}


def advance_mine(m, settings):
    """Follow the user's own trades. They are never sold here: the user gets an alert and decides."""
    book, last, events = mine(), len(m.panel.days) - 1, []
    for symbol, h in book["held"].items():
        i = m.panel.place.get(symbol)
        if i is None:
            continue
        fit_split(h, m.panel)
        for t in range(int(m.panel.days.searchsorted(data_day(h.get("seen") or h["day"]), side="right")), last + 1):
            if not m.traded[t, i]:
                continue
            old = h["stop"]
            h["leave"] = evening(h, m, t, i, settings)
            h["stop"] = max(old, min(h["stop"], float(m.close[t, i]) * 0.995))
            h["seen"] = data.day_text(m.panel.days[t])
            h["mark"] = [h["seen"], float(m.close[t, i])]
            if h["stop"] > old * 1.005:
                events.append(("raise", {**h, "old": old}))
            if h["leave"]:
                events.append(("leave", dict(h)))
    store.put("mine", book)
    return events


def record(book):
    """How a book did, from its closed trades."""
    closed = book["closed"]
    won = [c for c in closed if c["gain"] > 0]
    return {"trades": len(closed), "won": round(100 * len(won) / len(closed)) if closed else None,
            "gain": round(sum(c["gain"] for c in closed), 2),
            "average_r": round(sum(c.get("r") or 0 for c in closed) / len(closed), 2) if closed else None}
