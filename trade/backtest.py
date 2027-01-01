"""Play the rules over past prices, a day at a time, with the costs of real trading."""
import numpy as np

from . import rules

YEAR = 248


def charges(value, side):
    """Costs of a delivery trade in rupees: brokerage, tax (STT), exchange and SEBI fees, GST, stamp duty, and DP charge on a sale."""
    brokerage = min(20, max(5, value * 0.001))  # as the usual low-cost brokers take it; some take nothing
    cost = value * 0.001 + 1.18 * (brokerage + value * (0.0000307 + 0.000001))
    return cost + (value * 0.00015 if side == "buy" else 15.93)


SLIP = 0.0015  # a buy costs a little more, and a sale brings a little less, than the price on the screen


def run(m, settings, start=252, end=None, risk=None, capital=1_000_000.0, keep_trades=True):
    """Buy on the morning after a signal, sell on the stop-loss, the target or the time limit."""
    limits = {**rules.RISK, **(risk or {})}
    end = len(m.panel.days) if end is None else end
    fit, score = rules.signals(m, settings)
    allowed = rules.mood(m, settings)
    cash, held, trades = capital, {}, []
    curve, busy = np.empty(end - start), np.empty(end - start)
    equity = capital

    def sell(i, t, price, why):
        nonlocal cash
        h = held.pop(i)
        price *= 1 - SLIP
        value = h["n"] * price
        cash += value - charges(value, "sell")
        gain = value - charges(value, "sell") - h["cost"]
        if keep_trades:
            trades.append({"symbol": m.panel.symbols[i], "bought": int(m.panel.days[h["t"]]), "sold": int(m.panel.days[t]),
                           "entry": h["entry"], "exit": price, "n": h["n"], "gain": gain, "r": gain / h["risk"],
                           "why": why, "days": t - h["t"]})
        else:
            trades.append({"gain": gain, "r": gain / h["risk"], "days": t - h["t"]})

    for t in range(start, end):
        # 1. Morning: sell what was decided last evening, then buy.
        for i in [i for i, h in held.items() if h["leave"]]:
            sell(i, t, m.open[t, i], held[i]["leave"])
        if allowed[t - 1] and len(held) < limits["most_trades"]:
            row = np.where(fit[t - 1], score[t - 1], -1)
            best = curve[max(0, t - start - 124):t - start].max(initial=equity)
            part = allowed[t - 1] * (rules.brake(equity, best) if limits.get("brake", 1) else 1) * limits["risk_percent"]
            for i in np.argsort(-row, kind="stable")[:30]:
                if row[i] < 0 or len(held) >= limits["most_trades"]:
                    break
                sector = m.panel.sectors[i]
                price, before = m.open[t, i], m.close[t - 1, i]
                if (i in held or not m.traded[t, i] or price > before * (1 + limits["gap_percent"] / 100)
                        or sum(m.panel.sectors[j] == sector for j in held) >= limits["most_in_sector"]):
                    continue
                stop, target = rules.plan(before, m.atr[t - 1, i], settings)
                price *= 1 + SLIP
                n = rules.shares_to_buy(equity, cash * 0.998, price, stop, part, limits["most_in_one"])
                if not n:
                    continue
                cost = n * price + charges(n * price, "buy")
                cash -= cost
                held[i] = {"n": n, "entry": price, "stop": stop, "target": target, "t": t, "cost": cost, "leave": "",
                           "risk": n * (price - stop), "top": before}
        # 2. During the day: stop-loss first, because the order of prices within a day is not known.
        for i in list(held):
            h = held[i]
            if not m.traded[t, i]:
                continue
            if m.low[t, i] <= h["stop"]:
                sell(i, t, min(m.open[t, i], h["stop"]) if h["t"] < t else h["stop"], "stop-loss")
            elif h["target"] and m.high[t, i] >= h["target"]:
                sell(i, t, max(m.open[t, i], h["target"]) if h["t"] < t else h["target"], "target")
        # 3. Evening: move the stops up and decide on tomorrow.
        for i, h in held.items():
            h["top"] = max(h["top"], m.close[t, i])
            h["stop"] = rules.next_stop(h["stop"], h["top"], m.atr[t, i], settings)
            if t - h["t"] >= settings["max_days"] and (m.close[t, i] - h["entry"]) * h["n"] < h["risk"]:
                h["leave"] = "time limit"
            elif rules.weekly(m.panel.days[t]) and m.rs[t, i] < settings["rs_keep"]:
                h["leave"] = "lost its strength"
        worth = sum(h["n"] * m.close[t, i] for i, h in held.items())
        equity = cash + worth
        curve[t - start], busy[t - start] = equity, worth / equity
    still = [{"symbol": m.panel.symbols[i], **{k: h[k] for k in ("n", "entry", "stop", "target")}} for i, h in held.items()]
    return {"curve": curve, "trades": trades, "held": still, "start": start, "end": end, "busy": float(busy.mean())}


def measure(curve):
    """Return a year, deepest fall and steadiness of a line of values."""
    curve = np.asarray(curve, dtype=float)
    years = max(len(curve) - 1, 1) / YEAR
    top = np.maximum.accumulate(curve)
    moves = curve[1:] / curve[:-1] - 1
    wild = float(moves.std() * np.sqrt(YEAR)) if len(moves) else 0.0
    rate = float((curve[-1] / curve[0]) ** (1 / years) - 1)
    return {"year": 100 * rate, "fall": float(100 * (1 - curve / top).max()), "wild": 100 * wild,
            "sharpe": float(moves.mean() * YEAR / (moves.std() * np.sqrt(YEAR))) if wild else 0.0}


def summary(result):
    """The figures of a run that people ask for."""
    trades = result["trades"]
    wins, losses = [x["gain"] for x in trades if x["gain"] > 0], [-x["gain"] for x in trades if x["gain"] <= 0]
    return {**measure(result["curve"]), "trades": len(trades), "won": 100 * len(wins) / len(trades) if trades else 0.0,
            "average_r": float(np.mean([x["r"] for x in trades])) if trades else 0.0,
            "profit_factor": sum(wins) / sum(losses) if sum(losses) else 0.0,
            "days_held": float(np.mean([x["days"] for x in trades])) if trades else 0.0, "busy": 100 * result["busy"]}


def same_shares(m, start, end):
    """The plain alternative: the same money in all of these shares, equal parts, set again each month.

    Today's list of shares is made of past winners. This line has the same advantage, so it is the fair comparison."""
    change = np.nan_to_num(m.close[start:end] / m.close[start - 1:end - 1] - 1)
    alive = ~np.isnan(m.close[start - 1:end - 1])
    weights, out, value = None, [], 1.0
    months = np.array(m.panel.days[start:end], dtype="datetime64[D]").astype("datetime64[M]").astype(int)
    for t in range(end - start):
        if weights is None or months[t] != months[t - 1]:
            weights = alive[t] / alive[t].sum()
        grown = weights * (1 + change[t])
        value *= grown.sum()
        weights = grown / grown.sum()
        out.append(value)
    return np.array(out)
